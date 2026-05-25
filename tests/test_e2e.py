"""End-to-end tests: full user flows through the Flask app."""
import sys
import os
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import app, get_db


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_path = str(tmp_path / "test.db")
    monkeypatch.setenv("COACH_DB", db_path)
    # Reset global DB
    import app as app_module
    app_module._db = None
    app_module.DB_PATH = db_path
    app.config["TESTING"] = True
    app.config["SECRET_KEY"] = "test-secret"
    with app.test_client() as c:
        with app.app_context():
            app_module.get_db()
        yield c


def login(client, username, password):
    return client.post("/api/auth/login", json={"username": username, "password": password})


def change_password(client, new_pw):
    return client.post("/api/auth/change-password", json={"new_password": new_pw})


# --- Auth Flow ---

class TestAuthFlow:
    def test_unauthenticated_redirect(self, client):
        r = client.get("/")
        assert r.status_code == 302  # redirect to login

    def test_unauthenticated_api(self, client):
        r = client.get("/api/dashboard")
        assert r.status_code == 401

    def test_login_wrong_password(self, client):
        r = login(client, "admin", "wrong")
        assert r.status_code == 401

    def test_login_success(self, client):
        r = login(client, "admin", "admin123")
        assert r.status_code == 200
        data = r.get_json()
        assert data["role"] == "admin"
        assert data["must_change_password"] is True

    def test_must_change_password_blocks_api(self, client):
        login(client, "admin", "admin123")
        r = client.get("/api/dashboard")
        assert r.status_code == 403
        assert r.get_json()["error"] == "password_change_required"

    def test_change_password_too_short(self, client):
        login(client, "admin", "admin123")
        r = change_password(client, "abc")
        assert r.status_code == 400

    def test_change_password_success(self, client):
        login(client, "admin", "admin123")
        r = change_password(client, "newsecure123")
        assert r.status_code == 200
        # Now dashboard works
        r = client.get("/api/dashboard")
        assert r.status_code == 200

    def test_logout(self, client):
        login(client, "admin", "admin123")
        change_password(client, "newsecure123")
        r = client.post("/api/auth/logout")
        assert r.status_code == 200
        r = client.get("/api/dashboard")
        assert r.status_code == 401

    def test_me_endpoint(self, client):
        login(client, "admin", "admin123")
        change_password(client, "newsecure123")
        r = client.get("/api/auth/me")
        assert r.status_code == 200
        assert r.get_json()["username"] == "admin"
        assert r.get_json()["role"] == "admin"


# --- Admin Flow ---

