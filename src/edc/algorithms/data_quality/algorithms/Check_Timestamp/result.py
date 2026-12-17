"""时间戳对齐：把本算法的报告翻成统一检查项 Item（edc.algorithms.base）；各算法共用的规则在 data_quality/shared/verdicts.py。"""
import re

from edc.algorithms.data_quality.shared.verdicts import (
    SIDE,
    channel_full,
    format_over_limit_channels,
    format_over_limit_note,
    rel_time,
    report_start_time,
    texts,
)
from .method import DEFAULT_PASS_THRESHOLD as _PASS, DEFAULT_REVIEW_THRESHOLD as _REVIEW


GUIDE = f'每一路单独打分，整条结论看各路的平均分（参考相机只看自身节奏，比其他路差时才计入）：{_PASS:g} 分及以上通过，{_REVIEW:g}–{_PASS:g} 复核，{_REVIEW:g} 以下排除。对每帧画面找时间上最近的那条动作消息，两者的时间差叫拼接误差；P99 是最差 1% 的拼接误差，小于相机半帧时配对影响很小。所有数据和画面共用一条时间的格式，只查有没有跳帧：跳到所列时刻（相对录包开头的秒数）看画面是否突然跳一下、是否正好落在关键动作上。'  # Shown above this algorithm's problems in the report.


def explain(report, labels):
    start_s = report_start_time(report)
    jumps = (report.get('pause_boundary_jumps') or {}).get('jumps') or []
    if jumps:
        parts = []
        has_image = False
        has_pose = False
        for j in jumps[:3]:
            when = rel_time(j.get('start_time'), start_s)
            is_pose = j.get('kind') == 'pose' or ('delta_cm' in j and 'frac' not in j)
            if is_pose:
                has_pose = True
                side_text = SIDE.get(j.get('side'), '') or j.get('channel', '')
                parts.append(
                    f"{when}处相机空档（{j['gap_ms']:.0f} 毫秒）期间"
                    f"{side_text}末端位移 {j.get('delta_cm', 0):.1f} 厘米"
                )
            else:
                has_image = True
                cam = j.get('camera', '')
                parts.append(
                    f"{when}处相机空档（{j['gap_ms']:.0f} 毫秒）前后画面显著变化"
                    f"（{cam}，变化像素占比 {j.get('frac', 0):.2f}）"
                )
        for j in jumps[3:]:
            if j.get('kind') == 'pose' or ('delta_cm' in j and 'frac' not in j):
                has_pose = True
            else:
                has_image = True
        listed = '；'.join(parts)
        more = f'，共 {len(jumps)} 处' if len(jumps) > 3 else ''
        pbj = report['pause_boundary_jumps']
        thr_frac = pbj.get('threshold_frac') or 0.26
        thr_cm = (pbj.get('threshold_m') or 0.03) * 100.0
        if has_pose and has_image:
            thr_text = f'超过 {thr_cm:g} 厘米末端位移或 {thr_frac:.2f} 画面变化判定阈值'
        elif has_pose:
            thr_text = f'超过 {thr_cm:g} 厘米末端位移阈值'
        else:
            thr_text = f'超过 {thr_frac:.2f} 判定阈值'
        return (f'子任务切换跳帧：{listed}{more}。{thr_text}，'
                '空档期间机械臂运动或画面没录上、前后画面突然跳一下，判不合格')
    over = report.get('over_limit_gaps') or []
    if over:
        tp = report.get('threshold_profile') or {}
        limit_s = (tp.get('hard_max_gap_ms') or 3000.0) / 1000.0
        exceeded = tp.get('exceeded_pause_windows') or []
        worst = over[0]
        when = rel_time(worst.get('start_time'), start_s)
        total_ch = _total_channels(report)
        ch_summary = format_over_limit_channels(over, labels, total_channels=total_ch)
        unique_topics = {g.get('topic') for g in over if g.get('topic')}
        if exceeded:
            win_kind = "声明停顿/切换区间" if tp.get('pause_window_source') == 'declared_windows' else "全机同步停顿"
            detail = f"；{ch_summary}" if ch_summary else ''
            return (f"停顿/断流超过 {limit_s:g} 秒上限：{when}处{win_kind}实际中断 "
                    f"{worst['gap_ms'] / 1000.0:.2f} 秒{detail}（共 {len(over)} 处超限），超过硬上限判不合格")
        if len(unique_topics) <= 1:
            ch_label = channel_full(worst.get('topic', ''), labels)
            return (f"断流超过 {limit_s:g} 秒上限：{when}处 {ch_label} 中断 "
                    f"{worst['gap_ms'] / 1000.0:.2f} 秒（共 {len(over)} 处超限），判不合格")
        return (f"断流超过 {limit_s:g} 秒上限：{when}处起{ch_summary}"
                f"（共 {len(over)} 处超限），判不合格")
    if report.get('shared_row_intervals'):
        rows = report['shared_row_intervals']
        gaps = [e for e in rows['events'] if e['type'] == 'gap']
        back = [e for e in rows['events'] if e['type'] != 'gap']
        if not rows['events']:
            return ''
        listed = '、'.join(f"{rel_time(e['time_s'], start_s)}（空 {e['interval_s']:.2f} 秒）"
                          for e in sorted(gaps, key=lambda e: -e['interval_s'])[:3])
        return ('所有数据和画面共用一条时间（导出时已逐帧对齐），只查有没有跳帧：'
                + (f"{len(gaps)} 处空档（相邻两行相隔超过 {rows['max_gap_s']:g} 秒），最长的：{listed}" if gaps else '')
                + (f"；{len(back)} 处时间不前进" if back else '') + '。空档处画面和动作一起跳过')
    lines = texts(report)
    topics, seen = [], set()
    for score, name, why in sorted((float(m.group(2)), m.group(1), m.group(3)) for t in lines
                                   if (m := re.match(r'topic (\S+)：score=([\d.]+)，(.*)', t))):
        if (round(score, 1), why) not in seen:  # Channels split from one message repeat its result.
            seen.add((round(score, 1), why))
            topics.append((score, name, why))
    mean = next((m for t in lines if (m := re.search(r'共评价 (\d+) 个 topic，算术平均分为 ([\d.]+)', t))), None)
    # The verdict comes from the mean over all topics, not from the worst one.
    reference = next((m.group(1) for t in lines if (m := re.search(r'reference topic 为 ([^\s。，]+)', t))), None)
    ref = reference or '对照相机'
    head = (f'其他每一路都拿来和 {ref} 对比打分，{ref} 自己只看节奏、比其他路差时才计入平均，{mean.group(1)} 路平均 {float(mean.group(2)):.1f} 分（{_PASS:g} 分及以上通过，{_REVIEW:g}–{_PASS:g} 复核，{_REVIEW:g} 以下排除）。'
            if mean else '')
    unchecked = (report.get('pause_boundary_jumps') or {}).get('unchecked_channels') or []
    unchecked_text = ''
    if unchecked:
        ch_list = '、'.join(dict.fromkeys(str(row.get('channel', '')) for row in unchecked if row.get('channel')))
        first_why = unchecked[0].get('reason') or '帧解码不可用'
        unchecked_text = f'画面跳帧未完成检查（{ch_list}：{first_why}），需人工复核'
    if topics:
        prefix = f'{unchecked_text}；' if unchecked_text else ''
        return prefix + head + '分数最低的：' + ''.join(sentence(report, name, score, reference or '对照相机', why, labels)
                                          for score, name, why in topics[:2])
    if unchecked_text:
        return unchecked_text + (f'。{head}' if head else '')
    return head + '没有单独点名出问题的话题' if head else ''


