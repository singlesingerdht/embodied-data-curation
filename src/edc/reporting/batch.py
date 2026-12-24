"""多条 episode 汇成一页 HTML 报告。只展示统一结果（edc.algorithms.base），自己不做任何判断。"""
import json
import re
from collections import Counter
from pathlib import Path

from edc.algorithms.base import AlgorithmResult, decide
from edc.algorithms.data_quality.adapters.cpu import ORDER
from edc.algorithms.data_quality.adapters.results import guide
from edc.reporting.text import algorithm_names, clean_reason, esc

# Worst first: (word, colour, meaning).
LEVEL = {'EXCLUDE': ('排除', 'bad', '算法认为这一项的数据不能用'),
         'SALVAGE': ('可救', 'fix', '有问题，但原因清楚、能修好：格子里写了怎么修'),
         'failed': ('没跑完', 'bad', '算法出错或没有结论，见原因'),
         'REVIEW': ('复核', 'warn', '发现可疑之处，也可能是正常情况，需要人看'),
         'PASS': ('通过', 'ok', '这一项没有问题'),
         'not_applicable': ('不适用', 'na', '这条数据没有这项可查（例如没有原始采集时间、yaml 没写复位位置、数据太短），见原因')}
DECISION = {'exclude': ('含建议排除项', 'bad', '至少一项算法判为“排除”'),
            'salvage': ('可救', 'fix', '没有排除项，但有“可救”的问题：修好后可用'),
            'unassessed': ('未评估完', 'info', '没有排除和可救项，但有算法没跑完，框架不下结论'),
            'review': ('建议复核', 'warn', '没有排除项，但有需要人看的项'),
            'keep': ('建议保留', 'ok', '全部通过（“不适用”的项不影响）'),
            'failed': ('运行失败', 'bad', 'edc run 没有正常结束，见该条详情里的日志')}
PROBLEM = ('EXCLUDE', 'SALVAGE', 'failed', 'REVIEW')
_PROBLEM_RANK = {v: i for i, v in enumerate(PROBLEM)}
_TV_LEVEL = {'keep': 'PASS', 'review': 'REVIEW', 'salvage': 'SALVAGE', 'exclude': 'EXCLUDE', 'unassessed': 'failed'}
_SUMMARY_ORDER = (
    ('keep', '可直接用'),
    ('salvage', '可修复后用'),
    ('review', '需人工复核'),
    ('unassessed', '未评估完'),
    ('exclude', '建议排除'),
    ('failed', '运行失败'),
)


def _load_parallel_decision(run_dir):
    dec_file = Path(run_dir) / 'decisions.json'
    if not dec_file.exists():
        return None
    data = json.loads(dec_file.read_text(encoding='utf-8'))
    if not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], dict):
        raise ValueError('decisions.json 应包含一条轨迹的结果')
    row = data[0]
    dq, tv = row.get('data_quality'), row.get('task_value')
    if not isinstance(dq, dict) or not isinstance(tv, dict) or not isinstance(tv.get('algorithms'), dict):
        raise ValueError('decisions.json 缺少有效的 data_quality 或 task_value 结构')
    if tv.get('decision') is None and not tv['algorithms']:
        return None
    overall = row.get('overall_decision')
    if overall not in DECISION:
        raise ValueError('decisions.json 缺少有效综合结论')
    from edc.execution.decisions import combine_decisions
    if overall != combine_decisions(dq.get('decision'), tv.get('decision')):
        raise ValueError('decisions.json 的综合结论与分层结果不一致')
    return row


def summarize(output):
    """{decision, algos: {algorithm: result dict}} from a single-episode `edc run`, or None."""
    runs = sorted(Path(output).glob('_runs/*/'))
    if not runs:
        return None
    run_dir = runs[-1]
    quality_file = run_dir / 'quality.json'
    parallel = _load_parallel_decision(run_dir)
    if not quality_file.exists():
        if parallel is None:
            return None
        return {
            'decision': parallel['overall_decision'],
            'algos': {},
            'data_quality_decision': parallel['data_quality']['decision'],
            'task_value_decision': parallel['task_value']['decision'],
            'task_value': parallel['task_value']['algorithms'],
        }
    data = json.loads(quality_file.read_text(encoding='utf-8'))
    if not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], dict):
        raise ValueError('quality.json 应包含一条轨迹的结果')
    episode = data[0]
    results = episode.get('results')
    if isinstance(results, list) and not results and parallel is not None:
        return {
            'decision': parallel['overall_decision'],
            'algos': {},
            'data_quality_decision': parallel['data_quality']['decision'],
            'task_value_decision': parallel['task_value']['decision'],
            'task_value': parallel['task_value']['algorithms'],
        }
    if episode.get('decision') not in DECISION or not isinstance(results, list) or not results:
        raise ValueError('quality.json 缺少有效结论或算法结果')
    algos = {}
    for raw in results:
        result = AlgorithmResult.from_dict(raw)
        if (not isinstance(result.algorithm, str) or not result.algorithm or not result.items
                or result.algorithm in algos or raw.get('level') != result.level
                or any(not isinstance(i.target, str) or not isinstance(i.reason, str) for i in result.items)):
            raise ValueError('quality.json 的算法结果不完整或不一致')
        algos[result.algorithm] = raw
    if episode['decision'] != 'failed' and episode['decision'] != decide(
            [AlgorithmResult.from_dict(r) for r in algos.values()]):
        raise ValueError('quality.json 的轨迹结论与算法结果不一致')
    if parallel is None:
        return {'decision': episode['decision'], 'algos': algos}
    if parallel['data_quality']['decision'] not in (None, episode['decision']):
        raise ValueError('decisions.json 的数据质量结论与 quality.json 不一致')
    return {
        'decision': parallel['overall_decision'],
        'algos': algos,
        'data_quality_decision': parallel['data_quality']['decision'],
        'task_value_decision': parallel['task_value']['decision'],
        'task_value': parallel['task_value']['algorithms'],
    }


def problems(result):
    """[(target, level, text)] worth showing: everything but plain passes."""
    out = []
    for item in result['items']:
        level = item['verdict'] if item['status'] == 'checked' else item['status']
        if level != 'PASS':
            text = clean_reason(item['reason'])
            if item.get('remedy'):
                text = text.rstrip('。；;') + f'。怎么修：{item["remedy"]}'
            out.append((item['target'], level, text))
    return out


def chip(verdict):
    word, tone, meaning = LEVEL.get(verdict, (str(verdict), 'na', ''))
    return f'<span class="chip {tone}" title="{esc(meaning)}">{esc(word)}</span>'


def short_note(result):
    """Keep source-selection bookkeeping in JSON, not the quality summary."""
    note = result.get('note', '').partition('本次未检查：')[0].rstrip('；')
    if any(i['status'] == 'failed' for i in result['items']) and ('没跑完' in note or not note):
        counts = Counter(i['verdict'] if i['status'] == 'checked' else i['status'] for i in result['items'])
        parts = [f'{LEVEL[v][0]}{n}项' for v, n in counts.items() if v != 'failed']
        parts.append(f'{counts["failed"]}项原因见详情')
        return '，'.join(parts)
    return note


def readable_log(bag):
    """Keep machine summaries in JSON; preserve actual error/traceback text in HTML."""
    log = bag.get('log', '')
    try:
        summary = json.loads(log)
    except (ValueError, TypeError):
        return log
    if (isinstance(summary, dict) and isinstance(summary.get('run_id'), str)
            and isinstance(summary.get('status_counts'), dict)
            and set(summary) <= {'run_id', 'episodes', 'status_counts', 'status'}
            and summary.get('status') in ('success', 'partial_success', 'failed')):
        code = bag.get('returncode')
        return ('检测进程退出码：' + str(code) + '。' if code is not None else '') + '具体原因见各算法详情，完整日志保存在运行记录中。'
    return log


def _decision_chip(decision):
    if decision is None:
        return '<span class="chip na">未设判定</span>'
    word, tone, meaning = DECISION.get(decision, (str(decision), 'na', ''))
    return f'<span class="chip {tone}" title="{esc(meaning)}">{esc(word)}</span>'


def _clip(text, limit=48):
    text = re.sub(r'\s+', ' ', str(text or '')).strip().rstrip('。；;')
    return text if len(text) <= limit else text[:limit].rstrip('，；：、 ') + '…'


def _first_clause(text):
    text = clean_reason(text or '')
    return re.split(r'[；;。]', text, maxsplit=1)[0].strip()


def _fmt_ms_dur(ms):
    ms = float(ms)
    return f'{ms / 1000:.1f} 秒' if ms >= 1000.0 else f'{ms:.0f} ms'


