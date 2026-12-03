import os
import unittest
from unittest.mock import patch

from daybook.render import (
    Style,
    display_width,
    render_history,
    render_insights,
    render_open,
    render_search,
    render_show,
    render_today,
    terminal_width,
)
from daybook.stats import search

from tests.support import make_task

TODAY = "2026-12-03"


def plain_style():
    return Style(color=False, ascii=True)


class TodayViewTests(unittest.TestCase):
    def test_empty_day_has_a_hint(self):
        output = render_today({"days": {}, "dismissed": {}}, TODAY, plain_style())
        self.assertIn("Thursday, December 3, 2026", output)
        self.assertIn("Nothing logged yet", output)
        self.assertIn('daybook add "what needs doing today?"', output)

    def test_open_and_done_sections(self):
        data = {
            "days": {
                TODAY: [
                    make_task("memo", id="memo-1"),
                    make_task("shipped", done=True, id="shipped-1"),
                ]
            },
            "dismissed": {},
        }
        output = render_today(data, TODAY, plain_style())
        self.assertIn("1 of 2 done", output)
        self.assertIn("[ ]  memo", output)
        self.assertIn("[x]  shipped", output)
        self.assertIn("Done | 1", output)
        self.assertIn("#memo", output)

    def test_numbers_stay_stable_when_tasks_are_done(self):
        data = {
            "days": {
                TODAY: [
                    make_task("a", id="a-1"),
                    make_task("b", done=True, id="b-1"),
                    make_task("c", id="c-1"),
                ]
            },
            "dismissed": {},
        }
        output = render_today(data, TODAY, plain_style())
        self.assertIn("1  [ ]  a", output)
        self.assertIn("3  [ ]  c", output)
        self.assertIn("2  [x]  b", output)

    def test_carry_block_is_shown(self):
        data = {
            "days": {
                "2026-12-02": [
                    make_task("loose", id="loose-1"),
                    make_task("other", id="other-1"),
                ]
            },
            "dismissed": {},
        }
        output = render_today(data, TODAY, plain_style())
        self.assertIn("2 unfinished from Wed, Dec 2", output)
        self.assertIn("c1  loose", output)
        self.assertIn("daybook carry", output)
        self.assertIn("daybook dismiss", output)

    def test_control_characters_are_sanitized(self):
        data = {
            "days": {TODAY: [make_task("hello \x1b[31mred\x07\nnext", id="raw-1")]},
            "dismissed": {},
        }
        output = render_today(data, TODAY, plain_style())
        self.assertNotIn("\x1b", output)
        self.assertNotIn("\x07", output)
        self.assertIn("hello [31mred next", output)

    def test_session_prefix_uses_slash_commands(self):
        data = {
            "days": {"2026-12-02": [make_task("loose", id="loose-1")]},
            "dismissed": {},
        }
        output = render_today(data, TODAY, plain_style(), prefix="/")
        self.assertIn("/carry", output)
        self.assertIn("/dismiss", output)
        self.assertNotIn("daybook carry", output)

        empty = render_today({"days": {}, "dismissed": {}}, TODAY, plain_style(), prefix="/")
        self.assertIn('/add "what needs doing today?"', empty)

    def test_unicode_view(self):
        data = {"days": {TODAY: [make_task("memo")]}, "dismissed": {}}
        output = render_today(data, TODAY, Style(color=False))
        self.assertIn("○", output)
        self.assertFalse(output.isascii())

    def test_ascii_view_is_ascii(self):
        data = {
            "days": {TODAY: [make_task("memo", done=True, id="memo-1")]},
            "dismissed": {},
        }
        output = render_today(data, TODAY, plain_style())
        self.assertTrue(output.isascii())


