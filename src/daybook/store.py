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
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

try:  # pragma: no cover - exercised on Unix only
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None

from .dates import today_key
from .model import new_id

SCHEMA_VERSION = 1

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


def normalize_data(raw: Any) -> Dict[str, Any]:
    """Validate and copy a Daybook-shaped object, preserving unknown fields."""
    if not isinstance(raw, dict):
        raise StoreError("the data file is not a JSON object")

    data = dict(raw)

    days: Dict[str, Any] = {}
    raw_days = data.get("days")
    if isinstance(raw_days, dict):
        for key, value in raw_days.items():
            if not isinstance(key, str) or not isinstance(value, list):
                continue
            days[key] = [_clean_task(task) for task in value if isinstance(task, dict)]
    data["days"] = days

    dismissed: Dict[str, str] = {}
    raw_dismissed = data.get("dismissed")
    if isinstance(raw_dismissed, dict):
        for key, value in raw_dismissed.items():
            if isinstance(value, str):
                dismissed[str(key)] = value
    data["dismissed"] = dismissed

    if not isinstance(data.get("version"), int):
        data["version"] = 1
    return data


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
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

    @property
    def history_path(self) -> Path:
        return self.path.parent / "history"

    # -- reading ---------------------------------------------------------

    def _empty(self) -> Dict[str, Any]:
        return {"version": SCHEMA_VERSION, "days": {}, "dismissed": {}}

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

        self.snapshot("pre-migration")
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

        self.data = self._migrate(normalize_data(parsed))
        return self.data

    # -- writing ---------------------------------------------------------
    def save(self) -> None:
        with self._lock():
            self._save_unlocked()

    @contextlib.contextmanager
    def edit(self) -> Iterator[Dict[str, Any]]:
        """Load, mutate and save while holding the exclusive lock."""
        with self._lock():
            self.load()
            yield self.data
            self._save_unlocked()

    def _save_unlocked(self) -> None:
        text = json.dumps(self.data, ensure_ascii=False, separators=(",", ":"))
        try:
            _write_atomic(self.path, text)
        except OSError as exc:
            raise StoreError(
                "could not save %s: %s" % (self.path, exc.strerror or exc)
            ) from exc
        self._write_backup(text)

    def _write_backup(self, text: str) -> None:
        try:
            self.backup_dir.mkdir(parents=True, exist_ok=True)
            _write_atomic(self.backup_dir / ("daybook-%s.json" % today_key()), text)
            self._prune_backups()
        except OSError:
            # Backups are best effort.
            pass

    def _prune_backups(self) -> None:
        try:
            files = sorted(
                self.backup_dir.glob("daybook-*.json"),
                key=lambda item: item.name,
                reverse=True,
            )
        except OSError:
            return
        for old in files[30:]:
            with contextlib.suppress(OSError):
                old.unlink()

    def snapshot(self, tag: str = "") -> Optional[Path]:
        """Copy the current file into the backup folder, e.g. before a wipe."""
        if not self.path.exists():
            return None
        try:
            self.backup_dir.mkdir(parents=True, exist_ok=True)
            suffix = "-%s" % tag if tag else ""
            target = self.backup_dir / ("daybook-%s%s.json" % (today_key(), suffix))
            target.write_bytes(self.path.read_bytes())
            with contextlib.suppress(OSError):
                os.chmod(target, 0o600)
            self._prune_backups()
            return target
        except OSError:
            return None

    # -- locking ---------------------------------------------------------

    @contextlib.contextmanager
    def _lock(self) -> Iterator[None]:
        if fcntl is None:
            yield
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            handle = open(self._lock_path, "a+")
        except OSError:
            yield
            return
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            yield
        finally:
            with contextlib.suppress(OSError):
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            handle.close()
