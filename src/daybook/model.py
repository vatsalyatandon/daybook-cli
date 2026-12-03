"""Tasks and day records, using the same schema as the Daybook Mac app."""

from __future__ import annotations

import secrets
import time
from typing import Any, Dict, List, Optional, Tuple

from .dates import is_key

BASE36 = "0123456789abcdefghijklmnopqrstuvwxyz"


def base36(number: int) -> str:
    if number == 0:
        return "0"
    digits = []
    while number:
        number, remainder = divmod(number, 36)
        digits.append(BASE36[remainder])
    return "".join(reversed(digits))


def new_id() -> str:
    """A short, URL-safe id in the same spirit as the app's ids."""
    noise = "".join(secrets.choice(BASE36) for _ in range(7))
    stamp = base36(int(time.time() * 1000))
    return noise + stamp


def now_ms() -> int:
    return int(time.time() * 1000)


def empty_data() -> Dict[str, Any]:
    return {"days": {}, "dismissed": {}}


def day_tasks(data: Dict[str, Any], day: str) -> List[Dict[str, Any]]:
    days = data.get("days")
    if not isinstance(days, dict):
        return []
    tasks = days.get(day)
    return tasks if isinstance(tasks, list) else []


def ensure_day(data: Dict[str, Any], day: str) -> List[Dict[str, Any]]:
    days = data.get("days")
    if not isinstance(days, dict):
        days = {}
        data["days"] = days
    tasks = days.get(day)
    if not isinstance(tasks, list):
        tasks = []
        days[day] = tasks
    return tasks


def display_tasks(data: Dict[str, Any], day: str) -> List[Dict[str, Any]]:
    """Tasks in the order the app shows and the CLI numbers them."""
    tasks = day_tasks(data, day)
    open_tasks = [task for task in tasks if not task.get("done")]
    done_tasks = [task for task in tasks if task.get("done")]
    return open_tasks + done_tasks


def numbered_tasks(
    data: Dict[str, Any], day: str
) -> List[Tuple[int, Dict[str, Any]]]:
    """Tasks in display order with their stable creation-order numbers."""
    tasks = day_tasks(data, day)
    numbers = {id(task): index + 1 for index, task in enumerate(tasks)}
    return [
        (numbers[id(task)], task) for task in display_tasks(data, day)
    ]


def short_id(task: Dict[str, Any], tasks: List[Dict[str, Any]], minimum: int = 4) -> str:
    """Shortest unique prefix of the task id within a list."""
    raw = str(task.get("id") or "?")
    for size in range(minimum, len(raw) + 1):
        prefix = raw[:size]
        if sum(1 for other in tasks if str(other.get("id") or "?").startswith(prefix)) == 1:
            return prefix
    return raw


def progress(data: Dict[str, Any], day: str) -> Tuple[int, int]:
    tasks = countable_tasks(day_tasks(data, day))
    return sum(1 for task in tasks if task.get("done")), len(tasks)


def countable_tasks(tasks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Tasks that represent themselves in totals.

    A task carried forward leaves the original behind with ``carriedTo`` set;
    its descendant is the one that counts, so sources are excluded.
    """
    return [
        task
        for task in tasks
        if isinstance(task, dict) and not task.get("carriedTo")
    ]


def carry_source(
    data: Dict[str, Any], today: str
) -> Optional[Tuple[str, List[Dict[str, Any]]]]:
    """The most recent earlier logged day, if it has unfinished tasks to offer.

    Mirrors the Mac app: only the single latest earlier day is offered, and a
    dismissal for today hides it for the rest of the day.
    """
    days = data.get("days")
    if not isinstance(days, dict):
        return None

    candidates = [
        key
        for key, tasks in days.items()
        if isinstance(key, str)
        and is_key(key)
        and key < today
        and isinstance(tasks, list)
        and tasks
    ]
    if not candidates:
        return None

    previous = max(candidates)
    dismissed = data.get("dismissed")
    if isinstance(dismissed, dict) and dismissed.get(today) == previous:
        return None

    open_tasks = [
        task
        for task in days[previous]
        if isinstance(task, dict) and not task.get("done") and not task.get("carriedTo")
    ]
    if not open_tasks:
        return None
    return previous, open_tasks


def is_open_task(task: Any) -> bool:
    """A task that is still unfinished and has not been moved forward."""
    return (
        isinstance(task, dict)
        and not task.get("done")
        and not task.get("carriedTo")
    )


def open_groups(
    data: Dict[str, Any], today: str
) -> List[Tuple[str, List[Dict[str, Any]]]]:
    """Every past day with unfinished, not-yet-carried tasks, newest first."""
    days = data.get("days")
    if not isinstance(days, dict):
        return []
    groups: List[Tuple[str, List[Dict[str, Any]]]] = []
    for key in sorted(
        (key for key in days if isinstance(key, str) and is_key(key) and key < today),
        reverse=True,
    ):
        tasks = days.get(key)
        if not isinstance(tasks, list):
            continue
        waiting = [task for task in tasks if is_open_task(task)]
        if waiting:
            groups.append((key, waiting))
    return groups


def carry_tasks(
    data: Dict[str, Any],
    today: str,
    source: str,
    tasks: List[Dict[str, Any]],
) -> int:
    """Copy the selected tasks to today, tagging their source, like the app."""
    today_tasks = ensure_day(data, today)
    for task in tasks:
        task["carriedTo"] = today
        try:
            carry_count = int(task.get("carryCount") or 0) + 1
        except (TypeError, ValueError):
            carry_count = 1
        today_tasks.append(
            {
                "id": new_id(),
                "text": task.get("text", ""),
                "done": False,
                "createdAt": now_ms(),
                "carriedFrom": source,
                "carryCount": carry_count,
            }
        )
    return len(tasks)


def dismiss_carry(data: Dict[str, Any], today: str, source: str) -> None:
    dismissed = data.get("dismissed")
    if not isinstance(dismissed, dict):
        dismissed = {}
        data["dismissed"] = dismissed
    dismissed[today] = source
