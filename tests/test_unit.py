"""Unit tests for models, analyzer, rules, gamification."""
import sys
import os
import pytest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from models import init_db, User, Team, Session, Metric, Badge, Streak, AuditLog, Base
from analyzer import compute_session_metrics, compute_practice_score, detect_anti_patterns, discover_skills, compute_daily_activity
from rules import get_all_rules
from gamification import check_badges, update_streaks, generate_challenge, _has_consecutive


@pytest.fixture
def db(tmp_path):
    db_path = str(tmp_path / "test.db")
    session = init_db(db_path)
    yield session
    session.close()


@pytest.fixture
def sample_session():
    return {
        "session_id": "test-001",
        "cwd": "/home/user/project",
        "created_at": "2026-05-20T10:00:00+00:00",
        "updated_at": "2026-05-20T10:05:00+00:00",
        "title": "Fix billing bug",
        "domain": "batch",
        "model": "claude-sonnet",
        "turns": [
            {"timestamp": "", "prompt_length": 50, "prompt_text": "Fix the billing calculation", "is_tool_use": False, "tool_name": ""},
            {"timestamp": "", "prompt_length": 0, "prompt_text": "", "is_tool_use": True, "tool_name": "fs_read"},
            {"timestamp": "", "prompt_length": 0, "prompt_text": "", "is_tool_use": True, "tool_name": "code"},
            {"timestamp": "", "prompt_length": 0, "prompt_text": "", "is_tool_use": True, "tool_name": "fs_write"},
            {"timestamp": "", "prompt_length": 0, "prompt_text": "", "is_tool_use": True, "tool_name": "execute_bash"},
            {"timestamp": "", "prompt_length": 30, "prompt_text": "Looks good, commit it", "is_tool_use": False, "tool_name": ""},
        ],
        "requests": [
            {"request_start_timestamp_ms": 1716199200000, "stream_end_timestamp_ms": 1716199500000, "context_usage_percentage": 25},
        ],
        "num_history_turns": 6,
        "code_blocks": [("python", 500), ("sql", 200)],
        "user_prompts": ["Fix the billing calculation", "Looks good, commit it"],
    }


# --- Model Tests ---

class TestModels:
    def test_admin_seeded(self, db):
        admin = db.query(User).filter_by(username="admin").first()
        assert admin is not None
        assert admin.role == "admin"
        assert admin.must_change_password is True

    def test_admin_password(self, db):
        admin = db.query(User).filter_by(username="admin").first()
        assert admin.check_password("admin123")
        assert not admin.check_password("wrong")

    def test_set_password(self, db):
        admin = db.query(User).filter_by(username="admin").first()
        admin.set_password("newpass")
        assert admin.check_password("newpass")
        assert not admin.check_password("admin123")

    def test_create_team(self, db):
        team = Team(name="Backend")
        db.add(team)
        db.commit()
        assert team.id is not None
        assert db.query(Team).filter_by(name="Backend").first() is not None

    def test_create_user_with_team(self, db):
        team = Team(name="QA")
        db.add(team)
        db.commit()
        user = User(username="dev1", role="user", team_id=team.id)
        user.set_password("test123")
        db.add(user)
        db.commit()
        assert user.api_key is not None
        assert len(user.api_key) == 64
        assert user.team.name == "QA"

    def test_user_api_key_unique(self, db):
        u1 = User(username="u1", role="user")
        u1.set_password("p1")
        u2 = User(username="u2", role="user")
        u2.set_password("p2")
        db.add_all([u1, u2])
        db.commit()
        assert u1.api_key != u2.api_key

    def test_audit_log(self, db):
        admin = db.query(User).filter_by(username="admin").first()
        db.add(AuditLog(user_id=admin.id, action="test.action", detail="test detail"))
        db.commit()
        log = db.query(AuditLog).first()
        assert log.action == "test.action"
        assert log.detail == "test detail"


# --- Analyzer Tests ---

