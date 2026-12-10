"""Benign system pauses and the 85/75 timestamp thresholds; fixtures are synthetic."""
from types import SimpleNamespace

import pytest

from edc.algorithms.data_quality.algorithms.Check_Timestamp.method import (
    DEFAULT_DT_CV_NO_PENALTY, DEFAULT_DT_CV_ZERO, DEFAULT_LONG_GAP_MULTIPLE,
    DEFAULT_LONG_GAP_RATIO_WARNING, DEFAULT_LONG_GAP_RATIO_ZERO,
    _detect_pause_windows, _interval_in_pause_window, _timestamp_in_pause_interior,
    grade_from_score, stream_dt_metrics)
from edc.algorithms.data_quality.algorithms.Root_Cause.root_cause import (
    _benign_pause_events, _extract_gap_patterns)
from edc.algorithms.data_quality.algorithms.Root_Cause.method import assess as root_assess


def timeline(rate_hz=30.0, samples=120, pause_index=None, pause_s=0.5):
    """Evenly sampled timeline; every sample from pause_index on is delayed by pause_s."""
    base = [i / rate_hz for i in range(samples)]
    if pause_index is None:
        return base
    return [t + pause_s if i >= pause_index else t for i, t in enumerate(base)]


def dt_args():
    return SimpleNamespace(dt_cv_no_penalty=DEFAULT_DT_CV_NO_PENALTY, dt_cv_zero=DEFAULT_DT_CV_ZERO,
                           long_gap_ratio_warning=DEFAULT_LONG_GAP_RATIO_WARNING,
                           long_gap_ratio_zero=DEFAULT_LONG_GAP_RATIO_ZERO,
                           long_gap_multiple=DEFAULT_LONG_GAP_MULTIPLE,
                           absolute_error_floor_ms=0.0)


@pytest.mark.parametrize('score,grade,passed', [
    (96.0, 'S', True), (95.0, 'A', True), (90.5, 'A', True), (90.0, 'B', True),
    (85.0, 'B', True), (84.9, 'C', True), (75.0, 'C', True), (74.9, 'D', False)])
def test_grade_boundaries_follow_the_85_and_75_lines(score, grade, passed):
    assert grade_from_score(score)[:2] == (grade, passed)


def test_pause_window_needs_a_majority_of_channels():
    together = {f'/cam{i}/rgb': timeline(pause_index=60) for i in range(6)}
    windows = _detect_pause_windows(together)
    assert len(windows) == 1 and windows[0]['affected_channels'] == 6

    alone = {f'/cam{i}/rgb': timeline() for i in range(6)}
    alone['/cam0/rgb'] = timeline(pause_index=60)
    assert _detect_pause_windows(alone) == []


def test_pause_window_ignores_outages_longer_than_the_limit():
    channels = {f'/cam{i}/rgb': timeline(pause_index=60, pause_s=5.0) for i in range(6)}
    assert _detect_pause_windows(channels) == []


def test_pause_window_rejects_outages_over_3000_ms():
    within = {f'/cam{i}/rgb': timeline(pause_index=60, pause_s=2.8) for i in range(6)}
    assert len(_detect_pause_windows(within)) == 1
    over = {f'/cam{i}/rgb': timeline(pause_index=60, pause_s=3.0) for i in range(6)}  # 3.0 + 0.033s > 3.0s
    assert _detect_pause_windows(over) == []


def test_cadence_metrics_exclude_intervals_inside_pause_windows():
    ts = timeline(pause_index=60, pause_s=0.6)
    window = {'start_time': ts[59], 'end_time': ts[60], 'affected_channels': 6, 'max_gap_ms': 633.3}
    raw = stream_dt_metrics(ts, dt_args())
    filtered = stream_dt_metrics(ts, dt_args(), [window])
    assert raw['long_gap_count'] == 1
    assert filtered['long_gap_count'] == 0
    # 窗口判定带 50ms 边界容差，30Hz 下相邻的 1~2 个正常间隔也会被一并排除。
    assert filtered['pause_excluded_long_gap_count'] >= 1
    assert filtered['long_gap_total_count'] == filtered['pause_excluded_long_gap_count']
    assert filtered['dt_cv'] < raw['dt_cv']


