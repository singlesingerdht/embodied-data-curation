"""用 batch 报告的模板把已有的一次运行画成 HTML，不重新判断结果。"""
from datetime import datetime
import json
from pathlib import Path

from edc.reporting.batch import page


def write_run_report(output, run_dir, quality, *, seconds, episode_seconds):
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