def _fmt_cause_text(category, topic='', time_loc='', detail=''):
    """Unified one-line format: 【问题分类】 topic（时间位置）：问题详情"""
    head = f'【{category}】'
    topic = (topic or '').strip()
    time_loc = (time_loc or '').strip()
    detail = (detail or '').strip().rstrip('。；;')
    if topic == '—':
        topic = ''
    if time_loc == '—':
        time_loc = ''
    loc = ''
    if topic and time_loc:
        loc = f'{topic}（{time_loc}）'
    elif topic:
        loc = topic
    elif time_loc:
        loc = f'（{time_loc}）'
    if loc and detail:
        return f'{head} {loc}：{detail}'
    if loc:
        return f'{head} {loc}'
    if detail:
        return f'{head} {detail}'
    return head


def _make_cause(level, category, *, topic='', time_loc='', detail='', tag=None):
    rank = _PROBLEM_RANK[level]
    topic = (topic or '').strip()
    time_loc = (time_loc or '').strip()
    detail = (detail or '').strip().rstrip('。；;')
    return {
        'rank': rank,
        'level': level,
        'category': category,
        'tag': tag or category,
        'topic': topic,
        'time': time_loc,
        'detail': detail,
        'text': _fmt_cause_text(category, topic, time_loc, detail),
    }


def _strip_inner_parens(text):
    """Turn '第 5.0 秒（第 250 条起，共 2 条）' into '第 5.0 秒，第 250 条起' to avoid nested parens."""
    text = re.sub(r'（([^（）]+)）', r'，\1', str(text or ''))
    text = re.sub(r'，\s*，', '，', text)
    return text.strip('，；; ')


def _extract_time_fallback(text):
    """Extract a concise relative-time or clock-time location from free text if present."""
    text = str(text or '')
    m = re.search(r'第\s*[\d.]+\s*[–-]\s*[\d.]+\s*秒(?:（[^）]{1,24}）)?', text)
    if m:
        return _strip_inner_parens(m.group(0))
    m = re.search(r'(?:第\s*[\d.]+\s*秒|\d{2}:\d{2}:\d{2}(?:\.\d+)?)\s*起\s*[\d.]+\s*(?:毫秒|ms|秒)', text)
    if m:
        return m.group(0).strip()
    m = re.search(r'第\s*[\d.]+\s*秒(?:处|附近)?', text)
    if m:
        return m.group(0).strip()
    return ''


def _numeric_item_causes(target, item_level, reason, algo_name):
    """Parse one Numeric_Check item into one or more structured causes with topic + start/duration."""
    reason = clean_reason(reason or '')
    topic = target if target and target != '本条' else ''
    out = []

    if '全臂长时静止' in reason or '长时静止' in reason:
        idle_topic = '双臂与夹爪' if ('双臂' in reason or '双臂' in (target or '')) else '机械臂与夹爪'
        m_span = re.search(r'第\s*([\d.]+)\s*[–-]\s*([\d.]+)\s*秒', reason)
        m_pos = re.search(r'（(任务中途|开头|结尾|首尾)）', reason)
        m_dur = re.search(r'连续静止\s*([\d.]+)\s*秒', reason)
        m_gap = re.search(r'已扣除\s*([\d.]+)\s*秒停录空档', reason)
        m_lim = re.search(r'超过\s*([\d.]+)\s*秒上限', reason)
        m_more = re.search(r'另有\s*(\d+)\s*段', reason)
        time_parts = []
        if m_span:
            time_parts.append(f'第 {m_span.group(1)}–{m_span.group(2)} 秒')
        if m_dur:
            time_parts.append(f'有效 {m_dur.group(1)} 秒' if m_gap else f'持续 {m_dur.group(1)} 秒')
        time_loc = '，'.join(time_parts)
        if m_more and time_loc:
            time_loc += f' 等 {int(m_more.group(1)) + 1} 段'
        pos_txt = m_pos.group(1) if m_pos else ''
        lim_txt = f'连续静止超 {m_lim.group(1)} 秒上限' if m_lim else '连续静止超限'
        gap_txt = f'（已扣除 {m_gap.group(1)} 秒停录空档）' if m_gap else ''
        detail = f'{pos_txt}{lim_txt}{gap_txt}'
        out.append(_make_cause(item_level, '长时静止', topic=idle_topic, time_loc=time_loc, detail=detail))
        return out

    if 'NaN' in reason or 'Inf' in reason:
        m_row = re.search(r'最早出现在(第\s*\d+\s*行)', reason)
        time_loc = f'最早{m_row.group(1)}' if m_row else ''
        detail = _clip(re.sub(r'，最早出现在第\s*\d+\s*行', '', _first_clause(reason)), 72)
        out.append(_make_cause(item_level, '数值含 NaN/Inf', topic=topic, time_loc=time_loc, detail=detail))

    if '超出 yaml 写的范围' in reason:
        out.append(_make_cause(item_level, '数值超范围', topic=topic, time_loc='', detail=_clip(_first_clause(reason), 72)))

    if '关节读数卡住' in reason:
        m_s = re.search(
            r'(第\s*[\d.]+\s*秒|\d{2}:\d{2}:\d{2}(?:\.\d+)?)\s*起\s*([\d.]+)\s*秒读数不变',
            reason,
        )
        m_mv = re.search(r'最远\s*([\d.]+\s*cm)', reason)
        time_loc = f'{m_s.group(1)}起，持续 {m_s.group(2)} 秒' if m_s else ''
        detail = f'关节读数不变但末端在动（最远 {m_mv.group(1)}）' if m_mv else '关节读数不变但末端在动'
        out.append(_make_cause(item_level, '关节读数卡住', topic=topic, time_loc=time_loc, detail=detail))

    if '速度超过' in reason:
        m_cnt = re.search(r'(\d+)\s*段速度超过\s*([^：]+)：', reason)
        m_evt = re.search(
            r'(第\s*\d+\s*关节)(?:\s*(第\s*[\d.]+\s*秒|\d{2}:\d{2}:\d{2}(?:\.\d+)?)\s*起\s*([\d.]+)\s*秒)?，峰值\s*([\d.]+)',
            reason,
        )
        time_loc = ''
        if m_evt and m_evt.group(2) and m_evt.group(3):
            time_loc = f'{m_evt.group(2)}起，持续 {m_evt.group(3)} 秒'
        if m_cnt and int(m_cnt.group(1)) > 1 and time_loc:
            time_loc += f' 等 {m_cnt.group(1)} 段'
        if m_evt:
            lim = f'（上限 {m_cnt.group(2).strip()}）' if m_cnt else ''
            detail = f'{m_evt.group(1)}峰值 {m_evt.group(4)} rad/s{lim}'
            if m_cnt and int(m_cnt.group(1)) > 1 and not time_loc:
                detail += f'，共 {m_cnt.group(1)} 段'
        else:
            detail = _clip(_first_clause(reason), 72)
        out.append(_make_cause(item_level, '关节速度超限', topic=topic, time_loc=time_loc, detail=detail))

    if '动过之后数值连续不变' in reason:
        m_cnt = re.search(r'(\d+)\s*处“动过之后数值连续不变”', reason)
        m_evt = re.search(
            r'(第\s*\d+\s*(?:关节|分量))\s*(第\s*[\d.]+\s*秒|\d{2}:\d{2}:\d{2}(?:\.\d+)?)\s*起\s*([\d.]+)\s*毫秒(?:（(\d+\s*个样本)）)?',
            reason,
        )
        if m_evt:
            part, start_txt, dur_ms, samples = m_evt.group(1), m_evt.group(2), float(m_evt.group(3)), m_evt.group(4)
            sep_s = ' ' if start_txt and start_txt[-1].isascii() else ''
            time_loc = f'{start_txt}{sep_s}起，持续 {_fmt_ms_dur(dur_ms)}'
            if m_cnt and int(m_cnt.group(1)) > 1:
                time_loc += f' 等 {m_cnt.group(1)} 处'
            samp_txt = f'（{samples}）' if samples else ''
            detail = f'{part}连续不变{samp_txt}'
        else:
            ms_vals = [float(x) for x in re.findall(r'([\d.]+)\s*毫秒', reason)]
            time_loc = f'最长 {_fmt_ms_dur(max(ms_vals))}' if ms_vals else ''
            detail = _clip(_first_clause(reason), 72)
        out.append(_make_cause(item_level, '疑似数值冻结', topic=topic, time_loc=time_loc, detail=detail))

    if not out:
        if '超出关节限位' in reason:
            out.append(_make_cause(item_level, '关节超限位', topic=topic, detail=_clip(_first_clause(reason), 72)))
        elif '末端位姿连续多帧读数完全不变' in reason:
            out.append(_make_cause(item_level, '末端位姿冻结', topic=topic, detail=_clip(_first_clause(reason), 72)))
        elif '相邻帧' in reason and '跳变' in reason:
            m_cnt = re.search(r'超阈值\s*(\d+)\s*处', reason)
            m_evt = re.search(
                r'(第\s*\d+\s*关节)\s*(第\s*[\d.]+\s*秒|\d{2}:\d{2}:\d{2}(?:\.\d+)?|第\s*\d+\s*行)(?:（([^）]+)）)?',
                reason,
            )
            if m_evt:
                joint_txt, loc_txt, extra = m_evt.group(1), m_evt.group(2), m_evt.group(3) or ''
                m_diff = re.search(r'跳变\s*([\d.]+\s*rad)', extra)
                m_row = re.search(r'(第\s*\d+\s*行)', extra)
                time_loc = f'{loc_txt}，{m_row.group(1)}' if (m_row and loc_txt != m_row.group(1)) else loc_txt
                cnt = int(m_cnt.group(1)) if m_cnt else 1
                if cnt > 1:
                    time_loc += f' 等 {cnt} 处'
                diff_part = f'相邻帧跳变 {m_diff.group(1)}' if m_diff else '相邻帧位置跳变超阈值'
                detail = f'{joint_txt}{diff_part}' + (f'（共 {cnt} 处）' if cnt > 1 else '')
                out.append(_make_cause(item_level, '关节数值跳变', topic=topic, time_loc=time_loc, detail=detail))
            else:
                out.append(_make_cause(item_level, '关节数值跳变', topic=topic, detail=_clip(_first_clause(reason), 72)))
        else:
            out.append(_make_cause(
                item_level, f'{algo_name}{LEVEL[item_level][0]}',
                topic=topic, time_loc=_extract_time_fallback(reason), detail=_clip(_first_clause(reason), 72),
            ))
    return out


