"""Coverage, evidence and immutable-install boundaries with controlled inference."""
import json
from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np
import pytest

from edc.algorithms.contracts import resolve_parameters
from edc.algorithms.task_value import vlm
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
    monkeypatch.setattr(vlm, 'ask', ask)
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


def test_missing_requested_view_is_only_noted(tmp_path, monkeypatch):
    """缺相机由结构完整性检查负责；人手干预只记下缺了哪路，用其余相机照常判。"""
    result, _, _ = invoke_hand(tmp_path, monkeypatch, {'head': [0, 1]}, requested={'head': 'head', 'wrist': 'absent'})
    assert result['missing_views'] == ['wrist'] and result['assessment_complete']
    assert result['verdict'] == 'PASS' and 'wrist' in result['reason']


def test_different_rates_complete_and_source_times_preserved(tmp_path, monkeypatch):
    result, calls, work = invoke_hand(tmp_path, monkeypatch, {'head': [100, 100.1, 101, 103], 'wrist': [100, 102, 103]})
    assert result['assessment_complete'] and result['verdict'] == 'PASS'
    assert '0.0-3.0s' in calls[0][1]
    assert json.loads((work / 'input-mapping.json').read_text())['event_time_origin'] == 100


def test_async_camera_start_end_jitter_passes_while_real_gap_fails_coverage(tmp_path, monkeypatch):
    head = [100.0 + i / 30.0 for i in range(91)]                 # 100.000 .. 103.000 (30 Hz)
    chest = [100.08 + i / 10.0 for i in range(29)]               # 100.080 .. 102.880 (10 Hz, 80ms/120ms jitter)
    wrist = [100.02 + i / 30.0 for i in range(90)]               # 100.020 .. 102.987 (30 Hz, 20ms/13ms jitter)
    result, _, work = invoke_hand(tmp_path, monkeypatch, {'head': head, 'chest': chest, 'wrist': wrist})
    assert result['assessment_complete'] and result['verdict'] == 'PASS'
    mapping = json.loads((work / 'input-mapping.json').read_text())
    assert all(row['uncovered_intervals_sec'] == [] for row in mapping['views'].values())
    assert mapping['views']['chest']['boundary_tolerance_sec'] == pytest.approx(0.25)

    # A genuine 0.6s early stop on chest exceeds the 0.25s tolerance and must remain incomplete.
    gap_dir = tmp_path / 'gap'; gap_dir.mkdir()
    short_chest = [100.08 + i / 10.0 for i in range(24)]         # ends at 102.380 (0.62s short)
    result2, _, work2 = invoke_hand(gap_dir, monkeypatch, {'head': head, 'chest': short_chest})
    assert not result2['assessment_complete'] and result2['verdict'] == 'NEEDS_REVIEW'
    mapping2 = json.loads((work2 / 'input-mapping.json').read_text())
    assert mapping2['views']['chest']['uncovered_intervals_sec'] == [[pytest.approx(2.38), pytest.approx(3.0)]]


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
    params = resolve_parameters(placement.plugin.spec, {'channel': 'head', 'sam3': 'unused', 'model': 'unused'})
    s08, s19 = placement.plugin.run(NS(episode=ep, workdir=tmp_path), params)
    assert s08['sow'] == 'S08' and s08['verdict'] == expected and s08['assessment_complete'] is complete


@pytest.mark.parametrize('diversity, runnable', [
    ({'Change': ['物品摆放位置'], 'Version': '0'}, False),  # 新采集数据：只有改动说明，没写任何物体位置
    ({'Change': [], 'Version': '0', 'cup': '中上'}, True),
])
def test_placement_needs_object_positions_in_sop(tmp_path, monkeypatch, diversity, runnable):
    """SOP 里一个物体位置都没有时什么都查不了，要报缺输入，不能判 PASS。"""
    ep = episode(tmp_path, {'head': [0, 1]}); ep.metadata['diversity'] = diversity
    (tmp_path / 'sam3.pt').write_text('synthetic')
    monkeypatch.setattr(vlm, 'unavailable', lambda model: None)
    monkeypatch.setattr(placement, 'find_spec', lambda name: object())  # 测试环境不一定装了 sam3
    params = resolve_parameters(placement.plugin.spec, {'channel': 'head', 'sam3': str(tmp_path / 'sam3.pt'), 'model': 'api:q'})
    status, reason = placement.plugin.preflight(ep, params)
    assert (status == 'runnable') is runnable
    if not runnable:
        assert status == 'missing_input' and '没有物体位置' in reason


