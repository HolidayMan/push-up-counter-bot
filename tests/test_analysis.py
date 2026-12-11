import json
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import call, patch

from bot.analysis import best_effort_count
from bot.squats import LegPose, _bilateral_agreement, _cycle_tracks, squat_events


class ReviewTest(unittest.TestCase):
    def setUp(self):
        self.classify = self.enterContext(
            patch("bot.analysis.classify_squats", return_value=None)
        )

    def test_stepping_stance_abstains_before_resampling(self):
        result = {"status": "unresolved", "reason": "stepping_stance"}
        self.classify.return_value = result
        with patch("pushup_counter.count_video") as count:
            self.assertEqual(best_effort_count(Path("clip"), "offline", None), result)
            count.assert_not_called()

    def test_squat_uses_local_pose_estimate_without_pushup_engine(self):
        result = {
            "status": "estimated",
            "exercise": "squat",
            "count": None,
            "estimate": 20,
        }
        self.classify.return_value = result
        with patch("pushup_counter.count_video") as count:
            self.assertEqual(
                best_effort_count(Path("video.mp4"), "api", Path("cache")), result
            )
        count.assert_not_called()

    def test_confirmed_pushup_set_wins_over_isolated_squat_like_setup(self):
        self.classify.return_value = {
            "status": "estimated",
            "exercise": "squat",
            "estimate": 1,
        }
        pushups = {"status": "counted", "count": 26}
        with patch("pushup_counter.count_video", return_value=pushups):
            result = best_effort_count(Path("video.mp4"), "offline", Path("cache"))
        self.assertEqual(result, dict(pushups, exercise="pushup"))

    def test_confirmed_pushups_win_over_optical_squat_fallback(self):
        self.classify.return_value = {
            "status": "estimated",
            "exercise": "squat",
            "estimate": 26,
            "motion_fallback": True,
        }
        pushups = {"status": "counted", "count": 26}
        with patch("pushup_counter.count_video", return_value=pushups):
            result = best_effort_count(Path("video.mp4"), "offline", Path("cache"))
        self.assertEqual(result, dict(pushups, exercise="pushup"))

    def test_confirmed_pushups_win_over_overlapping_squat_candidates(self):
        pushups = {"status": "counted", "count": 3, "end_times_s": [2, 4, 6]}
        overlapping = {
            "status": "unresolved",
            "reason": "mixed_exercises",
            "candidate_squat_intervals_s": [(0.5, 2), (3, 5)],
        }
        self.classify.return_value = overlapping
        with patch("pushup_counter.count_video", return_value=pushups):
            result = best_effort_count(Path("video.mp4"), "offline", Path("cache"))
        self.assertEqual(result, dict(pushups, exercise="pushup"))

    def test_mixed_exercise_stays_unresolved(self):
        result = {
            "status": "unresolved",
            "reason": "mixed_exercises",
            "candidate_squat_intervals_s": [(0, 1), (2, 3)],
        }
        self.classify.return_value = result
        pushups = {"status": "counted", "count": 4, "end_times_s": [5, 6, 7, 8]}
        with patch("pushup_counter.count_video", return_value=pushups):
            self.assertEqual(
                best_effort_count(Path("video.mp4"), "offline", Path("cache")), result
            )

    def run_readings(self, readings, backend="api"):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            with (
                patch("pushup_counter.count_video", side_effect=readings) as count,
                patch("bot.analysis.subprocess.run") as sample,
            ):
                result = best_effort_count(root / "video.mp4", backend, root)
        return (
            result,
            [c.kwargs["backend"] for c in count.call_args_list],
            sample.call_count,
        )

    def test_sustained_overlapping_pushups_use_normal_review_and_sampling(self):
        ends = list(range(2, 31))
        local = {
            "status": "estimated",
            "estimate": len(ends),
            "end_times_s": ends,
            "evidence": {
                "pose": {"end_times_s": [end + 0.125 for end in ends] + [31]},
                "motion": {"end_times_s": ends},
            },
        }
        self.classify.return_value = {
            "status": "unresolved",
            "reason": "mixed_exercises",
            "candidate_squat_intervals_s": [(3.5, 29.5)],
        }
        reviewed = {"status": "counted", "count": len(ends)}
        self.assertEqual(
            self.run_readings([local, reviewed]),
            (dict(reviewed, exercise="pushup"), ["offline", "api"], 0),
        )
        result, backends, samples = self.run_readings([local] * 3, "offline")
        self.assertEqual((backends, samples), (["offline"] * 3, 2))
        self.assertEqual(
            (result["status"], result["exercise"], result["estimate"]),
            ("estimated", "pushup", len(ends)),
        )

    def test_estimated_pushups_preserve_separate_or_sparse_squat_signals(self):
        local = {
            "status": "estimated",
            "estimate": 7,
            "end_times_s": [2, 3, 4, 5, 6, 12, 14],
            "evidence": {
                "pose": {"end_times_s": [2, 3, 4, 5, 6, 12, 13]},
                "motion": {"end_times_s": [2, 3, 4, 5, 6, 12, 14]},
            },
        }
        for intervals in ([(9, 15)], [(1, 7), (15, 17)], []):
            with self.subTest(intervals=intervals):
                mixed = {
                    "status": "unresolved",
                    "reason": "mixed_exercises",
                    "candidate_squat_intervals_s": intervals,
                }
                self.classify.return_value = mixed
                self.assertEqual(self.run_readings([local]), (mixed, ["offline"], 0))

    def test_api_only_on_disagreement(self):
        counted = {"status": "counted", "count": 44}
        estimated = {"status": "estimated", "estimate": 42}
        self.assertEqual(
            self.run_readings([counted]),
            (dict(counted, exercise="pushup"), ["offline"], 0),
        )
        self.assertEqual(
            self.run_readings([estimated, counted]),
            (dict(counted, exercise="pushup"), ["offline", "api"], 0),
        )
        self.assertEqual(
            self.run_readings([estimated, estimated]),
            (dict(estimated, exercise="pushup"), ["offline", "api"], 0),
        )

    def test_engine_frame_review_uses_one_flex_response_for_one_cycle(self):
        from pushup_counter.vision_judge import Sheet, judge_video

        value = {
            "verdict": "counted",
            "confidence": "high",
            "reason": "Measured return",
            "exercise_variant": "standard",
            "variant_confidence": "high",
            "variant_evidence": "Visible supports",
            "cycles": [{"top_before": 0, "bottom": 3, "top_after": 6}],
        }
        response = {
            "status": "completed",
            "service_tier": "flex",
            "usage": {"input_tokens": 20, "output_tokens": 5},
            "output": [
                {
                    "type": "message",
                    "content": [{"type": "output_text", "text": json.dumps(value)}],
                }
            ],
        }
        with (
            patch.dict(os.environ, {"PUSHUP_REVIEW_SERVICE_TIER": "flex"}),
            patch(
                "pushup_counter.vision_judge._sheets",
                return_value=(s for s in [Sheet(0, 9, b"synthetic")]),
            ),
            patch(
                "pushup_counter.review_tier._post",
                return_value=(200, json.dumps(response).encode()),
            ) as post,
        ):
            report = judge_video(
                Path("synthetic"), model="gpt-6.1-terra", api_key="fixture"
            )
        self.assertEqual(
            (report["status"], report["count"], report["end_times_s"]),
            ("counted", 1, [1.0]),
        )
        self.assertEqual(report["usage"], response["usage"])
        post.assert_called_once()
        self.assertEqual(json.loads(post.call_args.args[0])["service_tier"], "flex")

    def test_paid_review_uses_configured_or_default_model(self):
        path = Path("video.mp4")
        cache = Path("cache")
        local = {"status": "estimated", "estimate": 42}
        reviewed = {"status": "counted", "count": 44}
        for setting, expected_model in (
            ({}, "gpt-6.1-terra"),
            ({"OPENAI_VISION_MODEL": "  "}, "gpt-6.1-terra"),
            ({"OPENAI_VISION_MODEL": "custom-review-model"}, "custom-review-model"),
        ):
            with (
                self.subTest(setting=setting),
                patch.dict(os.environ, setting, clear=True),
                patch(
                    "pushup_counter.count_video", side_effect=[local, reviewed]
                ) as count,
            ):
                self.assertEqual(
                    best_effort_count(path, "api", cache),
                    dict(reviewed, exercise="pushup"),
                )
                self.assertEqual(
                    count.call_args_list,
                    [
                        call(path, backend="offline", cache_dir=cache),
                        call(
                            path, backend="api", model=expected_model, cache_dir=cache
                        ),
                    ],
                )

    def test_offline_sampling_ignores_review_model(self):
        local = {"status": "estimated", "estimate": 42}
        with (
            tempfile.TemporaryDirectory() as work,
            patch.dict(os.environ, {"OPENAI_VISION_MODEL": "custom-review-model"}),
            patch("pushup_counter.count_video", return_value=local) as count,
            patch("bot.analysis.subprocess.run"),
        ):
            cache = Path(work)
            path = cache / "video.mp4"
            self.assertEqual(best_effort_count(path, "offline", cache)["estimate"], 42)
            self.assertEqual(
                count.call_args_list,
                [
                    call(path, backend="offline", cache_dir=cache),
                    call(cache / "sample-11.mkv", backend="offline", cache_dir=cache),
                    call(cache / "sample-13.mkv", backend="offline", cache_dir=cache),
                ],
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


class SquatCyclesTest(unittest.TestCase):
    top = LegPose(170, 175, 0.39, 0.40, (0.50, 0.90), True)
    transition = LegPose(135, 142, 0.35, 0.41, (0.50, 0.90), True)
    bottom = LegPose(92, 170, 0.23, 0.40, (0.50, 0.90), True)
    cycle = (top, transition, bottom, transition, top)

    def test_counts_frontal_depth_and_deduplicates_leg_tracks(self):
        poses = [(leg, leg) for leg in self.cycle * 2]
        self.assertEqual(squat_events(poses, 8), [0.5, 1.125])

    def test_confidence_requires_two_synchronized_tracks_and_visible_coverage(self):
        full = [(leg, leg) for leg in self.cycle * 2]
        occluded = [(leg, None) for leg in self.cycle * 2]
        gap = full[:5] + [(None, None)] + full[5:]
        for poses, expected in ((full, True), (occluded, False), (gap, False)):
            with self.subTest(expected=expected):
                self.assertEqual(len(squat_events(poses, 8)), 2)
                self.assertEqual(
                    _bilateral_agreement(poses, _cycle_tracks(poses, 8), 8), expected
                )

    def test_heavy_gate_requires_both_legs_for_a_majority_of_matching_bottoms(self):
        from bot.squats import SquatCycle, _bilateral_majority

        cycles = [SquatCycle(i, i + 4, i + 8) for i in (0, 10, 20, 30)]
        self.assertTrue(_bilateral_majority(cycles, (cycles, cycles[:3]), 8))
        self.assertFalse(_bilateral_majority(cycles, (cycles, cycles[:2]), 8))
        later = [SquatCycle(c.start + 5, c.bottom + 5, c.end + 5) for c in cycles]
        self.assertFalse(_bilateral_majority(cycles, (cycles, later), 8))

    def test_step_returns_must_explain_each_provisional_squat(self):
        from bot.squats import SquatCycle, _returns_from_repeated_steps

        top, low = self.top, self.bottom
        wide = replace(low, foot=(0.80, 0.90))
        side_step = [(top, top), (low, wide), (low, wide), (low, wide), (top, top)]
        observed = SquatCycle(0, 2, 4)
        self.assertTrue(_returns_from_repeated_steps(side_step * 2, [observed], 8))
        self.assertFalse(_returns_from_repeated_steps(side_step, [observed], 8))
        squat = [(top, top), (low, low), (low, low), (low, low), (top, top)]
        self.assertFalse(
            _returns_from_repeated_steps(
                side_step * 2 + squat, [observed, SquatCycle(10, 12, 14)], 8
            )
        )
        self.assertFalse(_returns_from_repeated_steps(squat * 2, [observed], 8))
        airborne = replace(top, foot=(0.50, 0.70))
        jump = [(top, top), (low, low), (low, low), (low, low), (airborne, airborne)]
        self.assertFalse(_returns_from_repeated_steps(jump * 2, [observed], 8))

    def test_occluded_standing_leg_bounds_stride_evidence(self):
        from bot.squats import SquatCycle, _returns_from_repeated_steps

        top, low = self.top, self.bottom
        wide = replace(low, foot=(0.80, 0.90))
        cycles = [SquatCycle(1, 2, 5), SquatCycle(8, 9, 12)]
        for during, expected in ((low, False), (wide, True)):
            # The split before the upright frame belongs to an earlier movement.
            phase = [
                (low, wide),
                (top, None),
                (low, None),
                (low, during),
                (low, during),
                (top, top),
                (top, top),
            ]
            for side in (0, 1):
                with self.subTest(in_cycle_stride=expected, side=side):
                    legs = [pair[::-1] if side else pair for pair in phase * 2]
                    self.assertEqual(
                        _returns_from_repeated_steps(legs, cycles, 8), expected
                    )

    def test_visible_stride_must_belong_to_the_proposed_cycle(self):
        from bot.squats import SquatCycle, _returns_from_repeated_steps

        top, low = self.top, self.bottom
        wide = replace(low, foot=(0.80, 0.90))
        phase = [(top, top), (low, wide), (low, wide), (low, low), (top, top)]
        legs = phase * 2
        first = SquatCycle(0, 2, 4)
        # A cycle reported by the opposite leg can start after this leg's split.
        for start, expected in ((5, True), (7, False)):
            with self.subTest(start=start):
                self.assertEqual(
                    _returns_from_repeated_steps(
                        legs, [first, SquatCycle(start, 8, 9)], 8
                    ),
                    expected,
                )

    def test_split_stance_needs_repeated_visible_foot_separation(self):
        from bot.squats import SquatCycle, _closes_split_stance

        cycle = SquatCycle(0, 3, 6)
        wide = replace(self.bottom, foot=(0.76, 0.90))
        top = (self.top, self.top)
        split = (self.bottom, wide)
        self.assertTrue(
            _closes_split_stance([top] * 2 + [split] * 3 + [top] * 4, cycle)
        )
        self.assertFalse(_closes_split_stance([top] * 3 + [split] + [top] * 5, cycle))
        self.assertFalse(_closes_split_stance([split] * 9, cycle))
        self.assertFalse(_closes_split_stance([(None, wide)] * 9, cycle))

    def test_shifted_bottom_in_same_descent_is_one_squat(self):
        from bot.squats import SquatCycle, _merge_cycles

        first = SquatCycle(0, 5, 10)
        long = SquatCycle(15, 23, 28)
        shifted = SquatCycle(16, 18, 27)
        following = SquatCycle(28, 33, 38)
        self.assertEqual(
            _merge_cycles([first, long], [shifted, following], 8),
            [first, shifted, following],
        )

    def test_optical_squat_confirmation_requires_all_phases(self):
        from bot.squats import SquatCycle, _pose_motion_agreement

        cycles = [SquatCycle(0, 4, 8), SquatCycle(9, 13, 17)]
        events = [
            {"start_s": c.start / 8, "bottom_s": c.bottom / 8, "end_s": c.end / 8}
            for c in cycles
        ]
        good = {
            "counts_by_spatial_mask": [2, 2, 2],
            "events": events,
            "reasons": ["motion_concentrated_at_edge_or_small_region"],
        }
        for motion, expected in (
            (good, True),
            (dict(good, events=[events[0], dict(events[1], end_s=3)]), False),
            (dict(good, counts_by_spatial_mask=[2, 1, 2]), False),
            (dict(good, visibility_probe={"featureless_intervals_s": [[1, 2]]}), False),
            (dict(good, reasons=["substantial_camera_motion"]), False),
        ):
            with (
                self.subTest(motion=motion),
                patch("pushup_counter.motion.propose_motion", return_value=motion),
            ):
                self.assertEqual(
                    _pose_motion_agreement(Path("clip"), cycles, 8), expected
                )

    def test_crop_motion_requires_two_new_anatomical_tracks(self):
        from bot.squats import SquatCycle, _pose_motion_agreement

        cycles = [SquatCycle(0, 4, 8), SquatCycle(9, 13, 17)]
        flow = {
            "counts_by_spatial_mask": [2, 2, 2],
            "confidence": "high",
            "events": [
                {"start_s": c.start / 8, "bottom_s": c.bottom / 8, "end_s": c.end / 8}
                for c in cycles
            ],
        }
        for tracks, expected in (((cycles, []), False), ((cycles, cycles), True)):
            with (
                self.subTest(expected=expected),
                patch("pushup_counter.motion.propose_motion", return_value=flow),
                patch("pushup_counter.count_pushups._observe", return_value=[]),
                patch("bot.squats._cycle_tracks", return_value=tracks),
            ):
                self.assertEqual(
                    _pose_motion_agreement(Path("clip"), cycles, 8, "heavy.task"),
                    expected,
                )

    def test_missing_heavy_model_cannot_confirm_a_crop(self):
        from bot.squats import SquatCycle, _pose_motion_agreement

        cycles = [SquatCycle(0, 4, 8), SquatCycle(10, 14, 18)]
        motion = {
            "counts_by_spatial_mask": [2, 2, 2],
            "confidence": "high",
            "events": [{"bottom_s": 0.5}, {"bottom_s": 1.75}],
        }
        with (
            patch("pushup_counter.motion.propose_motion", return_value=motion),
            patch("pushup_counter.count_pushups._observe", side_effect=OSError),
            self.assertLogs(level="WARNING"),
        ):
            self.assertFalse(
                _pose_motion_agreement(Path("clip"), cycles, 8, "missing.task")
            )

    def test_accepts_occluded_far_leg_when_near_leg_is_visible(self):
        poses = [(leg, None) for leg in self.cycle]
        self.assertEqual(squat_events(poses, 8), [0.5])

    def test_rejects_lunge_with_stepping_opposite_foot(self):
        poses = [
            (leg, leg if leg is self.top else replace(leg, foot=(0.25, 0.90)))
            for leg in self.cycle
        ]
        self.assertEqual(squat_events(poses, 8), [])

    def test_isolated_ankle_jump_does_not_hide_a_complete_cycle(self):
        poses = [
            (replace(leg, foot=(0.25, 0.90)) if leg is self.bottom else leg, None)
            for leg in self.cycle
        ]
        self.assertEqual(squat_events(poses, 8), [0.5])

    def test_verifies_the_return_to_standing_after_a_mistracked_frame(self):
        unreliable_stand = replace(self.top, height=0.30, leg_length=0.36)
        poses = [(leg, None) for leg in (*self.cycle[:-1], unreliable_stand, self.top)]
        self.assertEqual(squat_events(poses, 8), [0.625])

    def test_rejects_partial_and_missing_cycles(self):
        for poses in (
            self.cycle[:-1],
            self.cycle[1:],
            [self.top, self.bottom, *([None] * 4), self.top],
            [self.top, self.transition, self.transition, self.transition, self.top],
        ):
            with self.subTest(poses=poses):
                self.assertEqual(squat_events([(leg, leg) for leg in poses], 8), [])


class CroppedMotionTest(unittest.TestCase):
    def test_motion_requires_complete_travel_in_both_directions(self):
        from bot.squats import _motion_cycles

        descent = [0.01] * 5
        ascent = [-0.01] * 5
        self.assertEqual(len(_motion_cycles(descent + ascent + descent, 8)), 1)
        self.assertEqual(_motion_cycles(descent + ascent[:1], 8), [])
        self.assertEqual(_motion_cycles([0.001, -0.001] * 30, 8), [])

    def test_short_wrong_direction_frame_does_not_split_a_cycle(self):
        from bot.squats import _motion_cycles

        signal = [0.01] * 4 + [-0.009] + [0.03] + [-0.01] * 5 + [0.01] * 4
        self.assertEqual(len(_motion_cycles(signal, 8)), 1)

    def test_each_local_crop_cycle_requires_anatomical_evidence(self):
        from bot.squats import _cropped_cycles, _motion_cycles

        signal = ([0.01] * 5 + [-0.01] * 5) * 4 + [0.01] * 5
        with patch(
            "bot.squats.cropped_motion_candidates",
            return_value=_motion_cycles(signal, 8),
        ):
            self.assertEqual(_cropped_cycles(None, [], 8), [])
        with patch(
            "bot.squats.cropped_motion_candidates",
            return_value=_motion_cycles(signal, 8),
        ):
            self.assertEqual(len(_cropped_cycles(None, [4, 14, 24, 34], 8)), 4)


class CropReviewIntegrationTest(unittest.TestCase):
    def test_api_classifies_exercise_but_uses_measured_cycles_for_count(self):
        from bot.squats import SquatCycle

        cycles = [SquatCycle(i * 12, i * 12 + 5, i * 12 + 10) for i in range(4)]
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "test"}),
            patch("bot.analysis.classify_squats", return_value=None),
            patch("pushup_counter.count_video", return_value={"status": "unresolved"}),
            patch("bot.analysis.cropped_motion_candidates", return_value=cycles),
            patch(
                "bot.analysis.classify_crop_activity", return_value="squat"
            ) as review,
        ):
            result = best_effort_count(Path("video.mp4"), "api", Path("cache"))
        self.assertEqual((result["exercise"], result["estimate"]), ("squat", 4))
        review.assert_called_once()

    def test_crop_review_cannot_override_independent_confirmed_pushups(self):
        from bot.squats import SquatCycle

        fallback = {
            "status": "estimated",
            "exercise": "squat",
            "estimate": 26,
            "motion_fallback": True,
        }
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "test"}),
            patch("bot.analysis.classify_squats", return_value=fallback),
            patch(
                "pushup_counter.count_video",
                return_value={"status": "counted", "count": 26},
            ),
            patch(
                "bot.analysis.cropped_motion_candidates",
                return_value=[SquatCycle(0, 4, 8)] * 4,
            ),
            patch(
                "bot.analysis.classify_crop_activity", return_value="squat"
            ) as review,
        ):
            result = best_effort_count(Path("video.mp4"), "api", Path("cache"))
        self.assertEqual((result["exercise"], result["count"]), ("pushup", 26))
        review.assert_not_called()


