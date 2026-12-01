"""Recognize complete squat cycles using the pinned engine's pose stream."""

import logging
import math
import subprocess
from dataclasses import dataclass, replace
from statistics import median


# MediaPipe z uses the same scale as x. The frame decoder pads to a square,
# keeping image x/y distances on the same scale as well.
def _knee_angle(hip, knee, ankle, depth):
    dimensions = ("x", "y", "z") if depth else ("x", "y")
    thigh = tuple(getattr(hip, dim) - getattr(knee, dim) for dim in dimensions)
    shin = tuple(getattr(ankle, dim) - getattr(knee, dim) for dim in dimensions)
    scale = math.hypot(*thigh) * math.hypot(*shin)
    if scale < 0.0004:
        return None
    cosine = sum(a * b for a, b in zip(thigh, shin, strict=True)) / scale
    return math.degrees(math.acos(max(-1, min(1, cosine))))


@dataclass(frozen=True)
class LegPose:
    angle: float
    projected_angle: float
    height: float
    leg_length: float
    foot: tuple[float, float]
    upright: bool
    smoothed_foot: tuple[float, float] | None = None

    @property
    def standing(self):
        return (
            self.upright
            and self.projected_angle >= 148
            and self.height >= self.leg_length * 0.8
        )

    @property
    def bent(self):
        # The inferred depth is useful when the legs point into the camera.
        # A bend in either angle still needs independent vertical hip travel.
        return min(self.angle, self.projected_angle) <= 120


def _leg_pose(landmarks, side):
    shoulder, hip, knee, ankle = (landmarks[i + side] for i in (11, 23, 25, 27))
    if any(
        min(point.visibility, point.presence) < 0.50
        or not (0 <= point.x <= 1 and 0 <= point.y <= 1)
        for point in (shoulder, hip, knee, ankle)
    ):
        return None

    angle = _knee_angle(hip, knee, ankle, depth=True)
    projected_angle = _knee_angle(hip, knee, ankle, depth=False)
    if angle is None or projected_angle is None:
        return None
    leg_length = sum(
        math.hypot(a.x - b.x, a.y - b.y) for a, b in ((hip, knee), (knee, ankle))
    )
    if leg_length < 0.10:
        return None
    upright = hip.y - shoulder.y >= max(
        leg_length * 0.25, abs(hip.x - shoulder.x) * 0.80
    )
    return LegPose(
        angle, projected_angle, ankle.y - hip.y, leg_length, (ankle.x, ankle.y), upright
    )


def _stable_foot(top, later):
    return (
        min(
            math.dist(top.foot, later.foot),
            math.dist(top.smoothed_foot or top.foot, later.smoothed_foot or later.foot),
        )
        <= top.leg_length * 0.22
    )


def _squat_bottom(top, bottom):
    return (
        bottom.bent
        and max(top.angle - bottom.angle, top.projected_angle - bottom.projected_angle)
        >= 25
        and top.height - bottom.height >= top.leg_length * 0.22
        and _stable_foot(top, bottom)
    )


@dataclass(frozen=True)
class SquatCycle:
    start: int
    bottom: int
    end: int


def _squat_cycles(poses, side, fps):
    top = bottom = last_seen = first_standing = None
    events = []
    for frame, legs in enumerate(poses):
        leg = legs[side]
        if leg is None:
            continue
        if (
            last_seen is not None
            and frame - last_seen > fps * 0.5
            or first_standing is not None
            and frame - first_standing > fps * 0.375
        ):
            top = bottom = first_standing = None
        last_seen = frame
        if leg.standing:
            if bottom is not None and frame - top >= fps * 0.5:
                start = poses[top][side]
                deepest = poses[bottom][side]
                other_start = poses[top][1 - side]
                other_bottom = poses[bottom][1 - side]
                other_end = legs[1 - side]
                # When the other leg is visible, it should descend too. This
                # rejects single-leg motions and alternating foot placement.
                other_leg_conflicts = (
                    other_start is not None
                    and other_bottom is not None
                    and (
                        other_start.height - other_bottom.height
                        < other_start.leg_length * 0.12
                        or not _stable_foot(other_start, other_bottom)
                        or (
                            other_end is not None
                            and not _stable_foot(other_start, other_end)
                        )
                    )
                )
                if not other_leg_conflicts:
                    if (
                        _stable_foot(start, leg)
                        and leg.height - deepest.height >= start.leg_length * 0.20
                    ):
                        events.append(SquatCycle(top, bottom, frame))
                    else:
                        # Initial extension can briefly mistrack the foot.
                        # Preserve the measured bottom while the return to
                        # standing is verified in neighboring frames.
                        if first_standing is None:
                            first_standing = frame
                        continue
            # A clipped or mistracked ankle can produce a straight knee
            # while the hip is already descending. Keep the recent upright
            # reference across such short dips.
            if (
                top is None
                or bottom is not None
                or frame - top > fps * 0.375
                or leg.height >= poses[top][side].height * 0.90
            ):
                top = frame
                bottom = first_standing = None
        elif (
            first_standing is None
            and top is not None
            and _squat_bottom(poses[top][side], leg)
        ):
            if bottom is None or leg.height < poses[bottom][side].height:
                bottom = frame
    return events


