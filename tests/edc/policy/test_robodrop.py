"""Policy scores retain source identity, coverage, sign and failure evidence."""
import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from edc.algorithms.policy_value.algorithms.RoboDrop.inputs import prepare_mapping, episode_bounds
from edc.algorithms.policy_value.algorithms.RoboDrop.results import summarize


@pytest.fixture
def inputs(tmp_path):
    meta = tmp_path / 'meta'; meta.mkdir()
    (meta / 'info.json').write_text(json.dumps({'codebase_version': 'v2.1'}))
    (meta / 'tasks.jsonl').write_text(json.dumps({'task': 'pick', 'task_index': 4}) + '\n')
    rows = [{'episode_index': i, 'length': 2, 'tasks': ['pick']} for i in (2, 17, 29)]
    (meta / 'episodes.jsonl').write_text('\n'.join(map(json.dumps, rows)))
    episodes = [SimpleNamespace(id=f'stable-{r["episode_index"]}', path=tmp_path, format='lerobot',
                selector={'episode_index': r['episode_index'], 'length': 2}) for r in rows]
    dataset = SimpleNamespace(id='experiment', iter_episodes=lambda: iter(episodes))
    params = {'train_episode_ids': ['stable-2', 'stable-17'],
              'validation_episode_ids': ['stable-29'], 'validation_episodes_per_refresh': 1}
    return dataset, params, episodes


def test_mapping_preserves_sparse_source_ids_and_explicit_split(inputs):
    dataset, params, _ = inputs
    mapping = prepare_mapping(dataset, params)
    assert [e['episode_index'] for e in mapping['episodes']] == [2, 17, 29]
    assert [e['split'] for e in mapping['episodes']] == ['train', 'train', 'validation']
    assert mapping['episodes'][1]['selector'] == {'episode_index': 17, 'length': 2}
    assert episode_bounds({2: [0, 1], 17: [2, 3], 29: [4, 5]}) == {2: (0, 2), 17: (2, 4), 29: (4, 6)}
    with pytest.raises(ValueError, match='contiguous'):
        episode_bounds({2: [0, 2]})


@pytest.mark.parametrize('change,match', [
    ({'validation_episode_ids': ['stable-2']}, 'disjoint'),
    ({'train_episode_ids': ['stable-2', 'stable-2']}, 'unique'),
    ({'train_episode_ids': ['stable-2']}, 'partition'),
    ({'validation_episode_ids': ['missing']}, 'partition'),
    ({'validation_episodes_per_refresh': 0}, 'cover'),
])
def test_invalid_splits_rejected(inputs, change, match):
    dataset, params, _ = inputs
    with pytest.raises(ValueError, match=match):
        prepare_mapping(dataset, {**params, **change})


def test_selector_mismatch_and_duplicate_identity_rejected(inputs):
    dataset, params, eps = inputs
    eps[0].selector['length'] = 1
    with pytest.raises(ValueError, match='selector'):
        prepare_mapping(dataset, params)
    eps[0].selector['length'] = 2; eps[1].id = eps[0].id
    with pytest.raises(ValueError, match='unique'):
        prepare_mapping(dataset, params)


def test_validation_must_cover_training_tasks(inputs):
    dataset, params, eps = inputs
    meta = eps[0].path / 'meta'
    with (meta / 'tasks.jsonl').open('a') as f:
        f.write(json.dumps({'task': 'place', 'task_index': 8}))
    rows = [json.loads(x) for x in (meta / 'episodes.jsonl').read_text().splitlines()]
    rows[0]['tasks'] = ['place']
    (meta / 'episodes.jsonl').write_text('\n'.join(map(json.dumps, rows)))
    with pytest.raises(ValueError, match='same-task'):
        prepare_mapping(dataset, params)


@pytest.mark.parametrize('percent,count', [(0, 0), (1, 1), (50, 1), (100, 2)])
def test_native_sign_and_ceil_percentage(inputs, percent, count):
    dataset, params, _ = inputs
    result = summarize(prepare_mapping(dataset, params), {2: {0: -.4, 1: -.2}, 17: {0: .2, 1: .4}}, percent)
    assert result['assessment_complete'] and result['recommended_remove_count'] == count
    assert result['episodes'][0]['score'] == pytest.approx(-.3)
    assert result['episodes'][0]['rank'] == 1
    assert result['episodes'][1]['rank'] == 2


