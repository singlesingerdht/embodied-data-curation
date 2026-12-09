"""推荐和执行必须绑定同一条被选中手臂的数据列，没选中的手臂的数据（如 NaN）不能漏进来。"""
import copy
import hashlib
import json
import numpy as np
import pytest
from edc import open_dataset, run
from edc.algorithms.registry import algorithms
from edc.algorithms.recommendations import recommend_episode
from edc.data.ir.units import SIEpisode
from edc.robots.card import compile_card


@pytest.mark.parametrize('layout', ['shared', 'separate'])
@pytest.mark.parametrize('selection', [['left'], ['right'], 'all'])
@pytest.mark.parametrize('explicit_raw', [False, True])
def test_unselected_nan_cannot_leak(tmp_path, layout, selection, explicit_raw):
    h5py = pytest.importorskip('h5py')
    source = tmp_path/'data.h5'
    left = np.linspace(0, .5, 300).reshape(-1, 1)
    right = left.copy(); right[150, 0] = np.nan
    with h5py.File(source, 'w') as f:
        f['timestamp'] = np.arange(300)*.01
        if layout == 'shared':
            f['state'] = np.column_stack([left, right])
        else:
            f['l'] = left; f['r'] = right
    card = {'robot': {'name': 'test', 'confirmed_by': 'synthetic'},
        'data': {'time': {'source': 'timestamp', 'unit': 's'}, 'min_duration_s': 1},
        'arms': {a: {'joints': {'source': 'state' if layout == 'shared' else src,
            'index': i if layout == 'shared' else 0, 'unit': 'rad'}}
            for a,src,i in [('left','l',0),('right','r',1)]}}
    profile, defaults, _ = compile_card(card)
    params = {**defaults['Numeric_Check'], 'arms': selection}
    if explicit_raw:
        params['channels'] = ['state'] if layout == 'shared' else (['l', 'r'] if selection == 'all' else
            ['l' if selection == ['left'] else 'r'])
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    with open_dataset(source, profile=profile) as ds:
        ep = SIEpisode(next(ds.iter_episodes())).open()
        try:
            entry = recommend_episode(ep, {'Numeric_Check': algorithms().plugins['Numeric_Check']},
                {'Numeric_Check': params})['algorithms'][0]
            recommended = entry['instances'][0]['input_scope']['channels']
        finally:
            ep.close()
        run(ds, algorithm_ids=['Numeric_Check'], params={'Numeric_Check': params}, output=tmp_path/'out')
    records = list((tmp_path/'out').glob('_runs/*/Numeric_Check/records.jsonl'))
    record = json.loads(records[0].read_text().splitlines()[0])
    assert record['status'] == 'completed', record['reason']
    assert recommended == record['input_scope']['channels']
    reports = record['result']['reports']
    expected = ['left', 'right'] if selection == 'all' else selection
    assert {r['input_channel'] for r in reports} == {f'joint/arm/{a}/feedback' for a in expected}
    assert any(r.get('finite') is False for r in reports) == ('right' in expected)
    assert hashlib.sha256(source.read_bytes()).hexdigest() == before
    assert any(x['reason'] == 'covered_by_derived_fields' for x in record['input_scope']['excluded_inputs'])


def test_main_gripper_and_missing_ownership(tmp_path):
    from types import SimpleNamespace
    from edc.data.ir.dataset import Channel
    from edc.robots.scope import instances
    profile, _, _ = compile_card({'robot': {'name': 'single', 'confirmed_by': 'test'},
        'arms': {'main': {'joints': {'source': 'state', 'index': 0, 'unit': 'rad'},
                         'gripper': {'source': 'grip', 'unit': 'unknown'}}}})
    assert profile['channels']['gripper/main']['robot_part'] == 'main'
    assert profile['channels']['grip']['robot_part'] == 'main'
    c = Channel('joint/arm/main/feedback', 'joint_space', ['position'], 10, 'x', value_available=True,
        robot_part='main', source_kind='feedback')
    raw = Channel('unowned', 'other', ['value'], 10, 'x', value_available=True)
    ep = SimpleNamespace(profile=profile, channels={c.name:c, raw.name:raw})
    instance = instances(ep, {}, 'numeric')[0]
    assert instance['scope']['arms'] == ['main']
    assert instance['scope']['channels'] == [c.name]
    assert instance['scope']['missing_ownership'] == ['unowned']
    assert not instance['complete']


