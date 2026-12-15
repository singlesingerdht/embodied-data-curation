"""全臂长时静止子检查（Numeric_Check 内部整机级检查，不新增独立算法）。

定位：
- 与既有单关节/单臂 1e-6 数值冻结检测（硬件死机）彻底正交，绝不放宽单关节冻结阈值；
- 在统一 10 Hz 时间网格上，对本机全部已声明机械臂的反馈关节角（无则回退末端位置）与夹爪反馈通道
  使用 O(N·D) 单调队列双指针求“全段极差受限（bounded-excursion）”的最大连续静止片段；
- 只有全部机械臂与夹爪同时静止才计入，避免单手干活、原地转腕、缓慢精细操作被误杀；
- 判定：任务中途连续静止 > max_idle_s（默认 3.0 秒）判 DO_NOT_USE；
  首尾段（距开头/结尾 <= edge_margin_s，默认 0.5 秒）放宽至 > edge_max_idle_s（默认 5.0 秒）。
"""
from collections import deque
import math
from typing import Any

import numpy as np


IDLE_DEFAULTS: dict[str, Any] = {
    'enabled': True,
    'max_idle_s': 3.0,
    'edge_max_idle_s': 5.0,
    'edge_margin_s': 0.5,
    'grid_hz': 10.0,
    'joint_tol_rad': 0.02,
    'pose_tol_m': 0.01,
    'gripper_tol_ratio': 0.03,
    'min_segment_s': 0.5,
}


