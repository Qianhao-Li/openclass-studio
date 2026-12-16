"""Choose what to teach next from effective, account-scoped practice evidence."""
from .policy import project
from .store import attempts

GUIDE = """Use the private learning path only to adapt instruction within the student's goal.
For a planning request, propose a short ordered plan with the goal, next action and a concrete success
check. On repeated errors, distinguish missing prerequisite knowledge from a slip using one diagnostic
question, then explain the missing step differently. Let the student answer before revealing the solution.
After a hint fade the scaffolding and give a different, unaided question. For delayed practice use a
different context and do not repeat a memorized example. Do not force an exercise into a quick answer,
change the requested sequence, infer mastery from listening, or reveal private records in the board."""


def next_step(history, timezone, now=None):
    valid = [r for r in history if r["result"] not in ("pending", "void") and r["method"] != "step" and r["answered_at"]]
    status = project(valid, now=now, timezone_name=timezone)
    if not valid:
        return None
    last = valid[-1]
    misses = sum(r["result"] in ("incorrect", "partial") for r in valid[-3:])
    if last["result"] in ("incorrect", "partial"):
        mode = "diagnose_prerequisite" if misses >= 2 else "repair_step"
    elif last["hint_used"] or last["method"] not in ("key", "rubric"):
        mode = "fade_hint"
    elif status["due"]:
        mode = "delayed_transfer"
    elif status["state"] == "stable":
        mode = "advance"
    else:
        mode = "new_example"
    return {"next": mode, "evidence_count": len(valid), "independent_days":status["independent_days"],
            "next_review":status["due_at"], "due":status["due"], "state":status["state"]}


def path_for_lesson(conn, owner, lesson, selected, prefs):
    if not prefs["personalize"]:
        return []
    if not selected:
        selected = conn.execute(
            """SELECT g.id,g.title FROM learner_checks c JOIN learner_goals g
               ON g.id=c.goal_id AND g.owner_user_id=c.owner_user_id
               WHERE c.owner_user_id=? AND c.lesson_id=? AND g.retained=1
               AND c.result NOT IN ('pending','void') AND c.answered_at IS NOT NULL
               GROUP BY g.id,g.title ORDER BY max(c.answered_at) DESC,g.id LIMIT 12""",
            (owner,lesson)).fetchall()
    order = ["diagnose_prerequisite","repair_step","fade_hint","delayed_transfer","new_example","advance"]
    steps = []
    for row in selected[:12]:
        step = next_step(attempts(conn,owner,row["id"]),prefs["timezone"])
        if step:
            steps.append({"goal":row["title"], **step})
    steps.sort(key=lambda step:(order.index(step["next"]),step["next_review"] or ""))
    return steps[:min(6,prefs["daily_limit"])]


def writing_guidance():
    # Only the pedagogic strategy crosses into writing, never goals or private answers.
    from .continuity import teaching_input
    path = teaching_input().get("personal_review",{}).get("learning_path") or []
    from .memory import strategy
    mode = path[0]["next"] if path else strategy()
    if not mode:
        return ""
    return {
        "diagnose_prerequisite":"Include a brief prerequisite check with a contrasting example.",
        "repair_step":"Explain the reasoning step and make hidden assumptions explicit.",
        "fade_hint":"Demonstrate one step, then offer an independent variation without hints.",
        "delayed_transfer":"Use a transfer example with a different setting and a checkable outcome.",
        "advance":"Keep introductory review brief and show an application.",
        "new_example":"Give a different worked example followed by an optional independent check.",
    }[mode]
