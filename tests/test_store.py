import errno
import io
import json
import os
import stat
import unittest
from contextlib import redirect_stderr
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

    def test_daily_backup_holds_the_state_from_before_the_first_save(self):
        self.write_data(
            {
                "days": {"2026-12-02": [make_task("yesterday")]},
                "dismissed": {},
            }
        )
        self.must("add", "today")
        self.must("add", "later")

        backup = self.path.parent / "backups" / "daybook-2026-12-03.json"
        saved = json.loads(backup.read_text(encoding="utf-8"))
        self.assertEqual(list(saved["days"]), ["2026-12-02"])
        self.assertEqual(saved["days"]["2026-12-02"][0]["text"], "yesterday")

    def test_tagged_snapshots_do_not_push_out_daily_backups(self):
        backups = self.path.parent / "backups"
        backups.mkdir(parents=True)
        for index in range(1, 31):
            (backups / ("daybook-2026-01-%02d.json" % index)).write_text("{}")
        for index in range(60):
            (backups / ("daybook-2026-01-15-pre-rm-%02d.json" % index)).write_text("{}")

        store = Store(self.path)
        store.load()
        store.data["days"]["2026-12-03"] = [make_task("memo")]
        store.save()

        daily = [
            path for path in backups.glob("daybook-*.json")
            if path.name.count("-") == 3
        ]
        tagged = [
            path for path in backups.glob("daybook-*.json")
            if path.name.count("-") > 3
        ]
        self.assertEqual(len(daily), 30)
        self.assertEqual(len(tagged), 50)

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

    def test_invalid_utf8_is_reported_as_a_store_error(self):
        self.path.write_bytes(b"\xff\xfe\x00not utf-8")
        before = self.path.read_bytes()
        with self.assertRaises(StoreError) as caught:
            Store(self.path).load()
        self.assertIn("not valid UTF-8", str(caught.exception))
        self.assertEqual(self.path.read_bytes(), before)

        code, _, err = self.run_cli("add", "nope")
        self.assertEqual(code, 1)
        self.assertIn("not valid UTF-8", err)
        self.assertEqual(self.path.read_bytes(), before)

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

    def test_new_data_directory_is_private(self):
        if os.name != "posix":
            self.skipTest("POSIX permissions only")
        path = self.dir / "nested" / "daybook.json"
        store = Store(path)
        store.load()
        store.data["days"]["2026-12-03"] = [make_task("memo")]
        store.save()
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)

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


class LockTests(CLITestCase):
    def test_lock_timeout_reports_a_clear_error_without_writing(self):
        store = Store(self.path)
        store.load()
        store.data["days"]["2026-12-03"] = [make_task("memo")]

        busy = BlockingIOError(errno.EAGAIN, "busy")
        with patch("daybook.store.LOCK_TIMEOUT", 0.01), patch(
            "daybook.store.LOCK_POLL", 0.001
        ), patch("daybook.store.fcntl.flock", side_effect=busy):
            with self.assertRaises(StoreError) as caught:
                store.save()

        self.assertIn("gave up", str(caught.exception))
        self.assertFalse(self.path.exists())

    def test_warns_when_the_lock_file_cannot_be_opened(self):
        store = Store(self.path)
        store.load()
        store.data["days"]["2026-12-03"] = [make_task("memo")]

        err = io.StringIO()
        with patch("builtins.open", side_effect=OSError("denied")), redirect_stderr(err):
            store.save()

        self.assertIn("continuing without a lock", err.getvalue())
        self.assertEqual(self.tasks()[0]["text"], "memo")


class QuarantineTests(CLITestCase):
    def test_malformed_entries_are_quarantined_with_one_warning(self):
        self.write_data(
            {
                "version": 1,
                "days": {
                    "2026-12-03": [
                        make_task("good"),
                        "not a task",
                        {"text": "kept", "id": "kept-1", "done": False},
                    ],
                    "2026-12-02": "not a day",
                },
                "dismissed": {"2026-12-03": 17, "2026-12-02": "2026-12-01"},
            }
        )

        code, _, err = self.run_cli("add", "fresh")
        self.assertEqual(code, 0)
        self.assertEqual(err.count("malformed"), 1)
        self.assertIn("quarantine-", err)

        quarantines = list(self.path.parent.glob("quarantine-*.json"))
        self.assertEqual(len(quarantines), 1)
        payload = json.loads(quarantines[0].read_text(encoding="utf-8"))
        self.assertEqual(len(payload["dropped"]), 3)
        self.assertEqual(
            sorted(item["reason"] for item in payload["dropped"]),
            [
                "day is not a list",
                "dismissal is not a string",
                "task is not an object",
            ],
        )

        saved = self.data()
        self.assertEqual(
            [task["text"] for task in saved["days"]["2026-12-03"]],
            ["good", "kept", "fresh"],
        )
        self.assertNotIn("2026-12-02", saved["days"])
        self.assertEqual(
            saved["dismissed"], {"2026-12-02": "2026-12-01"}
        )

    def test_a_valid_file_produces_no_quarantine(self):
        self.must("add", "fine")
        self.assertFalse(list(self.path.parent.glob("quarantine-*.json")))


class MigrationTests(CLITestCase):
    def test_ordered_migrations_are_applied_and_recorded(self):
        self.write_data(
            {
                "version": 1,
                "days": {"2026-12-03": [make_task("memo", keep="yes")]},
                "dismissed": {},
            }
        )
        calls = []

        def first(data):
            calls.append("first")
            data["days"]["2026-12-03"][0]["migrated"] = 1

        def second(data):
            calls.append("second")
            data["days"]["2026-12-03"][0]["migrated"] = 2

        with patch("daybook.store.SCHEMA_VERSION", 3), patch(
            "daybook.store.MIGRATIONS", [(2, first), (3, second)]
        ):
            store = Store(self.path)
            data = store.load()
            self.assertEqual(calls, ["first", "second"])
            self.assertEqual(data["version"], 3)
            task = data["days"]["2026-12-03"][0]
            self.assertEqual(task["migrated"], 2)
            self.assertEqual(task["keep"], "yes")

        snapshot = (
            self.path.parent / "backups" / "daybook-2026-12-03-pre-migration.json"
        )
        self.assertTrue(snapshot.exists())
        self.assertEqual(
            json.loads(snapshot.read_text(encoding="utf-8"))["version"], 1
        )

    def test_newer_data_version_refuses_to_load_or_write(self):
        self.write_data(
            {
                "version": 99,
                "days": {"2026-12-03": [make_task("memo")]},
                "dismissed": {},
            }
        )
        before = self.path.read_bytes()
        store = Store(self.path)
        with self.assertRaises(StoreError) as caught:
            store.load()
        self.assertIn("newer Daybook", str(caught.exception))
        self.assertEqual(self.path.read_bytes(), before)

        code, _, err = self.run_cli("add", "nope")
        self.assertEqual(code, 1)
        self.assertIn("newer Daybook", err)
        self.assertEqual(self.path.read_bytes(), before)

    def test_migration_refuses_to_run_without_a_snapshot(self):
        self.write_data(
            {
                "version": 1,
                "days": {"2026-12-03": [make_task("memo")]},
                "dismissed": {},
            }
        )
        before = self.path.read_bytes()
        with patch("daybook.store.SCHEMA_VERSION", 2), patch(
            "daybook.store.MIGRATIONS", [(2, lambda data: None)]
        ), patch("daybook.store.Store.snapshot", return_value=None):
            with self.assertRaises(StoreError) as caught:
                Store(self.path).load()
        self.assertIn("pre-migration snapshot", str(caught.exception))
        self.assertEqual(self.path.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
