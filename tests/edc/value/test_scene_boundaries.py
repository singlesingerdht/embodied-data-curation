"""Coverage, evidence and immutable-install boundaries with controlled inference."""
import json
from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np
import pytest

from edc.algorithms.contracts import resolve_parameters
from edc.algorithms.task_value import local_vlm
from edc.algorithms.task_value.algorithms.Hand_Intervention import algorithm as hand
from edc.algorithms.task_value.algorithms.Hand_Intervention.inputs import prepare
from edc.algorithms.task_value.algorithms.Initial_Placement_Assessment import algorithm as placement, method, names


def episode(tmp_path, timelines, *, clocks=None, storage='frames'):
    channels = {label: NS(modality='rgb', image_available=True, count=len(times), clock=(clocks or {}).get(label, 'camera'),
        time_source='acquisition', timestamps=list(times), source_mapping={}, source=str(tmp_path / 'source'),
        time_evidence={'video_frame_mapping': 'frame i = source row i'}) for label, times in timelines.items()}
    def frames(label):
        for i, t in enumerate(timelines[label]):
            yield {'index': i, 'source_index': i, 'source_time': t, 'playback_time': i * .03,
                   'image': np.full((16, 16, 3), i % 256, np.uint8)}
    def unmapped(*_):
        raise ValueError('No declared clock transform')
    return NS(id='synthetic', path=tmp_path / 'source', selector={}, format='episode', metadata={},
        channels=channels, iter_frames=frames, image_storage=lambda _: storage, open=lambda: None,
        transform_timestamps=unmapped)


def invoke_hand(tmp_path, monkeypatch, timelines, answer=None, *, clocks=None, requested=None):
    ep = episode(tmp_path, timelines, clocks=clocks)
    model = tmp_path / 'model'; model.mkdir()
    (model / 'fixture.txt').write_text('Synthetic model resource: inference is replaced in this test.')
    work = tmp_path / 'run'; work.mkdir()
    calls = []
    def ask(*args, **kwargs):
        calls.append(args)
        response = {'hand': 'absent', 'candidates': []} if answer is None else answer
        return response, json.dumps(response)
    monkeypatch.setattr(local_vlm, 'ask', ask)
    params = resolve_parameters(hand.plugin.spec, {'model': str(model), 'views': requested or {k: k for k in timelines}, 'task': 'test'})
    result = hand.plugin.run(NS(episode=ep, workdir=work), params)
    return result, calls, work


@pytest.mark.parametrize('wrist', [[0, 1, 2, 3, 4], [0]])
def test_short_view_keeps_full_reference_scan_and_marks_incomplete(tmp_path, monkeypatch, wrist):
    result, calls, work = invoke_hand(tmp_path, monkeypatch, {'head': list(range(11)), 'wrist': wrist})
    assert calls and '0.0-10.0s' in calls[0][1]
    assert result['verdict'] == 'NEEDS_REVIEW' and not result['assessment_complete']
    mapping = json.loads((work / 'input-mapping.json').read_text())
    assert mapping['views']['wrist']['uncovered_intervals_sec'] == [[float(wrist[-1]), 10.0]]
    assert result['provenance'] == json.loads((work / 'provenance.json').read_text())


def test_sub_half_second_start_end_gaps_count_as_covered(tmp_path, monkeypatch):
    result, _, work = invoke_hand(tmp_path, monkeypatch, {'head': list(range(11)), 'wrist': [0.3, *range(1, 10), 9.6]})
    assert result['verdict'] == 'PASS' and result['assessment_complete']
    wrist = json.loads((work / 'input-mapping.json').read_text())['views']['wrist']
    assert wrist['uncovered_intervals_sec'] == [] and wrist['boundary_tolerance_sec'] <= 0.5


@pytest.mark.parametrize('answer', [{}, {'hand': 'absent'}, {'hand': 'absent', 'candidates': 'none'},
    {'hand': [], 'candidates': []},
    {'hand': 'present', 'candidates': [{'start': float('nan'), 'end': 1, 'observation': {}}]}])
