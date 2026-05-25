# AgentLens — Project Context

## Overview

A local web dashboard that analyzes Kiro CLI AI coding assistant sessions, extracts metrics, detects anti-patterns (45 rules), computes practice scores, tracks gamification (badges/streaks/challenges), and provides actionable coaching insights for developers and their managers.

## Architecture

```
┌─────────────────────────────────────────────────────────┐
│            Web Dashboard (Flask, port 5050)              │
│  Tabs: Overview | Daily | Code | Skills | 🏆 Achievements│
│  Global date filter: 7d | 30d | 90d | All | custom     │
│  Auto-refresh 30s, tooltips on all metrics              │
└────────────────────────┬────────────────────────────────┘
                         │
┌────────────────────────┴────────────────────────────────┐
│                   Analysis Engine                         │
│  • 45 anti-pattern rules (5 categories × 9 rules)       │
│  • Practice score (0-100)                                │
│  • Trend detection (improvement/regression)              │
│  • Skill discovery (repeated prompt patterns)            │
│  • Code output tracking (by language/domain/model)       │
│  • Gamification (10 badges, 3 streaks, challenges)       │
└────────────────────────┬────────────────────────────────┘
                         │
┌────────────────────────┴────────────────────────────────┐
│              Performance Layer (in-memory cache)          │
│  • TTL cache (30s) for parsed sessions + metrics        │
│  • Fast DB path: reads coach.db instead of re-parsing   │
│  • Single-session parser for detail view                │
│  • Batch metric loading (no N+1 queries)                │
└────────────────────────┬────────────────────────────────┘
                         │
┌────────────────────────┴────────────────────────────────┐
│                   Data Source                             │
│  ~/.local/share/kiro-cli/data.sqlite3 (read-only)       │
│  Tables: conversations_v2 (163+ sessions), conversations│
│  ~72MB JSON, parsed once then cached/stored             │
│  Background poll every 60s for new sessions             │
└────────────────────────┬────────────────────────────────┘
                         │
┌────────────────────────┴────────────────────────────────┐
│              SQLite DB: coach.db (local metrics store)    │
│  Tables: users, sessions, metrics, insights, badges,     │
│          streaks                                          │
│  Pre-computed metrics avoid re-parsing 72MB on each req │
└─────────────────────────────────────────────────────────┘
```

## Files

| File | Purpose |
|------|---------|
| `app.py` | Flask app, auth routes, submit endpoint, dashboard routes (auth-gated) |
| `auth.py` | Authentication decorators, current_user, API key auth, audit helper |
| `admin.py` | Admin blueprint: team CRUD, user CRUD, audit log endpoint |
| `manager.py` | Manager blueprint: team view, all-users view, user detail, user creation |
| `parser.py` | Reads kiro-cli SQLite DB, extracts turns/code/prompts, classifies domains |
| `analyzer.py` | Metrics computation, practice score, trend detection, skill discovery, code stats |
| `rules.py` | 45 anti-pattern rules across 5 categories |
| `gamification.py` | Badges (10), streaks (3 types), weekly challenges |
| `models.py` | SQLAlchemy models (Team, User, Session, Metric, Insight, Badge, Streak, AuditLog) |
| `submit_agent.py` | CLI script users run on their machine to push kiro-cli data to server |
| `templates/index.html` | Dashboard UI (7 tabs: Overview, Daily, Code, Skills, Achievements, Team, Admin) |
| `templates/login.html` | Login page with first-login password change flow |
| `start.sh` | Startup script |
| `requirements.txt` | flask, sqlalchemy |
| `CONTEXT.md` | This file |
| `README.md` | Project overview and quick start |
| `TUTORIAL.md` | Step-by-step setup and configuration guide |

## Key Features

### Practice Score (0-100)
Composite score per session based on:
- Autonomy (AI works independently): +15 max
- No failure loops: +15
- Context efficiency (<30%): +10
- Duration efficiency (1-5 min): +10
- Code output: +5
- Tool diversity: +5
- Baseline: 50

### 45 Anti-Pattern Rules (5 categories)

| Category | Rules | Examples |
|----------|-------|----------|
| Prompt Quality (PQ01-09) | 9 | Vague prompts, wall of text, repeated instructions, multi-task prompts |
| Session Hygiene (SH01-09) | 9 | Too long, too many turns, no verification, scope creep, late night |
| Code Review (CR01-09) | 9 | No code output, no tests, SQL without idempotency, boilerplate heavy |
| Tool Mastery (TM01-09) | 9 | Tool avoidance, grep over code tool, bash for everything, no read before write |
| Context Management (CM01-09) | 9 | Context explosion, compaction risk, large file dump, stale context |

### Gamification

**10 Badges:**
| Badge | Criteria |
|-------|----------|
| 🎯 Sharpshooter | 5 sessions in a row with score >80 |
| ⚡ Speed Demon | 10 sessions under 3 min with no loops |
| 🤖 Delegator | Session with >95% autonomy and >30 tool calls |
| 🧹 Clean Coder | 20 sessions with zero failure loops |
| 📚 Polyglot | Code in 5+ languages in one week |
| 🔥 Streak Master | 7 consecutive active days |
| 🏗️ Architect | Single prompt drives 50+ autonomous turns |
| 🎓 Skill Builder | Discovered 3+ reusable patterns |
| 🌙 Night Owl Reformed | No late-night sessions for 14 days |
| 💯 Perfect Week | Weekly avg score >85 |

