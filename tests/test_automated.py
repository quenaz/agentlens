"""Automated tests: parser, submit agent logic, and integration scenarios."""
import sys
import os
import json
import sqlite3
import pytest
from pathlib import Path
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from parser import _parse_conversation, _classify_domain, _clean_title, _extract_code_blocks, _extract_prompt


# --- Parser Tests ---

class TestParser:
    def test_parse_conversation_minimal(self):
        data = {
            "history": [
                {"user": {"content": {"Prompt": {"prompt": "Hello"}}},
                 "assistant": {"Response": {"content": "Hi there"}}},
            ],
            "model_info": {"model_id": "claude-sonnet-4"},
            "user_turn_metadata": {"requests": []},
        }
        result = _parse_conversation(data, "conv-1", "/home/user", 1716199200000, 1716199500000)
        assert result["session_id"] == "conv-1"
        assert result["cwd"] == "/home/user"
        assert result["model"] == "claude-sonnet-4"
        assert len(result["turns"]) == 1
        assert result["turns"][0]["prompt_text"] == "Hello"
        assert result["turns"][0]["is_tool_use"] is False

    def test_parse_conversation_with_tools(self):
        data = {
            "history": [
                {"user": {"content": {"Prompt": {"prompt": "Read file"}}},
                 "assistant": {"ToolUse": {"tool_name": "fs_read", "content": ""}}},
                {"user": {"content": {"Prompt": {"prompt": ""}}},
                 "assistant": {"Response": {"content": "Here's the file content"}}},
            ],
            "model_info": {}, "user_turn_metadata": {"requests": []},
        }
        result = _parse_conversation(data, "conv-2", "/tmp", None, None)
        assert result["turns"][0]["is_tool_use"] is True
        assert result["turns"][0]["tool_name"] == "fs_read"
        assert result["turns"][1]["is_tool_use"] is False

    def test_parse_conversation_code_blocks(self):
        data = {
            "history": [
                {"user": {"content": {"Prompt": {"prompt": "Write code"}}},
                 "assistant": {"Response": {"content": "```python\ndef hello():\n    pass\n```\n\n```sql\nSELECT 1;\n```"}}},
            ],
            "model_info": {}, "user_turn_metadata": {"requests": []},
        }
        result = _parse_conversation(data, "conv-3", "/tmp", None, None)
        assert len(result["code_blocks"]) == 2
        langs = [lang for lang, _ in result["code_blocks"]]
        assert "python" in langs
        assert "sql" in langs

    def test_classify_domain(self):
        assert _classify_domain("/home/user/bscs/database/upgrade", "fix sql") == "database"
        assert _classify_domain("/home/user/bscs/batch/src/bch", "billing") == "batch"
        assert _classify_domain("/home/user/tests/robot", "test case") == "testing"
        assert _classify_domain("/home/user/bscs/cms/src", "wsi fix") == "cms"
        assert _classify_domain("/home/user/docker", "container") == "container"
        assert _classify_domain("/home/user/.kiro", "config") == "config"
        assert _classify_domain("/home/user/ideas/coach", "dashboard") == "tooling"
        assert _classify_domain("/home/user/random", "something") == "general"

    def test_clean_title_noise(self):
        assert _clean_title("⚠ 3 of 5 mcp servers failed") == "(startup/config)"
        assert _clean_title("○ memory server starting") == "(startup/config)"
        assert _clean_title("") == "(untitled)"

    def test_clean_title_normal(self):
        assert _clean_title("Fix the billing bug") == "Fix the billing bug"
        assert _clean_title("  spaces  ") == "spaces"

    def test_extract_prompt(self):
        assert _extract_prompt({"Prompt": {"prompt": "hello"}}) == "hello"
        assert _extract_prompt({"Prompt": {}}) == ""
        assert _extract_prompt({}) == ""
        assert _extract_prompt("not a dict") == ""

    def test_extract_code_blocks(self):
        text = "```python\nprint('hi')\n```\nsome text\n```bash\necho hi\n```"
        blocks = _extract_code_blocks(text)
        assert len(blocks) == 2
        langs = [b[0] for b in blocks]
        assert "python" in langs
        assert "bash" in langs

    def test_extract_code_blocks_empty(self):
        assert _extract_code_blocks("") == []
        assert _extract_code_blocks("no code here") == []


# --- Submit Agent Logic Tests ---

class TestSubmitAgent:
    def test_state_file(self, tmp_path, monkeypatch):
        monkeypatch.setattr("submit_agent.STATE_FILE", tmp_path / ".coach_last_submit")
        from submit_agent import get_last_submit_ms, save_last_submit_ms
        assert get_last_submit_ms() == 0
        save_last_submit_ms(1716199500000)
        assert get_last_submit_ms() == 1716199500000

    def test_read_sessions_no_db(self, tmp_path, monkeypatch):
        monkeypatch.setattr("submit_agent.KIRO_DB", tmp_path / "nonexistent.db")
        from submit_agent import read_sessions
        assert read_sessions() == []

    def test_read_sessions_from_db(self, tmp_path, monkeypatch):
        db_path = tmp_path / "kiro.db"
        conn = sqlite3.connect(str(db_path))
        conn.execute("""CREATE TABLE conversations_v2 (
            conversation_id TEXT, key TEXT, value TEXT, created_at INTEGER, updated_at INTEGER)""")
        test_data = json.dumps({"history": [], "model_info": {}, "user_turn_metadata": {}})
        conn.execute("INSERT INTO conversations_v2 VALUES (?, ?, ?, ?, ?)",
                     ("conv-1", "/tmp", test_data, 1000, 2000))
        conn.commit()
        conn.close()

        monkeypatch.setattr("submit_agent.KIRO_DB", db_path)
        from submit_agent import read_sessions
        sessions = read_sessions()
        assert len(sessions) == 1
        assert sessions[0]["conversation_id"] == "conv-1"

    def test_read_sessions_since(self, tmp_path, monkeypatch):
        db_path = tmp_path / "kiro.db"
        conn = sqlite3.connect(str(db_path))
        conn.execute("""CREATE TABLE conversations_v2 (
            conversation_id TEXT, key TEXT, value TEXT, created_at INTEGER, updated_at INTEGER)""")
        test_data = json.dumps({"history": [], "model_info": {}, "user_turn_metadata": {}})
        conn.execute("INSERT INTO conversations_v2 VALUES (?, ?, ?, ?, ?)",
                     ("old", "/tmp", test_data, 1000, 1500))
        conn.execute("INSERT INTO conversations_v2 VALUES (?, ?, ?, ?, ?)",
                     ("new", "/tmp", test_data, 2000, 2500))
        conn.commit()
        conn.close()

        monkeypatch.setattr("submit_agent.KIRO_DB", db_path)
        from submit_agent import read_sessions
        sessions = read_sessions(since_ms=1600)
        assert len(sessions) == 1
        assert sessions[0]["conversation_id"] == "new"