def test_pause_boundary_samples_stay_in_the_metrics():
    windows = [{'start_time': 2.0, 'end_time': 2.5, 'affected_channels': 4, 'max_gap_ms': 500.0}]
    assert _interval_in_pause_window(2.0, 2.5, windows)
    assert not _interval_in_pause_window(1.9, 2.5, windows)
    assert _timestamp_in_pause_interior(2.25, windows)
    assert not _timestamp_in_pause_interior(2.005, windows)  # 边界样本仍参与配对覆盖率


def test_benign_events_need_eight_channels_without_unbounded_global_washout():
    eight = {'gaps': [{'topic': f'/cam{i}/rgb'} for i in range(8)], 'max_gap_ms': 900.0}
    five = {'gaps': [{'topic': f'/cam{i}/rgb'} for i in range(5)], 'max_gap_ms': 900.0}
    over = {'gaps': [{'topic': f'/cam{i}/rgb'} for i in range(8)], 'max_gap_ms': 3100.0}
    assert _benign_pause_events([eight], {}) == [eight]
    assert _benign_pause_events([five], {}) == []
    assert _benign_pause_events([over], {}) == []

    # 旧 Rule 2 的无上限全局洗白已移除：5 路卡顿不得因为全局多通道有长间隔而被洗白
    mostly_long = {f'/topic{i}': {'long_gap': i < 7} for i in range(12)}
    assert _benign_pause_events([five] * 3, mostly_long) == []


def test_periodic_gaps_inside_a_benign_window_are_explained():
    ts = [0.0]
    gap_at = []
    for step in [0.1, 0.1, 0.5] * 10:
        if step == 0.5:
            gap_at.append(len(ts) - 1)
        ts.append(ts[-1] + step)
    pattern = _extract_gap_patterns({'/cam/rgb': ts})['/cam/rgb']
    assert pattern['periodic'] and pattern['unexplained_gap_count'] > 0

    benign = [{'gaps': [{'time': ts[i], 'gap_s': ts[i + 1] - ts[i]} for i in gap_at]}]
    covered = _extract_gap_patterns({'/cam/rgb': ts}, benign)['/cam/rgb']
    assert covered['unexplained_gap_count'] == 0


def root_axes(pause_s):
    ts = timeline(samples=200, pause_index=60, pause_s=pause_s)
    names = ['/cam0/rgb', '/cam1/rgb', '/cam2/rgb', '/arm/pos', '/arm/vel', '/arm/cur',
             '/lidar/scan', '/imu/data']
    return {name: ts for name in names}


def test_root_cause_downgrades_a_benign_pause_and_excludes_over_3s_outage():
    benign = root_assess(root_axes(1.0))
    assert benign['root_cause']['has_benign_pauses']
    assert benign['sub_indicators'][0]['score'] == 85
    assert '系统级暂停' in benign['sub_indicators'][0]['raw_value']

    outage = root_assess(root_axes(4.0))
    assert not outage['root_cause']['has_benign_pauses']
    assert outage['sub_indicators'][0]['score'] == 0.0
    assert outage['verdict'] == 'DO_NOT_USE' and outage['passed'] is False


def test_root_cause_benign_limit_matches_the_3000_ms_window_limit():
    assert root_assess(root_axes(2.8))['root_cause']['has_benign_pauses']
    over = root_assess(root_axes(3.1))
    assert not over['root_cause']['has_benign_pauses']
    assert over['verdict'] == 'DO_NOT_USE'


