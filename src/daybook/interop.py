"""Interop with the Daybook Mac app: read its file, write one it can read."""

from __future__ import annotations

import datetime as dt
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

from .dates import is_key, today_key
from .errors import UserError
from .store import Store, StoreError, normalize_data

APP_PARTS = ("Library", "Application Support", "Daybook", "daybook.json")


@dataclass
class ExportResult:
    path: Path
    days: int
    tasks: int


@dataclass
class ImportResult:
    path: Path
    days: int
    tasks: int
    skipped: int
    snapshot: Optional[Path]


@dataclass
class RestoreResult:
    path: Path
    days: int
    tasks: int
    snapshot: Optional[Path]


def app_data_path(
    home: Optional[Path] = None, platform: Optional[str] = None
) -> Optional[Path]:
    """The Mac app's live data file, when it exists on this machine."""
    platform = platform or sys.platform
    if platform != "darwin":
        return None
    base = Path(home) if home is not None else Path.home()
    candidate = base.joinpath(*APP_PARTS)
    return candidate if candidate.exists() else None


def payload_has_tasks(path: Path) -> bool:
    try:
        raw = Path(path).read_text(encoding="utf-8-sig")
        parsed = json.loads(raw)
    except (OSError, json.JSONDecodeError):
        return False
    days = parsed.get("days") if isinstance(parsed, dict) else None
    return isinstance(days, dict) and any(
        isinstance(tasks, list) and tasks for tasks in days.values()
    )


def first_run_source(store: Store) -> Optional[Path]:
    """The app's file to suggest importing, when the standalone store is empty."""
    candidate = app_data_path()
    if not candidate or not payload_has_tasks(candidate):
        return None
    try:
        data = store.load()
    except StoreError:
        return None
    days = data.get("days")
    if isinstance(days, dict) and any(
        isinstance(tasks, list) and tasks for tasks in days.values()
    ):
        return None
    return candidate


def _counts(days: Dict[str, Any]):
    day_count = 0
    task_count = 0
    for key, tasks in days.items():
        if not is_key(key) or not isinstance(tasks, list) or not tasks:
            continue
        day_count += 1
        task_count += len(tasks)
    return day_count, task_count


def app_payload(data: Dict[str, Any]) -> Dict[str, Any]:
    """Exactly the two keys the Mac app understands."""
    days = data.get("days")
    dismissed = data.get("dismissed")
    return {
        "days": days if isinstance(days, dict) else {},
        "dismissed": dismissed if isinstance(dismissed, dict) else {},
    }


def default_export_path() -> Path:
    base = Path.cwd()
    if sys.platform == "darwin":
        downloads = Path.home() / "Downloads"
        if downloads.is_dir():
            base = downloads
    stem = "daybook-%s" % today_key()
    candidate = base / (stem + ".json")
    if not candidate.exists():
        return candidate

    stamp = dt.datetime.now().strftime("%H%M")
    candidate = base / ("%s-%s.json" % (stem, stamp))
    counter = 2
    while candidate.exists():
        candidate = base / ("%s-%s-%d.json" % (stem, stamp, counter))
        counter += 1
    return candidate


def export_payload(store: Store) -> str:
    try:
        data = store.load()
    except StoreError as exc:
        raise UserError(str(exc)) from exc
    return json.dumps(app_payload(data), ensure_ascii=False, indent=2) + "\n"


def export_to(store: Store, path: Optional[str] = None) -> ExportResult:
    try:
        data = store.load()
    except StoreError as exc:
        raise UserError(str(exc)) from exc

    target = Path(path).expanduser() if path else default_export_path()
    if target.exists() and target.is_dir():
        raise UserError("%s is a directory" % target)

    payload = json.dumps(app_payload(data), ensure_ascii=False, indent=2) + "\n"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(payload, encoding="utf-8")
        try:
            target.chmod(0o600)
        except OSError:
            pass
    except OSError as exc:
        raise UserError(
            "could not write %s: %s" % (target, exc.strerror or exc)
        ) from exc

    days, tasks = _counts(data.get("days", {}))
    return ExportResult(path=target, days=days, tasks=tasks)


def read_payload(path: str) -> Dict[str, Any]:
    source = Path(path).expanduser()
    try:
        raw = source.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise UserError(
            "could not read %s: %s" % (source, exc.strerror or exc)
        ) from exc

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise UserError(
            "%s is not valid JSON (%s, line %d)"
            % (source, exc.msg, exc.lineno)
        ) from exc

    if not isinstance(parsed, dict) or not isinstance(parsed.get("days"), dict):
        raise UserError(
            'that file is not a Daybook export (missing a "days" object)'
        )

    try:
        return normalize_data(parsed)
    except StoreError as exc:
        raise UserError(str(exc)) from exc


def merge_file(store: Store, path: str) -> ImportResult:
    payload = read_payload(path)
    source = Path(path).expanduser()
    snapshot = store.snapshot("pre-import")

    added_days = 0
    added_tasks = 0
    skipped = 0
    with store.edit(label="import") as data:
        days = data.get("days")
        if not isinstance(days, dict):
            days = {}
            data["days"] = days

        for key, arriving in payload["days"].items():
            if not is_key(key) or not isinstance(arriving, list):
                continue
            current = days.get(key)
            if not isinstance(current, list):
                current = []
            known = {
                str(task.get("id") or "")
                for task in current
                if isinstance(task, dict)
            }
            fresh = []
            for task in arriving:
                if not isinstance(task, dict):
                    continue
                identifier = task.get("id")
                text = task.get("text")
                if not isinstance(identifier, str) or not identifier:
                    continue
                if not isinstance(text, str):
                    continue
                if identifier in known:
                    skipped += 1
                    continue
                entry = dict(task)
                entry["done"] = bool(entry.get("done"))
                fresh.append(entry)
                known.add(identifier)

            if fresh:
                if not isinstance(days.get(key), list):
                    days[key] = []
                days[key].extend(fresh)
                added_tasks += len(fresh)
                added_days += 1

    return ImportResult(
        path=source,
        days=added_days,
        tasks=added_tasks,
        skipped=skipped,
        snapshot=snapshot,
    )


def restore_file(store: Store, path: str) -> RestoreResult:
    payload = read_payload(path)
    source = Path(path).expanduser()
    snapshot = store.snapshot("pre-restore")

    with store.edit(label="restore") as data:
        data["days"] = payload["days"]
        data["dismissed"] = payload["dismissed"]

    days, tasks = _counts(payload["days"])
    return RestoreResult(path=source, days=days, tasks=tasks, snapshot=snapshot)
