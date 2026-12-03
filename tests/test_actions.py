import json
import os
import unittest
from unittest.mock import patch

from tests.support import CLITestCase, make_task


class AddAndEditTests(CLITestCase):
    def test_add_task(self):
        output = self.must("add", "write", "the", "memo")
        self.assertIn("+ 1  write the memo", output)
        self.assertIn("0 of 1 done", output)

        tasks = self.tasks()
        self.assertEqual(len(tasks), 1)
        task = tasks[0]
        self.assertEqual(task["text"], "write the memo")
        self.assertFalse(task["done"])
        self.assertIsInstance(task["createdAt"], int)
        self.assertNotIn("doneAt", task)
        self.assertIsInstance(task["id"], str)

    def test_add_already_done(self):
        self.must("add", "-d", "shipped it")
        task = self.tasks()[0]
        self.assertTrue(task["done"])
        self.assertIsInstance(task["doneAt"], int)

    def test_empty_add_is_rejected(self):
        code, _, err = self.run_cli("add", "   ")
        self.assertEqual(code, 1)
        self.assertIn("empty", err)

    def test_done_by_number(self):
        self.must("add", "first")
        self.must("add", "second")
        self.must("done", "2")

        tasks = self.tasks()
        self.assertFalse(tasks[0]["done"])
        self.assertTrue(tasks[1]["done"])
        self.assertIsInstance(tasks[1]["doneAt"], int)

    def test_done_by_id_prefix(self):
        self.must("add", "first")
        self.must("add", "second")
        prefix = self.tasks()[1]["id"][:4]
        self.must("done", "#" + prefix)
        self.assertTrue(self.tasks()[1]["done"])

    def test_numbers_are_stable_when_tasks_move_to_done(self):
        self.must("add", "a")
        self.must("add", "b")
        self.must("add", "c")
        self.must("done", "1")  # a is done, but c is still #3
        self.must("done", "3")
        self.must("add", "d")  # d becomes #4
        self.must("undone", "1")

        tasks = {task["text"]: task for task in self.tasks()}
        self.assertFalse(tasks["a"]["done"])
        self.assertFalse(tasks["b"]["done"])
        self.assertTrue(tasks["c"]["done"])
        self.assertFalse(tasks["d"]["done"])

    def test_rm_uses_stable_numbers(self):
        self.must("add", "a")
        self.must("add", "b")
        self.must("add", "c")
        self.must("done", "2")
        self.must("rm", "3")
        self.assertEqual([task["text"] for task in self.tasks()], ["a", "b"])

    def test_duplicate_references_only_toggle_once(self):
        self.must("add", "one")
        output = self.must("done", "1", "1")
        self.assertEqual(output.count("[x]"), 1)
        self.assertTrue(self.tasks()[0]["done"])

    def test_undone(self):
        self.must("add", "-d", "was done")
        self.must("undone", "1")
        task = self.tasks()[0]
        self.assertFalse(task["done"])
        self.assertIsNone(task.get("doneAt"))

    def test_edit(self):
        self.must("add", "old text")
        output = self.must("edit", "1", "new", "text")
        self.assertEqual(self.tasks()[0]["text"], "new text")
        self.assertIn("~ 1  new text", output)

    def test_rm_removes_selected_tasks(self):
        self.must("add", "a")
        self.must("add", "b")
        self.must("add", "c")
        self.must("rm", "1", "3")
        self.assertEqual([task["text"] for task in self.tasks()], ["b"])

    def test_bad_reference_changes_nothing(self):
        self.must("add", "one")
        before = self.path.read_bytes()
        code, _, err = self.run_cli("done", "9")
        self.assertEqual(code, 1)
        self.assertIn("no task numbered 9", err)
        self.assertEqual(self.path.read_bytes(), before)

    def test_actions_need_tasks(self):
        code, _, err = self.run_cli("done", "1")
        self.assertEqual(code, 1)
        self.assertIn("no tasks today", err)


