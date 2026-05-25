"""45 anti-pattern detection rules across 5 categories."""


def get_all_rules():
    """Return all 45 rules grouped by category."""
    return PROMPT_QUALITY + SESSION_HYGIENE + CODE_REVIEW + TOOL_MASTERY + CONTEXT_MANAGEMENT


# --- Category 1: Prompt Quality (9 rules) ---
PROMPT_QUALITY = [
    {"id": "PQ01", "cat": "prompt_quality", "name": "vague_prompt",
     "check": lambda s, m: m["avg_prompt_length"] < 15 and m["num_user_turns"] > 3,
     "msg": "Very short prompts ({avg_prompt_length} chars avg). Add specifics to reduce clarification loops."},
    {"id": "PQ02", "cat": "prompt_quality", "name": "wall_of_text",
     "check": lambda s, m: m["avg_prompt_length"] > 500,
     "msg": "Very long prompts ({avg_prompt_length} chars avg). Trim to essentials — AI works better with focused instructions."},
    {"id": "PQ03", "cat": "prompt_quality", "name": "no_context_given",
     "check": lambda s, m: m["num_user_turns"] > 5 and m["avg_prompt_length"] < 30 and m["total_tool_uses"] < 3,
     "msg": "Many turns without providing context or directing tool use. Reference files/code explicitly."},
    {"id": "PQ04", "cat": "prompt_quality", "name": "repeated_instruction",
     "check": lambda s, m: _has_repeated_prompts(s),
     "msg": "Repeated similar instructions detected. If AI didn't understand, rephrase rather than repeat."},
    {"id": "PQ05", "cat": "prompt_quality", "name": "missing_acceptance_criteria",
     "check": lambda s, m: m["num_user_turns"] > 8 and m["total_duration_secs"] > 600 and m["failure_loops"] > 0,
     "msg": "Long session with loops. Define done-criteria upfront to avoid scope drift."},
    {"id": "PQ06", "cat": "prompt_quality", "name": "ambiguous_reference",
     "check": lambda s, m: _has_ambiguous_refs(s),
     "msg": "Ambiguous references ('it', 'that', 'the file'). Use explicit names/paths."},
    {"id": "PQ07", "cat": "prompt_quality", "name": "multi_task_prompt",
     "check": lambda s, m: _has_multi_task(s),
     "msg": "Multi-task prompts detected. Split into one task per message for better results."},
    {"id": "PQ08", "cat": "prompt_quality", "name": "good_concise_style",
     "check": lambda s, m: m["num_user_turns"] > 5 and 30 < m["avg_prompt_length"] < 120 and m["failure_loops"] == 0,
     "msg": "Excellent prompt style: concise, clear, no failure loops.", "type": "achievement"},
    {"id": "PQ09", "cat": "prompt_quality", "name": "effective_first_prompt",
     "check": lambda s, m: m["num_user_turns"] <= 2 and m["num_total_turns"] > 10 and m["failure_loops"] == 0,
     "msg": "Single well-crafted prompt drove a full autonomous session.", "type": "achievement"},
]

