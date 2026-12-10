"""检查范围、证据和“只评估了一部分”相关的回归测试；数据都是合成的。"""
import json
from types import SimpleNamespace

import numpy as np
import pytest

from edc.data.ir.metadata import TopicInfo
from edc.algorithms.data_quality.shared.timing_scope import timing_exclusion_reason
from edc.algorithms.data_quality.algorithms.Check_Timestamp import method as timestamp_method
from edc.algorithms.data_quality.algorithms.Check_Timestamp.algorithm import alignment
from edc.algorithms.data_quality.algorithms.Root_Cause.root_cause import analyze_root_cause, _detect_real_stall
from edc.algorithms.data_quality.algorithms.Root_Cause.method import assess as root_assess


def timing_info(extra=None):
    axes = {'/head/rgb': (np.arange(100) / 30).tolist(),
            '/arm/joint_states': (np.arange(100) / 30 + .001).tolist()}
    topics = {name: TopicInfo(name, count=len(ts), modality='rgb' if 'rgb' in name else 'joint_space',
                              timestamps=ts, time_source='container') for name, ts in axes.items()}
    topics.update(extra or {})
    return SimpleNamespace(channels=topics, raw=topics.get, format='mcap')


def assess_from_ir(ep):
    return alignment(ep, timestamp_method)


def test_metadata_does_not_reduce_timestamp_score_and_remains_auditable():
    baseline = assess_from_ir(timing_info())
    metadata = TopicInfo('/instruction_data', msg_type='std_msgs/msg/String', count=1,
                         timestamps=[0.], time_source='container')
    result = assess_from_ir(timing_info({metadata.name: metadata}))
    assert result['score'] == baseline['score']
    assert result['sub_indicators'] == baseline['sub_indicators']
    assert result['excluded_topics'] == [{'topic': '/instruction_data', 'reason': 'non_sampled_text',
                                         'sample_count': 1, 'included_in_score': False}]
    assert not result['timestamp_scope']['metadata_in_score']


@pytest.mark.parametrize('modality,msg_type,name', [
    ('task_text', '', '/instruction'), ('annotation', '', '/events'),
    ('other', 'sensor_msgs/msg/CameraInfo', '/calibration'), ('other', '', '/tf_static')])
def test_explicit_metadata_scope(modality, msg_type, name):
    topic = TopicInfo(name, modality=modality, msg_type=msg_type, count=10)
    assert timing_exclusion_reason(name, topic)


def test_reference_camera_scores_own_cadence_and_bad_time_excludes():
    # 头部相机自己断 1 秒：单独一行只看节奏、只扣分（低于其他路平均才计入）；时间重复 → 不能当基准，整项 0 分排除
    ep = timing_info()
    head = ep.channels['/head/rgb']
    good = assess_from_ir(ep)
    others = [s['score'] for s in good['sub_indicators'] if s['name'] != '/head/rgb']
    assert good['score'] == pytest.approx(sum(others) / len(others))  # 头部节奏好不加分
    head.timestamps = (np.arange(100) / 30 + (np.arange(100) >= 50) * 1.0).tolist()
    bad = assess_from_ir(ep)
    row = next(s for s in bad['sub_indicators'] if s['name'] == '/head/rgb')
    assert row['score'] < 100 and [d['name'] for d in row['details']] == ['采样稳定性']
    assert bad['score'] < good['score']
    head.timestamps = head.timestamps[:10] + head.timestamps[9:99]
    result = assess_from_ir(ep)
    assert result['score'] == 0 and result['verdict'] == 'DO_NOT_USE'
    assert any('时间重复 1 次' in r for r in result['reasons'])


def test_short_sensor_is_not_silently_filtered_as_metadata():
    single = TopicInfo('/wrist/rgb', modality='rgb', count=1, timestamps=[0.])
    ep = timing_info({single.name: single})
    result = assess_from_ir(ep)
    assert single.name in result['timestamp_scope']['included_topics']
    assert single.name in {sub['name'] for sub in result['sub_indicators']}
    assert not result['excluded_topics']