def _dedup_item_cause(target, item_level, reason):
    """Parse one Dedup_Check item into a structured cause with topic + occurrence location."""
    reason = clean_reason(reason or '')
    topic = target if target and target != '本条' else ''
    is_seq_only = ('序列号重复' in reason and '时间戳重复' not in reason)
    cat = '序列号重复' if is_seq_only else '时间戳重复'

    time_loc = ''
    m_loc = re.search(r'主要出现在\s*([^。]+)', reason)
    if m_loc:
        loc_raw = m_loc.group(1).strip()
        m_more = re.search(r'等\s*(\d+)\s*处$', loc_raw)
        first_loc = loc_raw.split('、', 1)[0].strip()
        first_loc = re.sub(r'\s*等\s*\d+\s*处$', '', first_loc)
        # Turn '第 5.0 秒（第 250 条起，共 2 条）' into '第 5.0 秒，第 250 条起'
        m_fl = re.match(r'(第\s*[\d.]+\s*秒)（(第\s*\d+\s*条起)(?:，共\s*\d+\s*条)?）', first_loc)
        if m_fl:
            time_loc = f'{m_fl.group(1)}，{m_fl.group(2)}'
        else:
            time_loc = _strip_inner_parens(first_loc)
        if m_more:
            time_loc += f' 等 {m_more.group(1)} 处'
        elif '、' in loc_raw:
            n_listed = len(loc_raw.split('、'))
            time_loc += f' 等 {n_listed} 处'
    else:
        time_loc = _extract_time_fallback(reason)

    m_cnt = re.search(r'发现\s*(\d+)\s*次时间戳重复（占\s*([^，）]+)', reason)
    if m_cnt:
        parts = [f'重复 {m_cnt.group(1)} 次（占 {m_cnt.group(2)}）']
        m_adj = re.search(r'最长连续\s*(\d+)\s*条', reason)
        if m_adj:
            parts.append(f'相邻最长连 {m_adj.group(1)} 条')
        m_nonadj = re.search(r'非相邻回跳/复用\s*(\d+)\s*次', reason)
        if m_nonadj:
            parts.append(f'非相邻复用 {m_nonadj.group(1)} 次')
        detail = '，'.join(parts)
    else:
        detail = _clip(_first_clause(reason), 72)

    return _make_cause(item_level, cat, topic=topic, time_loc=time_loc, detail=detail)


