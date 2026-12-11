"""Recognize complete squat cycles using the pinned engine's pose stream."""

import logging
import math
import os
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
        if abs(closest.bottom - candidate.bottom) <= fps * 0.6 or (
            closest.start < candidate.bottom < closest.end
            and candidate.start < closest.bottom < candidate.end
        ):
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


def _cycle_tracks(poses, fps):
    poses = _smooth_feet(poses)
    return _squat_cycles(poses, 0, fps), _squat_cycles(poses, 1, fps)


def _cycles(poses, fps):
    primary, secondary = sorted(_cycle_tracks(poses, fps), key=len, reverse=True)
    return _merge_cycles(primary, secondary, fps)


def _bilateral_agreement(poses, tracks, fps):
    left, right = tracks
    return (
        len(left) == len(right) >= 2
        and all(any(pair) for pair in poses)
        and all(abs(a.bottom - b.bottom) <= fps * 0.25 for a, b in zip(left, right))
    )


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


def _bilateral_majority(cycles, tracks, fps):
    """Reserve the heavy pass for completing an already corroborated sequence."""
    supported = sum(
        all(
            any(
                cycle.start < seen.bottom < cycle.end
                and abs(seen.bottom - cycle.bottom) <= fps * 0.25
                for seen in track
            )
            for track in tracks
        )
        for cycle in cycles
    )
    return supported * 2 > len(cycles)


def _closes_split_stance(legs, cycle):
    # Relative ankle spacing is insensitive to camera translation and left/right
    # swaps. Require repeated visible samples at both phases.
    bottom = [
        pair for pair in legs[max(0, cycle.bottom - 1) : cycle.bottom + 2] if all(pair)
    ]
    upright = [pair for pair in legs[cycle.end : cycle.end + 3] if all(pair)]
    if min(len(bottom), len(upright)) < 2:
        return False

    def spacing(pairs):
        return median(math.dist(left.foot, right.foot) for left, right in pairs)

    length = median(max(left.leg_length, right.leg_length) for left, right in upright)
    # Both feet can move within the existing stable-foot tolerance.
    return spacing(bottom) - spacing(upright) > 2 * 0.22 * length


def _returns_from_repeated_steps(legs, cycles, fps):
    """Veto a squat sequence only when each return closes a measured stride."""
    smoothed = _smooth_feet(legs)
    cycle_starts = {cycle.end: cycle.start for cycle in cycles}
    returns = set()
    latest_bottom = None
    for side in (0, 1):
        bent = []
        last_seen = None
        for frame, pair in enumerate(smoothed):
            front, rear = pair[side], pair[1 - side]
            if front is None:
                continue
            if rear is None:
                if front.standing:
                    bent.clear()
                continue
            if last_seen is not None and frame - last_seen > fps * 0.5:
                bent.clear()
            last_seen = frame
            if front.standing:
                closed = abs(front.foot[0] - rear.foot[0])
                for earlier in bent:
                    if earlier <= cycle_starts.get(frame, -1):
                        continue
                    low = smoothed[earlier]
                    planted, stepping = low[side], low[1 - side]
                    split = abs(planted.foot[0] - stepping.foot[0])
                    if (
                        split - closed
                        > 2 * 0.22 * max(front.leg_length, rear.leg_length)
                        and _squat_bottom(front, planted)
                        and not _stable_foot(rear, stepping)
                    ):
                        latest_bottom = (
                            earlier
                            if latest_bottom is None
                            else max(latest_bottom, earlier)
                        )
                        returns.add(frame)
                        break
                bent.clear()
            elif front.bent:
                bent.append(frame)

    if not returns or not all(cycle.end in returns for cycle in cycles):
        return False
    # Both legs can describe the same movement. Demand two disjoint strides.
    return latest_bottom > min(returns)


def _matching_phases(cycles, events, fps):
    return len(cycles) == len(events) and all(
        abs(frame / fps - event[key]) <= 0.375
        for cycle, event in zip(cycles, events)
        for frame, key in (
            (cycle.start, "start_s"),
            (cycle.bottom, "bottom_s"),
            (cycle.end, "end_s"),
        )
    )


