"""Task operations shared by the CLI subcommands and the interactive session."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .dates import fmt_short, parse_key, today_key
from .errors import UserError
from .model import (
    carry_source,
    carry_tasks,
    day_tasks,
    dismiss_carry,
    ensure_day,
    new_id,
    now_ms,
    open_groups,
    progress,
)
from .render import Style, glyphs, task_text
from .store import Store


@dataclass
class Result:
    lines: List[str] = field(default_factory=list)
    changed: bool = False


def _status(style: Style, data: Dict[str, Any], day: str) -> str:
    done, total = progress(data, day)
    if not total:
        return style.s("No tasks today", fg="muted")
    return style.s("%d of %d done" % (done, total), fg="muted")


def _line(style: Style, mark: str, number: int, text: str, fg: str = "accent") -> str:
    return "%s %s  %s" % (
        style.s(mark, fg=fg),
        style.s(str(number), fg="muted"),
        text,
    )


def _resolve_refs(
    tasks: List[Dict[str, Any]], refs: List[str], label: str = "task"
) -> List[Tuple[int, Dict[str, Any]]]:
    """Resolve 1-based creation-order numbers, #ids and unique id prefixes."""
    chosen: List[Tuple[int, Dict[str, Any]]] = []
    seen = set()
    plural = label + "s"

    for ref in refs:
        value = (ref or "").strip()
        if value.startswith("#"):
            value = value[1:]
        if not value:
            raise UserError("empty %s reference" % label)

        if value.isdigit():
            number = int(value)
            if not 1 <= number <= len(tasks):
                if not tasks:
                    raise UserError("there are no %s today" % plural)
                raise UserError(
                    "no %s numbered %d (there are %d)"
                    % (label, number, len(tasks))
                )
            task = tasks[number - 1]
        else:
            lowered = value.lower()
            matches = [
                (index + 1, task)
                for index, task in enumerate(tasks)
                if str(task.get("id") or "").lower().startswith(lowered)
            ]
            if not matches:
                raise UserError("no %s matches '%s'" % (label, ref))
            if len(matches) > 1:
                raise UserError(
                    "'%s' matches %d %ss; use more characters"
                    % (ref, len(matches), label)
                )
            number, task = matches[0]

        if id(task) not in seen:
            seen.add(id(task))
            chosen.append((number, task))

    return chosen


def _collect_open_refs(
    groups: List[Tuple[str, List[Dict[str, Any]]]],
    source: Optional[Tuple[str, List[Dict[str, Any]]]],
    refs: List[str],
) -> List[Tuple[str, Dict[str, Any]]]:
    """Resolve cN refs against the latest offer and #id refs across all days."""
    latest_day = source[0] if source else None
    latest = source[1] if source else []
    flat = [task for _, tasks in groups for task in tasks]
    task_days = {
        id(task): day for day, tasks in groups for task in tasks
    }
    chosen: List[Tuple[str, Dict[str, Any]]] = []
    seen = set()

    for ref in refs:
        value = (ref or "").strip()
        if len(value) > 1 and value[0] in ("c", "C") and value[1:].isdigit():
            value = value[1:]

        if value.isdigit():
            if not latest:
                raise UserError(
                    "there are no unfinished tasks from an earlier day"
                )
            _, task = _resolve_refs(latest, [value], label="unfinished task")[0]
            day = latest_day
        else:
            _, task = _resolve_refs(flat, [value], label="open task")[0]
            day = task_days[id(task)]

        if id(task) not in seen:
            seen.add(id(task))
            chosen.append((day, task))
    return chosen


def add(
    store: Store, style: Style, text: str, done: bool = False
) -> Result:
    text = " ".join(text.split()).strip()
    if not text:
        raise UserError("task text is empty")

    today = today_key()
    with store.edit(label="add") as data:
        task = {
            "id": new_id(),
            "text": text,
            "done": bool(done),
            "createdAt": now_ms(),
        }
        if done:
            task["doneAt"] = now_ms()
        tasks = ensure_day(data, today)
        tasks.append(task)
        number = len(tasks)
        status = _status(style, data, today)

    marks = glyphs(style)
    line = _line(
        style, marks["done"] if done else "+", number, task_text(task)
    )
    if done:
        line += style.s("  (done)", fg="muted")
    return Result([line, status], changed=True)


def set_done(
    store: Store, style: Style, refs: List[str], done: bool = True
) -> Result:
    if not refs:
        raise UserError("give at least one task number")

    today = today_key()
    marks = glyphs(style)
    with store.edit(label="done" if done else "undone") as data:
        tasks = day_tasks(data, today)
        if not tasks:
            raise UserError("there are no tasks today")
        chosen = _resolve_refs(tasks, refs)
        stamp = now_ms()
        for _, task in chosen:
            if done:
                if not task.get("done"):
                    task["done"] = True
                    task["doneAt"] = stamp
            else:
                task["done"] = False
                task["doneAt"] = None
        status = _status(style, data, today)

    lines = []
    for number, task in chosen:
        if done:
            lines.append(
                _line(style, marks["done"], number, task_text(task))
            )
        else:
            lines.append(
                _line(style, marks["open"], number, task_text(task), fg="muted")
            )
    lines.append(status)
    return Result(lines, changed=True)


