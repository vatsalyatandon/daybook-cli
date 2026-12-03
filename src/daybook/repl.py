"""The interactive Daybook session."""

from __future__ import annotations

import contextlib
import os
import sys
from typing import Callable, Optional

try:  # GNU readline or macOS libedit: stdlib only
    import readline
except ImportError:  # pragma: no cover - Windows without pyreadline
    readline = None

from . import actions, interop
from .dates import DateError, parse_date_arg, today_key
from .errors import UserError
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
from .store import Store, StoreError, ensure_private_dir

COMMANDS = [
    "/add",
    "/carry",
    "/clear",
    "/dismiss",
    "/done",
    "/edit",
    "/export",
    "/help",
    "/history",
    "/import",
    "/insights",
    "/open",
    "/path",
    "/quit",
    "/restore",
    "/rm",
    "/search",
    "/show",
    "/today",
    "/undone",
    "/undo",
    "/wipe",
]

HELP = [
    ("Tasks", None),
    ("  <text>", "add a task"),
    ("  /add <text>", "add text that starts with /"),
    ("  /done 1 3", "tick tasks (stable numbers)"),
    ("  /undone 2", "untick"),
    ("  /edit 2 new text", "rename"),
    ("  /rm 2", "delete"),
    ("  /undo", "revert the last change"),
    ("  /carry [c1 c2]", "bring unfinished tasks forward"),
    ("  /dismiss", "skip the carryover offer"),
    ("Views", None),
    ("  /today", "redraw today"),
    ("  /show [date]", "view a day"),
    ("  /open", "every unfinished task from earlier days"),
    ("  /history [weeks]", "completion heatmap"),
    ("  /insights", "rates and habits"),
    ("  /search <text>", "search the whole log"),
    ("Data", None),
    ("  /export [file]", "write a file the Mac app can import"),
    ("  /export -", "print the export to stdout"),
    ("  /import [file]", "merge a Daybook export"),
    ("  /restore <file>", "replace everything from a file"),
    ("  /path", "where your data lives"),
    ("Session", None),
    ("  /clear", "clear the screen"),
    ("  /wipe", "erase all data (type 'erase' to confirm)"),
    ("  /help", "this list"),
    ("  /quit", "leave"),
]


def _path_arg(rest: str) -> str:
    value = rest.strip()
    if (
        len(value) >= 2
        and value[0] == value[-1]
        and value[0] in ("'", '"')
    ):
        value = value[1:-1]
    return value


