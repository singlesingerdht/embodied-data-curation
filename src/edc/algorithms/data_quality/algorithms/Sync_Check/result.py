"""采集同步：把本算法的报告翻成统一检查项 Item（edc.algorithms.base）；各算法共用的规则在 data_quality/shared/verdicts.py。"""

GUIDE = (
    '“可救”：两组设备的时钟差了一个固定值，程序已自动把时间挪齐，其它检查按挪齐后的时间做；把哪些天、哪台机器时钟没对准反馈给采集方。'
    '“排除”：时钟差在数据中途还在变，没法挪齐，画面和动作对不上。'
    '“复核”：部分通道晚开始、早结束，或单路时钟在录制中途出现漂移/跳变，结合共同时段占比决定是否保留。'
)


def _format_channel_offsets(mapping, verb, *, max_show=4):
    ordered = sorted(mapping.items(), key=lambda kv: (-float(kv[1]), kv[0]))
    if not ordered:
        return ''
    shown = [f'{ch} {verb} {float(sec):.1f} 秒' for ch, sec in ordered[:max_show]]
    more = f' 等共 {len(ordered)} 路' if len(ordered) > max_show else ''
    return '、'.join(shown) + more


def explain(report, labels):
    """Combine all coverage and clock-drift findings in one clear explanation using raw topic names."""
    sync = report.get('sync')
    if not isinstance(sync, dict):
        return ''
    cov = sync.get('coverage') or {}
    moving = sync.get('clock_moving_ms') or {}
    moving_thr = sync.get('clock_moving_threshold_ms') or 100.0
    parts = []

    if moving:
        ordered_m = sorted(moving.items(), key=lambda kv: (-float(kv[1]), kv[0]))
        shown = [f'{ch} 偏差变化 {float(v):.0f} ms' for ch, v in ordered_m[:4]]
        more = f' 等共 {len(ordered_m)} 路' if len(ordered_m) > 4 else ''
        parts.append(
            f"录制中途时钟漂移或跳变（录包时间 − 采集时间变化超 {moving_thr:g} ms）："
            + '、'.join(shown) + more
        )

    late = cov.get('late_start') or {}
    if late:
        parts.append(_format_channel_offsets(late, '比最早一路晚开始'))

    early = cov.get('early_end') or {}
    if early:
        parts.append(_format_channel_offsets(early, '比最晚一路早结束'))

    total_sec = cov.get('total_sec')
    inter_sec = cov.get('intersection_sec')
    ratio = cov.get('coverage_ratio')
    if total_sec is not None and inter_sec is not None and ratio is not None:
        if cov.get('severity') in ('warning', 'error') or late or early or not parts:
            parts.append(
                f'各路共同时段 {float(inter_sec):.1f}/{float(total_sec):.1f} 秒'
                f'（占比 {float(ratio):.0%}，低于 80% 排除，低于 95% 或单路差超 5 秒复核）'
            )

    if any('缺少录包时间' in str(r) for r in (report.get('reasons') or [])):
        parts.append('缺少录包时间，未检查各路时钟偏差')

    return '；'.join(parts)


def note(reports, items, labels, common):
    if common and ('时钟差' in common or '平移' in common):
        return common
    for report in reports:
        sync = report.get('sync') or {}
        moving = sync.get('clock_moving_ms') or {}
        if moving:
            ordered = sorted(moving.items(), key=lambda kv: (-float(kv[1]), kv[0]))
            ch, val = ordered[0]
            more = f' 等 {len(ordered)} 路' if len(ordered) > 1 else ''
            return f'{ch}{more} 时钟漂移 {float(val):.0f} ms'
        cov = sync.get('coverage') or {}
        late = cov.get('late_start') or {}
        early = cov.get('early_end') or {}
        ratio = cov.get('coverage_ratio')
        if cov.get('severity') in ('warning', 'error') or late or early:
            ratio_txt = f'共同时段 {float(ratio):.0%}' if ratio is not None else '起止未对齐'
            if late:
                ch, sec = max(late.items(), key=lambda kv: float(kv[1]))
                return f'{ratio_txt}（{ch} 晚开始 {float(sec):.1f} 秒）'
            if early:
                ch, sec = max(early.items(), key=lambda kv: float(kv[1]))
                return f'{ratio_txt}（{ch} 早结束 {float(sec):.1f} 秒）'
            return ratio_txt
    return common