def _merge_cycles(primary, secondary, fps):
    """Match cycles around the deepest phase, which is clearer than return to standing."""
    seen = list(primary)
    for candidate in secondary:
        closest = min(seen, key=lambda cycle: abs(cycle.bottom - candidate.bottom))
        if abs(closest.bottom - candidate.bottom) <= fps * 0.6:
            # One track may only find the return to standing after the next
            # repetition. Use the tighter observed interval when available.
            if candidate.end - candidate.start < closest.end - closest.start:
                seen[seen.index(closest)] = candidate
        else:
            seen.append(candidate)
    return sorted(seen, key=lambda cycle: cycle.bottom)


def _smooth_feet(poses):
    """Suppress isolated ankle jumps while preserving sustained foot motion."""
    smoothed = list(poses)
    for frame in range(1, len(poses) - 1):
        pair = list(poses[frame])
        for side, leg in enumerate(pair):
            previous = poses[frame - 1][side]
            following = poses[frame + 1][side]
            if previous is not None and leg is not None and following is not None:
                foot = tuple(
                    median(axis)
                    for axis in zip(
                        previous.foot, leg.foot, following.foot, strict=True
                    )
                )
                pair[side] = replace(leg, smoothed_foot=foot)
        smoothed[frame] = tuple(pair)
    return smoothed


def _cycles(poses, fps):
    poses = _smooth_feet(poses)
    left, right = (_squat_cycles(poses, side, fps) for side in (0, 1))
    primary, secondary = sorted((left, right), key=len, reverse=True)
    return _merge_cycles(primary, secondary, fps)


def squat_events(poses, fps):
    return [round(cycle.end / fps, 3) for cycle in _cycles(poses, fps)]


def _inset_pose_frames(path, model):
    import cv2
    import mediapipe as mp
    import numpy as np
    from mediapipe.tasks.python import vision
    from pushup_counter.count_pushups import SIZE, frames

    # Individual frames can recover upright joints lost by the video tracker
    # near a circular mask or a tight crop. The margin gives the pose detector
    # room to propose a bounding box that extends beyond the source image.
    margin = SIZE // 16
    inner_size = SIZE - 2 * margin
    options = vision.PoseLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=str(model)),
        min_pose_detection_confidence=0.36,
        min_pose_presence_confidence=0.33,
    )
    with vision.PoseLandmarker.create_from_options(options) as detector:
        for data in frames(path):
            rgb = np.frombuffer(data, np.uint8).reshape((SIZE, SIZE, 3))
            resized = cv2.resize(rgb, (inner_size, inner_size))
            padded = cv2.copyMakeBorder(
                resized, margin, margin, margin, margin, cv2.BORDER_CONSTANT
            )
            image = mp.Image(image_format=mp.ImageFormat.SRGB, data=padded)
            yield detector.detect(image).pose_landmarks


def classify_squats(path):
    import numpy as np
    from pushup_counter.count_pushups import (
        DEFAULT_MODEL,
        FPS,
        ArmTrack,
        _observe,
        elbow_signal,
    )

    gamma_lut = np.rint(255 * (np.arange(256) / 255) ** 0.42).astype(np.uint8)
    legs = []
    arms = [ArmTrack(), ArmTrack()]
    for frame, (_, poses, _) in enumerate(_observe(path, DEFAULT_MODEL, gamma_lut)):
        if not poses:
            legs.append((None, None))
            continue
        points = poses[0]
        legs.append(tuple(_leg_pose(points, side) for side in (0, 1)))
        for side, arm in enumerate(arms):
            arm.update(frame / FPS, elbow_signal(points, side))

    cycles = _cycles(legs, FPS)
    if not cycles:
        return None
    if any(arm.reps for arm in arms):
        return {
            "status": "unresolved",
            "reason": "mixed_exercises",
            "candidate_squat_intervals_s": [
                (cycle.start / FPS, cycle.end / FPS) for cycle in cycles
            ],
        }
    if len(cycles) >= 2 and any(
        not any(legs[frame]) for frame in range(cycles[0].start, cycles[-1].end)
    ):
        try:
            inset_legs = [
                tuple(_leg_pose(poses[0], side) for side in (0, 1))
                if poses
                else (None, None)
                for poses in _inset_pose_frames(path, DEFAULT_MODEL)
            ]
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
            logging.warning(
                "Inset squat pose analysis unavailable: %s", type(exc).__name__
            )
        else:
            cycles = _merge_cycles(cycles, _cycles(inset_legs, FPS), FPS)
    return {
        "status": "estimated",
        "exercise": "squat",
        "count": None,
        "estimate": len(cycles),
        "bottom_times_s": [round(cycle.bottom / FPS, 3) for cycle in cycles],
    }
