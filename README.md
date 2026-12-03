# Daybook CLI

An interactive, private daily to-do log for your terminal — the idea of
[Daybook](https://github.com/vatsalyatandon/daybook) rebuilt as a session you
open and start typing in.

Run `daybook`, type what needs doing, press Enter. Type another. Tick things off
with `/done`. Come back tomorrow and it offers yesterday's leftovers. Everything
stays on your machine, in its own store, with no account, sync service, or
network calls.

The CLI is independent of the Mac app. If you want to move history between
them, `/export` writes a file the app can import, and `/import` reads one it
exported.

```
$ daybook

Daybook  a running log of your days

Thursday, December 3, 2026
██████░░░░  3 of 5 done  ·  60%

  1  ○  write the launch memo                     #k3f9
  2  ○  review PR #412                            #m2xq

  Done · 3
  3  ✓  reply to onboarding email                 #p8ta
  4  ✓  book flights                              #r7bd
  5  ✓  send the weekly update                    #w1ce

  2 unfinished from Wed, Dec 2
    c1  finish the deck
    c2  email legal
  /carry  bring all  ·  /dismiss  skip
  /carry c1 c2  pick specific

Type a task and press Enter. /help for commands. /export hands a file to the Mac app.

❯ write the investor update
+ 6  write the investor update
4 of 6 done

❯ /done 1
✓ 1  write the launch memo
5 of 6 done

❯ /export
Exported 12 days (58 tasks) to /Users/you/Downloads/daybook-2026-12-03.json
The Daybook Mac app can import this file.

❯ /quit
Bye.
```

## Install

Requires Python 3.9 or later. There are no third-party dependencies.

**Get the code:**

```bash
git clone https://github.com/vatsalyatandon/daybook-cli.git
cd daybook-cli
```

**Run it from this checkout, no install:**

```bash
./bin/daybook
```

**Put it on your PATH without a package manager:**

```bash
mkdir -p ~/.local/bin
ln -sf "$PWD/bin/daybook" ~/.local/bin/daybook
ln -sf "$PWD/bin/daybook" ~/.local/bin/daybook-cli
# make sure ~/.local/bin is on your PATH
```

**Install with pipx:**

```bash
pipx install .
```

This installs two commands, `daybook` and `daybook-cli`; they are the same
program. From a published package the command is `pipx install daybook-cli`.

**Or with pip:**

```bash
python3 -m pip install --user .
```

If pip cannot reach the network because of a corporate certificate proxy, the
launcher above needs no build step.

## The session

Bare text always adds a task. Slash commands do everything else. Numbers are
**stable creation-order numbers**: completing task 2 does not renumber task 4,
so you can keep working without re-reading the list.

### Tasks

| In the session | What it does |
| --- | --- |
| `<text>` | Add a task and print its number |
| `/add <text>` | Add text that starts with `/` |
| `/done 1 3` | Tick tasks by number or `#id` |
| `/undone 2` | Untick (`/u` is a shortcut) |
| `/undo` | Revert the last change, including rm, carry, import, restore and wipe |
| `/edit 2 new text` | Rename |
| `/rm 2` | Delete |
| `/carry` / `/carry c1 c2` | Bring unfinished tasks from the last logged day |
| `/carry #id` | Bring any task listed by `/open` to today |
| `/dismiss` | Skip today's carryover offer |

Carried tasks are tagged (`carried over`, `carried 2×`) and the original is
marked as moved, so `/insights` can surface the ones that keep slipping.

`/undo` reverts the last change — add, tick, edit, rm, carry, import, restore or
wipe. To untick a task, use `/undone` (or `/u`). Up to 20 changes are kept in
`~/.daybook/undo.json`.

Completion figures count each carried task once, at its latest copy. A task
carried four times and then finished counts as one finished task, not one out of
five.

### Views

| Command | What it does |
| --- | --- |
| `/today` | Redraw today |
| `/show yesterday` | Any day, read-only |
| `/open` | Every task left unfinished on an earlier day, grouped by age |
| `/history [weeks]` | 26-week completion heatmap |
| `/insights` | 7/30-day rates, weekday habits, streak, slipping tasks |
| `/search deck` | Search every task you have logged |

### Data and session

| Command | What it does |
| --- | --- |
| `/export [file]` | Write JSON the Mac app can import |
| `/export -` | Print the export to stdout |
| `/import [file]` | Merge a Daybook export; no file offers the Mac app's data |
| `/restore <file>` | Replace everything from a file |
| `/path` | Show where your data lives |
| `/clear` | Clear the screen and redraw |
| `/wipe` | Erase all data (type `erase` to confirm) |
| `/help` / `/quit` | Help / leave |

Input history and Tab completion for commands come from the standard
`readline` module. Ctrl-C cancels the current line, Ctrl-D exits, and errors —
including unexpected ones — print inline without ending the session.

## Your data

| What | Where |
| --- | --- |
| Your log | `~/.daybook/daybook.json` |
| Daily backups (last 30) | `~/.daybook/backups/` |
| Tagged snapshots (last 50) | `~/.daybook/backups/` |
| Undo history (last 20 changes) | `~/.daybook/undo.json` |
| Session input history | `~/.daybook/history` |

- Writes are atomic and private (`0600`), inside a data directory created
  `0700`; the history file is `0600` from the moment it exists. A lock guards
  concurrent writes. If another process holds the lock for more than five
  seconds, the command stops with a clear error instead of hanging.
- A corrupt file is never overwritten: the CLI stops, tells you where the
  backups are, and leaves the file untouched.
- If the file contains malformed entries, they are copied to a
  `quarantine-YYYY-MM-DD-*.json` file in the data directory and one warning on
  stderr names that file before the next save replaces the malformed data.
- `DAYBOOK_HOME` selects another directory; `DAYBOOK_FILE` selects another file.
- `/wipe`, `/rm`, `/import`, and `/restore` write a pre-change snapshot to the
  backup folder first. Tagged snapshots have their own 50-file retention, so
  they never push out the 30 daily backups.
- The daily backup is taken before the first write of the day, so it still holds
  the state from before a same-day mistake.

The internal file is `{"version": 1, "days": {...}, "dismissed": {...}}`. The
`days` and `dismissed` shape is the same one the Mac app uses, but nothing is
shared between the two stores during normal use.

## Moving data to and from the Mac app

The CLI never writes the app's file. Interop is explicit:

**CLI → app**

```text
/export
Exported 12 days (58 tasks) to /Users/you/Downloads/daybook-2026-12-03.json
The Daybook Mac app can import this file.
```

Open Daybook on the Mac and use **Import data**, choose that file, and the tasks
appear. `/export` strips the CLI's internal `version` field, so the file is
exactly the shape the app expects. On macOS it writes to `~/Downloads` when that
folder exists; otherwise it uses the current directory. If the default name
already exists, it adds a time suffix rather than overwriting.

You can also run `daybook export` (or `daybook export -` for stdout) from the
shell.

**App → CLI**

```text
/import
Import from /Users/you/Library/Application Support/Daybook/daybook.json? [Y/n] y
Imported 58 tasks from 12 days · skipped 4 duplicates
```

`/import` accepts an app export or the app's live `daybook.json`, merges by task
id, and preserves every task field. Tasks already present are skipped. A
pre-import snapshot is written first. To replace everything instead of merging,
use `/restore <file>`; it asks for confirmation and writes a `pre-restore`
snapshot.

On first run, if the CLI store is empty and the Mac app's data exists, the
welcome shows a one-line hint. Nothing migrates until you run `/import`.

## Scripting

The session is the main experience, but every action also has a subcommand.
When stdout is not a terminal, bare `daybook` prints today and exits instead of
waiting for input, so pipes and cron jobs are safe.

| Command | What it does |
| --- | --- |
| `daybook` | Start the session (or print today when piped) |
| `daybook today` | Print today and exit |
| `daybook add "text"` | Add a task (`-d` for already done) |
| `daybook done 1 3` | Tick by number or `#id` |
| `daybook undone 2` | Untick |
| `daybook undo` | Revert the last change (up to 20 levels) |
| `daybook edit 2 "new text"` | Rename |
| `daybook rm 2` | Delete (`del`, `delete`) |
| `daybook carry` | Bring all leftovers forward (`--list` to preview, `#id` from `open`) |
| `daybook dismiss` | Skip the carryover offer |
| `daybook show yesterday` | View a day |
| `daybook open` | Every unfinished task from earlier days |
| `daybook history --weeks 12` | Heatmap |
| `daybook search deck --open` | Search (`--open`, `--done`, `--limit`) |
| `daybook insights` | Rates and habits |
| `daybook export [file]` | App-compatible JSON |
| `daybook import [file]` | Merge an export (defaults to the app's file) |
| `daybook restore file.json --yes` | Replace everything |
| `daybook path` | Print the data location |
| `daybook clear --yes` | Erase all tasks |

## Output options

- Color only when stdout is a terminal; respects `NO_COLOR`.
- `--no-color` disables it explicitly.
- `--ascii` swaps `○`, `✓`, `█` for plain ASCII.
- Long task text wraps under its own column at the terminal width, with CJK and
  emoji measured as two columns.
- `--file PATH` can go before or after the command.
- `DAYBOOK_TODAY` overrides today for tests (`YYYY-MM-DD`).

## Development

```bash
PYTHONPATH=src python3 -m unittest        # 106 tests, stdlib only
PYTHONPATH=src python3 -m daybook --help
```

Packaging and release steps are in [RELEASING.md](RELEASING.md).

Layout:

```
bin/daybook     zero-install launcher
src/daybook/
├── cli.py      argument parsing, subcommands, session launch
├── repl.py     the interactive session, readline, slash commands
├── actions.py  add / done / edit / carry / wipe, shared by both entry points
├── interop.py  Mac app detection, export, merge, restore
├── store.py    paths, atomic writes, locking, backups
├── model.py    task schema, ids, stable numbers, carryover
├── render.py   today / show / history / insights / search views
├── stats.py    windows, streak, weekday averages, slipping, search
├── dates.py    local date keys and parsing
└── errors.py   user-facing error type
```

The design mirrors the idea of Daybook, not its storage: the original app and
this CLI stay separate, and files move between them only when you ask.

## License

[MIT](LICENSE). The idea and data format come from
[Daybook](https://github.com/vatsalyatandon/daybook).
