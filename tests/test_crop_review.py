import json
import unittest
from unittest.mock import patch

from bot.crop_review import classify_crop_activity
from bot.squats import SquatCycle


class CropReviewTests(unittest.TestCase):
    def run_verdict(self, verdict):
        def transport(payload, timeout):
            self.assertEqual(payload["model"], "requested-model")
            self.assertFalse(payload["store"])
            self.assertEqual(timeout, 60)
            self.assertNotIn("estimate", payload["instructions"])
            return {
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {"type": "output_text", "text": json.dumps(verdict)}
                        ],
                    }
                ],
            }

        with patch("bot.crop_review._sheet", return_value="image") as sheet:
            result = classify_crop_activity(
                "clip",
                [SquatCycle(0, 4, 8), SquatCycle(8, 12, 16)],
                model="requested-model",
                transport=transport,
            )
            sheet.assert_called_once_with("clip", [(0, 0.5, 1), (1, 1.5, 2)])
            return result

    def test_explicit_activity_requires_high_confidence_and_evidence(self):
        for activity in ("squat", "pushup"):
            self.assertEqual(
                self.run_verdict(
                    {
                        "activity": activity,
                        "confidence": "high",
                        "evidence": "Visible support and joint mechanics.",
                    }
                ),
                activity,
            )
        for verdict in (
            {
                "activity": "squat",
                "confidence": "medium",
                "evidence": "Probably upright",
            },
            {
                "activity": "unidentified",
                "confidence": "high",
                "evidence": "Oscillating patch",
            },
            {"activity": "pushup", "confidence": "high", "evidence": " "},
            {"activity": "pushup", "confidence": "high", "evidence": "Cue", "count": 4},
        ):
            self.assertIsNone(self.run_verdict(verdict))

    def test_no_key_does_not_decode_or_call(self):
        with (
            patch.dict("os.environ", {"OPENAI_API_KEY": ""}),
            patch("bot.crop_review._sheet") as sheet,
        ):
            self.assertIsNone(classify_crop_activity("clip", [SquatCycle(0, 4, 8)]))
            sheet.assert_not_called()

    def test_transport_failure_abstains(self):
        with patch("bot.crop_review._sheet", return_value="image"):
            self.assertIsNone(
                classify_crop_activity(
                    "clip",
                    [SquatCycle(0, 4, 8)],
                    transport=lambda *args: (_ for _ in ()).throw(
                        RuntimeError("unavailable")
                    ),
                )
            )
