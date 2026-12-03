"""Reading and writing the standalone Daybook data file, safely.

The file lives in ``~/.daybook/daybook.json`` by default, with daily backups in
``~/.daybook/backups``. It is independent of the Daybook Mac app; the app's
data is only ever read for an explicit import.

The on-disk shape is::

    {"version": 1,
     "days": {"YYYY-MM-DD": [task, ...]},
     "dismissed": {"YYYY-MM-DD": "YYYY-MM-DD"}}

``days`` and ``dismissed`` are the same shape the Mac app uses, which keeps
exports readable by the app.
"""

from __future__ import annotations

import contextlib
import copy
import errno
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

try:  # pragma: no cover - exercised on Unix only
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None

from .dates import today_key
from .model import new_id

SCHEMA_VERSION = 1
UNDO_DEPTH = 20
DAILY_BACKUP_RETENTION = 30
TAGGED_BACKUP_RETENTION = 50
DAILY_BACKUP_RE = re.compile(r"^daybook-\d{4}-\d{2}-\d{2}\.json$")
LOCK_TIMEOUT = 5.0
LOCK_POLL = 0.05

# Ordered list of ``(target_version, upgrade_function)`` pairs.  Each upgrade
# mutates a normalized data dict in place; unknown fields are always preserved.
MIGRATIONS: List[Tuple[int, Callable[[Dict[str, Any]], None]]] = []


class StoreError(Exception):
    """Raised when the data file cannot be read or written safely."""


def default_home() -> Path:
    override = os.environ.get("DAYBOOK_HOME")
    if override:
        return Path(override).expanduser()
    return Path.home() / ".daybook"


def default_path() -> Path:
    override = os.environ.get("DAYBOOK_FILE")
    if override:
        return Path(override).expanduser()
    return default_home() / "daybook.json"


def _clean_task(raw: Dict[str, Any]) -> Dict[str, Any]:
    task = dict(raw)
    if not isinstance(task.get("id"), str) or not task.get("id"):
        task["id"] = new_id()
    if not isinstance(task.get("text"), str):
        task["text"] = "" if task.get("text") is None else str(task.get("text"))
    task["done"] = bool(task.get("done"))
    return task


def normalize_data(
    raw: Any, dropped: Optional[List[Dict[str, Any]]] = None
) -> Dict[str, Any]:
    """Validate and copy a Daybook-shaped object, preserving unknown fields.

    Entries that cannot be represented are appended to ``dropped`` (when given)
    so the caller can quarantine them instead of losing them silently.
    """

    def note(path: str, reason: str, value: Any) -> None:
        if dropped is not None:
            dropped.append({"path": path, "reason": reason, "value": value})

    if not isinstance(raw, dict):
        raise StoreError("the data file is not a JSON object")

    data = dict(raw)

    days: Dict[str, Any] = {}
    raw_days = data.get("days")
    if isinstance(raw_days, dict):
        for key, value in raw_days.items():
            if not isinstance(key, str):
                note("days[%r]" % (key,), "day key is not a string", value)
                continue
            if not isinstance(value, list):
                note("days[%s]" % key, "day is not a list", value)
                continue
            clean_tasks = []
            for index, task in enumerate(value):
                if isinstance(task, dict):
                    clean_tasks.append(_clean_task(task))
                else:
                    note(
                        "days[%s][%d]" % (key, index),
                        "task is not an object",
                        task,
                    )
            days[key] = clean_tasks
    elif raw_days is not None:
        note("days", "days is not an object", raw_days)
    data["days"] = days

    dismissed: Dict[str, str] = {}
    raw_dismissed = data.get("dismissed")
    if isinstance(raw_dismissed, dict):
        for key, value in raw_dismissed.items():
            if isinstance(value, str):
                dismissed[str(key)] = value
            else:
                note(
                    "dismissed[%s]" % key,
                    "dismissal is not a string",
                    value,
                )
    elif raw_dismissed is not None:
        note("dismissed", "dismissed is not an object", raw_dismissed)
    data["dismissed"] = dismissed

    if not isinstance(data.get("version"), int):
        data["version"] = 1
    return data


def ensure_private_dir(path: Path) -> None:
    """Create a directory if needed and make a newly created one private."""
    existed = path.exists()
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not existed:
        with contextlib.suppress(OSError):
            os.chmod(path, 0o700)


