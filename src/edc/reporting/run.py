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


def _extract_policy_summary(policy_loaded):
    """Extract per-episode policy scores for display alongside quality/task-value layers."""
    from edc.execution.completeness import record_complete
    from edc.reporting.text import reports

    episodes = {}
    reference_episodes = set()
    algo_names = []
    for spec, record, _ in policy_loaded:
        algo_names.append(spec.get('id', ''))
        if record is None:
            continue
        eff = record.get('effective_params') or {}
        for ref_id in eff.get('validation_episode_ids') or []:
            if ref_id:
                reference_episodes.add(ref_id)
        for result in reports(record):
            for ref_id in result.get('reference_episode_ids') or []:
                if ref_id:
                    reference_episodes.add(ref_id)
            complete = record_complete(record) and result.get('assessment_complete') is True
            for row in result.get('episodes', []):
                ep_id = row.get('episode_id')
                if not ep_id:
                    continue
                rec_key = row.get('recommendation') if complete else 'unassessed'
                label, tone = {
                    'retain_candidate': ('建议保留', 'ok'),
                    'remove_candidate': ('建议筛除', 'warn'),
                    'unassessed': ('未完成', 'na'),
                }.get(rec_key, ('已评分', 'na'))
                episodes[ep_id] = {
                    'score': row.get('score'),
                    'sample_coverage': row.get('sample_coverage'),
                    'label': label,
                    'tone': tone,
                    'algorithm': spec.get('id', ''),
                }
    return {
        'episodes': episodes,
        'reference_episodes': reference_episodes,
        'algorithms': [a for a in algo_names if a],
    }


def _layer_nav_html(algorithm_ids, value_specs, policy_specs, policy_summary, *, excluded_episodes=None):
    """Render top quick-jump navigation bar across active evaluation layers."""
    excluded = excluded_episodes or set()
    links = []
    if algorithm_ids:
        links.append(
            f'<a href="#layer-quality">数据质量层'
            f'<span class="layer-badge">{len(algorithm_ids)} 项算法</span></a>'
        )
    if value_specs:
        links.append(
            f'<a href="#layer-task-value">任务价值层'
            f'<span class="layer-badge">{len(value_specs)} 项算法</span></a>'
        )
    if policy_specs:
        scored = sum(1 for ep_id in ((policy_summary or {}).get('episodes') or {}) if ep_id not in excluded)
        badge = f'{scored} 条已评分' if scored else f'{len(policy_specs)} 项算法'
        links.append(
            f'<a href="#layer-policy-value">策略价值层 · Policy Value'
            f'<span class="layer-badge">{badge}</span></a>'
        )
    if len(links) <= 1:
        return ''
    return f'<nav class="layer-nav" aria-label="三层评估导航"><strong>评估层级导航</strong>{"".join(links)}</nav>'