def _dq_causes(algo, result, names):
    """Extract a list of structured cause dicts for a non-PASS quality algorithm."""
    level = result['level']
    if level not in _PROBLEM_RANK:
        return []
    algo_name = names.get(algo, algo)
    note = short_note(result)
    found = [(w, v, r) for w, v, r in problems(result) if v in _PROBLEM_RANK]
    found.sort(key=lambda item: _PROBLEM_RANK[item[1]])

    if level == 'failed':
        detail = _clip(_first_clause(found[0][2]), 72) if found and found[0][2] else '执行未完成，见下方日志'
        topic = found[0][0] if found and found[0][0] and found[0][0] != '本条' else ''
        return [_make_cause(level, f'{algo_name}未跑完', topic=topic, detail=detail)]

    if algo == 'Structure_Check':
        reason = clean_reason(found[0][2]) if found else (note or '')
        first = _first_clause(reason)
        if '数据太短' in reason:
            m_s = re.search(r'只有\s*([\d.]+)\s*秒', reason)
            m_min = re.search(r'至少\s*([\d.]+)\s*秒', reason)
            time_loc = f'总长 {m_s.group(1)} 秒' if m_s else ''
            detail = f'低于机型要求（至少 {m_min.group(1)} 秒）' if m_min else _clip(first, 64)
            return [_make_cause(level, '数据太短', topic='整条数据', time_loc=time_loc, detail=detail)]
        causes = []
        m_cam = re.search(r'缺少必需相机：([^；。]+)', reason)
        if m_cam:
            tag = _clip(_first_clause(note), 28) if note else '缺少必需相机'
            causes.append(_make_cause(level, '缺少必需相机', topic=_clip(m_cam.group(1), 64), detail='必需相机缺失', tag=tag))
        m_top = re.search(r'缺少必需通道：([^；。]+)', reason)
        if m_top:
            tag = _clip(_first_clause(note), 28) if note else '缺少必需通道'
            causes.append(_make_cause(level, '缺少必需通道', topic=_clip(m_top.group(1), 64), detail='必需通道缺失', tag=tag))
        m_cal_missing = re.search(r'缺少标定话题：([^；。]+)', reason)
        if m_cal_missing:
            causes.append(_make_cause(
                level, '缺少标定话题', topic=m_cal_missing.group(1).strip(),
                detail='标定话题缺失', tag='缺少标定话题',
            ))
        m_cal_empty = re.search(r'标定话题无消息：([^；。]+)', reason)
        if m_cal_empty:
            causes.append(_make_cause(
                level, '标定无消息', topic=m_cal_empty.group(1).strip(),
                detail='标定话题消息数为 0', tag='标定无消息',
            ))
        m_cal_dec = re.search(r'标定消息解码失败（([^）]+)）(?:：([^；。]+))?', reason)
        if m_cal_dec:
            causes.append(_make_cause(
                level, '标定解码失败', topic=m_cal_dec.group(1).strip(),
                detail=_clip(m_cal_dec.group(2) or '标定消息解码失败', 120), tag='标定解码失败',
            ))
        m_cal_inv = re.search(r'标定无效（([^）]+)）(?:：([^；。]+))?', reason)
        if m_cal_inv:
            causes.append(_make_cause(
                level, '标定无效', topic=m_cal_inv.group(1).strip(),
                detail=_clip(m_cal_inv.group(2) or '标定参数无效', 120), tag='标定无效',
            ))
        if causes:
            return causes
        cat = _clip(_first_clause(note or first), 28) or f'{algo_name}{LEVEL[level][0]}'
        return [_make_cause(level, cat, detail=_clip(first or note, 72), tag=cat)]

    if algo == 'Root_Cause' and (found or note):
        reason = clean_reason(found[0][2]) if found else (note or '')
        if '周期性丢帧' in reason or '周期性间隔' in reason or (note and '周期性丢帧' in note):
            m_ch = re.search(
                r'周期性丢帧(?:（[^）]*）)?[：:]\s*([^：；。]+?)[：:]\s*未解释\s*([\d/]+)\s*次，中位间隔\s*([\d.]+\s*ms)，最大间隔\s*([\d.]+\s*ms)',
                reason,
            )
            m_n = re.search(r'周期性丢帧（共\s*(\d+)\s*路', reason)
            if m_ch:
                ch = m_ch.group(1).strip()
                if m_n and int(m_n.group(1)) > 1:
                    ch = f'{ch} 等 {m_n.group(1)} 路'
                return [_make_cause(
                    level, '周期性丢帧', topic=ch,
                    time_loc=f'周期性出现，最大间隔 {m_ch.group(4)}',
                    detail=f'未解释 {m_ch.group(2)} 次，中位间隔 {m_ch.group(3)}',
                )]
            return [_make_cause(level, '周期性丢帧', detail=_clip(note or _first_clause(reason), 72))]
        if '断流超' in reason or '超过 3 秒上限' in reason or (note and '断流超' in note):
            m_span = re.search(r'发生于：([^；。]+)', reason)
            time_loc = _strip_inner_parens(m_span.group(1).split('、', 1)[0]) if m_span else _extract_time_fallback(reason)
            m_all = re.search(r'(全部\s*\d+\s*路同时中断(?:，最长为\s*\S+\s*[\d.]+\s*秒)?)', reason)
            topics = re.findall(r'(?<![A-Za-z0-9_])/[A-Za-z][A-Za-z0-9_./-]*', reason)
            if m_all and topics:
                n_all = re.search(r'全部\s*(\d+)\s*路', m_all.group(1))
                topic = f'{topics[0]} 等全部 {n_all.group(1)} 路' if n_all else topics[0]
            elif topics:
                uniq = list(dict.fromkeys(topics))
                topic = f'{uniq[0]} 等 {len(uniq)} 路' if len(uniq) > 1 else uniq[0]
            else:
                topic = '多路通道'
            detail = _clip(note or _first_clause(reason), 72)
            return [_make_cause(level, '通道断流超限', topic=topic, time_loc=time_loc, detail=detail)]
        if '单路中断' in reason or '单路断档' in reason or '只有一路中断' in reason or (note and '单路中断' in note):
            m_one = re.search(
                r'(/\S+|[^\s：；，]+)\s+(第\s*[\d.]+–[\d.]+\s*秒)（断\s*([^，）]+)(?:，共\s*(\d+)\s*处)?）',
                reason,
            )
            m_n = re.search(r'共\s*(\d+)\s*路', reason)
            if m_one:
                ch = m_one.group(1)
                if m_n and int(m_n.group(1)) > 1:
                    ch = f'{ch} 等 {m_n.group(1)} 路'
                time_loc = f'{m_one.group(2)}，断 {m_one.group(3)}'
                cnt_txt = f'，共 {m_one.group(4)} 处' if m_one.group(4) else ''
                return [_make_cause(level, '单路数据中断', topic=ch, time_loc=time_loc, detail=f'其余通道未同时中断{cnt_txt}')]
            return [_make_cause(level, '单路数据中断', time_loc=_extract_time_fallback(reason), detail=_clip(note or _first_clause(reason), 72))]
        if '跨通道' in reason or '多路' in reason:
            m_gap = re.search(
                r'(?:跨通道长间隔|多路[^（(：:]*长间隔)[^0-9]*?(\d+)\s*次[^最大]*?最大\s*([\d.]+\s*(?:ms|秒))',
                reason,
            )
            m_inv = re.search(r'涉及\s*([^），；;。]+(?:（[^）]*）)?)', reason)
            if m_inv:
                inv_raw = m_inv.group(1).strip().rstrip('）')
                inv_topics = list(dict.fromkeys(re.findall(r'(?<![A-Za-z0-9_])/[A-Za-z][A-Za-z0-9_./-]*', inv_raw)))
                m_cnt_ch = re.match(r'(\d+(?:/\d+)?\s*路)', inv_raw)
                if inv_topics and m_cnt_ch:
                    topic = f'{inv_topics[0]} 等 {m_cnt_ch.group(1)}'
                elif inv_topics:
                    topic = f'{inv_topics[0]} 等 {len(inv_topics)} 路' if len(inv_topics) > 1 else inv_topics[0]
                else:
                    topic = inv_raw
            else:
                topic = '多路同步'
            m_span = re.search(r'(?:最长\s*\d+\s*处|发生于)：([^；。]+)', reason)
            if m_span:
                first_span = _strip_inner_parens(m_span.group(1).split('、', 1)[0])
                time_loc = first_span
            else:
                time_loc = _extract_time_fallback(reason)
            if m_gap:
                dur_txt = m_gap.group(2).strip()
                if dur_txt.endswith('ms') and not dur_txt.endswith(' ms'):
                    dur_txt = dur_txt[:-2].strip() + ' ms'
                detail = f'共 {m_gap.group(1)} 次，最大 {dur_txt}'
                if '非良性' in reason or '区间之外' in reason:
                    detail += '（非良性停顿，疑似卡顿/丢帧）'
                return [_make_cause(level, '跨通道长间隔', topic=topic, time_loc=time_loc, detail=detail)]
            return [_make_cause(level, '跨通道长间隔', topic=topic, time_loc=time_loc, detail=_clip(_first_clause(reason), 72))]

    if algo == 'Check_Timestamp' and found:
        reason = clean_reason(found[0][2])
        if '子任务切换跳帧' in reason:
            m_j = re.search(r'(第\s*[\d.]+\s*秒)处相机空档（([\d.]+)\s*毫秒）(.+?)(?:；|。|$)', reason)
            m_n = re.search(r'共\s*(\d+)\s*处', reason)
            n_jumps = int(m_n.group(1)) if m_n else len(re.findall(r'相机空档（', reason))
            if m_j:
                t_txt, gap_ms, body = m_j.group(1), float(m_j.group(2)), m_j.group(3)
                time_loc = f'{t_txt}处，空档 {_fmt_ms_dur(gap_ms)}'
                if n_jumps > 1:
                    time_loc += f' 等 {n_jumps} 处'
                m_cam = re.search(r'（(/[^，）]+)，([^）]+)）', body)
                if m_cam:
                    topic = m_cam.group(1)
                    detail = f'空档前后画面显著变化（{m_cam.group(2)}）'
                else:
                    m_side = re.search(r'([左右]臂|\S+)末端位移\s*([\d.]+\s*厘米)', body)
                    topic = m_side.group(1) if m_side else '相机/机械臂'
                    detail = f'空档期间末端位移 {m_side.group(2)}' if m_side else _clip(body, 64)
                return [_make_cause(level, '子任务切换跳帧', topic=topic, time_loc=time_loc, detail=detail)]
            return [_make_cause(level, '子任务切换跳帧', time_loc=_extract_time_fallback(reason), detail=_clip(_first_clause(reason), 72))]
        if '断流超' in reason or (note and '断流超' in note):
            m_t = re.search(r'(第\s*[\d.]+\s*秒)处', reason)
            m_d = re.search(r'中断\s*([\d.]+)\s*秒', reason)
            time_loc = ''
            if m_t and m_d:
                time_loc = f'{m_t.group(1)}起，中断 {m_d.group(1)} 秒'
            elif m_t:
                time_loc = f'{m_t.group(1)}处'
            topics = list(dict.fromkeys(re.findall(r'(?<![A-Za-z0-9_])/[A-Za-z][A-Za-z0-9_./-]*', reason)))
            m_all = re.search(r'全部\s*(\d+)\s*路', reason)
            if m_all and topics:
                topic = f'{topics[0]} 等全部 {m_all.group(1)} 路'
            elif m_all:
                topic = m_all.group(0)
            elif topics:
                topic = f'{topics[0]} 等 {len(topics)} 路' if len(topics) > 1 else topics[0]
            else:
                topic = '多路通道'
            detail = _clip(note or _first_clause(reason), 72)
            return [_make_cause(level, '通道断流超限', topic=topic, time_loc=time_loc, detail=detail)]
        if '画面跳帧未完成检查' in reason:
            m_u = re.search(r'画面跳帧未完成检查（([^：]+)：([^）]+)）', reason)
            topic = m_u.group(1) if m_u else ''
            detail = m_u.group(2) if m_u else _clip(_first_clause(reason), 72)
            return [_make_cause(level, '画面跳帧未查', topic=topic, detail=detail)]
        if '画面和动作配不上' in reason:
            return [_make_cause(level, '画面动作时间不重合', topic='跨模态时间轴', time_loc='全程', detail=_clip(_first_clause(reason), 72))]
        m_mean = re.search(r'(\d+)\s*路平均\s*([\d.]+)\s*分', reason)
        if m_mean:
            n_ch, avg = m_mean.group(1), m_mean.group(2)
            m_worst = re.search(
                r'分数最低的：([^（：:\s]+?)(?:（([^）]*)）)?\s*(?:是对照相机|和\s*[^，：:\s]+\s*对比)[^：:。]*?(\d+)\s*分[：:]([^。]+)',
                reason,
            )
            if m_worst:
                w_name, w_topic, w_score, w_body = m_worst.group(1), m_worst.group(2), m_worst.group(3), m_worst.group(4)
                topic = w_topic if (w_topic and w_topic.startswith('/')) else w_name
                cues = []
                m_maxg = re.search(r'最长一次隔了\s*([\d.]+)\s*毫秒', w_body)
                if m_maxg:
                    cues.append(f'最长间隔 {_fmt_ms_dur(float(m_maxg.group(1)))}')
                m_p99 = re.search(r'最差的 1% (?:帧|画面)[^0-9]*?差\s*([\d.]+)\s*毫秒', w_body)
                if m_p99:
                    cues.append(f'P99 误差 {_fmt_ms_dur(float(m_p99.group(1)))}')
                m_cov = re.search(r'只有\s*([\d.]+%)\s*的帧找到了', w_body)
                if m_cov:
                    cues.append(f'覆盖率 {m_cov.group(1)}')
                m_iou = re.search(r'录制时间段只重合\s*([\d.]+%)', w_body)
                if m_iou:
                    cues.append(f'时段重合 {m_iou.group(1)}')
                elif '录制时间段完全不重合' in w_body:
                    cues.append('时段完全不重合')
                cue_txt = f'（{"，".join(cues[:2])}）' if cues else ''
                detail = f'{n_ch} 路平均 {avg} 分，最差 {w_score} 分{cue_txt}'
            else:
                topic = f'共 {n_ch} 路'
                detail = f'{n_ch} 路平均 {avg} 分'
            return [_make_cause(level, f'{algo_name}{LEVEL[level][0]}', topic=topic, time_loc='全程', detail=detail)]
        m_shared = re.search(r'只查有没有跳帧：(.+?)(?:。|$)', reason)
        if m_shared:
            m_g = re.search(r'(第\s*[\d.]+\s*秒)（空\s*([\d.]+)\s*秒）', m_shared.group(1))
            time_loc = f'{m_g.group(1)}处，空档 {m_g.group(2)} 秒' if m_g else ''
            return [_make_cause(level, '画面动作跳帧', topic='共用时间轴', time_loc=time_loc, detail=_clip(m_shared.group(1), 64))]

    if algo == 'Numeric_Check' and found:
        causes = []
        for target, worst_level, reason in found:
            causes.extend(_numeric_item_causes(target, worst_level, reason, algo_name))
        return causes

    if algo == 'Dedup_Check':
        if found:
            return [_dedup_item_cause(target, worst_level, reason) for target, worst_level, reason in found]
        if note:
            return [_make_cause(level, '时间戳重复', detail=_clip(note, 72))]

    if algo == 'Video_Integrity' and found:
        causes = []
        for target, worst_level, reason in found:
            reason = clean_reason(reason)
            topic = target if target and target != '本条' else ''
            cat = '镜头污渍' if '镜头污渍' in reason else '画面冻结' if '画面冻结' in reason else '画面质量异常'
            m_loc = re.search(r'（出现在\s*([^）]+)）', reason)
            time_loc = _strip_inner_parens(m_loc.group(1)) if m_loc else '全程抽检'
            detail = _clip(re.sub(r'（出现在\s*[^）]+）', '', _first_clause(reason)), 72)
            causes.append(_make_cause(worst_level, cat, topic=topic, time_loc=time_loc, detail=detail))
        return causes

    if algo == 'Action_Smoothness' and found:
        causes = []
        for target, worst_level, reason in found:
            reason = clean_reason(reason)
            topic = target if target and target != '本条' else ''
            m_frz = re.search(r'(第\s*[\d.]+\s*秒)起位置读数完全不变\s*([\d.]+)\s*秒', reason)
            if m_frz:
                causes.append(_make_cause(
                    worst_level, '末端位姿冻结', topic=topic,
                    time_loc=f'{m_frz.group(1)}起，持续 {m_frz.group(2)} 秒',
                    detail='运动中末端位置读数突然不变',
                ))
                continue
            m_w = re.search(r'最抖在(第\s*[\d.]+\s*秒附近)', reason)
            m_still = re.search(r'停住时（([\d.]+\s*秒)）', reason)
            time_loc = m_w.group(1) if m_w else (f'停住共 {m_still.group(1)}' if m_still else '')
            m_acc = re.search(r'抖动加速度\s*([\d.]+\s*米/秒²（复核线\s*[^）]+）)', reason)
            detail = f'停住时抖动加速度 {m_acc.group(1)}' if m_acc else _clip(_first_clause(reason), 72)
            causes.append(_make_cause(worst_level, '动作抖动', topic=topic, time_loc=time_loc, detail=detail))
        return causes

    if algo == 'Reset_Detection' and found:
        causes = []
        for target, worst_level, reason in found:
            reason = clean_reason(reason)
            m_side = re.match(r'([左右]臂|/\S+)(开头|结尾)', reason)
            topic = m_side.group(1) if m_side else (target if target and target != '本条' else '')
            pos = m_side.group(2) if m_side else ''
            m_t = re.search(r'(第\s*[\d.]+\s*秒)', reason)
            time_loc = f'{pos}，{m_t.group(1)}' if (pos and m_t) else (pos or (m_t.group(1) if m_t else ''))
            causes.append(_make_cause(worst_level, '首尾未复位', topic=topic, time_loc=time_loc, detail=_clip(_first_clause(reason), 72)))
        return causes

    if algo == 'Sync_Check':
        reason = clean_reason(found[0][2]) if found else (note or '')
        topics = list(dict.fromkeys(re.findall(r'(?<![A-Za-z0-9_])/[A-Za-z][A-Za-z0-9_./-]*', reason or note or '')))
        topic = (f'{topics[0]} 等 {len(topics)} 路' if len(topics) > 1 else topics[0]) if topics else '多路时钟'
        if (note and '时钟差' in note) or '时钟差' in reason:
            cat = '设备时钟未对准（可救）' if level == 'SALVAGE' else '设备时钟未对准'
            return [_make_cause(level, cat, topic=topic, time_loc='全程偏移', detail=_clip(note or _first_clause(reason), 72))]
        if (note and '时钟漂移' in note) or '时钟漂移' in reason:
            return [_make_cause(level, '时钟漂移', topic=topic, time_loc='录制中途', detail=_clip(note or _first_clause(reason), 72))]
        if (note and '共同时段' in note) or '晚开始' in reason or '早结束' in reason:
            return [_make_cause(level, '采集时段未对齐', topic=topic, time_loc='起止时段', detail=_clip(note or _first_clause(reason), 72))]
        return [_make_cause(level, f'{algo_name}{LEVEL[level][0]}', topic=topic, detail=_clip(_first_clause(reason) or note, 72))]

    if found:
        causes = []
        for target, worst_level, reason in found:
            reason = clean_reason(reason)
            topic = target if target and target != '本条' else ''
            causes.append(_make_cause(
                worst_level, f'{algo_name}{LEVEL[worst_level][0]}',
                topic=topic, time_loc=_extract_time_fallback(reason), detail=_clip(_first_clause(reason), 72),
            ))
        return causes

    if note:
        return [_make_cause(level, f'{algo_name}{LEVEL[level][0]}', detail=_clip(note, 72))]
    return [_make_cause(level, f'{algo_name}{LEVEL[level][0]}')]