def test_invalid_scan_response_never_passes(tmp_path, monkeypatch, answer):
    result, _, _ = invoke_hand(tmp_path, monkeypatch, {'head': [0, 1, 2]}, answer)
    assert not result['assessment_complete'] and result['verdict'] != 'PASS'
    assert result['scan_failures']


def test_independent_clocks_are_not_fused(tmp_path, monkeypatch):
    result, calls, work = invoke_hand(tmp_path, monkeypatch, {'head': [0, 1, 2], 'wrist': [0, 1, 2]},
                                    clocks={'head': 'head-clock', 'wrist': 'wrist-clock'})
    assert not result['assessment_complete']
    assert len(calls[0][2]) == 1
    assert json.loads((work / 'input-mapping.json').read_text())['views']['wrist']['pairing_basis'] == 'unavailable'


def test_missing_requested_view_is_incomplete(tmp_path, monkeypatch):
    result, _, _ = invoke_hand(tmp_path, monkeypatch, {'head': [0, 1]}, requested={'head': 'head', 'wrist': 'absent'})
    assert result['missing_views'] == ['wrist'] and not result['assessment_complete']


def test_different_rates_complete_and_source_times_preserved(tmp_path, monkeypatch):
    result, calls, work = invoke_hand(tmp_path, monkeypatch, {'head': [100, 100.1, 101, 103], 'wrist': [100, 102, 103]})
    assert result['assessment_complete'] and result['verdict'] == 'PASS'
    assert '0.0-3.0s' in calls[0][1]
    assert json.loads((work / 'input-mapping.json').read_text())['event_time_origin'] == 100


def test_clock_transform_and_video_image_equivalence(tmp_path):
    outputs = []
    for storage in ['frames', 'video']:
        ep = episode(tmp_path, {'head': [100, 101, 103], 'wrist': [110, 111, 113]},
                     clocks={'wrist': 'other'}, storage=storage)
        ep.transform_timestamps = lambda *_: NS(output=[100, 101, 103], source_mapping={'offset': -10})
        frames, mapping = prepare(ep, {'head': 'head', 'wrist': 'wrist'}, 4)
        assert mapping['coverage_complete'] and mapping['views']['wrist']['clock_mapping'] == {'offset': -10}
        outputs.append(frames)
    for label in outputs[0]:
        for (t0, i0), (t1, i1) in zip(outputs[0][label], outputs[1][label]):
            assert t0 == t1
            np.testing.assert_array_equal(i0, i1)


def test_unknown_time_retains_mapping_without_inventing_seconds(tmp_path):
    ep = episode(tmp_path, {'head': [0, 1]})
    ep.channels['head'].time_source = 'unknown'
    frames, mapping = prepare(ep, {'head': 'head'}, 4)
    assert frames == {} and not mapping['coverage_complete']


@pytest.mark.parametrize('entries,expected,complete', [
    # 只判位置：没找到、不判的物体记进 coverage，不改结论（S08 不做缺失检测）
    ([{'field': 'cup', 'sop_cell': '中上', 'result': '没找到'}], 'PASS', False),
    ([{'field': 'cup', 'sop_cell': '中上', 'result': '不判'}], 'PASS', False),
    ([], 'PASS', False),
    (None, 'NEEDS_REVIEW', False),
    ([{'field': 'cup', 'sop_cell': '中上', 'actual_cell': '中上', 'result': '通过', 'cells_off': 0}], 'PASS', True),
    ([{'field': 'cup', 'sop_cell': '中上', 'actual_cell': '中下', 'result': '位置不符', 'cells_off': 2},
      {'field': 'bowl', 'sop_cell': '中上', 'result': '没找到'}], 'SALVAGE', False),
])
def test_placement_required_object_coverage(tmp_path, monkeypatch, entries, expected, complete):
    ep = episode(tmp_path, {'head': [0, 1]}); ep.metadata['diversity'] = {'cup': '中上'}
    monkeypatch.setattr(placement, 'save_provenance', lambda *a, **kw: {})
    monkeypatch.setattr(names, 'lookup', lambda *a, **kw: {})
    monkeypatch.setattr(method, 'models', lambda *a: None)
    monkeypatch.setattr(method, 'draw', lambda *a, **kw: None)
    monkeypatch.setattr(method, 'check', lambda *a: (None if entries is None else {'notes': []}, entries))
    params = resolve_parameters(placement.plugin.spec, {'channel': 'head', 'detector': 'unused', 'segmenter': 'unused',
                                                        'model': 'unused'})
    s08, s19 = placement.plugin.run(NS(episode=ep, workdir=tmp_path), params)
    assert s08['sow'] == 'S08' and s08['verdict'] == expected and s08['assessment_complete'] is complete