def test_parse_pause_markers_generic_protocol():
    from edc.data.readers.ros_metadata import parse_pause_markers

    spec = {
        'source': '/custom/stage_event',
        'field': 'data',
        'format': 'suffix_01',
        'separator': '|',
        'ignore': ['drop'],
    }
    events = [
        (0.0, 'drop'),
        (1.0, 'task_a|ok0'),
        (10.0, 'task_a|ok1'),
        (11.5, 'task_b|ok0'),
        (20.0, 'task_b|ok1'),
        (22.0, 'task_c|ok0'),
        (30.0, 'task_c|ok1'),
    ]
    windows = parse_pause_markers(events, spec)
    assert len(windows) == 2
    assert windows[0]['start_time'] == 10.0 and windows[0]['end_time'] == 11.5
    assert windows[0]['from_label'] == 'task_a' and windows[0]['to_label'] == 'task_b'
    assert windows[1]['start_time'] == 20.0 and windows[1]['end_time'] == 22.0

    # 单段数据：识别到了起止标记但无切换区间 -> 返回空列表（而非 None）
    single = parse_pause_markers([(0.0, 'drop'), (1.0, 'task_a|ok0'), (10.0, 'task_a|ok1')], spec)
    assert single == []
    # 无有效标记或不符合 separator 约束（如版本号/日期结尾为 0/1）-> 返回 None（走兜底路径）
    assert parse_pause_markers([], spec) is None
    assert parse_pause_markers([(0.0, 'drop')], spec) is None
    assert parse_pause_markers([(1.0, 'task_v1'), (2.0, '20261200')], spec) is None


def test_distribute_data_switch_rules_and_intra_subtask_stall():
    from edc.algorithms.data_quality.algorithms.Check_Timestamp.method import assess as ct_assess
    import numpy as np

    # 3 相机 + 5 机械臂：第 60 帧处有 2.8s 子任务切换，第 140 帧处有子任务内仅机械臂 1.2s 黑屏
    base_cam = timeline(rate_hz=30.0, samples=220, pause_index=60, pause_s=2.8)
    arm_ts = [t + 1.2 if i >= 140 else t for i, t in enumerate(base_cam)]
    cameras = {'/cam0/rgb', '/cam1/rgb', '/cam2/rgb'}
    ts_map = {
        '/cam0/rgb': base_cam, '/cam1/rgb': base_cam, '/cam2/rgb': base_cam,
        '/arm_l/joint': arm_ts, '/arm_r/joint': arm_ts,
        '/master_l/joint': arm_ts, '/master_r/joint': arm_ts, '/pose/ee': arm_ts,
    }
    switches = [{'start_time': base_cam[59], 'end_time': base_cam[60],
                 'from_subtask': 'a', 'to_subtask': 'b', 'source': 'distribute_data'}]

    # 1) 仅有 2.8s 子任务切换（无子任务内卡顿）→ 两边均良性通过
    clean_map = {k: base_cam for k in ts_map}
    img = np.zeros((120, 160, 3), dtype=np.uint8)
    frames_at = lambda name, idxs: {i: img for i in idxs}
    ct_clean = ct_assess(clean_map, cameras, frames_at=frames_at, subtask_switches=switches)
    rc_clean = root_assess(clean_map, cameras=cameras, subtask_switches=switches)
    assert ct_clean['verdict'] == 'ACCEPTABLE'
    assert rc_clean['verdict'] == 'ACCEPTABLE' and rc_clean['root_cause']['has_benign_pauses']

    # 2) 子任务内机械臂黑屏（1.2s）不能被前面的良性切换洗白 → Root_Cause 判 NEEDS_REVIEW
    rc_stall = root_assess(ts_map, cameras=cameras, subtask_switches=switches)
    assert not rc_stall['root_cause']['has_benign_pauses']
    assert rc_stall['sub_indicators'][0]['score'] == 60.0
    assert rc_stall['verdict'] == 'NEEDS_REVIEW'

    # 3) 切换声明 2.97s，但传感器实际断流 3.10s (>3.0s) → 两边均 DO_NOT_USE
    over_ts = timeline(rate_hz=30.0, samples=220, pause_index=60, pause_s=3.07)  # actual ~3.10s
    over_map = {k: over_ts for k in ts_map}
    tight_switch = [{'start_time': over_ts[59] + 0.05, 'end_time': over_ts[60] - 0.08,
                     'from_subtask': 'a', 'to_subtask': 'b', 'source': 'distribute_data'}]
    ct_over = ct_assess(over_map, cameras, frames_at=frames_at, subtask_switches=tight_switch)
    rc_over = root_assess(over_map, cameras=cameras, subtask_switches=tight_switch)
    assert ct_over['verdict'] == 'DO_NOT_USE' and ct_over['passed'] is False
    assert ct_over['over_limit_gaps']
    assert rc_over['verdict'] == 'DO_NOT_USE' and rc_over['passed'] is False
    assert rc_over['root_cause']['exceeded_pause_windows']