# --- Category 2: Session Hygiene (9 rules) ---
SESSION_HYGIENE = [
    {"id": "SH01", "cat": "session_hygiene", "name": "too_long",
     "check": lambda s, m: m["total_duration_secs"] > 2400,
     "msg": "Session exceeded 40 min. Break into focused sub-tasks."},
    {"id": "SH02", "cat": "session_hygiene", "name": "too_many_turns",
     "check": lambda s, m: m["num_user_turns"] > 20,
     "msg": "{num_user_turns} user turns. Consider if the task scope was too broad."},
    {"id": "SH03", "cat": "session_hygiene", "name": "abandoned_session",
     "check": lambda s, m: m["num_user_turns"] >= 3 and m["total_duration_secs"] < 10,
     "msg": "Session appears abandoned early. Was the approach wrong from the start?"},
    {"id": "SH04", "cat": "session_hygiene", "name": "no_verification",
     "check": lambda s, m: m["num_total_turns"] > 15 and not _has_verification(s),
     "msg": "Long session without build/test verification. Verify incrementally."},
    {"id": "SH05", "cat": "session_hygiene", "name": "scope_creep",
     "check": lambda s, m: m["num_user_turns"] > 10 and m["context_growth"] > 40,
     "msg": "Context grew {context_growth:.0f}% — possible scope creep. Stay focused on one task."},
    {"id": "SH06", "cat": "session_hygiene", "name": "late_night_session",
     "check": lambda s, m: _is_late_night(s),
     "msg": "Late-night session. Fatigue leads to worse prompts and more loops."},
    {"id": "SH07", "cat": "session_hygiene", "name": "clean_session",
     "check": lambda s, m: m["num_user_turns"] > 3 and m["failure_loops"] == 0 and m["total_duration_secs"] < 300,
     "msg": "Clean, efficient session under 5 min with no loops.", "type": "achievement"},
    {"id": "SH08", "cat": "session_hygiene", "name": "good_task_decomposition",
     "check": lambda s, m: m["num_user_turns"] > 5 and m["avg_turn_duration_secs"] < 5 and m["failure_loops"] == 0,
     "msg": "Good task decomposition: many small steps, no failures.", "type": "achievement"},
    {"id": "SH09", "cat": "session_hygiene", "name": "context_near_limit",
     "check": lambda s, m: m["max_context_pct"] > 70,
     "msg": "Context at {max_context_pct:.0f}%. Near compaction threshold — start a new session."},
]

# --- Category 3: Code Review (9 rules) ---
CODE_REVIEW = [
    {"id": "CR01", "cat": "code_review", "name": "no_code_output",
     "check": lambda s, m: m["num_total_turns"] > 10 and m.get("total_code_chars", 0) == 0,
     "msg": "Long session with no code output. Was this the right tool for the task?"},
    {"id": "CR02", "cat": "code_review", "name": "high_code_volume",
     "check": lambda s, m: m.get("total_code_chars", 0) > 5000,
     "msg": "Large code output ({total_code_chars} chars). Review carefully — volume ≠ quality.", "type": "info"},
    {"id": "CR03", "cat": "code_review", "name": "single_language_mastery",
     "check": lambda s, m: m.get("primary_language") and m.get("total_code_chars", 0) > 2000,
     "msg": "Productive {primary_language} session.", "type": "achievement"},
    {"id": "CR04", "cat": "code_review", "name": "multi_language_session",
     "check": lambda s, m: m.get("num_languages", 0) > 3,
     "msg": "{num_languages} languages in one session. Consider splitting by concern."},
    {"id": "CR05", "cat": "code_review", "name": "code_without_test",
     "check": lambda s, m: m.get("total_code_chars", 0) > 1000 and not _mentions_test(s),
     "msg": "Significant code generated without test discussion. Add verification."},
    {"id": "CR06", "cat": "code_review", "name": "boilerplate_heavy",
     "check": lambda s, m: m.get("total_code_chars", 0) > 3000 and m["num_user_turns"] <= 2,
     "msg": "Large code from minimal input — likely boilerplate. Verify it matches your needs."},
    {"id": "CR07", "cat": "code_review", "name": "iterative_refinement",
     "check": lambda s, m: m["num_user_turns"] > 5 and m.get("total_code_chars", 0) > 1000 and m["failure_loops"] == 0,
     "msg": "Good iterative code refinement without failure loops.", "type": "achievement"},
    {"id": "CR08", "cat": "code_review", "name": "sql_without_idempotency",
     "check": lambda s, m: m.get("has_sql", False) and not _mentions_idempotent(s),
     "msg": "SQL generated — ensure idempotency (WHERE NOT EXISTS, IF NOT EXISTS)."},
    {"id": "CR09", "cat": "code_review", "name": "productive_code_ratio",
     "check": lambda s, m: m.get("total_code_chars", 0) > 500 and m["total_duration_secs"] > 0 and m.get("total_code_chars", 0) / m["total_duration_secs"] > 20,
     "msg": "High code productivity: {code_rate:.0f} chars/sec.", "type": "achievement"},
]

