"""用 batch 报告的模板把已有的一次运行画成 HTML，不重新判断结果。"""
from collections import Counter
from datetime import datetime
import json
from pathlib import Path

from edc.execution.decisions import evaluate_decisions
from edc.reporting.batch import DECISION, page
from edc.reporting.text import esc


def _decision_chip(decision):
    if decision is None:
        return '<span class="chip na">未设判定</span>'
    word, tone, meaning = DECISION.get(decision, (str(decision), 'na', ''))
    return f'<span class="chip {tone}" title="{esc(meaning)}">{esc(word)}</span>'


def _parallel_summary_html(decisions):
    """Render parallel combined decision summary (data_quality x task_value)."""
    counts = Counter(row['overall_decision'] for row in decisions if row.get('overall_decision'))
    cards = ''.join(
        f'<div class="card {DECISION[d][1]}"><strong>{counts[d]}</strong>{DECISION[d][0]}'
        f'<small>{DECISION[d][2]}</small></div>'
        for d in DECISION if counts[d]
    )
    rows = []
    for row in decisions:
        v_algos = row['task_value']['algorithms']
        v_notes = [f"{aid}：{'通过' if info['decision'] == 'keep' else info['reason'] or info['verdict']}"
                   for aid, info in v_algos.items()]
        rows.append(
            f"<tr><th>{esc(row['episode'])}</th>"
            f"<td>{_decision_chip(row['overall_decision'])}</td>"
            f"<td>{_decision_chip(row['data_quality']['decision'])}</td>"
            f"<td>{_decision_chip(row['task_value']['decision'])}"
            f"<small>{esc('；'.join(v_notes))}</small></td></tr>"
        )
    return (
        '<section class="parallel-decision">'
        '<h2>综合结论（数据质量 × 任务价值并列判定）</h2>'
        '<p class="muted">数据质量与任务价值各自独立评估、并列汇总：两层全部通过才建议保留，任一层含排除项则整条建议排除，其余按可救／未评估完／复核从严合并。</p>'
        f'<div class="cards">{cards}</div>'
        '<div class="scroll" style="margin-top:10px"><table>'
        '<thead><tr><th>数据</th><th>综合结论</th><th>数据质量层</th><th>任务价值层</th></tr></thead>'
        f"<tbody>{''.join(rows)}</tbody></table></div>"
        '</section>'
    )


def write_run_report(output, run_dir, quality, *, seconds, episode_seconds, decisions=None):
    output, run_dir = Path(output), Path(run_dir)
    from edc.schemas import RUN, require_schema
    metadata = require_schema(json.loads((run_dir / 'run.json').read_text(encoding='utf-8')), RUN)
    algorithm_ids = [a['id'] for a in metadata['algorithms'] if a['category'] in {'data_quality', 'quality'}]
    value_specs = [a for a in metadata['algorithms'] if a['category'] in {'task_value', 'value'}]
    policy_specs = [a for a in metadata['algorithms'] if a['category'] == 'policy_value']
    if not algorithm_ids and not value_specs and not policy_specs:
        return None
    sources = {e['id']: e['source'] for e in metadata['dataset']['episodes']}
    bags = [{'name': row['episode'], 'source': sources[row['episode']],
             'decision': row['decision'],
             'algos': {r['algorithm']: r for r in row['results'] if r['algorithm'] in algorithm_ids},
             'seconds': episode_seconds[row['episode']], 'kept': str(output)}
            for row in quality]
    info = {'robot': metadata['profile'].get('id', '未指定'),
            'inputs': metadata['dataset']['source'], 'profile': str(run_dir / 'run.json'),
            'finished': f'{datetime.now():%Y-%m-%d %H:%M}', 'seconds': seconds, 'jobs': 1}
    html = page(bags, info, algorithm_ids=algorithm_ids, title='质检报告') if algorithm_ids else None
    if html and value_specs:
        if decisions is None:
            decisions = evaluate_decisions(run_dir, [row['episode'] for row in quality], quality)
        if any(row['task_value']['decision'] is not None for row in decisions):
            html = html.replace('<h2>整体结论</h2>', _parallel_summary_html(decisions) + '<h2>数据质量整体结论</h2>', 1)
    report = run_dir / 'report.html'
    if value_specs or policy_specs:
        from edc.reporting import value
        loaded = value.load_records(output, run_dir, value_specs)
        policy_loaded = value.load_records(output, run_dir, policy_specs)
        for destination in (report, output / 'report.html'):
            content = value.sections(output, run_dir, destination.parent, loaded) if loaded else ''
            if policy_loaded:
                from edc.reporting.policy import sections
                content += sections(output, run_dir, destination.parent, policy_loaded)
            rendered = (html.replace('</style>', value.STYLE + '</style>', 1)
                        .replace('</main>', content + '</main>', 1) if html else value.page(content, metadata, title=("策略价值评估报告" if policy_specs and not value_specs else "价值评估报告" if policy_specs else "任务价值评估报告")))
            destination.write_text(rendered, encoding='utf-8')
    else:
        report.write_text(html, encoding='utf-8')
        (output / 'report.html').write_text(html, encoding='utf-8')
    return report.relative_to(output).as_posix()