def test_vocabulary_never_writes_installation(tmp_path, monkeypatch):
    vocabulary = tmp_path / 'installed.json'; vocabulary.write_text('{}'); vocabulary.chmod(0o444)
    monkeypatch.setattr(names, 'CACHE', vocabulary)
    monkeypatch.setattr(vlm, 'ask', lambda *a, **kw: ({'cup': {'en': 'cup', 'flat': False}}, ''))
    cache = tmp_path / 'run-names.json'
    assert names.lookup(['cup'], 'fake', cache_path=cache)['cup']['en'] == 'cup'
    assert vocabulary.read_text() == '{}' and json.loads(cache.read_text())['cup']['en'] == 'cup'


@pytest.mark.parametrize('plugin', [hand.plugin, placement.plugin])
def test_provenance_failure_stops_before_model_initialization(tmp_path, monkeypatch, plugin):
    module = hand if plugin is hand.plugin else placement
    def fail(*a, **kw):
        raise OSError('cannot save provenance')
    monkeypatch.setattr(module, 'save_provenance', fail)
    monkeypatch.setattr(vlm, 'ask', lambda *a, **kw: pytest.fail('model started'))
    monkeypatch.setattr(method, 'models', lambda *a: pytest.fail('model started'))
    with pytest.raises(OSError, match='cannot save provenance'):
        plugin.run(NS(episode=None, workdir=tmp_path), {'model': 'unused', 'sam3': 'unused'})


def test_review_failure_keeps_prior_evidence(tmp_path, monkeypatch):
    ep = episode(tmp_path, {'head': list(range(21))})
    model = tmp_path / 'model'; model.mkdir()
    (model / 'resource').write_text('synthetic')
    work = tmp_path / 'run'; work.mkdir()
    reviews = 0
    def ask(_model, prompt, images, **_):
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
    monkeypatch.setattr(vlm, 'ask', ask)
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


