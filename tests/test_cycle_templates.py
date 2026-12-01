import unittest

from bot.cycle_templates import _observed_cycles


class TemplateTest(unittest.TestCase):
    def test_setup_and_incomplete_final_descent_are_excluded(self):
        scores = [0.0] * 60
        for frame in (2, 20, 28, 36, 44, 58):
            scores[frame] = 0.9
        scores[59] = 1.0
        cycles = _observed_cycles(scores, [2, 20, 28, 36, 44, 58], 8)
        self.assertEqual([bottom for _, bottom, _ in cycles], [20, 28, 36, 44])

    def test_repeated_appearance_without_matching_motion_is_excluded(self):
        scores = [0.0, 0.2, 0.8, 0.9, 0.7, 0.3, 0.0, 0.0] * 4
        self.assertEqual(_observed_cycles(scores, [7, 15, 23, 31], 8), [])
