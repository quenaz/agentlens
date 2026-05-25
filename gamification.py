"""Gamification: badges, streaks, and weekly challenges."""
from datetime import datetime, timedelta
from models import Badge, Streak


BADGES = {
    "sharpshooter": {"icon": "🎯", "name": "Sharpshooter", "desc": "5 sessions in a row with score >80"},
    "speed_demon": {"icon": "⚡", "name": "Speed Demon", "desc": "10 sessions under 3 min with no loops"},
    "delegator": {"icon": "🤖", "name": "Delegator", "desc": "Session with >95% autonomy and >30 tool calls"},
    "clean_coder": {"icon": "🧹", "name": "Clean Coder", "desc": "20 sessions with zero failure loops"},
    "polyglot": {"icon": "📚", "name": "Polyglot", "desc": "Code in 5+ languages in one week"},
    "streak_master": {"icon": "🔥", "name": "Streak Master", "desc": "7 consecutive active days"},
    "architect": {"icon": "🏗️", "name": "Architect", "desc": "Single prompt drives 50+ autonomous turns"},
    "skill_builder": {"icon": "🎓", "name": "Skill Builder", "desc": "Discovered 3+ reusable patterns"},
    "night_reformed": {"icon": "🌙", "name": "Night Owl Reformed", "desc": "No late-night sessions for 14 days"},
    "perfect_week": {"icon": "💯", "name": "Perfect Week", "desc": "Weekly avg score >85"},
}


def check_badges(db_session, user_id, all_metrics):
    """Check and award new badges based on session history."""
    existing = {b.badge_id for b in db_session.query(Badge).filter_by(user_id=user_id).all()}
    newly_awarded = []

    scores = [m.get("practice_score", 0) for m in all_metrics]
    durations = [m.get("total_duration_secs", 0) for m in all_metrics]
    loops = [m.get("failure_loops", 0) for m in all_metrics]
    autonomy = [m.get("autonomy_score", 0) for m in all_metrics]
    tools = [m.get("total_tool_uses", 0) for m in all_metrics]
    languages = [m.get("num_languages", 0) for m in all_metrics]

    # Sharpshooter: 5 consecutive scores >80
    if "sharpshooter" not in existing and _has_consecutive(scores, lambda s: s > 80, 5):
        newly_awarded.append("sharpshooter")

    # Speed Demon: 10 sessions <180s with no loops
    fast_clean = sum(1 for d, l in zip(durations, loops) if d < 180 and l == 0)
    if "speed_demon" not in existing and fast_clean >= 10:
        newly_awarded.append("speed_demon")

    # Delegator: any session with >95% autonomy and >30 tools
    if "delegator" not in existing and any(a > 0.95 and t > 30 for a, t in zip(autonomy, tools)):
        newly_awarded.append("delegator")

    # Clean Coder: 20 sessions with 0 loops
    if "clean_coder" not in existing and sum(1 for l in loops if l == 0) >= 20:
        newly_awarded.append("clean_coder")

    # Polyglot: any session with 5+ languages
    if "polyglot" not in existing and any(l >= 5 for l in languages):
        newly_awarded.append("polyglot")

    # Architect: session with <=2 user turns but 50+ total turns
    user_turns = [m.get("num_user_turns", 0) for m in all_metrics]
    total_turns = [m.get("num_total_turns", 0) for m in all_metrics]
    if "architect" not in existing and any(u <= 2 and t >= 50 for u, t in zip(user_turns, total_turns)):
        newly_awarded.append("architect")

    # Perfect Week: need weekly avg >85 (check last 7 sessions as proxy)
    if "perfect_week" not in existing and len(scores) >= 7:
        last7_avg = sum(scores[-7:]) / 7
        if last7_avg > 85:
            newly_awarded.append("perfect_week")

    # Award new badges
    for badge_id in newly_awarded:
        db_session.add(Badge(user_id=user_id, badge_id=badge_id))

    return newly_awarded


