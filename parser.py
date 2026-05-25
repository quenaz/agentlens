"""Kiro CLI session parser — reads from kiro-cli SQLite database."""
import json
import sqlite3
import re
from datetime import datetime, timezone
from pathlib import Path


KIRO_DB_PATH = Path.home() / ".local/share/kiro-cli/data.sqlite3"

NOISE_PATTERNS = [
    r'^⚠\s*\d+ of \d+ mcp servers.*$',
    r'^○\s*(memory|eli|knowledge-graph|gdb|oracle).*$',
    r'^✓\s*(memory|eli|knowledge-graph|gdb|oracle).*$',
    r'^xqueell\$\s*kiro.*$',
    r'^Error:.*Falling back.*$',
]

CODE_LANG_PATTERNS = {
    'python': r'```(?:python|py)',
    'sql': r'```(?:sql|plsql)',
    'java': r'```java',
    'cpp': r'```(?:cpp|c\+\+|c)',
    'robot': r'```(?:robot|robotframework)',
    'bash': r'```(?:bash|sh|shell)',
    'xml': r'```xml',
    'json': r'```json',
    'yaml': r'```(?:yaml|yml)',
    'markdown': r'```(?:markdown|md)',
}


def get_kiro_db(db_path=None):
    path = Path(db_path) if db_path else KIRO_DB_PATH
    if not path.exists():
        return None
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)


def parse_single_session(conversation_id):
    """Parse a single session by conversation_id (avoids loading all 72MB)."""
    conn = get_kiro_db()
    if not conn:
        return None
    cursor = conn.cursor()
    cursor.execute(
        "SELECT conversation_id, key, value, created_at, updated_at FROM conversations_v2 WHERE conversation_id = ?",
        (conversation_id,))
    row = cursor.fetchone()
    if not row:
        cursor.execute("SELECT key, value FROM conversations")
        for r in cursor.fetchall():
            try:
                data = json.loads(r[1])
                if data.get("conversation_id") == conversation_id:
                    conn.close()
                    return _parse_conversation(data, conversation_id, r[0], None, None)
            except (json.JSONDecodeError, KeyError):
                continue
        conn.close()
        return None
    conv_id, cwd, value_json, created_ms, updated_ms = row
    conn.close()
    try:
        data = json.loads(value_json)
        return _parse_conversation(data, conv_id, cwd, created_ms, updated_ms)
    except (json.JSONDecodeError, KeyError):
        return None


def parse_all_sessions(sessions_dir=None, since_ms=None):
    conn = get_kiro_db()
    if not conn:
        return []

    results = []
    cursor = conn.cursor()

    query = "SELECT conversation_id, key, value, created_at, updated_at FROM conversations_v2"
    params = ()
    if since_ms:
        query += " WHERE updated_at > ?"
        params = (since_ms,)
    query += " ORDER BY updated_at DESC"

    cursor.execute(query, params)
    for row in cursor.fetchall():
        conv_id, cwd, value_json, created_ms, updated_ms = row
        try:
            data = json.loads(value_json)
            results.append(_parse_conversation(data, conv_id, cwd, created_ms, updated_ms))
        except (json.JSONDecodeError, KeyError):
            continue

    if not since_ms:
        v2_ids = {r["session_id"] for r in results}
        cursor.execute("SELECT key, value FROM conversations")
        for row in cursor.fetchall():
            cwd, value_json = row
            try:
                data = json.loads(value_json)
                conv_id = data.get("conversation_id", "")
                if conv_id in v2_ids:
                    continue
                results.append(_parse_conversation(data, conv_id, cwd, None, None))
            except (json.JSONDecodeError, KeyError):
                continue

    conn.close()
    return results


