"""多通道停顿窗口与超限断流检测（纯函数层）。

Check_Timestamp 与 Root_Cause 各自独立调用本模块，保持算法间零耦合、格式无关：
- 主路径：消费 IR metadata['declared_pause_windows']（由配置声明的停顿/分段标记或数据集元数据提供），
  仅豁免落在声明区间内且传感器实际断流 <= max_gap_ms（默认 3.0s）的停顿；区间外的任何卡顿绝不豁免。
- 兜底路径：无外部声明停顿区间时，要求相机与非相机通道同步停录（全机静默）且 <= max_gap_ms。
- 硬上限：凡任意传感器实际断流 > max_gap_ms（含声明停顿区间超限），由 find_over_limit_gaps 统一标出。
"""
from __future__ import annotations

import math
from statistics import median
from typing import Any, Iterable, Mapping, Sequence

DEFAULT_BENIGN_PAUSE_MIN_MS = 300.0
DEFAULT_BENIGN_PAUSE_MAX_MS = 3000.0
DEFAULT_HARD_MAX_GAP_MS = 3000.0
DEFAULT_CORRELATION_WINDOW_MS = 100.0
DEFAULT_SWITCH_BOUNDARY_TOL_S = 0.35
DEFAULT_DROP_GAP_MIN_MS = 20.0


def align_declared_pause_windows(
    declared_windows: Sequence[Mapping[str, Any]] | None,
    diagnosis: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]] | None:
    """将录包时钟（container time）下的外部声明停顿/切换区间对齐到评分时间轴。

    正常同一时钟（偏差 < 500ms）原样返回；若存在固定时钟偏移，则按最大时钟组
    的 record_minus_header 偏差平移，使声明区间与 ts_map 处于同一时间轴。
    """
    if declared_windows is None:
        return None
    windows = [dict(sw) for sw in declared_windows]
    if not windows or not diagnosis:
        return windows
    groups = diagnosis.get("groups") or []
    if not groups:
        return windows
    largest = max(groups, key=lambda g: len(g.get("channels") or ()))
    rng = largest.get("record_minus_header_range_ms") or ()
    ref_ms = float(rng[0]) if rng else float(largest.get("record_minus_header_ms", 0.0) or 0.0)
    if abs(ref_ms) < 500.0:
        return windows
    offset_s = -ref_ms / 1000.0
    for sw in windows:
        sw["start_time"] = float(sw["start_time"]) + offset_s
        sw["end_time"] = float(sw["end_time"]) + offset_s
    return windows


# 向后兼容别名
align_subtask_switches = align_declared_pause_windows


def _collect_channel_gaps(
    ts_map: Mapping[str, Sequence[float]],
    min_gap_ms: float,
) -> tuple[list[dict[str, Any]], list[str]]:
    """收集所有通道中满足 dt >= min_gap_ms 且显著超出自身中位间隔的断流事件。"""
    all_gaps: list[dict[str, Any]] = []
    active_topics: list[str] = []
    for topic, timestamps in sorted(ts_map.items()):
        if len(timestamps) < 2:
            continue
        dts = [(b - a) * 1000.0 for a, b in zip(timestamps, timestamps[1:])]
        positive = [dt for dt in dts if dt > 0]
        if not positive:
            continue
        active_topics.append(topic)
        med = median(positive)
        gap_threshold = max(2.0 * med, DEFAULT_DROP_GAP_MIN_MS)
        for i, dt in enumerate(dts):
            if dt >= min_gap_ms and dt > gap_threshold:
                all_gaps.append({
                    "topic": topic,
                    "start_time": float(timestamps[i]),
                    "end_time": float(timestamps[i + 1]),
                    "gap_ms": float(dt),
                    "index": i,
                })
    all_gaps.sort(key=lambda g: (g["start_time"], g["topic"]))
    return all_gaps, active_topics


def find_over_limit_gaps(
    ts_map: Mapping[str, Sequence[float]],
    max_gap_ms: float = DEFAULT_HARD_MAX_GAP_MS,
) -> list[dict[str, Any]]:
    """找出任意通道实际断流超过 max_gap_ms（默认 3000ms）的事件，按断流时长降序返回。"""
    over: list[dict[str, Any]] = []
    for topic, timestamps in sorted(ts_map.items()):
        if len(timestamps) < 2:
            continue
        dts = [(b - a) * 1000.0 for a, b in zip(timestamps, timestamps[1:])]
        positive = [dt for dt in dts if dt > 0]
        if not positive:
            continue
        med = median(positive)
        gap_threshold = max(2.0 * med, DEFAULT_DROP_GAP_MIN_MS)
        for i, dt in enumerate(dts):
            if dt > max_gap_ms and dt > gap_threshold:
                over.append({
                    "topic": topic,
                    "start_time": float(timestamps[i]),
                    "end_time": float(timestamps[i + 1]),
                    "gap_ms": round(float(dt), 2),
                    "before_index": i,
                })
    over.sort(key=lambda g: (-g["gap_ms"], g["start_time"], g["topic"]))
    return over


