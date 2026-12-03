"""Terminal views for Daybook."""

from __future__ import annotations

import os
import shutil
import sys
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

from .dates import (
    WEEKDAY_ABBR,
    add_days,
    fmt_long,
    fmt_short,
    is_key,
    key_of,
    mon_idx,
    parse_key,
)
from .model import (
    carry_source,
    day_tasks,
    numbered_tasks,
    open_groups,
    progress,
    short_id,
)
from .stats import level, stats

PALETTE = {
    "ink": ("23;32;49", 234),
    "ink2": ("58;69;88", 236),
    "muted": ("91;101;118", 244),
    "line": ("220;225;231", 252),
    "accent": ("46;73;201", 26),
    "warn": ("164;70;46", 131),
    "h1": ("203;212;243", 189),
    "h2": ("152;169;234", 111),
    "h3": ("93;118;217", 62),
    "h4": ("46;73;201", 26),
}


def _truecolor_supported() -> bool:
    if not sys.stdout.isatty():
        return False
    color_term = os.environ.get("COLORTERM", "").lower()
    term_name = os.environ.get("TERM", "").lower()
    return color_term in ("truecolor", "24bit") or "truecolor" in term_name


class Style:
    def __init__(self, color: bool = True, ascii: bool = False) -> None:
        self.color = color
        self.ascii = ascii
        self.truecolor = _truecolor_supported()

    def s(
        self,
        text: str,
        fg: Optional[str] = None,
        bold: bool = False,
        dim: bool = False,
        underline: bool = False,
        strike: bool = False,
    ) -> str:
        if not self.color or not text:
            return text
        codes: List[str] = []
        if bold:
            codes.append("1")
        if dim:
            codes.append("2")
        if underline:
            codes.append("4")
        if strike:
            codes.append("9")
        if fg in PALETTE:
            rgb, indexed = PALETTE[fg]
            if self.truecolor:
                codes.append("38;2;" + rgb)
            else:
                codes.append("38;5;%d" % indexed)
        if not codes:
            return text
        return "\x1b[%sm%s\x1b[0m" % (";".join(codes), text)


def glyphs(style: Style) -> Dict[str, Any]:
    if style.ascii:
        return {
            "open": "[ ]",
            "done": "[x]",
            "block": "#",
            "shade": "-",
            "levels": [".", "-", "=", "+", "#"],
            "cross": "x",
            "sep": "|",
            "dash": "-",
            "ellipsis": "...",
            "arrow": "->",
            "track": ".",
        }
    return {
        "open": "○",
        "done": "✓",
        "block": "█",
        "shade": "░",
        "levels": ["·", "░", "▒", "▓", "█"],
        "cross": "×",
        "sep": "·",
        "dash": "–",
        "ellipsis": "…",
        "arrow": "→",
        "track": "·",
    }


def _clean_text(value: Any) -> str:
    raw = str(value or "")
    cleaned = "".join(character if character.isprintable() else " " for character in raw)
    return " ".join(cleaned.split()) or "(empty)"


def display_width(text: str) -> int:
    """Terminal columns used by ``text`` (CJK and emoji count as two)."""
    width = 0
    for character in str(text):
        if unicodedata.combining(character):
            continue
        if unicodedata.category(character) in ("Mn", "Me", "Cf"):
            continue
        width += 2 if unicodedata.east_asian_width(character) in ("W", "F") else 1
    return width


def terminal_width() -> int:
    try:
        columns = shutil.get_terminal_size(fallback=(80, 24)).columns
    except OSError:  # pragma: no cover - unusual terminal setups
        columns = 80
    return max(20, columns)


def _wrap_text(text: str, width: Optional[int]) -> List[str]:
    """Wrap plain text to ``width`` display columns, breaking long words."""
    if not width or width <= 0:
        return [text]
    words = text.split()
    if not words:
        return [""]
    lines: List[str] = []
    current = ""
    for word in words:
        candidate = word if not current else current + " " + word
        if display_width(candidate) <= width:
            current = candidate
            continue
        if current:
            lines.append(current)
            current = ""
        while display_width(word) > width:
            chunk = ""
            for character in word:
                if chunk and display_width(chunk + character) > width:
                    break
                chunk += character
            if not chunk:
                chunk = word[0]
            lines.append(chunk)
            word = word[len(chunk):]
        current = word
    if current:
        lines.append(current)
    return lines or [""]


def task_text(task: Dict[str, Any]) -> str:
    return _clean_text(task.get("text"))


def _plain(text: Any) -> str:
    return _clean_text(text)


