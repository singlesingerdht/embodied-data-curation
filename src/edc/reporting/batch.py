"""多条 episode 汇成一页 HTML 报告。只展示统一结果（edc.algorithms.base），自己不做任何判断。"""
import json
import math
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
_TV_LEVEL = {'keep': 'PASS', 'review': 'REVIEW', 'salvage': 'SALVAGE', 'exclude': 'EXCLUDE', 'unassessed': 'failed'}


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


_TONE_COLOR = {'ok': '#3b9b5e', 'warn': '#d89b1a', 'bad': '#d0524a', 'fix': '#8b5cc4', 'info': '#5b86bd', 'na': '#9aa5b1'}
_ALGO_PALETTE = ('#d0524a', '#e07a3d', '#d89b1a', '#5b86bd', '#8b5cc4', '#66737d')


def _svg_donut(slices, center_big, center_small, *, size=152, thickness=24):
    total = sum(v for _, v, _ in slices)
    r = (size - thickness) / 2
    cx = cy = size / 2
    circ = 2 * math.pi * r
    offset = 0.0
    segs = []
    if total > 0:
        for label, val, color in slices:
            if val <= 0:
                continue
            frac = val / total
            dash = frac * circ
            segs.append(
                f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="none" stroke="{color}" '
                f'stroke-width="{thickness}" stroke-dasharray="{dash:.2f} {circ - dash:.2f}" '
                f'stroke-dashoffset="{-offset:.2f}" transform="rotate(-90 {cx:.1f} {cy:.1f})">'
                f'<title>{esc(label)}：{val}（{frac * 100:.1f}%）</title></circle>'
            )
            offset += dash
    else:
        segs.append(
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="none" stroke="#3b9b5e" stroke-width="{thickness}"/>'
        )
    return (
        f'<svg class="donut" width="{size}" height="{size}" viewBox="0 0 {size} {size}" role="img" '
        f'aria-label="{esc(center_big)} {esc(center_small)}">'
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="none" stroke="#e9eff3" stroke-width="{thickness}"/>'
        + ''.join(segs)
        + f'<text x="{cx:.1f}" y="{cy - 2:.1f}" text-anchor="middle" font-size="18" font-weight="700" fill="#192d3d">{esc(center_big)}</text>'
        + f'<text x="{cx:.1f}" y="{cy + 15:.1f}" text-anchor="middle" font-size="11" fill="#586c7c">{esc(center_small)}</text>'
        + '</svg>'
    )


def _chart_legend(slices):
    total = sum(v for _, v, _ in slices)
    if not total:
        return '<ul class="chart-legend"><li><span class="dot" style="background:#3b9b5e"></span>全部检查项均无异常</li></ul>'
    items = []
    for label, val, color in slices:
        if val <= 0:
            continue
        pct = val / total * 100
        items.append(
            f'<li><span class="dot" style="background:{color}"></span>'
            f'<span class="lbl">{esc(label)}</span>'
            f'<span class="val"><b>{val}</b>（{pct:.1f}%）</span></li>'
        )
    return '<ul class="chart-legend">' + ''.join(items) + '</ul>'


def _summary_charts(total_bags, decisions, algos, issues, names):
    if not total_bags:
        return ''
    dec_slices = [
        (DECISION[d][0], decisions[d], _TONE_COLOR.get(DECISION[d][1], '#9aa5b1'))
        for d in DECISION if decisions[d]
    ]
    algo_counts = sorted(
        ((names.get(a, a), len(issues[a])) for a in algos if issues[a]),
        key=lambda item: (-item[1], item[0]),
    )
    if len(algo_counts) > 5:
        head = algo_counts[:5]
        other = sum(n for _, n in algo_counts[5:])
        algo_counts = head + [('其他算法', other)]
    algo_slices = [
        (label, count, _ALGO_PALETTE[idx % len(_ALGO_PALETTE)])
        for idx, (label, count) in enumerate(algo_counts)
    ]
    issue_total = sum(c for _, c in algo_counts)
    return (
        '<div class="charts">'
        '<div class="chart-card"><h3>结论占比分布</h3>'
        '<div class="chart-body">'
        f'{_svg_donut(dec_slices, f"{total_bags} 条", "评估总数")}'
        f'{_chart_legend(dec_slices)}'
        '</div></div>'
        '<div class="chart-card"><h3>问题检出算法分布 <span class="muted">（排除 / 复核 / 可救 / 失败）</span></h3>'
        '<div class="chart-body">'
        f'{_svg_donut(algo_slices, f"{issue_total} 项" if issue_total else "0 异常", "问题命中" if issue_total else "全部通过")}'
        f'{_chart_legend(algo_slices)}'
        '</div></div>'
        '</div>'
    )


