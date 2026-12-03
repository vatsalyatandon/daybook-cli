import json
import os
import unittest
from unittest.mock import patch

from daybook.render import Style
from daybook.repl import Session
from daybook.store import Store

from tests.support import CLITestCase, make_task


class SessionTests(CLITestCase):
    def make_session(self, ask=None):
        self.output = []
        self.session = Session(
            Store(self.path),
            Style(color=False, ascii=True),
            ask=ask or (lambda prompt: ""),
            write=self.output.append,
        )
        return self.session

    def out(self):
        return "\n".join(self.output)

    def test_bare_text_adds_a_task(self):
        session = self.make_session()
        session.handle_line("write the memo")

        self.assertEqual(self.tasks()[0]["text"], "write the memo")
        self.assertIn("+ 1  write the memo", self.out())
        self.assertIn("0 of 1 done", self.out())

    def test_slash_add_allows_leading_slash_text(self):
        session = self.make_session()
        session.handle_line("/add /literal task")
        self.assertEqual(self.tasks()[0]["text"], "/literal task")

    def test_slash_commands_accept_tabs(self):
        session = self.make_session()
        session.handle_line("/add\ttab added")
        self.assertEqual(self.tasks()[0]["text"], "tab added")
        session.handle_line("/done\t1")
        self.assertTrue(self.tasks()[0]["done"])

    def test_slash_done_uses_stable_numbers(self):
        session = self.make_session()
        for text in ("a", "b", "c"):
            session.handle_line(text)
        session.handle_line("/done 1")
        session.handle_line("/done 3")

        tasks = {task["text"]: task for task in self.tasks()}
        self.assertTrue(tasks["a"]["done"])
        self.assertFalse(tasks["b"]["done"])
        self.assertTrue(tasks["c"]["done"])

    def test_slash_edit_and_rm(self):
        session = self.make_session()
        session.handle_line("old")
        session.handle_line("/edit 1 new text")
        self.assertEqual(self.tasks()[0]["text"], "new text")

        session.handle_line("/rm 1")
        self.assertEqual(self.tasks(), [])
        self.assertIn("No tasks today", self.out())

    def test_slash_undo_reverts_the_last_change(self):
        session = self.make_session()
        session.handle_line("temporary")
        session.handle_line("/undo")
        self.assertEqual(self.tasks(), [])
        self.assertIn("Undid add", self.out())

    def test_slash_undone_still_untick(self):
        session = self.make_session()
        session.handle_line("task")
        session.handle_line("/done 1")
        session.handle_line("/undone 1")
        self.assertFalse(self.tasks()[0]["done"])

    def test_unknown_command_is_reported(self):
        session = self.make_session()
        session.handle_line("/nope")
        self.assertIn("unknown command /nope", self.out())

    def test_unexpected_error_does_not_end_the_session(self):
        session = self.make_session()
        with patch(
            "daybook.interop.export_to", side_effect=OSError("disk on fire")
        ):
            session.handle_line("/export /tmp/out.json")
        self.assertIn("unexpected error: disk on fire", self.out())
        self.assertTrue(session.running)

        session.handle_line("still working")
        self.assertEqual(self.tasks()[0]["text"], "still working")

    def test_bad_reference_is_reported(self):
        session = self.make_session()
        session.handle_line("one")
        session.handle_line("/done 9")
        self.assertIn("no task numbered 9", self.out())
        self.assertFalse(self.tasks()[0]["done"])

    def test_help_lists_export(self):
        session = self.make_session()
        session.handle_line("/help")
        self.assertIn("/export", self.out())
        self.assertIn("/import", self.out())

    def test_quit_stops_the_session(self):
        session = self.make_session()
        session.handle_line("/quit")
        self.assertFalse(session.running)

    def test_today_and_show(self):
        session = self.make_session()
        session.handle_line("memo")
        session.handle_line("/today")
        self.assertIn("Thursday, December 3, 2026", self.out())
        session.handle_line("/show yesterday")
        self.assertIn("Wednesday, December 2, 2026", self.out())

    def test_history_and_insights_run(self):
        session = self.make_session()
        session.handle_line("memo")
        session.handle_line("/history 4")
        session.handle_line("/insights")
        output = self.out()
        self.assertIn("History", output)
        self.assertIn("Insights", output)

    def test_path_prints_the_store(self):
        session = self.make_session()
        session.handle_line("/path")
        self.assertIn(str(self.path.absolute()), self.out())

    def test_carry(self):
        self.write_data(
            {
                "days": {"2026-12-02": [make_task("loose", id="loose-1")]},
                "dismissed": {},
            }
        )
        session = self.make_session()
        session.handle_line("/carry")
        self.assertEqual([task["text"] for task in self.tasks()], ["loose"])
        self.assertIn("Carried 1 task", self.out())

    def test_open_lists_older_waiting_tasks(self):
        self.write_data(
            {
                "days": {
                    "2026-11-30": [make_task("ancient", id="ancient-task")],
                    "2026-12-02": [make_task("recent", id="recent-task")],
                },
                "dismissed": {},
            }
        )
        session = self.make_session()
        session.handle_line("/open")
        self.assertIn("ancient", self.out())
        self.assertIn("recent", self.out())

    def test_export_import_round_trip(self):
        session = self.make_session()
        session.handle_line("keep me")
        export_path = self.dir / "export.json"
        session.handle_line("/export " + str(export_path))
        self.assertTrue(export_path.exists())
        self.assertIn("Exported 1 day", self.out())

        session = self.make_session(ask=lambda prompt: "erase")
        session.handle_line("/wipe")
        self.assertEqual(session.store.load()["days"], {})

        session.handle_line("/import " + str(export_path))
        self.assertEqual([task["text"] for task in self.tasks()], ["keep me"])
        self.assertIn("Imported 1 task from 1 day", self.out())

    def test_wipe_requires_confirmation(self):
        session = self.make_session(ask=lambda prompt: "no")
        session.handle_line("important")
        session.handle_line("/wipe")
        self.assertEqual(len(self.tasks()), 1)
        self.assertIn("Cancelled", self.out())

        session = self.make_session(ask=lambda prompt: "y")
        session.handle_line("/wipe")
        self.assertEqual(len(self.tasks()), 1)
        self.assertIn("Cancelled", self.out())

        session = self.make_session(ask=lambda prompt: "erase")
        session.handle_line("/wipe")
        self.assertEqual(self.tasks(), [])
        self.assertIn("Erased all Daybook data", self.out())

    def test_export_to_stdout(self):
        session = self.make_session()
        session.handle_line("memo")
        self.output.clear()
        session.handle_line("/export -")
        payload = json.loads(self.out())
        self.assertEqual(payload["days"]["2026-12-03"][0]["text"], "memo")

    def test_session_paths_expand_tilde(self):
        home = self.dir / "home"
        home.mkdir()
        session = self.make_session()
        session.handle_line("memo")
        with patch.dict(os.environ, {"HOME": str(home)}):
            session.handle_line("/export ~/session.json")
        self.assertTrue((home / "session.json").exists())

    def test_import_without_path_uses_detected_app_data(self):
        export_path = self.dir / "app.json"
        export_path.write_text(
            json.dumps(
                {
                    "days": {
                        "2026-12-03": [make_task("from the app", id="app-1")]
                    },
                    "dismissed": {},
                }
            ),
            encoding="utf-8",
        )
        session = self.make_session(ask=lambda prompt: "y")
        with patch("daybook.interop.app_data_path", return_value=export_path):
            session.handle_line("/import")
        self.assertEqual([task["text"] for task in self.tasks()], ["from the app"])
        self.assertIn("Imported 1 task", self.out())

    def test_import_without_path_when_no_app_data(self):
        session = self.make_session()
        with patch("daybook.interop.app_data_path", return_value=None):
            session.handle_line("/import")
        self.assertIn("usage: /import", self.out())

    def test_restore_replaces_everything(self):
        session = self.make_session()
        session.handle_line("old")
        export_path = self.dir / "snapshot.json"
        session.handle_line("/export " + str(export_path))
        session.handle_line("new")

        session = self.make_session(ask=lambda prompt: "y")
        session.handle_line("/restore " + str(export_path))
        self.assertEqual(
            [task["text"] for task in self.tasks()], ["old"]
        )
        self.assertIn("Restored 1 day", self.out())

    def test_run_loop(self):
        answers = iter(["write memo", "/done 1", "/quit"])
        session = self.make_session(ask=lambda prompt: next(answers))
        with patch("daybook.interop.first_run_source", return_value=None):
            code = session.run()

        self.assertEqual(code, 0)
        output = self.out()
        self.assertIn("Daybook", output)
        self.assertIn("write memo", output)
        self.assertIn("Bye.", output)
        self.assertTrue(self.tasks()[0]["done"])

    def test_prompt_uses_ascii_glyph(self):
        session = self.make_session()
        self.assertEqual(session.prompt(), "> ")

    def test_history_file_is_private_from_the_start(self):
        from daybook import repl
        import stat

        if repl.readline is None or os.name != "posix":
            self.skipTest("readline permissions only")
        session = self.make_session()
        session._save_history()
        mode = stat.S_IMODE(session.store.history_path.stat().st_mode)
        self.assertEqual(mode, 0o600)

    def test_command_completion(self):
        matches = [
            Session._complete("/d", index)
            for index in range(5)
        ]
        self.assertIn("/done", matches)
        self.assertIn("/dismiss", matches)
        self.assertIsNone(Session._complete("task", 0))


if __name__ == "__main__":
    unittest.main()