def test_fallback_requires_camera_and_arm_silence_together():
    # 无 /distribute_data 时，相机照录、仅机械臂停 1.2s 不得算良性暂停
    cam_ts = timeline(rate_hz=30.0, samples=200)
    arm_ts = timeline(rate_hz=30.0, samples=200, pause_index=60, pause_s=1.2)
    cameras = {'/cam0/rgb', '/cam1/rgb', '/cam2/rgb'}
    ts_map = {
        '/cam0/rgb': cam_ts, '/cam1/rgb': cam_ts, '/cam2/rgb': cam_ts,
        '/arm_l/joint': arm_ts, '/arm_r/joint': arm_ts,
        '/master_l/joint': arm_ts, '/master_r/joint': arm_ts, '/pose/ee': arm_ts,
    }
    rc = root_assess(ts_map, cameras=cameras, declared_pause_windows=None)
    assert not rc['root_cause']['has_benign_pauses']
    assert rc['root_cause']['benign_pause_windows'] == []
    assert rc['root_cause']['pause_window_source'] == 'fallback_silence'
    assert rc['verdict'] == 'NEEDS_REVIEW'
    assert '子任务' not in rc['sub_indicators'][0]['raw_value']

    # 相机与机械臂同时停 1.2s（全机静默 <=3s）→ 兜底判良性且文案中性
    both_map = {k: arm_ts for k in ts_map}
    rc_both = root_assess(both_map, cameras=cameras, declared_pause_windows=None)
    assert rc_both['root_cause']['has_benign_pauses']
    assert rc_both['verdict'] == 'ACCEPTABLE'
    assert '子任务' not in rc_both['sub_indicators'][0]['raw_value']


def test_solo_camera_blackout_not_swallowed_by_arm_micro_jitter():
    """2.6s 单路相机黑屏不得被同刻两路 25ms 臂微抖动“凑单”吞进跨通道事件。"""
    base_cam = timeline(rate_hz=30.0, samples=200)
    cam_blackout = timeline(rate_hz=30.0, samples=200, pause_index=60, pause_s=2.6)  # starts at t=1.967s
    t_hit = cam_blackout[59]
    # 两路 100Hz 主臂在 t_hit + 20ms 处各有一次 25ms 常规微抖动
    arm_l = [i * 0.01 for i in range(600)]
    idx_l = int(round((t_hit + 0.02) / 0.01))
    arm_l = [t + 0.025 if i > idx_l else t for i, t in enumerate(arm_l)]
    arm_r = [i * 0.01 for i in range(600)]
    idx_r = int(round((t_hit + 0.03) / 0.01))
    arm_r = [t + 0.028 if i > idx_r else t for i, t in enumerate(arm_r)]

    ts_map = {
        '/camera_head/rgb': cam_blackout,
        '/camera_left/rgb': base_cam,
        '/master_left/pose': arm_l,
        '/master_right/pose': arm_r,
    }
    rc = root_assess(ts_map, cameras={'/camera_head/rgb', '/camera_left/rgb'}, subtask_switches=[])
    assert '/camera_head/rgb' in rc['root_cause']['single_gaps']
    assert rc['root_cause']['correlated_gaps'] == []
    assert rc['verdict'] == 'NEEDS_REVIEW'

    # 单路独断 > 3.0s（同样伴随 25ms 微抖动）→ 仍由 single_gaps 抓住并判 DO_NOT_USE
    cam_over = timeline(rate_hz=30.0, samples=200, pause_index=60, pause_s=3.4)
    ts_over = {**ts_map, '/camera_head/rgb': cam_over}
    rc_over = root_assess(ts_over, cameras={'/camera_head/rgb', '/camera_left/rgb'}, subtask_switches=[])
    assert '/camera_head/rgb' in rc_over['root_cause']['single_gaps']
    assert rc_over['verdict'] == 'DO_NOT_USE' and rc_over['passed'] is False