def _carried_tag(task: Dict[str, Any], marks: Dict[str, Any]) -> Optional[str]:
    try:
        carried = int(task.get("carryCount") or 0)
    except (TypeError, ValueError):
        carried = 0
    if carried <= 0:
        return None
    if carried == 1:
        return "carried over"
    return "carried %d%s" % (carried, marks["cross"])


def _bar(style: Style, done: int, total: int, width: int = 10) -> str:
    marks = glyphs(style)
    filled = round(done / total * width) if total else 0
    filled = max(0, min(width, filled))
    return style.s(marks["block"] * filled, fg="accent") + style.s(
        marks["shade"] * (width - filled), fg="line"
    )


def _task_line(
    task: Dict[str, Any],
    index: int,
    width: int,
    all_tasks: List[Dict[str, Any]],
    style: Style,
    moved: bool = False,
    width_limit: Optional[int] = None,
) -> str:
    marks = glyphs(style)
    done = bool(task.get("done"))
    if done:
        mark_plain = marks["done"]
        mark = style.s(mark_plain, fg="accent", bold=True)
    else:
        mark_plain = marks["open"]
        mark = style.s(mark_plain, fg="muted")

    tags: List[str] = []
    carried = _carried_tag(task, marks)
    if carried:
        tags.append(carried)
    if moved and not done and task.get("carriedTo"):
        target = task.get("carriedTo")
        if is_key(target):
            tags.append("moved to %s" % fmt_short(parse_key(target)))
    tag_plain = "".join("  [%s]" % tag for tag in tags)
    tag_text = "".join("  " + style.s("[%s]" % tag, fg="muted") for tag in tags)
    identifier_plain = "#" + short_id(task, all_tasks)
    identifier = style.s(identifier_plain, fg="muted", dim=True)

    number_plain = str(index).rjust(width)
    number = style.s(number_plain, fg="muted")
    prefix_plain = "  %s  %s  " % (number_plain, mark_plain)
    prefix = "  %s  %s  " % (number, mark)
    continuation = " " * display_width(prefix_plain)

    suffix_plain = tag_plain + "  " + identifier_plain
    suffix = tag_text + "  " + identifier
    available = None
    if width_limit:
        available = width_limit - display_width(prefix_plain) - display_width(suffix_plain)
        if available < 8:
            available = 8

    body = task_text(task)
    chunks = _wrap_text(body, available)
    lines = []
    for position, chunk in enumerate(chunks):
        body_text = style.s(chunk, fg="muted", strike=True) if done else chunk
        line = (prefix if position == 0 else continuation) + body_text
        if position == len(chunks) - 1:
            line += suffix
        lines.append(line)
    return "\n".join(lines)


def _task_lines(
    data: Dict[str, Any],
    day: str,
    style: Style,
    moved: bool = False,
    width_limit: Optional[int] = None,
) -> List[str]:
    entries = numbered_tasks(data, day)
    if not entries:
        return []
    tasks = day_tasks(data, day)
    width = len(str(max(number for number, _ in entries)))
    open_count = sum(1 for _, task in entries if not task.get("done"))
    lines: List[str] = []

    if open_count == 0:
        lines.append("  " + style.s("Done %s %d" % (glyphs(style)["sep"], len(entries)), fg="muted", bold=True))
    for position, (number, task) in enumerate(entries):
        if open_count and open_count < len(entries) and position == open_count:
            lines.append("")
            lines.append(
                "  "
                + style.s(
                    "Done %s %d" % (glyphs(style)["sep"], len(entries) - open_count),
                    fg="muted",
                    bold=True,
                )
            )
        lines.append(
            _task_line(
                task,
                number,
                width,
                tasks,
                style,
                moved,
                width_limit=width_limit,
            )
        )
    return lines


def render_today(
    data: Dict[str, Any],
    today: str,
    style: Style,
    prefix: str = "daybook ",
) -> str:
    marks = glyphs(style)
    date = parse_key(today)
    width_limit = terminal_width()
    done, total = progress(data, today)
    lines = [style.s(fmt_long(date), bold=True)]

    if total:
        percent = round(done / total * 100)
        lines.append(
            "%s  %s"
            % (
                _bar(style, done, total),
                style.s(
                    "%d of %d done  %s  %d%%" % (done, total, marks["sep"], percent),
                    fg="muted",
                ),
            )
        )
    else:
        lines.append(style.s("Nothing logged yet", fg="muted"))

    lines.append("")
    if total:
        lines.extend(_task_lines(data, today, style, width_limit=width_limit))
    else:
        lines.append(
            "  "
            + style.s("Add one:", fg="muted")
            + '  %sadd "what needs doing today?"' % prefix
        )

    source = carry_source(data, today)
    if source:
        previous, candidates = source
        lines.append("")
        lines.append(
            "  "
            + style.s(
                "%d unfinished from %s"
                % (len(candidates), fmt_short(parse_key(previous))),
                fg="ink2",
                bold=True,
            )
        )
        for index, task in enumerate(candidates, 1):
            lines.append(
                "    " + style.s("c%d" % index, fg="muted") + "  " + task_text(task)
            )
        lines.append(
            "  "
            + style.s("%scarry" % prefix, fg="accent")
            + style.s("  bring all  %s  " % marks["sep"], fg="muted")
            + style.s("%sdismiss" % prefix, fg="accent")
            + style.s("  skip", fg="muted")
        )
        lines.append(
            "  "
            + style.s("%scarry c1 c2" % prefix, fg="accent")
            + style.s("  pick specific", fg="muted")
        )

    return "\n".join(lines)


