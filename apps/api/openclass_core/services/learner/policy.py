"""Replay the current valid assessments; editing an old result changes its successors."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

POLICY_VERSION = 1


def project(attempts, now=None, timezone_name="UTC"):
    now = now or datetime.now(timezone.utc)
    zone = ZoneInfo(timezone_name)
    status, due, last = "unchecked", None, None
    independent_dates, questions = set(), set()
    evidence = []
    for row in attempts:
        if row["result"] in {"pending", "void"} or row["method"] == "step":
            continue
        at = datetime.fromisoformat(row["answered_at"])
        independent = (
            row["result"] == "correct" and not row["hint_used"] and row["method"] in {"key", "rubric"}
        )
        if independent:
            if row["question_key"] not in questions:
                independent_dates.add(at.astimezone(zone).date())
                questions.add(row["question_key"])
            n = len(independent_dates)
            status = "stable" if n >= 2 else "checking"
            interval = (3, 7, 14, 30)[min(n, 4) - 1]
        else:
            independent_dates.clear()
            questions.clear()
            status = "checking" if row["result"] == "correct" else "practice"
            interval = 1
        last = row["id"]
        evidence.append(last)
        due = at + timedelta(days=interval)
    if status == "stable" and due and due.astimezone(zone).date() < now.astimezone(zone).date():
        status = "recheck"
    return {
        "state": status,
        "due_at": due.isoformat() if due else None,
        "due": bool(due and due.astimezone(zone).date() <= now.astimezone(zone).date()),
        "last_evidence_id": last,
        "evidence_count": len(evidence),
        "independent_days": len(independent_dates),
        "policy_version": POLICY_VERSION,
    }