def test_low_rate_camera_lagging_in_benign_switch_not_flagged_as_single_gap():
    """正常子任务切换中，15Hz 低频相机起止滞后 ~200ms 不应误报为单路中断。"""
    main_ts = timeline(rate_hz=30.0, samples=200, pause_index=60, pause_s=1.2)
    sw_start, sw_end = main_ts[59], main_ts[60]
    # 15Hz 深度相机：在 sw_start + 0.18s 处开始断，到 sw_end + 0.05s 恢复
    depth_before = [t for t in (i / 15.0 for i in range(200)) if t <= sw_start + 0.18]
    depth_after = [sw_end + 0.05 + i / 15.0 for i in range(80)]
    depth_ts = depth_before + depth_after

    ts_map = {
        '/cam0/rgb': main_ts, '/cam1/rgb': main_ts, '/cam_head/depth': depth_ts,
        '/arm_l/joint': main_ts, '/arm_r/joint': main_ts,
        '/master_l/joint': main_ts, '/master_r/joint': main_ts,
    }
    switches = [{'start_time': sw_start, 'end_time': sw_end,
                 'from_subtask': 'a', 'to_subtask': 'b', 'source': 'distribute_data'}]
    rc = root_assess(
        ts_map,
        cameras={'/cam0/rgb', '/cam1/rgb', '/cam_head/depth'},
        subtask_switches=switches,
    )
    assert rc['root_cause']['single_gaps'] == {}
    assert rc['root_cause']['has_benign_pauses'] is True
    assert rc['verdict'] == 'ACCEPTABLE'


def test_small_channel_robot_fallback_silence_works_below_four_channels():
    """通道总数 < 4（如 1 相机 + 1 机械臂 + 1 夹爪）时，全机同步停录仍可被兜底路径识别。"""
    ts = timeline(rate_hz=30.0, samples=200, pause_index=60, pause_s=1.2)
    cameras = {'/cam/rgb'}
    three_ch = {'/cam/rgb': ts, '/arm/joint': ts, '/gripper/joint': ts}
    windows = _detect_pause_windows(three_ch, cameras=cameras)
    assert len(windows) == 1 and windows[0]['affected_channels'] == 3

    # 仅机械臂 + 夹爪停、相机不停 → 依然不得算良性暂停
    cam_no_pause = timeline(rate_hz=30.0, samples=200)
    arm_only = {'/cam/rgb': cam_no_pause, '/arm/joint': ts, '/gripper/joint': ts}
    assert _detect_pause_windows(arm_only, cameras=cameras) == []

    # 只有 1 路通道时绝不产生多通道停顿窗口
    assert _detect_pause_windows({'/cam/rgb': ts}, cameras=cameras) == []