def _dq_cause(algo, result, names):
    """Return the highest-priority (severity_rank, unified_text, category_label) for a quality algorithm."""
    causes = _dq_causes(algo, result, names)
    if not causes:
        return None
    top = min(causes, key=lambda c: c['rank'])
    return top['rank'], top['text'], top['category']


def _tv_cause(valgo, vinfo, names):
    """Convert one non-PASS task_value summary entry into a structured cause dict."""
    vlevel = _TV_LEVEL.get(vinfo.get('decision'), 'failed')
    if vlevel not in _PROBLEM_RANK:
        return None
    vname = names.get(valgo, valgo)
    raw_reason = clean_reason(vinfo.get('reason') or '')
    first = _first_clause(raw_reason)
    if vlevel == 'failed':
        return _make_cause(vlevel, f'{vname}未跑完', detail=_clip(first or '执行未完成，见下方详情', 72))
    if valgo == 'Initial_Placement_Assessment':
        if '目标不唯一' in first:
            cat = f'{vname}：目标不唯一'
            detail = re.sub(r'^目标不唯一[：:]\s*', '', first)
        elif '位置和 SOP 不符' in first:
            cat = f'{vname}：位置不符'
            detail = re.sub(r'^位置和 SOP 不符[：:]\s*', '', first)
        elif '没找到' in first:
            cat = f'{vname}：物体未检出'
            detail = first
        else:
            cat = f'{vname}{LEVEL[vlevel][0]}'
            detail = first
        return _make_cause(
            vlevel, cat, topic='头部相机首帧', time_loc='首帧，第 0.0 秒',
            detail=_clip(detail or first, 72),
        )
    if valgo == 'Hand_Intervention':
        spans = re.findall(r'([\d.]+)-([\d.]+)s', raw_reason)
        if spans:
            time_loc = f'第 {spans[0][0]}–{spans[0][1]} 秒'
            if len(spans) > 1:
                time_loc += f' 等 {len(spans)} 处'
            detail = re.sub(r'^[\d.]+-[\d.]+s\s*', '', first)
        else:
            time_loc = _extract_time_fallback(raw_reason)
            detail = first
        cat = '人手介入' if vlevel == 'EXCLUDE' else ('疑似人手入镜' if '人手' in raw_reason else f'{vname}{LEVEL[vlevel][0]}')
        return _make_cause(vlevel, cat, topic='多视角相机', time_loc=time_loc, detail=_clip(detail or first, 72))
    return _make_cause(
        vlevel, f'{vname}{LEVEL[vlevel][0]}',
        time_loc=_extract_time_fallback(raw_reason), detail=_clip(first, 72),
    )