def sentence(report, name, score, reference, labels_text, labels):
    """One plain sentence per topic from what the algorithm recorded, keeping raw topic names."""
    label = name
    called = name
    ref = reference
    sub = next((s for s in report.get('sub_indicators') or [] if s.get('name') == name), {})
    atom = {d.get('name'): d for d in sub.get('details') or []}
    iou = re.search(r'IoU=([\d.]+)', sub.get('raw_value', ''))
    rows = {c.get('channel'): c for c in (report.get('cadence') or {}).get('channels') or []}

    def ms(row, key):
        return row[key] * 1000 if row.get(key) is not None else None

    row = rows.get(name, {})
    low, high, median = ms(row, 'min_interval_s'), ms(row, 'max_interval_s'), ms(row, 'median_positive_interval_s')
    frame = ms(rows.get(reference, {}), 'median_positive_interval_s')
    found = [x for x in labels_text.split('；') if x]
    parts = []
    if '采集时间范围或采样周期不可评价' in found:
        parts.append(f'{label} 和 {ref} 的录制时间段完全不重合，没法配对，直接记 0 分，计入平均分'
                     if iou and float(iou.group(1)) == 0 else f'{label} 的采样周期没法计算，直接记 0 分，计入平均分')
    penalty = re.search(r'IoU_penalty=([\d.]+)', sub.get('raw_value', ''))
    if iou and penalty and float(penalty.group(1)) > 0:
        parts.append(f'{label} 和 {ref} 的录制时间段只重合 {float(iou.group(1)):.0%}（低于 95% 时每少 1% 扣 2 分），'
                     f'扣 {float(penalty.group(1)):.0f} 分')
    unit = '一帧' if any('相机流' in x for x in found) or (median or 0) > 25 else '一条'
    if median and low is not None and high is not None and any(
            x in found for x in ('动作流采样不稳定', '相机流采样不稳定', '动作流局部中断')):
        text = f'本该每 {median:.0f} 毫秒发{unit}，实际间隔在 {low:.1f} 到 {high:.1f} 毫秒之间变化'
        missing = round(high / median) - 1
        if missing >= 1:
            text += f'，最长一次隔了 {high:.1f} 毫秒（中间约少了 {missing} {unit[1:]}）'
        parts.append(text)
    p99 = atom.get('P99近邻误差') or {}
    if any(x in found for x in ('P99 尾部误差偏大', 'P50 对齐误差偏大')) and p99.get('val') is not None:
        text = (f'{label} 和 {ref} 逐帧配对时，最差的 1% 帧相差 {p99["val"]:.1f} 毫秒' if unit == '一帧' else
                f'因此给画面配 {label} 时，最差的 1% 画面要差 {p99["val"]:.1f} 毫秒才能找到 {label}')
        if p99.get('t_min') is not None:
            text += f'（算法要求 {p99["t_min"]:.1f} 毫秒以内才不扣分）'
        if frame:
            text += (f'。{ref} 每 {frame:.0f} 毫秒一帧，这点误差对配对影响很小' if p99['val'] < frame / 2 else
                     f'。{ref} 每 {frame:.0f} 毫秒一帧，这个误差已接近或超过半帧，{ref} 和 {label} 可能错开一帧')
        parts.append(text)
    if '参考帧匹配覆盖率不足' in found and (atom.get('匹配覆盖率') or {}).get('val') is not None:
        parts.append(f'{ref} 只有 {atom["匹配覆盖率"]["val"]:.1f}% 的帧找到了对应的 {label}')
    for key, text in (('固定延迟', f'{label} 的时间比 {ref} 整体早或晚一截'),
                      ('基准时间偏移', f'{label} 的时间相对 {ref} 整体有偏移'),
                      ('时钟漂移', f'{label} 的时间相对 {ref} 越走越偏')):
        if key in found:
            offset = (atom.get('系统偏移') or {}).get('val')
            parts.append(text + (f'（约 {abs(offset):.1f} 毫秒）' if key != '时钟漂移' and offset is not None else ''))
    known = {'采集时间范围或采样周期不可评价', '动作流采样不稳定', '相机流采样不稳定', '动作流局部中断', 'P99 尾部误差偏大',
             'P50 对齐误差偏大', '参考帧匹配覆盖率不足', '固定延迟', '基准时间偏移', '时钟漂移', '跨流抖动', '参考相机自身节奏不稳'}
    parts += [x for x in found if x not in known]
    if name == reference:  # 对照相机不和自己比，只看自身节奏
        return f'{called} 是对照相机，只看自身节奏，{score:.0f} 分：' + '；'.join(parts) + '。'
    return f'{called} 和 {ref} 对比 {score:.0f} 分：' + '；'.join(parts) + '。'


