"""把内置算法自己的报告翻成统一检查项 Item（edc.algorithms.base）的共用规则。

每个内置算法文件夹里有 result.py，写 `explain(report, labels)`（一句可读的话）和
`note(reports, items, labels, common)`（报告格子里的短文字）。这里的规则所有算法一样：
记录下的哪种结论算 PASS / REVIEW / SALVAGE / EXCLUDE，什么时候算不适用，可救的项怎么修。不计算新分数。

一个算法自己的特殊说法也写在它的 result.py 里，用不到的不写：target（检查对象怎么叫）、complete（自己确认已查完）、
not_applicable（不适用的原因）、NA_REASON（算法判不适用但没写原因时的说法）、unshiftable（时钟差没法挪齐时怎么说）、
NOT_RUN（没跑时把常见原因换成白话）、extra_items（另记的检查项）、arms_note（按臂汇总的格子文字）。
"""
import datetime
import re
from importlib import import_module

from edc.algorithms.base import Item, package, CHECKED, NOT_APPLICABLE, FAILED, PASS, REVIEW, SALVAGE, EXCLUDE, VERDICTS

TO_VERDICT = {'DO_NOT_USE': EXCLUDE, 'SALVAGE': SALVAGE, 'NEEDS_REVIEW': REVIEW, 'OBSERVATION': REVIEW,
              'ACCEPTABLE': PASS}
REMEDY = {'joint_ik': '整条手臂的关节读数卡住、末端在动：末端位姿是对的，可用 URDF 逆运动学由末端位姿反算这段关节角；'
                      '恢复之前，用关节角训练时这段不能用',
          'fixed_offset': '两组设备的时钟差一个固定值：程序已按这个偏差把时间挪齐，其它检查按挪齐后的时间做；'
                          '请采集方把时钟对准'}
SIDE = {'left': '左臂', 'right': '右臂', 'main': '主臂'}
BOILERPLATE = ('reference topic 为', '共评价', '个非采样', '原始解码画面已检查')


def result_module(algo):
    """算法自己的 result.py；新算法（插件）没有，返回 None。"""
    try:
        return import_module(f'edc.algorithms.data_quality.algorithms.{algo}.result')
    except ImportError:
        return None


def clock_time(seconds):
    """Legacy Beijing wall-clock helper kept for backwards compatibility; prefer rel_time()."""
    zone = datetime.timezone(datetime.timedelta(hours=8))
    return datetime.datetime.fromtimestamp(seconds, zone).strftime('%H:%M:%S.%f')[:11]


def report_start_time(report, *extra_candidates):
    """Find the baseline start timestamp (seconds) for turning absolute times into relative seconds."""
    if isinstance(report, dict):
        for key in ('episode_start_s', 'start_time_s'):
            val = report.get(key)
            if isinstance(val, (int, float)) and val == val:
                return float(val)
        rc = report.get('root_cause')
        if isinstance(rc, dict) and isinstance(rc.get('start_time_s'), (int, float)):
            return float(rc['start_time_s'])
        shared = report.get('shared_row_intervals')
        if isinstance(shared, dict) and isinstance(shared.get('start_time_s'), (int, float)):
            return float(shared['start_time_s'])
    valid = [float(x) for x in extra_candidates if isinstance(x, (int, float)) and x == x]
    return min(valid) if valid else None


def rel_time(seconds, start_s=None):
    """Format a timestamp as relative seconds from episode start, e.g. '第 12.3 秒'."""
    if seconds is None:
        return ''
    val = float(seconds)
    if start_s is not None:
        return f'第 {max(0.0, val - float(start_s)):.1f} 秒'
    if abs(val) < 1e6:
        return f'第 {max(0.0, val):.1f} 秒'
    return f'时间戳 {val:.2f} 秒'


