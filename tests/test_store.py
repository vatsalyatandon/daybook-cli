import json
import os
import stat
import unittest
from unittest.mock import patch

from daybook.store import Store, StoreError, default_home, default_path

from tests.support import CLITestCase, make_task


class StoreTests(CLITestCase):
    def test_missing_file_loads_empty(self):
        store = Store(self.path)
        self.assertEqual(
            store.load(), {"version": 1, "days": {}, "dismissed": {}}
        )

    def test_round_trip_preserves_unknown_fields(self):
        original = {
            "days": {"2026-12-03": [dict(make_task("memo"), extra="kept")]},
            "dismissed": {"2026-12-03": "2026-12-02"},
            "custom": {"anything": [1, 2, 3]},
        }
        self.write_data(original)

        store = Store(self.path)
        data = store.load()
        self.assertEqual(data["custom"], {"anything": [1, 2, 3]})
        self.assertEqual(data["days"]["2026-12-03"][0]["extra"], "kept")
        data["days"]["2026-12-03"].append(make_task("second"))
        store.save()

        saved = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["custom"], {"anything": [1, 2, 3]})
        self.assertEqual(saved["days"]["2026-12-03"][1]["text"], "second")
        self.assertEqual(saved["dismissed"], {"2026-12-03": "2026-12-02"})

    def test_daily_backup_is_written(self):
        store = Store(self.path)
        store.load()
        store.data["days"]["2026-12-03"] = [make_task("memo")]
        store.save()
        backup = self.path.parent / "backups" / "daybook-2026-12-03.json"
        self.assertTrue(backup.exists())
        self.assertEqual(
            json.loads(backup.read_text(encoding="utf-8"))["days"]["2026-12-03"][0][
                "text"
            ],
            "memo",
        )

    def test_backups_are_pruned_to_thirty(self):
        backups = self.path.parent / "backups"
        backups.mkdir(parents=True)
        for index in range(1, 36):
            (backups / ("daybook-2026-01-%02d.json" % index)).write_text("{}")

        store = Store(self.path)
        store.load()
        store.data["days"]["2026-12-03"] = [make_task("memo")]
        store.save()

        remaining = sorted(path.name for path in backups.glob("daybook-*.json"))
        self.assertEqual(len(remaining), 30)
        self.assertIn("daybook-2026-12-03.json", remaining)
        self.assertNotIn("daybook-2026-01-01.json", remaining)

    def test_corrupt_json_is_not_overwritten(self):
        self.path.write_text("{ this is not json", encoding="utf-8")
        before = self.path.read_bytes()
        store = Store(self.path)
        with self.assertRaises(StoreError):
            store.load()
        self.assertEqual(self.path.read_bytes(), before)
        self.assertFalse(self.path.parent.joinpath("backups").exists())

    def test_non_object_json_is_rejected(self):
        self.path.write_text("[1, 2, 3]", encoding="utf-8")
        with self.assertRaises(StoreError):
            Store(self.path).load()

    def test_snapshot_copies_the_current_file(self):
        self.write_data({"days": {"2026-12-03": [make_task("memo")]}, "dismissed": {}})
        store = Store(self.path)
        snapshot = store.snapshot("pre-clear")
        self.assertIsNotNone(snapshot)
        self.assertEqual(snapshot.name, "daybook-2026-12-03-pre-clear.json")
        self.assertEqual(
            json.loads(snapshot.read_text(encoding="utf-8"))["days"]["2026-12-03"][0][
                "text"
            ],
            "memo",
        )

    def test_file_is_private(self):
        if os.name != "posix":
            self.skipTest("POSIX permissions only")
        store = Store(self.path)
        store.load()
        store.data["days"]["2026-12-03"] = [make_task("memo")]
        store.save()
        mode = stat.S_IMODE(self.path.stat().st_mode)
        self.assertEqual(mode, 0o600)

    def test_default_path_respects_environment(self):
        target = self.dir / "elsewhere.json"
        with patch.dict(os.environ, {"DAYBOOK_FILE": str(target)}):
            self.assertEqual(default_path(), target)

    def test_default_home_uses_the_daybook_directory(self):
        home = self.dir / "daybook-home"
        with patch.dict(
            os.environ, {"DAYBOOK_HOME": str(home), "DAYBOOK_FILE": ""}
        ):
            self.assertEqual(default_home(), home)
            self.assertEqual(default_path(), home / "daybook.json")


if __name__ == "__main__":
    unittest.main()
