"""Frame scope is owned by the record, not by an algorithm's free-form evidence."""
import json
import re
from urllib.parse import unquote

import pytest

from edc.algorithms.base import (EXCLUDE, FAILED, NOT_APPLICABLE, PASS, REVIEW, SALVAGE,
                                 AlgorithmResult, Item, decide, package)
from edc.algorithms.data_quality.adapters.results import to_result, write_quality
from edc.execution.completeness import record_complete
from edc.reporting.batch import summarize
from edc.reporting.run import write_run_report
from edc.workflows.gates import quality_gate
from edc.workflows.reviews import subject_id


FULL = dict(source_frame_count=12, original_frame_range=[0, 12], whole_episode=True)
PART = dict(source_frame_count=12, original_frame_range=[2, 5], whole_episode=False)


def record(item, **report):
    return dict(algorithm=dict(id='example__check', version='1'), object=dict(type='episode', id='e'),
                status='completed', scope_complete=True, input_scope={},
                result=dict(reports=package([item], reports=[dict(assessment_complete=True, **report)])))


def gate(row, action=None):
    reviews = [dict(run_id='run', subject_id=subject_id(row, 0), action=action)] if action else []
    return quality_gate([row], ['e'], 'run', reviews)['e']


def round_trip(root, row):
    folder = root / '_runs/run'
    data = folder / row['algorithm']['id']
    data.mkdir(parents=True)
    (data / 'records.jsonl').write_text(json.dumps(row) + '\n', encoding='utf8')
    original = json.dumps(row)
    summary, = write_quality(folder, ['e'])
    assert write_quality(folder, ['e']) == [summary]
    assert summarize(root)['decision'] == summary['decision']
    assert json.dumps(row) == original
    result, = summary['results']
    assert AlgorithmResult.from_dict(result).to_dict() == result
    return summary


@pytest.mark.parametrize('native,envelope,complete', [
    (FULL, {}, True), (FULL, {'assessment_scopes': [FULL]}, True),
    (PART, {}, False), (PART, {'assessment_scopes': [PART]}, False),
    (PART, {'assessment_scopes': [FULL]}, False), (FULL, {'assessment_scopes': [PART]}, False),
    (FULL, {'assessment_scopes': []}, False), (FULL, {'assessment_scopes': None}, False),
    (dict(FULL, original_frame_range=[0, 9]), {}, False),
    (dict(FULL, original_frame_range=[False, 12]), {}, False), (None, {}, False)])
def test_scopes_survive_quality_and_batch(tmp_path, native, envelope, complete):
    evidence = [dict(scope_complete=False, assessment_scopes=[])]
    row = record(Item('view', verdict=PASS, evidence=evidence), assessment_scope=native)
    row['input_scope'] = envelope
    summary = round_trip(tmp_path, row)
    assert record_complete(row) is complete
    assert summary['decision'] == gate(row)['decision'] == ('keep' if complete else 'unassessed')
    assert summary['results'][0]['items'][0]['evidence'] == evidence


def test_old_quality_recovered_from_records_without_rewriting(tmp_path):
    row = record(Item('view', verdict=PASS), assessment_scope=PART)
    summary = round_trip(tmp_path, row)
    path = tmp_path / '_runs/run/quality.json'
    summary['results'][0].pop('frame_coverage')
    summary['decision'] = 'keep'
    path.write_text(json.dumps([summary]), encoding='utf8')
    before = path.read_bytes()
    assert summarize(tmp_path)['decision'] == 'unassessed'
    assert path.read_bytes() == before


def test_unscoped_and_envelope_only():
    na = record(Item('sensor', NOT_APPLICABLE, reason='not installed'))
    assert decide([to_result('sensor', [na])]) == 'keep'
    row = record(Item('view', verdict=PASS))
    assert 'frame_coverage' not in to_result('view', [row]).to_dict()
    assert gate(row)['decision'] == 'keep'
    row['input_scope'] = {'assessment_scopes': [PART]}
    assert decide([to_result('view', [row])]) == gate(row)['decision'] == 'unassessed'


@pytest.mark.parametrize('item,expected', [
    (Item('all', verdict=PASS), 'unassessed'),
    (Item('other', verdict=EXCLUDE, reason='invalid'), 'exclude'),
    (Item('other', verdict=SALVAGE, reason='short', remedy='cut'), 'salvage'),
    (Item('other', FAILED, reason='decoder'), 'unassessed'),
    (Item('other', verdict=REVIEW, reason='suspect'), 'review')])
def test_mixed_algorithm_priorities(item, expected):
    partial = record(Item('view', verdict=PASS), assessment_scope=PART)
    assert decide([AlgorithmResult('other', [item]), to_result('view', [partial])]) == expected


def test_review_does_not_repair_coverage_or_hide_real_failures():
    row = record(Item('w', verdict=REVIEW, reason='motion'), window='w', assessment_scope=PART)
    row['result']['reports'].append(dict(window='w', assessment_complete=True, assessment_scope=PART))
    assert decide([to_result('view', [row])]) == 'review'
    assert gate(row, 'confirmed')['decision'] == 'exclude'
    assert gate(row, 'dismissed')['decision'] == 'unassessed'
    assert len(gate(row, 'dismissed')['reasons']) == 1
    row['result']['reports'][1]['verdict'] = 'DO_NOT_USE'
    assert gate(row, 'dismissed')['decision'] == 'exclude'
    row['result']['reports'] = [dict(assessment_scope=FULL, assessment_complete=True)]
    assert gate(row)['decision'] == 'unassessed'
    row = record(Item('w', verdict=REVIEW, reason='motion'), assessment_scope=FULL)
    assert gate(row)['decision'] == 'review'
    assert gate(row, 'dismissed')['decision'] == 'keep'
    assert gate(row, 'confirmed')['decision'] == 'exclude'
    row['scope_complete'] = False
    row['result']['reports'][0].pop('assessment_scope')
    row['input_scope'] = {'missing_arms': ['left']}
    assert any('arm' in reason for reason in gate(row)['reasons'])


def test_two_report_locations_and_duplicate_basenames(tmp_path):
    root = tmp_path / '_runs' / 'run'
    root.mkdir(parents=True)
    episodes = [dict(id=name, source=str(tmp_path / 'private' / name / 'sample.mcap')) for name in ('one', 'two')]
    meta = dict(schema_version='edc_run_v1', profile={}, dataset=dict(source=str(tmp_path), episodes=episodes),
                algorithms=[dict(category='data_quality', id='view')])
    (root / 'run.json').write_text(json.dumps(meta))
    (root / 'quality.json').write_text('[]')
    (tmp_path / 'catalog.json').write_text('{}')
    record_row = record(Item('part', verdict=PASS), assessment_scope=PART)
    value = to_result('view', [record_row]).to_dict()
    rows = [dict(episode=e['id'], results=[value], decision='unassessed') for e in episodes]
    write_run_report(tmp_path, root, rows, seconds=1, episode_seconds={'one': .5, 'two': .5})
    for parent in (root, tmp_path):
        html = (parent / 'report.html').read_text(encoding='utf8')
        assert str(tmp_path) not in html and 'private' not in html
        assert 'sample.mcap（轨迹 one）' in html and 'sample.mcap（轨迹 two）' in html
        assert '[2, 5) / 12' in html and '没跑完' not in html
        links = re.findall(r'<a href="([^"#]+)"', html)
        assert {(parent / unquote(href)).resolve() for href in links} == {
            root / 'run.json', root / 'quality.json', tmp_path / 'catalog.json'}