def rel_span(start_ev, end_ev, start_s=None):
    """Format an interval as relative seconds from episode start, e.g. '第 12.3–15.6 秒'."""
    if start_ev is None:
        return ''
    a = float(start_ev)
    b = float(end_ev) if end_ev is not None else a
    if start_s is not None:
        base = float(start_s)
        ra, rb = max(0.0, a - base), max(0.0, b - base)
        return f'第 {ra:.1f}–{rb:.1f} 秒' if rb > ra + 0.05 else f'第 {ra:.1f} 秒'
    if abs(a) < 1e6 and abs(b) < 1e6:
        ra, rb = max(0.0, a), max(0.0, b)
        return f'第 {ra:.1f}–{rb:.1f} 秒' if rb > ra + 0.05 else f'第 {ra:.1f} 秒'
    return f'时间戳 {a:.2f}–{b:.2f} 秒' if b > a + 0.05 else f'时间戳 {a:.2f} 秒'


def channel_short(topic, labels=None):
    """Keep the raw topic/channel name without Chinese label remapping."""
    return str(topic or '')


def channel_full(topic, labels=None):
    """Keep the raw topic/channel name without Chinese label remapping."""
    return str(topic or '')


def _group_over_limit_gaps(over_limit_gaps):
    """Group over-limit gap events by topic, ordered by each topic's longest gap descending."""
    grouped = {}
    for g in over_limit_gaps or []:
        topic = g.get('topic')
        if not topic:
            continue
        gap_ms = float(g.get('gap_ms', 0.0) or 0.0)
        start_time = float(g.get('start_time', 0.0) or 0.0)
        entry = grouped.get(topic)
        if entry is None:
            grouped[topic] = {'topic': topic, 'max_gap_ms': gap_ms, 'count': 1, 'worst': g}
        else:
            entry['count'] += 1
            prev_start = float(entry['worst'].get('start_time', 0.0) or 0.0)
            if (gap_ms, -start_time) > (entry['max_gap_ms'], -prev_start):
                entry['max_gap_ms'] = gap_ms
                entry['worst'] = g
    return sorted(grouped.values(), key=lambda x: (-x['max_gap_ms'], x['topic']))


def format_over_limit_channels(over_limit_gaps, labels, total_channels=None, *, max_full=4, max_partial=8):
    """Plain-language summary naming which channels exceeded the gap limit."""
    rows = _group_over_limit_gaps(over_limit_gaps)
    if not rows:
        return ''
    n = len(rows)
    total = int(total_channels) if total_channels and int(total_channels) >= n else None
    if n == 1:
        r = rows[0]
        cnt = f'×{r["count"]}次' if r['count'] > 1 else ''
        return f'{channel_full(r["topic"], labels)} {r["max_gap_ms"] / 1000.0:.2f} 秒{cnt}'
    if total and total >= 4 and n >= total:
        top = rows[0]
        return f'全部 {n} 路同时中断，最长为 {channel_full(top["topic"], labels)} {top["max_gap_ms"] / 1000.0:.2f} 秒'
    scope = f'{n}/{total}' if total else f'{n}'
    if n <= max_full:
        items = [
            f'{channel_full(r["topic"], labels)} {r["max_gap_ms"] / 1000.0:.2f} 秒'
            + (f'×{r["count"]}次' if r['count'] > 1 else '')
            for r in rows
        ]
        return f'涉及 {scope} 路：' + '、'.join(items)
    top = rows[0]
    rest = rows[1:]
    if n <= max_partial:
        rest_txt = '、'.join(
            f'{channel_short(r["topic"], labels)} {r["max_gap_ms"] / 1000.0:.2f} 秒'
            + (f'×{r["count"]}次' if r['count'] > 1 else '')
            for r in rest
        )
        return f'涉及 {scope} 路：{channel_full(top["topic"], labels)} {top["max_gap_ms"] / 1000.0:.2f} 秒、{rest_txt}'
    preview = '、'.join(channel_short(r['topic'], labels) for r in rest[:5])
    return (f'涉及 {scope} 路：{channel_full(top["topic"], labels)} {top["max_gap_ms"] / 1000.0:.2f} 秒，'
            f'另含 {preview} 等 {len(rest)} 路')


