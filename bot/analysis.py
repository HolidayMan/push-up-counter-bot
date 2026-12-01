"""Resolve a recording using local agreement, optional visual review and local estimates."""

import logging
import os
import subprocess
from collections import Counter

DEFAULT_VISION_MODEL = "gpt-6.1-terra"


def best_effort_count(path, backend, cache):
    from pushup_counter import count_video

    local = count_video(path, backend="offline", cache_dir=cache)
    if local["status"] == "counted":
        return local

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
                return reviewed
            fallback = reviewed

    if local["status"] == "error" and not local.get("evidence"):
        return fallback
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
        return fallback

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
        best, status="estimated", count=None, estimate=chosen, sample_counts=counts
    )
