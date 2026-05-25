"""Metrics, scoring, anti-pattern detection, skill discovery."""
from datetime import datetime, timezone, timedelta
from collections import Counter
from rules import get_all_rules


def compute_session_metrics(session):
    """Compute all metrics from a parsed session."""
    turns = session.get("turns", [])
    requests = session.get("requests", [])
    code_blocks = session.get("code_blocks", [])
    num_total = len(turns)

    total_duration = _compute_duration(session, requests)

    tool_turns = [t for t in turns if t.get("is_tool_use")]
    user_turns = [t for t in turns if not t.get("is_tool_use")]
    num_user_turns = len(user_turns)
    num_tool_turns = len(tool_turns)

    # Context
    context_values = [r.get("context_usage_percentage", 0) for r in requests if r.get("context_usage_percentage")]
    max_context_pct = max(context_values) if context_values else 0
    context_growth = (context_values[-1] - context_values[0]) if len(context_values) > 1 else 0

    # Latency
    latencies = []
    for req in requests:
        start = req.get("request_start_timestamp_ms", 0)
        end = req.get("stream_end_timestamp_ms", 0)
        if start and end:
            latencies.append((end - start) / 1000)
    avg_latency = sum(latencies) / len(latencies) if latencies else 0

    # Prompts
    prompt_lengths = [t.get("prompt_length", 0) for t in user_turns]
    avg_prompt_len = sum(prompt_lengths) / len(prompt_lengths) if prompt_lengths else 0

    # Failure loops
    failure_loops = _detect_failure_loops(turns)

    # Autonomy
    autonomy = num_tool_turns / max(num_total, 1)

    # Code metrics
    total_code_chars = sum(chars for _, chars in code_blocks)
    lang_counts = Counter(lang for lang, _ in code_blocks)
    lang_chars = Counter()
    for lang, chars in code_blocks:
        lang_chars[lang] += chars
    primary_language = lang_counts.most_common(1)[0][0] if lang_counts else ""
    num_languages = len(lang_counts)
    has_sql = "sql" in lang_counts
    code_rate = total_code_chars / max(total_duration, 1)

    # Tool diversity
    tool_names = [t.get("tool_name", "") for t in tool_turns if t.get("tool_name")]
    unique_tools = len(set(tool_names))

    result = {
        "num_user_turns": num_user_turns,
        "num_total_turns": num_total,
        "num_tool_turns": num_tool_turns,
        "total_duration_secs": round(total_duration, 1),
        "avg_turn_duration_secs": round(total_duration / max(num_total, 1), 1),
        "total_tool_uses": num_tool_turns,
        "tool_use_ratio": round(num_tool_turns / max(num_total, 1), 2),
        "avg_prompt_length": round(avg_prompt_len),
        "max_context_pct": round(max_context_pct, 1),
        "context_growth": round(context_growth, 1),
        "avg_latency_secs": round(avg_latency, 2),
        "failure_loops": failure_loops,
        "num_requests": len(requests),
        "autonomy_score": round(autonomy, 2),
        "total_code_chars": total_code_chars,
        "primary_language": primary_language,
        "num_languages": num_languages,
        "has_sql": has_sql,
        "code_rate": round(code_rate, 1),
        "unique_tools": unique_tools,
    }

    # Per-language char counts (stored as code_chars_<lang>)
    for lang, chars in lang_chars.items():
        result[f"code_chars_{lang}"] = chars

    return result


