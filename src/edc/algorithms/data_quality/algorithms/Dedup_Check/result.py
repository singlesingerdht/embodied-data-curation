"""时间／序列重复检查：把本算法的报告翻成统一检查项 Item（edc.algorithms.base）；各算法共用的规则在 data_quality/shared/verdicts.py。"""
from edc.algorithms.base import Item, FAILED
from edc.algorithms.data_quality.shared.verdicts import rel_time, report_start_time, texts

GUIDE = (
    '看重复次数、占比、最长连续重复段及发生时刻：偶发少量相邻时间戳相同多为时钟粒度或缓存导致，可结合回放放过；'
    '若连续多条相同、出现非相邻回跳或占比偏高，则可能存在卡帧、重复发包或时钟异常。'
)

_UNIT_SCALE = {'s': 1.0, 'ms': 1e-3, 'us': 1e-6, 'ns': 1e-9}


def _format_pct(part, total):
    if not total:
        return '0%'
    pct = part / total * 100.0
    if pct < 0.01:
        return '<0.01%'
    return f'{pct:.2f}%' if pct < 1.0 else f'{pct:.1f}%'


def _group_locations(report, td):
    groups = td.get('repeated_groups') or []
    if not groups:
        return ''
    scale = _UNIT_SCALE.get(report.get('timestamp_unit'))
    start_s = report_start_time(report)
    if start_s is None and scale is not None and td.get('repeated_groups'):
        # Fall back only when timestamps are already small relative values (< 1e6 s).
        sample_ts = groups[0].get('timestamp')
        if isinstance(sample_ts, (int, float)) and abs(float(sample_ts) * scale) < 1e6:
            start_s = 0.0
    ordered = sorted(groups, key=lambda g: (-int(g.get('count', 0)), int(g.get('first_row', 0))))
    locs = []
    for g in ordered[:3]:
        row1 = int(g.get('first_row', 0)) + 1
        cnt = int(g.get('count', 0))
        ts_raw = g.get('timestamp')
        if scale is not None and isinstance(ts_raw, (int, float)) and start_s is not None:
            t_txt = rel_time(float(ts_raw) * scale, start_s)
            locs.append(f'{t_txt}（第 {row1} 条起，共 {cnt} 条）')
        else:
            locs.append(f'第 {row1} 条起（共 {cnt} 条）')
    total_groups = int(td.get('repeated_group_count') or len(groups))
    more = f' 等 {total_groups} 处' if total_groups > len(locs) else ''
    return '、'.join(locs) + more


def explain(report, labels):
    """Plain-language summary with counts, ratio, pattern and relative-second locations."""
    raw_texts = texts(report)
    if any('Nonfinite timestamp values' in t for t in raw_texts):
        return '时间戳包含 NaN 或 Inf，无法完成重复检查'

    dedup = report.get('dedup') or {}
    td = dedup.get('timestamp_dedup') or {}
    sd = dedup.get('seq_dedup') or {}
    parts = []

    extra = int(td.get('extra_duplicate_count') or 0)
    if extra > 0:
        total = int(td.get('total_count') or 0)
        involved = int(td.get('involved_record_count') or 0)
        adj = int(td.get('adjacent_equal_count') or 0)
        nonadj = int(td.get('nonadjacent_reuse_count') or 0)
        max_consec = int(td.get('max_consecutive_count') or 1)

        patterns = []
        if adj > 0:
            patterns.append(f'相邻重复 {adj} 次（最长连续 {max_consec} 条相同）')
        if nonadj > 0:
            patterns.append(f'非相邻回跳/复用 {nonadj} 次')
        pattern_txt = f"：{'，'.join(patterns)}" if patterns else ''

        locs = _group_locations(report, td)
        loc_txt = f'；主要出现在 {locs}' if locs else ''

        sev = td.get('severity')
        long_ratio = float(td.get('dedup_ratio') or 0.0)
        if sev == 'error' or report.get('verdict') == 'DO_NOT_USE':
            tail = f'连续 ≥5 条重复段占比 {long_ratio:.1%}，超过排除阈值'
        elif sev == 'warning':
            tail = f'连续 ≥5 条重复段占比 {long_ratio:.1%}，超过复核阈值'
        elif nonadj > 0:
            tail = '存在非相邻时间戳复用，可能为乱序或时钟回跳，需人工复核'
        else:
            tail = '均为短段偶发（连续 <5 条），不代表数据内容复制，请结合次数和时刻判断是否可放过'

        parts.append(
            f'共 {total} 条记录，发现 {extra} 次时间戳重复（占 {_format_pct(extra, total)}，'
            f'涉及 {involved} 条）{pattern_txt}{loc_txt}。{tail}'
        )

    seq_dup = int(sd.get('duplicate_count') or 0)
    if seq_dup > 0:
        seq_total = int(sd.get('total_count') or 0)
        parts.append(f'序列号重复 {seq_dup}/{seq_total} 条（占 {_format_pct(seq_dup, seq_total)}）')

    return '；'.join(parts)


def note(reports, items, labels, common):
    flagged = []
    for report, item in zip(reports, items):
        if item.status != 'checked' or item.verdict == 'PASS':
            continue
        dedup = report.get('dedup') or {}
        td = dedup.get('timestamp_dedup') or {}
        sd = dedup.get('seq_dedup') or {}
        extra = int(td.get('extra_duplicate_count') or 0)
        max_consec = int(td.get('max_consecutive_count') or 1)
        seq_dup = int(sd.get('duplicate_count') or 0)
        flagged.append((item.target, extra, max_consec, seq_dup))
    if not flagged:
        return common
    if len(flagged) == 1:
        ch, extra, max_consec, seq_dup = flagged[0]
        if extra > 0:
            detail = f'重复 {extra} 次（最长连 {max_consec} 条）'
            if seq_dup > 0:
                detail += f'，序列号重复 {seq_dup} 次'
            return f'{ch} 时间戳{detail}'
        if seq_dup > 0:
            return f'{ch} 序列号重复 {seq_dup} 次'
        return common
    if len(flagged) == 2:
        return f'{flagged[0][0]}、{flagged[1][0]} 时间戳重复'
    return f'{flagged[0][0]} 等 {len(flagged)} 路时间戳重复'


def missing_inputs(report):
    """缺有效采集时间、整体没查的通道（适配层记在第一份报告上）。"""
    return (report.get('unavailable_inputs') or []) if any(
        '未完成全通道时间重复检查' in str(t) for t in report.get('reasons') or []) else []


def complete(report):
    """别的通道缺时间、本通道自己查完了：本通道按查完算，缺的通道另记一项（extra_items）。"""
    return (bool(missing_inputs(report)) and bool(report.get('dedup')) and report.get('score') is not None
            and not (report['dedup'].get('timestamp_dedup') or {}).get('observation_only_extra_count'))


def not_applicable(report):
    return '少于2条记录，无法检查时间或序列重复' if 'At least two recorded samples are required' in texts(report) else ''


def extra_items(report):
    return [Item(m['channel'], FAILED, reason='缺少有效采集时间，本通道时间重复未检查') for m in missing_inputs(report)]