def render_show(data: Dict[str, Any], day: str, style: Style) -> str:
    marks = glyphs(style)
    date = parse_key(day)
    width_limit = terminal_width()
    done, total = progress(data, day)
    lines = [style.s(fmt_long(date), bold=True)]

    if total:
        percent = round(done / total * 100)
        lines.append(
            "%s  %s"
            % (
                _bar(style, done, total),
                style.s(
                    "%d of %d done  %s  %d%%" % (done, total, marks["sep"], percent),
                    fg="muted",
                ),
            )
        )
        lines.append("")
        lines.extend(
            _task_lines(data, day, style, moved=True, width_limit=width_limit)
        )
    else:
        lines.append(style.s("Nothing logged this day.", fg="muted"))
    return "\n".join(lines)


def render_open(data: Dict[str, Any], today: str, style: Style) -> str:
    """All unfinished tasks from past days, grouped by age."""
    marks = glyphs(style)
    groups = open_groups(data, today)
    total = sum(len(tasks) for _, tasks in groups)
    lines = [
        style.s("Open tasks", bold=True),
        style.s(
            "%d unfinished task%s from earlier days"
            % (total, "" if total == 1 else "s"),
            fg="muted",
        ),
        "",
    ]
    if not groups:
        lines.append(style.s("  Nothing is waiting from an earlier day.", fg="muted"))
        return "\n".join(lines)

    today_date = parse_key(today)
    flat = [task for _, tasks in groups for task in tasks]
    for key, tasks in groups:
        age = (today_date - parse_key(key)).days
        heading = "%s  %s  %s" % (
            fmt_short(parse_key(key)),
            marks["sep"],
            "%d day%s ago" % (age, "" if age == 1 else "s"),
        )
        lines.append("  " + style.s(heading, fg="ink2", bold=True))
        for task in tasks:
            identifier = style.s("#" + short_id(task, flat), fg="muted", dim=True)
            lines.append("    " + task_text(task) + "  " + identifier)
    lines.append("")
    lines.append(
        style.s(
            "  daybook carry #id  %s  bring one forward   %s  daybook carry  "
            "(latest day)" % (marks["sep"], marks["sep"]),
            fg="muted",
        )
    )
    return "\n".join(lines)


def render_history(
    data: Dict[str, Any], today: str, style: Style, weeks: int = 26
) -> str:
    marks = glyphs(style)
    weeks = max(1, min(int(weeks), 104))
    today_date = parse_key(today)
    start = add_days(today_date, -mon_idx(today_date) - 7 * (weeks - 1))
    columns = [
        [add_days(start, week * 7 + row) for row in range(7)] for week in range(weeks)
    ]

    logged = 0
    days = data.get("days")
    if isinstance(days, dict):
        logged = sum(
            1 for key, tasks in days.items() if is_key(key) and isinstance(tasks, list) and tasks
        )

    lines = [
        style.s("History", bold=True),
        style.s(
            "%d weeks  %s  %s to %s  %s  %d day%s logged"
            % (
                weeks,
                marks["sep"],
                fmt_short(start),
                fmt_short(today_date),
                marks["sep"],
                logged,
                "" if logged == 1 else "s",
            ),
            fg="muted",
        ),
        "",
    ]

    width = weeks * 2 + 2
    labels = [" "] * width
    last_month = None
    for week, column in enumerate(columns):
        first_of_new_month = next(
            (day for day in column if day.month != last_month), None
        )
        if first_of_new_month is not None:
            last_month = first_of_new_month.month
            for offset, character in enumerate(first_of_new_month.strftime("%b")):
                position = week * 2 + offset
                if position < width:
                    labels[position] = character
    lines.append("     " + style.s("".join(labels).rstrip(), fg="muted"))

    level_colors = ["muted", "h1", "h2", "h3", "h4"]
    for row in range(7):
        label = WEEKDAY_ABBR[row] if row % 2 == 0 else ""
        cells = []
        for week in range(weeks):
            date = columns[week][row]
            key = key_of(date)
            if key > today:
                cells.append("  ")
                continue
            shade = level(day_tasks(data, key))
            glyph = marks["levels"][shade]
            cells.append(
                style.s(
                    glyph,
                    fg=level_colors[shade],
                    bold=(key == today),
                    underline=(key == today),
                )
                + " "
            )
        lines.append(style.s(label.ljust(4), fg="muted") + " " + "".join(cells).rstrip())

    lines.append("")
    legend = "     " + style.s("Less", fg="muted") + "  "
    legend += " ".join(
        style.s(glyph, fg=color)
        for glyph, color in zip(marks["levels"], level_colors)
    )
    legend += "  " + style.s("All done", fg="muted")
    lines.append(legend)
    lines.append(
        "     "
        + style.s(
            "daybook show <date>  inspect a day  %s  daybook search <query>"
            % marks["sep"],
            fg="muted",
        )
    )
    return "\n".join(lines)


