"""跨通道根因分析: 哪里断了，是多路一起断（整机卡顿）、只有一路断（那一路设备），还是有规律地反复断

输入: 各路采集时间
输出: 人读 verdict 字符串 + 结构化关联事件、单路断档
时钟漂移／跳变不在这里查（2026-11-04 去掉：原来拿不同频率的话题互比，单路断档会被误报成时钟跳变），
由采集同步按每路“录包时间 − 采集时间”查。
"""
import numpy as np
from typing import Dict, List, Any, Optional, Iterable

from edc.algorithms.data_quality.shared.pause_windows import (
    DEFAULT_BENIGN_PAUSE_MAX_MS,
    DEFAULT_BENIGN_PAUSE_MIN_MS,
    DEFAULT_HARD_MAX_GAP_MS,
    detect_pause_windows,
    find_over_limit_gaps,
    span_in_windows,
)

GAP_MIN_MS = 20.0
CORR_GAP_MIN_MS = 100.0          # 跨通道关联事件最小空档下限，过滤 20-40ms 常规高频调度微抖动
CORR_WINDOW_MS = 100.0
CORR_MIN_FAMILIES = 3
PERIOD_MIN_GAPS = 8
PERIOD_CV_MAX = 0.35
REAL_STALL_MIN_GAP_S = 0.5       # 兼容名称；单次长间隔门槛，不证明采集丢失
REAL_STALL_MIN_EXCESS_S = 0.5    # 单通道估算间隔超额门槛
CORR_LONG_PEER_MIN_MS = 200.0    # 长断档聚类时，其他通道至少需达到的同量级断档下限
CORR_LONG_PEER_RATIO = 0.25      # 长断档聚类时，其他通道断档占最大断档的最低比例（封顶 500ms）
SINGLE_OVERLAP_TOL_S = 0.35      # 单路断档与多路停顿区间匹配时的边界滞后容差
SINGLE_OVERLAP_MIN_RATIO = 0.50  # 单路候选空档与多路停顿重叠达到该占比即归属该次多路停顿


def _channel_gap_evidence(ts) -> dict:
    """Observe one stream; a timestamp gap alone does not prove lost acquisition."""
    if len(ts) < 2:
        return {'long_gap': False, 'max_gap_s': 0.0, 'gap_excess_s': 0.0, 'events': []}
    dt = np.diff(np.asarray(ts, dtype=float))
    if not np.isfinite(ts).all() or np.any(dt < 0):
        raise ValueError('Root cause requires finite, nondecreasing timestamps')
    med = np.median(dt[dt > 0]) if len(dt[dt > 0]) > 0 else 0.033
    thr = max(2 * med, GAP_MIN_MS / 1000.0)
    indices = np.flatnonzero(dt > thr)
    gaps = dt[indices]
    if len(gaps) == 0:
        return {'long_gap': False, 'max_gap_s': 0.0, 'gap_excess_s': 0.0, 'events': []}
    gap_excess = float(sum(gaps - med))
    max_gap = float(max(gaps))
    is_real = max_gap >= REAL_STALL_MIN_GAP_S or gap_excess >= REAL_STALL_MIN_EXCESS_S
    return {'long_gap': bool(is_real), 'max_gap_s': max_gap, 'gap_excess_s': gap_excess,
            'typical_interval_s': float(med),
            'events': [{'before_index': int(i), 'after_index': int(i + 1),
                        'before_time_s': float(ts[i]), 'after_time_s': float(ts[i + 1]),
                        'gap_s': float(dt[i])} for i in indices]}


def _detect_real_stall(ts_map: dict) -> tuple:
    """Compatibility tuple: any long gap, largest gap, largest per-stream excess.

    Never sum the same outage across channels, or depend on dictionary order.
    The historical is_real_hole field denotes thresholded time evidence only.
    """
    rows = [_channel_gap_evidence(ts) for ts in ts_map.values()]
    return (any(row['long_gap'] for row in rows),
            max((row['max_gap_s'] for row in rows), default=0.0),
            max((row['gap_excess_s'] for row in rows), default=0.0))


def _benign_pause_events(correlated: List[dict],
                         channel_evidence: Dict[str, dict],
                         max_gap_ms: float = DEFAULT_BENIGN_PAUSE_MAX_MS) -> List[dict]:
    """Return correlated gap events carrying direct benign system-pause evidence.

    仅接受单次大规模同步停顿（>=8 路通道且 300ms <= max_gap <= 3000ms）；
    不再使用无时长上限的全局洗白规则，避免把子任务内卡顿或超 3s 断流误判为良性暂停。
    """
    if not correlated:
        return []

    BENIGN_MIN_CHANNELS = 8
    direct = []
    for event in correlated:
        involved_channels = len(event['gaps'])
        max_gap = event['max_gap_ms']
        if (involved_channels >= BENIGN_MIN_CHANNELS and
                DEFAULT_BENIGN_PAUSE_MIN_MS <= max_gap <= max_gap_ms):
            direct.append(event)
    return direct