def _episode_causes(bag, algos, value_algos, names):
    """Collect sorted structured cause dicts across data_quality and task_value."""
    causes = []
    algos_map = bag.get('algos') or {}
    for algo in algos:
        res = algos_map.get(algo)
        if res is not None:
            for item in _dq_causes(algo, res, names):
                item['algorithm'] = algo
                causes.append(item)
    tv_map = bag.get('task_value') or {}
    for valgo in value_algos:
        vinfo = tv_map.get(valgo)
        if not vinfo:
            continue
        entry = _tv_cause(valgo, vinfo, names)
        if entry is not None:
            entry['algorithm'] = valgo
            causes.append(entry)
    causes.sort(key=lambda c: c['rank'])
    return causes


def _cause_to_issue(cause):
    """Export one structured cause for JSON consumers (matches HTML Summary table, without row index)."""
    lvl_code = cause['level']
    lvl_label = LEVEL.get(lvl_code, (str(lvl_code),))[0]
    return {
        'level': lvl_label,
        'level_code': lvl_code,
        'algorithm': cause.get('algorithm') or '',
        'category': cause['category'],
        'topic': cause['topic'],
        'time_position': cause['time'],
        'details': cause['detail'],
        'summary': cause['text'],
    }


def episode_issues(bag, *, algorithm_ids=None, extra_names=None):
    """Structured issue list for one episode, identical to the HTML Summary table (without row numbers)."""
    algos_map = bag.get('algos') or {}
    tv_map = bag.get('task_value') or {}
    if algorithm_ids is not None:
        algos = list(algorithm_ids)
    elif tv_map and not algos_map:
        algos = []
    else:
        algos = list(ORDER) + sorted(set(algos_map) - set(ORDER))
    value_algos = sorted(tv_map) if tv_map else []
    names = algorithm_names()
    if extra_names:
        for ident, label in extra_names.items():
            if ident not in names and label:
                names[ident] = label
    causes = _episode_causes(bag, algos, value_algos, names)
    return [_cause_to_issue(c) for c in causes]


def _episode_one_liner(bag, causes):
    """Short unified-format reason for one episode, focusing on the deciding issues."""
    dec = bag['decision']
    if dec == 'keep':
        return '各项检查通过，可直接使用'
    if dec == 'failed':
        return '运行失败，请展开下方详情查看日志'
    if not causes:
        return DECISION.get(dec, ('', '', '见下方详情'))[2]
    primary_rank = causes[0]['rank']
    primary = [c for c in causes if c['rank'] == primary_rank]
    shown = primary[:2] if len(primary) >= 2 else causes[:2]
    text = '；'.join(c['text'] for c in shown)
    if len(causes) > len(shown):
        text += f'（等共 {len(causes)} 项）'
    return text


def _episode_brief_html(bag, causes):
    """Render unified-format vertical list when an episode has >=2 issues, single unified line otherwise."""
    dec = bag['decision']
    if dec in ('keep', 'failed') or len(causes) <= 1:
        return esc(_episode_one_liner(bag, causes))
    shown = causes[:4]
    items_html = ''.join(f'<li>{esc(c["text"])}</li>' for c in shown)
    more = f'<div class="muted">其余 {len(causes) - len(shown)} 项见下方详情</div>' if len(causes) > len(shown) else ''
    return f'<ol class="cause-list">{items_html}</ol>{more}'


def _format_topic_cell(topic):
    """Wrap ROS-like topic/channel paths in <code> while keeping Chinese labels and fractions plain."""
    if not topic or topic == '—':
        return '<span class="muted">—</span>'
    parts = re.split(r'((?<![A-Za-z0-9_])/[A-Za-z][A-Za-z0-9_./-]*)', topic)
    if len(parts) == 1:
        return esc(topic)
    rendered = []
    for p in parts:
        if not p:
            continue
        rendered.append(f'<code>{esc(p)}</code>' if p.startswith('/') else esc(p))
    return ''.join(rendered)


def _render_summary_table(causes, *, limit=8):
    """Structured localization table for single-episode Summary card (with 1-based row numbers)."""
    shown = causes[:limit]
    rows_html = []
    for idx, c in enumerate(shown, 1):
        topic_html = _format_topic_cell(c['topic'])
        time_html = esc(c['time']) if c['time'] else '<span class="muted">—</span>'
        detail_html = esc(c['detail']) if c['detail'] else '<span class="muted">—</span>'
        rows_html.append(
            '<tr>'
            f'<td class="idx-cell">{idx}</td>'
            f'<td class="lvl-cell">{chip(c["level"])}</td>'
            f'<td class="cat-cell">{esc(c["category"])}</td>'
            f'<td class="topic-cell">{topic_html}</td>'
            f'<td class="time-cell">{time_html}</td>'
            f'<td class="detail-cell">{detail_html}</td>'
            '</tr>'
        )
    more = (
        f'<p class="muted" style="margin:6px 0 0">其余 {len(causes) - len(shown)} 项见下方逐条详情</p>'
        if len(causes) > len(shown) else ''
    )
    return (
        '<div class="summary-table-wrap"><table class="summary-table">'
        '<thead><tr><th class="idx-cell">序号</th><th>级别</th><th>问题分类</th><th>涉及通道 / Topic</th><th>时间位置</th><th>问题详情</th></tr></thead>'
        f'<tbody>{"".join(rows_html)}</tbody></table></div>{more}'
    )


def _build_summary_html(bags, decisions, episode_causes, has_value):
    """Top inspector-friendly Summary section (single-episode or batch)."""
    total = len(bags)
    if total == 1:
        b = bags[0]
        dec = b['decision']
        word, tone, _ = DECISION.get(dec, (str(dec), 'na', ''))
        causes = episode_causes[0]
        one_liner = _episode_one_liner(b, causes)
        table_html = ''
        if dec not in ('keep', 'failed') and causes:
            lead = {
                'exclude': f'这条数据建议排除，共发现 {len(causes)} 项问题：',
                'salvage': f'这条数据可修复后使用，共发现 {len(causes)} 项问题：',
                'review': f'这条数据需要人工复核，共发现 {len(causes)} 项问题：',
                'unassessed': f'这条数据尚未完整评估，共发现 {len(causes)} 项问题：',
            }.get(dec, f'{word}，共发现 {len(causes)} 项问题：')
            table_html = _render_summary_table(causes)
        else:
            lead = {
                'keep': '这条数据通过全部检查，可以直接使用。',
                'exclude': f'这条数据建议排除：{one_liner}。',
                'salvage': f'这条数据可修复后使用：{one_liner}。',
                'review': f'这条数据需要人工复核：{one_liner}。',
                'unassessed': f'这条数据尚未完整评估：{one_liner}。',
                'failed': '这条数据质检运行失败，请展开下方详情查看日志。',
            }.get(dec, f'{word}：{one_liner}。')
        layers = ''
        if has_value:
            layers = (
                '<p class="summary-layers muted">'
                f'数据质量层：{_decision_chip(b.get("data_quality_decision"))} '
                f'· 任务价值层：{_decision_chip(b.get("task_value_decision"))}'
                '</p>'
            )
        return (
            f'<section class="summary-hero tone-{tone}">'
            f'<div class="summary-head"><span class="chip {tone}">{esc(word)}</span>'
            f'<span class="summary-ep">{esc(b["name"])}</span></div>'
            f'<p class="summary-lead">{esc(lead)}</p>'
            f'{layers}{table_html}'
            '</section>'
        )

    if decisions.get('keep') == total:
        lead = f'共 {total} 条数据，全部通过，可以直接使用。'
        hero_tone = 'ok'
    else:
        parts = [f'{label} {decisions[key]} 条' for key, label in _SUMMARY_ORDER if decisions.get(key)]
        lead = f'共 {total} 条数据：{"，".join(parts)}。'
        hero_tone = ('bad' if decisions.get('exclude') or decisions.get('failed')
                     else 'fix' if decisions.get('salvage')
                     else 'info' if decisions.get('unassessed')
                     else 'warn')

    cat_counts = Counter()
    for b, causes in zip(bags, episode_causes):
        if b['decision'] == 'keep':
            continue
        primary_rank = causes[0]['rank'] if causes else None
        ep_cats = {c['tag'] for c in causes if c['rank'] == primary_rank} if primary_rank is not None else set()
        for cat in ep_cats:
            cat_counts[cat] += 1
    top_issues_html = ''
    if cat_counts:
        tags = ''.join(
            f'<span class="issue-tag">{esc(cat)} <b>{n} 条</b></span>'
            for cat, n in cat_counts.most_common(5)
        )
        top_issues_html = f'<div class="summary-issues"><span class="muted">主要问题：</span>{tags}</div>'

    cards = ''.join(
        f'<div class="card {DECISION[d][1]}"><strong>{decisions[d]}</strong>{DECISION[d][0]}'
        f'<small>{DECISION[d][2]}</small></div>'
        for d in DECISION if decisions[d]
    )
    layer_hint = '<p class="muted" style="margin:6px 0 0">以上结论已综合数据质量与任务价值两层并列判定：两层全通过才建议保留，任一层含排除项即建议排除。</p>' if has_value else ''
    return (
        f'<section class="summary-hero tone-{hero_tone}">'
        f'<p class="summary-lead">{esc(lead)}</p>'
        f'{top_issues_html}'
        f'<div class="cards">{cards}</div>'
        f'{layer_hint}'
        '</section>'
    )