def test_custom_max_pause_s_parameter_propagates_to_check_timestamp_and_root_cause():
    """max_pause_s 参数可由算法外层配置并透传至 Check_Timestamp / Root_Cause 与摘要文案。"""
    import numpy as np
    from edc.algorithms.data_quality.algorithms.Check_Timestamp.algorithm import (
        Algorithm as CTAlgo, alignment as ct_alignment)
    from edc.algorithms.data_quality.algorithms.Check_Timestamp.result import note as ct_note
    from edc.algorithms.data_quality.algorithms.Root_Cause.algorithm import Algorithm as RCAlgo
    from edc.algorithms.data_quality.algorithms.Root_Cause.result import note as rc_note

    assert 'max_pause_s' in CTAlgo.parameters
    assert 'max_pause_s' in RCAlgo.parameters

    # 4.2s 全机同步停录：默认 3.0s 判 DO_NOT_USE；放宽至 max_pause_s=5.0 后可判良性通过
    ts = timeline(rate_hz=30.0, samples=220, pause_index=60, pause_s=4.2)
    cam_names = {'/cam0/rgb', '/cam1/rgb'}
    all_names = ['/cam0/rgb', '/cam1/rgb', '/arm_l/joint', '/arm_r/joint', '/master_l/joint', '/master_r/joint']
    img = np.zeros((120, 160, 3), dtype=np.uint8)

    class _Raw:
        def __init__(self, mod):
            self.modality = mod
            self.time_source = 'acquisition'
            self.timestamps = ts
        def capability_summary(self):
            return 'timestamps'

    class _Chan:
        def __init__(self, name, mod):
            self.name = name
            self.modality = mod
            self.time_source = 'acquisition'
            self.clock = 'shared'
            self.timestamps = ts
            self.selection = {}
            self.time_evidence = {}

    class _Ep:
        format = 'mcap'
        metadata = {}
        channels = {n: _Chan(n, 'rgb' if n in cam_names else 'joint_space') for n in all_names}
        def raw(self, name):
            return _Raw('image' if name in cam_names else 'joint_state')
        def frames_at(self, name, indices):
            return {int(i): img for i in indices}

    ep = _Ep()
    ct_strict = ct_alignment(ep, CTAlgo().method(), max_pause_s=3.0)
    ct_relaxed = ct_alignment(ep, CTAlgo().method(), max_pause_s=5.0)
    assert ct_strict['verdict'] == 'DO_NOT_USE'
    assert '超 3 秒' in ct_note([ct_strict], [], {}, '')
    assert ct_relaxed['verdict'] == 'ACCEPTABLE'

    ct_2s = ct_alignment(ep, CTAlgo().method(), max_pause_s=2.0)
    assert ct_2s['verdict'] == 'DO_NOT_USE'
    assert '超 2 秒' in ct_note([ct_2s], [], {}, '')

    rc_strict = RCAlgo._root_cause(ep, RCAlgo().method(), shift={}, params={'max_pause_s': 3.0})
    rc_relaxed = RCAlgo._root_cause(ep, RCAlgo().method(), shift={}, params={'max_pause_s': 5.0})
    rc_2s = RCAlgo._root_cause(ep, RCAlgo().method(), shift={}, params={'max_pause_s': 2.0})
    assert rc_strict['verdict'] == 'DO_NOT_USE'
    assert rc_relaxed['verdict'] == 'ACCEPTABLE' and rc_relaxed['root_cause']['has_benign_pauses']
    assert rc_2s['verdict'] == 'DO_NOT_USE'
    assert '超 2 秒' in rc_note([rc_2s], [], {}, '')