def compute_practice_score(metrics):
    """Compute a 0-100 practice score from session metrics."""
    score = 50  # baseline

    # Autonomy bonus (0-15)
    score += min(metrics["autonomy_score"] * 15, 15)

    # No failure loops bonus (0-15)
    if metrics["failure_loops"] == 0:
        score += 15
    elif metrics["failure_loops"] == 1:
        score += 5
    else:
        score -= min(metrics["failure_loops"] * 5, 20)

    # Context efficiency (0-10)
    if metrics["max_context_pct"] < 30:
        score += 10
    elif metrics["max_context_pct"] < 50:
        score += 5
    elif metrics["max_context_pct"] > 70:
        score -= 10

    # Duration efficiency (0-10)
    dur = metrics["total_duration_secs"]
    if 60 < dur < 300:
        score += 10
    elif dur < 600:
        score += 5
    elif dur > 1800:
        score -= 10

    # Code output bonus (0-5)
    if metrics["total_code_chars"] > 500:
        score += 5

    # Tool diversity bonus (0-5)
    if metrics["unique_tools"] > 4:
        score += 5

    return max(0, min(100, round(score)))


def detect_anti_patterns(session, metrics):
    """Run all 45 rules and return triggered insights."""
    insights = []
    for rule in get_all_rules():
        try:
            if rule["check"](session, metrics):
                msg = rule["msg"].format(**metrics)
                insights.append({
                    "type": rule.get("type", "warning"),
                    "category": rule["cat"],
                    "rule_id": rule["id"],
                    "message": msg,
                })
        except (KeyError, ZeroDivisionError, TypeError):
            continue
    return insights


def discover_skills(all_sessions):
    """Find repeated prompts across sessions and suggest reusable skills."""
    all_prompts = []
    for s in all_sessions:
        for p in s.get("user_prompts", []):
            if len(p) > 20:
                all_prompts.append((p[:150], s.get("domain", "general")))

    if len(all_prompts) < 10:
        return []

    # Find clusters of similar prompts
    skills = []
    seen = set()
    for i, (p1, d1) in enumerate(all_prompts):
        if i in seen:
            continue
        cluster = [(p1, d1)]
        for j, (p2, d2) in enumerate(all_prompts[i+1:], i+1):
            if j in seen:
                continue
            if _prompt_similarity(p1, p2) > 0.5:
                cluster.append((p2, d2))
                seen.add(j)
        if len(cluster) >= 3:
            seen.add(i)
            domain = Counter(d for _, d in cluster).most_common(1)[0][0]
            skills.append({
                "pattern": p1[:80],
                "count": len(cluster),
                "domain": domain,
                "suggestion": f"Repeated {len(cluster)}x: \"{p1[:60]}...\" → Create a reusable command/template.",
            })

    return sorted(skills, key=lambda x: -x["count"])[:10]


def compute_daily_activity(sessions_with_metrics):
    """Aggregate metrics per day."""
    daily = {}
    for s, m in sessions_with_metrics:
        date = (s.get("created_at") or "")[:10]
        if not date:
            continue
        if date not in daily:
            daily[date] = {"sessions": 0, "duration": 0, "turns": 0, "tools": 0, "code_chars": 0, "score_sum": 0}
        daily[date]["sessions"] += 1
        daily[date]["duration"] += m["total_duration_secs"]
        daily[date]["turns"] += m["num_user_turns"]
        daily[date]["tools"] += m["total_tool_uses"]
        daily[date]["code_chars"] += m.get("total_code_chars", 0)
        daily[date]["score_sum"] += compute_practice_score(m)

    result = []
    for date in sorted(daily.keys()):
        d = daily[date]
        result.append({
            "date": date,
            "sessions": d["sessions"],
            "duration_mins": round(d["duration"] / 60, 1),
            "turns": d["turns"],
            "tools": d["tools"],
            "code_chars": d["code_chars"],
            "avg_score": round(d["score_sum"] / d["sessions"]),
        })
    return result


def compute_code_stats(sessions_with_metrics):
    """Aggregate code output by language, domain, model."""
    by_lang = Counter()
    by_domain = Counter()
    by_model = Counter()

    for s, m in sessions_with_metrics:
        for lang, chars in s.get("code_blocks", []):
            by_lang[lang] += chars
            by_domain[s.get("domain", "general")] += chars
            by_model[s.get("model", "unknown")] += chars

    return {
        "by_language": dict(by_lang.most_common(10)),
        "by_domain": dict(by_domain.most_common(10)),
        "by_model": dict(by_model.most_common(5)),
        "total_chars": sum(by_lang.values()),
    }