# --- Category 4: Tool Mastery (9 rules) ---
TOOL_MASTERY = [
    {"id": "TM01", "cat": "tool_mastery", "name": "tool_avoidance",
     "check": lambda s, m: m["num_total_turns"] > 10 and m["tool_use_ratio"] < 0.3,
     "msg": "Low tool usage ({tool_use_ratio:.0%}). Direct the AI to read/search code."},
    {"id": "TM02", "cat": "tool_mastery", "name": "grep_over_code_tool",
     "check": lambda s, m: _uses_grep_not_code(s),
     "msg": "Using grep/bash for code search. Prefer the 'code' tool for symbol lookup."},
    {"id": "TM03", "cat": "tool_mastery", "name": "cat_over_fs_read",
     "check": lambda s, m: _uses_cat_not_fsread(s),
     "msg": "Using cat/head in bash for file reading. Use fs_read for better visibility."},
    {"id": "TM04", "cat": "tool_mastery", "name": "high_autonomy",
     "check": lambda s, m: m["autonomy_score"] > 0.9 and m["num_total_turns"] > 20,
     "msg": "Excellent tool autonomy ({autonomy_score:.0%}). AI worked independently.", "type": "achievement"},
    {"id": "TM05", "cat": "tool_mastery", "name": "diverse_tool_usage",
     "check": lambda s, m: m.get("unique_tools", 0) > 5,
     "msg": "Good tool diversity: {unique_tools} different tools used.", "type": "achievement"},
    {"id": "TM06", "cat": "tool_mastery", "name": "repeated_tool_failure",
     "check": lambda s, m: m["failure_loops"] > 2,
     "msg": "{failure_loops} failure loops. AI retried same approach — intervene earlier."},
    {"id": "TM07", "cat": "tool_mastery", "name": "no_read_before_write",
     "check": lambda s, m: _writes_without_reading(s),
     "msg": "Code written without reading existing files first. Always read before modifying."},
    {"id": "TM08", "cat": "tool_mastery", "name": "effective_mcp_usage",
     "check": lambda s, m: _uses_mcp_tools(s) and m["failure_loops"] == 0,
     "msg": "Effective MCP tool usage (DB/knowledge graph).", "type": "achievement"},
    {"id": "TM09", "cat": "tool_mastery", "name": "bash_for_everything",
     "check": lambda s, m: _mostly_bash(s),
     "msg": "Heavy bash usage. Dedicated tools give better context to the AI."},
]

# --- Category 5: Context Management (9 rules) ---
CONTEXT_MANAGEMENT = [
    {"id": "CM01", "cat": "context_management", "name": "context_explosion",
     "check": lambda s, m: m["context_growth"] > 50,
     "msg": "Context grew {context_growth:.0f}%. Avoid dumping large files — use targeted reads."},
    {"id": "CM02", "cat": "context_management", "name": "efficient_context",
     "check": lambda s, m: m["max_context_pct"] < 20 and m["num_total_turns"] > 15,
     "msg": "Efficient context usage ({max_context_pct:.0f}%) in a productive session.", "type": "achievement"},
    {"id": "CM03", "cat": "context_management", "name": "context_wasted_on_noise",
     "check": lambda s, m: m["max_context_pct"] > 30 and m["num_user_turns"] < 3 and m["total_duration_secs"] < 60,
     "msg": "High context usage for a short session. Startup overhead may be too large."},
    {"id": "CM04", "cat": "context_management", "name": "no_context_loading",
     "check": lambda s, m: m["num_user_turns"] > 5 and m["max_context_pct"] < 3 and m["total_tool_uses"] < 2,
     "msg": "Session ran without loading context. AI may be guessing — direct it to read relevant files."},
    {"id": "CM05", "cat": "context_management", "name": "compaction_risk",
     "check": lambda s, m: m["max_context_pct"] > 80,
     "msg": "Context at {max_context_pct:.0f}% — compaction imminent. Start fresh session."},
    {"id": "CM06", "cat": "context_management", "name": "good_incremental_loading",
     "check": lambda s, m: m["context_growth"] > 10 and m["context_growth"] < 30 and m["num_total_turns"] > 20,
     "msg": "Good incremental context loading pattern.", "type": "achievement"},
    {"id": "CM07", "cat": "context_management", "name": "large_file_dump",
     "check": lambda s, m: m["context_growth"] > 20 and m["num_user_turns"] <= 2,
     "msg": "Large context jump from few prompts. Avoid pasting entire files — reference by path."},
    {"id": "CM08", "cat": "context_management", "name": "stale_context_risk",
     "check": lambda s, m: m["total_duration_secs"] > 1200 and m["max_context_pct"] > 50,
     "msg": "Long session with high context. Earlier information may be stale after compaction."},
    {"id": "CM09", "cat": "context_management", "name": "optimal_session_length",
     "check": lambda s, m: 120 < m["total_duration_secs"] < 600 and m["max_context_pct"] < 40 and m["failure_loops"] == 0,
     "msg": "Optimal session: good length, low context, no loops.", "type": "achievement"},
]


