"""The ``daybook`` command line interface and session launcher."""

from __future__ import annotations

import argparse
import contextlib
import os
import sys
from typing import List, Optional

from . import __version__, actions
from .dates import DateError, key_of, parse_date_arg, today_key
from .errors import UserError
from .interop import (
    app_data_path,
    export_payload,
    export_to,
    merge_file,
    restore_file,
)
from .render import (
    Style,
    render_history,
    render_insights,
    render_open,
    render_search,
    render_show,
    render_today,
)
from .stats import search
from .store import Store, StoreError


EXAMPLES = """\
examples:
  daybook                          start the interactive session
  daybook add "write the memo"     add a task without opening it
  daybook today                    print today and exit
  daybook done 1                   tick a task
  daybook export                   write a file the Mac app can import
  daybook import file.json         bring a Daybook export in

in the session, type a task and press Enter:
  write the memo
  /done 1
  /carry
  /export
"""


def _print_result(result: actions.Result) -> int:
    for line in result.lines:
        print(line)
    return 0


def cmd_today(args: argparse.Namespace, store: Store, style: Style) -> int:
    print(render_today(store.load(), today_key(), style))
    return 0


def cmd_add(args: argparse.Namespace, store: Store, style: Style) -> int:
    return _print_result(
        actions.add(store, style, " ".join(args.text), done=args.done)
    )


def cmd_done(args: argparse.Namespace, store: Store, style: Style) -> int:
    return _print_result(actions.set_done(store, style, args.refs, True))


def cmd_undone(args: argparse.Namespace, store: Store, style: Style) -> int:
    return _print_result(actions.set_done(store, style, args.refs, False))


def cmd_undo(args: argparse.Namespace, store: Store, style: Style) -> int:
    return _print_result(actions.undo(store, style))


def cmd_edit(args: argparse.Namespace, store: Store, style: Style) -> int:
    return _print_result(
        actions.edit(store, style, args.ref, " ".join(args.text))
    )


def cmd_rm(args: argparse.Namespace, store: Store, style: Style) -> int:
    return _print_result(actions.remove(store, style, args.refs))


def cmd_carry(args: argparse.Namespace, store: Store, style: Style) -> int:
    return _print_result(
        actions.carry(
            store,
            style,
            args.refs or None,
            list_only=args.list,
        )
    )


def cmd_dismiss(args: argparse.Namespace, store: Store, style: Style) -> int:
    return _print_result(actions.dismiss(store, style))


def cmd_show(args: argparse.Namespace, store: Store, style: Style) -> int:
    try:
        day = parse_date_arg(args.date)
    except DateError as exc:
        raise UserError(str(exc)) from exc
    print(render_show(store.load(), key_of(day), style))
    return 0


def cmd_open(args: argparse.Namespace, store: Store, style: Style) -> int:
    print(render_open(store.load(), today_key(), style))
    return 0


def cmd_history(args: argparse.Namespace, store: Store, style: Style) -> int:
    print(render_history(store.load(), today_key(), style, weeks=args.weeks))
    return 0


def cmd_search(args: argparse.Namespace, store: Store, style: Style) -> int:
    query = " ".join(args.query).strip()
    if not query:
        raise UserError("search query is empty")
    if args.open and args.done:
        raise UserError("--open and --done are mutually exclusive")
    only = "open" if args.open else "done" if args.done else None
    matches, total = search(
        store.load(), query, limit=max(1, args.limit), only=only
    )
    print(render_search(query, matches, total, style))
    return 0


def cmd_insights(args: argparse.Namespace, store: Store, style: Style) -> int:
    print(render_insights(store.load(), today_key(), style))
    return 0


def cmd_export(args: argparse.Namespace, store: Store, style: Style) -> int:
    if args.path == "-":
        sys.stdout.write(export_payload(store))
        return 0
    result = export_to(store, args.path)
    if result.days:
        print(
            "Exported %d day%s (%d task%s) to %s"
            % (
                result.days,
                "" if result.days == 1 else "s",
                result.tasks,
                "" if result.tasks == 1 else "s",
                result.path.absolute(),
            )
        )
    else:
        print("Exported an empty log to %s" % result.path.absolute())
    print(style.s("The Daybook Mac app can import this file.", fg="muted"))
    return 0