def test_partial_coverage_withholds_recommendations_and_keeps_observed_score(inputs):
    dataset, params, _ = inputs
    result = summarize(prepare_mapping(dataset, params), {2: {0: -.4}}, 50)
    assert not result['assessment_complete']
    assert result['episodes'][0]['score'] == -.4
    assert result['episodes'][0]['sample_coverage'] == .5
    assert result['episodes'][1]['score'] is None
    assert all(r['rank'] is None and r['recommendation'] == 'unassessed' for r in result['episodes'])


def test_ties_stable_and_nonfinite_scores_rejected(inputs):
    dataset, params, _ = inputs
    mapping = prepare_mapping(dataset, params)
    result = summarize(mapping, {17: {0: 0., 1: 0.}, 2: {0: 0., 1: 0.}}, 50)
    assert result['episodes'][0]['recommendation'] == 'remove_candidate'
    with pytest.raises(ValueError, match='Invalid frame'):
        summarize(mapping, {2: {0: float('nan')}}, 50)


def test_provenance_failure_prevents_worker_start(inputs, tmp_path, monkeypatch):
    from edc.algorithms.policy_value.algorithms.RoboDrop.algorithm import plugin
    from edc.algorithms.task_value import runtime
    dataset, params, _ = inputs
    params.update({k: str(tmp_path) for k in ('checkpoint', 'dino_checkpoint', 'tokenizer', 'norm_stats')})
    calls = []
    def broken(*args, **kwargs):
        raise OSError('evidence unavailable')
    monkeypatch.setattr(runtime, 'save_provenance', broken)
    monkeypatch.setattr(runtime, 'run_worker', lambda *a, **k: calls.append(True))
    with pytest.raises(OSError, match='evidence'):
        plugin.run(SimpleNamespace(dataset=dataset, workdir=tmp_path), params)
    assert not calls and (tmp_path / 'source_mapping.json').is_file()


def test_countsketch_per_sample_matches_individual_backward_and_task_cosine():
    torch = pytest.importorskip('torch')
    from edc.algorithms.policy_value.algorithms.RoboDrop.sketch_scorer import LinearGhostSketchScorer, SketchValCache
    torch.manual_seed(13)
    model = torch.nn.Sequential(torch.nn.Linear(3, 2))
    scorer = LinearGhostSketchScorer(model, '0', sketch_dim=128, seed=17, device=torch.device('cpu'))
    x = torch.tensor([[1., 2., -1.], [-2., .5, 3.]])
    y = torch.tensor([[0., 1.], [2., -1.]])
    ((model(x) - y) ** 2).mean().backward()
    batch = scorer.compute_current_batch_sketches(2, torch.device('cpu')).clone()
    for i in range(2):
        model.zero_grad(); scorer.clear_runtime_cache()
        ((model(x[i:i+1]) - y[i:i+1]) ** 2).mean().backward()
        torch.testing.assert_close(batch[i], scorer.compute_current_update_sketch(torch.device('cpu')))
    model.zero_grad(); scorer.clear_runtime_cache()
    ((model(x) - y) ** 2).mean().backward()
    cache = SketchValCache(torch.stack([batch[0], -batch[1]]), torch.eye(2),
                           torch.arange(2), torch.tensor([20, 30]), torch.tensor([4, 8]))
    scores = scorer.score_current_batch(2, torch.device('cpu'), val_cache=cache,
        train_embeddings=torch.ones(2, 2), temperature=.1, top_k=10, train_task_indices=torch.tensor([4, 8]))
    torch.testing.assert_close(scores, torch.tensor([1., -1.]), atol=1e-6, rtol=1e-6)
    scorer.close()


