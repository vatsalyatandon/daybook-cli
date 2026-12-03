"""Shared helpers for the test suite."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import patch

from daybook.cli import main


def make_task(text: str, done: bool = False, **extra: Any) -> Dict[str, Any]:
    task = {"id": "id-" + text.replace(" ", "-"), "text": text, "done": done}
    task.update(extra)
    return task


class CLITestCase(unittest.TestCase):
    today = "2026-12-03"

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.path = self.dir / "daybook.json"
        self._env = patch.dict(
            os.environ,
            {"DAYBOOK_TODAY": self.today},
        )
        self._env.start()

    def tearDown(self) -> None:
        self._env.stop()
        self._tmp.cleanup()

    def run_cli(self, *args: Any):
        out = io.StringIO()
        err = io.StringIO()
        argv = [
            "--file",
            str(self.path),
            "--no-color",
            "--ascii",
        ] + [str(arg) for arg in args]
        with redirect_stdout(out), redirect_stderr(err):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()

    def must(self, *args: Any) -> str:
        code, out, err = self.run_cli(*args)
        self.assertEqual(code, 0, "command %r failed: %s" % (args, err))
        return out

    def data(self) -> Dict[str, Any]:
        if not self.path.exists():
            return {"days": {}, "dismissed": {}}
        return json.loads(self.path.read_text(encoding="utf-8"))

    def write_data(self, data: Dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data), encoding="utf-8")

    def tasks(self, day: str = None) -> List[Dict[str, Any]]:
        return self.data()["days"].get(day or self.today, [])
