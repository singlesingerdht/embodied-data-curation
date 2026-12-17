"""时间异常归因：把本算法的报告翻成统一检查项 Item（edc.algorithms.base）；各算法共用的规则在 data_quality/shared/verdicts.py。"""


from edc.algorithms.data_quality.shared.verdicts import (
    channel_full as _channel_full,
    channel_short as _channel_short,
    format_channel_brief,
    format_over_limit_channels,
    format_over_limit_note,
)
from .method import _fmt_gap_ms, _merged_stall_spans, stall_spans

GUIDE = '看所列时刻附近各路数据是否同时缺失：同时缺失说明整机卡顿，只缺一路说明是那一路设备的问题。'  # Shown above this algorithm's problems in the report.


def _unexplained_periodic(report):
    """Return [(channel, pattern)] for unexplained periodic gap channels, worst first."""
    patterns = (report.get('root_cause') or {}).get('gap_patterns') or {}
    found = [
        (name, pattern)
        for name, pattern in patterns.items()
        if isinstance(pattern, dict)
        and pattern.get('periodic')
        and pattern.get('unexplained_gap_count', pattern.get('gap_count', 1)) > 0
    ]
    found.sort(key=lambda kv: (
        -kv[1].get('unexplained_gap_count', kv[1].get('gap_count', 0)),
        -kv[1].get('max_gap_ms', 0.0),
        kv[0],
    ))
    return found


def _total_channels(report, rc):
    included = (report.get('timestamp_scope') or {}).get('included_topics')
    if included:
        return len(included)
    ev = rc.get('channel_gap_evidence') or {}
    return len(ev) if ev else None


def _infer_start(rc):
    start = rc.get('start_time_s')
    if start is not None:
        return float(start)
    candidates = []
    for e in rc.get('correlated_gaps') or []:
        for g in e.get('gaps') or []:
            if g.get('time') is not None:
                candidates.append(float(g['time']))
    for events in (rc.get('single_gaps') or {}).values():
        for e in events or []:
            if e.get('before_time_s') is not None:
                candidates.append(float(e['before_time_s']))
    for row in (rc.get('channel_gap_evidence') or {}).values():
        for e in row.get('events') or []:
            if e.get('before_time_s') is not None:
                candidates.append(float(e['before_time_s']))
    return min(candidates) if candidates else 0.0


def _format_single_gaps(rc, labels):
    single = rc.get('single_gaps') or {}
    if not single:
        return ''
    start = _infer_start(rc)
    limit_ms = float(rc.get('hard_max_gap_ms') or 3000.0)
    limit_s = limit_ms / 1000.0
    by_ch = []
    total_events = 0
    over_limit = False
    for ch, events in single.items():
        if not events:
            continue
        ordered = sorted(events, key=lambda e: (-e.get('gap_s', 0.0), e.get('before_time_s', 0.0)))
        worst_s = float(ordered[0].get('gap_s', 0.0) or 0.0)
        if worst_s * 1000.0 > limit_ms:
            over_limit = True
        total_events += len(ordered)
        by_ch.append((ch, ordered, worst_s))
    if not by_ch:
        return ''
    by_ch.sort(key=lambda item: (-item[2], item[0]))
    head = (
        f"单路断流超过 {limit_s:g} 秒上限（其余通道未同时中断）"
        if over_limit
        else "单路中断（其余通道未同时中断）"
    )
    if len(by_ch) == 1:
        ch, ordered, _ = by_ch[0]
        spans = [
            f"第 {e['before_time_s'] - start:.1f}–{e['after_time_s'] - start:.1f} 秒"
            f"（断 {_fmt_gap_ms(e['gap_s'] * 1000)}）"
            for e in ordered[:3]
        ]
        more = f'等共 {len(ordered)} 处' if len(ordered) > 3 else ''
        return f"{head}：{_channel_full(ch, labels)} {'、'.join(spans)}{more}"
    shown = []
    for ch, ordered, _ in by_ch[:4]:
        top = ordered[0]
        cnt = f'，共 {len(ordered)} 处' if len(ordered) > 1 else ''
        shown.append(
            f"{_channel_full(ch, labels)} 第 {top['before_time_s'] - start:.1f}–{top['after_time_s'] - start:.1f} 秒"
            f"（断 {_fmt_gap_ms(top['gap_s'] * 1000)}{cnt}）"
        )
    more = f'等共 {len(by_ch)} 路/{total_events} 处' if len(by_ch) > 4 else ''
    return f"{head}，共 {len(by_ch)} 路：{'；'.join(shown)}{more}"