def unshiftable(text, report):
    """时钟差中途还在变、没法挪齐：画面和动作配不上，点出有几路和参考相机完全不重合。"""
    apart = [s for s in report.get('sub_indicators') or []
             if (m := re.search(r'IoU=([\d.]+)', str(s.get('raw_value', '')))) and float(m.group(1)) == 0]
    return (f'画面和动作配不上：{text}，而且这个差在数据中途还在变，没法挪齐（详见采集同步）'
            + (f'；结果有 {len(apart)} 路和参考相机在时间上完全不重合，记 0 分' if apart else ''))


def _total_channels(report):
    included = (report.get('timestamp_scope') or {}).get('included_topics')
    if included:
        return len(included)
    subs = report.get('sub_indicators') or []
    return len(subs) if subs else None


def note(reports, items, labels, common):
    rows = next((r['shared_row_intervals'] for r in reports if r.get('shared_row_intervals')), None)
    if rows:
        return f"共用一条时间，{rows['event_count']} 处跳帧" if rows['event_count'] else '共用一条时间，没有跳帧'
    jumps = next((r['pause_boundary_jumps']['jumps'] for r in reports
                  if (r.get('pause_boundary_jumps') or {}).get('jumps')), None)
    if jumps:
        # 同一时刻图像与末端位移双路同时命中时，按 0.5s 聚类计为同一处跳帧事件。
        times = sorted(float(j.get('start_time', 0.0)) for j in jumps)
        events = 1
        anchor = times[0]
        for t in times[1:]:
            if t - anchor > 0.5:
                events += 1
                anchor = t
        return '；'.join(filter(None, [f'子任务切换跳帧 {events} 处', common]))
    over_rep = next((r for r in reports if r.get('over_limit_gaps')), None)
    if over_rep:
        over = over_rep['over_limit_gaps']
        limit_s = float((over_rep.get('threshold_profile') or {}).get('hard_max_gap_ms') or 3000.0) / 1000.0
        summary = format_over_limit_note(over, limit_s, labels, total_channels=_total_channels(over_rep))
        return '；'.join(filter(None, [summary, common]))
    unchecked = next((r['pause_boundary_jumps']['unchecked_channels'] for r in reports
                      if (r.get('pause_boundary_jumps') or {}).get('unchecked_channels')), None)
    if unchecked:
        return '；'.join(filter(None, ['画面跳帧未检查，需复核', common]))
    return common
