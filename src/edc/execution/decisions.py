"""Parallel episode decisions combining independent data_quality and task_value layers."""
import json
from pathlib import Path

from edc.reporting.text import reports

DECISION_ORDER = ('exclude', 'salvage', 'unassessed', 'review', 'keep')
_RANK = {name: i for i, name in enumerate(DECISION_ORDER)}
_VALUE_VERDICT_TO_DECISION = {
    'PASS': 'keep',
    'NEEDS_REVIEW': 'review',
    'REVIEW': 'review',
    'SALVAGE': 'salvage',
    'FAIL': 'exclude',
    'EXCLUDE': 'exclude',
    'DO_NOT_USE': 'exclude',
}


def combine_decisions(*decisions):
    """Combine parallel layer decisions: any exclude -> exclude; all keep -> keep."""
    active = [d for d in decisions if d in _RANK]
    return min(active, key=_RANK.get) if active else None


def _task_value_record_decision(record):
    """Map one episode-level task_value record to a parallel decision, or None if it sets no verdict."""
    status = record.get('status')
    if status in {'missing_input', 'needs_calibration', 'not_applicable'}:
        return None
    if status != 'completed':
        return {'decision': 'unassessed', 'verdict': None, 'assessment_complete': False,
                'reason': record.get('reason') or f'执行状态：{status}'}
    native = reports(record)
    verdicts = [str(r['verdict']).upper() for r in native if isinstance(r.get('verdict'), str) and r['verdict'].strip()]
    if not verdicts:
        return None
    mapped = [_VALUE_VERDICT_TO_DECISION[v] for v in verdicts if v in _VALUE_VERDICT_TO_DECISION]
    if not mapped:
        return None
    complete = bool(native) and all(r.get('assessment_complete') is True for r in native)
    decision = combine_decisions(*mapped)
    if decision == 'keep' and not complete:
        decision = 'review'
    ordered = sorted(
        native,
        key=lambda r: _RANK.get(_VALUE_VERDICT_TO_DECISION.get(str(r.get('verdict') or '').upper()), len(DECISION_ORDER)),
    )
    ordered_verdicts = [str(r['verdict']).upper() for r in ordered if isinstance(r.get('verdict'), str) and r['verdict'].strip()]
    reasons = [str(r['reason']).strip() for r in ordered if r.get('reason')]
    return {'decision': decision, 'verdict': ' / '.join(dict.fromkeys(ordered_verdicts)),
            'assessment_complete': complete, 'reason': '；'.join(reasons)}


def evaluate_decisions(run_dir, episodes, quality):
    """Compute per-episode parallel decisions across data_quality and task_value layers."""
    run_dir = Path(run_dir)
    meta = json.loads((run_dir / 'run.json').read_text(encoding='utf-8'))
    quality_ids = [a['id'] for a in meta.get('algorithms') or [] if a.get('category') in {'data_quality', 'quality'}]
    value_ids = [a['id'] for a in meta.get('algorithms') or [] if a.get('category') in {'task_value', 'value'}]
    quality_by_ep = {row['episode']: row for row in (quality or [])}

    value_records = {}
    for algo in value_ids:
        rec_file = run_dir / algo / 'records.jsonl'
        if not rec_file.is_file():
            continue
        for line in rec_file.read_text(encoding='utf-8').splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            if (rec.get('object') or {}).get('type') == 'episode':
                value_records.setdefault(rec['object']['id'], {}).setdefault(algo, []).append(rec)

    from edc.reporting.batch import episode_issues
    extra_names = {
        a['id']: a['name']
        for a in meta.get('algorithms') or []
        if isinstance(a, dict) and a.get('id') and a.get('name')
    }
    out = []
    for ep in episodes:
        q_row = quality_by_ep.get(ep)
        q_decision = q_row['decision'] if quality_ids and q_row and q_row.get('results') else None
        q_algos = [r['algorithm'] for r in (q_row or {}).get('results', [])] if quality_ids else []

        v_algos = {}
        for algo in value_ids:
            recs = value_records.get(ep, {}).get(algo) or []
            entries = [item for rec in recs if (item := _task_value_record_decision(rec)) is not None]
            if not entries:
                continue
            v_algos[algo] = {
                'decision': combine_decisions(*(e['decision'] for e in entries)),
                'verdict': ' / '.join(dict.fromkeys(e['verdict'] for e in entries if e['verdict'])) or None,
                'assessment_complete': all(e['assessment_complete'] for e in entries),
                'reason': '；'.join(e['reason'] for e in entries if e['reason']),
            }
        v_decision = combine_decisions(*(a['decision'] for a in v_algos.values())) if v_algos else None
        overall = combine_decisions(q_decision, v_decision)
        bag_view = {
            'decision': overall or 'unassessed',
            'algos': {r['algorithm']: r for r in (q_row or {}).get('results', [])} if quality_ids else {},
            'task_value': v_algos,
        }
        issues = episode_issues(bag_view, algorithm_ids=quality_ids or None, extra_names=extra_names)
        out.append({
            'episode': ep,
            'overall_decision': overall,
            'data_quality': {'decision': q_decision, 'algorithms': q_algos},
            'task_value': {'decision': v_decision, 'algorithms': v_algos},
            'issues': issues,
        })
    return out


def write_decisions(run_dir, episodes, quality):
    """Write _runs/<id>/decisions.json with parallel layer decisions and combined overall_decision."""
    out = evaluate_decisions(run_dir, episodes, quality)
    (Path(run_dir) / 'decisions.json').write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    return out
