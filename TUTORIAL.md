# Tutorial: Setting Up AgentLens

This guide walks through the complete setup — from server installation to user onboarding.

---

## 1. Server Installation

### Prerequisites
- Python 3.9+
- Network access between user machines and the server

### Install

```bash
# Clone or copy the project
cd ~/ideas/ia_engineer_coach

# Create virtual environment
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### Start the Server

```bash
python3 app.py
```

Output:
```
AgentLens — http://localhost:5050
Default admin: admin / admin123 (change on first login)
```

### Environment Variables (optional)

| Variable | Default | Description |
|----------|---------|-------------|
| `COACH_PORT` | 5050 | Server port |
| `COACH_DB` | coach.db | SQLite database path |
| `COACH_SECRET` | dev-secret-... | Flask session secret (change in production!) |

Example:
```bash
COACH_PORT=8080 COACH_SECRET="my-production-secret" python3 app.py
```

---

## 2. Admin: First Login

1. Open `http://<server>:5050` in your browser
2. Login with `admin` / `admin123`
3. You'll be forced to set a new password (min 6 characters)
4. After changing password, you'll see the dashboard with **Admin** and **Team** tabs

---

## 3. Admin: Create Teams

1. Go to the **⚙ Admin** tab
2. Under "Teams", type a team name (e.g., `Backend`, `Platform`, `QA`)
3. Click **+ Create**

---

## 4. Admin: Create Managers

1. In the **⚙ Admin** tab, under "Create User":
   - Username: e.g., `john.manager`
   - Role: **Manager**
   - Team: select the team
   - Temp password: e.g., `changeme`
2. Click **+ Create User**
3. Note the **API key** shown (managers don't need it, but it's generated)
4. Share the username and temp password with the manager

---

## 5. Admin: Create Users

Same as above, but with Role = **User**.

**Important:** Copy the **API key** — the user needs it for `submit_agent.py`.

Alternatively, managers can create users in their own team via the **👥 Team** tab.

---

## 6. Manager: First Login & User Creation

1. Manager logs in with their temp password → forced to change it
2. Go to **👥 Team** tab
3. Under "Add User to Team":
   - Enter username and temp password
   - Click **+ Add**
4. Copy the API key shown and send it to the user

Managers can also:
- View team aggregate metrics
- Click on individual users to see their session history
- View cross-team "All" aggregate

---

## 7. User: First Login

1. User opens `http://<server>:5050`
2. Logs in with temp password → forced to change it
3. After password change, sees their personal dashboard (empty until data is submitted)

---

## 8. User: Setting Up the Submit Agent

The submit agent runs on each user's machine and pushes their Kiro CLI session data to the server.

### Prerequisites
- Python 3 (no extra packages needed — uses only stdlib)
- Kiro CLI installed and used (`~/.local/share/kiro-cli/data.sqlite3` exists)

### Setup

```bash
# Copy submit_agent.py to the user's machine
# (or they can download it from the server)
chmod +x submit_agent.py
```

### Manual Submission

```bash
./submit_agent.py --server http://<server>:5050 --api-key <your-api-key>
```

First run with `--full` to submit all historical sessions:
```bash
./submit_agent.py --server http://<server>:5050 --api-key <your-api-key> --full
```

Output:
```
Found 42 session(s) to submit...
Submitted: 42 ingested, 0 skipped
```

### Automatic Submission (cron)

Add to crontab to submit every 5 minutes:

```bash
crontab -e
```

Add this line:
```
*/5 * * * * /path/to/submit_agent.py --server http://<server>:5050 --api-key <your-api-key> >> /tmp/coach-submit.log 2>&1
```

### How It Works

1. Reads `~/.local/share/kiro-cli/data.sqlite3` (read-only)
2. Extracts sessions updated since last submission
3. POSTs parsed session JSON to the server (`/api/submit`)
4. Saves timestamp to `~/.coach_last_submit` (tracks what was already sent)

### Troubleshooting

| Issue | Solution |
|-------|----------|
| "Kiro DB not found" | Ensure Kiro CLI has been used at least once |
| "invalid api key" | Check the API key matches what admin/manager provided |
| Connection refused | Verify server URL and that the server is running |
| "No new sessions" | All sessions already submitted; use `--full` to re-send |

---

## 9. Viewing Data

### As a User
- **Overview** — practice score, session list, insights, trends
- **Daily** — activity per day with score overlay
- **Code** — code output by language and domain
- **Skills** — repeated prompt patterns (reusable command candidates)
- **🏆 Achievements** — badges, streaks, weekly challenge

### As a Manager
All of the above for your own data, plus:
- **👥 Team** — team aggregate metrics, user list with scores
- Click any user to see their individual session history and metrics

### As an Admin
Everything above, plus:
- **⚙ Admin** — team management, user management, audit log
- Full visibility into all teams and users

---

## 10. Security Notes

| Concern | Current State | Production Recommendation |
|---------|---------------|---------------------------|
| Transport | HTTP (plaintext) | Put behind HTTPS reverse proxy (nginx/caddy) |
| Session secret | Env var or hardcoded | Set `COACH_SECRET` to a random 32+ char string |
| API keys | Stored in DB | Rotate periodically; transmitted in header |
| Password storage | werkzeug bcrypt hash | Already secure |
| Database | SQLite file | Backup regularly; consider PostgreSQL for >50 users |

---

## 11. Backup

```bash
# Backup the database
cp coach.db coach.db.backup.$(date +%Y%m%d)
```

---

## Quick Reference

| Action | Who | How |
|--------|-----|-----|
| Start server | Admin | `python3 app.py` |
| Create team | Admin | Admin tab → Teams → + Create |
| Create manager | Admin | Admin tab → Create User (role=Manager) |
| Create user | Admin or Manager | Admin/Team tab → Create User |
| Submit data | User | `./submit_agent.py --server URL --api-key KEY` |
| Auto-submit | User | Add cron job (every 5 min) |
| View team | Manager | Team tab |
| View audit | Admin | Admin tab → Audit Log |
| Reset password | Admin | Admin tab → Update user → reset_password |
| Change own password | Anyone | Login page (forced) or future settings page |