def render_search(
    query: str,
    matches: List[Tuple[str, Dict[str, Any]]],
    total: int,
    style: Style,
) -> str:
    marks = glyphs(style)
    lines = [
        style.s("Search", bold=True),
        style.s(
            '"%s"  %s  %d match%s'
            % (query, marks["sep"], total, "" if total == 1 else "es"),
            fg="muted",
        ),
        "",
    ]
    if not matches:
        lines.append(style.s('  No tasks match "%s".' % query, fg="muted"))
        return "\n".join(lines)

    for key, task in matches:
        done = bool(task.get("done"))
        mark = (
            style.s(marks["done"], fg="accent") if done else style.s(marks["open"], fg="muted")
        )
        body = task_text(task)
        if done:
            body = style.s(body, fg="muted", strike=True)
        lines.append(
            "  %s  %s  %s"
            % (style.s(fmt_short(parse_key(key)).ljust(12), fg="muted"), mark, body)
        )

    if total > len(matches):
        lines.append("")
        lines.append(
            style.s(
                "  %s %d more; refine the query or raise --limit"
                % (marks["ellipsis"], total - len(matches)),
                fg="muted",
            )
        )
    return "\n".join(lines)


def render_insights(data: Dict[str, Any], today: str, style: Style) -> str:
    marks = glyphs(style)
    result = stats(data, today)

    def rate(window: Dict[str, Any]) -> str:
        return marks["dash"] if window["rate"] is None else "%d%%" % window["rate"]

    lines = [
        style.s("Insights", bold=True),
        style.s("How your days have gone, based on what you've logged.", fg="muted"),
        "",
    ]

    figures = [
        ("Completed, last 7 days", rate(result["w7"])),
        ("Completed, last 30 days", rate(result["w30"])),
        ("Tasks finished in 30 days", str(result["w30"]["done"])),
        ("Days logged out of 30", str(result["w30"]["logged"])),
    ]
    label_width = max(len(label) for label, _ in figures)
    for label, value in figures:
        lines.append(
            "  %s  %s" % (label.ljust(label_width), style.s(value, bold=True))
        )

    lines.append("")
    lines.append(style.s("Tasks finished by weekday", bold=True))
    lines.append(style.s("Average per logged day", fg="muted"))
    busiest = max([weekday["avg"] for weekday in result["weekday"]] + [1.0])
    bar_width = 12
    for weekday in result["weekday"]:
        filled = round(weekday["avg"] / busiest * bar_width) if weekday["avg"] else 0
        bar = style.s(marks["block"] * filled, fg="accent") + style.s(
            marks["track"] * (bar_width - filled), fg="line"
        )
        value = ("%.1f" % weekday["avg"]) if weekday["avg"] else marks["dash"]
        lines.append("  %s  %s  %s" % (weekday["name"], bar, value))

    lines.append("")
    lines.append(style.s("Keeps slipping", bold=True))
    lines.append(style.s("Open tasks you've carried forward", fg="muted"))
    if result["slipping"]:
        for item in result["slipping"]:
            lines.append(
                "  %s  %s"
                % (
                    _plain(item["text"]),
                    style.s(
                        "carried %d%s" % (item["count"], marks["cross"]), fg="warn"
                    ),
                )
            )
    else:
        lines.append(style.s("  Nothing is being carried forward right now.", fg="muted"))

    lines.append("")
    streak = result["streak"]
    if streak:
        streak_text = "%d day%s in a row with something done" % (
            streak,
            "" if streak == 1 else "s",
        )
    else:
        streak_text = "No streak yet"
    lines.append(style.s("Streak", bold=True) + "  " + streak_text)
    return "\n".join(lines)