def test_independent_single_arm_public_run(tmp_path):
    folder = tmp_path/'single'; folder.mkdir()
    source = folder/'trajectory.json'
    source.write_text(json.dumps({'data': [{'timestamp': i*.1, 'state': [i*.01]} for i in range(50)]}))
    profile, params, _ = compile_card({'robot': {'name': 'single', 'confirmed_by': 'synthetic'},
        'data': {'time': {'source': 'timestamp', 'unit': 's'}},
        'arms': {'main': {'joints': {'source': 'state', 'index': 0, 'unit': 'rad'}}}})
    with open_dataset(folder, profile=profile) as ds:
        run(ds, algorithm_ids=['Numeric_Check'], params=params, output=tmp_path/'out')
    record = json.loads(next((tmp_path/'out').glob('_runs/*/Numeric_Check/records.jsonl')).read_text())
    assert record['status'] == 'completed'
    assert record['scope_complete'] and record['input_scope']['arms'] == ['main']
    assert not record['input_scope']['missing_arms']
    assert {r['input_channel'] for r in record['result']['reports']} == {'joint/arm/main/feedback'}


def test_unmapped_shared_field_does_not_cross_arm_scope():
    from types import SimpleNamespace
    from edc.data.ir.dataset import Channel
    from edc.robots.scope import instances
    raw = Channel('state', 'other', ['position', 'effort'], 10, 'x', value_available=True)
    channels = {'state': raw}
    profile = {'parts': {a: {'type': 'arm', 'side': a} for a in ['left','right']}}
    for a,i in [('left',0),('right',1)]:
        channels[a] = Channel(a, 'joint_space', ['position'], 10, 'x', value_available=True,
            source_kind='feedback', robot_part=a,
            selection={'channel':'state','field':'position','indices':[i]})
    scope = instances(SimpleNamespace(profile=profile,channels=channels), {'arms':['left']}, 'numeric')[0]
    assert scope['scope']['channels'] == ['left']
    assert scope['scope']['missing_ownership'] == ['state']
    assert not scope['complete']