@pytest.mark.parametrize('fail', [False, True])
def test_cli_parameters_selection_report_and_failure_catalog(tmp_path, monkeypatch, capsys, fail):
    from edc.algorithms.registry import AlgorithmSpec, Registry
    from edc.execution.cli import main
    source = tmp_path / 'source'; source.mkdir()
    (source / 'dataset.yaml').write_text('schema_version: 1\nepisodes:\n' + ''.join(
        f'  - {{id: ep{i}, path: ep{i}, format: episode}}\n' for i in range(3)))
    for i in range(3):
        ep = source / f'ep{i}'; ep.mkdir()
        (ep / 'trajectory.json').write_text('{"data": [{"timestamp": 1, "joint_pos": [1]}]}')
    class Method:
        spec = AlgorithmSpec('test__policy', '1', 'policy', 'test', 'synthetic', category='policy_value',
            granularity='dataset', parameter_schema={'type': 'object', 'required': ['drop_percent'],
            'properties': {'drop_percent': {'type': 'number'}}})
        def preflight_dataset(self, dataset, params):
            return 'runnable', ''
        def run(self, context, params):
            assert [e.id for e in context.dataset.iter_episodes()] == ['ep0', 'ep2']
            context.write_result('provenance.json', {'synthetic': True})
            if fail:
                raise RuntimeError('model initialization failed')
            return {'model': 'PI05', 'drop_percent': params['drop_percent'], 'assessment_complete': True,
                    'episodes': [{'episode_id': 'ep0', 'score': -.25, 'task': '<pick>',
                    'sample_coverage': 1, 'recommendation': 'remove_candidate'}]}
    registry = Registry('edc.algorithms'); registry.register(Method())
    monkeypatch.setattr('edc.execution.runner.algorithms', lambda: registry)
    parameter_file = tmp_path / 'params.json'; parameter_file.write_text('{"test__policy": {"drop_percent": 50}}')
    output = tmp_path / 'out'
    assert main(['run', str(source), '--algorithm', 'test__policy', '--episode-id', 'ep2', '--episode-id', 'ep0',
                 '--params', str(parameter_file), '--output', str(output)]) == (1 if fail else 0)
    capsys.readouterr()
    entry, = json.loads((output / 'catalog.json').read_text())['runs']
    record = json.loads((output / entry['records'][0]).read_text())
    assert any(p.endswith('provenance.json') for p in record['artifacts'])
    text = (output / 'report.html').read_text()
    if fail:
        assert record['status'] == 'processing_error' and '建议保留' not in text
    else:
        assert record['status'] == 'completed' and 'PI05' in text and '50%' in text
        assert '建议筛除' in text and '-0.25' in text and '&lt;pick&gt;' in text
        assert '质检报告' not in text and '<title>策略价值评估报告</title>' in text


@pytest.mark.parametrize('payload', ['[]', '{RoboDrop: 5}', '{other: {drop_percent: 50}}'])
def test_cli_rejects_invalid_parameter_maps_before_reading_data(tmp_path, payload, capsys):
    from edc.execution.cli import main
    path = tmp_path / 'params.yaml'; path.write_text(payload)
    assert main(['run', str(tmp_path / 'absent'), '--algorithm', 'RoboDrop',
                 '--params', str(path), '--output', str(tmp_path / 'out')]) == 2
    assert '--params' in capsys.readouterr().err
    assert not (tmp_path / 'out').exists()


@pytest.mark.parametrize('ids', [['missing'], ['ep0', 'ep0']])
def test_cli_rejects_unknown_or_duplicate_stable_ids(tmp_path, ids, capsys):
    from edc.execution.cli import main
    source = tmp_path / 'data'; source.mkdir()
    (source / 'dataset.yaml').write_text('schema_version: 1\nepisodes:\n  - {id: ep0, path: ep0, format: episode}\n')
    ep = source / 'ep0'; ep.mkdir()
    (ep / 'trajectory.json').write_text('{"data": [{"timestamp": 1, "joint_pos": [1]}]}')
    assert main(['run', str(source), '--algorithm', 'RoboDrop', '--output', str(tmp_path / 'out'),
                 *[arg for ident in ids for arg in ('--episode-id', ident)]]) == 2
    assert 'unique IDs present' in capsys.readouterr().err
    assert not (tmp_path / 'out').exists()


def test_runtime_version_rejected_before_loading_models(monkeypatch):
    from edc.algorithms.policy_value.algorithms.RoboDrop.worker import _runtime_evidence
    monkeypatch.setattr('importlib.metadata.version', lambda name: '0.0')
    monkeypatch.setattr('importlib.util.find_spec', lambda name: pytest.fail('must check versions before models'))
    with pytest.raises(ImportError, match='torch==2.7.1'):
        _runtime_evidence({'workdir': '.', 'params': {}})


def test_runtime_source_mismatch_rejected_before_loading_models(tmp_path, monkeypatch):
    from edc.algorithms.policy_value.algorithms.RoboDrop.worker import _runtime_evidence
    for name in ('openpi', 'lerobot'):
        root = tmp_path / name; root.mkdir()
        (root / '__init__.py').write_text('changed source')
    monkeypatch.setattr('importlib.metadata.version', lambda name: {'torch': '2.7.1', 'transformers': '4.53.2'}[name])
    monkeypatch.setattr('importlib.util.find_spec', lambda name: SimpleNamespace(submodule_search_locations=[str(tmp_path / name)]))
    with pytest.raises(ImportError, match='RoboDrop revision'):
        _runtime_evidence({'workdir': str(tmp_path), 'params': {}})