def edit(store: Store, style: Style, ref: str, text: str) -> Result:
    text = " ".join(text.split()).strip()
    if not text:
        raise UserError("new task text is empty")

    today = today_key()
    with store.edit(label="edit") as data:
        tasks = day_tasks(data, today)
        if not tasks:
            raise UserError("there are no tasks today")
        number, task = _resolve_refs(tasks, [ref])[0]
        task["text"] = text

    return Result(
        [_line(style, "~", number, task_text(task), fg="muted")],
        changed=True,
    )


def remove(store: Store, style: Style, refs: List[str]) -> Result:
    if not refs:
        raise UserError("give at least one task number")

    today = today_key()
    store.snapshot("pre-rm")
    with store.edit(label="rm") as data:
        tasks = day_tasks(data, today)
        if not tasks:
            raise UserError("there are no tasks today")
        chosen = _resolve_refs(tasks, refs)
        removed = {id(task) for _, task in chosen}
        data["days"][today] = [
            task for task in day_tasks(data, today) if id(task) not in removed
        ]
        status = _status(style, data, today)

    lines = [
        _line(style, "-", number, task_text(task), fg="warn")
        for number, task in chosen
    ]
    lines.append(status)
    return Result(lines, changed=True)


def carry(
    store: Store,
    style: Style,
    refs: Optional[List[str]] = None,
    list_only: bool = False,
) -> Result:
    today = today_key()
    marks = glyphs(style)
    data = store.load()
    source = carry_source(data, today)
    groups = open_groups(data, today)

    if list_only:
        if not source:
            return Result(
                [
                    style.s(
                        "Nothing to carry. No unfinished tasks from an earlier day.",
                        fg="muted",
                    )
                ]
            )
        previous, candidates = source
        lines = [
            style.s(
                "Unfinished from %s" % fmt_short(parse_key(previous)), bold=True
            )
        ]
        for index, task in enumerate(candidates, 1):
            lines.append(
                "  " + style.s("c%d" % index, fg="muted") + "  " + task_text(task)
            )
        lines.append(
            style.s("  daybook carry  (all)  %s  daybook carry c1 c2" % marks["sep"], fg="muted")
        )
        return Result(lines)

    if not refs or any(ref.lower() == "all" for ref in refs):
        if not source:
            return Result(
                [
                    style.s(
                        "Nothing to carry. No unfinished tasks from an earlier day.",
                        fg="muted",
                    )
                ]
            )
        selected = [(source[0], task) for task in source[1]]
    else:
        selected = _collect_open_refs(groups, source, refs)

    with store.edit(label="carry") as data:
        waiting = {}
        for day, tasks in open_groups(data, today):
            for task in tasks:
                waiting[str(task.get("id") or "")] = (day, task)

        picked: List[Tuple[str, Dict[str, Any]]] = []
        picked_by_day: Dict[str, List[Dict[str, Any]]] = {}
        seen = set()
        for _, task in selected:
            identifier = str(task.get("id") or "")
            found = waiting.get(identifier)
            if not found or identifier in seen:
                continue
            seen.add(identifier)
            day, current = found
            picked.append((day, current))
            picked_by_day.setdefault(day, []).append(current)

        if not picked:
            raise UserError("none of those tasks are still waiting to be carried")
        for day, tasks in picked_by_day.items():
            carry_tasks(data, today, day, tasks)
        status = _status(style, data, today)

    if len(picked_by_day) == 1:
        source_text = fmt_short(parse_key(picked[0][0]))
    else:
        source_text = "%d earlier days" % len(picked_by_day)
    lines = [
        "Carried %d task%s from %s"
        % (
            len(picked),
            "" if len(picked) == 1 else "s",
            source_text,
        )
    ]
    for _, task in picked:
        lines.append(
            "  " + style.s(marks["arrow"], fg="accent") + "  " + task_text(task)
        )
    lines.append(status)
    return Result(lines, changed=True)


def dismiss(store: Store, style: Style) -> Result:
    today = today_key()
    data = store.load()
    source = carry_source(data, today)
    if not source:
        return Result(
            [
                style.s(
                    "Nothing to dismiss. No unfinished tasks from an earlier day.",
                    fg="muted",
                )
            ]
        )

    previous, candidates = source
    with store.edit(label="dismiss") as data:
        dismiss_carry(data, today, previous)

    return Result(
        [
            "Dismissed %d unfinished task%s from %s for today"
            % (
                len(candidates),
                "" if len(candidates) == 1 else "s",
                fmt_short(parse_key(previous)),
            )
        ],
        changed=True,
    )


def wipe(store: Store, style: Style) -> Result:
    snapshot = store.snapshot("pre-wipe")
    with store.edit(label="wipe") as data:
        data["days"] = {}
        data["dismissed"] = {}

    lines = ["Erased all Daybook data."]
    if snapshot:
        lines.append(style.s("Backup before wipe: %s" % snapshot, fg="muted"))
    lines.append(style.s("Backups remain in %s" % store.backup_dir, fg="muted"))
    return Result(lines, changed=True)


def undo(store: Store, style: Style) -> Result:
    label = store.undo()
    if not label:
        raise UserError("nothing to undo")
    return Result([style.s("Undid %s." % label, fg="muted")], changed=True)
