"""模块: 根因分析，框架通过 assess 调用（algorithm.py）。"""
from edc.algorithms.data_quality.shared.attribution import format_report
from edc.algorithms.data_quality.shared.pause_windows import DEFAULT_HARD_MAX_GAP_MS
from edc.algorithms.data_quality.shared.quality_reporter import to_grade, normalize_weights
from edc.algorithms.data_quality.algorithms.Root_Cause.root_cause import analyze_root_cause

RC_DEFAULTS = {"跨通道Stall": 0.40, "单路断档": 0.30, "周期性丢帧": 0.30}


def _fmt_gap_ms(ms):
    return f'{ms / 1000:.1f} 秒' if ms >= 1000 else f'{ms:.0f} ms'


def _merged_stall_spans(correlated):
    """Merge overlapping correlated events into [(start_s, end_s, max_gap_ms)]."""
    merged = []
    for a, b, longest in sorted(
        (min(g['time'] for g in e['gaps']), max(g['time'] + g['gap_s'] for g in e['gaps']), e['max_gap_ms'])
        for e in correlated
    ):
        if merged and a <= merged[-1][1]:
            merged[-1] = [merged[-1][0], max(merged[-1][1], b), max(merged[-1][2], longest)]
        else:
            merged.append([a, b, longest])
    return merged


def stall_spans(correlated, start, limit=3):
    """关联事件按时间合并，按断档时长挑出最严重的前 limit 段，写成“第几秒到第几秒”，从录制开始算。"""
    merged = _merged_stall_spans(correlated)
    if limit is not None and len(merged) > limit:
        top = sorted(merged, key=lambda x: (-x[2], x[0]))[:limit]
        top.sort(key=lambda x: x[0])
    else:
        top = merged
    return [f'第 {a - start:.1f}–{b - start:.1f} 秒（最长断 {_fmt_gap_ms(longest)}）' for a, b, longest in top]