class MixedCropCoverageTest(unittest.TestCase):
    def test_sparse_arm_density_uses_whole_motion_set_not_strict_pose_fragment(self):
        mixed = {
            "status": "unresolved",
            "reason": "mixed_exercises",
            "arm_rep_count": 2,
            "candidate_squat_intervals_s": [(0, 1)],
            "motion_candidate_frames": [
                (i * 12, i * 12 + 5, i * 12 + 10) for i in range(20)
            ],
        }
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "test"}),
            patch("bot.analysis.classify_squats", return_value=mixed),
            patch("pushup_counter.count_video", return_value={"status": "unresolved"}),
            patch("bot.analysis.classify_crop_activity", return_value="squat"),
            patch("bot.analysis.cropped_motion_candidates") as decode,
        ):
            result = best_effort_count(Path("video.mp4"), "api", Path("cache"))
        self.assertEqual((result["exercise"], result["estimate"]), ("squat", 20))
        decode.assert_not_called()

    def test_independent_estimated_pushups_keep_the_existing_review_path(self):
        mixed = {
            "status": "unresolved",
            "reason": "mixed_exercises",
            "arm_rep_count": 1,
            "candidate_squat_intervals_s": [(0, 30)],
            "motion_candidate_frames": [
                (i * 12, i * 12 + 5, i * 12 + 10) for i in range(20)
            ],
        }
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "test"}),
            patch("bot.analysis.classify_squats", return_value=mixed),
            patch("bot.analysis._overlapping_pushup_estimate", return_value=True),
            patch(
                "pushup_counter.count_video",
                side_effect=[
                    {"status": "estimated", "estimate": 35},
                    {"status": "counted", "count": 35},
                ],
            ),
            patch("bot.analysis.classify_crop_activity") as review,
        ):
            result = best_effort_count(Path("video.mp4"), "api", Path("cache"))
        self.assertEqual((result["exercise"], result["count"]), ("pushup", 35))
        review.assert_not_called()