def detect_pause_windows(
    ts_map: Mapping[str, Sequence[float]],
    cameras: Iterable[str] | None = None,
    declared_windows: Sequence[Mapping[str, Any]] | None = None,
    *,
    subtask_switches: Sequence[Mapping[str, Any]] | None = None,
    min_channels: int = 4,
    min_gap_ms: float = DEFAULT_BENIGN_PAUSE_MIN_MS,
    max_gap_ms: float = DEFAULT_BENIGN_PAUSE_MAX_MS,
    correlation_window_ms: float = DEFAULT_CORRELATION_WINDOW_MS,
    min_channel_ratio: float = 0.5,
    switch_tolerance_s: float = DEFAULT_SWITCH_BOUNDARY_TOL_S,
) -> dict[str, Any]:
    """检测良性停顿窗口（<= max_gap_ms）与超限停顿窗口（> max_gap_ms）。

    Returns:
        {
            "benign_windows": [...],
            "exceeded_windows": [...],
            "source": "declared_windows" | "fallback_silence",
        }
    """
    if declared_windows is None and subtask_switches is not None:
        declared_windows = subtask_switches
    all_gaps, active_topics = _collect_channel_gaps(ts_map, min_gap_ms=min_gap_ms)

    # ── 主路径：已提供外部声明停顿/切换区间（IR metadata['declared_pause_windows']） ──
    if declared_windows is not None:
        benign: list[dict[str, Any]] = []
        exceeded: list[dict[str, Any]] = []
        if not declared_windows or not all_gaps:
            return {"benign_windows": benign, "exceeded_windows": exceeded, "source": "declared_windows"}

        for sw in declared_windows:
            sw_start = float(sw["start_time"])
            sw_end = float(sw["end_time"])
            if sw_end < sw_start:
                continue
            matched = [
                g for g in all_gaps
                if g["start_time"] >= sw_start - switch_tolerance_s
                and g["end_time"] <= sw_end + switch_tolerance_s
            ]
            affected_topics = {g["topic"] for g in matched}
            if len(affected_topics) < 2:
                continue
            actual_max_gap_ms = max(g["gap_ms"] for g in matched)
            declared_gap_ms = max(0.0, (sw_end - sw_start) * 1000.0)
            window = {
                "start_time": min(g["start_time"] for g in matched),
                "end_time": max(g["end_time"] for g in matched),
                "declared_start_time": sw_start,
                "declared_end_time": sw_end,
                "affected_channels": len(affected_topics),
                "max_gap_ms": round(float(actual_max_gap_ms), 2),
                "declared_gap_ms": round(float(declared_gap_ms), 2),
                "from_label": str(sw.get("from_label") or sw.get("from_subtask") or ""),
                "to_label": str(sw.get("to_label") or sw.get("to_subtask") or ""),
                "source": str(sw.get("source") or "declared_windows"),
            }
            if actual_max_gap_ms <= max_gap_ms:
                benign.append(window)
            else:
                exceeded.append(window)
        return {"benign_windows": benign, "exceeded_windows": exceeded, "source": "declared_windows"}

    # ── 兜底路径：无子任务切换元数据 → 要求全机同步停录（相机 + 非相机） ──
    benign = []
    exceeded = []
    if not all_gaps or len(active_topics) < 2:
        return {"benign_windows": benign, "exceeded_windows": exceeded, "source": "fallback_silence"}

    cam_set = set(cameras) if cameras is not None else None
    active_cams = {t for t in active_topics if cam_set is not None and t in cam_set}
    active_non_cams = {t for t in active_topics if cam_set is not None and t not in cam_set}
    require_both_groups = bool(active_cams and active_non_cams)
    effective_min = min(min_channels, len(active_topics))
    required_channels = max(effective_min, math.ceil(len(active_topics) * min_channel_ratio))

    i = 0
    while i < len(all_gaps):
        cluster = [all_gaps[i]]
        j = i + 1
        cluster_start = all_gaps[i]["start_time"]
        cluster_end = all_gaps[i]["end_time"]
        while j < len(all_gaps):
            gap = all_gaps[j]
            if gap["start_time"] <= cluster_end + correlation_window_ms / 1000.0:
                cluster.append(gap)
                cluster_end = max(cluster_end, gap["end_time"])
                j += 1
            else:
                break

        affected_topics = {g["topic"] for g in cluster}
        if len(affected_topics) >= required_channels:
            both_silent = True
            if require_both_groups:
                hit_cams = affected_topics & active_cams
                hit_non_cams = affected_topics & active_non_cams
                both_silent = (
                    len(hit_cams) >= math.ceil(len(active_cams) * 0.5)
                    and len(hit_non_cams) >= math.ceil(len(active_non_cams) * 0.5)
                )
            if both_silent:
                actual_max_gap_ms = max(g["gap_ms"] for g in cluster)
                window = {
                    "start_time": float(cluster_start),
                    "end_time": float(cluster_end),
                    "affected_channels": len(affected_topics),
                    "max_gap_ms": round(float(actual_max_gap_ms), 2),
                    "source": "fallback_silence",
                }
                if actual_max_gap_ms <= max_gap_ms:
                    benign.append(window)
                else:
                    exceeded.append(window)
        i = j

    return {"benign_windows": benign, "exceeded_windows": exceeded, "source": "fallback_silence"}


def span_in_windows(
    start_ts: float,
    end_ts: float,
    windows: Sequence[Mapping[str, Any]] | None,
    tolerance_s: float = 0.05,
) -> bool:
    """判断区间 [start_ts, end_ts] 是否完全落在任一窗口（带容差）内。"""
    if not windows:
        return False
    return any(
        float(w["start_time"]) - tolerance_s <= start_ts
        and end_ts <= float(w["end_time"]) + tolerance_s
        for w in windows
    )
