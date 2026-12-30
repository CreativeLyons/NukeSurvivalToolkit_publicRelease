"""Fit grain amplitude from signed camera-space residuals. Pure Python."""

import math
import random


def positions(width, height, budget, frame):
    # Jittered strata avoid locking to a Bayer or compression grid. Share y
    # within each band to reuse Nuke's scanline cache. Never touch global RNG.
    rng = random.Random(frame ^ 0xD45)
    nx = min(width, budget, max(1, round(math.sqrt(budget * width / height))))
    ny = min(height, max(1, budget // nx))
    for j in range(ny):
        y = rng.randrange(j * height // ny, (j + 1) * height // ny) + 0.5
        yield [
            (rng.randrange(i * width // nx, (i + 1) * width // nx) + 0.5, y)
            for i in range(nx)
        ]


def positive_sum(values):
    # Match the native compensated sum across Python versions. All terms
    # are nonnegative. One ulp at half the total can move a median knot.
    total = correction = 0.0
    for value in values:
        updated = total + value
        if total >= value:
            correction += (total - updated) + value
        else:
            correction += (value - updated) + total
        total = updated
    return total + correction


def weighted_median(values, weight):
    cumulative = 0.0
    for value, w in sorted(values):
        cumulative += w
        if cumulative >= 0.5 * weight:
            return value
    raise ValueError("No samples")


def amplitude(bucket):
    weight = positive_sum(w for _, _, w in bucket)
    # An isolated HDR outlier must not move the last point several stops.
    x = weighted_median(((x, w) for x, _, w in bucket), weight)
    centre = weighted_median(((d, w) for _, d, w in bucket), weight)
    deviations = [(abs(d - centre), w) for _, d, w in bucket]
    # Bound hot pixels and detail left by a denoiser at ~3.5 Gaussian sigma.
    # Retain mean absolute deviation units for external normalized grain.
    limit = 5.2 * weighted_median(deviations, weight)
    if limit <= 0:
        # In a quantized image the median can sit on one of two codes.
        # Retain supported variation but reject isolated deviant pixels.
        nonzero = [(d, w) for d, w in deviations if d]
        support = positive_sum(w for _, w in nonzero)
        if support < max(4, 0.1 * weight):
            return None
        limit = weighted_median(nonzero, support)
    scale = positive_sum(min(d, limit) * w for d, w in deviations) / weight
    return x, scale, weight


def fit(rows, samples, rising=True):
    if len(rows) < 32 or positive_sum(w for _, _, w in rows) < 16:
        raise ValueError(
            "Too few valid measurements. Increase sampling or widen the mask."
        )
    rows.sort(key=lambda row: row[0])
    # A signed logarithmic axis preserves resolution near black. Clip the
    # bin range, not the measurements. Isolated highlights join the last bin.
    low = math.asinh(rows[len(rows) // 1000][0] / 0.01)
    high = math.asinh(rows[-1 - len(rows) // 1000][0] / 0.01)
    count = min(samples, max(1, len(rows) // 48)) if high > low else 1
    scale = count / (high - low) if count > 1 else 0
    bins = [[] for _ in range(count)]
    for row in rows:
        index = int((math.asinh(row[0] / 0.01) - low) * scale)
        bins[max(0, min(count - 1, index))].append(row)
    # Merge thin bins before estimating scale. Use both support and weight
    # to avoid fitting a near-transparent mask or a handful of bright pixels.
    groups, pending = [], []
    for bucket in bins:
        pending.extend(bucket)
        if len(pending) >= 48 and positive_sum(w for _, _, w in pending) >= 24:
            groups.append(pending)
            pending = []
    if not groups:
        groups.append(pending)
    elif pending:
        groups[-1].extend(pending)
    points = [p for p in map(amplitude, groups) if p]
    if not points:
        raise ValueError("No varying grain. Check the original and degrained inputs.")
    if not rising:
        return [(x, y) for x, y, _ in points]
    # Pool adjacent inversions by sample weight. Keep the original x positions
    # so the editable curve still describes the measured exposure range.
    blocks = []
    for _, y, weight in points:
        blocks.append((y, weight, 1))
        while len(blocks) > 1 and blocks[-2][0] > blocks[-1][0]:
            b, wb, nb = blocks.pop()
            a, wa, na = blocks.pop()
            blocks.append(((a * wa + b * wb) / (wa + wb), wa + wb, na + nb))
    values = [y for y, _, size in blocks for _ in range(size)]
    return [(p[0], y) for p, y in zip(points, values)]
