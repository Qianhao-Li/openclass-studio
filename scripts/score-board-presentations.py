"""Aggregate board presentation review events on stdin without emitting course content or IDs."""

from collections import Counter, defaultdict
import json
from statistics import median
import sys


def score(events):
    counts = Counter()
    tasks = defaultdict(Counter)
    elapsed, first = [], []
    answered = {"readable", "explained"}
    for event in events:
        if event.get("event_type") != "board_presentation_reflection":
            continue
        row = event.get("payload") or {}
        if row.get("status") != "completed":
            continue
        counts["reviews"] += 1
        for field, series in [("review_ms", elapsed), ("first_interactive_ms", first)]:
            if isinstance(row.get(field), (int, float)):
                series.append(row[field])
        goals = row.get("observation_delivery", [])
        if not goals:
            counts["without_goals"] += 1
        for item in goals:
            task = item.get("task", "other")
            if task not in {
                "lookup",
                "trend",
                "comparison",
                "composition",
                "structure",
                "sequence",
                "vary",
                "explain",
            }:
                task = "other"
            before, after = item.get("initial_review"), item.get("review")
            for group in (counts, tasks[task]):
                group["goals"] += 1
                group["initially_answerable"] += int(before in answered)
                group["initial_unknown"] += int(before is None or before == "unassessed")
                group["finally_answerable"] += int(after in answered)
                group["unassessed"] += int(after is None or after == "unassessed")
                group["contradicted"] += int(after == "contradicted")
                if item.get("interactive"):
                    group["interactive_requested"] += 1
                    group["interactive_evidenced"] += int(item.get("operated") is True and after in answered)
                if item.get("revised"):
                    group["revised"] += 1
                    group["repaired"] += int(
                        before in {"unsupported", "missing", "contradicted"} and after in answered
                    )
                    group["lost_answer"] += int(
                        before in answered and after in {"unsupported", "missing", "contradicted"}
                    )
    return {
        "counts": counts,
        "by_task": dict(tasks),
        "median_review_ms": median(elapsed) if elapsed else None,
        "median_first_interactive_ms": median(first) if first else None,
    }


if __name__ == "__main__":
    print(json.dumps(score(json.loads(line) for line in sys.stdin if line.strip()), indent=2, sort_keys=True))
