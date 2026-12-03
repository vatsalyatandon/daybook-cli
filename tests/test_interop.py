import json
import unittest
from unittest.mock import patch

from daybook.errors import UserError
from daybook.interop import (
    app_data_path,
    default_export_path,
    export_to,
    first_run_source,
    merge_file,
    payload_has_tasks,
    read_payload,
    restore_file,
)
from daybook.store import Store

from tests.support import CLITestCase, make_task


class ExportTests(CLITestCase):
    def test_export_uses_the_mac_app_shape(self):
        self.must("add", "memo")
        target = self.dir / "export.json"
        output = self.must("export", target)

        payload = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(set(payload), {"days", "dismissed"})
        self.assertNotIn("version", payload)
        self.assertEqual(payload["days"]["2026-12-03"][0]["text"], "memo")
        self.assertIn("Exported 1 day (1 task)", output)
        self.assertIn("Mac app can import", output)

    def test_default_export_path_prefers_downloads_on_macos(self):
        home = self.dir / "home"
        downloads = home / "Downloads"
        downloads.mkdir(parents=True)
        with patch("daybook.interop.sys.platform", "darwin"), patch(
            "daybook.interop.Path.home", return_value=home
        ):
            path = default_export_path()
        self.assertEqual(path.parent, downloads)
        self.assertEqual(path.name, "daybook-2026-12-03.json")

    def test_default_export_path_does_not_overwrite(self):
        home = self.dir / "home"
        downloads = home / "Downloads"
        downloads.mkdir(parents=True)
        (downloads / "daybook-2026-12-03.json").write_text("old")
        with patch("daybook.interop.sys.platform", "darwin"), patch(
            "daybook.interop.Path.home", return_value=home
        ):
            path = default_export_path()
        self.assertNotEqual(path.name, "daybook-2026-12-03.json")
        self.assertRegex(path.name, r"^daybook-2026-12-03-\d{4}\.json$")

    def test_export_to_a_directory_is_rejected(self):
        with self.assertRaises(UserError):
            export_to(Store(self.path), str(self.dir))

    def test_empty_export(self):
        result = export_to(Store(self.path), str(self.dir / "empty.json"))
        self.assertEqual((result.days, result.tasks), (0, 0))


class AppDetectionTests(CLITestCase):
    def setUp(self):
        super().setUp()
        self.home = self.dir / "home"
        self.app_file = (
            self.home
            / "Library"
            / "Application Support"
            / "Daybook"
            / "daybook.json"
        )
        self.app_file.parent.mkdir(parents=True)
        self.app_file.write_text(
            json.dumps(
                {
                    "days": {
                        "2026-12-02": [make_task("from the app", id="app-1")]
                    },
                    "dismissed": {},
                }
            ),
            encoding="utf-8",
        )

    def test_app_data_path(self):
        self.assertEqual(
            app_data_path(home=self.home, platform="darwin"), self.app_file
        )
        self.assertIsNone(app_data_path(home=self.home, platform="linux"))

    def test_payload_has_tasks(self):
        self.assertTrue(payload_has_tasks(self.app_file))
        empty = self.dir / "empty.json"
        empty.write_text('{"days": {"2026-12-03": []}}')
        self.assertFalse(payload_has_tasks(empty))

    def test_first_run_offers_the_app_file_only_when_empty(self):
        store = Store(self.path)
        with patch(
            "daybook.interop.app_data_path", return_value=self.app_file
        ):
            self.assertEqual(first_run_source(store), self.app_file)
            store.load()
            store.data["days"]["2026-12-03"] = [make_task("mine")]
            store.save()
            self.assertIsNone(first_run_source(store))


class ImportTests(CLITestCase):
    def write_export(self, payload, name="import.json"):
        path = self.dir / name
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def test_merge_dedupes_and_preserves_fields(self):
        self.write_data(
            {
                "version": 1,
                "days": {
                    "2026-12-03": [make_task("keep", id="keep-1")]
                },
                "dismissed": {},
            }
        )
        source = self.write_export(
            {
                "days": {
                    "2026-12-03": [
                        make_task("keep", id="keep-1"),
                        {"id": "new-1", "text": "new", "done": False, "custom": "x"},
                    ],
                    "2026-12-02": [make_task("old", id="old-1")],
                },
                "dismissed": {},
            }
        )

        result = merge_file(Store(self.path), str(source))
        self.assertEqual((result.days, result.tasks, result.skipped), (2, 2, 1))

        saved = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["days"]["2026-12-03"][1]["custom"], "x")
        self.assertEqual(saved["days"]["2026-12-02"][0]["text"], "old")
        self.assertTrue(
            (
                self.path.parent
                / "backups"
                / "daybook-2026-12-03-pre-import.json"
            ).exists()
        )

    def test_merge_reports_nothing_new(self):
        self.must("add", "memo")
        backup = self.dir / "backup.json"
        self.must("export", backup)
        output = self.must("import", backup)
        self.assertIn("Nothing new to import", output)

    def test_import_defaults_to_the_app_file_and_leaves_it_alone(self):
        source = self.write_export(
            {
                "days": {"2026-12-03": [make_task("from app", id="app-2")]},
                "dismissed": {},
            }
        )
        before = source.read_bytes()
        with patch("daybook.cli.app_data_path", return_value=source):
            output = self.must("import")
        self.assertIn("Imported 1 task", output)
        self.assertEqual(source.read_bytes(), before)

    def test_restore_replaces_everything(self):
        self.must("add", "current")
        source = self.write_export(
            {
                "days": {"2026-12-01": [make_task("restored", id="restored-1")]},
                "dismissed": {"2026-12-01": "2026-11-30"},
            }
        )

        result = restore_file(Store(self.path), str(source))
        self.assertEqual((result.days, result.tasks), (1, 1))

        data = self.data()
        self.assertEqual(list(data["days"]), ["2026-12-01"])
        self.assertEqual(data["days"]["2026-12-01"][0]["text"], "restored")
        self.assertEqual(data["dismissed"], {"2026-12-01": "2026-11-30"})
        self.assertTrue(
            (
                self.path.parent
                / "backups"
                / "daybook-2026-12-03-pre-restore.json"
            ).exists()
        )

    def test_restore_cli(self):
        self.must("add", "current")
        source = self.write_export(
            {
                "days": {"2026-12-01": [make_task("restored", id="restored-1")]},
                "dismissed": {},
            }
        )
        output = self.must("restore", source, "--yes")
        self.assertIn("Restored 1 day", output)
        self.assertEqual(
            [task["text"] for task in self.data()["days"]["2026-12-01"]],
            ["restored"],
        )

    def test_read_payload_rejects_other_json(self):
        wrong = self.dir / "wrong.json"
        wrong.write_text('{"hello": "world"}', encoding="utf-8")
        with self.assertRaises(UserError):
            read_payload(str(wrong))


if __name__ == "__main__":
    unittest.main()
