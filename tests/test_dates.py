import datetime as dt
import os
import unittest
from unittest.mock import patch

from daybook.dates import (
    DateError,
    add_days,
    fmt_long,
    fmt_short,
    is_key,
    key_of,
    mon_idx,
    parse_date_arg,
    parse_key,
    today_key,
)


class DateTests(unittest.TestCase):
    def test_keys_round_trip(self):
        day = dt.date(2026, 12, 3)
        self.assertEqual(key_of(day), "2026-12-03")
        self.assertEqual(parse_key("2026-12-03"), day)
        self.assertTrue(is_key("2026-12-03"))
        self.assertFalse(is_key("2026-12-3"))
        self.assertFalse(is_key("nope"))

    def test_add_days(self):
        day = dt.date(2026, 1, 1)
        self.assertEqual(add_days(day, -1), dt.date(2025, 12, 31))
        self.assertEqual(add_days(day, 31), dt.date(2026, 2, 1))

    def test_monday_index(self):
        self.assertEqual(mon_idx(dt.date(2026, 12, 3)), 3)  # Thursday
        self.assertEqual(mon_idx(dt.date(2026, 12, 6)), 6)  # Sunday
        self.assertEqual(mon_idx(dt.date(2026, 12, 7)), 0)  # Monday

    def test_today_override(self):
        with patch.dict(os.environ, {"DAYBOOK_TODAY": "2026-12-03"}):
            self.assertEqual(today_key(), "2026-12-03")
        with patch.dict(os.environ, {"DAYBOOK_TODAY": "03/12/2026"}):
            with self.assertRaises(DateError):
                today_key()

    def test_parse_date_arg(self):
        self.assertEqual(parse_date_arg("today", "2026-12-03"), dt.date(2026, 12, 3))
        self.assertEqual(
            parse_date_arg("yesterday", "2026-12-03"), dt.date(2026, 12, 2)
        )
        self.assertEqual(
            parse_date_arg("tomorrow", "2026-12-03"), dt.date(2026, 12, 4)
        )
        self.assertEqual(
            parse_date_arg("2026-11-30", "2026-12-03"), dt.date(2026, 11, 30)
        )
        for bad in ("", "someday", "2026-13-01", "12/03"):
            with self.assertRaises(DateError):
                parse_date_arg(bad, "2026-12-03")

    def test_formatting(self):
        day = dt.date(2026, 12, 3)
        self.assertEqual(fmt_long(day), "Thursday, December 3, 2026")
        self.assertEqual(fmt_short(day), "Thu, Dec 3")


if __name__ == "__main__":
    unittest.main()