def _import_summary(result) -> None:
    if result.tasks:
        message = "Imported %d task%s from %d day%s" % (
            result.tasks,
            "" if result.tasks == 1 else "s",
            result.days,
            "" if result.days == 1 else "s",
        )
        if result.skipped:
            message += " · skipped %d duplicate%s" % (
                result.skipped,
                "" if result.skipped == 1 else "s",
            )
        print(message)
    else:
        message = "Nothing new to import."
        if result.skipped:
            message += " Skipped %d duplicate%s." % (
                result.skipped,
                "" if result.skipped == 1 else "s",
            )
        print(message)


def cmd_import(args: argparse.Namespace, store: Store, style: Style) -> int:
    path = args.path
    if not path:
        detected = app_data_path()
        if not detected:
            raise UserError(
                "give a JSON file to import (no Mac app data found)"
            )
        path = str(detected)
    _import_summary(merge_file(store, path))
    return 0


def cmd_restore(args: argparse.Namespace, store: Store, style: Style) -> int:
    if not args.yes:
        if not sys.stdin.isatty():
            raise UserError("refusing to restore without --yes")
        answer = input("Replace all Daybook data from %s? [y/N] " % args.path)
        if answer.strip().lower() not in ("y", "yes"):
            print("Cancelled.")
            return 0
    result = restore_file(store, args.path)
    print(
        "Restored %d day%s (%d task%s) from %s"
        % (
            result.days,
            "" if result.days == 1 else "s",
            result.tasks,
            "" if result.tasks == 1 else "s",
            result.path.absolute(),
        )
    )
    return 0


def cmd_path(args: argparse.Namespace, store: Store, style: Style) -> int:
    print(store.path.absolute())
    return 0


def cmd_clear(args: argparse.Namespace, store: Store, style: Style) -> int:
    if not args.yes:
        if not sys.stdin.isatty():
            raise UserError("refusing to erase data without --yes")
        answer = input("Erase all Daybook data? Backups are kept. [y/N] ")
        if answer.strip().lower() not in ("y", "yes"):
            print("Cancelled.")
            return 0
    return _print_result(actions.wipe(store, style))


# ---------------------------------------------------------------------------
# Parser


def _common_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--file",
        metavar="PATH",
        default=argparse.SUPPRESS,
        help="use a specific data file (default: ~/.daybook/daybook.json)",
    )
    common.add_argument(
        "--no-color",
        action="store_true",
        default=argparse.SUPPRESS,
        help="disable colored output",
    )
    common.add_argument(
        "--ascii",
        action="store_true",
        default=argparse.SUPPRESS,
        help="use plain ASCII instead of Unicode glyphs",
    )
    return common