# --- Helper functions for rule checks ---

def _has_repeated_prompts(s):
    prompts = s.get("user_prompts", [])
    if len(prompts) < 3:
        return False
    for i in range(len(prompts) - 1):
        for j in range(i + 1, min(i + 3, len(prompts))):
            if _similarity(prompts[i], prompts[j]) > 0.7:
                return True
    return False


def _similarity(a, b):
    if not a or not b:
        return 0
    a, b = a.lower()[:100], b.lower()[:100]
    words_a, words_b = set(a.split()), set(b.split())
    if not words_a or not words_b:
        return 0
    return len(words_a & words_b) / max(len(words_a | words_b), 1)


def _has_ambiguous_refs(s):
    prompts = s.get("user_prompts", [])
    ambiguous = ["fix it", "do that", "the file", "change it", "update that", "the same"]
    for p in prompts[1:]:  # skip first prompt
        pl = p.lower()
        if any(a in pl for a in ambiguous):
            return True
    return False


def _has_multi_task(s):
    prompts = s.get("user_prompts", [])
    multi_markers = ["also ", "and then ", "additionally ", "plus ", "1.", "2.", "first,", "second,"]
    for p in prompts:
        pl = p.lower()
        if sum(1 for m in multi_markers if m in pl) >= 2:
            return True
    return False


def _has_verification(s):
    prompts = s.get("user_prompts", [])
    tools = [t.get("tool_name", "") for t in s.get("turns", [])]
    verify_words = ["build", "test", "verify", "make install", "gradle", "run"]
    all_text = " ".join(prompts + tools).lower()
    return any(v in all_text for v in verify_words)


def _is_late_night(s):
    ts = s.get("created_at", "")
    if not ts:
        return False
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt.hour >= 23 or dt.hour < 5
    except (ValueError, TypeError):
        return False


def _mentions_test(s):
    text = " ".join(s.get("user_prompts", [])).lower()
    return any(w in text for w in ["test", "verify", "assert", "robot", "check"])


def _mentions_idempotent(s):
    text = " ".join(s.get("user_prompts", [])).lower()
    return any(w in text for w in ["idempotent", "where not exists", "if not exists"])


def _uses_grep_not_code(s):
    tools = [t.get("tool_name", "") for t in s.get("turns", []) if t.get("is_tool_use")]
    has_bash_grep = any("execute_bash" in t and "grep" in t for t in [str(t) for t in s.get("turns", [])])
    has_code_tool = "code" in " ".join(tools)
    return has_bash_grep and not has_code_tool


def _uses_cat_not_fsread(s):
    tools = [t.get("tool_name", "") for t in s.get("turns", []) if t.get("is_tool_use")]
    return any("execute_bash" in t for t in tools) and "fs_read" not in " ".join(tools)


def _writes_without_reading(s):
    tools = [t.get("tool_name", "") for t in s.get("turns", []) if t.get("is_tool_use")]
    if not tools:
        return False
    # Check if fs_write appears before any fs_read/code/grep
    read_tools = {"fs_read", "code", "grep"}
    found_read = False
    for t in tools:
        if any(r in t for r in read_tools):
            found_read = True
        if "fs_write" in t and not found_read:
            return True
    return False


def _uses_mcp_tools(s):
    tools = [t.get("tool_name", "") for t in s.get("turns", []) if t.get("is_tool_use")]
    mcp = ["bscs_query", "oracle", "impact_analysis", "what_uses", "data_flow", "module_dep"]
    return any(any(m in t for m in mcp) for t in tools)


def _mostly_bash(s):
    tools = [t.get("tool_name", "") for t in s.get("turns", []) if t.get("is_tool_use")]
    if len(tools) < 5:
        return False
    bash_count = sum(1 for t in tools if "execute_bash" in t)
    return bash_count / len(tools) > 0.7


from datetime import datetime
