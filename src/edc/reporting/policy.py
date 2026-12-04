"""Compact experimental policy values, never converted into quality verdicts."""
from edc.reporting.text import esc, reports
from edc.reporting.value import _file, _link, _url, _number, STATUS
from edc.execution.completeness import record_complete


def sections(output, run_dir, report_dir, loaded, *, excluded_episodes=None):
    excluded = excluded_episodes or set()
    blocks = ['<section class="policy-report" id="layer-policy-value"><h2>策略价值 · Policy Value</h2>']
    for spec, record, record_path in loaded:
        blocks.append(f'<h3>{esc(spec.get("name", spec["id"]))}</h3>')
        if record is None:
            blocks.append('<p>结果记录不可用</p>')
            continue
        native = reports(record)
        if not native:
            blocks.append(f'<p>{esc(STATUS.get(record.get("status"), record.get("status")))}：{esc(record.get("reason", ""))}</p>')
        for result in native:
            complete = record_complete(record) and result.get('assessment_complete') is True
            blocks.append(f'<p>模型：{esc(result.get("model", "未提供"))} · '
                          f'建议筛除最低分 {esc(_number(result.get("drop_percent")))}% · '
                          f'{"评估完成" if complete else "评估未完成"}</p>')
            rows = []
            for row in result.get('episodes', []):
                ep_id = row.get('episode_id')
                if ep_id in excluded:
                    rows.append(
                        f'<tr><td>{esc(ep_id)}</td><td>{esc(row.get("task"))}</td>'
                        '<td>—</td><td>—</td><td><span class="chip bad">已排除（质检拦截）</span></td></tr>'
                    )
                    continue
                recommendation = {'remove_candidate': '建议筛除', 'retain_candidate': '建议保留',
                                  'unassessed': '未完成'}.get(row.get('recommendation'), '见结果')
                if not complete:
                    recommendation = '未完成'
                coverage = row.get('sample_coverage')
                coverage = f'{coverage:.1%}' if isinstance(coverage, (int, float)) else '—'
                rows.append('<tr>' + ''.join(f'<td>{esc(v)}</td>' for v in [ep_id,
                    row.get('task'), _number(row.get('score')), coverage, recommendation]) + '</tr>')
            blocks.append('<h4>逐条一览</h4><div class="scroll"><table><thead><tr>'
                          '<th>轨迹</th><th>任务</th><th>原生分数</th><th>样本覆盖</th><th>建议</th>'
                          '</tr></thead><tbody>' + ''.join(rows) + '</tbody></table></div>')
            blocks.append(f'<p>{esc(result.get("reason", ""))}</p>')
        links = [_link(record_path, report_dir, '完整结果')]
        for name in record.get('artifacts', []):
            path = _file(output, name, run_dir / spec['id'] / 'artifacts')
            if path is None:
                continue
            if path.name == 'episode_scores.png':
                blocks.append(f'<img src="{esc(_url(path, report_dir))}" alt="按任务着色的逐轨迹原生分数" style="max-width:100%">')
            if path.name in {'episode_scores.json', 'provenance.json', 'source_mapping.json'}:
                links.append(_link(path, report_dir, path.name))
        blocks.append('<p>' + ' · '.join(links) + '</p>')
    return ''.join(blocks) + '</section>'