def _parallel_summary_html(decisions, policy_summary=None):
    """Render parallel combined decision summary (data_quality x task_value, plus independent policy_value display)."""
    counts = Counter(row['overall_decision'] for row in decisions if row.get('overall_decision'))
    cards = ''.join(
        f'<div class="card {DECISION[d][1]}"><strong>{counts[d]}</strong>{DECISION[d][0]}'
        f'<small>{DECISION[d][2]}</small></div>'
        for d in DECISION if counts[d]
    )
    policy_episodes = (policy_summary or {}).get('episodes') or {}
    reference_episodes = (policy_summary or {}).get('reference_episodes') or set()
    show_policy = bool(policy_episodes)
    rows = []
    for row in decisions:
        q_excluded = row['data_quality']['decision'] == 'exclude'
        if q_excluded:
            task_cell = '<td><span class="chip bad">已排除</span><small>数据质量层已排除，不进入任务价值评估</small></td>'
        else:
            v_algos = row['task_value']['algorithms']
            v_notes = [f"{aid}：{'通过' if info['decision'] == 'keep' else info['reason'] or info['verdict']}"
                       for aid, info in v_algos.items()]
            task_cell = f"<td>{_decision_chip(row['task_value']['decision'])}<small>{esc('；'.join(v_notes))}</small></td>"
        policy_cell = ''
        if show_policy:
            if q_excluded:
                policy_cell = '<td><span class="chip bad">已排除</span><small>数据质量层已排除，不进入策略价值评分</small></td>'
            elif row['episode'] in reference_episodes:
                policy_cell = '<td><span class="chip info">参考轨迹</span><small>参考轨迹，不参与排名</small></td>'
            else:
                p_info = policy_episodes.get(row['episode'])
                if p_info is not None:
                    score_txt = f"{p_info['score']:.4f}" if isinstance(p_info.get('score'), (int, float)) else '—'
                    cov = p_info.get('sample_coverage')
                    cov_txt = f' · 覆盖 {cov:.1%}' if isinstance(cov, (int, float)) else ''
                    policy_cell = (
                        f'<td><a href="#layer-policy-value" style="text-decoration:none">'
                        f'<span class="chip {p_info["tone"]}">{esc(p_info["label"])}</span></a>'
                        f'<small>{esc(p_info["algorithm"])}：{esc(score_txt)}{esc(cov_txt)}</small></td>'
                    )
                else:
                    policy_cell = '<td><span class="chip na">未评分</span><small>未进入策略价值评分</small></td>'
        rows.append(
            f"<tr><th>{esc(row['episode'])}</th>"
            f"<td>{_decision_chip(row['overall_decision'])}</td>"
            f"<td>{_decision_chip(row['data_quality']['decision'])}</td>"
            f"{task_cell}"
            f"{policy_cell}</tr>"
        )
    policy_header = '<th>策略价值层</th>' if show_policy else ''
    policy_note = (
        ' 策略价值层为独立实验评分，展示于右侧独立列（点击可直达底部策略价值详表），不改写数据质量与任务价值结论。'
        if show_policy else ''
    )
    return (
        '<section class="parallel-decision">'
        '<h2>综合结论（数据质量 × 任务价值并列判定）</h2>'
        f'<p class="muted">数据质量层已判“含建议排除项”的轨迹直接拦截为已排除，不再进入任务价值层与策略价值层；其余轨迹两层全部通过才建议保留，按可救／未评估完／复核从严合并。{policy_note}</p>'
        f'<div class="cards">{cards}</div>'
        '<div class="scroll" style="margin-top:10px"><table>'
        f'<thead><tr><th>数据</th><th>综合结论</th><th>数据质量层</th><th>任务价值层</th>{policy_header}</tr></thead>'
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
    excluded_episodes = {row['episode'] for row in quality if row.get('decision') == 'exclude'}
    bags = [{'name': row['episode'], 'source': sources[row['episode']],
             'decision': row['decision'],
             'algos': {r['algorithm']: r for r in row['results'] if r['algorithm'] in algorithm_ids},
             'seconds': episode_seconds[row['episode']], 'kept': str(output)}
            for row in quality]
    info = {'robot': metadata['profile'].get('id', '未指定'),
            'inputs': metadata['dataset']['source'], 'profile': str(run_dir / 'run.json'),
            'finished': f'{datetime.now():%Y-%m-%d %H:%M}', 'seconds': seconds, 'jobs': 1}
    html = page(bags, info, algorithm_ids=algorithm_ids, title='质检报告') if algorithm_ids else None
    loaded = []
    policy_loaded = []
    policy_summary = None
    if value_specs or policy_specs:
        from edc.reporting import value
        loaded = value.load_records(output, run_dir, value_specs)
        policy_loaded = value.load_records(output, run_dir, policy_specs)
        if policy_loaded:
            policy_summary = _extract_policy_summary(policy_loaded)
    layer_nav = _layer_nav_html(algorithm_ids, value_specs, policy_specs, policy_summary, excluded_episodes=excluded_episodes)
    if html and value_specs:
        if decisions is None:
            decisions = evaluate_decisions(run_dir, [row['episode'] for row in quality], quality)
        if any(row['task_value']['decision'] is not None for row in decisions):
            html = html.replace(
                '<h2>整体结论</h2>',
                layer_nav + _parallel_summary_html(decisions, policy_summary=policy_summary) + '<h2 id="layer-quality">数据质量整体结论</h2>',
                1,
            )
        else:
            html = html.replace('<h2>整体结论</h2>', layer_nav + '<h2 id="layer-quality">整体结论</h2>', 1)
    elif html and layer_nav:
        html = html.replace('<h2>整体结论</h2>', layer_nav + '<h2 id="layer-quality">整体结论</h2>', 1)
    report = run_dir / 'report.html'
    if value_specs or policy_specs:
        from edc.reporting import value
        for destination in (report, output / 'report.html'):
            content = value.sections(output, run_dir, destination.parent, loaded, excluded_episodes=excluded_episodes) if loaded else ''
            if policy_loaded:
                from edc.reporting.policy import sections
                content += sections(output, run_dir, destination.parent, policy_loaded, excluded_episodes=excluded_episodes)
            rendered = (html.replace('</style>', value.STYLE + '</style>', 1)
                        .replace('</main>', content + '</main>', 1) if html else value.page(layer_nav + content, metadata, title=("策略价值评估报告" if policy_specs and not value_specs else "价值评估报告" if policy_specs else "任务价值评估报告")))
            destination.write_text(rendered, encoding='utf-8')
    else:
        report.write_text(html, encoding='utf-8')
        (output / 'report.html').write_text(html, encoding='utf-8')
    return report.relative_to(output).as_posix()
