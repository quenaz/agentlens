"""Manager routes: team view, user creation, cross-team aggregate."""
from flask import Blueprint, request, jsonify, session
from sqlalchemy import func
from models import User, Session, Metric, Team
from auth import require_auth, require_role, require_password_changed, audit, current_user

manager_bp = Blueprint("manager", __name__, url_prefix="/api/manager")


@manager_bp.before_request
def before():
    from flask import session as flask_session
    if not flask_session.get("user_id"):
        return jsonify({"error": "unauthorized"}), 401
    if flask_session.get("must_change_password"):
        return jsonify({"error": "password_change_required"}), 403
    if not flask_session.get("user_role"):
        from app import get_db
        db = get_db()
        user = db.query(User).filter_by(id=flask_session["user_id"]).first()
        if user:
            flask_session["user_role"] = user.role
    if flask_session.get("user_role") not in ("manager", "admin"):
        return jsonify({"error": "forbidden"}), 403


@manager_bp.route("/teams", methods=["GET"])
def list_teams():
    from app import get_db
    from models import Team
    db = get_db()
    teams = db.query(Team).all()
    return jsonify([{"id": t.id, "name": t.name, "user_count": len(t.users)} for t in teams])


@manager_bp.route("/users", methods=["GET"])
def list_team_users():
    from app import get_db
    db = get_db()
    team_name = request.args.get("team")
    if team_name:
        team = db.query(Team).filter_by(name=team_name).first()
        if team:
            users = db.query(User).filter(User.role == "user", User.is_active == True, User.team_id == team.id).all()
        else:
            users = []
    else:
        users = db.query(User).filter(User.role == "user", User.is_active == True).all()
    return jsonify([_user_summary(db, u) for u in users])


@manager_bp.route("/users", methods=["POST"])
def create_user():
    from app import get_db
    db = get_db()
    me = current_user(db)
    data = request.json or {}
    username = data.get("username", "").strip()
    password = data.get("password", "changeme")

    if not username:
        return jsonify({"error": "username required"}), 400
    if db.query(User).filter_by(username=username).first():
        return jsonify({"error": "username taken"}), 409

    user = User(username=username, role="user", team_id=data.get("team_id", me.team_id),
                must_change_password=True, created_by=me.id)
    user.set_password(password)
    db.add(user)
    db.commit()
    audit(db, me.id, "user.created", target_user_id=user.id, detail=f"user:{username}")
    return jsonify({"id": user.id, "username": user.username, "api_key": user.api_key}), 201


@manager_bp.route("/team", methods=["GET"])
def team_aggregate():
    """Aggregate metrics, optionally filtered by team name."""
    from app import get_db
    db = get_db()
    team_name = request.args.get("team")
    if team_name:
        team = db.query(Team).filter_by(name=team_name).first()
        if team:
            users = db.query(User).filter(User.role == "user", User.is_active == True, User.team_id == team.id).all()
        else:
            users = []
    else:
        users = db.query(User).filter(User.role == "user", User.is_active == True).all()
    return jsonify(_aggregate(db, users, request.args))


@manager_bp.route("/all", methods=["GET"])
def all_aggregate():
    """Cross-team aggregate (all users)."""
    from app import get_db
    db = get_db()
    users = db.query(User).filter_by(is_active=True).filter(User.role == "user").all()
    return jsonify(_aggregate(db, users, request.args))


@manager_bp.route("/user/<int:user_id>", methods=["GET"])
def user_detail(user_id):
    """Individual user metrics (manager can view own team, admin can view all)."""
    from app import get_db
    db = get_db()
    me = current_user(db)
    target = db.query(User).get(user_id)
    if not target:
        return jsonify({"error": "not found"}), 404
    if me.role != "admin" and target.team_id != me.team_id:
        return jsonify({"error": "forbidden"}), 403

    dt_from = request.args.get("from")
    dt_to = request.args.get("to")
    q = db.query(Session).filter_by(user_id=target.id)
    if dt_from:
        from datetime import datetime
        q = q.filter(Session.start_time >= datetime.strptime(dt_from, "%Y-%m-%d"))
    if dt_to:
        from datetime import datetime
        q = q.filter(Session.start_time <= datetime.strptime(dt_to, "%Y-%m-%d").replace(hour=23, minute=59))
    sessions = q.order_by(Session.start_time.desc()).limit(50).all()

    session_ids = [s.id for s in sessions]
    all_mets = db.query(Metric).filter(Metric.session_id.in_(session_ids)).all() if session_ids else []
    mets_by_id = {}
    for m in all_mets:
        mets_by_id.setdefault(m.session_id, {})[m.key] = m.value

    avg_score = db.query(func.avg(Metric.value)).join(Session).filter(
        Session.user_id == target.id, Metric.key == "practice_score").scalar() or 0

    timeline = []
    for s in sessions:
        sm = mets_by_id.get(s.id, {})
        timeline.append({
            "date": s.start_time.isoformat() if s.start_time else "",
            "title": s.task_summary or "", "domain": s.domain or "general",
            "score": sm.get("practice_score", 0), "duration": sm.get("total_duration_secs", 0),
            "loops": sm.get("failure_loops", 0),
        })

    return jsonify({
        "user": {"id": target.id, "username": target.username, "team": target.team.name if target.team else None},
        "avg_score": round(avg_score), "total_sessions": len(session_ids),
        "timeline": timeline,
    })


def _aggregate(db, users, args):
    user_ids = [u.id for u in users]
    if not user_ids:
        return {"users": [], "summary": {"total_users": 0, "total_sessions": 0, "avg_score": 0, "avg_duration_secs": 0, "total_failure_loops": 0}}

    total = db.query(Session).filter(Session.user_id.in_(user_ids)).count()
    avg_score = db.query(func.avg(Metric.value)).join(Session).filter(
        Session.user_id.in_(user_ids), Metric.key == "practice_score").scalar() or 0
    avg_dur = db.query(func.avg(Metric.value)).join(Session).filter(
        Session.user_id.in_(user_ids), Metric.key == "total_duration_secs").scalar() or 0
    total_loops = db.query(func.sum(Metric.value)).join(Session).filter(
        Session.user_id.in_(user_ids), Metric.key == "failure_loops").scalar() or 0

    user_summaries = [_user_summary(db, u) for u in users]

    return {
        "summary": {
            "total_users": len(user_ids), "total_sessions": total,
            "avg_score": round(avg_score), "avg_duration_secs": round(avg_dur, 1),
            "total_failure_loops": int(total_loops),
        },
        "users": user_summaries,
    }


def _user_summary(db, user):
    count = db.query(Session).filter_by(user_id=user.id).count()
    avg_score = db.query(func.avg(Metric.value)).join(Session).filter(
        Session.user_id == user.id, Metric.key == "practice_score").scalar() or 0
    return {"id": user.id, "username": user.username, "team": user.team.name if user.team else None,
            "sessions": count, "avg_score": round(avg_score)}