# --- Integration: Full Submit + Query Cycle ---

class TestIntegration:
    @pytest.fixture
    def client(self, tmp_path, monkeypatch):
        db_path = str(tmp_path / "coach.db")
        monkeypatch.setenv("COACH_DB", db_path)
        from app import app
        import app as app_module
        app_module._db = None
        app_module.DB_PATH = db_path
        app.config["TESTING"] = True
        app.config["SECRET_KEY"] = "test"
        with app.test_client() as c:
            with app.app_context():
                app_module.get_db()
            yield c

    def _setup_user_with_key(self, client):
        client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
        client.post("/api/auth/change-password", json={"new_password": "secure123"})
        client.post("/api/admin/teams", json={"name": "T"})
        r = client.post("/api/admin/users", json={"username": "dev", "role": "user", "team_id": 1, "password": "d"})
        return r.get_json()["api_key"]

    def test_full_cycle_submit_and_view(self, client):
        """Submit sessions via API key, then verify they appear in user's dashboard."""
        key = self._setup_user_with_key(client)

        # Submit 3 sessions
        for i in range(3):
            session_data = {
                "conversation_id": f"cycle-{i}", "cwd": "/project",
                "created_ms": 1716199200000 + i * 600000,
                "updated_ms": 1716199500000 + i * 600000,
                "data": {
                    "history": [
                        {"user": {"content": {"Prompt": {"prompt": f"Task {i}"}}},
                         "assistant": {"Response": {"content": f"```python\nresult_{i} = True\n```"}}},
                        {"user": {"content": {"Prompt": {"prompt": ""}}},
                         "assistant": {"ToolUse": {"tool_name": "fs_write", "content": ""}}},
                    ],
                    "model_info": {"model_id": "claude-sonnet"},
                    "user_turn_metadata": {"requests": [
                        {"request_start_timestamp_ms": 1716199200000 + i * 600000,
                         "stream_end_timestamp_ms": 1716199320000 + i * 600000,
                         "context_usage_percentage": 15 + i * 5}
                    ]},
                }
            }
            r = client.post("/api/submit", json={"sessions": [session_data]}, headers={"X-API-Key": key})
            assert r.status_code == 200

        # Login as user and check dashboard
        client.post("/api/auth/logout")
        client.post("/api/auth/login", json={"username": "dev", "password": "d"})
        client.post("/api/auth/change-password", json={"new_password": "devnew"})

        r = client.get("/api/dashboard")
        data = r.get_json()
        assert data["summary"]["total_sessions"] == 3
        assert data["summary"]["avg_score"] > 0
        assert len(data["timeline"]) == 3

        # Check trends
        r = client.get("/api/trends")
        trends = r.get_json()
        assert len(trends.get("dates", [])) == 3

        # Check gamification
        r = client.get("/api/gamification")
        gam = r.get_json()
        assert "badges" in gam
        assert "streaks" in gam

    def test_manager_sees_submitted_data(self, client):
        """Manager can see user's submitted data in team view."""
        # Setup
        client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
        client.post("/api/auth/change-password", json={"new_password": "secure123"})
        client.post("/api/admin/teams", json={"name": "Team1"})
        client.post("/api/admin/users", json={"username": "mgr", "role": "manager", "team_id": 1, "password": "m"})
        r = client.post("/api/admin/users", json={"username": "worker", "role": "user", "team_id": 1, "password": "w"})
        worker_key = r.get_json()["api_key"]

        # Submit data as worker
        session_data = {
            "conversation_id": "mgr-test-1", "cwd": "/work", "created_ms": 1716199200000,
            "updated_ms": 1716199500000,
            "data": {"history": [{"user": {"content": {"Prompt": {"prompt": "do work"}}},
                                  "assistant": {"Response": {"content": "done"}}}],
                     "model_info": {}, "user_turn_metadata": {"requests": []}},
        }
        client.post("/api/submit", json={"sessions": [session_data]}, headers={"X-API-Key": worker_key})

        # Login as manager
        client.post("/api/auth/logout")
        client.post("/api/auth/login", json={"username": "mgr", "password": "m"})
        client.post("/api/auth/change-password", json={"new_password": "mgrnew"})

        # Check team view
        r = client.get("/api/manager/users")
        users = r.get_json()
        worker_entry = next((u for u in users if u["username"] == "worker"), None)
        assert worker_entry is not None
        assert worker_entry["sessions"] == 1

        # Check user detail
        r = client.get(f"/api/manager/user/{worker_entry['id']}")
        assert r.status_code == 200
        assert r.get_json()["total_sessions"] == 1