def _event_span(event: dict) -> tuple[float, float]:
    return (
        min(float(g['time']) for g in event['gaps']),
        max(float(g['time']) + float(g['gap_s']) for g in event['gaps']),
    )


def _gap_covered_by_spans(start_s: float, end_s: float,
                          spans: List[tuple[float, float]],
                          tol_s: float = SINGLE_OVERLAP_TOL_S,
                          min_ratio: float = SINGLE_OVERLAP_MIN_RATIO) -> bool:
    """判断单个空档区间是否与任一多通道停顿/切换窗口显著重叠（如低频相机滞后百毫秒）。"""
    dur = end_s - start_s
    if dur <= 0 or not spans:
        return False
    for s_start, s_end in spans:
        raw_inter = min(end_s, s_end) - max(start_s, s_start)
        if raw_inter <= 0:
            continue
        if raw_inter / dur >= min_ratio:
            return True
        if start_s >= s_start - tol_s and end_s <= s_end + tol_s:
            return True
    return False


def _detect_benign_pauses(ts_map: Dict[str, List[float]],
                          correlated: List[dict],
                          channel_evidence: Dict[str, dict]) -> bool:
    """Compatibility wrapper for the previous boolean entry point."""
    return bool(_benign_pause_events(correlated, channel_evidence))