def resolve_idle_settings(raw: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = dict(IDLE_DEFAULTS)
    if raw is None:
        return cfg
    if not isinstance(raw, dict):
        raise ValueError('idle_check must be a mapping')
    for key, val in raw.items():
        if key not in IDLE_DEFAULTS:
            raise ValueError(f'Unknown idle_check parameter: {key}')
        if key == 'enabled':
            if not isinstance(val, bool):
                raise ValueError('idle_check.enabled must be a boolean')
            cfg[key] = val
        else:
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
                raise ValueError(f'idle_check.{key} must be a finite number')
            if key == 'edge_margin_s':
                if val < 0:
                    raise ValueError('idle_check.edge_margin_s must be >= 0')
            elif val <= 0:
                raise ValueError(f'idle_check.{key} must be positive')
            cfg[key] = float(val)
    return cfg


def _find_bounded_idle_intervals(
    values: np.ndarray,
    tols: np.ndarray,
    dt: float,
    min_segment_s: float = 0.5,
) -> list[tuple[int, int]]:
    """O(N·D) 单调队列双指针：找出所有维度在整段 [i, j] 内 max - min <= tol 的不重叠最长片段。"""
    n, d = values.shape
    if n < 2 or d == 0:
        return []
    min_steps = max(1, int(math.ceil(min_segment_s / dt)))
    max_dq = [deque() for _ in range(d)]
    min_dq = [deque() for _ in range(d)]

    def push(idx: int) -> None:
        row = values[idx]
        for k in range(d):
            v = float(row[k])
            dq = max_dq[k]
            while dq and values[dq[-1], k] <= v:
                dq.pop()
            dq.append(idx)
            dq2 = min_dq[k]
            while dq2 and values[dq2[-1], k] >= v:
                dq2.pop()
            dq2.append(idx)

    def pop_left(idx: int) -> None:
        for k in range(d):
            if max_dq[k] and max_dq[k][0] == idx:
                max_dq[k].popleft()
            if min_dq[k] and min_dq[k][0] == idx:
                min_dq[k].popleft()

    def valid() -> bool:
        for k in range(d):
            if not max_dq[k] or not min_dq[k]:
                continue
            if float(values[max_dq[k][0], k] - values[min_dq[k][0], k]) > float(tols[k]):
                return False
        return True

    candidates: list[tuple[int, int, int]] = []
    left = 0
    for right in range(n):
        if not np.isfinite(values[right]).all():
            for k in range(d):
                max_dq[k].clear()
                min_dq[k].clear()
            left = right + 1
            continue
        push(right)
        while left <= right and not valid():
            pop_left(left)
            left += 1
        if right - left >= min_steps:
            candidates.append((right - left, left, right))

    candidates.sort(key=lambda item: (-item[0], item[1]))
    chosen: list[tuple[int, int, int]] = []
    for length, i, j in candidates:
        if any(not (j <= ci or i >= cj) for _, ci, cj in chosen):
            continue
        chosen.append((length, i, j))
    chosen.sort(key=lambda item: item[1])
    return [(i, j) for _, i, j in chosen]


def _clock_shifts(ep) -> dict[str, float]:
    from edc.algorithms.data_quality.shared.clock import clock_diagnosis, clock_shift

    timed = [
        name for name, c in ep.channels.items()
        if c.timestamps is not None and len(c.timestamps) >= 2
        and c.time_source in {'acquisition', 'container'}
    ]
    if not timed:
        return {}
    try:
        diag = clock_diagnosis(ep, timed)
        if (diag.get('salvage') or {}).get('status') == 'fixed_offset':
            return clock_shift(ep, diag) or {}
    except Exception:
        return {}
    return {}


def _shifted_timestamps(ep, name: str, channel, shift: dict[str, float]) -> np.ndarray:
    offset = 0.0
    raw_ch = ep.raw(name) if hasattr(ep, 'raw') else None
    selection = getattr(channel, 'selection', None) or {}
    for key in (name, selection.get('channel'), getattr(raw_ch, 'source', None), getattr(channel, 'source', None)):
        if key and key in shift:
            offset = float(shift[key])
            break
    return np.asarray(channel.timestamps, dtype=float) + offset


def _source_kind(channel, field: str) -> str:
    try:
        spec = channel.field_spec(field) or {}
    except Exception:
        spec = {}
    return str(spec.get('source_kind') or getattr(channel, 'source_kind', None) or 'unknown')


def _is_gripper_channel(name: str, ch, parts: dict[str, Any]) -> bool:
    part_spec = parts.get(ch.robot_part)
    part_type = part_spec.get('type') if isinstance(part_spec, dict) else None
    return (
        part_type == 'gripper'
        or ch.robot_part == 'gripper'
        or 'gripper' in name.lower()
        or 'gripper' in str(ch.robot_part or '').lower()
    )


def _load_signal(ep, name: str, field: str, cached_values: dict[tuple[str, str], Any] | None, *, allow_recorded: bool = False):
    if cached_values is not None and (name, field) in cached_values:
        try:
            return np.asarray(cached_values[(name, field)], dtype=float)
        except Exception:
            return None
    try:
        return np.asarray(ep.read_signal(name, field), dtype=float)
    except Exception:
        if allow_recorded and callable(getattr(ep, 'inspect_recorded_signal', None)):
            try:
                return np.asarray(ep.inspect_recorded_signal(name, field), dtype=float)
            except Exception:
                return None
        return None


def _collect_streams(ep, cfg: dict[str, Any], cached_values: dict[tuple[str, str], Any] | None = None) -> tuple[list[dict[str, Any]], int]:
    profile = getattr(ep, 'profile', None) or {}
    parts = profile.get('parts') or {}
    arm_parts = [
        (pid, spec) for pid, spec in parts.items()
        if isinstance(spec, dict) and spec.get('type') == 'arm'
    ]
    if not arm_parts:
        return [], 0

    shift = _clock_shifts(ep)
    streams: list[dict[str, Any]] = []
    used_channels: set[str] = set()
    arms_checked = 0

    for pid, pspec in arm_parts:
        part_side = pspec.get('side')
        exact = [
            (n, c) for n, c in ep.channels.items()
            if c.value_available and c.timestamps is not None and len(c.timestamps) >= 2
            and c.robot_part == pid
        ]
        arm_chs = exact or [
            (n, c) for n, c in ep.channels.items()
            if c.value_available and c.timestamps is not None and len(c.timestamps) >= 2
            and part_side and c.side == part_side and c.robot_part in (pid, 'arm', None)
        ]

        def pick(modality: str, field: str):
            cands = []
            for n, c in arm_chs:
                if n in used_channels or c.modality != modality or not c.fields or field not in c.fields:
                    continue
                sk = _source_kind(c, field)
                if sk == 'command':
                    continue
                cands.append((0 if sk == 'feedback' else 1, n, c))
            cands.sort(key=lambda item: (item[0], item[1]))
            return cands[0][1:] if cands else None

        chosen = pick('joint_space', 'position')
        kind = 'joint'
        if chosen is None:
            chosen = pick('pose', 'position')
            kind = 'pose'
        if chosen is None:
            continue

        name, ch = chosen
        vals = _load_signal(ep, name, 'position', cached_values, allow_recorded=False)
        if vals is None:
            continue
        if vals.ndim == 1:
            vals = vals[:, None]
        if vals.ndim != 2 or vals.shape[1] == 0 or len(vals) != len(ch.timestamps):
            continue
        ts = _shifted_timestamps(ep, name, ch, shift)
        tol_val = cfg['joint_tol_rad'] if kind == 'joint' else cfg['pose_tol_m']
        streams.append({
            'channel': name,
            'kind': kind,
            'ts': ts,
            'values': vals,
            'tols': np.full(vals.shape[1], tol_val, dtype=float),
        })
        used_channels.add(name)
        arms_checked += 1

    if arms_checked == 0:
        return [], 0

    # Collect non-command gripper feedback channels
    for name, ch in sorted(ep.channels.items()):
        if name in used_channels or not ch.value_available or ch.timestamps is None or len(ch.timestamps) < 2:
            continue
        if not _is_gripper_channel(name, ch, parts) or not ch.fields:
            continue
        field = 'position' if 'position' in ch.fields else next(iter(ch.fields))
        if _source_kind(ch, field) == 'command':
            continue
        vals = _load_signal(ep, name, field, cached_values, allow_recorded=True)
        if vals is None:
            continue
        if vals.ndim == 1:
            vals = vals[:, None]
        if vals.ndim != 2 or vals.shape[1] == 0 or len(vals) != len(ch.timestamps):
            continue
        finite_mask = np.isfinite(vals)
        if not finite_mask.any():
            continue
        with np.errstate(all='ignore'):
            span = np.nanmax(vals, axis=0) - np.nanmin(vals, axis=0)
        span = np.where(np.isfinite(span), span, 0.0)
        tols = np.maximum(span * cfg['gripper_tol_ratio'], 1e-4)
        streams.append({
            'channel': name,
            'kind': 'gripper',
            'ts': _shifted_timestamps(ep, name, ch, shift),
            'values': vals,
            'tols': tols,
        })
        used_channels.add(name)

    return streams, arms_checked


def assess_whole_arm_idle(
    ep,
    raw_params: dict[str, Any] | None = None,
    cached_values: dict[tuple[str, str], Any] | None = None,
) -> dict[str, Any] | None:
    """运行整机级全臂长时静止检查；若关闭或无手臂声明/有效通道则返回 None。"""
    cfg = resolve_idle_settings(raw_params)
    if not cfg['enabled']:
        return None

    streams, arms_checked = _collect_streams(ep, cfg, cached_values=cached_values)
    if not streams or arms_checked == 0:
        return None

    t0 = max(float(s['ts'][0]) for s in streams)
    t1 = min(float(s['ts'][-1]) for s in streams)
    dt = 1.0 / cfg['grid_hz']
    if not (math.isfinite(t0) and math.isfinite(t1)) or (t1 - t0) < cfg['min_segment_s']:
        return None

    grid = np.arange(t0, t1 + 1e-9, dt)
    if len(grid) < 2:
        return None

    cols = []
    tol_parts = []
    for st in streams:
        ts = st['ts']
        vals = st['values']
        uniq_ts, uniq_idx = np.unique(ts, return_index=True)
        if len(uniq_ts) < 2:
            return None
        uvals = vals[uniq_idx]
        interp = np.column_stack([np.interp(grid, uniq_ts, uvals[:, k]) for k in range(uvals.shape[1])])
        cols.append(interp)
        tol_parts.append(st['tols'])

    mat = np.hstack(cols)
    tols = np.concatenate(tol_parts)

    raw_segs = _find_bounded_idle_intervals(mat, tols, dt=dt, min_segment_s=cfg['min_segment_s'])
    edge_margin = cfg['edge_margin_s']
    max_mid_lim = cfg['max_idle_s']
    max_edge_lim = cfg['edge_max_idle_s']

    segments = []
    violations = []
    longest_idle_s = 0.0
    longest_mid_idle_s = 0.0

    for i, j in raw_segs:
        start_s = float(grid[i])
        end_s = float(grid[j])
        dur_s = round(end_s - start_s, 3)
        at_start = (start_s - t0) <= edge_margin
        at_end = (t1 - end_s) <= edge_margin
        if at_start and at_end:
            position = 'edge'
        elif at_start:
            position = 'start'
        elif at_end:
            position = 'end'
        else:
            position = 'mid'
        is_edge = position != 'mid'
        limit_s = max_edge_lim if is_edge else max_mid_lim
        exceeded = dur_s > limit_s

        seg = {
            'start_time_s': start_s,
            'end_time_s': end_s,
            'offset_start_s': round(start_s - t0, 2),
            'offset_end_s': round(end_s - t0, 2),
            'duration_s': dur_s,
            'position': position,
            'limit_s': limit_s,
            'exceeded': exceeded,
        }
        segments.append(seg)
        if dur_s > longest_idle_s:
            longest_idle_s = dur_s
        if not is_edge and dur_s > longest_mid_idle_s:
            longest_mid_idle_s = dur_s
        if exceeded:
            violations.append(seg)

    violations.sort(key=lambda s: -s['duration_s'])
    passed = not violations
    verdict = 'ACCEPTABLE' if passed else 'DO_NOT_USE'
    checked_channels = [st['channel'] for st in streams]

    reasons = []
    if violations:
        pos_label = {'mid': '任务中途', 'start': '开头', 'end': '结尾', 'edge': '首尾'}
        arm_word = '双臂与夹爪' if arms_checked >= 2 else '机械臂与夹爪'
        parts_txt = [
            f"{v['offset_start_s']:.1f}s 起（{pos_label[v['position']]}）连续静止 {v['duration_s']:.1f} 秒"
            f"（超过 {v['limit_s']:g} 秒上限）"
            for v in violations[:3]
        ]
        more = f'（另有 {len(violations) - 3} 段）' if len(violations) > 3 else ''
        reasons.append(f"全臂长时静止：{'；'.join(parts_txt)}{more}，{arm_word}在此期间均未明显运动")

    return {
        'adapter_check': 'whole_arm_idle',
        'input_channel': 'whole_body/idle',
        'input_field': None,
        'robot_part': 'whole_body',
        'side': None,
        'score': None,
        'verdict': verdict,
        'passed': passed,
        'finite': True,
        'assessment_complete': True,
        'coverage_complete': True,
        'physical_checks_applied': True,
        'check_coverage': {
            'coverage_complete': True,
            'checks': [{'id': 'whole_arm_idle', 'status': 'evaluated'}],
        },
        'supplemental_checks': [],
        'review_candidates': [],
        'reasons': reasons,
        'whole_arm_idle': {
            'arms_checked': arms_checked,
            'checked_channels': checked_channels,
            'episode_duration_s': round(t1 - t0, 3),
            'longest_idle_s': round(longest_idle_s, 3),
            'longest_mid_idle_s': round(longest_mid_idle_s, 3),
            'violations': violations,
            'segments': segments,
            'thresholds': {
                'max_idle_s': max_mid_lim,
                'edge_max_idle_s': max_edge_lim,
                'edge_margin_s': edge_margin,
                'joint_tol_rad': cfg['joint_tol_rad'],
                'pose_tol_m': cfg['pose_tol_m'],
                'gripper_tol_ratio': cfg['gripper_tol_ratio'],
                'grid_hz': cfg['grid_hz'],
            },
        },
    }
