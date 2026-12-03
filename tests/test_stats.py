import unittest

from daybook.stats import level, search, stats
from daybook.model import progress

from tests.support import make_task

TODAY = "2026-12-03"  # Thursday


class LevelTests(unittest.TestCase):
    def test_levels(self):
        self.assertEqual(level([]), 0)
        self.assertEqual(level([make_task("a")]), 1)
        self.assertEqual(level([make_task("a", done=True), make_task("b")]), 2)
        self.assertEqual(
            level(
                [
                    make_task("a", done=True),
                    make_task("b", done=True),
                    make_task("c"),
                ]
            ),
            2,
        )
        self.assertEqual(
            level(
                [
                    make_task("a", done=True),
                    make_task("b", done=True),
                    make_task("c", done=True),
                    make_task("d"),
                ]
            ),
            3,
        )
        self.assertEqual(
            level([make_task("a", done=True), make_task("b", done=True)]), 4
        )


class CarryChainTests(unittest.TestCase):
    def chain(self):
        return {
            "days": {
                "2026-12-01": [
                    make_task(
                        "ship it",
                        id="one",
                        carriedTo="2026-12-02",
                    )
                ],
                "2026-12-02": [
                    make_task(
                        "ship it",
                        id="two",
                        carriedFrom="2026-12-01",
                        carriedTo="2026-12-03",
                        carryCount=1,
                    )
                ],
                "2026-12-03": [
                    make_task(
                        "ship it",
                        id="three",
                        done=True,
                        carriedFrom="2026-12-02",
                        carryCount=2,
                    )
                ],
            },
            "dismissed": {},
        }

    def test_window_counts_the_descendant_only(self):
        result = stats(self.chain(), TODAY)
        self.assertEqual(result["w7"]["total"], 1)
        self.assertEqual(result["w7"]["done"], 1)
        self.assertEqual(result["w7"]["rate"], 100)
        self.assertEqual(result["w7"]["logged"], 3)

    def test_heatmap_ignores_carried_sources(self):
        data = self.chain()
        self.assertEqual(level(data["days"]["2026-12-01"]), 0)
        self.assertEqual(level(data["days"]["2026-12-02"]), 0)
        self.assertEqual(level(data["days"]["2026-12-03"]), 4)

    def test_progress_ignores_carried_sources(self):
        data = self.chain()
        self.assertEqual(progress(data, "2026-12-01"), (0, 0))
        self.assertEqual(progress(data, "2026-12-02"), (0, 0))
        self.assertEqual(progress(data, "2026-12-03"), (1, 1))


class StatsTests(unittest.TestCase):
    def test_windows_and_streak(self):
        data = {
            "days": {
                "2026-12-03": [
                    make_task("one", done=True),
                    make_task("two"),
                ],
                "2026-12-02": [make_task("three", done=True)],
                "2026-12-01": [make_task("four")],
            },
            "dismissed": {},
        }
        result = stats(data, TODAY)
        self.assertEqual(result["w7"]["rate"], 50)  # 2 done of 4
        self.assertEqual(result["w7"]["done"], 2)
        self.assertEqual(result["w7"]["logged"], 3)
        self.assertEqual(result["w30"]["rate"], 50)
        self.assertEqual(result["streak"], 2)  # today and yesterday

    def test_streak_starts_yesterday_when_today_is_empty(self):
        data = {
            "days": {
                "2026-12-02": [make_task("done", done=True)],
                "2026-12-01": [make_task("done too", done=True)],
            },
            "dismissed": {},
        }
        self.assertEqual(stats(data, TODAY)["streak"], 2)

    def test_empty_data(self):
        result = stats({"days": {}, "dismissed": {}}, TODAY)
        self.assertIsNone(result["w7"]["rate"])
        self.assertEqual(result["streak"], 0)
        self.assertEqual(result["slipping"], [])

    def test_weekday_averages(self):
        data = {
            "days": {
                "2026-12-03": [  # Thursday
                    make_task("a", done=True),
                    make_task("b", done=True),
                ],
                "2026-12-04": [make_task("c")],  # Friday
            },
            "dismissed": {},
        }
        weekday = {item["name"]: item["avg"] for item in stats(data, TODAY)["weekday"]}
        self.assertEqual(weekday["Thu"], 2.0)
        self.assertEqual(weekday["Fri"], 0.0)
        self.assertEqual(weekday["Mon"], 0.0)

    def test_slipping_only_open_carried_tasks(self):
        data = {
            "days": {
                "2026-11-30": [
                    make_task("slipper", carryCount=3),
                    make_task("once", carryCount=1),
                    make_task("moved", carryCount=2, carriedTo="2026-12-01"),
                    make_task("finished", carryCount=4, done=True),
                ]
            },
            "dismissed": {},
        }
        slipping = stats(data, TODAY)["slipping"]
        self.assertEqual(
            [(item["text"], item["count"]) for item in slipping],
            [("slipper", 3), ("once", 1)],
        )

    def test_slipping_is_capped_at_six(self):
        tasks = [make_task("task %d" % index, carryCount=index + 1) for index in range(8)]
        data = {"days": {"2026-11-30": tasks}, "dismissed": {}}
        self.assertEqual(len(stats(data, TODAY)["slipping"]), 6)


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.data = {
            "days": {
                "2026-12-03": [make_task("Review the deck", done=True)],
                "2026-12-01": [
                    make_task("review PR #412"),
                    make_task("book flights", done=True),
                ],
                "2026-11-30": [make_task("Deck cleanup")],
            },
            "dismissed": {},
        }

    def test_case_insensitive_and_newest_first(self):
        matches, total = search(self.data, "review")
        self.assertEqual(total, 2)
        self.assertEqual([key for key, _ in matches], ["2026-12-03", "2026-12-01"])

    def test_state_filters(self):
        open_matches, _ = search(self.data, "review", only="open")
        self.assertEqual([task["done"] for _, task in open_matches], [False])
        done_matches, _ = search(self.data, "review", only="done")
        self.assertEqual([task["done"] for _, task in done_matches], [True])

    def test_limit(self):
        matches, total = search(self.data, "e", limit=1)
        self.assertEqual(len(matches), 1)
        self.assertGreater(total, 1)

    def test_empty_query(self):
        self.assertEqual(search(self.data, "   "), ([], 0))


if __name__ == "__main__":
    unittest.main()