def update_streaks(db_session, user_id, today_str, today_metrics):
    """Update streak counters based on today's sessions."""
    streak_types = {
        "active": True,  # any session today
        "quality": all(m.get("practice_score", 0) > 70 for m in today_metrics) if today_metrics else False,
        "zero_loop": all(m.get("failure_loops", 0) == 0 for m in today_metrics) if today_metrics else False,
    }

    results = {}
    for stype, condition in streak_types.items():
        streak = db_session.query(Streak).filter_by(user_id=user_id, streak_type=stype).first()
        if not streak:
            streak = Streak(user_id=user_id, streak_type=stype, current_count=0, best_count=0, last_date="")
            db_session.add(streak)
            db_session.flush()

        if not condition:
            results[stype] = {"current": streak.current_count, "best": streak.best_count}
            continue

        yesterday = (datetime.strptime(today_str, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")

        if streak.last_date == today_str:
            # Already counted today
            pass
        elif streak.last_date == yesterday:
            # Consecutive day
            streak.current_count += 1
        else:
            # Streak broken, restart
            streak.current_count = 1

        streak.last_date = today_str
        if streak.current_count > streak.best_count:
            streak.best_count = streak.current_count

        # Check streak_master badge
        if stype == "active" and streak.current_count >= 7:
            existing = db_session.query(Badge).filter_by(user_id=user_id, badge_id="streak_master").first()
            if not existing:
                db_session.add(Badge(user_id=user_id, badge_id="streak_master"))

        results[stype] = {"current": streak.current_count, "best": streak.best_count}

    return results


def generate_challenge(all_metrics):
    """Generate a weekly challenge based on weaknesses."""
    if len(all_metrics) < 5:
        return {"text": "Complete 5 sessions to unlock weekly challenges.", "target": 5, "type": "warmup"}

    recent = all_metrics[-10:]
    avg_dur = sum(m.get("total_duration_secs", 0) for m in recent) / len(recent)
    avg_loops = sum(m.get("failure_loops", 0) for m in recent) / len(recent)
    avg_score = sum(m.get("practice_score", 0) for m in recent) / len(recent)
    avg_autonomy = sum(m.get("autonomy_score", 0) for m in recent) / len(recent)

    if avg_loops > 1:
        return {"text": "Zero failure loops in your next 5 sessions", "target": 5, "type": "zero_loops"}
    if avg_dur > 600:
        return {"text": "Keep all sessions under 10 minutes this week", "target": 7, "type": "short_sessions"}
    if avg_autonomy < 0.6:
        return {"text": "Achieve >80% autonomy in 3 sessions", "target": 3, "type": "high_autonomy"}
    if avg_score < 70:
        return {"text": "Score above 75 in your next 5 sessions", "target": 5, "type": "score_up"}
    return {"text": "Maintain your score above 80 for 7 sessions", "target": 7, "type": "maintain"}


def get_gamification_data(db_session, user_id, all_metrics, today_str, today_metrics):
    """Get complete gamification state."""
    # Check for new badges first
    new_badges = check_badges(db_session, user_id, all_metrics)

    # Update streaks
    streaks = update_streaks(db_session, user_id, today_str, today_metrics)

    db_session.commit()

    # Read all badges after awarding
    badges = db_session.query(Badge).filter_by(user_id=user_id).all()
    badge_list = [{"id": b.badge_id, **BADGES.get(b.badge_id, {}), "date": b.unlocked_at.strftime("%Y-%m-%d") if b.unlocked_at else ""} for b in badges]

    challenge = generate_challenge(all_metrics)

    return {
        "badges": badge_list,
        "new_badges": [{"id": b, **BADGES[b]} for b in new_badges],
        "streaks": streaks,
        "challenge": challenge,
        "total_badges": len(badge_list),
        "possible_badges": len(BADGES),
    }


def _has_consecutive(values, condition, count):
    """Check if there are `count` consecutive values meeting condition."""
    run = 0
    for v in values:
        if condition(v):
            run += 1
            if run >= count:
                return True
        else:
            run = 0
    return False