def _write_atomic(path: Path, text: str) -> None:
    ensure_private_dir(path.parent)
    fd, temporary = tempfile.mkstemp(
        prefix=".daybook-", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        with contextlib.suppress(OSError):
            os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    except OSError:
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise
    if hasattr(os, "O_DIRECTORY"):
        try:
            directory = os.open(path.parent, os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        except OSError:
            pass


class Store:
    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path).expanduser() if path else default_path()
        self.backup_dir = self.path.parent / "backups"
        self.data: Dict[str, Any] = {
            "version": SCHEMA_VERSION,
            "days": {},
            "dismissed": {},
        }
        self._lock_path = self.path.parent / ".daybook.lock"
        self._quarantine_warned = False

    @property
    def history_path(self) -> Path:
        return self.path.parent / "history"

    @property
    def undo_path(self) -> Path:
        return self.path.parent / "undo.json"

    # -- reading ---------------------------------------------------------

    def _empty(self) -> Dict[str, Any]:
        return {"version": SCHEMA_VERSION, "days": {}, "dismissed": {}}

    def _quarantine(self, dropped: List[Dict[str, Any]]) -> None:
        """Keep malformed entries in a separate file and warn once."""
        if self._quarantine_warned:
            return
        self._quarantine_warned = True
        payload = (
            json.dumps(
                {"file": str(self.path), "dropped": dropped},
                ensure_ascii=False,
                indent=2,
            )
            + "\n"
        )
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:10]
        target = self.path.parent / (
            "quarantine-%s-%s.json" % (today_key(), digest)
        )
        count = len(dropped)
        try:
            _write_atomic(target, payload)
        except OSError as exc:
            print(
                "daybook: ignored %d malformed entr%s (could not write "
                "quarantine: %s)" % (count, "y" if count == 1 else "ies", exc),
                file=sys.stderr,
            )
            return
        print(
            "daybook: ignored %d malformed entr%s; kept a copy in %s"
            % (count, "y" if count == 1 else "ies", target),
            file=sys.stderr,
        )

    def _migrate(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Apply storage upgrades in order, after a pre-migration snapshot."""
        current = data.get("version")
        if not isinstance(current, int):
            current = 1
            data["version"] = current
        if current > SCHEMA_VERSION:
            raise StoreError(
                "%s was written by a newer Daybook (data version %d; this "
                "build supports %d). Upgrade Daybook; nothing was changed."
                % (self.path, current, SCHEMA_VERSION)
            )

        pending = [
            (version, upgrade)
            for version, upgrade in MIGRATIONS
            if current < version <= SCHEMA_VERSION
        ]
        if not pending:
            return data

        snapshot = self.snapshot("pre-migration")
        if snapshot is None:
            raise StoreError(
                "could not write a pre-migration snapshot in %s; "
                "nothing was changed." % self.backup_dir
            )
        for version, upgrade in pending:
            upgrade(data)
            data["version"] = version
        return data

    def load(self) -> Dict[str, Any]:
        if not self.path.exists():
            self.data = self._empty()
            return self.data

        try:
            raw = self.path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError as exc:
            raise StoreError(
                "%s is not valid UTF-8 text. Nothing was changed. "
                "Daily copies are in %s" % (self.path, self.backup_dir)
            ) from exc
        except OSError as exc:
            raise StoreError(
                "could not read %s: %s" % (self.path, exc.strerror or exc)
            ) from exc

        if not raw.strip():
            self.data = self._empty()
            return self.data

        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise StoreError(
                "%s is not valid JSON (%d:%d). Nothing was changed.\n"
                "Daily copies are in %s" % (self.path, exc.lineno, exc.colno, self.backup_dir)
            ) from exc

        dropped: List[Dict[str, Any]] = []
        normalized = normalize_data(parsed, dropped)
        if dropped:
            self._quarantine(dropped)
        self.data = self._migrate(normalized)
        return self.data

    # -- writing ---------------------------------------------------------
    def save(self) -> None:
        with self._lock():
            self._save_unlocked()

    @contextlib.contextmanager
    def edit(self, label: str = "") -> Iterator[Dict[str, Any]]:
        """Load, mutate and save while holding the exclusive lock.

        When ``label`` is given, the pre-change data is pushed onto the undo
        stack, but only if the edit actually changes something.
        """
        with self._lock():
            self.load()
            before = self._serialize(self.data)
            previous = copy.deepcopy(self.data)
            yield self.data
            if self._serialize(self.data) == before:
                return
            self._save_unlocked()
            if label:
                self._push_undo(previous, label)

    @staticmethod
    def _serialize(data: Dict[str, Any]) -> str:
        return json.dumps(data, ensure_ascii=False, separators=(",", ":"))

    def _save_unlocked(self) -> None:
        text = json.dumps(self.data, ensure_ascii=False, separators=(",", ":"))
        daily = self.backup_dir / ("daybook-%s.json" % today_key())
        daily_exists = daily.exists()
        had_file = self.path.exists()
        try:
            if not daily_exists and had_file:
                # The first write of the day keeps the state from before it.
                try:
                    self._write_snapshot_file(daily, self.path.read_bytes())
                except OSError:
                    pass
            _write_atomic(self.path, text)
        except OSError as exc:
            raise StoreError(
                "could not save %s: %s" % (self.path, exc.strerror or exc)
            ) from exc
        if not daily_exists and not had_file:
            try:
                self._write_snapshot_file(daily, text.encode("utf-8"))
            except OSError:
                pass
        self._prune_backups()

    @staticmethod
    def _write_snapshot_file(target: Path, payload: bytes) -> None:
        ensure_private_dir(target.parent)
        fd, temporary = tempfile.mkstemp(
            prefix=".daybook-", suffix=".tmp", dir=str(target.parent)
        )
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            with contextlib.suppress(OSError):
                os.chmod(temporary, 0o600)
            os.replace(temporary, target)
        except OSError:
            with contextlib.suppress(OSError):
                os.unlink(temporary)
            raise

    # -- undo ------------------------------------------------------------

    def _read_undo(self) -> List[Dict[str, Any]]:
        try:
            raw = self.undo_path.read_text(encoding="utf-8-sig")
            parsed = json.loads(raw)
        except (OSError, ValueError):
            return []
        entries = parsed.get("entries") if isinstance(parsed, dict) else None
        if not isinstance(entries, list):
            return []
        return [entry for entry in entries if isinstance(entry, dict)]

    def _write_undo(self, entries: List[Dict[str, Any]]) -> None:
        try:
            _write_atomic(
                self.undo_path,
                json.dumps({"entries": entries}, ensure_ascii=False, separators=(",", ":")),
            )
        except OSError:
            pass

    def _push_undo(self, data: Dict[str, Any], label: str) -> None:
        entries = self._read_undo()
        entries.append({"label": label, "data": data})
        self._write_undo(entries[-UNDO_DEPTH:])

    def undo(self) -> Optional[str]:
        """Revert the most recent recorded change and return its label."""
        with self._lock():
            self.load()
            entries = self._read_undo()
            while entries and not isinstance(entries[-1].get("data"), dict):
                entries.pop()
            if not entries:
                self._write_undo(entries)
                return None

            entry = entries.pop()
            try:
                self.data = self._migrate(normalize_data(entry["data"]))
            except StoreError:
                raise
            self._save_unlocked()
            self._write_undo(entries)
            label = entry.get("label")
            return str(label) if label else "change"

    def _prune_backups(self) -> None:
        try:
            files = sorted(
                self.backup_dir.glob("daybook-*.json"),
                key=lambda item: item.name,
                reverse=True,
            )
        except OSError:
            return
        daily = [item for item in files if DAILY_BACKUP_RE.match(item.name)]
        tagged = [item for item in files if not DAILY_BACKUP_RE.match(item.name)]
        for old in daily[DAILY_BACKUP_RETENTION:] + tagged[TAGGED_BACKUP_RETENTION:]:
            with contextlib.suppress(OSError):
                old.unlink()

    def snapshot(self, tag: str = "") -> Optional[Path]:
        """Copy the current file into the backup folder, e.g. before a wipe."""
        if not self.path.exists():
            return None
        try:
            ensure_private_dir(self.backup_dir)
            suffix = "-%s" % tag if tag else ""
            target = self.backup_dir / ("daybook-%s%s.json" % (today_key(), suffix))
            self._write_snapshot_file(target, self.path.read_bytes())
            self._prune_backups()
            return target
        except OSError:
            return None

    # -- locking ---------------------------------------------------------

    @contextlib.contextmanager
    def _lock(self) -> Iterator[None]:
        if fcntl is None:
            print(
                "daybook: file locking is unavailable on this platform; "
                "continuing without a lock.",
                file=sys.stderr,
            )
            yield
            return
        try:
            ensure_private_dir(self.path.parent)
            handle = open(self._lock_path, "a+")
        except OSError as exc:
            print(
                "daybook: could not open the lock file %s (%s); continuing "
                "without a lock." % (self._lock_path, exc),
                file=sys.stderr,
            )
            yield
            return
        try:
            deadline = time.monotonic() + LOCK_TIMEOUT
            while True:
                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError as exc:
                    if exc.errno not in (
                        errno.EACCES,
                        errno.EAGAIN,
                        getattr(errno, "EWOULDBLOCK", errno.EAGAIN),
                    ):
                        raise StoreError(
                            "could not lock %s: %s"
                            % (self._lock_path, exc.strerror or exc)
                        ) from exc
                    if time.monotonic() >= deadline:
                        raise StoreError(
                            "another daybook process is using %s; gave up after "
                            "%g seconds. Nothing was changed."
                            % (self._lock_path, LOCK_TIMEOUT)
                        ) from exc
                    time.sleep(LOCK_POLL)
            try:
                yield
            finally:
                with contextlib.suppress(OSError):
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()