def _parse_conversation(data, conv_id, cwd, created_ms, updated_ms):
    history = data.get("history", [])
    model_info = data.get("model_info", {})
    user_turn_metadata = data.get("user_turn_metadata", {})

    turns = []
    code_blocks = []  # (language, char_count)
    user_prompts = []

    for turn in history:
        user = turn.get("user", {})
        assistant = turn.get("assistant", {})
        is_tool_use = "ToolUse" in assistant
        prompt_text = _extract_prompt(user.get("content", {}))

        # Extract tool names from ToolUse
        tool_name = ""
        if is_tool_use:
            tu = assistant.get("ToolUse", {})
            tool_name = tu.get("tool_name", "") or _extract_tool_name(tu.get("content", ""))

        # Extract code from assistant responses
        assistant_text = _extract_assistant_text(assistant)
        turn_code = _extract_code_blocks(assistant_text)
        code_blocks.extend(turn_code)

        if prompt_text and not is_tool_use:
            user_prompts.append(prompt_text[:300])

        turns.append({
            "timestamp": user.get("timestamp", ""),
            "prompt_length": len(prompt_text),
            "prompt_text": prompt_text[:200],
            "is_tool_use": is_tool_use,
            "tool_name": tool_name,
        })

    # Request metadata
    requests = []
    if isinstance(user_turn_metadata, dict):
        requests = user_turn_metadata.get("requests", [])

    created_at = _ms_to_iso(created_ms) if created_ms else _extract_first_timestamp(history)
    updated_at = _ms_to_iso(updated_ms) if updated_ms else _extract_last_timestamp(history)

    raw_title = ""
    if history:
        raw_title = _extract_prompt(history[0].get("user", {}).get("content", {}))[:100]
    title = _clean_title(raw_title)

    domain = _classify_domain(cwd, title)

    return {
        "session_id": conv_id,
        "cwd": cwd,
        "created_at": created_at,
        "updated_at": updated_at,
        "created_ms": created_ms,
        "updated_ms": updated_ms,
        "title": title,
        "domain": domain,
        "model": model_info.get("model_id", ""),
        "turns": turns,
        "requests": requests,
        "num_history_turns": len(history),
        "code_blocks": code_blocks,
        "user_prompts": user_prompts,
    }


def _extract_prompt(content):
    if not isinstance(content, dict):
        return ""
    p = content.get("Prompt", {})
    if isinstance(p, dict):
        return p.get("prompt", "")
    return str(p) if p else ""


def _extract_assistant_text(assistant):
    """Extract text content from assistant response."""
    if "Response" in assistant:
        resp = assistant["Response"]
        content = resp.get("content", "")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return " ".join(str(c) for c in content)
    if "ToolUse" in assistant:
        tu = assistant["ToolUse"]
        return tu.get("content", "") if isinstance(tu.get("content"), str) else ""
    return ""


def _extract_tool_name(content):
    """Try to extract tool name from ToolUse content."""
    if isinstance(content, str) and "name" in content:
        m = re.search(r'"name"\s*:\s*"([^"]+)"', content)
        if m:
            return m.group(1)
    return "unknown"


def _extract_code_blocks(text):
    """Extract code blocks with language detection."""
    if not text:
        return []
    blocks = []
    for lang, pattern in CODE_LANG_PATTERNS.items():
        matches = re.findall(pattern + r'(.*?)```', text, re.DOTALL | re.IGNORECASE)
        for m in matches:
            blocks.append((lang, len(m)))
    # Generic code blocks (only if not already matched by language patterns)
    if not blocks:
        generic = re.findall(r'```\n(.*?)```', text, re.DOTALL)
        for m in generic:
            blocks.append(("other", len(m)))
    return blocks


def _clean_title(title):
    title = title.strip()
    for pattern in NOISE_PATTERNS:
        if re.match(pattern, title, re.IGNORECASE):
            return "(startup/config)"
    title = re.sub(r'^[○✓⚠•\s]+', '', title)
    return title if title else "(untitled)"


def _classify_domain(cwd, title):
    text = (cwd + " " + title).lower()
    if any(k in text for k in ["database", "sql", "dmf", "upgrade", "oracle"]):
        return "database"
    if any(k in text for k in ["/bch", "/rlh", "/rih", "billing", "rating", "batch/src"]):
        return "batch"
    if any(k in text for k in ["robot", "test", ".robot"]):
        return "testing"
    if any(k in text for k in ["/cms", "cms/", "wsi", "bih"]):
        return "cms"
    if any(k in text for k in ["docker", "container", "helm", "k8s"]):
        return "container"
    if any(k in text for k in [".kiro", "agent", "mcp", "config", "setting"]):
        return "config"
    if any(k in text for k in ["idea", "coach", "dashboard"]):
        return "tooling"
    return "general"


def _ms_to_iso(ms):
    if not ms:
        return ""
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat()


def _extract_first_timestamp(history):
    return history[0].get("user", {}).get("timestamp", "") if history else ""


def _extract_last_timestamp(history):
    return history[-1].get("user", {}).get("timestamp", "") if history else ""
