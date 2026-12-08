"""Assemble per-side projection alignment metrics into the shared module contract."""
from edc.algorithms.data_quality.shared.quality_reporter import compute_quality, to_grade

SIDE_NAME = {'L': '左手投影对齐', 'R': '右手投影对齐'}
SCORE_PASS = 60.0
COVERAGE_TOL_PX = 20
COVERAGE_WARN = 0.60


def _side_sub(side: str, metric: dict, weight: float, tol_px: int, cov_warn: float) -> dict:
    name = SIDE_NAME.get(side, side)
    status = (metric or {}).get('status', 'missing')

    if status != 'ok':
        conf = (metric or {}).get('detect_conf')
        gate = (metric or {}).get('detect_gate')
        raw = {
            'gated': f'SAM3 robot-arm 置信度 {conf} < 闸门 {gate}',
            'no_track': '未追踪到该手臂',
            'missing': '缺该手指标',
        }.get(status, f'{status}')
        return {
            'name': name,
            'side': side,
            'default_weight': weight,
            'weight': weight,
            'threshold_rule': '该手可验证前提: SAM3 置信度 ≥ 闸门 且追踪成功；得分 ≥ 60 通过',
            'raw_value': raw,
            'quality': 0.0,
            'passed': False,
            'score': 0.0,
            'direction': 'forward',
            't_min': 0.0,
            't_max': 100.0,
            'current_value': 0.0,
            'gap': 100.0,
            'weighted_gap': round(100.0 * weight, 1),
            'details': [],
            'grade': to_grade(0.0),
        }

    score = float(metric.get('score', 0.0))
    cov = float(metric.get('mask_visible_frac', 0.0))
    proj_in = metric.get('proj_in_frame_frac')
    q = compute_quality(score, 0.0, 100.0, 'forward')
    gap = round(100.0 - score, 1)

    warns = []
    if cov < cov_warn:
        warns.append(f'{name}: mask 覆盖率 {cov:.0%} < {cov_warn:.0%}，追踪覆盖不足→得分可信度低')

    raw = (
        f"score={score} | mask可见={cov:.2%}"
        + ("" if proj_in is None else f" | 投影入画={proj_in:.2%}")
        + f" | SAM3={metric.get('detect_conf')} | 覆盖帧={metric.get('covered_frames')}/{metric.get('n_frames')}"
    )

    return {
        'name': name,
        'side': side,
        'default_weight': weight,
        'weight': weight,
        'threshold_rule': f'得分=覆盖/对齐率×100（容差 {tol_px}px；分母=mask在画面帧）；得分 ≥ {SCORE_PASS:g} 通过',
        'raw_value': raw,
        'quality': q,
        'passed': True,
        'score': score,
        'direction': 'forward',
        't_min': 0.0,
        't_max': 100.0,
        'current_value': score,
        'gap': gap,
        'weighted_gap': round(gap * weight, 1),
        'details': [],
        'grade': to_grade(score),
        '_warnings': warns,
    }


def build_projection_alignment_module(
    metrics: dict,
    tol_px: int = COVERAGE_TOL_PX,
    cov_warn: float = COVERAGE_WARN,
) -> dict:
    """Aggregate per-side alignment metrics using conservative min(sides)."""
    present = [s for s in ('L', 'R') if metrics.get(s) is not None]
    if not present:
        present = ['R']
    weight = round(1.0 / len(present), 4)

    subs, warnings = [], []
    any_fatal = False
    for side in present:
        sub = _side_sub(side, metrics.get(side), weight, tol_px, cov_warn)
        warnings += sub.pop('_warnings', [])
        if not sub['passed']:
            any_fatal = True
        subs.append(sub)

    if any_fatal:
        total, passed = 0.0, False
    else:
        total = round(min(s['score'] for s in subs), 1)
        passed = True

    return {
        'name': '位姿投影对齐检查',
        'module_key': 'projection_alignment',
        'max_score': 100,
        'total_score': total,
        'passed': passed,
        'sub_indicators': subs,
        'warnings': warnings,
        'grade': to_grade(total),
        'threshold_profile': {
            'score_pass': SCORE_PASS,
            'coverage_tol_px': tol_px,
            'coverage_warn': cov_warn,
            'aggregate': 'min(sides)',
            'denominator': 'mask_visible_frames',
        },
    }