def build_parser() -> argparse.ArgumentParser:
    common = _common_parser()
    parser = argparse.ArgumentParser(
        prog="daybook",
        description=(
            "A fast, private daily to-do log for your terminal. "
            "Run it with no arguments to start the interactive session."
        ),
        epilog=EXAMPLES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        parents=[common],
    )
    parser.add_argument(
        "--version", action="version", version="daybook %s" % __version__
    )
    sub = parser.add_subparsers(dest="command", metavar="command", title="commands")

    p = sub.add_parser("today", parents=[common], help="print today and exit")
    p.set_defaults(func=cmd_today)

    p = sub.add_parser("add", parents=[common], help="add a task to today")
    p.add_argument("text", nargs="+", metavar="text", help="task text")
    p.add_argument(
        "-d", "--done", action="store_true", help="add it already ticked off"
    )
    p.set_defaults(func=cmd_add)

    p = sub.add_parser("done", parents=[common], help="tick off one or more tasks")
    p.add_argument("refs", nargs="+", metavar="ref", help="task number or #id")
    p.set_defaults(func=cmd_done)

    p = sub.add_parser("undone", parents=[common], help="untick one or more tasks")
    p.add_argument("refs", nargs="+", metavar="ref", help="task number or #id")
    p.set_defaults(func=cmd_undone)

    p = sub.add_parser(
        "undo",
        parents=[common],
        help="revert the last change (rm, wipe, restore, import, carry, ...)",
    )
    p.set_defaults(func=cmd_undo)

    p = sub.add_parser("edit", parents=[common], help="change a task's text")
    p.add_argument("ref", metavar="ref", help="task number or #id")
    p.add_argument("text", nargs="+", metavar="text", help="new text")
    p.set_defaults(func=cmd_edit)

    p = sub.add_parser(
        "rm",
        aliases=["del", "delete"],
        parents=[common],
        help="delete one or more tasks",
    )
    p.add_argument("refs", nargs="+", metavar="ref", help="task number or #id")
    p.set_defaults(func=cmd_rm)

    p = sub.add_parser(
        "carry", parents=[common], help="bring unfinished tasks from an earlier day"
    )
    p.add_argument(
        "refs",
        nargs="*",
        metavar="ref",
        help="carryover candidates (default: all of them)",
    )
    p.add_argument(
        "--list", action="store_true", help="only list what is waiting to be carried"
    )
    p.set_defaults(func=cmd_carry)

    p = sub.add_parser(
        "dismiss", parents=[common], help="skip today's carryover offer"
    )
    p.set_defaults(func=cmd_dismiss)

    p = sub.add_parser(
        "show",
        aliases=["ls", "list"],
        parents=[common],
        help="show a day's tasks (read-only)",
    )
    p.add_argument(
        "date",
        nargs="?",
        default="today",
        metavar="date",
        help="today, yesterday, or YYYY-MM-DD (default: today)",
    )
    p.set_defaults(func=cmd_show)

    p = sub.add_parser(
        "open",
        parents=[common],
        help="list every unfinished task from earlier days",
    )
    p.set_defaults(func=cmd_open)

    p = sub.add_parser(
        "history", parents=[common], help="completion heatmap for recent weeks"
    )
    p.add_argument(
        "--weeks", type=int, default=26, metavar="N", help="how many weeks (default: 26)"
    )
    p.set_defaults(func=cmd_history)

    p = sub.add_parser(
        "search", parents=[common], help="search every task you have logged"
    )
    p.add_argument("query", nargs="+", metavar="query", help="text to look for")
    p.add_argument("--open", action="store_true", help="only unfinished tasks")
    p.add_argument("--done", action="store_true", help="only finished tasks")
    p.add_argument(
        "--limit", type=int, default=80, metavar="N", help="max matches (default: 80)"
    )
    p.set_defaults(func=cmd_search)

    p = sub.add_parser(
        "insights", parents=[common], help="completion rates and habits"
    )
    p.set_defaults(func=cmd_insights)

    p = sub.add_parser(
        "export", parents=[common], help="write JSON the Mac app can import"
    )
    p.add_argument(
        "path",
        nargs="?",
        default=None,
        metavar="path",
        help="output file (default: ~/Downloads/daybook-YYYY-MM-DD.json)",
    )
    p.set_defaults(func=cmd_export)

    p = sub.add_parser(
        "import", parents=[common], help="merge a Daybook export by task id"
    )
    p.add_argument(
        "path",
        nargs="?",
        default=None,
        metavar="path",
        help="JSON file to import (default: the Mac app's data, if found)",
    )
    p.set_defaults(func=cmd_import)

    p = sub.add_parser(
        "restore", parents=[common], help="replace all data from a Daybook JSON file"
    )
    p.add_argument("path", metavar="path", help="JSON file to restore")
    p.add_argument(
        "-y", "--yes", action="store_true", help="do not ask for confirmation"
    )
    p.set_defaults(func=cmd_restore)

    p = sub.add_parser(
        "path", parents=[common], help="print the data file location"
    )
    p.set_defaults(func=cmd_path)

    p = sub.add_parser(
        "clear",
        aliases=["wipe"],
        parents=[common],
        help="erase all tasks (daily backups are kept)",
    )
    p.add_argument(
        "-y", "--yes", action="store_true", help="do not ask for confirmation"
    )
    p.set_defaults(func=cmd_clear)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    store = Store(getattr(args, "file", None))
    color = (
        sys.stdout.isatty()
        and not getattr(args, "no_color", False)
        and not os.environ.get("NO_COLOR")
        and os.environ.get("TERM") != "dumb"
    )
    style = Style(color=color, ascii=getattr(args, "ascii", False))

    try:
        if args.command is None:
            if sys.stdin.isatty() and sys.stdout.isatty():
                from .repl import run_repl

                return run_repl(store, style)
            return cmd_today(args, store, style)

        handler = getattr(args, "func", None) or cmd_today
        return handler(args, store, style) or 0
    except (StoreError, UserError, DateError) as exc:
        print("daybook: %s" % exc, file=sys.stderr)
        return 1
    except BrokenPipeError:
        with contextlib.suppress(OSError):
            sys.stdout.close()
        return 0
    except KeyboardInterrupt:
        print("", file=sys.stderr)
        return 130