class Session:
    def __init__(
        self,
        store: Store,
        style: Style,
        ask: Optional[Callable[[str], str]] = None,
        write: Optional[Callable[[str], None]] = None,
    ) -> None:
        self.store = store
        self.style = style
        self.ask = ask or input
        self.write = write or print
        self.running = True

    # -- entry point -----------------------------------------------------

    def run(self) -> int:
        self._setup_readline()
        try:
            try:
                self.print_welcome()
            except StoreError as exc:
                self.error(str(exc))
                return 1

            while self.running:
                try:
                    line = self.ask(self.prompt())
                except EOFError:
                    self.write("")
                    break
                except KeyboardInterrupt:
                    self.write("")
                    continue
                try:
                    self.handle_line(line)
                except EOFError:
                    break
                except KeyboardInterrupt:
                    self.write("")
        finally:
            self._save_history()

        self.write("Bye.")
        return 0

    # -- welcome and prompt ----------------------------------------------

    def print_welcome(self) -> None:
        self.write(
            self.style.s("Daybook", bold=True)
            + "  "
            + self.style.s("a running log of your days", fg="muted")
        )
        self.write("")
        self.write(
            render_today(
                self.store.load(), today_key(), self.style, prefix="/"
            )
        )
        self.write("")
        self.write(
            self.style.s(
                "Type a task and press Enter. /help for commands. "
                "/export hands a file to the Mac app.",
                fg="muted",
            )
        )
        detected = interop.first_run_source(self.store)
        if detected:
            self.write(
                self.style.s(
                    "Found Daybook data from the Mac app at %s. /import to bring it in."
                    % detected,
                    fg="accent",
                )
            )

    def prompt(self) -> str:
        return "> " if self.style.ascii else "❯ "

    # -- line handling ---------------------------------------------------

    def handle_line(self, line: str) -> None:
        text = line.strip()
        if not text:
            return
        try:
            if text.startswith("/"):
                parts = text[1:].split(None, 1)
                if not parts:
                    raise UserError("empty command. /help for commands")
                command = parts[0]
                rest = parts[1] if len(parts) > 1 else ""
                self.handle_command(command.lower(), rest.strip())
            else:
                self.run_action(actions.add(self.store, self.style, text))
        except (UserError, StoreError, DateError) as exc:
            self.error(str(exc))
        except Exception as exc:  # noqa: BLE001 - keep the session alive
            self.error(
                "unexpected error: %s"
                % (str(exc) or exc.__class__.__name__)
            )

    def run_action(self, result: actions.Result) -> None:
        for line in result.lines:
            self.write(line)

    def error(self, message: str) -> None:
        self.write(
            self.style.s("! ", fg="warn", bold=True)
            + self.style.s(message, fg="warn")
        )

    def handle_command(self, command: str, rest: str) -> None:
        if command in ("quit", "exit", "q"):
            self.running = False

        elif command in ("help", "h", "?"):
            self.show_help()

        elif command in ("clear", "cls"):
            self.clear_screen()

        elif command == "today":
            self.write(
                render_today(
                    self.store.load(), today_key(), self.style, prefix="/"
                )
            )

        elif command == "add":
            self.run_action(actions.add(self.store, self.style, rest))

        elif command in ("done", "d"):
            self.run_action(
                actions.set_done(self.store, self.style, rest.split(), True)
            )

        elif command in ("undone", "u"):
            self.run_action(
                actions.set_done(self.store, self.style, rest.split(), False)
            )

        elif command == "undo":
            self.run_action(actions.undo(self.store, self.style))

        elif command in ("edit", "e"):
            parts = rest.split(None, 1)
            if len(parts) < 2:
                raise UserError("usage: /edit <number> <new text>")
            self.run_action(actions.edit(self.store, self.style, parts[0], parts[1]))

        elif command in ("rm", "remove", "del", "delete"):
            self.run_action(actions.remove(self.store, self.style, rest.split()))

        elif command in ("carry", "c"):
            refs = rest.split() or None
            self.run_action(actions.carry(self.store, self.style, refs))

        elif command in ("dismiss", "skip"):
            self.run_action(actions.dismiss(self.store, self.style))

        elif command in ("show", "ls"):
            day = parse_date_arg(rest or "today")
            self.write(render_show(self.store.load(), day.isoformat(), self.style))

        elif command == "open":
            self.write(render_open(self.store.load(), today_key(), self.style))

        elif command in ("history", "hist"):
            weeks = 26
            if rest:
                try:
                    weeks = int(rest.split()[0])
                except ValueError as exc:
                    raise UserError("usage: /history [weeks]") from exc
            self.write(
                render_history(
                    self.store.load(), today_key(), self.style, weeks=weeks
                )
            )

        elif command in ("insights", "stats"):
            self.write(render_insights(self.store.load(), today_key(), self.style))

        elif command in ("search", "find"):
            if not rest:
                raise UserError("usage: /search <text>")
            matches, total = search(self.store.load(), rest)
            self.write(render_search(rest, matches, total, self.style))

        elif command == "export":
            path = _path_arg(rest) or None
            if path == "-":
                self.write(interop.export_payload(self.store).rstrip("\n"))
                return
            result = interop.export_to(self.store, path)
            if result.days:
                self.write(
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
                self.write("Exported an empty log to %s" % result.path.absolute())
            self.write(
                self.style.s(
                    "The Daybook Mac app can import this file.", fg="muted"
                )
            )

        elif command == "import":
            self.import_file(rest)

        elif command == "restore":
            self.restore_file(rest)

        elif command == "path":
            self.write(str(self.store.path.absolute()))

        elif command in ("wipe", "reset"):
            answer = self.ask("This erases everything. Type 'erase' to confirm: ")
            if answer.strip().lower() != "erase":
                self.write("Cancelled.")
                return
            self.run_action(actions.wipe(self.store, self.style))

        else:
            raise UserError("unknown command /%s. /help for commands" % command)

    # -- data commands ---------------------------------------------------

    def import_file(self, rest: str) -> None:
        if rest:
            path = _path_arg(rest)
        else:
            detected = interop.app_data_path()
            if not detected:
                raise UserError(
                    "usage: /import <file.json> (no Mac app data found)"
                )
            answer = self.ask("Import from %s? [Y/n] " % detected)
            if answer.strip().lower() not in ("", "y", "yes"):
                self.write("Cancelled.")
                return
            path = str(detected)

        result = interop.merge_file(self.store, path)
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
            self.write(message)
        else:
            message = "Nothing new to import."
            if result.skipped:
                message += " Skipped %d duplicate%s." % (
                    result.skipped,
                    "" if result.skipped == 1 else "s",
                )
            self.write(message)

    def restore_file(self, rest: str) -> None:
        if not rest:
            raise UserError("usage: /restore <file.json>")
        path = _path_arg(rest)
        answer = self.ask("Replace all data from %s? [y/N] " % path)
        if answer.strip().lower() not in ("y", "yes"):
            self.write("Cancelled.")
            return
        result = interop.restore_file(self.store, path)
        self.write(
            "Restored %d day%s (%d task%s) from %s"
            % (
                result.days,
                "" if result.days == 1 else "s",
                result.tasks,
                "" if result.tasks == 1 else "s",
                result.path.absolute(),
            )
        )

    # -- help and screen -------------------------------------------------

    def show_help(self) -> None:
        self.write("")
        for left, description in HELP:
            if description is None:
                self.write(self.style.s(left, bold=True))
            else:
                self.write(
                    "  %s  %s"
                    % (self.style.s(left.ljust(20), fg="accent"), description)
                )

    def clear_screen(self) -> None:
        if sys.stdout.isatty():
            sys.stdout.write("\033[2J\033[H")
            sys.stdout.flush()
        self.print_welcome()

    # -- readline --------------------------------------------------------

    def _setup_readline(self) -> None:
        if readline is None:
            return
        try:
            if self.store.history_path.exists():
                readline.read_history_file(str(self.store.history_path))
        except OSError:
            pass
        readline.set_history_length(500)
        readline.set_completer(self._complete)
        readline.set_completer_delims(" \t\n")
        for binding in ("tab: complete", "bind ^I rl_complete"):
            try:
                readline.parse_and_bind(binding)
            except Exception:  # pragma: no cover - GNU/libedit quirks
                pass

    def _save_history(self) -> None:
        if readline is None:
            return
        try:
            ensure_private_dir(self.store.history_path.parent)
            descriptor = os.open(
                self.store.history_path,
                os.O_CREAT | os.O_WRONLY,
                0o600,
            )
            os.close(descriptor)
            with contextlib.suppress(OSError):
                os.chmod(self.store.history_path, 0o600)
            readline.write_history_file(str(self.store.history_path))
            os.chmod(self.store.history_path, 0o600)
        except OSError:
            pass

    @staticmethod
    def _complete(text: str, state: int):
        if not text.startswith("/"):
            return None
        matches = [command for command in COMMANDS if command.startswith(text)]
        return matches[state] if state < len(matches) else None


def run_repl(store: Store, style: Style) -> int:
    return Session(store, style).run()
