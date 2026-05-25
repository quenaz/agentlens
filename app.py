"""Flask web application — AgentLens dashboard (multi-user)."""
import os
import threading
import time
from flask import Flask, render_template, jsonify, request, session as flask_session, redirect, url_for
from models import init_db, User, Session, Metric, Insight, Team
from parser import parse_all_sessions, parse_single_session
from analyzer import (compute_session_metrics, compute_practice_score, detect_anti_patterns,
                      generate_weekly_digest, discover_skills, compute_daily_activity, compute_code_stats)
from gamification import get_gamification_data, BADGES
from auth import require_auth, require_role, require_password_changed, current_user, authenticate_api_key, audit
from admin import admin_bp
from manager import manager_bp
from sqlalchemy import func
from datetime import datetime, timezone, timedelta

app = Flask(__name__)
app.secret_key = os.environ.get("COACH_SECRET", "dev-secret-change-in-production")

app.register_blueprint(admin_bp)
app.register_blueprint(manager_bp)

DB_PATH = os.environ.get("COACH_DB", "coach.db")

_db = None

# --- In-memory cache (per-user) ---
_cache = {}
CACHE_TTL = 30


@app.teardown_appcontext
def shutdown_session(exception=None):
    if _db is not None:
        _db.remove()


def get_db():
    global _db
    if _db is None:
        _db = init_db(DB_PATH)
    return _db


def _get_user_id():
    """Get the effective user_id for data queries. None = show all (admin)."""
    role = flask_session.get("user_role")
    if role in ("admin", "manager"):
        view_as = request.args.get("view_as", "")
        if view_as.startswith("user:"):
            return int(view_as.split(":")[1])
        # team filter or "all" handled in _user_filter
        if view_as.startswith("team:") or (role == "admin" and not view_as):
            return None
        # Manager with no selection or "All" → filter to own team (handled in _user_filter)
        if role == "manager":
            return None
    return flask_session.get("user_id")


def _user_filter(query, user_id):
    """Apply user_id filter. None = check for team/role filter or show all."""
    if user_id is not None:
        return query.filter(Session.user_id == user_id)
    # Check team filter
    view_as = request.args.get("view_as", "")
    if view_as.startswith("team:"):
        team_name = view_as.split(":", 1)[1]
        db = get_db()
        team = db.query(Team).filter_by(name=team_name).first()
        if team:
            team_user_ids = [u.id for u in db.query(User).filter_by(team_id=team.id).all()]
            if team_user_ids:
                return query.filter(Session.user_id.in_(team_user_ids))
            return query.filter(Session.user_id == -1)
    # Manager without specific selection → own team only
    if flask_session.get("user_role") == "manager":
        db = get_db()
        me = db.query(User).filter_by(id=flask_session["user_id"]).first()
        if me and me.team_id:
            team_user_ids = [u.id for u in db.query(User).filter_by(team_id=me.team_id).all()]
            if team_user_ids:
                return query.filter(Session.user_id.in_(team_user_ids))
        return query.filter(Session.user_id == -1)
    return query


# --- Auth Routes ---

@app.route("/login")
def login_page():
    if flask_session.get("user_id"):
        return redirect("/")
    return render_template("login.html")


@app.route("/api/auth/login", methods=["POST"])
def auth_login():
    db = get_db()
    data = request.json or {}
    username = data.get("username", "").strip()
    password = data.get("password", "")

    user = db.query(User).filter_by(username=username, is_active=True).first()
    if not user or not user.check_password(password):
        audit(db, user.id if user else 0, "user.login_failed", detail=username)
        return jsonify({"error": "Invalid credentials"}), 401

    flask_session["user_id"] = user.id
    flask_session["user_role"] = user.role
    flask_session["must_change_password"] = user.must_change_password
    audit(db, user.id, "user.login")
    return jsonify({"ok": True, "role": user.role, "must_change_password": user.must_change_password})


@app.route("/api/auth/logout", methods=["POST"])
def auth_logout():
    flask_session.clear()
    return jsonify({"ok": True})


