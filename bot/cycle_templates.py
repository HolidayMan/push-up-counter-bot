"""Cross-check repeated vertical movement against two appearances of the same athlete."""

from statistics import median


def refine_cycle_times(path, candidates, fps):
    """Return observed descent, bottom and return frames in sustained bouts."""
    import cv2
    import numpy as np
    from pushup_counter.count_pushups import SIZE, frames

    if len(candidates) < 4:
        return []
    bottoms = [c.bottom for c in candidates]
    period = median(b - a for a, b in zip(bottoms, bottoms[1:]))
    if not fps * 0.5 <= period <= fps * 4:
        return []
    extended = [
        (a + b) // 2
        for a, b in zip(bottoms, bottoms[1:])
        if period * 0.65 <= b - a <= period * 1.4
    ]
    if len(extended) < 3:
        return []
    thumbnails = []
    for data in frames(path):
        image = np.frombuffer(data, np.uint8).reshape((SIZE, SIZE, 3))
        thumbnails.append(cv2.resize(image, (24, 24), interpolation=cv2.INTER_AREA))
        if len(thumbnails) > 4096:
            return []
    if len(thumbnails) <= bottoms[-1]:
        return []
    images = np.array(thumbnails)
    bottom = np.median(images[bottoms], axis=0).astype(np.float32)
    top = np.median(images[extended], axis=0).astype(np.float32)
    direction = bottom - top
    weights = direction**2
    scale = weights.sum()
    if scale < weights.size * 3**2:
        return []
    # Pixels that agree across both postures carry almost zero weight. Clip each
    # contribution to keep an unrelated person or lighting change from dominating.
    scores = [
        np.clip((image - top) * direction, -weights, weights).sum() / scale
        for image in images
    ]
    return _observed_cycles(scores, bottoms, period)


def _observed_cycles(scores, bottoms, period):
    peak = start = last_top = None
    cycles = []
    for frame, score in enumerate(scores):
        if score < 0.32:
            if peak is not None and frame - start <= 2 * period:
                cycles.append((start, peak, frame))
            peak = None
            last_top = frame
        elif last_top is not None and score >= 0.50:
            if peak is None:
                start, peak = last_top, frame
            elif score > scores[peak]:
                peak = frame
    # A setup movement can resemble either posture. Trust bouts of at least
    # three cycles whose timing is independently corroborated by optical flow.
    bouts = []
    for cycle in cycles:
        if (
            not bouts
            or not 0.52 * period <= cycle[1] - bouts[-1][-1][1] <= 1.7 * period
        ):
            bouts.append([])
        bouts[-1].append(cycle)
    result = []
    for bout in bouts:
        # In setup and teardown the athlete can cross the same two image
        # templates. Exclude an isolated off-cadence endpoint unless optical
        # flow also observed a bottom at that moment.
        for index, neighbor in ((0, 1), (-1, -2)):
            if len(bout) < 3:
                break
            end = bout[index][1]
            gap = abs(end - bout[neighbor][1])
            if gap > 1.4 * period and not any(
                abs(end - b) <= 0.25 * period for b in bottoms
            ):
                bout.pop(index)
        matches = sum(
            any(abs(c[1] - b) <= 0.32 * period for b in bottoms) for c in bout
        )
        if len(bout) >= 3 and matches >= 0.65 * len(bout):
            result.extend(bout)
    return result