def analyze_root_cause(ts_map: Dict[str, List[float]],
                       drop_details: Optional[Dict[str, Any]] = None,
                       drop_ratio_low: float = 0.02,
                       drop_ratio_high: float = 0.10,
                       families: Optional[Dict[str, str]] = None,
                       cameras: Optional[Iterable[str]] = None,
                       declared_pause_windows: Optional[List[dict]] = None,
                       subtask_switches: Optional[List[dict]] = None,
                       max_pause_ms: float = DEFAULT_HARD_MAX_GAP_MS) -> dict:
    """跨通道 gap 关联分析 + span 验证 + 根因 verdict"""
    ts_map = dict(sorted(ts_map.items()))
    if families is not None and (not isinstance(families, dict)
            or any(name not in ts_map or not isinstance(value, str) or not value.strip()
                   for name, value in families.items())):
        raise ValueError('families must map input topics to nonempty source-group names')
    channel_evidence = {name: _channel_gap_evidence(ts) for name, ts in ts_map.items()}
    correlated = _find_correlated_gaps(ts_map, families)

    windows_in = declared_pause_windows if declared_pause_windows is not None else subtask_switches
    pause_info = detect_pause_windows(
        ts_map,
        cameras=cameras,
        declared_windows=windows_in,
        max_gap_ms=max_pause_ms,
    )
    benign_windows = pause_info["benign_windows"]
    exceeded_windows = pause_info["exceeded_windows"]
    over_limit_gaps = find_over_limit_gaps(ts_map, max_gap_ms=max_pause_ms)

    # 逐事件对照 benign_windows（<= 3.0s 合法切换或全机静默）：仅良性事件进 benign_events，
    # 子任务内卡顿或超 3.0s 事件进入 non_benign_long_correlated，绝不被其他良性切换洗白。
    benign_events = []
    non_benign_long_correlated = []
    for event in correlated:
        ev_start, ev_end = _event_span(event)
        if event['max_gap_ms'] <= max_pause_ms and span_in_windows(ev_start, ev_end, benign_windows, tolerance_s=0.35):
            benign_events.append(event)
        elif event['max_gap_ms'] >= REAL_STALL_MIN_GAP_S * 1000.0:
            non_benign_long_correlated.append(event)

    gap_patterns = _extract_gap_patterns(ts_map, benign_events, benign_windows=benign_windows)
    drop_summary = _summarize_drops(ts_map, drop_ratio_low, drop_ratio_high)
    is_real_hole, max_gap_s, gap_excess_s = _detect_real_stall(ts_map)

    # An unrelated long gap must not promote a short correlated event to a stall.
    correlated_series = {}
    for event in correlated:
        for gap in event['gaps']:
            correlated_series.setdefault(gap['topic'], []).append(gap)
    correlated_long = any(
        max(g['gap_s'] for g in gaps) >= REAL_STALL_MIN_GAP_S
        or sum(g['gap_s'] - channel_evidence[name]['typical_interval_s'] for g in gaps) >= REAL_STALL_MIN_EXCESS_S
        for name, gaps in correlated_series.items())
    # 只有这一路断了 0.5 秒以上、没有和其他来源一起断：是这一路设备自己的问题（2026-11-04 用户决定报出来）
    # 同步排除与多通道长停顿（>=0.5s）或已识别切换窗口显著重叠的低频滞后空档，消除把整机停录误报为单路的假阳性。
    together = {(g['topic'], g['before_index']) for event in correlated for g in event['gaps']}
    multi_channel_spans = [
        _event_span(event) for event in correlated
        if event['max_gap_ms'] >= REAL_STALL_MIN_GAP_S * 1000.0
    ]
    for win in benign_windows:
        multi_channel_spans.append((float(win['start_time']), float(win['end_time'])))
    for win in exceeded_windows:
        multi_channel_spans.append((float(win['start_time']), float(win['end_time'])))

    single_gaps = {
        name: [
            e for e in row['events']
            if e['gap_s'] >= REAL_STALL_MIN_GAP_S
            and (name, e['before_index']) not in together
            and not _gap_covered_by_spans(e['before_time_s'], e['after_time_s'], multi_channel_spans)
        ]
        for name, row in channel_evidence.items()
    }
    single_gaps = {name: events for name, events in single_gaps.items() if events}

    has_benign_pauses = bool(benign_events) and not non_benign_long_correlated and not over_limit_gaps

    verdict_parts = []
    if drop_details:
        verdict_parts.append(str(drop_details.get("verdict", "")))
    if over_limit_gaps:
        worst_s = over_limit_gaps[0]["gap_ms"] / 1000.0
        if exceeded_windows:
            kind_txt = "含声明停顿/切换超限" if pause_info["source"] == "declared_windows" else "含全机停顿超限"
        else:
            kind_txt = "通道断流超限"
        verdict_parts.append(f"存在超过 {max_pause_ms / 1000.0:g}s 上限的停顿/断流（{kind_txt}，最长 {worst_s:.2f}s）")
    if correlated:
        if correlated_long:
            verdict_parts.append(
                f"跨通道长间隔: {len(correlated)} 次关联事件；可能存在共同记录/发布中断，原因待确认"
            )
        else:
            verdict_parts.append(
                f"关联时间间隔异常: {len(correlated)} 次；仅凭时间戳不能确定丢帧或毛刺"
            )
    if is_real_hole:
        verdict_parts.append(f"检测到长间隔，最大{max_gap_s*1000:.0f}ms；各通道估算缺失时长最大≈{gap_excess_s:.1f}s")
    if single_gaps:
        verdict_parts.append(f"单路长间隔: {len(single_gaps)} 路，没有和其他来源一起断")
    if not verdict_parts:
        verdict_parts.append("未发现跨通道关联异常")

    return {
        "gap_patterns": gap_patterns,
        "correlated_gaps": correlated,
        "non_benign_correlated_gaps": non_benign_long_correlated,
        "benign_pause_windows": benign_windows,
        "exceeded_pause_windows": exceeded_windows,
        "pause_window_source": pause_info["source"],
        "over_limit_gaps": over_limit_gaps,
        "hard_max_gap_ms": max_pause_ms,
        "drop_summary": drop_summary,
        "single_gaps": single_gaps,
        "is_real_hole": is_real_hole,
        "max_gap_s": round(max_gap_s, 3),
        "gap_excess_s": round(gap_excess_s, 3),
        "correlated_is_real_hole": bool(correlated_long),
        "has_benign_pauses": has_benign_pauses,
        "channel_gap_evidence": channel_evidence,
        "gap_excess_aggregation": "max_per_channel_not_sum",
        "source_groups": {name: (families or {}).get(name, _sensor_family(name)) for name in ts_map},
        "source_group_basis": "explicit overrides or topic namespace; not proof of independent hardware",
        "verdict": "; ".join(verdict_parts),
    }


def _extract_gap_patterns(ts_map: Dict[str, List[float]],
                          benign_events: Optional[List[dict]] = None,
                          benign_windows: Optional[List[dict]] = None) -> Dict[str, dict]:
    benign_ranges = [
        (min(gap['time'] for gap in event['gaps']),
         max(gap['time'] + gap['gap_s'] for gap in event['gaps']))
        for event in (benign_events or [])
    ]
    for win in (benign_windows or []):
        benign_ranges.append((float(win['start_time']), float(win['end_time'])))
    patterns = {}
    for topic, ts in ts_map.items():
        if len(ts) < 2:
            continue
        dts = [(b - a) * 1000.0 for a, b in zip(ts, ts[1:])]
        positive = [d for d in dts if d > 0]
        if not positive:
            continue
        med = np.median(positive)
        gaps = [(i, d) for i, d in enumerate(dts) if d > max(2 * med, GAP_MIN_MS)]
        if not gaps:
            continue
        gap_intervals = []
        if len(gaps) >= 2:
            for i in range(1, len(gaps)):
                gap_intervals.append(gaps[i][0] - gaps[i - 1][0])
        periodic = False
        if len(gap_intervals) >= PERIOD_MIN_GAPS:
            cv = float(np.std(gap_intervals)) / max(float(np.mean(gap_intervals)), 1e-9)
            periodic = cv < PERIOD_CV_MAX
        unexplained_gap_count = sum(
            not any(start - 0.05 <= ts[i] and ts[i + 1] <= end + 0.05
                    for start, end in benign_ranges)
            for i, _ in gaps
        )
        patterns[topic] = {
            "gap_count": len(gaps),
            "max_gap_ms": round(max(g[1] for g in gaps), 2),
            "median_interval_ms": round(float(med), 2),
            "periodic": periodic,
            "unexplained_gap_count": unexplained_gap_count,
        }
    return patterns