def test_parallel_quality_and_task_value_decisions_and_report(tmp_path, monkeypatch):
    from edc.algorithms.base import EXCLUDE, PASS, REVIEW, Item
    from edc.algorithms.data_quality.adapters.results import write_quality
    from edc.execution.decisions import combine_decisions, write_decisions
    from edc.reporting.run import write_run_report

    # Pure combinator rules: all keep -> keep; any exclude -> exclude.
    assert combine_decisions('keep', 'keep') == 'keep'
    assert combine_decisions('keep', 'exclude') == 'exclude'
    assert combine_decisions('exclude', 'keep') == 'exclude'
    assert combine_decisions('keep', 'review') == 'review'
    assert combine_decisions('review', 'exclude') == 'exclude'
    assert combine_decisions('keep', None) == 'keep'
    assert combine_decisions(None, 'exclude') == 'exclude'

    # Native task_value algorithms stay free of borrowed edc_item.
    hand_dir = tmp_path / 'hand_run'; hand_dir.mkdir()
    hand_res, _, _ = invoke_hand(hand_dir, monkeypatch, {'head': [0, 1, 2]})
    assert hand_res['verdict'] == 'PASS' and 'edc_item' not in hand_res

    ep = episode(tmp_path, {'head': [0, 1]}); ep.metadata['diversity'] = {'cup': '中上'}
    monkeypatch.setattr(placement, 'save_provenance', lambda *a, **kw: {})
    monkeypatch.setattr(names, 'lookup', lambda *a, **kw: {})
    monkeypatch.setattr(method, 'models', lambda *a: None)
    # S08 位置不符 -> 可救（改写 SOP 记录）；S19 符合描述的有 2 个 -> 未通过
    entries = [{'field': 'cup', 'name': 'cup', 'sop_cell': '中上', 'actual_cell': '中下', 'result': '位置不符',
                'cells_off': 2, 'matched': 2, 'ambiguous': True}]
    monkeypatch.setattr(method, 'draw', lambda *a, **kw: None)
    monkeypatch.setattr(method, 'check', lambda *a: ({'notes': []}, entries))
    p_params = resolve_parameters(placement.plugin.spec, {'channel': 'head', 'sam3': 'u', 'model': 'u'})
    place_res = placement.plugin.run(NS(episode=ep, workdir=tmp_path), p_params)
    s08, s19 = place_res
    assert s08['verdict'] == 'SALVAGE' and s08['remedy'] and s19['verdict'] == 'FAIL' and 'edc_item' not in s08

    # Mixed run: data_quality PASS + Hand PASS + Placement SALVAGE/uniqueness FAIL + dataset-level Initial_State_Distribution.
    output = tmp_path / 'out'
    run_dir = output / '_runs' / 'r1'
    meta = {
        'schema_version': 'edc_run_v1', 'run_id': 'r1',
        'algorithms': [
            {'id': 'Structure_Check', 'version': '1', 'category': 'data_quality'},
            {'id': 'Hand_Intervention', 'version': '1.0.1', 'category': 'task_value'},
            {'id': 'Initial_Placement_Assessment', 'version': '2.0.1', 'category': 'task_value'},
            {'id': 'Initial_State_Distribution', 'version': '1.1.0', 'category': 'task_value'},
        ],
        'dataset': {'source': '/synthetic', 'episodes': [{'id': 'ep1', 'source': '/synthetic/ep1'}]},
        'profile': {'id': 'synthetic'},
    }
    run_dir.mkdir(parents=True)
    (run_dir / 'run.json').write_text(json.dumps(meta))
    for aid, obj_type, obj_id, reports_list in [
        ('Structure_Check', 'episode', 'ep1', [{'edc_item': Item('本条', verdict=PASS).__dict__, 'edc_note': '通过'}]),
        ('Hand_Intervention', 'episode', 'ep1', [hand_res]),
        ('Initial_Placement_Assessment', 'episode', 'ep1', place_res),
        ('Initial_State_Distribution', 'dataset', 'ds1', [{'assessment_complete': True, 'distribution': {'score': 50.0, 'total_episodes': 1, 'categories': {}}}]),
    ]:
        d = run_dir / aid; d.mkdir()
        rec = {'schema_version': 'edc_record_v1', 'algorithm': {'id': aid, 'version': '1'},
               'object': {'type': obj_type, 'id': obj_id}, 'status': 'completed',
               'result': {'reports': reports_list}, 'reason': '', 'artifacts': []}
        (d / 'records.jsonl').write_text(json.dumps(rec) + '\n')

    # quality.json stays pure data_quality (keep), while parallel decisions.json excludes because S19 failed.
    quality = write_quality(run_dir, ['ep1'])
    assert quality[0]['decision'] == 'keep'
    assert [r['algorithm'] for r in quality[0]['results']] == ['Structure_Check']

    decisions = write_decisions(run_dir, ['ep1'], quality)
    assert decisions[0]['data_quality']['decision'] == 'keep'
    assert decisions[0]['task_value']['decision'] == 'exclude'
    assert decisions[0]['overall_decision'] == 'exclude'
    assert set(decisions[0]['task_value']['algorithms']) == {'Hand_Intervention', 'Initial_Placement_Assessment'}

    rel = write_run_report(output, run_dir, quality, seconds=1.0, episode_seconds={'ep1': 1.0}, decisions=decisions)
    html = (output / rel).read_text(encoding='utf-8')
    assert 'summary-hero' in html and '数据质量层：' in html and '任务价值层：' in html
    assert '数据质量整体结论' not in html
    assert '含建议排除项' in html and '建议保留' in html and '>未评估完<' not in html
    assert '首帧摆放检查：' in html and '人手干预检测' in html
    assert '<th>人手干预检测</th>' in html and '<th>首帧摆放检查</th>' in html and '<th>初始状态分布</th>' in html
    assert 'Initial_Placement_Assessment：' not in html and 'Hand_Intervention：' not in html
    assert 'Human hand intervention' not in html and 'Initial placement (SOP nine-grid)' not in html
    assert 'Initial-state spatial distribution' not in html

    # edc batch summarize() and page() also surface the parallel combined decision cleanly.
    from edc.reporting.batch import page as batch_page, summarize as batch_summarize
    summary = batch_summarize(output)
    assert summary['decision'] == 'exclude'
    assert summary['data_quality_decision'] == 'keep'
    assert summary['task_value_decision'] == 'exclude'
    assert list(summary['algos']) == ['Structure_Check']
    assert set(summary['task_value']) == {'Hand_Intervention', 'Initial_Placement_Assessment'}

    batch_html = batch_page([{**summary, 'name': 'ep1', 'source': '/synthetic/ep1', 'seconds': 1.0}],
                            {'robot': 'synthetic', 'inputs': '/synthetic', 'profile': 'robot.yaml',
                             'finished': 'test', 'seconds': 1.0, 'jobs': 1})
    assert '任务价值层一览' in batch_html and '数据质量层' in batch_html and '含建议排除项' in batch_html
    assert '<th>人手干预检测</th>' in batch_html and '<th>首帧摆放检查</th>' in batch_html
    assert '<td>人手干预检测</td>' in batch_html and '<td>首帧摆放检查</td>' in batch_html
    assert 'Human hand intervention' not in batch_html and 'Initial placement (SOP nine-grid)' not in batch_html