def page(bags, info, *, algorithm_ids=None, title='批量质检报告'):
    rank = list(DECISION)
    bags = sorted(bags, key=lambda b: (rank.index(b['decision']) if b['decision'] in rank else 9, b['name']))
    has_value = any(b.get('task_value') for b in bags)
    value_algos = sorted({a for b in bags for a in (b.get('task_value') or {})}) if has_value else []
    decisions = Counter(b['decision'] for b in bags)
    cards = ''.join(f'<div class="card {DECISION[d][1]}"><strong>{decisions[d]}</strong>{DECISION[d][0]}'
                    f'<small>{DECISION[d][2]}</small></div>' for d in DECISION if decisions[d])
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
    layer_head = '<th>数据质量层</th><th>任务价值层</th>' if has_value else ''
    head = layer_head + ''.join(f'<th>{esc(names.get(a, a))}</th>' for a in algos)
    rows, details, issues = [], [], {a: [] for a in algos}
    value_rows = []
    for i, b in enumerate(bags):
        word, tone, _ = DECISION.get(b['decision'], (b['decision'], 'na', ''))
        name = f'<a href="#bag{i}">{esc(b["name"])}</a> <span class="chip {tone}">{esc(word)}</span>'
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
                    f'<tr><td>{esc(names.get(valgo, valgo))}</td><td>{chip(vlevel)} '
                    f'<span class="muted">{esc(vverdict)}</span>'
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
                       f'<span class="muted">{str(b["size_mb"]) + " MB · " if b.get("size_mb") is not None else ""}用时 {b["seconds"]:.0f} 秒</span></summary>'
                       f'<p class="muted">{esc(b["source"])}</p>{kept}{extra}</details>')
    sections = []
    for algo in algos:
        found = issues[algo]
        tally = Counter(LEVEL[c['level']][0] for _, _, c in found if c['level'] != 'failed')
        summary_parts = [f'{k} {n} 条' for k, n in tally.items()]
        without_verdict = sum(c['level'] == 'failed' for _, _, c in found)
        if without_verdict:
            summary_parts.append(f'{without_verdict} 条原因见详情')
        summary = '，'.join(summary_parts) or '没有排除、可救或复核项'
        body = ''.join(f'<li><a href="#bag{i}">{esc(b["name"])}</a> {chip(c["level"])} <span class="muted">{esc(short_note(c))}</span><ul>'
                       + ''.join(f'<li><b>{esc(w)}</b> {esc(r)}</li>' for w, v, r in problems(c) if v in PROBLEM) + '</ul></li>'
                       for i, b, c in found)
        text = guide(algo) if any(item['verdict'] in ('REVIEW', 'SALVAGE', 'EXCLUDE')
                                  for _, _, result in found for item in result['items']) else ''
        how = f'<p class="guide">怎么复核：{esc(text)}</p>' if text else ''
        sections.append(f'<details><summary>{esc(names.get(algo, algo))} <span class="muted">{summary}</span></summary>'
                        f'{how}<ul>{body}</ul></details>')
    value_section = ''
    if has_value:
        vhead = ''.join(f'<th>{esc(names.get(a, a))}</th>' for a in value_algos)
        value_section = (
            '<h2>任务价值层一览 <span class="muted">与数据质量层并列判定：两层全通过才建议保留，任一层排除整条排除</span></h2>'
            f'<div class="scroll"><table><thead><tr><th>数据</th><th>任务价值层</th>{vhead}</tr></thead>'
            f'<tbody>{"".join(value_rows)}</tbody></table></div>'
        )
    parallel_note = ('数据质量层与任务价值层并列判定：两层全部通过才建议保留，任一层含排除项整条即为“含建议排除项”。'
                     if has_value else '')
    charts_html = _summary_charts(len(bags), decisions, algos, issues, names)
    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{esc(title)} · {esc(info['robot'])}</title><style>