class CarryTests(CLITestCase):
    def test_carry_all_from_most_recent_day(self):
        self.write_data(
            {
                "days": {
                    "2026-12-01": [make_task("older", id="older-1")],
                    "2026-12-02": [
                        make_task("loose", id="loose-1"),
                        make_task("finished", done=True, id="done-1"),
                    ],
                },
                "dismissed": {},
            }
        )

        output = self.must("carry")
        self.assertIn("Carried 1 task from Wed, Dec 2", output)

        saved = self.data()
        source = saved["days"]["2026-12-02"][0]
        self.assertEqual(source["carriedTo"], self.today)

        today_tasks = self.tasks()
        self.assertEqual(len(today_tasks), 1)
        carried = today_tasks[0]
        self.assertEqual(carried["text"], "loose")
        self.assertFalse(carried["done"])
        self.assertEqual(carried["carriedFrom"], "2026-12-02")
        self.assertEqual(carried["carryCount"], 1)
        self.assertIsInstance(carried["createdAt"], int)
        self.assertNotEqual(carried["id"], "loose-1")

    def test_carry_selected_candidate(self):
        self.write_data(
            {
                "days": {
                    "2026-12-02": [
                        make_task("first", id="first-1"),
                        make_task("second", id="second-1"),
                    ]
                },
                "dismissed": {},
            }
        )

        self.must("carry", "c2")
        saved = self.data()
        self.assertNotIn("carriedTo", saved["days"]["2026-12-02"][0])
        self.assertEqual(saved["days"]["2026-12-02"][1]["carriedTo"], self.today)
        self.assertEqual([task["text"] for task in self.tasks()], ["second"])

    def test_carry_uses_most_recent_earlier_day(self):
        self.write_data(
            {
                "days": {
                    "2026-12-01": [make_task("old", id="old-1")],
                    "2026-12-02": [make_task("new", id="new-1")],
                },
                "dismissed": {},
            }
        )
        self.must("carry")
        self.assertEqual([task["text"] for task in self.tasks()], ["new"])

    def test_all_done_most_recent_day_offers_nothing(self):
        self.write_data(
            {
                "days": {
                    "2026-12-01": [make_task("old", id="old-1")],
                    "2026-12-02": [make_task("finished", done=True, id="done-1")],
                },
                "dismissed": {},
            }
        )
        output = self.must("carry")
        self.assertIn("Nothing to carry", output)
        self.assertEqual(self.tasks(), [])

    def test_dismiss_hides_the_offer(self):
        self.write_data(
            {
                "days": {"2026-12-02": [make_task("loose", id="loose-1")]},
                "dismissed": {},
            }
        )
        output = self.must("dismiss")
        self.assertIn("Dismissed 1 unfinished task", output)
        self.assertEqual(self.data()["dismissed"][self.today], "2026-12-02")

        output = self.must("carry")
        self.assertIn("Nothing to carry", output)
        self.assertEqual(self.tasks(), [])

    def test_carry_list_only_lists(self):
        self.write_data(
            {
                "days": {"2026-12-02": [make_task("loose", id="loose-1")]},
                "dismissed": {},
            }
        )
        before = self.path.read_bytes()
        output = self.must("carry", "--list")
        self.assertIn("Unfinished from Wed, Dec 2", output)
        self.assertIn("c1  loose", output)
        self.assertEqual(self.path.read_bytes(), before)