def _pose_motion_agreement(path, cycles, fps, heavy_model=None, gamma_lut=None):
    """Require a complete articulated leg track and independent optical phases."""
    from pushup_counter.count_pushups import _observe
    from pushup_counter.motion import propose_motion

    try:
        motion = propose_motion(path)
        events = motion.get("events", [])
        reasons = set(motion.get("reasons", []))
        if (
            reasons - {"motion_concentrated_at_edge_or_small_region"}
            or motion.get("counts_by_spatial_mask") != [len(cycles)] * 3
            or motion.get("visibility_probe", {}).get("featureless_intervals_s")
            or len(cycles) != len(events)
        ):
            return False

        if not heavy_model:
            return _matching_phases(cycles, events, fps)

        # The crop estimate already uses pixels. Validate its entire timeline
        # with both anatomical tracks before allowing it to become confirmed.
        if motion.get("confidence") != "high" or not all(
            c.start / fps < e["bottom_s"] < c.end / fps for c, e in zip(cycles, events)
        ):
            return False
        legs = [
            tuple(_leg_pose(poses[0], side) for side in (0, 1))
            if poses
            else (None, None)
            for _, poses, _ in _observe(path, heavy_model, gamma_lut)
        ]
        left, right = _cycle_tracks(legs, fps)
        return (
            len(left) == len(right) == len(cycles)
            and all(abs(a.bottom - b.bottom) <= fps * 0.25 for a, b in zip(left, right))
            and any(_matching_phases(track, events, fps) for track in (left, right))
        )
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        logging.warning("Squat motion cross-check unavailable: %s", type(exc).__name__)
        return False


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
    anchors = []
    arms = [ArmTrack(), ArmTrack()]
    for frame, (_, poses, _) in enumerate(
        _observe(path, DEFAULT_MODEL, gamma_lut, include_last_frame=True)
    ):
        if not poses:
            legs.append((None, None))
            continue
        points = poses[0]
        if _cropped_squat_evidence(points):
            anchors.append(frame)
        legs.append(tuple(_leg_pose(points, side) for side in (0, 1)))
        for side, arm in enumerate(arms):
            arm.update(frame / FPS, elbow_signal(points, side))

    tracks = _cycle_tracks(legs, FPS)
    primary, secondary = sorted(tracks, key=len, reverse=True)
    cycles = _merge_cycles(primary, secondary, FPS)
    strict_cycles = cycles
    motion_fallback = False
    motion_candidates = []
    if anchors and any(not any(pair) for pair in legs):
        motion_candidates = cropped_motion_candidates(path, FPS)
        cropped = _cropped_cycles(path, anchors, FPS, motion_candidates)
        if len(cycles) < 2:
            cropped = []
        if (
            len(motion_candidates) > max(len(cycles), len(cropped)) * 1.5
            and cycles
            and not any(arm.reps for arm in arms)
        ):
            return {
                "status": "unresolved",
                "reason": "partial_squat_coverage",
                "motion_candidate_frames": [
                    (cycle.start, cycle.bottom, cycle.end)
                    for cycle in motion_candidates
                ],
                "candidate_squat_intervals_s": [
                    (cycle.start / FPS, cycle.end / FPS) for cycle in motion_candidates
                ],
            }
        if len(cropped) > len(cycles):
            cycles = cropped
            motion_fallback = True
    if not cycles:
        return None
    if any(arm.reps for arm in arms):
        if motion_fallback:
            # Competing arm cycles retain the original pose intervals for
            # arbitration; optical motion cannot strengthen a squat claim.
            cycles = strict_cycles
        return {
            "status": "unresolved",
            "reason": "mixed_exercises",
            "arm_rep_count": max(len(arm.reps) for arm in arms),
            "motion_candidate_frames": [
                (cycle.start, cycle.bottom, cycle.end) for cycle in motion_candidates
            ],
            "candidate_squat_intervals_s": [
                (cycle.start / FPS, cycle.end / FPS) for cycle in cycles
            ],
        }
    if (
        not motion_fallback
        and len(cycles) >= 2
        and any(
            not any(legs[frame]) for frame in range(cycles[0].start, cycles[-1].end)
        )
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
    bilateral = (
        not motion_fallback
        and len(cycles) == len(tracks[0])
        and _bilateral_agreement(legs, tracks, FPS)
    )
    if (
        not bilateral
        and len(cycles) >= 2
        and all(_closes_split_stance(legs, cycle) for cycle in cycles)
    ):
        return {"status": "unresolved", "reason": "stepping_stance"}

    if (
        not bilateral
        and not motion_fallback
        and _returns_from_repeated_steps(legs, cycles, FPS)
    ):
        return {"status": "unresolved", "reason": "stepping_stance"}

    heavy_model = (
        os.getenv("SQUAT_HEAVY_POSE_MODEL")
        if motion_fallback and _bilateral_majority(cycles, tracks, FPS)
        else None
    )
    pose_motion = (
        not bilateral
        and len(cycles) >= 2
        and (bool(heavy_model) or (not motion_fallback and cycles in tracks))
        and _pose_motion_agreement(path, cycles, FPS, heavy_model, gamma_lut)
    )
    confirmed = bilateral or pose_motion
    return {
        "status": "counted" if confirmed else "estimated",
        "exercise": "squat",
        "motion_fallback": motion_fallback,
        "bilateral_pose_agreement": bilateral,
        "pose_motion_agreement": pose_motion,
        "count": len(cycles) if confirmed else None,
        "estimate": None if confirmed else len(cycles),
        "bottom_times_s": [round(cycle.bottom / FPS, 3) for cycle in cycles],
    }


def _cropped_squat_evidence(points):
    """Require a visible bent weight-bearing leg; never classify from motion alone."""
    for side in (0, 1):
        hip, knee, ankle = (points[i + side] for i in (23, 25, 27))
        if any(
            min(p.visibility, p.presence) < 0.45
            or not (0 <= p.x <= 1 and 0 <= p.y <= 1)
            for p in (hip, knee, ankle)
        ):
            continue
        shoulder = points[11 + side]
        if min(shoulder.visibility, shoulder.presence) < 0.45:
            continue
        torso_vertical = hip.y - shoulder.y
        if torso_vertical < max(0.08, abs(hip.x - shoulder.x) * 0.8):
            continue
        angle = _knee_angle(hip, knee, ankle, depth=False)
        if angle is not None and angle < 140 and ankle.y - hip.y > 0.10:
            return True
    return False


def _vertical_motion(path):
    """Measure foreground travel after removing the dominant camera translation."""
    import cv2
    import numpy as np
    from pushup_counter.count_pushups import SIZE, frames

    previous = None
    yy, xx = np.mgrid[:SIZE, :SIZE]
    region = (
        (xx > SIZE * 0.1) & (xx < SIZE * 0.9) & (yy > SIZE * 0.12) & (yy < SIZE * 0.8)
    )
    for data in frames(path):
        gray = cv2.cvtColor(
            np.frombuffer(data, np.uint8).reshape((SIZE, SIZE, 3)), cv2.COLOR_RGB2GRAY
        )
        velocity = 0.0
        if previous is not None:
            flow = cv2.calcOpticalFlowFarneback(
                previous, gray, None, 0.5, 3, 21, 3, 5, 1.2, 0
            )
            flow -= np.median(flow.reshape(-1, 2), axis=0)
            vertical = flow[:, :, 1][region]
            moving = vertical[np.abs(vertical) > SIZE * 0.004]
            if len(moving) > SIZE * SIZE * 0.0007:
                velocity = float(np.median(moving)) / SIZE
        yield velocity
        previous = gray


def _motion_cycles(velocities, fps):
    """Hysteresis rejects isolated reversals and requires travel in both directions."""
    descending = True
    down = up = reversal = 0.0
    start = bottom = 0
    events = []
    for frame, velocity in enumerate(velocities):
        if descending:
            if velocity > 0:
                down += velocity
                bottom = frame
                reversal = 0.0
            else:
                reversal -= velocity
                if down > 0.03 and reversal > 0.021:
                    descending = False
                    up, reversal = reversal, 0.0
                elif reversal > 0.021:
                    down, reversal, start = 0.0, 0.0, frame
        elif velocity < 0:
            up -= velocity
            reversal = 0.0
        else:
            reversal += velocity
            if reversal > 0.021:
                if up > 0.03 and fps * 0.5 <= frame - start <= fps * 5:
                    events.append(SquatCycle(start, bottom, frame))
                descending = True
                down, up, reversal, start = reversal, 0.0, 0.0, max(0, frame - 2)
    return events


def _cropped_cycles(path, anchors, fps, candidates=None):
    if candidates is None:
        candidates = cropped_motion_candidates(path, fps)
    supported = [
        cycle
        for cycle in candidates
        if any(abs(frame - cycle.bottom) <= fps * 0.55 for frame in anchors)
    ]
    # Anatomical anchors bracket the same uninterrupted motion sequence;
    # brief pose loss inside it does not truncate the observed repetitions.
    if len(supported) < 3:
        return []
    first, last = supported[0].bottom, supported[-1].bottom
    return [cycle for cycle in candidates if first <= cycle.bottom <= last]


def cropped_motion_candidates(path, fps=8):
    """Return measured periodic motion for semantic review, without naming an exercise."""
    from bot.cycle_templates import refine_cycle_times

    raw = _motion_cycles(_vertical_motion(path), fps)
    refined = refine_cycle_times(path, raw, fps)
    if refined:
        return [SquatCycle(*cycle) for cycle in refined]
    cycles = [cycle for cycle in raw if fps * 0.5 <= cycle.end - cycle.start <= fps * 5]
    if len(cycles) < 3:
        return []
    period = median(b.bottom - a.bottom for a, b in zip(cycles, cycles[1:]))
    bouts = []
    current = []
    for cycle in cycles:
        if (
            current
            and not period * 0.55 <= cycle.bottom - current[-1].bottom <= period * 1.5
        ):
            if len(current) >= 4:
                bouts.extend(current)
            current = []
        current.append(cycle)
    if len(current) >= 4:
        bouts.extend(current)
    return bouts