def page(bags, info, *, algorithm_ids=None, title='批量质检报告', extra_names=None):
    rank = list(DECISION)
    bags = sorted(bags, key=lambda b: (rank.index(b['decision']) if b['decision'] in rank else 9, b['name']))
    has_value = any(b.get('task_value') for b in bags)
    value_algos = sorted({a for b in bags for a in (b.get('task_value') or {})}) if has_value else []
    decisions = Counter(b['decision'] for b in bags)
    levels = {c['level'] for b in bags for c in b['algos'].values()}
    if has_value:
        levels |= {_TV_LEVEL.get(v.get('decision'), 'failed')
                   for b in bags for v in (b.get('task_value') or {}).values()}
    legend = ''.join(f'<li>{chip(v)} {esc(LEVEL[v][2])}</li>'
                     for v in LEVEL if (v in ('PASS', 'REVIEW', 'SALVAGE', 'EXCLUDE') or v in levels))
    if algorithm_ids is not None:
        algos = list(algorithm_ids)
    elif has_value and not any(b['algos'] for b in bags):
        algos = []
    else:
        algos = list(ORDER) + sorted({a for b in bags for a in b['algos']} - set(ORDER))
    names = algorithm_names()
    if extra_names:
        for ident, label in extra_names.items():
            if ident not in names and label:
                names[ident] = label
    layer_head = '<th>数据质量层</th><th>任务价值层</th>' if has_value else ''
    head = layer_head + ''.join(f'<th>{esc(names.get(a, a))}</th>' for a in algos)
    rows, details, issues = [], [], {a: [] for a in algos}
    value_rows = []
    brief_rows = []
    episode_causes = []

    for i, b in enumerate(bags):
        word, tone, _ = DECISION.get(b['decision'], (b['decision'], 'na', ''))
        name = f'<a href="#bag{i}">{esc(b["name"])}</a> <span class="chip {tone}">{esc(word)}</span>'
        causes = _episode_causes(b, algos, value_algos, names)
        episode_causes.append(causes)
        one_liner = _episode_one_liner(b, causes)
        brief_layer = ''
        if has_value:
            brief_layer = (
                f'<td>{_decision_chip(b.get("data_quality_decision"))}</td>'
                f'<td>{_decision_chip(b.get("task_value_decision"))}</td>'
            )
        brief_rows.append(
            f'<tr><th><a href="#bag{i}">{esc(b["name"])}</a></th>'
            f'<td><span class="chip {tone}">{esc(word)}</span></td>'
            f'{brief_layer}'
            f'<td class="wrap">{_episode_brief_html(b, causes)}</td></tr>'
        )

        tds, lines = [], []
        if has_value:
            dq_dec = b.get('data_quality_decision')
            tv_dec = b.get('task_value_decision')
            tds.append(f'<td>{_decision_chip(dq_dec)}</td>')
            tds.append(f'<td>{_decision_chip(tv_dec)}</td>')
        for algo in algos:
            c = b['algos'].get(algo)
            if c is None:
                tds.append('<td></td>')
                continue
            found = problems(c)
            tip = '\n'.join(f'{w}：{r}' for w, v, r in found)
            tds.append(f'<td title="{esc(tip)}">{chip(c["level"])}<small>{esc(short_note(c))}</small></td>')
            if c['level'] in PROBLEM:
                issues[algo].append((i, b, c))
            reasons = ''.join(f'<li>{chip(v)} <b>{esc(w)}</b> {esc(r)}</li>' for w, v, r in found)
            lines.append(f'<tr><td>{esc(names.get(algo, algo))}</td><td>{chip(c["level"])} '
                         f'<span class="muted">{esc(short_note(c))}</span>' + (f'<ul>{reasons}</ul>' if reasons else '')
                         + '</td></tr>')
        rows.append(f'<tr><th>{name}</th>' + ''.join(tds) + '</tr>')
        v_lines = []
        if has_value:
            tv_map = b.get('task_value') or {}
            v_tds = [f'<td>{_decision_chip(b.get("task_value_decision"))}</td>']
            for valgo in value_algos:
                vinfo = tv_map.get(valgo)
                if vinfo is None:
                    v_tds.append('<td></td>')
                    continue
                vlevel = _TV_LEVEL.get(vinfo.get('decision'), 'failed')
                vreason = clean_reason(vinfo.get('reason') or '')
                vverdict = vinfo.get('verdict') or ''
                note = vreason or (vverdict if vlevel != 'PASS' else '')
                v_tds.append(f'<td title="{esc(vreason or vverdict)}">{chip(vlevel)}<small>{esc(note)}</small></td>')
                v_lines.append(
                    f'<tr><td>{esc(names.get(valgo, valgo))}</td><td>{chip(vlevel)}'
                    + (f'<ul><li>{esc(vreason)}</li></ul>' if vreason else '') + '</td></tr>'
                )
            value_rows.append(f'<tr><th>{name}</th>' + ''.join(v_tds) + '</tr>')
        extra = f'<table class="detail">{"".join(lines)}</table>' if b['algos'] else ''
        if v_lines:
            extra += f'<p class="muted">任务价值层（并列判定）</p><table class="detail">{"".join(v_lines)}</table>'
        if b.get('log') or b['decision'] == 'failed':
            extra += f'<pre>{esc(readable_log(b))}</pre>'
        kept = f'<p class="muted">完整框架输出（含单条报告和视频证据）：{esc(b["kept"])}</p>' if b.get('kept') else ''
        details.append(f'<details id="bag{i}"><summary>{esc(b["name"])} <span class="chip {tone}">{esc(word)}</span> '
                       f'<span class="muted">{esc(one_liner)}</span></summary>'
                       f'<p class="muted">{esc(b["source"])} · '
                       f'{str(b["size_mb"]) + " MB · " if b.get("size_mb") is not None else ""}用时 {b["seconds"]:.0f} 秒</p>'
                       f'{kept}{extra}</details>')

    sections = []
    problem_algo_count = 0
    for algo in algos:
        found = issues[algo]
        if found:
            problem_algo_count += 1
        tally = Counter(LEVEL[c['level']][0] for _, _, c in found if c['level'] != 'failed')
        summary_parts = [f'{k} {n} 条' for k, n in tally.items()]
        without_verdict = sum(c['level'] == 'failed' for _, _, c in found)
        if without_verdict:
            summary_parts.append(f'{without_verdict} 条原因见详情')
        summary = '，'.join(summary_parts) or '没有排除、可救或复核项'
        def _section_note(res):
            txt = short_note(res)
            if not txt or re.fullmatch(r'\d+\s*项：.*', txt):
                return ''
            return f' <span class="muted">{esc(txt)}</span>'

        body = ''.join(f'<li><a href="#bag{i}">{esc(b["name"])}</a> {chip(c["level"])}{_section_note(c)}<ul>'
                       + ''.join(f'<li><b>{esc(w)}</b> {esc(r)}</li>' for w, v, r in problems(c) if v in PROBLEM) + '</ul></li>'
                       for i, b, c in found)
        has_review = any(
            result.get('level') == 'REVIEW'
            or any(item.get('verdict') == 'REVIEW' for item in result['items'])
            for _, _, result in found
        )
        text = guide(algo) if has_review else ''
        how = f'<p class="guide">怎么复核：{esc(text)}</p>' if text else ''
        sections.append(f'<details><summary>{esc(names.get(algo, algo))} <span class="muted">{summary}</span></summary>'
                        f'{how}<ul>{body}</ul></details>')

    value_section = ''
    if has_value:
        vhead = ''.join(f'<th>{esc(names.get(a, a))}</th>' for a in value_algos)
        value_section = (
            '<h3>任务价值层一览 <span class="muted">与数据质量层并列判定：两层全通过才建议保留，任一层排除整条排除</span></h3>'
            f'<div class="scroll"><table><thead><tr><th>数据</th><th>任务价值层</th>{vhead}</tr></thead>'
            f'<tbody>{"".join(value_rows)}</tbody></table></div>'
        )

    parallel_note = ('数据质量层与任务价值层并列判定：两层全部通过才建议保留，任一层含排除项整条即为“含建议排除项”。'
                     if has_value else '')
    summary_html = _build_summary_html(bags, decisions, episode_causes, has_value)

    brief_section = ''
    if len(bags) > 1:
        brief_layer_head = '<th>数据质量层</th><th>任务价值层</th>' if has_value else ''
        brief_section = (
            '<h2>逐条结论清单 <span class="muted">按严重度排序，点击数据名跳转下方完整详情</span></h2>'
            f'<div class="brief-wrap"><table class="brief-table"><thead><tr><th>数据</th><th>结论</th>{brief_layer_head}<th>问题定位摘要</th></tr></thead>'
            f'<tbody>{"".join(brief_rows)}</tbody></table></div>'
        )

    matrix_inner = ''
    if algos or has_value:
        dq_matrix = (
            '<div class="scroll"><table><thead><tr><th>数据</th>'
            f'{head}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
            if algos else ''
        )
        matrix_hint = f'共 {len(algos)} 项质量算法' + (f' + {len(value_algos)} 项价值算法' if has_value else '')
        matrix_inner = (
            f'<details class="tech-panel"><summary>逐算法检查矩阵 <span class="muted">（{matrix_hint}，点击展开完整表格）</span></summary>'
            f'{dq_matrix}{value_section}</details>'
        )

    by_algo_panel = ''
    if sections:
        algo_hint = f'{problem_algo_count} 项发现问题' if problem_algo_count else '全部无异常'
        by_algo_panel = (
            f'<details class="tech-panel"><summary>按算法汇总问题 <span class="muted">（{algo_hint}）</span></summary>'
            f'{"".join(sections)}</details>'
        )

    footer_meta = (
        '<section class="footer-meta">'
        f'<div class="box"><b>结论怎么读</b><ul>{legend}</ul>'
        '<span class="muted">每个算法对每一项（一条手臂、一路相机、一个字段）给出 通过／复核／可救／排除 之一，没法检查的写明原因。'
        '表格格子显示该算法最差的一项。整条的结论：有“排除”就是“含建议排除项”；否则有“可救”就是“可救”；'
        f'否则有“复核”就是“建议复核”；其余是“建议保留”。“不适用”不影响结论。{parallel_note}</span></div>'
        f'<p class="muted" style="margin:10px 0 0">输入：{esc(info["inputs"])} · 用时 {info["seconds"]:.0f} 秒（同时 {info["jobs"]} 条）<br>'
        f'机器人配置：{esc(info["profile"])}<br>'
        '每条由框架 <code>edc run</code> 运行所选算法；本页只汇总算法写下的结论和原因，不计算新分数、不做总分。</p>'
        '</section>'
    )

    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{esc(title)} · {esc(info['robot'])}</title><style>