@app.route("/api/auth/change-password", methods=["POST"])
def auth_change_password():
    db = get_db()
    uid = flask_session.get("user_id")
    if not uid:
        return jsonify({"error": "unauthorized"}), 401
    user = db.query(User).get(uid)
    if not user:
        return jsonify({"error": "unauthorized"}), 401

    new_pw = (request.json or {}).get("new_password", "")
    if len(new_pw) < 6:
        return jsonify({"error": "Password must be at least 6 characters"}), 400

    user.set_password(new_pw)
    user.must_change_password = False
    db.commit()
    flask_session["must_change_password"] = False
    audit(db, user.id, "user.password_changed")
    return jsonify({"ok": True})


@app.route("/api/auth/me", methods=["GET"])
@require_auth
def auth_me():
    db = get_db()
    user = current_user(db)
    return jsonify({"id": user.id, "username": user.username, "role": user.role,
                    "team": user.team.name if user.team else None, "api_key": user.api_key})


# --- Data Submission (from submit_agent.py) ---

@app.route("/api/submit", methods=["POST"])
def submit_data():
    db = get_db()
    user = authenticate_api_key(db)
    if not user:
        return jsonify({"error": "invalid api key"}), 401

    data = request.json or {}
    sessions_raw = data.get("sessions", [])
    ingested = 0
    skipped = 0

    for raw in sessions_raw:
        conv_id = raw.get("conversation_id", "")
        if not conv_id:
            skipped += 1
            continue

        existing = db.query(Session).filter_by(source_file=conv_id, user_id=user.id).first()
        session_data = _parse_submitted_session(raw)
        if not session_data:
            skipped += 1
            continue

        metrics = compute_session_metrics(session_data)
        metrics["practice_score"] = compute_practice_score(metrics)

        if existing:
            db.query(Metric).filter_by(session_id=existing.id).delete()
            for key, val in metrics.items():
                if isinstance(val, (int, float)):
                    db.add(Metric(session_id=existing.id, key=key, value=float(val)))
            existing.end_time = _parse_ts(session_data.get("updated_at"))
            existing.task_summary = (session_data.get("title") or "")[:200]
        else:
            import json as _json
            sess = Session(
                user_id=user.id, source_file=conv_id,
                start_time=_parse_ts(session_data.get("created_at")),
                end_time=_parse_ts(session_data.get("updated_at")),
                task_summary=(session_data.get("title") or "")[:200],
                domain=session_data.get("domain", "general"),
                model=session_data.get("model", ""), cwd=session_data.get("cwd", ""),
                status="completed",
                user_prompts_json=_json.dumps(session_data.get("user_prompts", [])[:20]),
            )
            db.add(sess)
            db.flush()
            for key, val in metrics.items():
                if isinstance(val, (int, float)):
                    db.add(Metric(session_id=sess.id, key=key, value=float(val)))

            # Generate per-session insights
            for ins in detect_anti_patterns(session_data, metrics)[:5]:
                db.add(Insight(user_id=user.id, period="session",
                               insight_type=ins["type"], message=ins["message"], severity=ins.get("type", "info")))
            ingested += 1

    if ingested > 0:
        _refresh_insights(db, user.id)

    db.commit()
    audit(db, user.id, "data.submitted", detail=f"{ingested} new, {skipped} skipped")
    return jsonify({"ingested": ingested, "skipped": skipped})


def _refresh_insights(db, user_id):
    """Regenerate weekly insights for a user."""
    from datetime import timedelta
    week_ago = datetime.now(timezone.utc) - timedelta(days=7)
    recent_sessions = db.query(Session).filter(Session.user_id == user_id, Session.start_time >= week_ago).all()
    session_ids = [s.id for s in recent_sessions]
    all_mets = db.query(Metric).filter(Metric.session_id.in_(session_ids)).all() if session_ids else []
    mets_by_id = {}
    for m in all_mets:
        mets_by_id.setdefault(m.session_id, {})[m.key] = m.value
    pairs = [({}, mets_by_id.get(s.id, {})) for s in recent_sessions]

    db.query(Insight).filter_by(user_id=user_id, period="weekly").delete()
    for ins in generate_weekly_digest(pairs):
        db.add(Insight(user_id=user_id, period="weekly",
                       insight_type=ins["type"], message=ins["message"], severity=ins.get("type", "info")))


def _parse_submitted_session(raw):
    """Parse a submitted session into the format expected by analyzer."""
    from parser import _parse_conversation
    try:
        data = raw.get("data", {})
        return _parse_conversation(data, raw.get("conversation_id", ""),
                                   raw.get("cwd", ""), raw.get("created_ms"), raw.get("updated_ms"))
    except Exception:
        return None