def test_metadata_cannot_supply_missing_second_sampled_stream():
    ep = timing_info({'/metadata': TopicInfo('/metadata', count=1, timestamps=[0.])})
    del ep.channels['/arm/joint_states']
    result = assess_from_ir(ep)
    assert result['score'] is None and result['verdict'] == 'NOT_APPLICABLE'
    assert result['excluded_topics'][0]['topic'] == '/metadata'


def test_metadata_clock_does_not_block_but_sensor_clock_still_matters():
    from edc.data.ir.dataset import Channel
    from edc.algorithms.data_quality.adapters.cpu import builtins, preflight
    channels = {name: Channel(name, modality, [], 20, '', time_source='container',
                              clock=clock, timestamps=(np.arange(20) * .1).tolist())
                for name, modality, clock in [('/head/rgb', 'rgb', 'recorder'),
                                               ('/arm/joints', 'joint_space', 'recorder'),
                                               ('/metadata', 'other', None)]}
    ep = SimpleNamespace(channels=channels, profile={})
    for ident in ('Check_Timestamp', 'Root_Cause'):
        plugin = next(p for p in builtins() if p.spec.id == ident)
        assert preflight(plugin, ep)[0] == 'runnable'
        channels['/arm/joints'].clock = 'different'
        # Cadence observations remain available; only cross-clock algorithms block.
        assert preflight(plugin, ep)[0] == ('runnable' if ident == 'Check_Timestamp' else 'missing_input')
        channels['/arm/joints'].clock = 'recorder'


def gap_axis(gap=.676, index=50):
    ts = np.arange(150) * .01
    ts[index + 1:] += gap - .01
    return ts.tolist()


def test_root_cause_inspects_later_channels_and_is_order_independent():
    healthy = (np.arange(150) * .01).tolist()
    data = {'/healthy/joints': healthy, '/faulty/joints': gap_axis()}
    result = analyze_root_cause(data)
    assert result == analyze_root_cause(dict(reversed(list(data.items()))))
    assert result['max_gap_s'] == .676 and result['is_real_hole']
    event = result['channel_gap_evidence']['/faulty/joints']['events'][0]
    assert (event['before_index'], event['after_index']) == (50, 51)
    assert event['gap_s'] == pytest.approx(.676)
    assert _detect_real_stall({}) == (False, 0., 0.)


def test_root_does_not_count_same_source_topics_as_three_sources():
    axes = {f'/arm/{name}': gap_axis() for name in ('position', 'velocity', 'end_pose')}
    assert not analyze_root_cause(axes)['correlated_gaps']
    explicit = analyze_root_cause(axes, families={name: str(i) for i, name in enumerate(axes)})
    assert len(explicit['correlated_gaps']) == 1
    assert explicit['correlated_is_real_hole']
    assert explicit['gap_excess_s'] == .666  # not 3 * .666
    assert explicit['correlated_gaps'][0]['max_gap_ms'] == 676
    with pytest.raises(ValueError, match='families'):
        analyze_root_cause(axes, families={'/absent': 'sensor'})


def test_unrelated_long_gap_does_not_promote_short_correlated_event():
    axes = {f'/{name}/samples': gap_axis(.15) for name in ('a', 'b', 'c')}
    axes['/local/samples'] = gap_axis(.676, index=110)
    result = root_assess(axes)
    assert result['root_cause']['is_real_hole']
    assert not result['root_cause']['correlated_is_real_hole']
    assert result['sub_indicators'][0]['score'] == 70
    assert result['sub_indicators'][1]['score'] == 70  # /local 单独断了 0.676 秒
    assert result['warnings']
    assert result['verdict'] == 'NEEDS_REVIEW'


