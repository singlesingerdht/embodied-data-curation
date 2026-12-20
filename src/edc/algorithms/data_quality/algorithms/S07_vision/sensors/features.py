"""Gap-aware raw changes, local geometry and conservative flat-signal candidates."""
import numpy as np

from .bag import SIDES, primary
from .clock import NS

BIN = 100_000_000
MIN_BINS = 3
NUMERIC_FLOOR = 1e-8


def runs(t):
    dt = np.diff(t)
    if len(dt) == 0 or np.any(dt <= 0):
        raise ValueError("need strictly increasing measurements")
    median, p99 = np.percentile(dt, [50, 99])
    limit = int(max(3 * median, p99 + median))
    # Prevent a sparse outlier population from defining its own continuity.
    limit = min(limit, int(5 * median))
    cuts = np.r_[0, np.flatnonzero(dt > limit) + 1, len(t)]
    return limit, [(int(i), int(j)) for i, j in zip(cuts, cuts[1:])]


def timed(clock, a, b):
    ref, err = clock.project(int(a), int(b))
    return dict(native_ns=[str(a), str(b)], reference_s=ref, mapping_error_s=err)


def _flat_bins(s, spans, grid):
    """Enclose each bin with native samples. Use within-run amplitude, never interpolation."""
    x = s.values
    if s.spec["role"] == "gripper":
        x = x[:, :1]
    if s.spec["role"] == "pose":
        x = x.copy()
        q = x[:, 3:]
        flips = np.sum(q[1:] * q[:-1], axis=1) < 0
        q[1:] *= np.cumprod(np.where(flips, -1, 1))[:, None]
    low = np.full((len(grid)-1, x.shape[1]), np.nan)
    high = low.copy()
    t = s.native
    for a, b in spans:
        i = int(np.searchsorted(grid, t[a]))
        j = int(np.searchsorted(grid, t[b-1], side="right"))-1
        for k in range(i, j):
            left = t.searchsorted(grid[k], side="right")-1
            right = t.searchsorted(grid[k+1])
            part = x[left:right+1]
            low[k], high[k] = part.min(axis=0), part.max(axis=0)
    valid = np.isfinite(low).all(axis=1)
    # Low-variation baseline, capped to avoid accepting steady drift as stillness.
    noise = np.percentile((high-low)[valid], 10, axis=0) if valid.any() else np.zeros(x.shape[1])
    tolerance = np.maximum(NUMERIC_FLOOR, np.minimum(2*noise, 0.001*np.ptp(x, axis=0)))
    return low, high, tolerance


def flat_ranges(lo, hi, tolerance):
    """Maximal consecutive flat bins. Also bound total excursion across the whole run."""
    first = None
    for k, (a, b) in enumerate(zip(lo, hi)):
        valid = np.all(b-a <= tolerance)
        if first is not None:
            lower, upper = np.minimum(lower, a), np.maximum(upper, b)
            if valid and np.all(upper-lower <= tolerance):
                continue
            yield first, k
            first = None
        if valid:
            first, lower, upper = k, a, b
    if first is not None:
        yield first, len(lo)


def stillness(streams, spans, clock, bindings):
    roles = primary(bindings)
    available = [t for t in roles if t in streams]
    start = max(int(streams[t].native[0]) for t in available)
    end = min(int(streams[t].native[-1]) for t in available)
    grid = np.arange(start, end+1, BIN, dtype=np.int64)
    if len(grid) < 2:
        raise ValueError("no common native time domain")
    bins = {t: _flat_bins(streams[t], spans[t], grid) for t in available}
    out = {}
    for side in (*SIDES, "both"):
        topics = list(bindings[side].values()) if side != "both" else list(roles)
        if any(t not in bins for t in topics):
            out[side] = dict(topics=topics, intervals=[], missing=[t for t in topics if t not in bins])
            continue
        lows, highs, tolerances = zip(*(bins[t] for t in topics))
        rows = []
        for i, j in flat_ranges(np.hstack(lows), np.hstack(highs), np.concatenate(tolerances)):
            if j-i < MIN_BINS:
                continue
            row = timed(clock, grid[i], grid[j])
            row["native_duration_s"] = (int(grid[j])-int(grid[i]))/NS
            rows.append(row)
        out[side] = dict(topics=topics, intervals=rows)
    return dict(bin_ns=BIN, minimum_bins=MIN_BINS, tolerances={t: v[2].tolist() for t, v in bins.items()},
                grid_start_ns=str(grid[0]), grid_stop_ns=str(grid[-1]), candidates=out)