def format_over_limit_note(over_limit_gaps, limit_s, labels, total_channels=None):
    """Short plain-language cell note for over-limit gaps, naming the affected channel(s)."""
    rows = _group_over_limit_gaps(over_limit_gaps)
    max_s = max((float(g.get('gap_ms', 0.0) or 0.0) for g in (over_limit_gaps or [])), default=0.0) / 1000.0
    if not rows:
        return f'停顿/断流超 {limit_s:g} 秒（最长 {max_s:.1f} 秒）'
    n = len(rows)
    total = int(total_channels) if total_channels and int(total_channels) >= n else None
    if total and total >= 4 and n >= total:
        return f'全部 {n} 路断流超 {limit_s:g} 秒（最长 {max_s:.1f} 秒）'
    if n == 1:
        return f'{channel_short(rows[0]["topic"], labels)}断流超 {limit_s:g} 秒（最长 {max_s:.1f} 秒）'
    if n == 2:
        who = f'{channel_short(rows[0]["topic"], labels)}、{channel_short(rows[1]["topic"], labels)}'
        return f'{who}断流超 {limit_s:g} 秒（最长 {max_s:.1f} 秒）'
    who = f'{channel_short(rows[0]["topic"], labels)}、{channel_short(rows[1]["topic"], labels)}等 {n} 路'
    return f'{who}断流超 {limit_s:g} 秒（最长 {max_s:.1f} 秒）'


def format_channel_brief(topics, labels, total_channels=None, *, max_show=6):
    """Plain-language summary of a set/ordered list of channels involved in a multi-channel stall."""
    ordered = list(dict.fromkeys(t for t in topics if t))
    if not ordered:
        return ''
    n = len(ordered)
    total = int(total_channels) if total_channels and int(total_channels) >= n else None
    if total and total >= 4 and n >= total:
        return f'全部 {n} 路'
    scope = f'{n}/{total} 路' if total else f'{n} 路'
    if n <= max_show:
        return f'{scope}（' + '、'.join(channel_short(t, labels) for t in ordered) + '）'
    preview = '、'.join(channel_short(t, labels) for t in ordered[:4])
    return f'{scope}（{preview}等）'


def texts(report):
    return [str(x) for x in (report.get('reasons') or [])] + [str(x) for x in (report.get('warnings') or [])]


def joint_ik_salvage(report):
    """Excluded only because the joint readings stuck while the tip moved: the tip pose is right, so inverse
    kinematics can recover the joint angles."""
    excluded = [c for c in report.get('supplemental_checks') or [] if c.get('verdict') == 'DO_NOT_USE']
    return (report.get('supplemental_verdict') == 'DO_NOT_USE' and report.get('verdict') != 'DO_NOT_USE'
            and bool(excluded) and all(c.get('id') == 'joint_stuck' for c in excluded))


def salvage_of(report):
    if joint_ik_salvage(report):
        return 'joint_ik'
    return ((report.get('clock_diagnosis') or {}).get('salvage') or {}).get('status')


def frames_only(report):
    """Camera stored as separate images: there is no video container to check."""
    return report.get('inspection_object') == 'source_decoded_frames'


def recorded_verdict(report):
    """The algorithm's recorded verdict, with the adapter's own checks and review candidates folded in."""
    from edc.workflows.gates import has_review_candidate
    if report.get('skipped') == 'too_short':
        return 'SKIPPED'
    verdict = report.get('verdict')
    if verdict == 'NOT_APPLICABLE' and report.get('not_applicable'):
        return 'NA'  # The algorithm's own "nothing to check here".
    if report.get('supplemental_verdict') == 'DO_NOT_USE':
        return 'SALVAGE' if joint_ik_salvage(report) else 'DO_NOT_USE'
    if verdict == 'ACCEPTABLE' and has_review_candidate(report):
        return 'NEEDS_REVIEW'
    return 'ACCEPTABLE' if verdict == 'NOT_APPLICABLE' or frames_only(report) and verdict == 'OBSERVATION' else verdict