def test_declared_other_source_unified_across_timing_dedup_and_numeric():
    from types import SimpleNamespace
    from edc.data.ir.dataset import Channel
    from edc.robots.scope import instances
    from edc.algorithms.data_quality.shared.clock import derived_copies
    from edc.algorithms.data_quality.algorithms.Dedup_Check.algorithm import dedup_inputs

    profile, _, _ = compile_card({
        'robot': {'name': 'dual', 'confirmed_by': 'test'},
        'arms': {
            'left': {'joints': {'source': '/left_arm/joint_states', 'field': 'position', 'index': '0-1', 'unit': 'rad'}},
            'right': {'joints': {'source': '/right_arm/joint_states', 'field': 'position', 'index': '0-1', 'unit': 'rad'}},
        },
        'cameras': {'head': {'source': '/camera_head/rgb', 'mount': 'head'}},
        'other': [
            {'source': '/head/joint_states', 'field': 'position', 'label': '头部关节', 'unit': 'unknown'},
            {'source': '/lift/joint_states', 'field': 'position', 'label': '升降机构', 'unit': 'unknown'},
        ],
    })
    ts_cam = [1000.0 + i * (1.0 / 30.0) for i in range(60)]
    ts_arm = [1000.0 + i * 0.01 for i in range(200)]
    ts_head = [1000.0 + i * 0.02 for i in range(100)]
    ts_head[20] = ts_head[19]  # duplicate header timestamp on /head/joint_states
    ts_lift = [1000.0 + i * 0.02 for i in range(100)]

    def mk(name, modality, fields, ts, **kw):
        return Channel(name, modality, fields, len(ts), 'bag.mcap',
                       timestamps=ts, time_source='acquisition', clock='dual_clock', **kw)

    channels = {
        '/camera_head/rgb': mk('/camera_head/rgb', 'rgb', [], ts_cam, image_available=True, robot_part='head'),
        '/left_arm/joint_states': mk('/left_arm/joint_states', 'other', ['position'], ts_arm, value_available=True, robot_part='left'),
        '/right_arm/joint_states': mk('/right_arm/joint_states', 'other', ['position'], ts_arm, value_available=True, robot_part='right'),
        'joint/arm/left/feedback': mk('joint/arm/left/feedback', 'joint_space', ['position'], ts_arm, value_available=True,
                                      robot_part='left', source_kind='feedback',
                                      selection={'channel': '/left_arm/joint_states', 'field': 'position', 'indices': [0, 1]}),
        'joint/arm/right/feedback': mk('joint/arm/right/feedback', 'joint_space', ['position'], ts_arm, value_available=True,
                                       robot_part='right', source_kind='feedback',
                                       selection={'channel': '/right_arm/joint_states', 'field': 'position', 'indices': [0, 1]}),
        '/head/joint_states': mk('/head/joint_states', 'other', ['position'], ts_head, value_available=True),
        '/lift/joint_states': mk('/lift/joint_states', 'other', ['position'], ts_lift, value_available=True),
        'other/0': mk('other/0', 'other', ['value'], ts_head, value_available=True,
                      selection={'channel': '/head/joint_states', 'fields': {'value': 'position'}}),
        'other/1': mk('other/1', 'other', ['value'], ts_lift, value_available=True,
                      selection={'channel': '/lift/joint_states', 'fields': {'value': 'position'}}),
    }
    raw_map = {
        name: SimpleNamespace(
            modality=c.modality,
            time_source='acquisition',
            container_timestamps_ns=None if c.selection else [int(t * 1e9) for t in c.timestamps],
            acquisition_timestamps_ns=[int(t * 1e9) for t in c.timestamps],
            seqs=None,
        )
        for name, c in channels.items()
    }
    ep = SimpleNamespace(profile=profile, channels=channels, raw=raw_map.get, format='mcap')

    # 1. Non-numeric mode ('channels'): keeps /head/joint_states and /lift/joint_states with complete scope.
    ch_inst = instances(ep, {}, 'channels')[0]
    assert ch_inst['complete'] is True
    assert ch_inst['scope']['missing_ownership'] == []
    assert ch_inst['scope']['excluded_inputs'] == []
    assert '/head/joint_states' in ch_inst['scope']['shared_channels']
    assert '/lift/joint_states' in ch_inst['scope']['shared_channels']

    # derived_copies drops other/0 and other/1 once their raw sources are retained.
    dropped = derived_copies(ep)
    assert 'other/0' in dropped and 'other/1' in dropped
    assert '/head/joint_states' not in dropped and '/lift/joint_states' not in dropped

    # Dedup_Check inspects /head/joint_states and /lift/joint_states (not other/0 or other/1).
    dedup_names = {name for name, _ in dedup_inputs(ep)}
    assert {'/head/joint_states', '/lift/joint_states'} <= dedup_names
    assert 'other/0' not in dedup_names and 'other/1' not in dedup_names

    # 2. Numeric mode: keeps other/0 and other/1, excludes raw sources as covered_by_derived_fields (no double check).
    num_inst = instances(ep, {}, 'numeric')[0]
    assert num_inst['complete'] is True
    assert 'other/0' in num_inst['scope']['channels'] and 'other/1' in num_inst['scope']['channels']
    assert '/head/joint_states' not in num_inst['scope']['channels']
    assert '/lift/joint_states' not in num_inst['scope']['channels']
    reasons_by_ch = {x['channel']: x['reason'] for x in num_inst['scope']['excluded_inputs']}
    assert reasons_by_ch['/head/joint_states'] == 'covered_by_derived_fields'
    assert reasons_by_ch['/lift/joint_states'] == 'covered_by_derived_fields'

    # 3. Uncovered extra numeric field on raw source is still flagged in numeric mode,
    #    and truly unowned raw channels remain flagged in both channels and numeric modes.
    extra_channels = dict(channels)
    extra_channels['/head/joint_states'] = mk('/head/joint_states', 'other', ['position', 'extra'], ts_head, value_available=True)
    extra_channels['stray_raw'] = mk('stray_raw', 'other', ['value'], ts_lift, value_available=True)
    ep_extra = SimpleNamespace(profile=profile, channels=extra_channels, raw=raw_map.get, format='mcap')
    num_extra = instances(ep_extra, {}, 'numeric')[0]
    assert not num_extra['complete']
    assert set(num_extra['scope']['missing_ownership']) == {'/head/joint_states', 'stray_raw'}
    ch_extra = instances(ep_extra, {}, 'channels')[0]
    assert not ch_extra['complete']
    assert ch_extra['scope']['missing_ownership'] == ['stray_raw']