def test_micro_jitter_does_not_produce_correlated_stalls():
    # 高频主臂（100Hz）常见的 25-40ms 调度微抖动不应聚成伪跨通道停顿；真实 150ms 跨通道空档仍会被检出。
    jitter_axes = {
        '/master_left_arm/end_pose': gap_axis(.028, index=40),
        '/master_right_arm/end_pose': gap_axis(.032, index=40),
        '/master_left_gripper/joint_states': gap_axis(.035, index=40),
        '/master_right_gripper/joint_states': gap_axis(.030, index=40),
    }
    rc = root_assess(jitter_axes)
    assert rc['root_cause']['correlated_gaps'] == []
    assert rc['score'] == 100.0
    assert rc['verdict'] == 'ACCEPTABLE'

    real_axes = {name: gap_axis(.15, index=40) for name in jitter_axes}
    rc_real = root_assess(real_axes)
    assert len(rc_real['root_cause']['correlated_gaps']) == 1
    assert rc_real['root_cause']['correlated_gaps'][0]['max_gap_ms'] == pytest.approx(150.0, abs=1.0)


def test_root_cause_timestamp_scope_matches_source_groups_after_derived_drop():
    from edc.algorithms.data_quality.algorithms.Root_Cause.algorithm import Algorithm as RootCauseAlgo
    from edc.algorithms.data_quality.algorithms.Root_Cause import method as root_method

    ep = timing_info({
        'joint/arm/left/feedback': TopicInfo(
            'joint/arm/left/feedback', count=100, modality='joint_space',
            timestamps=(np.arange(100) / 30 + .001).tolist(), time_source='container',
        ),
    })
    report = RootCauseAlgo._root_cause(
        ep, root_method, shift={}, params={}, drop=('joint/arm/left/feedback',),
    )
    included = report['timestamp_scope']['included_topics']
    source_groups = sorted(report['root_cause']['source_groups'])
    assert included == source_groups == ['/arm/joint_states', '/head/rgb']
    assert report['derived_copies_not_scored'] == ['joint/arm/left/feedback']


def test_single_channel_gap_is_reviewed_and_named():
    # 只有一路（如头部相机）断 1 秒、其他路正常：不是整机卡顿，判复核并写明哪一路、第几秒
    axes = {f'/{name}/samples': (np.arange(150) * .01).tolist() for name in ('a', 'b', 'c')}
    axes['/cam/image'] = gap_axis(1.0, index=60)
    result = root_assess(axes)
    single = result['sub_indicators'][1]
    assert result['verdict'] == 'NEEDS_REVIEW' and result['assessment_complete']
    assert single['score'] == 70 and '/cam/image 第 0.6–1.6 秒（断 1.0 秒）' in single['raw_value']
    assert result['sub_indicators'][0]['score'] == 100


@pytest.mark.parametrize('axes', [{}, {'/a': [1.]}, {'/a': [1., 2.], '/b': [1.]}])
def test_root_insufficient_intervals_never_pass(axes):
    result = root_assess(axes)
    assert result['score'] is None and not result['assessment_complete']


def test_increasing_timestamps_and_repeated_images_are_independent(tmp_path):
    cv2 = pytest.importorskip('cv2'); pytest.importorskip('xxhash')
    from edc.algorithms.data_quality.algorithms.Video_Integrity.frame_quality import FrameQualityDetector
    from edc.algorithms.data_quality.algorithms.Dedup_Check.method import assess
    path = tmp_path/'lossless.avi'
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*'FFV1'), 30, (64, 64))
    assert writer.isOpened()
    image = np.random.default_rng(20261020).integers(40, 200, (64, 64, 3), dtype=np.uint8)
    for _ in range(31):
        writer.write(image)
    writer.release()
    pixels = FrameQualityDetector(sample_step=1, downscale=1).detect(path)
    timestamp_result = assess((np.arange(31)/30).tolist())
    assert timestamp_result['dedup']['timestamp_dedup']['duplicate_count'] == 0
    assert len(pixels['freeze_segments']) == 1
    assert pixels['freeze_segments'][0]['count'] == 30
    assert pixels['total_frames'] == 31
