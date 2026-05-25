"""Authentication: login, logout, password change, route decorators."""
from functools import wraps
from flask import session, request, jsonify, redirect, url_for
from models import User, AuditLog


def current_user(db_session):
    """Get logged-in user from Flask session."""
    uid = session.get("user_id")
    if not uid:
        return None
    return db_session.query(User).filter_by(id=uid, is_active=True).first()


def require_auth(f):
    """Decorator: must be logged in."""
    @wraps(f)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            if request.is_json or request.path.startswith("/api/"):
                return jsonify({"error": "unauthorized"}), 401
            return redirect(url_for("login_page"))
        return f(*args, **kwargs)
    return wrapped


def require_role(*roles):
    """Decorator: must have one of the specified roles."""
    def decorator(f):
        @wraps(f)
        def wrapped(*args, **kwargs):
            if not session.get("user_id"):
                return jsonify({"error": "unauthorized"}), 401
            if session.get("user_role") not in roles:
                return jsonify({"error": "forbidden"}), 403
            return f(*args, **kwargs)
        return wrapped
    return decorator


def require_password_changed(f):
    """Decorator: block access if password must be changed."""
    @wraps(f)
    def wrapped(*args, **kwargs):
        if session.get("must_change_password"):
            if request.is_json or request.path.startswith("/api/"):
                return jsonify({"error": "password_change_required"}), 403
            return redirect(url_for("login_page"))
        return f(*args, **kwargs)
    return wrapped


def authenticate_api_key(db_session):
    """Authenticate via X-API-Key header (for submit agent)."""
    key = request.headers.get("X-API-Key")
    if not key:
        return None
    return db_session.query(User).filter_by(api_key=key, is_active=True).first()


def audit(db_session, user_id, action, target_user_id=None, detail=None):
    """Write an audit log entry."""
    db_session.add(AuditLog(
        user_id=user_id, action=action,
        target_user_id=target_user_id, detail=detail
    ))
    db_session.commit()