class UndoTests(CLITestCase):
    def test_undo_add(self):
        self.must("add", "temporary")
        output = self.must("undo")
        self.assertIn("Undid add", output)
        self.assertEqual(self.data()["days"], {})

    def test_undo_rm_restores_the_task(self):
        self.must("add", "a")
        self.must("add", "b")
        self.must("rm", "1")
        self.must("undo")
        self.assertEqual([task["text"] for task in self.tasks()], ["a", "b"])

    def test_undo_wipe(self):
        self.must("add", "important")
        self.must("clear", "--yes")
        self.must("undo")
        self.assertEqual([task["text"] for task in self.tasks()], ["important"])

    def test_undo_carry_removes_the_copy_and_the_marker(self):
        self.write_data(
            {
                "days": {"2026-12-02": [make_task("loose", id="loose-1")]},
                "dismissed": {},
            }
        )
        self.must("carry")
        self.must("undo")
        self.assertEqual(self.tasks(), [])
        self.assertNotIn("carriedTo", self.data()["days"]["2026-12-02"][0])

    def test_undo_import(self):
        self.must("add", "keep")
        source = self.dir / "incoming.json"
        source.write_text(
            json.dumps(
                {
                    "days": {"2026-12-02": [make_task("new", id="new-1")]},
                    "dismissed": {},
                }
            ),
            encoding="utf-8",
        )
        self.must("import", source)
        self.assertEqual(
            [task["text"] for task in self.data()["days"]["2026-12-02"]],
            ["new"],
        )
        self.must("undo")
        self.assertNotIn("2026-12-02", self.data()["days"])

    def test_undo_restore(self):
        self.must("add", "current")
        source = self.dir / "restore.json"
        source.write_text(
            json.dumps(
                {
                    "days": {"2026-12-01": [make_task("restored", id="restored-1")]},
                    "dismissed": {},
                }
            ),
            encoding="utf-8",
        )
        self.must("restore", source, "--yes")
        self.must("undo")
        self.assertEqual([task["text"] for task in self.tasks()], ["current"])

    def test_undo_is_at_least_ten_levels_deep(self):
        for index in range(12):
            self.must("add", "task %d" % index)
        for _ in range(12):
            self.must("undo")
        self.assertEqual(self.data()["days"], {})
        code, _, err = self.run_cli("undo")
        self.assertEqual(code, 1)
        self.assertIn("nothing to undo", err)

    def test_undo_with_no_history_is_a_clear_error(self):
        code, _, err = self.run_cli("undo")
        self.assertEqual(code, 1)
        self.assertIn("nothing to undo", err)


class OpenTaskTests(CLITestCase):
    def write_mixed_history(self):
        self.write_data(
            {
                "days": {
                    "2026-11-30": [
                        make_task("ancient", id="ancient-task"),
                        make_task("finished", done=True, id="finished-task"),
                        make_task(
                            "already moved",
                            carriedTo="2026-12-01",
                            id="moved-task",
                        ),
                    ],
                    "2026-12-02": [make_task("recent", id="recent-task")],
                },
                "dismissed": {},
            }
        )

    def test_open_view_groups_every_older_open_task(self):
        self.write_mixed_history()
        output = self.must("open")
        self.assertIn("2 unfinished tasks from earlier days", output)
        self.assertIn("3 days ago", output)
        self.assertIn("1 day ago", output)
        self.assertIn("ancient", output)
        self.assertIn("recent", output)
        self.assertNotIn("    finished", output)
        self.assertNotIn("already moved", output)
        self.assertLess(output.index("recent"), output.index("ancient"))

    def test_carry_accepts_an_id_from_an_older_day(self):
        self.write_mixed_history()
        self.must("carry", "#anci")

        saved = self.data()
        self.assertEqual(
            saved["days"]["2026-11-30"][0]["carriedTo"], self.today
        )
        self.assertNotIn("carriedTo", saved["days"]["2026-12-02"][0])
        self.assertEqual([task["text"] for task in self.tasks()], ["ancient"])

    def test_carry_accepts_an_id_after_the_latest_offer_was_dismissed(self):
        self.write_data(
            {
                "days": {
                    "2026-12-01": [make_task("older", id="older-task")],
                    "2026-12-02": [make_task("newer", id="newer-task")],
                },
                "dismissed": {},
            }
        )
        self.must("dismiss")
        self.must("carry", "#olde")

        saved = self.data()
        self.assertEqual(
            saved["days"]["2026-12-01"][0]["carriedTo"], self.today
        )
        self.assertNotIn("carriedTo", saved["days"]["2026-12-02"][0])
        self.assertEqual([task["text"] for task in self.tasks()], ["older"])

    def test_carrying_twice_does_not_create_duplicates(self):
        self.write_data(
            {
                "days": {"2026-12-02": [make_task("loose", id="loose-1")]},
                "dismissed": {},
            }
        )
        self.must("carry")
        output = self.must("carry")
        self.assertIn("Nothing to carry", output)
        self.assertEqual([task["text"] for task in self.tasks()], ["loose"])


