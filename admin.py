"""Admin routes: team and user management."""
from flask import Blueprint, request, jsonify, session
from models import User, Team, AuditLog
from auth import require_auth, require_role, require_password_changed, audit, current_user

admin_bp = Blueprint("admin", __name__, url_prefix="/api/admin")


@admin_bp.before_request
def before():
    from flask import session as flask_session
    if not flask_session.get("user_id"):
        return jsonify({"error": "unauthorized"}), 401
    if flask_session.get("must_change_password"):
        return jsonify({"error": "password_change_required"}), 403
    # Ensure role is in session (handles old cookies)
    if not flask_session.get("user_role"):
        from app import get_db
        db = get_db()
        user = db.query(User).filter_by(id=flask_session["user_id"]).first()
        if user:
            flask_session["user_role"] = user.role
    if flask_session.get("user_role") != "admin":
        return jsonify({"error": "forbidden"}), 403


@admin_bp.route("/teams", methods=["GET"])
def list_teams():
    from app import get_db
    db = get_db()
    teams = db.query(Team).all()
    return jsonify([{"id": t.id, "name": t.name, "user_count": len(t.users)} for t in teams])


@admin_bp.route("/teams", methods=["POST"])
def create_team():
    from app import get_db
    db = get_db()
    name = (request.json or {}).get("name", "").strip()
    if not name:
        return jsonify({"error": "name required"}), 400
    if db.query(Team).filter_by(name=name).first():
        return jsonify({"error": "team already exists"}), 409
    team = Team(name=name)
    db.add(team)
    db.commit()
    audit(db, session["user_id"], "team.created", detail=name)
    return jsonify({"id": team.id, "name": team.name}), 201


@admin_bp.route("/users", methods=["GET"])
def list_users():
    from app import get_db
    db = get_db()
    q = db.query(User)
    username = request.args.get("username")
    role = request.args.get("role")
    team = request.args.get("team")
    active = request.args.get("active")
    if username:
        q = q.filter(User.username.ilike(f"%{username}%"))
    if role:
        q = q.filter(User.role == role)
    if team:
        t = db.query(Team).filter_by(name=team).first()
        q = q.filter(User.team_id == (t.id if t else -1))
    if active == "true":
        q = q.filter(User.is_active == True)
    elif active == "false":
        q = q.filter(User.is_active == False)
    return jsonify([_user_dict(u) for u in q.all()])


@admin_bp.route("/users", methods=["POST"])
def create_user():
    from app import get_db
    db = get_db()
    data = request.json or {}
    username = data.get("username", "").strip()
    role = data.get("role", "user")
    team_id = data.get("team_id")
    password = data.get("password", "changeme")

    if not username:
        return jsonify({"error": "username required"}), 400
    if role not in ("user", "manager"):
        return jsonify({"error": "role must be user or manager"}), 400
    if db.query(User).filter_by(username=username).first():
        return jsonify({"error": "username taken"}), 409

    user = User(username=username, role=role, team_id=team_id,
                must_change_password=True, created_by=session["user_id"])
    user.set_password(password)
    db.add(user)
    db.commit()
    audit(db, session["user_id"], "user.created", target_user_id=user.id, detail=f"{role}:{username}")
    return jsonify(_user_dict(user)), 201


@admin_bp.route("/users/<int:user_id>", methods=["PUT"])
def update_user(user_id):
    from app import get_db
    db = get_db()
    user = db.query(User).get(user_id)
    if not user:
        return jsonify({"error": "not found"}), 404
    data = request.json or {}
    if "is_active" in data:
        user.is_active = data["is_active"]
    if "role" in data and data["role"] in ("user", "manager"):
        user.role = data["role"]
    if "team_id" in data:
        user.team_id = data["team_id"]
    if "reset_password" in data:
        user.set_password(data["reset_password"])
        user.must_change_password = True
    db.commit()
    audit(db, session["user_id"], "user.updated", target_user_id=user_id, detail=str(data.keys()))
    return jsonify(_user_dict(user))


@admin_bp.route("/audit", methods=["GET"])
def audit_log():
    from app import get_db
    db = get_db()
    logs = db.query(AuditLog).order_by(AuditLog.created_at.desc()).limit(100).all()
    return jsonify([{"id": l.id, "user_id": l.user_id, "action": l.action,
                     "target_user_id": l.target_user_id, "detail": l.detail,
                     "date": l.created_at.isoformat() if l.created_at else ""} for l in logs])


def _user_dict(u):
    return {"id": u.id, "username": u.username, "role": u.role,
            "team_id": u.team_id, "team_name": u.team.name if u.team else None,
            "is_active": u.is_active, "must_change_password": u.must_change_password,
            "api_key": u.api_key, "created_at": u.created_at.isoformat() if u.created_at else ""}
