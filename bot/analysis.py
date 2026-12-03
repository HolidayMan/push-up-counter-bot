"""Resolve a recording using local agreement, optional visual review and local estimates."""

import logging
import os
import subprocess
from collections import Counter

from bot.crop_review import classify_crop_activity
from bot.squats import SquatCycle, classify_squats, cropped_motion_candidates

DEFAULT_VISION_MODEL = "gpt-6.1-terra"


def _overlapping_pushup_estimate(local, intervals):
    from pushup_counter.votes import event_match

    evidence = local.get("evidence", {})
    pose_ends = evidence.get("pose", {}).get("end_times_s", [])
    motion_ends = evidence.get("motion", {}).get("end_times_s", [])
    for start, stop in intervals:
        pose = {"end_times_s": [end for end in pose_ends if start < end <= stop]}
        motion = {"end_times_s": [end for end in motion_ends if start < end <= stop]}
        # Two complete inter-rep periods corroborate a sequence inside the
        # alleged single squat cycle. A stray return or two can be incidental.
        if event_match(pose, motion)["matched"] < 3:
            return False
    return bool(intervals)


def _recover_offline_pushups(path, original):
    from pushup_counter.count_pushups import count
    from pushup_counter.votes import conclusion, eligible

    model = os.getenv("PUSHUP_HEAVY_POSE_MODEL")
    evidence = original["evidence"]
    motion = evidence["motion"]
    if not model or not eligible(motion) or motion["count"] <= 0:
        return original
    try:
        pose = count(path, model)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        logging.warning("Heavy pose analysis unavailable: %s", type(exc).__name__)
        return original

    # Heavy replaces the pose vote. Both pose detectors measure the same anatomy.
    combined = dict(evidence, pose=pose)
    decision = conclusion(combined)
    if decision["status"] != "counted" or decision["count"] <= 0:
        return original
    return {
        **original,
        **decision,
        "evidence": combined,
        "exercise": "pushup",
        "pose_model_variant": "heavy",
    }


def best_effort_count(path, backend, cache):
    from pushup_counter import count_video

    def pushup_result(result):
        if result["status"] in {"counted", "estimated"}:
            return dict(result, exercise="pushup")
        return result

    try:
        squat = classify_squats(path)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        logging.warning("Squat pose analysis unavailable: %s", type(exc).__name__)
        squat = None

    if squat is not None and squat["status"] == "counted":
        return squat
    if (
        squat is not None
        and squat["status"] == "estimated"
        and squat["estimate"] > 1
        and not squat.get("motion_fallback")
    ):
        return squat
    local = count_video(path, backend="offline", cache_dir=cache)
    if (
        backend == "api"
        and os.getenv("OPENAI_API_KEY", "").strip()
        and (
            squat is None
            or squat.get("status") == "estimated"
            or squat.get("reason") == "partial_squat_coverage"
            or squat.get("arm_rep_count", float("inf"))
            <= max(
                len(squat.get("motion_candidate_frames", [])),
                len(squat.get("candidate_squat_intervals_s", [])),
            )
            * 0.25
        )
        and local["status"] != "counted"
        and not (
            squat is not None
            and squat.get("reason") == "mixed_exercises"
            and local["status"] == "estimated"
            and _overlapping_pushup_estimate(
                local, squat.get("candidate_squat_intervals_s", [])
            )
        )
    ):
        try:
            retained = (squat or {}).get("motion_candidate_frames", [])
            candidates = (
                [SquatCycle(*cycle) for cycle in retained]
                if retained
                else cropped_motion_candidates(path)
            )
            activity = classify_crop_activity(path, candidates) if candidates else None
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
            logging.warning(
                "Cropped activity review unavailable: %s", type(exc).__name__
            )
        else:
            if activity == "squat":
                return {
                    "status": "estimated",
                    "exercise": activity,
                    "count": None,
                    "estimate": len(candidates),
                    "bottom_times_s": [
                        round(cycle.bottom / 8, 3) for cycle in candidates
                    ],
                    "classification_source": "crop_visual_review",
                }
    if squat is not None:
        intervals = squat.get("candidate_squat_intervals_s", [])
        if local["status"] == "counted" and local["count"] >= 2:
            if squat["status"] == "estimated":
                # A single squat-like movement can be setup for a push-up set.
                return pushup_result(local)

            ends = local.get("end_times_s", [])
            if intervals and all(
                any(start < end <= stop for end in ends) for start, stop in intervals
            ):
                # A rotating push-up can resemble a squat from one angle.
                # Independent confirmation in the same interval resolves it.
                return pushup_result(local)
        if not (
            squat.get("reason") == "mixed_exercises"
            and local["status"] == "estimated"
            and _overlapping_pushup_estimate(local, intervals)
        ):
            return squat
    if local["status"] == "counted":
        return pushup_result(local)

    fallback = local
    if backend == "api":
        model = os.getenv("OPENAI_VISION_MODEL", "").strip() or DEFAULT_VISION_MODEL
        try:
            reviewed = count_video(path, backend="api", model=model, cache_dir=cache)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
            logging.warning("Visual review unavailable: %s", type(exc).__name__)
        else:
            if (
                reviewed.get("evidence", {}).get("timeline", {}).get("activity")
                == "other"
                or reviewed.get("visibility", {}).get("activity_context")
                == "other_visible_activity"
            ):
                return reviewed
            if reviewed["status"] == "counted" or (
                reviewed["status"] == "estimated"
                and not reviewed.get("technical_errors")
            ):
                return pushup_result(reviewed)
            fallback = reviewed

    if local["status"] == "error" and not local.get("evidence"):
        return pushup_result(fallback)
    readings = [local] if local["status"] == "estimated" else []
    if not readings and fallback["status"] == "estimated":
        readings.append(fallback)
    for fps in (11, 13):
        sample = path.with_name(f"sample-{fps}.mkv")
        try:
            subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-y",
                    "-i",
                    str(path),
                    "-map",
                    "0:v:0",
                    "-an",
                    "-vf",
                    f"fps={fps},scale=384:384:force_original_aspect_ratio=decrease",
                    "-threads",
                    "1",
                    "-c:v",
                    "ffv1",
                    str(sample),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=90,
            )
            reading = count_video(sample, backend="offline", cache_dir=cache)
            if reading["status"] in {"counted", "estimated"}:
                readings.append(reading)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
            logging.warning(
                "Alternate sampling pass unavailable: %s", type(exc).__name__
            )
        finally:
            sample.unlink(missing_ok=True)

    if not readings:
        if fallback.get("technical_errors"):
            return {"status": "error", "reason": "engine_dependency_or_provider_error"}
        if backend == "offline" and fallback.get("method") == "insufficient_evidence":
            return _recover_offline_pushups(path, fallback)
        return pushup_result(fallback)

    def number(reading):
        return (
            reading["count"] if reading["status"] == "counted" else reading["estimate"]
        )

    counts = [number(reading) for reading in readings]
    # Prefer the most frequent result. Break ties by distance to the other
    # readings, then prefer the original sampling when equally representative.
    frequency = Counter(counts)
    chosen = min(counts, key=lambda n: (-frequency[n], sum(abs(n - v) for v in counts)))
    best = next(reading for reading in readings if number(reading) == chosen)
    return dict(
        best,
        status="estimated",
        exercise="pushup",
        count=None,
        estimate=chosen,
        sample_counts=counts,
    )