def test_vocabulary_never_writes_installation(tmp_path, monkeypatch):
    vocabulary = tmp_path / 'installed.json'; vocabulary.write_text('{}'); vocabulary.chmod(0o444)
    monkeypatch.setattr(names, 'CACHE', vocabulary)
    monkeypatch.setattr(local_vlm, 'ask', lambda *a, **kw: ({'cup': {'en': 'cup', 'flat': False}}, ''))
    cache = tmp_path / 'run-names.json'
    assert names.lookup(['cup'], 'fake', cache_path=cache)['cup']['en'] == 'cup'
    assert vocabulary.read_text() == '{}' and json.loads(cache.read_text())['cup']['en'] == 'cup'


@pytest.mark.parametrize('plugin', [hand.plugin, placement.plugin])
def test_provenance_failure_stops_before_model_initialization(tmp_path, monkeypatch, plugin):
    module = hand if plugin is hand.plugin else placement
    def fail(*a, **kw):
        raise OSError('cannot save provenance')
    monkeypatch.setattr(module, 'save_provenance', fail)
    monkeypatch.setattr(local_vlm, 'ask', lambda *a, **kw: pytest.fail('model started'))
    monkeypatch.setattr(method, 'models', lambda *a: pytest.fail('model started'))
    with pytest.raises(OSError, match='cannot save provenance'):
        plugin.run(NS(episode=None, workdir=tmp_path), {'model': 'unused'})


def test_review_failure_keeps_prior_evidence(tmp_path, monkeypatch):
    ep = episode(tmp_path, {'head': list(range(21))})
    model = tmp_path / 'model'; model.mkdir()
    (model / 'resource').write_text('synthetic')
    work = tmp_path / 'run'; work.mkdir()
    reviews = 0
    def ask(_model, prompt, images):
        nonlocal reviews
        if 'final judge' in prompt:
            reviews += 1
            if reviews == 2:
                raise RuntimeError('model failure during second review')
            answer = {'verdict': 'needs_review', 'evidence_chain': ['head at 1s: human hand near cup']}
        else:
            start = 1 if 'Interval: 0.0-' in prompt else 16
            answer = {'hand': 'present', 'candidates': [{'start': start, 'end': start+1, 'observation': {}}]}
        return answer, json.dumps(answer)
    monkeypatch.setattr(local_vlm, 'ask', ask)
    params = resolve_parameters(hand.plugin.spec, {'views': {'head': 'head'}, 'model': str(model), 'task': 'test'})
    with pytest.raises(RuntimeError, match='second review'):
        hand.plugin.run(NS(episode=ep, workdir=work), params)
    assert (work / 'provenance.json').is_file()
    assert len(json.loads((work / 'scan-results.json').read_text())['candidates']) == 2
    assert len(json.loads((work / 'review-results.json').read_text())) == 1
    assert (work / 'event00_0.jpg').is_file()


def test_single_sample_and_invalid_review_are_incomplete(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match='insufficient decodable images'):
        invoke_hand(tmp_path, monkeypatch, {'head': [0]})
    from edc.algorithms.task_value.algorithms.Hand_Intervention.method import scan
    candidates, failures = scan(lambda *a: pytest.fail('model started'), {}, 'test', 12, 2)
    assert not candidates and failures
    from edc.algorithms.task_value.algorithms.Hand_Intervention.method import review
    result = review(lambda *a: ({'verdict': 'rejected', 'evidence_chain': ['']}, '{}'),
                    {'head': [(0., np.zeros((10, 10, 3), np.uint8))]}, 'test',
                    {'start': 0., 'end': 0., 'scans': []}, 4)
    assert not result['assessment_complete'] and result['verdict'] == 'needs_review'