def test_rosbag_reader_respects_pause_markers_hint_only(tmp_path, monkeypatch):
    """核心 reader 不写死任何私有话题；仅当 hints 声明 pause_markers 时才按声明解析。"""
    from types import SimpleNamespace
    from edc.data.readers import rosbag as rosbag_mod

    conn_cam = SimpleNamespace(topic='/cam/rgb', msgtype='sensor_msgs/msg/CompressedImage')
    conn_marker = SimpleNamespace(topic='/custom/stage_event', msgtype='std_msgs/msg/String')
    fake_rows = [
        (conn_cam, int(1.0e9), b'img0'),
        (conn_marker, int(1.0e9), b'seg_a|ok0'),
        (conn_cam, int(2.0e9), b'img1'),
        (conn_marker, int(5.0e9), b'seg_a|ok1'),
        (conn_marker, int(6.5e9), b'seg_b|ok0'),
        (conn_marker, int(10.0e9), b'seg_b|ok1'),
    ]

    class _FakeAnyReader:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def messages(self):
            return iter(fake_rows)
        def deserialize(self, raw, msgtype):
            if msgtype == 'std_msgs/msg/String':
                return SimpleNamespace(data=raw.decode())
            return SimpleNamespace(header=SimpleNamespace(stamp=SimpleNamespace(sec=1, nanosec=0), seq=0))

    monkeypatch.setattr(rosbag_mod, '_reader', lambda path: _FakeAnyReader())
    bag_dir = tmp_path / 'sample_ros2_bag'
    bag_dir.mkdir()

    # 未声明 hints → 不产生 declared_pause_windows（核心 reader 零私有特例）
    info_plain = rosbag_mod.RosBagReader().open(str(bag_dir))
    assert 'declared_pause_windows' not in info_plain.extra

    # 声明自定义 pause_markers → 精确解析为 declared_pause_windows
    hints = {'pause_markers': {'source': '/custom/stage_event', 'field': 'data', 'format': 'suffix_01', 'separator': '|', 'ignore': ['drop']}}
    info_marked = rosbag_mod.RosBagReader(hints=hints).open(str(bag_dir))
    windows = info_marked.extra.get('declared_pause_windows')
    assert windows is not None and len(windows) == 1
    assert windows[0]['start_time'] == 5.0 and windows[0]['end_time'] == 6.5
    assert windows[0]['from_label'] == 'seg_a' and windows[0]['to_label'] == 'seg_b'


def test_robot_card_and_dataset_metadata_validate_pause_markers():
    """robot yaml 的 data.pause_markers 与 dataset.yaml 的 declared_pause_windows 均有严格校验。"""
    from pathlib import Path
    from edc.data.channel_registry import read_unique_yaml
    from edc.data.ir.task_metadata import validate_episode_metadata
    from edc.robots.card import CardError, card_digest, compile_card, normalize_pause_markers

    norm = normalize_pause_markers({'source': '/events/stage', 'format': 'suffix_01', 'separator': '|', 'ignore': ['idle']})
    assert norm == {'source': '/events/stage', 'field': 'data', 'format': 'suffix_01', 'ignore': ['idle'], 'separator': '|'}

    with pytest.raises(CardError):
        normalize_pause_markers({'source': '/events/stage', 'format': 'unknown_fmt'})
    with pytest.raises(CardError):
        normalize_pause_markers({'format': 'suffix_01'})

    # x1pro_mcap.yaml 签名有效且包含 pause_markers 声明
    x1_path = Path(__file__).resolve().parents[2] / 'configs' / 'robots' / 'x1pro_mcap.yaml'
    card = read_unique_yaml(x1_path.read_text(encoding='utf-8'))
    assert card['robot']['signature'] == card_digest(card)
    profile, _, _ = compile_card(card, x1_path.parent)
    assert profile['pause_markers']['source'] == '/distribute_data'

    # dataset.yaml 直接声明 declared_pause_windows（非 ROS 通用路径）
    validate_episode_metadata({'declared_pause_windows': [{'start_time': 1.0, 'end_time': 2.5}]}, {})
    with pytest.raises(ValueError):
        validate_episode_metadata({'declared_pause_windows': [{'start_time': 3.0, 'end_time': 2.0}]}, {})
