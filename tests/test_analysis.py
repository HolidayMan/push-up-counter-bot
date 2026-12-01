import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bot.analysis import best_effort_count


class ReviewTest(unittest.TestCase):
    def run_readings(self, readings):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            with (
                patch("pushup_counter.count_video", side_effect=readings) as count,
                patch("bot.analysis.subprocess.run") as sample,
            ):
                result = best_effort_count(root / "video.mp4", "api", root)
        return (
            result,
            [c.kwargs["backend"] for c in count.call_args_list],
            sample.call_count,
        )

    def test_api_only_on_disagreement(self):
        counted = {"status": "counted", "count": 44}
        estimated = {"status": "estimated", "estimate": 42}
        self.assertEqual(self.run_readings([counted]), (counted, ["offline"], 0))
        self.assertEqual(
            self.run_readings([estimated, counted]), (counted, ["offline", "api"], 0)
        )
        self.assertEqual(
            self.run_readings([estimated, estimated]),
            (estimated, ["offline", "api"], 0),
        )

    def test_resampling_after_failed_review(self):
        initial = {"status": "estimated", "estimate": 42}
        failed = dict(initial, technical_errors={"frames": ["openai_http_429"]})
        for a, b, selected in ((44, 44, 44), (40, 43, 42)):
            result, backends, samples = self.run_readings(
                [initial, failed, dict(initial, estimate=a), dict(initial, estimate=b)]
            )
            self.assertEqual(
                (backends, samples), (["offline", "api", "offline", "offline"], 2)
            )
            self.assertEqual(
                (result["status"], result["estimate"], result["sample_counts"]),
                ("estimated", selected, [42, a, b]),
            )

    def test_no_numeric_evidence_and_unrelated_activities(self):
        unknown = {"status": "unresolved"}
        self.assertEqual(self.run_readings([unknown] * 4)[0], unknown)
        other = dict(unknown, evidence={"timeline": {"activity": "other"}})
        self.assertEqual(
            self.run_readings([{"status": "estimated", "estimate": 4}, other]),
            (other, ["offline", "api"], 0),
        )
