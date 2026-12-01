"""Resolve a recording using local agreement, optional visual review and local estimates."""

import logging
import os
import subprocess
from collections import Counter

from bot.squats import classify_squats

DEFAULT_VISION_MODEL = "gpt-6.1-terra"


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

    # A single squat-like movement can be a setup for a push-up set.
    # Require the established push-up engine's confirmed count to override it.
    if (
        squat is not None
        and squat.get("estimate", squat.get("candidate_squat_count")) != 1
    ):
        return squat
    local = count_video(path, backend="offline", cache_dir=cache)
    if local["status"] == "counted" and (squat is None or local["count"] >= 2):
        return pushup_result(local)
    if squat is not None:
        return squat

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
