"""时间异常归因：把本算法的报告翻成统一检查项 Item（edc.algorithms.base）；各算法共用的规则在 data_quality/shared/verdicts.py。"""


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


def explain(report, labels):
    subs = {s.get('name'): s for s in report.get('sub_indicators') or []}
    parts = []
    for name in ('跨通道Stall', '单路断档', '周期性丢帧'):
        s = subs.get(name)
        if not s or s.get('score') is None or s['score'] >= 100:
            continue
        if name == '周期性丢帧':
            unexplained = _unexplained_periodic(report)
            if unexplained:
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
                continue
        parts.append(s['raw_value'])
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