class TestAnalyzer:
    def test_compute_metrics(self, sample_session):
        m = compute_session_metrics(sample_session)
        assert m["num_user_turns"] == 2
        assert m["num_tool_turns"] == 4
        assert m["num_total_turns"] == 6
        assert m["total_code_chars"] == 700
        assert m["num_languages"] == 2
        assert m["primary_language"] == "python"
        assert m["unique_tools"] == 4
        assert m["failure_loops"] == 0

    def test_compute_metrics_duration_from_requests(self, sample_session):
        m = compute_session_metrics(sample_session)
        assert m["total_duration_secs"] == 300.0  # 500000 - 200000 ms = 300s

    def test_compute_metrics_empty_session(self):
        empty = {"session_id": "x", "turns": [], "requests": [], "code_blocks": [],
                 "user_prompts": [], "created_at": "", "updated_at": ""}
        m = compute_session_metrics(empty)
        assert m["num_total_turns"] == 0
        assert m["total_code_chars"] == 0
        assert m["failure_loops"] == 0

    def test_practice_score_good_session(self, sample_session):
        m = compute_session_metrics(sample_session)
        score = compute_practice_score(m)
        assert 70 <= score <= 100  # good session: no loops, good autonomy, short duration

    def test_practice_score_bad_session(self):
        bad = {"session_id": "x", "created_at": "2026-05-20T10:00:00+00:00",
               "updated_at": "2026-05-20T11:00:00+00:00",  # 1 hour
               "turns": [{"prompt_length": 10, "prompt_text": "x", "is_tool_use": False, "tool_name": ""}] * 5 +
                         [{"prompt_length": 0, "prompt_text": "", "is_tool_use": True, "tool_name": "bash"}] * 30,
               "requests": [], "code_blocks": [], "user_prompts": ["x"] * 5}
        m = compute_session_metrics(bad)
        # Inject failure loops
        m["failure_loops"] = 3
        score = compute_practice_score(m)
        assert score < 60

    def test_practice_score_bounds(self):
        # Score should always be 0-100
        extreme_good = {"autonomy_score": 1.0, "failure_loops": 0, "max_context_pct": 5,
                        "total_duration_secs": 120, "total_code_chars": 5000, "unique_tools": 8}
        assert 0 <= compute_practice_score(extreme_good) <= 100

        extreme_bad = {"autonomy_score": 0, "failure_loops": 10, "max_context_pct": 90,
                       "total_duration_secs": 7200, "total_code_chars": 0, "unique_tools": 0}
        assert 0 <= compute_practice_score(extreme_bad) <= 100

    def test_detect_anti_patterns(self, sample_session):
        m = compute_session_metrics(sample_session)
        patterns = detect_anti_patterns(sample_session, m)
        # Should be a list (may or may not have patterns for this session)
        assert isinstance(patterns, list)
        for p in patterns:
            assert "rule_id" in p
            assert "category" in p
            assert "message" in p

    def test_discover_skills_insufficient_data(self):
        sessions = [{"user_prompts": ["short"]}] * 5
        assert discover_skills(sessions) == []

    def test_discover_skills_finds_patterns(self):
        sessions = [{"user_prompts": ["Read the file and fix the bug in billing module"] * 4, "domain": "batch"}] * 5
        skills = discover_skills(sessions)
        assert len(skills) >= 1
        assert skills[0]["count"] >= 3

    def test_compute_daily_activity(self):
        pairs = [
            ({"created_at": "2026-05-20T10:00:00+00:00"}, {"total_duration_secs": 120, "num_user_turns": 3, "total_tool_uses": 5, "total_code_chars": 100, "practice_score": 75, "autonomy_score": 0.6, "failure_loops": 0, "max_context_pct": 20, "unique_tools": 3}),
            ({"created_at": "2026-05-20T14:00:00+00:00"}, {"total_duration_secs": 60, "num_user_turns": 2, "total_tool_uses": 3, "total_code_chars": 50, "practice_score": 80, "autonomy_score": 0.7, "failure_loops": 0, "max_context_pct": 15, "unique_tools": 2}),
            ({"created_at": "2026-05-21T09:00:00+00:00"}, {"total_duration_secs": 300, "num_user_turns": 5, "total_tool_uses": 10, "total_code_chars": 500, "practice_score": 65, "autonomy_score": 0.5, "failure_loops": 1, "max_context_pct": 40, "unique_tools": 4}),
        ]
        daily = compute_daily_activity(pairs)
        assert len(daily) == 2
        assert daily[0]["date"] == "2026-05-20"
        assert daily[0]["sessions"] == 2
        assert daily[1]["date"] == "2026-05-21"
        assert daily[1]["sessions"] == 1


# --- Rules Tests ---