# --- Dashboard Routes (auth-gated, user-scoped) ---

@app.route("/")
@require_auth
def index():
    if flask_session.get("must_change_password"):
        return redirect(url_for("login_page"))
    return render_template("index.html")


@app.route("/api/dashboard")
@require_auth
@require_password_changed
def dashboard_data():
    db = get_db()
    user_id = _get_user_id()
    dt_from, dt_to = _date_range()

    base_q = _user_filter(db.query(Session), user_id)
    if dt_from:
        base_q = base_q.filter(Session.start_time >= dt_from)
    if dt_to:
        base_q = base_q.filter(Session.start_time <= dt_to)

    total_sessions = base_q.count()

    # Get all session IDs matching the filter for aggregate queries
    all_filtered_ids = [s.id for s in base_q.with_entities(Session.id).all()]

    def _avg(key):
        if not all_filtered_ids:
            return 0
        q = db.query(func.avg(Metric.value)).filter(Metric.session_id.in_(all_filtered_ids), Metric.key == key)
        return q.scalar() or 0

    def _sum(key):
        if not all_filtered_ids:
            return 0
        q = db.query(func.sum(Metric.value)).filter(Metric.session_id.in_(all_filtered_ids), Metric.key == key)
        return q.scalar() or 0

    sessions = base_q.order_by(Session.start_time.desc()).limit(50).all()
    if user_id is not None:
        insights = db.query(Insight).filter_by(user_id=user_id).order_by(Insight.created_at.desc()).limit(30).all()
    else:
        # Filter insights to same user set as sessions
        view_as = request.args.get("view_as", "")
        insight_user_ids = None
        if view_as.startswith("team:"):
            team_name = view_as.split(":", 1)[1]
            team = db.query(Team).filter_by(name=team_name).first()
            if team:
                insight_user_ids = [u.id for u in db.query(User).filter_by(team_id=team.id).all()]
        elif flask_session.get("user_role") == "manager":
            me = db.query(User).filter_by(id=flask_session["user_id"]).first()
            if me and me.team_id:
                insight_user_ids = [u.id for u in db.query(User).filter_by(team_id=me.team_id).all()]

        if insight_user_ids:
            insights = db.query(Insight).filter(Insight.user_id.in_(insight_user_ids)).order_by(Insight.created_at.desc()).limit(30).all()
        elif insight_user_ids is not None:
            insights = []
        else:
            insights = db.query(Insight).order_by(Insight.created_at.desc()).limit(30).all()

    session_ids = [s.id for s in sessions]
    all_metrics_rows = db.query(Metric).filter(Metric.session_id.in_(session_ids)).all() if session_ids else []
    metrics_by_session = {}
    for met in all_metrics_rows:
        metrics_by_session.setdefault(met.session_id, {})[met.key] = met.value

    timeline = []
    for s in sessions:
        sm = metrics_by_session.get(s.id, {})
        timeline.append({
            "id": s.id, "date": s.start_time.isoformat() if s.start_time else "",
            "title": s.task_summary or "(untitled)", "domain": s.domain or "general",
            "duration": sm.get("total_duration_secs", 0), "turns": sm.get("num_user_turns", 0),
            "tools": sm.get("total_tool_uses", 0), "context_pct": sm.get("max_context_pct", 0),
            "loops": sm.get("failure_loops", 0), "autonomy": sm.get("autonomy_score", 0),
            "score": sm.get("practice_score", 0), "code_chars": sm.get("total_code_chars", 0),
        })

    domains = {}
    for s in sessions:
        domains[s.domain or "general"] = domains.get(s.domain or "general", 0) + 1

    return jsonify({
        "summary": {
            "total_sessions": total_sessions,
            "avg_duration_secs": round(_avg("total_duration_secs"), 1),
            "avg_tool_uses": round(_avg("total_tool_uses"), 1),
            "avg_turns": round(_avg("num_user_turns"), 1),
            "avg_context_pct": round(_avg("max_context_pct"), 1),
            "avg_autonomy": round(_avg("autonomy_score"), 2),
            "avg_score": round(_avg("practice_score"), 0),
            "total_failure_loops": int(_sum("failure_loops")),
            "total_code_chars": int(_sum("total_code_chars")),
        },
        "timeline": timeline,
        "insights": [{"type": i.insight_type, "message": i.message, "period": i.period,
                      "date": i.created_at.isoformat() if i.created_at else ""} for i in insights],
        "domains": domains,
    })