def _correlated_topics(events):
    """Collect unique topics in correlated events, ordered by each topic's max gap desc."""
    best = {}
    for event in events or []:
        for g in event.get('gaps') or []:
            topic = g.get('topic')
            if not topic:
                continue
            gap_ms = float(g.get('duration_ms') or (g.get('gap_s', 0.0) * 1000.0) or 0.0)
            if topic not in best or gap_ms > best[topic]:
                best[topic] = gap_ms
    return [t for t, _ in sorted(best.items(), key=lambda kv: (-kv[1], kv[0]))]


def _format_cross_channel(rc, has_periodic, labels=None, total_channels=None):
    correlated = rc.get('correlated_gaps') or []
    over = rc.get('over_limit_gaps') or []
    limit_ms = float(rc.get('hard_max_gap_ms') or 3000.0)
    limit_s = limit_ms / 1000.0
    exceeded = rc.get('exceeded_pause_windows') or []
    non_benign = rc.get('non_benign_correlated_gaps') or []

    pause_source = rc.get('pause_window_source')
    if over and (any(e.get('max_gap_ms', 0.0) > limit_ms for e in correlated) or not (rc.get('single_gaps') or {})):
        worst_ms = max(g.get('gap_ms', 0.0) for g in over)
        if exceeded:
            kind = '含声明停顿/切换超限' if pause_source == 'declared_windows' else '含全机停顿超限'
        else:
            kind = '跨通道断流超限'
        ch_summary = format_over_limit_channels(over, labels, total_channels=total_channels)
        ch_part = f'，{ch_summary}' if ch_summary else ''
        focus = [e for e in correlated if e.get('max_gap_ms', 0.0) > limit_ms] or non_benign or correlated
        start = _infer_start(rc)
        if focus:
            spans = stall_spans(focus, start, limit=3)
            return f"停顿/断流超过 {limit_s:g} 秒上限（{kind}，最长 {_fmt_gap_ms(worst_ms)}）{ch_part}，判不合格；发生于：{'、'.join(spans)}"
        return f"停顿/断流超过 {limit_s:g} 秒上限（{kind}，最长 {_fmt_gap_ms(worst_ms)}）{ch_part}，判不合格"

    if not correlated:
        return ''
    n_events = len(correlated)
    if not rc.get('correlated_is_real_hole'):
        return f'多路关联时间间隔异常（共 {n_events} 次，不能据此排除丢帧）'
    benign = bool(rc.get('has_benign_pauses'))
    focus = correlated if benign else (non_benign or correlated)
    largest = max(e.get('max_gap_ms', 0.0) for e in focus)
    if has_periodic and benign:
        return f'另检测到 {n_events} 次多路同步长间隔（最大 {_fmt_gap_ms(largest)}，已识别为系统级暂停并降权）'
    merged = _merged_stall_spans(focus)
    start = _infer_start(rc)
    spans = stall_spans(focus, start, limit=3)
    n_spans = len(merged)
    n_focus = len(focus)
    count_txt = f'共 {n_focus} 次/{n_spans} 段' if n_spans != n_focus else f'共 {n_focus} 次'
    ch_brief = format_channel_brief(_correlated_topics(focus), labels, total_channels=total_channels)
    ch_part = f'，涉及 {ch_brief}' if ch_brief else ''
    if benign:
        status = (
            '已识别为系统级暂停（声明停顿/切换区间）并降权'
            if pause_source == 'declared_windows'
            else '已识别为系统级暂停并降权'
        )
    else:
        status = (
            '落在声明停顿/切换区间之外（可能为运行中卡顿或丢帧），需复核'
            if pause_source == 'declared_windows'
            else '非良性系统停顿（可能为运行中卡顿或丢帧），需复核'
        )
    span_prefix = f'最长 {len(spans)} 处：' if n_spans > len(spans) else '发生于：'
    return f"跨通道长间隔（{count_txt}，最大 {_fmt_gap_ms(largest)}{ch_part}），{status}；{span_prefix}{'、'.join(spans)}"


