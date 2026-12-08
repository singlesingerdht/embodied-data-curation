"""Point-in-mask projection alignment metrics.

Preserves the original scoring definition:
  - A frame counts as covered iff the tracked arm mask is visible AND the
    calibrated EEF projection lands inside the mask or within COVERAGE_TOL_PX
    (default 20 px, L2 distance transform) of the mask boundary.
  - Denominator is the number of frames where the arm mask is visible.
    Frames where the EEF projects outside the image remain misses.
  - Sides whose SAM3 detection confidence is below DETECT_GATE are gated (score 0).
  - Coverage-only fallback is forbidden: missing masks or projections raise ValueError.
"""
import json
from pathlib import Path

import numpy as np

COVERAGE_TOL_PX = 20
DETECT_GATE = 0.30


def load_masks(ep_dir, side, shape):
    path = Path(ep_dir) / 'masks.npz'
    if not path.is_file():
        return None
    with np.load(path, allow_pickle=False) as archive:
        key = f'{side}_packed'
        if key not in archive:
            return None
        height, width = shape
        return np.unpackbits(archive[key], axis=1)[:, :height * width].reshape(-1, height, width).astype(bool)


def compute(ep_dir, side, *, tol_px=COVERAGE_TOL_PX, detect_gate=DETECT_GATE):
    import cv2

    root = Path(ep_dir)
    proj_path = root / 'projected.json'
    tracked_path = root / 'tracked.json'
    if not proj_path.is_file():
        raise ValueError(f'Missing projected.json in {root}')
    if not tracked_path.is_file():
        raise ValueError(f'Missing tracked.json in {root}')

    proj = json.loads(proj_path.read_text(encoding='utf-8')).get('sides', {}).get(side)
    if proj is None:
        raise ValueError(f'Missing projected coordinates for side {side}; coverage-only fallback is forbidden')

    tracked = json.loads(tracked_path.read_text(encoding='utf-8'))
    gd_conf = float(tracked.get('detect', {}).get(side, 0.0))
    gate = float(tracked.get('detect_gate', detect_gate))
    tr = tracked.get('sides', {}).get(side)

    if gd_conf < gate:
        return {
            'side': side,
            'status': 'gated',
            'detect_conf': round(gd_conf, 3),
            'detect_gate': gate,
            'score': 0.0,
        }
    if tr is None:
        return {
            'side': side,
            'status': 'no_track',
            'detect_conf': round(gd_conf, 3),
            'detect_gate': gate,
            'score': 0.0,
        }

    visible = np.asarray(tr['visible'], dtype=bool)
    n = len(visible)
    height, width = int(tracked['height']), int(tracked['width'])
    masks = load_masks(root, side, (height, width))
    if masks is None or len(masks) != n:
        raise ValueError(f'Missing or truncated mask data for side {side}; coverage-only fallback is forbidden')

    uv = np.asarray(proj['uv'], dtype=float)
    proj_in = np.asarray(proj['in_frame'], dtype=bool)
    if len(uv) != n or len(proj_in) != n:
        raise ValueError(f'Projection/mask frame count mismatch for side {side}: {len(uv)} vs {n}')

    covered = np.zeros(n, dtype=bool)
    for i in range(n):
        if not visible[i] or not proj_in[i]:
            continue
        u, v = int(round(uv[i, 0])), int(round(uv[i, 1]))
        if not (0 <= v < height and 0 <= u < width):
            continue
        if masks[i][v, u]:
            covered[i] = True
        elif tol_px > 0:
            dt = cv2.distanceTransform((~masks[i]).astype(np.uint8), cv2.DIST_L2, 3)
            if dt[v, u] <= tol_px:
                covered[i] = True

    proj_frac = round(float(proj_in.mean()), 4) if n else 0.0
    denom = int(visible.sum())
    score = round(100.0 * float(covered.sum()) / denom, 1) if denom else 0.0

    return {
        'side': side,
        'status': 'ok',
        'n_frames': int(n),
        'detect_conf': round(gd_conf, 3),
        'detect_gate': gate,
        'score': score,
        'scoring': f'coverage+proj_in_mask(容差{tol_px}px, 分母=mask在画面)',
        'mask_visible_frac': round(float(visible.mean()), 4) if n else 0.0,
        'proj_in_frame_frac': proj_frac,
        'covered_frames': int(covered.sum()),
        'visible_frames': denom,
        'per_frame': {'covered': [bool(x) for x in covered]},
    }