def assess(ts_map: dict, weights: dict = None, families: dict = None,
           cameras=None, declared_pause_windows=None, subtask_switches=None,
           max_pause_ms: float = DEFAULT_HARD_MAX_GAP_MS) -> dict:
    import math
    if not math.isfinite(max_pause_ms) or max_pause_ms <= 0:
        raise ValueError('max_pause_ms must be a positive finite number')
    if sum(len(values) >= 2 for values in ts_map.values()) < 2:
        from edc.data.ir.metadata import IRNotProvided
        from edc.data.readers.base import make_ir_report
        report = make_ir_report('根因分析', 'root_cause', IRNotProvided('至少两路有间隔样本的时间轴', 'timestamps'))
        report['assessment_complete'] = False
        return report
    rc_weights, rc_warns = normalize_weights(RC_DEFAULTS, weights, "根因分析")

    windows_in = declared_pause_windows if declared_pause_windows is not None else subtask_switches
    result = analyze_root_cause(
        ts_map,
        families=families,
        cameras=cameras,
        declared_pause_windows=windows_in,
        max_pause_ms=max_pause_ms,
    )
    correlated = result["correlated_gaps"]
    non_benign = result.get("non_benign_correlated_gaps") or []
    over_limit_gaps = result.get("over_limit_gaps") or []
    exceeded_windows = result.get("exceeded_pause_windows") or []
    gap_patterns = result["gap_patterns"]
    single = result["single_gaps"]
    start = min(ts[0] for ts in ts_map.values() if len(ts))
    limit_s = max_pause_ms / 1000.0

    correlated_over_limit = any(e['max_gap_ms'] > max_pause_ms for e in correlated)
    single_over_limit = any(
        e['gap_s'] * 1000.0 > max_pause_ms
        for events in single.values() for e in events
    )

    pause_source = result.get("pause_window_source")
    stall_count = len(correlated)
    if correlated_over_limit or (over_limit_gaps and not single_over_limit):
        stall_score = 0.0
        target_events = [e for e in correlated if e['max_gap_ms'] > max_pause_ms] or non_benign or correlated
        worst_ms = over_limit_gaps[0]['gap_ms'] if over_limit_gaps else max(e['max_gap_ms'] for e in target_events)
        if exceeded_windows:
            kind_txt = "含声明停顿/切换超限" if pause_source == "declared_windows" else "含全机停顿超限"
        else:
            kind_txt = "跨通道断流超限"
        over_topics = list(dict.fromkeys(g['topic'] for g in over_limit_gaps if g.get('topic')))
        ch_txt = (
            '，涉及 ' + '、'.join(over_topics[:4]) + (f' 等 {len(over_topics)} 路' if len(over_topics) > 4 else '')
            if over_topics else ''
        )
        if target_events:
            spans = stall_spans(target_events, start, limit=3)
            stall_raw = f"停顿/断流超过 {limit_s:g} 秒上限（{kind_txt}，最长 {_fmt_gap_ms(worst_ms)}{ch_txt}），判不合格；发生于：{'、'.join(spans)}"
        else:
            top = over_limit_gaps[0]
            stall_raw = (f"停顿/断流超过 {limit_s:g} 秒上限（{kind_txt}，最长 {_fmt_gap_ms(worst_ms)}{ch_txt}，"
                         f"如 {top['topic']} 第 {top['start_time'] - start:.1f}–{top['end_time'] - start:.1f} 秒），判不合格")
    elif stall_count > 0:
        is_benign_pause = result.get("has_benign_pauses", False)

        if result.get("correlated_is_real_hole"):
            if is_benign_pause:
                largest = max(event['max_gap_ms'] for event in correlated)
                total_spans = len(_merged_stall_spans(correlated))
                spans = stall_spans(correlated, start, limit=3)
                span_label = f'最长 {len(spans)} 处：' if total_spans > len(spans) else '发生于：'
                span_count_text = f'（共 {stall_count} 次/{total_spans} 段，最大 {_fmt_gap_ms(largest)}）' if total_spans != stall_count else f'（共 {stall_count} 次，最大 {_fmt_gap_ms(largest)}）'
                stall_score = 85.0
                pause_desc = "系统级暂停（声明停顿/切换区间）" if pause_source == "declared_windows" else "系统级暂停"
                stall_raw = f"跨通道长间隔{span_count_text}，已识别为{pause_desc}并降权；{span_label}{'、'.join(spans)}"
            else:
                focus = non_benign or correlated
                largest = max(event['max_gap_ms'] for event in focus)
                total_spans = len(_merged_stall_spans(focus))
                spans = stall_spans(focus, start, limit=3)
                span_label = f'最长 {len(spans)} 处：' if total_spans > len(spans) else '发生于：'
                span_count_text = f'（共 {len(focus)} 次/{total_spans} 段，最大 {_fmt_gap_ms(largest)}）' if total_spans != len(focus) else f'（共 {len(focus)} 次，最大 {_fmt_gap_ms(largest)}）'
                stall_score = 60.0
                non_benign_desc = (
                    "落在声明停顿/切换区间之外（可能为运行中卡顿或丢帧）"
                    if pause_source == "declared_windows"
                    else "非良性系统停顿（可能为运行中卡顿或丢帧）"
                )
                stall_raw = f"跨通道长间隔{span_count_text}，{non_benign_desc}，需人工复核；{span_label}{'、'.join(spans)}"
        else:
            stall_score = 70.0
            stall_raw = f"关联时间间隔异常: {stall_count}次；不能据此排除丢帧"
    else:
        stall_score = 100.0
        stall_raw = "未发现至少三类消息源分组的关联空档"

    single_score = 0.0 if single_over_limit else (70.0 if single else 100.0)
    if single:
        single_flat = sorted(
            ((name, e) for name, events in single.items() for e in events),
            key=lambda item: (-item[1]['gap_s'], item[1]['before_time_s']),
        )
        shown_single = [
            f"{name} 第 {e['before_time_s'] - start:.1f}–{e['after_time_s'] - start:.1f} 秒（断 {_fmt_gap_ms(e['gap_s'] * 1000)}）"
            for name, e in single_flat[:3]
        ]
        extra_single = f"等共 {len(single_flat)} 处" if len(single_flat) > 3 else ""
        if single_over_limit:
            single_raw = f"单路断流超过 {limit_s:g} 秒上限，判不合格：" + '；'.join(shown_single) + extra_single
        else:
            single_raw = "只有一路中断、其他来源没有一起断：" + '；'.join(shown_single) + extra_single
    else:
        single_raw = "没有单独一路中断 0.5 秒以上"

    periodic = {
        name: pattern for name, pattern in gap_patterns.items() if pattern.get("periodic")
    }
    unexplained = {
        name: pattern for name, pattern in periodic.items()
        if pattern.get("unexplained_gap_count", pattern.get("gap_count", 1)) > 0
    }
    if unexplained:
        periodic_score = 0.0
        ordered = sorted(
            unexplained.items(),
            key=lambda kv: (
                -kv[1].get("unexplained_gap_count", kv[1].get("gap_count", 0)),
                -kv[1].get("max_gap_ms", 0.0),
                kv[0],
            ),
        )
        detail_parts = [
            f"{name}（未解释{p.get('unexplained_gap_count', p.get('gap_count', 0))}/{p.get('gap_count', 0)}次，"
            f"中位间隔{p.get('median_interval_ms', 0.0):.1f}ms，最大间隔{p.get('max_gap_ms', 0.0):.1f}ms）"
            for name, p in ordered
        ]
        periodic_raw = (
            f"periodic={len(periodic)}个通道，"
            f"其中{len(unexplained)}个存在无法被良性暂停解释的周期性间隔："
            + "；".join(detail_parts)
        )
    elif periodic:
        periodic_score = 100.0
        periodic_raw = (
            f"periodic={len(periodic)}个通道；"
            "周期性间隔均落在良性暂停窗口内，不按周期性丢帧熔断"
        )
    else:
        periodic_score = 100.0
        periodic_raw = "未发现周期性间隔异常"

    def sub(name, score, raw):
        return {"name": name, "weight": rc_weights[name], "passed": score == 100, "score": score,
                "gap": round(100 - score, 1), "weighted_gap": round((100 - score) * rc_weights[name], 1),
                "raw_value": raw, "direction": "binary", "t_min": 1.0, "t_max": 0.0, "current_value": score,
                "details": [], "grade": to_grade(score)}
    subs = [sub("跨通道Stall", stall_score, stall_raw), sub("单路断档", single_score, single_raw),
            sub("周期性丢帧", periodic_score, periodic_raw)]
    any_zero = any(s["score"] == 0 for s in subs)
    total = 0 if any_zero else round(sum(s["score"] * s["weight"] for s in subs), 1)
    passed = not any_zero

    module = {
        "name": "根因分析", "module_key": "root_cause", "max_score": 100,
        "total_score": total, "passed": passed, "sub_indicators": subs,
        "warnings": rc_warns, "grade": to_grade(total),
        "threshold_profile": {"thresholds": dict(RC_DEFAULTS)},
    }
    report = format_report(module, threshold=85.0)
    if single and report["verdict"] == "ACCEPTABLE":
        report["verdict"] = "NEEDS_REVIEW"  # 单路断档是那一路设备的问题：判复核，人看视频（2026-11-04 用户决定）
    report["root_cause"] = {**result, "start_time_s": float(start)}
    report["assessment_complete"] = True
    report["method_version"] = "root_cause_per_channel_pause_v4"
    report["limitations"] = ["Timestamp gap correlations are hypotheses, not proof of physical root cause"]
    report['warnings'].extend(
        f"{name}: 检测到长间隔，最大{row['max_gap_s']*1000:.3f}ms；时间证据不能确定物理根因"
        for name, row in result['channel_gap_evidence'].items() if row['long_gap'])
    return report