@app.route("/api/session/<int:session_id>")
@require_auth
@require_password_changed
def session_detail(session_id):
    db = get_db()
    sess = db.query(Session).get(session_id)
    if not sess:
        return jsonify({"error": "not found"}), 404
    # Users can only see own sessions; managers/admins can see team/all
    role = flask_session.get("user_role")
    if role == "user" and sess.user_id != _get_user_id():
        return jsonify({"error": "forbidden"}), 403

    metrics = {m.key: m.value for m in db.query(Metric).filter_by(session_id=sess.id).all()}

    session_data = parse_single_session(sess.source_file)
    turn_details = []
    anti_patterns = []
    if session_data:
        for i, t in enumerate(session_data["turns"]):
            turn_details.append({
                "seq": i + 1, "is_tool": t.get("is_tool_use", False),
                "tool_name": t.get("tool_name", ""),
                "prompt_preview": t.get("prompt_text", "")[:120],
            })
        anti_patterns = detect_anti_patterns(session_data, metrics)

    return jsonify({
        "id": sess.id, "title": sess.task_summary, "domain": sess.domain,
        "model": sess.model, "cwd": sess.cwd,
        "start": sess.start_time.isoformat() if sess.start_time else "",
        "end": sess.end_time.isoformat() if sess.end_time else "",
        "metrics": metrics, "turns": turn_details,
        "anti_patterns": [{"rule": a["rule_id"], "cat": a["category"], "type": a["type"], "msg": a["message"]} for a in anti_patterns],
    })


@app.route("/api/trends")
@require_auth
@require_password_changed
def trends():
    db = get_db()
    user_id = _get_user_id()
    dt_from, dt_to = _date_range()

    q = _user_filter(db.query(Session), user_id)
    if dt_from:
        q = q.filter(Session.start_time >= dt_from)
    if dt_to:
        q = q.filter(Session.start_time <= dt_to)
    sessions = q.order_by(Session.start_time.asc()).all()
    if not sessions:
        return jsonify({})

    session_ids = [s.id for s in sessions]
    all_metrics = db.query(Metric).filter(Metric.session_id.in_(session_ids)).all()
    metrics_by_session = {}
    for met in all_metrics:
        metrics_by_session.setdefault(met.session_id, {})[met.key] = met.value

    dates, durations, turns_l, tools_l, context_l, autonomy_l, scores_l = [], [], [], [], [], [], []
    for s in sessions:
        if not s.start_time:
            continue
        m = metrics_by_session.get(s.id, {})
        dates.append(s.start_time.strftime("%Y-%m-%d"))
        durations.append(m.get("total_duration_secs", 0))
        turns_l.append(m.get("num_user_turns", 0))
        tools_l.append(m.get("total_tool_uses", 0))
        context_l.append(m.get("max_context_pct", 0))
        autonomy_l.append(m.get("autonomy_score", 0))
        scores_l.append(m.get("practice_score", 50))

    return jsonify({"dates": dates, "durations": durations, "turns": turns_l,
                    "tools": tools_l, "context": context_l, "autonomy": autonomy_l, "scores": scores_l})


@app.route("/api/daily")
@require_auth
@require_password_changed
def daily_activity():
    db = get_db()
    user_id = _get_user_id()
    dt_from, dt_to = _date_range()

    q = _user_filter(db.query(Session), user_id)
    if dt_from:
        q = q.filter(Session.start_time >= dt_from)
    if dt_to:
        q = q.filter(Session.start_time <= dt_to)
    sessions = q.order_by(Session.start_time.asc()).all()

    session_ids = [s.id for s in sessions]
    all_mets = db.query(Metric).filter(Metric.session_id.in_(session_ids)).all() if session_ids else []
    mets_by_id = {}
    for m in all_mets:
        mets_by_id.setdefault(m.session_id, {})[m.key] = m.value

    pairs = []
    for s in sessions:
        stub = {"created_at": s.start_time.isoformat() if s.start_time else ""}
        metrics = mets_by_id.get(s.id, {})
        pairs.append((stub, metrics))

    return jsonify(compute_daily_activity(pairs))