class TestAdminFlow:
    def _admin_login(self, client):
        login(client, "admin", "admin123")
        change_password(client, "secure123")

    def test_create_team(self, client):
        self._admin_login(client)
        r = client.post("/api/admin/teams", json={"name": "Platform"})
        assert r.status_code == 201
        assert r.get_json()["name"] == "Platform"

    def test_create_team_duplicate(self, client):
        self._admin_login(client)
        client.post("/api/admin/teams", json={"name": "Platform"})
        r = client.post("/api/admin/teams", json={"name": "Platform"})
        assert r.status_code == 409

    def test_list_teams(self, client):
        self._admin_login(client)
        client.post("/api/admin/teams", json={"name": "T1"})
        client.post("/api/admin/teams", json={"name": "T2"})
        r = client.get("/api/admin/teams")
        assert len(r.get_json()) == 2

    def test_create_user(self, client):
        self._admin_login(client)
        client.post("/api/admin/teams", json={"name": "Dev"})
        r = client.post("/api/admin/users", json={
            "username": "dev1", "role": "user", "team_id": 1, "password": "temp123"
        })
        assert r.status_code == 201
        data = r.get_json()
        assert data["username"] == "dev1"
        assert data["role"] == "user"
        assert data["api_key"] is not None
        assert data["must_change_password"] is True

    def test_create_manager(self, client):
        self._admin_login(client)
        client.post("/api/admin/teams", json={"name": "Dev"})
        r = client.post("/api/admin/users", json={
            "username": "mgr1", "role": "manager", "team_id": 1, "password": "temp123"
        })
        assert r.status_code == 201
        assert r.get_json()["role"] == "manager"

    def test_create_user_duplicate(self, client):
        self._admin_login(client)
        client.post("/api/admin/users", json={"username": "dup", "role": "user", "password": "x"})
        r = client.post("/api/admin/users", json={"username": "dup", "role": "user", "password": "x"})
        assert r.status_code == 409

    def test_create_user_invalid_role(self, client):
        self._admin_login(client)
        r = client.post("/api/admin/users", json={"username": "x", "role": "admin", "password": "x"})
        assert r.status_code == 400

    def test_update_user(self, client):
        self._admin_login(client)
        client.post("/api/admin/users", json={"username": "u1", "role": "user", "password": "x"})
        r = client.put("/api/admin/users/2", json={"is_active": False})
        assert r.status_code == 200
        assert r.get_json()["is_active"] is False

    def test_reset_password(self, client):
        self._admin_login(client)
        client.post("/api/admin/users", json={"username": "u1", "role": "user", "password": "old"})
        r = client.put("/api/admin/users/2", json={"reset_password": "newtemp"})
        assert r.status_code == 200
        assert r.get_json()["must_change_password"] is True

    def test_audit_log(self, client):
        self._admin_login(client)
        client.post("/api/admin/teams", json={"name": "T"})
        client.post("/api/admin/users", json={"username": "u", "role": "user", "password": "p"})
        r = client.get("/api/admin/audit")
        assert r.status_code == 200
        actions = [l["action"] for l in r.get_json()]
        assert "team.created" in actions
        assert "user.created" in actions


# --- Manager Flow ---

class TestManagerFlow:
    def _setup_manager(self, client):
        # Admin creates team + manager
        login(client, "admin", "admin123")
        change_password(client, "secure123")
        client.post("/api/admin/teams", json={"name": "Backend"})
        client.post("/api/admin/users", json={"username": "mgr", "role": "manager", "team_id": 1, "password": "m123"})
        client.post("/api/admin/users", json={"username": "dev1", "role": "user", "team_id": 1, "password": "d123"})
        client.post("/api/auth/logout")
        # Login as manager
        login(client, "mgr", "m123")
        change_password(client, "mgrnew123")

    def test_manager_create_user(self, client):
        self._setup_manager(client)
        r = client.post("/api/manager/users", json={"username": "dev2", "password": "d2"})
        assert r.status_code == 201
        assert r.get_json()["username"] == "dev2"

    def test_manager_list_team(self, client):
        self._setup_manager(client)
        r = client.get("/api/manager/users")
        assert r.status_code == 200
        users = r.get_json()
        usernames = [u["username"] for u in users]
        assert "dev1" in usernames

    def test_manager_team_aggregate(self, client):
        self._setup_manager(client)
        r = client.get("/api/manager/team")
        assert r.status_code == 200
        assert "summary" in r.get_json()

    def test_manager_all_view(self, client):
        self._setup_manager(client)
        r = client.get("/api/manager/all")
        assert r.status_code == 200
        assert "summary" in r.get_json()

    def test_manager_cannot_access_admin(self, client):
        self._setup_manager(client)
        r = client.get("/api/admin/users")
        assert r.status_code == 403


# --- User Flow ---

