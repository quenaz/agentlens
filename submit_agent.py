#!/usr/bin/env python3
"""Submit agent — pushes local kiro-cli sessions to the Coach server.

Usage:
    ./submit_agent.py --server http://coach-server:5050 --api-key <your-key>

Reads ~/.local/share/kiro-cli/data.sqlite3, extracts new sessions since last
submission, and POSTs them to the server. Stores last-submitted timestamp in
~/.coach_last_submit.

Can be run manually or via cron:
    */5 * * * * /path/to/submit_agent.py --server http://host:5050 --api-key KEY
"""
import argparse
import json
import sqlite3
import os
import sys
from pathlib import Path
from datetime import datetime, timezone

STATE_FILE = Path.home() / ".coach_last_submit"
KIRO_DB = Path.home() / ".local/share/kiro-cli/data.sqlite3"


def get_last_submit_ms():
    if STATE_FILE.exists():
        return int(STATE_FILE.read_text().strip())
    return 0


def save_last_submit_ms(ms):
    STATE_FILE.write_text(str(ms))


def read_sessions(since_ms=0):
    if not KIRO_DB.exists():
        print(f"Kiro DB not found: {KIRO_DB}")
        return []
    conn = sqlite3.connect(f"file:{KIRO_DB}?mode=ro", uri=True, timeout=5)
    cursor = conn.cursor()
    query = "SELECT conversation_id, key, value, created_at, updated_at FROM conversations_v2"
    params = ()
    if since_ms:
        query += " WHERE updated_at > ?"
        params = (since_ms,)
    query += " ORDER BY updated_at DESC"
    cursor.execute(query, params)
    sessions = []
    for row in cursor.fetchall():
        conv_id, cwd, value_json, created_ms, updated_ms = row
        try:
            data = json.loads(value_json)
            sessions.append({
                "conversation_id": conv_id,
                "cwd": cwd,
                "created_ms": created_ms,
                "updated_ms": updated_ms,
                "data": data,
            })
        except (json.JSONDecodeError, KeyError):
            continue
    conn.close()
    return sessions


def submit(server, api_key, sessions):
    import urllib.request
    url = f"{server.rstrip('/')}/api/submit"
    payload = json.dumps({"sessions": sessions}).encode()
    req = urllib.request.Request(url, data=payload, headers={
        "Content-Type": "application/json",
        "X-API-Key": api_key,
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            result = json.loads(resp.read())
            return result
    except Exception as e:
        print(f"Error submitting: {e}")
        return None


def main():
    parser = argparse.ArgumentParser(description="Submit kiro-cli sessions to Coach server")
    parser.add_argument("--server", required=True, help="Coach server URL (e.g. http://localhost:5050)")
    parser.add_argument("--api-key", required=True, help="Your API key (from admin/manager)")
    parser.add_argument("--full", action="store_true", help="Submit all sessions (ignore last timestamp)")
    args = parser.parse_args()

    since_ms = 0 if args.full else get_last_submit_ms()
    sessions = read_sessions(since_ms)

    if not sessions:
        print("No new sessions to submit.")
        return

    print(f"Found {len(sessions)} session(s) to submit...")
    result = submit(args.server, args.api_key, sessions)

    if result:
        print(f"Submitted: {result.get('ingested', 0)} ingested, {result.get('skipped', 0)} skipped")
        max_ms = max(s.get("updated_ms") or 0 for s in sessions)
        if max_ms:
            save_last_submit_ms(max_ms)
    else:
        print("Submission failed.")
        sys.exit(1)


if __name__ == "__main__":
    main()