def explain(report, labels):
    subs = {s.get('name'): s for s in report.get('sub_indicators') or []}
    rc = report.get('root_cause') or {}
    parts = []
    has_periodic = False

    # 1. 最严重的周期性丢帧放最前，避免被次要的跨通道暂停淹没
    s_per = subs.get('周期性丢帧')
    if s_per and s_per.get('score') is not None and s_per['score'] < 100:
        unexplained = _unexplained_periodic(report)
        if unexplained:
            has_periodic = True
            details = '；'.join(
                f"{_channel_full(ch, labels)}：未解释 "
                f"{p.get('unexplained_gap_count', p.get('gap_count', 0))}/{p.get('gap_count', 0)} 次，"
                f"中位间隔 {p.get('median_interval_ms', 0.0):.1f} ms，"
                f"最大间隔 {p.get('max_gap_ms', 0.0):.1f} ms"
                for ch, p in unexplained
            )
            parts.append(
                f"周期性丢帧（共 {len(unexplained)} 路存在无法被良性暂停解释的周期性间隔）：{details}"
            )
        else:
            parts.append(s_per['raw_value'])

    # 2. 单路断档
    s_single = subs.get('单路断档')
    if s_single and s_single.get('score') is not None and s_single['score'] < 100:
        formatted = _format_single_gaps(rc, labels)
        parts.append(formatted or s_single['raw_value'])

    # 3. 跨通道长间隔（只列最严重的 3 处，绝不铺满几十个碎片区间）
    s_stall = subs.get('跨通道Stall')
    if s_stall and s_stall.get('score') is not None and s_stall['score'] < 100:
        formatted = _format_cross_channel(rc, has_periodic, labels, total_channels=_total_channels(report, rc))
        parts.append(formatted or s_stall['raw_value'])

    return '；'.join(parts)


def note(reports, items, labels, common):
    merged = {}
    for report in reports:
        for ch, pattern in _unexplained_periodic(report):
            prev = merged.get(ch)
            if prev is None or (
                pattern.get('unexplained_gap_count', pattern.get('gap_count', 0)),
                pattern.get('max_gap_ms', 0.0),
            ) > (
                prev.get('unexplained_gap_count', prev.get('gap_count', 0)),
                prev.get('max_gap_ms', 0.0),
            ):
                merged[ch] = pattern
    if not merged:
        over_pair = next(((r, r.get('root_cause') or {}) for r in reports
                          if (r.get('root_cause') or {}).get('over_limit_gaps')), None)
        if over_pair:
            over_rep, over_rc = over_pair
            over = over_rc['over_limit_gaps']
            limit_s = float(over_rc.get('hard_max_gap_ms') or 3000.0) / 1000.0
            summary = format_over_limit_note(
                over, limit_s, labels, total_channels=_total_channels(over_rep, over_rc)
            )
            return '；'.join(filter(None, [summary, common]))
        single_best = {}
        for report in reports:
            for ch, events in ((report.get('root_cause') or {}).get('single_gaps') or {}).items():
                if not events:
                    continue
                worst_s = max(float(e.get('gap_s', 0.0) or 0.0) for e in events)
                if ch not in single_best or worst_s > single_best[ch]:
                    single_best[ch] = worst_s
        if single_best:
            ordered_single = sorted(single_best.items(), key=lambda kv: (-kv[1], kv[0]))
            if len(ordered_single) == 1:
                ch, worst_s = ordered_single[0]
                summary = f"单路中断：{_channel_short(ch, labels)}（最长 {_fmt_gap_ms(worst_s * 1000)}）"
            elif len(ordered_single) == 2:
                summary = f"单路中断：{_channel_short(ordered_single[0][0], labels)}、{_channel_short(ordered_single[1][0], labels)}"
            else:
                summary = (
                    f"单路中断：{_channel_short(ordered_single[0][0], labels)}、"
                    f"{_channel_short(ordered_single[1][0], labels)}等 {len(ordered_single)} 路"
                )
            return '；'.join(filter(None, [summary, common]))
        return common
    ordered = sorted(
        merged.items(),
        key=lambda kv: (
            -kv[1].get('unexplained_gap_count', kv[1].get('gap_count', 0)),
            -kv[1].get('max_gap_ms', 0.0),
            kv[0],
        ),
    )
    if len(ordered) == 1:
        ch, p = ordered[0]
        unexp = p.get('unexplained_gap_count', p.get('gap_count', 0))
        max_ms = p.get('max_gap_ms', 0.0)
        summary = f"周期性丢帧：{_channel_short(ch, labels)}（未解释 {unexp} 次，最大 {max_ms:.0f} ms）"
    elif len(ordered) == 2:
        summary = f"周期性丢帧：{_channel_short(ordered[0][0], labels)}、{_channel_short(ordered[1][0], labels)}"
    else:
        summary = (
            f"周期性丢帧：{_channel_short(ordered[0][0], labels)}、"
            f"{_channel_short(ordered[1][0], labels)}等 {len(ordered)} 路"
        )
    return '；'.join(filter(None, [summary, common]))