class TestUserFlow:
    def _setup_user(self, client):
        login(client, "admin", "admin123")
        change_password(client, "secure123")
        client.post("/api/admin/teams", json={"name": "T"})
        client.post("/api/admin/users", json={"username": "usr", "role": "user", "team_id": 1, "password": "u123"})
        client.post("/api/auth/logout")
        login(client, "usr", "u123")
        change_password(client, "usrnew123")

    def test_user_dashboard(self, client):
        self._setup_user(client)
        r = client.get("/api/dashboard")
        assert r.status_code == 200
        data = r.get_json()
        assert data["summary"]["total_sessions"] == 0

    def test_user_cannot_access_admin(self, client):
        self._setup_user(client)
        r = client.get("/api/admin/users")
        assert r.status_code == 403

    def test_user_cannot_access_manager(self, client):
        self._setup_user(client)
        r = client.get("/api/manager/team")
        assert r.status_code == 403

    def test_user_trends_empty(self, client):
        self._setup_user(client)
        r = client.get("/api/trends")
        assert r.status_code == 200

    def test_user_gamification(self, client):
        self._setup_user(client)
        r = client.get("/api/gamification")
        assert r.status_code == 200
        assert "badges" in r.get_json()


# --- Data Submission ---

class TestSubmission:
    def _get_api_key(self, client):
        login(client, "admin", "admin123")
        change_password(client, "secure123")
        client.post("/api/admin/teams", json={"name": "T"})
        r = client.post("/api/admin/users", json={"username": "sub", "role": "user", "team_id": 1, "password": "s"})
        return r.get_json()["api_key"]

    def test_submit_no_key(self, client):
        r = client.post("/api/submit", json={"sessions": []})
        assert r.status_code == 401

    def test_submit_invalid_key(self, client):
        r = client.post("/api/submit", json={"sessions": []}, headers={"X-API-Key": "invalid"})
        assert r.status_code == 401

    def test_submit_empty(self, client):
        key = self._get_api_key(client)
        r = client.post("/api/submit", json={"sessions": []}, headers={"X-API-Key": key})
        assert r.status_code == 200
        assert r.get_json()["ingested"] == 0

    def test_submit_session(self, client):
        key = self._get_api_key(client)
        session_data = {
            "conversation_id": "conv-001",
            "cwd": "/home/user/project",
            "created_ms": 1716199200000,
            "updated_ms": 1716199500000,
            "data": {
                "history": [
                    {"user": {"content": {"Prompt": {"prompt": "Fix bug"}}},
                     "assistant": {"Response": {"content": "```python\nprint('fixed')\n```"}}},
                ],
                "model_info": {"model_id": "claude-sonnet"},
                "user_turn_metadata": {"requests": []},
            }
        }
        r = client.post("/api/submit", json={"sessions": [session_data]}, headers={"X-API-Key": key})
        assert r.status_code == 200
        assert r.get_json()["ingested"] == 1

    def test_submit_duplicate_skipped(self, client):
        key = self._get_api_key(client)
        session_data = {
            "conversation_id": "conv-002", "cwd": "/tmp", "created_ms": 1716199200000,
            "updated_ms": 1716199500000,
            "data": {"history": [{"user": {"content": {"Prompt": {"prompt": "hi"}}},
                                  "assistant": {"Response": {"content": "hello"}}}],
                     "model_info": {}, "user_turn_metadata": {"requests": []}},
        }
        client.post("/api/submit", json={"sessions": [session_data]}, headers={"X-API-Key": key})
        # Submit again — should update, not duplicate
        r = client.post("/api/submit", json={"sessions": [session_data]}, headers={"X-API-Key": key})
        assert r.status_code == 200

    def test_submitted_data_visible_in_dashboard(self, client):
        key = self._get_api_key(client)
        session_data = {
            "conversation_id": "conv-003", "cwd": "/project", "created_ms": 1716199200000,
            "updated_ms": 1716199500000,
            "data": {"history": [{"user": {"content": {"Prompt": {"prompt": "build it"}}},
                                  "assistant": {"Response": {"content": "done"}}}],
                     "model_info": {"model_id": "test-model"}, "user_turn_metadata": {"requests": []}},
        }
        client.post("/api/submit", json={"sessions": [session_data]}, headers={"X-API-Key": key})
        # Login as that user
        client.post("/api/auth/logout")
        login(client, "sub", "s")
        change_password(client, "subnew123")
        r = client.get("/api/dashboard")
        assert r.status_code == 200
        assert r.get_json()["summary"]["total_sessions"] == 1