body{{margin:0;background:#f3f6f8;color:#192d3d;font:14px/1.6 system-ui,"Microsoft YaHei",sans-serif}}
main{{max-width:1400px;margin:24px auto;padding:0 16px}}h1{{margin:0 0 4px}}h2{{margin:28px 0 10px;font-size:18px}}
.muted{{color:#586c7c;font-size:13px}}a{{color:#155f83}}.box{{background:#fff;border-radius:10px;padding:10px 18px}}
.box ul{{margin:4px 0;padding-left:18px}}.cards{{display:flex;gap:12px;flex-wrap:wrap}}
.card{{background:#fff;border-radius:10px;padding:12px 16px;border-left:5px solid;min-width:200px;flex:1}}
.card strong{{font-size:28px;margin-right:8px}}.card small{{display:block;color:#586c7c}}
.charts{{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:12px;margin-top:12px}}
.chart-card{{background:#fff;border-radius:10px;padding:14px 18px}}
.chart-card h3{{margin:0 0 10px;font-size:15px}}
.chart-body{{display:flex;align-items:center;gap:16px;flex-wrap:wrap}}
.donut{{flex-shrink:0}}.chart-legend{{list-style:none;margin:0;padding:0;flex:1;min-width:160px;font-size:13px}}
.chart-legend li{{display:flex;align-items:center;gap:7px;margin:5px 0}}
.chart-legend .dot{{width:10px;height:10px;border-radius:3px;flex-shrink:0}}
.chart-legend .lbl{{flex:1}}.chart-legend .val{{white-space:nowrap;color:#586c7c}}
.scroll{{overflow:auto;max-height:460px;background:#fff;border-radius:10px;border:1px solid #e2ebf0}}table{{border-collapse:collapse;width:100%}}
td,th{{padding:6px 8px;border-bottom:1px solid #e3eaef;text-align:left;vertical-align:top}}
.scroll td,.scroll th{{white-space:nowrap}}thead th{{background:#eef3f6;position:sticky;top:0;z-index:2}}tbody th{{font-weight:500}}
.details-scroll{{max-height:460px;overflow-y:auto;padding-right:4px}}
td small{{display:block;color:#586c7c;font-size:12px}}tr:hover td,tr:hover th{{background:#f7fafc}}
.chip{{display:inline-block;padding:1px 8px;border-radius:5px;font-size:12px;font-weight:600;cursor:help}}
.ok{{background:#e3f4ea;color:#1d6b3a;border-color:#3b9b5e}}.warn{{background:#fff2d6;color:#7a5200;border-color:#d89b1a}}
.bad{{background:#fde4e2;color:#9a2f2a;border-color:#d0524a}}.info{{background:#e6eef8;color:#2d527f;border-color:#5b86bd}}
.na{{background:#eef1f3;color:#66737d;border-color:#aab4bb}}.fix{{background:#f1e8fb;color:#5b2d8a;border-color:#8b5cc4}}
.guide{{background:#f7f9fb;border-left:3px solid #5b86bd;padding:6px 10px;margin:8px 0;font-size:13px}}
details{{background:#fff;border-radius:10px;margin:8px 0;padding:10px 16px}}summary{{cursor:pointer;font-weight:600}}
details ul{{margin:6px 0;padding-left:18px}}details li{{margin:3px 0}}.detail td:first-child{{width:150px;white-space:nowrap}}
pre{{white-space:pre-wrap;background:#f4f6f8;padding:10px;font-size:12px}}
</style></head><body><main>
<h1>{esc(title)} · {esc(info['robot'])}</h1>
<p class="muted">{esc(info['inputs'])} · {len(bags)} 条 · {esc(info['finished'])} 完成，用时 {info['seconds']:.0f} 秒（同时 {info['jobs']} 条）<br>
机器人配置 {esc(info['profile'])}<br>
每条由框架 <code>edc run</code> 运行所选算法；本页只汇总算法写下的结论和原因，不计算新分数、不做总分。</p>
<div class="box"><b>结论怎么读</b><ul>{legend}</ul>
<span class="muted">每个算法对每一项（一条手臂、一路相机、一个字段）给出 通过／复核／可救／排除 之一，没法检查的写明原因。
表格格子显示该算法最差的一项。整条的结论：有“排除”就是“含建议排除项”；否则有“可救”就是“可救”；
否则有“复核”就是“建议复核”；其余是“建议保留”。“不适用”不影响结论。{parallel_note}</span></div>
<h2>整体结论</h2><div class="cards">{cards}</div>{charts_html}
<h2>逐条一览 <span class="muted">点名字看该条详情，鼠标停在格子上看原因</span></h2>
<div class="scroll"><table><thead><tr><th>数据</th>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table></div>
{value_section}
<h2>按算法看问题 <span class="muted">只列排除和复核</span></h2>{''.join(sections)}
<h2>逐条详情 <span class="muted">共 {len(details)} 条 · 框内滚动</span></h2><div class="details-scroll">{''.join(details)}</div>
</main></body></html>'''