def _find_correlated_gaps(ts_map: Dict[str, List[float]], families=None) -> List[dict]:
    all_gaps = []
    for topic, ts in ts_map.items():
        if len(ts) < 2:
            continue
        dts = [(b - a) * 1000.0 for a, b in zip(ts, ts[1:])]
        positive = [d for d in dts if d > 0]
        if not positive:
            continue
        med = np.median(positive)
        for i, d in enumerate(dts):
            if d > max(2 * med, CORR_GAP_MIN_MS):
                t = ts[i]
                family = (families or {}).get(topic, _sensor_family(topic))
                all_gaps.append({"topic": topic, "family": family, "time": t,
                                 "before_index": i, "after_index": i + 1,
                                 "gap_s": float(ts[i + 1] - ts[i]), "duration_ms": round(d, 2)})
    if not all_gaps:
        return []
    all_sorted = sorted(all_gaps, key=lambda x: (x["time"], x["topic"]))
    events = []
    long_min_ms = REAL_STALL_MIN_GAP_S * 1000.0

    def _emit_cluster(members: List[dict]) -> None:
        fams = sorted({g["family"] for g in members})
        if len(fams) >= CORR_MIN_FAMILIES:
            events.append({
                "time": round(members[0]["time"], 3),
                "duration_ms": round(members[-1]["time"] - members[0]["time"], 3) * 1000,
                "families": fams,
                "max_gap_ms": max(g['duration_ms'] for g in members),
                "gaps": members,
            })

    i = 0
    while i < len(all_sorted):
        cluster = [all_sorted[i]]
        j = i + 1
        while j < len(all_sorted) and all_sorted[j]["time"] - cluster[0]["time"] < CORR_WINDOW_MS / 1000.0:
            cluster.append(all_sorted[j])
            j += 1
        max_d = max(g["duration_ms"] for g in cluster)
        if max_d >= long_min_ms:
            # 长断档（>=500ms）不能被普通 20-30ms 调度微抖动“凑单”吞进跨通道事件：
            # 只有同量级断档本身覆盖 >=3 类来源时才成跨通道长停顿，否则长断档留给 single_gaps。
            peer_min_ms = min(long_min_ms, max(CORR_LONG_PEER_MIN_MS, CORR_LONG_PEER_RATIO * max_d))
            long_members = [g for g in cluster if g["duration_ms"] >= peer_min_ms]
            short_members = [g for g in cluster if g["duration_ms"] < peer_min_ms]
            if len({g["family"] for g in long_members}) >= CORR_MIN_FAMILIES:
                _emit_cluster(long_members)
            elif len({g["family"] for g in short_members}) >= CORR_MIN_FAMILIES:
                _emit_cluster(short_members)
        else:
            _emit_cluster(cluster)
        i = j
    return events


def _sensor_family(topic: str) -> str:
    parts = topic.strip('/').split('/')
    return parts[0] if len(parts) >= 2 else topic


def _summarize_drops(ts_map: Dict[str, List[float]],
                     low: float, high: float) -> Dict[str, dict]:
    summary = {}
    for topic, ts in ts_map.items():
        if len(ts) < 2:
            continue
        dts = [(b - a) * 1000.0 for a, b in zip(ts, ts[1:])]
        positive = [d for d in dts if d > 0]
        if not positive:
            continue
        med = np.median(positive)
        gaps = [d for d in dts if d > max(2 * med, GAP_MIN_MS)]
        lost = sum(max(0, round(d / med) - 1) for d in gaps)
        ratio = lost / len(dts) if dts else 0
        level = "error" if ratio >= high else ("warning" if ratio > low else "pass")
        if level != "pass":
            summary[topic] = {"drop_ratio": round(ratio, 4), "lost_frames": lost, "estimate_only": True,
                              "gap_count": len(gaps), "level": level}
    return summary