def clock_sentence(module, report):
    """The two device groups' clocks disagree: what the clock check found, or None."""
    found = next((t for t in texts(report) if '组间最多相差约' in t), None)
    if not found:
        return None
    gap = re.search(r'组间最多相差约 ([\d.]+) ?(秒|毫秒)', found)
    text = f'相机和机器人本体两组设备的时钟没对准，相差约 {gap.group(1)} {gap.group(2)}' if gap else found
    status = salvage_of(report)
    if status == 'fixed_offset':
        return text + '；但从头到尾一直差这么多（固定偏差），程序已把时间挪齐，其它检查都按挪齐后的时间做了'
    moving = next((t for t in texts(report) if t.startswith('不是固定偏差')), None)
    if hasattr(module, 'unshiftable'):
        return module.unshiftable(text, report)
    return text + (f'；{moving}' if status == 'unstable' and moving else '，跨组时间无法比较')


def target_of(module, report, labels):
    custom = getattr(module, 'target', None)
    picked = custom(report, labels) if custom else ''
    if picked:
        return picked
    if report.get('side') in SIDE:
        return SIDE[report['side']]
    return report.get('input_label') or report.get('input_channel') or report.get('channel') or '本条'


def to_item(algo, report, module, labels):
    """One built-in report -> Item."""
    from edc.execution.completeness import report_complete
    from edc.reporting.text import clean_reason, findings
    old = recorded_verdict(report)
    target = target_of(module, report, labels)
    complete = getattr(module, 'complete', lambda r: False)(report)
    if complete and old == 'OBSERVATION':
        old = 'ACCEPTABLE'
    not_applicable = getattr(module, 'not_applicable', lambda r: '')(report)
    if not_applicable:
        return Item(target, NOT_APPLICABLE, reason=not_applicable)
    if old == 'SKIPPED':
        short = report.get('duration') or {}
        return Item(target, NOT_APPLICABLE, reason='数据太短，已在结构完整性里排除，这一项不再检查'
                    + (f"（{short['seconds']:.1f} 秒，要求至少 {short['min_duration_s']:g} 秒）" if short else ''))
    if report.get('too_short'):
        short = report['too_short']
        reason = f"数据太短：只有 {short['seconds']:.1f} 秒，本机型要求至少 {short['min_duration_s']:g} 秒；其它质量检查不再执行"
    elif report.get('precondition') == 'clock_fixed_offset':
        reason = '时钟有固定偏差（见采集同步），要先平移时间才能评价对齐；本项暂不判定'
    else:
        reason = (clock_sentence(module, report) or module.explain(report, labels)
                  or next((t for t in findings(report, include_time_evidence=False)
                           if not t.startswith(BOILERPLATE)), ''))
    if old == 'NA':
        return Item(target, NOT_APPLICABLE, reason=reason or getattr(module, 'NA_REASON', '本条不适用'))
    salvage = salvage_of(report)
    if old == 'DO_NOT_USE' and salvage == 'fixed_offset' and not report.get('clock_shift_s'):
        old = 'SALVAGE'  # The fixed clock offset explains the exclusion; time is shifted for the other checks.
    verdict = TO_VERDICT.get(old)
    if verdict is None:
        return Item(target, FAILED, reason=f'算法没有给出结论（{old}）')
    if verdict == PASS and not complete and not report_complete(report, algo):
        verdict, reason = REVIEW, (reason + '；' if reason else '') + '有子项没评估完，需要人看'
    if verdict != PASS and not reason.strip():  # Every verdict but PASS says why; never leave the cell blank.
        score = f"，分数 {report['score']}" if report.get('score') is not None else ''
        reason = f'算法判为{VERDICTS[verdict]}（原始结论 {old}{score}），但没有写出具体原因；请用 --keep 看这条的详细输出'
    remedy = REMEDY['joint_ik' if salvage == 'joint_ik' else 'fixed_offset'] if verdict == SALVAGE else ''
    metrics = {k: report[k] for k in ('score', 'clock_shift_s') if report.get(k) is not None}
    metrics.update(report.get('item_metrics') or {})  # Numbers an algorithm wants shown with its item.
    return Item(target, CHECKED, verdict, clean_reason(reason), remedy, metrics=metrics)


