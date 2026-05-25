# AgentLens

![AgentLens screenshot](pictures/agentlens.png)

**Better Agentic Engineering: Analyze your AI coding assistant usage — any harness, one dashboard.**

A multi-user web application that ingests AI coding assistant session logs (Kiro CLI), extracts metrics, detects 45 anti-patterns, computes practice scores, tracks gamification, and provides actionable coaching insights — for developers, testers, and their managers.

## Features

- **Practice Score (0-100)** — composite quality metric per session
- **45 Anti-Pattern Rules** — across 5 categories (Prompt Quality, Session Hygiene, Code Review, Tool Mastery, Context Management)
- **Gamification** — 10 badges, 3 streak types, weekly challenges
- **Multi-User** — Admin, Manager, and User roles with team-based access control
- **Data Submission** — users push their kiro-cli data via CLI agent
- **Manager Views** — team aggregate, individual user detail, cross-team "All" view
- **Audit Log** — tracks all role-based actions
- **Code Tracking** — output by language, domain, and model
- **Skill Discovery** — finds repeated prompt patterns across sessions

## Architecture

```
┌─────────────────────────────────────────────────────────┐
│         Web Dashboard (Flask, port 5050)                 │
│  Tabs: Overview | Daily | Code | Skills | 🏆 | 👥 | ⚙  │
│  Role-based: User sees own data, Manager sees team,     │
│              Admin sees everything                       │
└────────────────────────┬────────────────────────────────┘
                         │
┌────────────────────────┴────────────────────────────────┐
│              Authentication Layer                         │
│  Flask sessions + werkzeug password hashing              │
│  API key auth for submit agent                           │
│  Forced password change on first login                   │
└────────────────────────┬────────────────────────────────┘
                         │
┌────────────────────────┴────────────────────────────────┐
│                   Analysis Engine                         │
│  45 anti-pattern rules · Practice score · Trends         │
│  Skill discovery · Code stats · Gamification             │
└────────────────────────┬────────────────────────────────┘
                         │
┌────────────────────────┴────────────────────────────────┐
│              Data Submission (Push Model)                 │
│  Users run submit_agent.py on their machines             │
│  Parses local kiro-cli DB → POSTs to /api/submit        │
│  Authenticated via per-user API key                      │
└────────────────────────┬────────────────────────────────┘
                         │
┌────────────────────────┴────────────────────────────────┐
│              SQLite DB: coach.db                          │
│  Tables: teams, users, sessions, metrics, insights,      │
│          badges, streaks, audit_log                       │
└─────────────────────────────────────────────────────────┘
```

## Roles

| Role | Can do |
|------|--------|
| **Admin** | Create teams, create managers/users, view all data, view audit log |
| **Manager** | Create users (own team), view team aggregate, view individual users, view "All" |
| **User** | View own data, change own password, submit sessions via API key |

## Quick Start

```bash
cd ~/ideas/agentlens
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python app.py
# → http://localhost:5050
# → Login: admin / admin123 (forced password change on first login)
```

Or use the start script:

```bash
./start.sh
```

### Environment Variables

| Variable | Default | Purpose |
|----------|---------|---------|
| `COACH_PORT` | `5050` | HTTP listen port |
| `COACH_DB` | `coach.db` | SQLite database path |
| `COACH_SECRET` | `dev-secret-change-in-production` | Flask session secret |

## Setup Tutorial

See [TUTORIAL.md](TUTORIAL.md) for step-by-step configuration guide.

## Tech Stack

- Python 3.9+, Flask 3.1, SQLAlchemy 2.0
- Frontend: vanilla HTML/JS + Chart.js 4.4
- Storage: SQLite
- Auth: Flask sessions + werkzeug password hashing
- No external dependencies beyond flask + sqlalchemy

## Files

| File | Purpose |
|------|---------|
| `app.py` | Flask app, auth routes, submit endpoint, dashboard routes |
| `auth.py` | Decorators, current_user, API key auth, audit helper |
| `admin.py` | Admin blueprint: team/user CRUD, audit log |
| `manager.py` | Manager blueprint: team view, all view, user detail |
| `parser.py` | Kiro-cli SQLite parser |
| `analyzer.py` | Metrics, scoring, trends, skills, code stats |
| `rules.py` | 45 anti-pattern detection rules |
| `gamification.py` | Badges, streaks, challenges |
| `models.py` | SQLAlchemy models + admin seed |
| `submit_agent.py` | CLI agent for users to push data |
| `templates/login.html` | Login + password change page |
| `templates/index.html` | Dashboard (7 tabs) |

## Data Submission

Users push their kiro-cli session data to the dashboard via the included CLI agent:

```bash
python submit_agent.py --url http://localhost:5050 --api-key <your-api-key>
```

The API key is shown in the dashboard under user settings, or can be retrieved via `GET /api/auth/me`.

## Troubleshooting

### Slow startup on first run
The first launch runs a one-time backfill (parsing kiro-cli sessions to extract prompts and generate insights). Subsequent starts skip this automatically. To force a re-run:

```sql
sqlite3 coach.db "DELETE FROM metrics WHERE session_id = 0 AND key LIKE '_backfill%';"
```

### Reset admin password
```sql
sqlite3 coach.db "UPDATE users SET password_hash = '', must_change_password = 1 WHERE username = 'admin';"
```
Then restart and log in with any password — it will force a password change.

## Future Ideas

- Token-based auth for production deployment
- Multi-harness support (Cursor, Aider, Claude Code)
- Email/Slack weekly digest
- PDF export for management reports
- Team leaderboard (opt-in)
- Dark/light theme toggle

## License

MIT License