**3 Streaks:** Active (consecutive days), Quality (score >70), Zero Loops

**Weekly Challenges:** Auto-generated based on weaknesses (e.g., "Keep all sessions under 10 minutes", "Zero failure loops in next 5 sessions")

### Domain Classification
Sessions auto-classified by cwd + title into: database, batch, testing, cms, config, tooling, container, general

### Code Tracking
- Detects code blocks in assistant responses
- Languages: python, sql, java, cpp, robot, bash, xml, json, yaml, markdown
- Aggregated by language, domain, and model

### Skill Discovery
- Finds prompts repeated 3+ times across sessions using word-overlap similarity
- Suggests turning them into reusable commands/templates

### Dashboard Pages

1. **Overview** — 9 metric cards with ⓘ tooltips, 5 trend charts (score/duration/tools/context/autonomy), session list with color-coded scores, insights (weekly + session), domain bar, search + filter
2. **Daily** — Bar chart (sessions/day + score overlay), summary cards (active days, total time, best day, busiest), daily stats table
3. **Code** — Total output, languages count, top language/model cards, doughnut charts by language and domain
4. **Skills** — Repeated prompt patterns with count badges and domain tags
5. **🏆 Achievements** — Streak cards, weekly challenge, badge grid (unlocked highlighted, locked greyed out)

**Global Date Filter** (header bar, applies to all tabs):
- Preset buttons: 7d, 30d (default), 90d, All
- Custom from/to date inputs for arbitrary ranges
- All API endpoints respect `?from=YYYY-MM-DD&to=YYYY-MM-DD` params

### API Endpoints

| Endpoint | Method | Date Filter | Purpose |
|----------|--------|-------------|---------|
| `/api/dashboard` | GET | ✓ | Main dashboard data (summary, timeline, insights, domains) |
| `/api/trends` | GET | ✓ | Time-series for trend charts |
| `/api/daily` | GET | ✓ | Daily aggregated activity |
| `/api/code-stats` | GET | ✓ | Code output by language/domain/model |
| `/api/skills` | GET | ✓ | Discovered reusable prompt patterns |
| `/api/gamification` | GET | ✓ | Badges, streaks, challenge |
| `/api/session/<id>` | GET | — | Session detail with turns + rule violations |
| `/api/search` | GET | — | Search sessions by title/domain |
| `/api/ingest` | POST | — | Trigger manual ingest |
| `/api/export` | GET | — | Weekly markdown report |
| `/api/team` | GET | — | Team aggregate view (manager) |

All date-filtered endpoints accept `?from=YYYY-MM-DD&to=YYYY-MM-DD`. Omitting both returns all data.

## Performance

The kiro-cli database contains ~72MB of JSON conversation data. Without optimization, every API call would re-parse all of it (~6.3s).

**Optimizations implemented:**
| Technique | Impact |
|-----------|--------|
| In-memory TTL cache (30s) | Subsequent calls within window: <1ms |
| Fast DB path (`_get_metrics_from_db`) | Reads pre-computed metrics from coach.db instead of re-parsing JSON |
| `parse_single_session()` | Session detail loads ~400KB instead of 72MB |
| Batch metric loading | Eliminates N+1 queries (was 1 query per session in trends/dashboard) |
| Cache invalidation on ingest | Fresh data after new sessions arrive |

**Result:**
| Scenario | Before | After |
|----------|--------|-------|
| Initial page load (3 parallel API calls) | ~19s | **221ms** |
| Subsequent clicks/polls (within 30s) | ~6.3s each | **36-100ms** |
| Session detail click | ~6.3s | **145ms** |

## Running

```bash
cd ~/ideas/ia_engineer_coach
source venv/bin/activate
rm -f coach.db  # fresh start
python3 app.py
# → http://localhost:5050
```

## Current Stats (2026-05-22)
- 163 sessions ingested from 34 active days
- Avg practice score: 78/100
- 249K chars of code generated (cpp, bash, robot, sql, python)
- 6/10 badges unlocked (Sharpshooter, Speed Demon, Delegator, Clean Coder, Polyglot, Architect)
- 2 reusable skills discovered
- Weekly challenge: "Keep all sessions under 10 minutes"

## Tech Stack
- Python 3.9+, Flask 3.1, SQLAlchemy 2.0
- Frontend: vanilla HTML/JS + Chart.js 4.4
- Storage: SQLite (both source and local DB)
- No external dependencies beyond flask + sqlalchemy

## UX Features
- Global date filter with presets (7d/30d/90d/All) + custom range
- ⓘ tooltips on every metric/chart explaining what it means (manager-friendly)
- Color-coded practice scores (green >70, yellow 45-70, red <45)
- Domain badges with distinct colors
- Auto-refresh every 30 seconds
- Session detail modal with turn-by-turn breakdown and rule violations
- Markdown export for weekly reports

## Future Ideas
- Email/Slack weekly digest notifications
- Custom rule thresholds (configurable per team)
- Multi-harness support (Cursor, Aider, Claude Code)
- PDF export for management reports
- Team leaderboard (opt-in)
- Badge notifications (toast instead of alert)
- Dark/light theme toggle
- Store user_prompts in coach.db to avoid full JSON parse for Skills tab
- Comparison mode (this week vs last week side-by-side)