def common_note(reports, items):
    """Cell text every algorithm shares: counts, clock state."""
    if any(r.get('skipped') == 'too_short' for r in reports):
        return ''
    note = ''
    if len(items) > 2:
        from collections import Counter
        from edc.algorithms.base import VERDICTS, STATUSES
        counts = Counter(VERDICTS.get(i.verdict) or STATUSES[i.status] for i in items)
        note = f'{len(items)} 项：' + ' '.join(f'{k}{n}' for k, n in counts.most_common())
    clock = re.search(r'相差约 ([\d.]+) (秒|毫秒)', ' '.join(i.reason for i in items))
    salvage = next((s for r in reports if (s := salvage_of(r))), None)
    if any(r.get('precondition') == 'clock_fixed_offset' for r in reports):
        note = '等时钟平移后再评'
    elif any(r.get('clock_shift_s') for r in reports):
        note = '已平移时钟后评价'
    elif clock:
        note = f'时钟差约 {clock.group(1)} {clock.group(2)}' + {'fixed_offset': '，可救', 'unstable': '，不能简单平移'}.get(salvage, '')
    return note


_FREEZE_REVIEW_REASONS = {
    'No freeze candidates from the existing frame check': '无画面冻结候选',
    'Camera requires a valid recorded timeline and declared clock': '相机缺少有效原始时间轴或声明时钟，无法关联运动',
    'Freeze interval has no identity source-frame mapping': '冻结区间缺少原始帧映射，无法关联运动',
    'No eligible motion feedback could be associated; image result retained': '未找到可对齐的运动反馈，仅保留画面检查结果',
}


def emit(algo, raw, labels):
    """Attach the common Item to every report a built-in algorithm returned (kept as evidence)."""
    module = result_module(algo)
    reports = raw if isinstance(raw, list) else [raw]
    items = [to_item(algo, r, module, labels) for r in reports]
    note = module.note(reports, items, labels, common_note(reports, items))
    evidence = []
    for r, item in zip(reports, items):
        paired = r.get('record_header_differences')
        if paired is not None:
            # Informational evidence belongs in details, not in the verdict's reason or cell note.
            item.evidence.append({'type': 'record_header_differences', 'data': paired})
        review = r.get('freeze_motion_review')
        if review is not None and review.get('status') != 'no_candidates':
            count = sum(s.get('status') == 'available' for s in review.get('segments', []))
            raw_reason = str(review.get('reason', '') or '')
            cn_reason = _FREEZE_REVIEW_REASONS.get(raw_reason, raw_reason)
            detail = f'；{cn_reason}' if cn_reason else ''
            evidence.append(f'画面冻结联合证据：{count} 个区间可关联运动{detail}（仅供人工复核，不改变画面判断）')
    if evidence:
        note = '；'.join(filter(None, [note, *evidence]))
    package(items, note, reports)
    return raw


def plain_reason(algo, status, reason, notes=None):
    """Why an algorithm did not run, in plain words where the cause is common."""
    reason = str(reason or '')
    notes = notes or {}
    if any(k in reason for k in ('公共行时间', '合成时间', 'Independent acquisition timelines', '原始时间值')):
        return (f"没有各通道各自的原始采集时间：{notes['time']}，这项没有东西可查" if notes.get('time') else
                '没有各通道各自的原始采集时间（所有数据共用一条时间，或时间按帧号生成），这项没有东西可查')
    for keys, text in getattr(result_module(algo), 'NOT_RUN', ()):
        if any(k in reason for k in keys):
            return text
    if reason == 'yaml 的 checks.skip 里写了不查这项':
        return reason
    if 'Nonfinite timestamp values' in reason:
        return '时间戳包含 NaN 或 Inf，无法完成检查'
    if reason.startswith('No usable recorded timestamp input for channel:'):
        ch = reason.split(':', 1)[1].strip()
        return f'{ch} 缺少可用的原始时间戳，无法检查'
    if status == 'missing_input':
        return '机器人 yaml 里没提供这项需要的数据：' + reason
    return reason or status