class TestRules:
    def test_all_rules_count(self):
        rules = get_all_rules()
        assert len(rules) == 45

    def test_all_rules_have_required_fields(self):
        for rule in get_all_rules():
            assert "id" in rule
            assert "cat" in rule
            assert "check" in rule
            assert "msg" in rule
            assert callable(rule["check"])

    def test_rule_categories(self):
        rules = get_all_rules()
        cats = set(r["cat"] for r in rules)
        assert cats == {"prompt_quality", "session_hygiene", "code_review", "tool_mastery", "context_management"}

    def test_each_category_has_9_rules(self):
        rules = get_all_rules()
        from collections import Counter
        counts = Counter(r["cat"] for r in rules)
        for cat, count in counts.items():
            assert count == 9, f"{cat} has {count} rules, expected 9"

    def test_rule_ids_unique(self):
        rules = get_all_rules()
        ids = [r["id"] for r in rules]
        assert len(ids) == len(set(ids))

    def test_vague_prompt_triggers(self):
        session = {"user_prompts": ["hi", "ok", "yes", "do it"], "turns": [
            {"prompt_length": 5, "is_tool_use": False, "tool_name": ""}] * 5}
        metrics = {"avg_prompt_length": 5, "num_user_turns": 5, "num_total_turns": 5,
                   "total_tool_uses": 0, "total_duration_secs": 60, "failure_loops": 0,
                   "max_context_pct": 10, "context_growth": 0, "tool_use_ratio": 0,
                   "autonomy_score": 0, "total_code_chars": 0, "num_languages": 0,
                   "has_sql": False, "primary_language": "", "unique_tools": 0,
                   "num_tool_turns": 0, "avg_turn_duration_secs": 12}
        from rules import PROMPT_QUALITY
        pq01 = PROMPT_QUALITY[0]
        assert pq01["check"](session, metrics) is True


# --- Gamification Tests ---

class TestGamification:
    def test_has_consecutive(self):
        assert _has_consecutive([81, 82, 83, 84, 85], lambda x: x > 80, 5) is True
        assert _has_consecutive([81, 82, 70, 84, 85], lambda x: x > 80, 5) is False
        assert _has_consecutive([50, 60, 70, 80, 90], lambda x: x > 80, 2) is False
        assert _has_consecutive([85, 90, 95], lambda x: x > 80, 3) is True

    def test_check_badges_clean_coder(self, db):
        admin = db.query(User).filter_by(username="admin").first()
        metrics = [{"practice_score": 75, "total_duration_secs": 120, "failure_loops": 0,
                    "autonomy_score": 0.5, "total_tool_uses": 5, "num_languages": 1,
                    "num_user_turns": 3, "num_total_turns": 10}] * 20
        new = check_badges(db, admin.id, metrics)
        assert "clean_coder" in new

    def test_check_badges_no_duplicate(self, db):
        admin = db.query(User).filter_by(username="admin").first()
        metrics = [{"practice_score": 75, "failure_loops": 0, "total_duration_secs": 120,
                    "autonomy_score": 0.5, "total_tool_uses": 5, "num_languages": 1,
                    "num_user_turns": 3, "num_total_turns": 10}] * 20
        check_badges(db, admin.id, metrics)
        db.commit()
        new2 = check_badges(db, admin.id, metrics)
        assert "clean_coder" not in new2

    def test_update_streaks_new(self, db):
        admin = db.query(User).filter_by(username="admin").first()
        today = "2026-05-22"
        metrics = [{"practice_score": 80, "failure_loops": 0}]
        result = update_streaks(db, admin.id, today, metrics)
        assert result["active"]["current"] == 1
        assert result["quality"]["current"] == 1
        assert result["zero_loop"]["current"] == 1

    def test_update_streaks_consecutive(self, db):
        admin = db.query(User).filter_by(username="admin").first()
        metrics = [{"practice_score": 80, "failure_loops": 0}]
        update_streaks(db, admin.id, "2026-05-21", metrics)
        db.commit()
        result = update_streaks(db, admin.id, "2026-05-22", metrics)
        assert result["active"]["current"] == 2

    def test_update_streaks_broken(self, db):
        admin = db.query(User).filter_by(username="admin").first()
        metrics = [{"practice_score": 80, "failure_loops": 0}]
        update_streaks(db, admin.id, "2026-05-20", metrics)
        db.commit()
        # Skip a day
        result = update_streaks(db, admin.id, "2026-05-22", metrics)
        assert result["active"]["current"] == 1  # reset

    def test_generate_challenge_warmup(self):
        ch = generate_challenge([{"practice_score": 50}] * 3)
        assert ch["type"] == "warmup"

    def test_generate_challenge_zero_loops(self):
        metrics = [{"practice_score": 70, "total_duration_secs": 200,
                    "failure_loops": 2, "autonomy_score": 0.7}] * 10
        ch = generate_challenge(metrics)
        assert ch["type"] == "zero_loops"
