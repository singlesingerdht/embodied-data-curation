"""用 batch 报告的模板把已有的一次运行画成 HTML，不重新判断结果。"""
from datetime import datetime
import json
from pathlib import Path

from edc.execution.decisions import evaluate_decisions
from edc.reporting.batch import page


def write_run_report(output, run_dir, quality, *, seconds, episode_seconds, decisions=None):
    output, run_dir = Path(output), Path(run_dir)
    from edc.schemas import RUN, require_schema
    metadata = require_schema(json.loads((run_dir / 'run.json').read_text(encoding='utf-8')), RUN)
    algorithm_ids = [a['id'] for a in metadata['algorithms'] if a['category'] in {'data_quality', 'quality'}]
    value_specs = [a for a in metadata['algorithms'] if a['category'] in {'task_value', 'value'}]
    if not algorithm_ids and not value_specs:
        return None
    sources = {e['id']: e['source'] for e in metadata['dataset']['episodes']}
    bags = [{'name': row['episode'], 'source': sources[row['episode']],
             'decision': row['decision'],
             'algos': {r['algorithm']: r for r in row['results'] if r['algorithm'] in algorithm_ids},
             'seconds': episode_seconds[row['episode']], 'kept': str(output)}
            for row in quality]
    if algorithm_ids and value_specs:
        if decisions is None:
            decisions = evaluate_decisions(run_dir, [row['episode'] for row in quality], quality)
        if any(row['task_value']['decision'] is not None for row in decisions):
            by_ep = {row['episode']: row for row in decisions}
            for bag in bags:
                row = by_ep.get(bag['name'])
                if row and row['task_value']['decision'] is not None:
                    bag['decision'] = row['overall_decision']
                    bag['data_quality_decision'] = row['data_quality']['decision']
                    bag['task_value_decision'] = row['task_value']['decision']
                    bag['task_value'] = row['task_value']['algorithms']
    extra_names = {spec['id']: spec['name'] for spec in metadata['algorithms'] if spec.get('name')}
    info = {'robot': metadata['profile'].get('id', '未指定'),
            'inputs': metadata['dataset']['source'], 'profile': str(run_dir / 'run.json'),
            'finished': f'{datetime.now():%Y-%m-%d %H:%M}', 'seconds': seconds, 'jobs': 1}
    html = page(bags, info, algorithm_ids=algorithm_ids, title='质检报告',
                extra_names=extra_names) if algorithm_ids else None
    report = run_dir / 'report.html'
    if value_specs:
        from edc.reporting import value
        loaded = value.load_records(output, run_dir, value_specs)
        for destination in (report, output / 'report.html'):
            content = value.sections(output, run_dir, destination.parent, loaded)
            rendered = (html.replace('</style>', value.STYLE + '</style>', 1)
                        .replace('</main>', content + '</main>', 1) if html else value.page(content, metadata))
            destination.write_text(rendered, encoding='utf-8')
    else:
        report.write_text(html, encoding='utf-8')
        (output / 'report.html').write_text(html, encoding='utf-8')
    return report.relative_to(output).as_posix()
