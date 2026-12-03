"""Derived stats and history levels, using the Mac app's formulas."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from .dates import WEEKDAYS, add_days, is_key, key_of, parse_key
from .model import countable_tasks, day_tasks


def _done_count(tasks: List[Dict[str, Any]]) -> int:
    return sum(1 for task in countable_tasks(tasks) if task.get("done"))


def level(tasks: List[Dict[str, Any]]) -> int:
    """Completion shade for a day: 0 (nothing) through 4 (all done)."""
    counted = countable_tasks(tasks)
    if not counted:
        return 0
    ratio = _done_count(counted) / len(counted)
    if ratio >= 1:
        return 4
    if ratio >= 0.67:
        return 3
    if ratio >= 0.34:
        return 2
    return 1


def _window(data: Dict[str, Any], today: Any, days: int) -> Dict[str, Any]:
    total = 0
    done = 0
    logged = 0
    for offset in range(days):
        tasks = day_tasks(data, key_of(add_days(today, -offset)))
        if tasks:
            logged += 1
        counted = countable_tasks(tasks)
        total += len(counted)
        done += _done_count(counted)
    return {
        "rate": round(done / total * 100) if total else None,
        "done": done,
        "logged": logged,
        "total": total,
    }


def _any_done(data: Dict[str, Any], day: str) -> bool:
    return any(task.get("done") for task in day_tasks(data, day))


def stats(data: Dict[str, Any], today_key_string: str) -> Dict[str, Any]:
    today = parse_key(today_key_string)

    streak = 0
    cursor = today if _any_done(data, today_key_string) else add_days(today, -1)
    while _any_done(data, key_of(cursor)):
        streak += 1
        cursor = add_days(cursor, -1)
        if streak > 36600:  # sanity guard; a century of days is plenty
            break

    weekday_totals = [[0, 0] for _ in range(7)]  # [done, logged days]
    days = data.get("days")
    if isinstance(days, dict):
        for key, tasks in days.items():
            if not is_key(key) or not isinstance(tasks, list) or not tasks:
                continue
            parsed = parse_key(key)
            bucket = weekday_totals[parsed.weekday()]
            bucket[0] += _done_count(tasks)
            bucket[1] += 1

    slipping = []
    if isinstance(days, dict):
        for tasks in days.values():
            if not isinstance(tasks, list):
                continue
            for task in tasks:
                if not isinstance(task, dict):
                    continue
                try:
                    carried = int(task.get("carryCount") or 0)
                except (TypeError, ValueError):
                    carried = 0
                if carried > 0 and not task.get("carriedTo") and not task.get("done"):
                    slipping.append(
                        {"text": str(task.get("text") or ""), "count": carried}
                    )
    slipping.sort(key=lambda item: item["count"], reverse=True)

    return {
        "w7": _window(data, today, 7),
        "w30": _window(data, today, 30),
        "streak": streak,
        "weekday": [
            {
                "name": WEEKDAYS[index][:3],
                "avg": (values[0] / values[1]) if values[1] else 0.0,
            }
            for index, values in enumerate(weekday_totals)
        ],
        "slipping": slipping[:6],
    }


def search(
    data: Dict[str, Any],
    query: str,
    limit: int = 80,
    only: Optional[str] = None,
) -> Tuple[List[Tuple[str, Dict[str, Any]]], int]:
    """All tasks containing ``query``, newest day first.

    ``only`` is ``"open"`` or ``"done"`` to filter by state.
    """
    needle = query.strip().lower()
    if not needle:
        return [], 0

    matches: List[Tuple[str, Dict[str, Any]]] = []
    days = data.get("days")
    if not isinstance(days, dict):
        return [], 0

    for key in sorted((k for k in days if is_key(k)), reverse=True):
        for task in day_tasks(data, key):
            if needle not in str(task.get("text") or "").lower():
                continue
            if only == "open" and task.get("done"):
                continue
            if only == "done" and not task.get("done"):
                continue
            matches.append((key, task))
    return matches[:limit], len(matches)