body{{margin:0;background:#f3f6f8;color:#192d3d;font:14px/1.6 system-ui,"Microsoft YaHei",sans-serif}}
main{{max-width:1400px;margin:24px auto;padding:0 16px}}h1{{margin:0 0 4px}}h2{{margin:24px 0 10px;font-size:17px}}h3{{margin:16px 0 8px;font-size:15px}}
.muted{{color:#586c7c;font-size:13px}}a{{color:#155f83}}.box{{background:#f9fbfc;border-radius:8px;padding:10px 14px;margin-top:8px}}
.box ul{{margin:4px 0;padding-left:18px}}
.summary-hero{{background:#fff;border-radius:12px;padding:16px 20px;margin:14px 0 20px;border-left:6px solid #5b86bd;box-shadow:0 1px 4px rgba(25,45,61,.06)}}
.summary-hero.tone-ok{{border-left-color:#3b9b5e}}.summary-hero.tone-warn{{border-left-color:#d89b1a}}
.summary-hero.tone-bad{{border-left-color:#d0524a}}.summary-hero.tone-fix{{border-left-color:#8b5cc4}}
.summary-hero.tone-info{{border-left-color:#5b86bd}}
.summary-head{{display:flex;align-items:center;gap:10px;margin-bottom:6px}}
.summary-ep{{font-weight:600;font-size:15px}}
.summary-lead{{margin:0;font-size:16px;font-weight:600;color:#142533}}
.summary-layers{{margin:8px 0 0}}.summary-points{{margin:8px 0 0;padding-left:20px}}.summary-points li{{margin:4px 0;font-size:14px;color:#192d3d}}
.summary-table-wrap{{margin-top:10px;overflow-x:auto;border:1px solid #e3eaef;border-radius:8px}}
.summary-table{{width:100%;border-collapse:collapse;font-size:13px}}
.summary-table thead th{{background:#f3f7fa;color:#415667;font-weight:600;white-space:nowrap;position:static}}
.summary-table td{{padding:7px 10px;border-bottom:1px solid #edf2f6;vertical-align:middle}}
.summary-table tbody tr:last-child td{{border-bottom:none}}
.summary-table .idx-cell{{white-space:nowrap;width:1%;text-align:center;color:#586c7c;font-variant-numeric:tabular-nums}}
.summary-table .lvl-cell,.summary-table .cat-cell{{white-space:nowrap;width:1%}}
.summary-table .cat-cell{{font-weight:600;color:#142533}}
.summary-table .topic-cell{{word-break:break-all;min-width:140px}}
.summary-table .topic-cell code{{background:#f1f5f9;color:#155f83;padding:1px 6px;border-radius:4px;font-size:12px;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}}
.summary-table .time-cell{{white-space:nowrap;font-variant-numeric:tabular-nums;color:#2c4254}}
.summary-table .detail-cell{{white-space:normal;word-break:break-word;color:#2b3e4f}}
.cause-list{{margin:0;padding-left:18px}}.cause-list li{{margin:2px 0}}
.summary-issues{{margin:10px 0 12px;display:flex;flex-wrap:wrap;align-items:center;gap:6px}}
.issue-tag{{display:inline-block;background:#f1f5f8;border:1px solid #d9e2ea;border-radius:6px;padding:2px 8px;font-size:13px}}
.cards{{display:flex;gap:10px;flex-wrap:wrap;margin-top:10px}}
.card{{background:#f9fbfc;border-radius:8px;padding:10px 14px;border-left:4px solid;min-width:170px;flex:1}}
.card strong{{font-size:24px;margin-right:8px}}.card small{{display:block;color:#586c7c;font-size:12px}}
.brief-wrap,.scroll{{overflow-x:auto;background:#fff;border-radius:10px}}
table{{border-collapse:collapse;width:100%}}
td,th{{padding:7px 10px;border-bottom:1px solid #e3eaef;text-align:left;vertical-align:top}}
.scroll td,.scroll th{{white-space:nowrap}}.brief-table td.wrap{{white-space:normal;word-break:break-word}}
.brief-table th{{white-space:nowrap}}
thead th{{background:#eef3f6;position:sticky;top:0}}tbody th{{font-weight:500}}
td small{{display:block;color:#586c7c;font-size:12px}}tr:hover td,tr:hover th{{background:#f7fafc}}
.chip{{display:inline-block;padding:1px 8px;border-radius:5px;font-size:12px;font-weight:600;cursor:help}}
.ok{{background:#e3f4ea;color:#1d6b3a;border-color:#3b9b5e}}.warn{{background:#fff2d6;color:#7a5200;border-color:#d89b1a}}
.bad{{background:#fde4e2;color:#9a2f2a;border-color:#d0524a}}.info{{background:#e6eef8;color:#2d527f;border-color:#5b86bd}}
.na{{background:#eef1f3;color:#66737d;border-color:#aab4bb}}.fix{{background:#f1e8fb;color:#5b2d8a;border-color:#8b5cc4}}
.guide{{background:#f7f9fb;border-left:3px solid #5b86bd;padding:6px 10px;margin:8px 0;font-size:13px}}
details{{background:#fff;border-radius:10px;margin:8px 0;padding:10px 16px}}summary{{cursor:pointer;font-weight:600}}
details.tech-panel{{background:#fff;border:1px solid #e1e8ee}}details.tech-panel>details{{border:1px solid #eef2f5}}
details ul{{margin:6px 0;padding-left:18px}}details li{{margin:3px 0}}.detail td:first-child{{width:150px;white-space:nowrap}}
pre{{white-space:pre-wrap;background:#f4f6f8;padding:10px;font-size:12px}}
.footer-meta{{margin-top:24px;padding-top:8px;border-top:1px solid #dce5ec}}
</style></head><body><main>
<h1>{esc(title)} · {esc(info['robot'])}</h1>
<p class="muted">共 {len(bags)} 条 · {esc(info['finished'])} 完成</p>
{summary_html}
{brief_section}
<h2>技术明细 <span class="muted">默认折叠，排查具体算法指标时展开</span></h2>
{matrix_inner}
{by_algo_panel}
<h2>逐条详情 <span class="muted">点击展开每条数据的完整记录</span></h2>
{''.join(details)}
{footer_meta}
</main></body></html>'''