class OtherViewsTests(unittest.TestCase):
    def test_show_view(self):
        data = {
            "days": {
                "2026-12-02": [
                    make_task("moved", carriedTo="2026-12-03", id="moved-1"),
                    make_task("finished", done=True, id="finished-1"),
                ]
            },
            "dismissed": {},
        }
        output = render_show(data, "2026-12-02", plain_style())
        self.assertIn("Wednesday, December 2, 2026", output)
        self.assertIn("moved to Thu, Dec 3", output)
        self.assertIn("1 of 1 done", output)

    def test_empty_show_view(self):
        output = render_show({"days": {}, "dismissed": {}}, "2026-12-02", plain_style())
        self.assertIn("Nothing logged this day.", output)

    def test_open_view(self):
        data = {
            "days": {
                "2026-11-30": [
                    make_task("ancient", id="ancient-task"),
                    make_task("moved", carriedTo=TODAY, id="moved-task"),
                ],
                "2026-12-02": [make_task("recent", id="recent-task")],
            },
            "dismissed": {},
        }
        output = render_open(data, TODAY, plain_style())
        self.assertIn("Open tasks", output)
        self.assertIn("2 unfinished tasks", output)
        self.assertIn("3 days ago", output)
        self.assertIn("1 day ago", output)
        self.assertIn("#anci", output)
        self.assertIn("daybook carry #id", output)
        self.assertNotIn("moved", output)

    def test_empty_open_view(self):
        output = render_open({"days": {}, "dismissed": {}}, TODAY, plain_style())
        self.assertIn("Nothing is waiting", output)

    def test_history_view(self):
        data = {
            "days": {
                TODAY: [
                    make_task("done", done=True),
                    make_task("open"),
                ]
            },
            "dismissed": {},
        }
        output = render_history(data, TODAY, plain_style(), weeks=26)
        self.assertIn("History", output)
        self.assertIn("1 day logged", output)
        self.assertIn("Dec", output)
        self.assertIn("All done", output)
        self.assertTrue(output.isascii())

    def test_insights_view(self):
        data = {
            "days": {
                TODAY: [make_task("done", done=True), make_task("open")],
            },
            "dismissed": {},
        }
        output = render_insights(data, TODAY, plain_style())
        self.assertIn("Insights", output)
        self.assertIn("50%", output)
        self.assertIn("Tasks finished by weekday", output)
        self.assertIn("Keeps slipping", output)
        self.assertIn("Streak", output)

    def test_search_view(self):
        data = {
            "days": {
                "2026-12-02": [make_task("review the deck", id="deck-1")],
                TODAY: [make_task("deck cleanup", done=True, id="deck-2")],
            },
            "dismissed": {},
        }
        matches, total = search(data, "deck")
        output = render_search("deck", matches, total, plain_style())
        self.assertIn("Search", output)
        self.assertIn('"deck"', output)
        self.assertIn("Thu, Dec 3", output)
        self.assertIn("Wed, Dec 2", output)

    def test_search_view_empty(self):
        output = render_search("nothing", [], 0, plain_style())
        self.assertIn("No tasks match", output)


class StyleTests(unittest.TestCase):
    def test_color_codes(self):
        style = Style(color=True, ascii=False)
        style.truecolor = False
        self.assertIn("\x1b[38;5;26m", style.s("x", fg="accent"))

    def test_no_color(self):
        style = Style(color=False)
        self.assertEqual(style.s("x", fg="accent"), "x")


class WidthTests(unittest.TestCase):
    def test_display_width_counts_wide_and_combining_characters(self):
        self.assertEqual(display_width("abc"), 3)
        self.assertEqual(display_width("漢字"), 4)
        self.assertEqual(display_width("e\u0301"), 1)
        self.assertEqual(display_width("🎉"), 2)

    def test_terminal_width_uses_the_detected_size(self):
        with patch(
            "daybook.render.shutil.get_terminal_size",
            return_value=os.terminal_size((123, 40)),
        ):
            self.assertEqual(terminal_width(), 123)

    def test_long_task_wraps_under_its_own_column(self):
        data = {
            "days": {
                TODAY: [
                    make_task("alpha bravo charlie delta echo foxtrot golf hotel "
                              "india juliet kilo lima", id="long-1")
                ]
            },
            "dismissed": {},
        }
        with patch("daybook.render.terminal_width", return_value=50):
            output = render_today(data, TODAY, plain_style())

        lines = output.splitlines()
        self.assertGreater(len(lines), 5)
        task_lines = [line for line in lines if "alpha" in line or "juliet" in line]
        self.assertGreaterEqual(len(task_lines), 2)
        self.assertTrue(task_lines[0].startswith("  1  [ ]  alpha"))
        self.assertTrue(task_lines[1].startswith(" " * len("  1  [ ]  ")))
        for line in lines:
            self.assertLessEqual(display_width(line), 50, line)

    def test_cjk_task_text_stays_within_the_width(self):
        data = {
            "days": {
                TODAY: [
                    make_task("漢字 " * 12, id="cjk-1"),
                ]
            },
            "dismissed": {},
        }
        with patch("daybook.render.terminal_width", return_value=40):
            output = render_today(data, TODAY, plain_style())
        for line in output.splitlines():
            self.assertLessEqual(display_width(line), 40, line)


if __name__ == "__main__":
    unittest.main()