class DataCommandTests(CLITestCase):
    def test_show_is_read_only(self):
        self.must("add", "memo")
        before = self.path.read_bytes()
        output = self.must("show", "yesterday")
        self.assertIn("Nothing logged this day.", output)
        self.assertEqual(self.path.read_bytes(), before)

    def test_export_then_import_round_trip(self):
        self.must("add", "keep me")
        export_path = self.dir / "export.json"
        output = self.must("export", export_path)
        self.assertIn("Exported 1 day", output)
        exported = json.loads(export_path.read_text(encoding="utf-8"))
        self.assertEqual(exported["days"][self.today][0]["text"], "keep me")

        self.path.unlink()
        output = self.must("import", export_path)
        self.assertIn("Imported 1 task from 1 day", output)
        self.assertEqual(self.tasks()[0]["text"], "keep me")

        output = self.must("import", export_path)
        self.assertIn("Nothing new to import", output)
        self.assertEqual(len(self.tasks()), 1)

    def test_import_rejects_bad_files(self):
        bad = self.dir / "bad.json"
        bad.write_text("{nope", encoding="utf-8")
        code, _, err = self.run_cli("import", bad)
        self.assertEqual(code, 1)
        self.assertIn("not valid JSON", err)

        wrong = self.dir / "wrong.json"
        wrong.write_text('{"hello": "world"}', encoding="utf-8")
        code, _, err = self.run_cli("import", wrong)
        self.assertEqual(code, 1)
        self.assertIn("not a Daybook export", err)

    def test_clear_keeps_a_pre_clear_backup(self):
        self.must("add", "important")
        self.must("clear", "--yes")
        self.assertEqual(self.data()["days"], {})

        backup = (
            self.path.parent / "backups" / "daybook-2026-12-03-pre-wipe.json"
        )
        self.assertTrue(backup.exists())
        self.assertIn(
            "important", backup.read_text(encoding="utf-8")
        )

    def test_rm_keeps_a_pre_rm_snapshot(self):
        self.must("add", "important")
        self.must("rm", "1")
        backup = self.path.parent / "backups" / "daybook-2026-12-03-pre-rm.json"
        self.assertTrue(backup.exists())
        self.assertIn("important", backup.read_text(encoding="utf-8"))

    def test_path_prints_the_data_file(self):
        self.assertIn(str(self.path), self.must("path"))

    def test_tilde_is_expanded_in_path_arguments(self):
        home = self.dir / "home"
        home.mkdir()
        with patch.dict(os.environ, {"HOME": str(home)}):
            self.must("add", "memo")
            self.must("export", "~/export.json")
            self.assertTrue((home / "export.json").exists())

            self.path.unlink()
            self.must("import", "~/export.json")
            self.assertEqual([task["text"] for task in self.tasks()], ["memo"])

    def test_corrupt_file_blocks_writes(self):
        self.path.write_text("{ broken", encoding="utf-8")
        before = self.path.read_bytes()
        code, _, err = self.run_cli("add", "nope")
        self.assertEqual(code, 1)
        self.assertIn("not valid JSON", err)
        self.assertEqual(self.path.read_bytes(), before)


class SessionLaunchTests(CLITestCase):
    def test_bare_command_without_a_tty_prints_today(self):
        self.must("add", "memo")
        code, output, _ = self.run_cli()
        self.assertEqual(code, 0)
        self.assertIn("memo", output)
        self.assertNotIn("❯", output)
        self.assertNotIn("> ", output)

    def test_today_subcommand_is_always_static(self):
        self.must("add", "memo")
        output = self.must("today")
        self.assertIn("memo", output)
        self.assertNotIn("❯", output)

    def test_export_to_stdout(self):
        self.must("add", "memo")
        code, output, _ = self.run_cli("export", "-")
        self.assertEqual(code, 0)
        payload = json.loads(output)
        self.assertEqual(set(payload), {"days", "dismissed"})
        self.assertEqual(payload["days"]["2026-12-03"][0]["text"], "memo")


if __name__ == "__main__":
    unittest.main()
