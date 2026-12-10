"""时间异常归因：把本算法的报告翻成统一检查项 Item（edc.algorithms.base）；各算法共用的规则在 data_quality/shared/verdicts.py。"""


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


def _channel_short(topic, labels):
    labels = labels or {}
    return labels.get(topic) or topic


def _channel_full(topic, labels):
    labels = labels or {}
    label = labels.get(topic)
    return f'{label}（{topic}）' if label and label != topic else topic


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
    flat = sorted(
        ((ch, e) for ch, events in single.items() for e in events),
        key=lambda item: (-item[1].get('gap_s', 0.0), item[1].get('before_time_s', 0.0)),
    )
    shown = [
        f"{_channel_full(ch, labels)} 第 {e['before_time_s'] - start:.1f}–{e['after_time_s'] - start:.1f} 秒"
        f"（断 {_fmt_gap_ms(e['gap_s'] * 1000)}）"
        for ch, e in flat[:3]
    ]
    more = f'等共 {len(flat)} 处' if len(flat) > 3 else ''
    return f"单路中断（其余通道未同时中断）：{'；'.join(shown)}{more}"


def _format_cross_channel(rc, has_periodic):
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
        focus = [e for e in correlated if e.get('max_gap_ms', 0.0) > limit_ms] or non_benign or correlated
        start = _infer_start(rc)
        if focus:
            spans = stall_spans(focus, start, limit=3)
            return f"停顿/断流超过 {limit_s:g} 秒上限（{kind}，最长 {_fmt_gap_ms(worst_ms)}），判不合格；发生于：{'、'.join(spans)}"
        return f"停顿/断流超过 {limit_s:g} 秒上限（{kind}，最长 {_fmt_gap_ms(worst_ms)}），判不合格"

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
    return f"跨通道长间隔（{count_txt}，最大 {_fmt_gap_ms(largest)}），{status}；{span_prefix}{'、'.join(spans)}"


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
        formatted = _format_cross_channel(rc, has_periodic)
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
        over_rc = next(((r.get('root_cause') or {}) for r in reports
                        if (r.get('root_cause') or {}).get('over_limit_gaps')), None)
        if over_rc:
            over = over_rc['over_limit_gaps']
            limit_s = float(over_rc.get('hard_max_gap_ms') or 3000.0) / 1000.0
            max_s = max(g.get('gap_ms', 0.0) for g in over) / 1000.0
            return '；'.join(filter(None, [f'停顿/断流超 {limit_s:g} 秒（最长 {max_s:.1f} 秒）', common]))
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