@app.route("/api/code-stats")
@require_auth
@require_password_changed
def code_stats():
    """Code output statistics by language, domain, model."""
    db = get_db()
    user_id = _get_user_id()
    dt_from, dt_to = _date_range()

    q = _user_filter(db.query(Session), user_id)
    if dt_from:
        q = q.filter(Session.start_time >= dt_from)
    if dt_to:
        q = q.filter(Session.start_time <= dt_to)
    sessions = q.all()

    session_ids = [s.id for s in sessions]
    all_mets = db.query(Metric).filter(Metric.session_id.in_(session_ids)).all() if session_ids else []
    mets_by_id = {}
    for m in all_mets:
        mets_by_id.setdefault(m.session_id, {})[m.key] = m.value

    total_chars = sum(mets_by_id.get(s.id, {}).get("total_code_chars", 0) for s in sessions)

    by_language = {}
    by_domain = {}
    by_model = {}
    for s in sessions:
        sm = mets_by_id.get(s.id, {})
        chars = sm.get("total_code_chars", 0)
        if chars:
            by_domain[s.domain or "general"] = by_domain.get(s.domain or "general", 0) + chars
            by_model[s.model or "unknown"] = by_model.get(s.model or "unknown", 0) + chars
        # Aggregate per-language metrics (code_chars_python, code_chars_sql, etc.)
        for key, val in sm.items():
            if key.startswith("code_chars_") and val > 0:
                lang = key[len("code_chars_"):]
                by_language[lang] = by_language.get(lang, 0) + val

    # Sort by value descending
    by_language = dict(sorted(by_language.items(), key=lambda x: -x[1])[:10])
    by_domain = dict(sorted(by_domain.items(), key=lambda x: -x[1])[:10])
    by_model = dict(sorted(by_model.items(), key=lambda x: -x[1])[:5])

    return jsonify({"total_chars": total_chars, "by_language": by_language, "by_domain": by_domain, "by_model": by_model})


@app.route("/api/skills")
@require_auth
@require_password_changed
def skills():
    """Discovered reusable prompt patterns."""
    import json as _json
    db = get_db()
    user_id = _get_user_id()
    dt_from, dt_to = _date_range()

    q = _user_filter(db.query(Session), user_id)
    if dt_from:
        q = q.filter(Session.start_time >= dt_from)
    if dt_to:
        q = q.filter(Session.start_time <= dt_to)
    sessions = q.all()

    session_stubs = []
    for s in sessions:
        prompts = []
        if s.user_prompts_json:
            try:
                prompts = _json.loads(s.user_prompts_json)
            except (ValueError, TypeError):
                pass
        session_stubs.append({"user_prompts": prompts, "domain": s.domain or "general"})

    return jsonify(discover_skills(session_stubs))


@app.route("/api/search")
@require_auth
@require_password_changed
def search_sessions():
    db = get_db()
    user_id = _get_user_id()
    q_text = request.args.get("q", "")
    domain = request.args.get("domain", "")
    query = _user_filter(db.query(Session), user_id)
    if q_text:
        query = query.filter(Session.task_summary.ilike(f"%{q_text}%"))
    if domain:
        query = query.filter_by(domain=domain)
    results = query.order_by(Session.start_time.desc()).limit(30).all()
    return jsonify([{"id": s.id, "title": s.task_summary, "domain": s.domain,
                     "date": s.start_time.isoformat() if s.start_time else ""} for s in results])


@app.route("/api/gamification")
@require_auth
@require_password_changed
def gamification():
    db = get_db()
    user_id = _get_user_id()

    # Admin has no personal gamification — return empty
    if user_id is None:
        return jsonify({"badges": [], "new_badges": [], "streaks": {}, "challenge": {}, "total_badges": 0, "possible_badges": 10})

    dt_from, dt_to = _date_range()

    q = _user_filter(db.query(Session), user_id)
    if dt_from:
        q = q.filter(Session.start_time >= dt_from)
    if dt_to:
        q = q.filter(Session.start_time <= dt_to)
    sessions = q.all()

    session_ids = [s.id for s in sessions]
    all_mets = db.query(Metric).filter(Metric.session_id.in_(session_ids)).all() if session_ids else []
    mets_by_id = {}
    for m in all_mets:
        mets_by_id.setdefault(m.session_id, {})[m.key] = m.value

    all_metrics = [mets_by_id.get(s.id, {}) for s in sessions]
    today_str = datetime.now().strftime("%Y-%m-%d")
    today_metrics = [mets_by_id.get(s.id, {}) for s in sessions
                     if s.start_time and s.start_time.strftime("%Y-%m-%d") == today_str]

    data = get_gamification_data(db, user_id, all_metrics, today_str, today_metrics)
    return jsonify(data)