def generate_weekly_digest(all_sessions_metrics):
    """Generate comprehensive weekly insights."""
    if not all_sessions_metrics:
        return []

    insights = []
    n = len(all_sessions_metrics)

    durations = [m["total_duration_secs"] for _, m in all_sessions_metrics]
    total_time = sum(durations)
    avg_dur = total_time / n
    total_loops = sum(m["failure_loops"] for _, m in all_sessions_metrics)
    scores = [compute_practice_score(m) for _, m in all_sessions_metrics]
    avg_score = sum(scores) / len(scores)

    insights.append({"type": "info", "message": f"Week: {n} sessions, {total_time/3600:.1f}h AI time, avg score {avg_score:.0f}/100."})

    if avg_score > 70:
        insights.append({"type": "achievement", "message": f"Strong practice score ({avg_score:.0f}/100)."})
    elif avg_score < 40:
        insights.append({"type": "warning", "message": f"Low practice score ({avg_score:.0f}/100). Review anti-pattern insights."})

    if total_loops > 0:
        insights.append({"type": "warning", "message": f"{total_loops} failure loops. Review complex tasks."})

    # Domains
    domains = Counter(s.get("domain", "general") for s, _ in all_sessions_metrics)
    top = domains.most_common(3)
    insights.append({"type": "info", "message": f"Top domains: {', '.join(f'{d}({c})' for d, c in top)}"})

    # Trends
    insights.extend(_detect_trends(all_sessions_metrics))

    # Skills
    skills = discover_skills([s for s, _ in all_sessions_metrics])
    if skills:
        insights.append({"type": "info", "message": f"Found {len(skills)} repeated prompt patterns → potential reusable skills."})

    return insights


def _detect_trends(sessions_with_metrics):
    if len(sessions_with_metrics) < 6:
        return []
    insights = []
    half = len(sessions_with_metrics) // 2
    first = sessions_with_metrics[:half]
    second = sessions_with_metrics[half:]

    s1 = sum(compute_practice_score(m) for _, m in first) / len(first)
    s2 = sum(compute_practice_score(m) for _, m in second) / len(second)
    if s2 > s1 + 5:
        insights.append({"type": "achievement", "message": f"Score improving: {s1:.0f} → {s2:.0f}."})
    elif s2 < s1 - 5:
        insights.append({"type": "warning", "message": f"Score declining: {s1:.0f} → {s2:.0f}."})

    return insights


def _compute_duration(session, requests):
    if requests:
        starts = [r.get("request_start_timestamp_ms", 0) for r in requests if r.get("request_start_timestamp_ms")]
        ends = [r.get("stream_end_timestamp_ms", 0) for r in requests if r.get("stream_end_timestamp_ms")]
        if starts and ends:
            return (max(ends) - min(starts)) / 1000
    created = session.get("created_at", "")
    updated = session.get("updated_at", "")
    if created and updated:
        try:
            t1 = datetime.fromisoformat(created.replace("Z", "+00:00"))
            t2 = datetime.fromisoformat(updated.replace("Z", "+00:00"))
            return max((t2 - t1).total_seconds(), 0)
        except (ValueError, TypeError):
            pass
    return 0


def _detect_failure_loops(turns):
    loops = 0
    consecutive = 0
    for t in turns:
        if t.get("is_tool_use"):
            consecutive += 1
        else:
            if consecutive >= 6:
                loops += 1
            consecutive = 0
    if consecutive >= 6:
        loops += 1
    return loops


def _prompt_similarity(a, b):
    a_words = set(a.lower().split())
    b_words = set(b.lower().split())
    if not a_words or not b_words:
        return 0
    return len(a_words & b_words) / max(len(a_words | b_words), 1)