def test_env_model_dir_and_batch_auto_selection_keep_cpu_default_safe(monkeypatch):
    from edc.execution.batch import _default_batch_algorithms, _uses_gpu
    from edc.robots.card import card_digest, compile_card

    card = {
        'robot': {'name': 'demo', 'confirmed_by': 'tester'},
        'cameras': {'head': {'source': '/cam/head', 'mount': 'head'}},
        'checks': {
            'Initial_Placement_Assessment': {
                'channel': 'rgb/head',
                'sam3': '/path/to/models/sam3.pt',
                'model': '/path/to/models/Qwen3-VL-4B-Instruct',
            },
            'Hand_Intervention': {
                'views': {'head': 'rgb/head'},
                'model': '${CUSTOM_VLM:-/path/to/models/Qwen3-VL-4B-Instruct}',
            },
        },
    }
    digest_before = card_digest(card)

    # Without EDC_MODEL_DIR / CUSTOM_VLM: placeholders stay placeholders and CPU batch skips GPU checks.
    monkeypatch.delenv('EDC_MODEL_DIR', raising=False)
    monkeypatch.delenv('CUSTOM_VLM', raising=False)
    _, params_cpu, _ = compile_card(card)
    assert params_cpu['Initial_Placement_Assessment']['sam3'] == '/path/to/models/sam3.pt'
    assert _default_batch_algorithms(params_cpu) is None

    # With EDC_MODEL_DIR: /path/to/models/ resolves without changing card signature, and batch auto-includes both checks.
    # 两项都默认 CPU（Qwen 走接口、SAM3 在 CPU 上），batch 按 CPU 并发跑，不再要求 GPU。
    monkeypatch.setenv('EDC_MODEL_DIR', '/mnt/models/')
    assert card_digest(card) == digest_before
    _, params_gpu, _ = compile_card(card)
    assert params_gpu['Initial_Placement_Assessment']['sam3'] == '/mnt/models/sam3.pt'
    assert params_gpu['Hand_Intervention']['model'] == '/mnt/models/Qwen3-VL-4B-Instruct'
    selected = _default_batch_algorithms(params_gpu)
    assert 'Initial_Placement_Assessment' in selected and 'Hand_Intervention' in selected
    assert 'Structure_Check' in selected and not _uses_gpu(selected)

    # Explicit checks.skip excludes a configured task_value algorithm from batch auto-selection.
    card_skip = {**card, 'checks': {**card['checks'], 'skip': ['Hand_Intervention']}}
    _, params_skip, _ = compile_card(card_skip)
    selected_skip = _default_batch_algorithms(params_skip)
    assert 'Initial_Placement_Assessment' in selected_skip and 'Hand_Intervention' not in selected_skip


def test_batch_summarize_supports_task_value_only_run(tmp_path):
    from edc.reporting.batch import page as batch_page, summarize as batch_summarize

    run_dir = tmp_path / '_runs' / 'r1'
    run_dir.mkdir(parents=True)
    (run_dir / 'quality.json').write_text(json.dumps([{'episode': 'ep1', 'decision': 'unassessed', 'results': []}]))
    (run_dir / 'decisions.json').write_text(json.dumps([{
        'episode': 'ep1',
        'overall_decision': 'exclude',
        'data_quality': {'decision': None, 'algorithms': []},
        'task_value': {
            'decision': 'exclude',
            'algorithms': {'Hand_Intervention': {
                'decision': 'exclude', 'verdict': 'FAIL', 'assessment_complete': True, 'reason': '检测到人手干预'}},
        },
    }]))
    summary = batch_summarize(tmp_path)
    assert summary['decision'] == 'exclude' and summary['algos'] == {}
    assert summary['task_value_decision'] == 'exclude'
    html = batch_page([{**summary, 'name': 'ep1', 'source': '/synthetic/ep1', 'seconds': 1.0}],
                      {'robot': 'synthetic', 'inputs': '/synthetic', 'profile': 'robot.yaml',
                       'finished': 'test', 'seconds': 1.0, 'jobs': 1})
    assert '任务价值层一览' in html and '检测到人手干预' in html
    assert '<th>人手干预检测</th>' in html and '<td>人手干预检测</td>' in html
    assert 'Human hand intervention' not in html