@app.route("/api/export")
@require_auth
@require_password_changed
def export_report():
    db = get_db()
    user_id = _get_user_id()
    week_ago = datetime.now(timezone.utc) - timedelta(days=7)

    sessions_q = db.query(Session).filter(Session.start_time >= week_ago)
    if user_id is not None:
        sessions_q = sessions_q.filter(Session.user_id == user_id)
    sessions = sessions_q.all()
    session_ids = [s.id for s in sessions]
    all_mets = db.query(Metric).filter(Metric.session_id.in_(session_ids)).all() if session_ids else []
    mets_by_id = {}
    for m in all_mets:
        mets_by_id.setdefault(m.session_id, {})[m.key] = m.value

    recent = [({}, mets_by_id.get(s.id, {})) for s in sessions]

    md = "# AgentLens — Weekly Report\n\n"
    md += f"**Period:** {(datetime.now()-timedelta(days=7)).strftime('%Y-%m-%d')} to {datetime.now().strftime('%Y-%m-%d')}\n\n"

    if recent:
        scores = [compute_practice_score(m) for _, m in recent]
        avg_score = sum(scores) / len(scores) if scores else 0
        md += f"## Summary\n\n- Sessions: {len(recent)}\n- Avg Score: {avg_score:.0f}/100\n"
        total_dur = sum(m.get("total_duration_secs", 0) for _, m in recent)
        md += f"- Total AI time: {total_dur/3600:.1f}h\n"
        md += f"- Failure loops: {sum(m.get('failure_loops', 0) for _, m in recent)}\n\n"

    return md, 200, {"Content-Type": "text/markdown; charset=utf-8"}


# --- Helpers ---

def _date_range():
    from_str = request.args.get("from", "")
    to_str = request.args.get("to", "")
    dt_from = datetime.strptime(from_str, "%Y-%m-%d") if from_str else None
    dt_to = datetime.strptime(to_str, "%Y-%m-%d").replace(hour=23, minute=59, second=59) if to_str else None
    return dt_from, dt_to


def _parse_ts(ts_str):
    if not ts_str:
        return None
    try:
        return datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def _backfill_prompts():
    """One-time backfill: populate user_prompts_json for sessions that have empty prompts."""
    import json as _json
    db = get_db()

    # Skip if already done (marker row in metrics with session_id=0)
    marker = db.query(Metric).filter_by(session_id=0, key="_backfill_prompts_done").first()
    if marker:
        return

    empty = db.query(Session).filter(
        (Session.user_prompts_json == None) | (Session.user_prompts_json == "[]") | (Session.user_prompts_json == "")
    ).all()
    if not empty:
        db.add(Metric(session_id=0, key="_backfill_prompts_done", value=1.0))
        db.commit()
        return
    count = 0
    for sess in empty:
        session_data = parse_single_session(sess.source_file)
        if session_data and session_data.get("user_prompts"):
            sess.user_prompts_json = _json.dumps(session_data["user_prompts"][:20])
            count += 1
    db.add(Metric(session_id=0, key="_backfill_prompts_done", value=1.0))
    db.commit()
    if count:
        print(f"Backfilled prompts for {count}/{len(empty)} sessions")


def _backfill_insights():
    """Generate insights for users that have sessions but no insights."""
    db = get_db()

    marker = db.query(Metric).filter_by(session_id=0, key="_backfill_insights_done").first()
    if marker:
        return

    users = db.query(User).all()
    for user in users:
        existing = db.query(Insight).filter_by(user_id=user.id).count()
        if existing > 0:
            continue
        session_count = db.query(Session).filter_by(user_id=user.id).count()
        if session_count == 0:
            continue
        _refresh_insights(db, user.id)
        db.commit()
        print(f"Generated insights for {user.username}")

    db.add(Metric(session_id=0, key="_backfill_insights_done", value=1.0))
    db.commit()


if __name__ == "__main__":
    port = int(os.environ.get("COACH_PORT", 5050))
    print(f"AgentLens — http://localhost:{port}")
    get_db()  # init + seed
    _backfill_prompts()
    _backfill_insights()
    app.run(host="0.0.0.0", port=port, debug=False)
