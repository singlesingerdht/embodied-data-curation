"""Numeric_Check 全臂长时静止子检查 + Check_Timestamp 跳帧双保险单元测试。"""
from types import SimpleNamespace

import numpy as np
import pytest

from edc.algorithms.data_quality.algorithms.Check_Timestamp import method as ts_method
from edc.algorithms.data_quality.algorithms.Check_Timestamp import result as ts_result
from edc.algorithms.data_quality.algorithms.Numeric_Check.algorithm import Algorithm as NumericAlgorithm
from edc.algorithms.data_quality.algorithms.Numeric_Check.idle import assess_whole_arm_idle
from edc.algorithms.data_quality.algorithms.Numeric_Check import result as num_result
from edc.algorithms.data_quality.shared.verdicts import emit
from edc.reporting.batch import _dq_cause


class _FakeChannel:
    def __init__(self, name, timestamps, arrays, *, modality='joint_space', robot_part='left_arm',
                 side='left', source_kind='feedback', unit='rad', time_source='acquisition'):
        self.name = name
        self.logical_name = name
        self.source = name
        self.modality = modality
        self.robot_part = robot_part
        self.side = side
        self.source_kind = source_kind
        self.unit = unit
        self.time_source = time_source
        self.timestamps = list(timestamps)
        self.count = len(self.timestamps)
        self.value_available = True
        self.selection = {}
        self.joint_names = None
        self._arrays = {k: np.asarray(v, dtype=float) for k, v in arrays.items()}
        self.fields = list(self._arrays.keys())

    def field_spec(self, field):
        return {
            'unit': self.unit,
            'source_unit': self.unit,
            'source_kind': self.source_kind,
            'calibration_status': 'calibrated',
        }


class _FakeEpisode:
    def __init__(self, channels, parts=None):
        self.channels = {ch.name: ch for ch in channels}
        self.recorded_channels = self.channels
        self.profile = {'parts': parts or {}}
        self.selector = {}
        self.format = 'mcap'
        self.metadata = {}

    def read_signal(self, channel_name, field):
        return self.channels[channel_name]._arrays[field]

    def inspect_recorded_signal(self, channel_name, field):
        return self.channels[channel_name]._arrays[field]

    def raw(self, channel_name):
        return SimpleNamespace(source=channel_name, modality=self.channels[channel_name].modality,
                               container_timestamps_ns=None)


def _dual_arm_episode(
    dur_s=12.0,
    hz=20.0,
    left_fn=None,
    right_fn=None,
    lgrip_fn=None,
    rgrip_fn=None,
    gap_window=None,
    base_ts=1765760000.0,
):
    t_rel = np.arange(0.0, dur_s + 1e-9, 1.0 / hz)
    if gap_window is not None:
        ga, gb = gap_window
        t_rel = t_rel[(t_rel <= ga) | (t_rel >= gb)]
    ts = base_ts + t_rel

    def default_motion(t):
        return np.column_stack([0.4 * np.sin(1.2 * t + k * 0.5) for k in range(6)])

    left = left_fn(t_rel) if left_fn is not None else default_motion(t_rel)
    right = right_fn(t_rel) if right_fn is not None else default_motion(t_rel + 1.0)
    lgrip = lgrip_fn(t_rel) if lgrip_fn is not None else np.zeros((len(t_rel), 1))
    rgrip = rgrip_fn(t_rel) if rgrip_fn is not None else np.zeros((len(t_rel), 1))

    parts = {
        'left_arm': {'type': 'arm', 'side': 'left'},
        'right_arm': {'type': 'arm', 'side': 'right'},
        'left_gripper': {'type': 'gripper', 'side': 'left'},
        'right_gripper': {'type': 'gripper', 'side': 'right'},
    }
    channels = [
        _FakeChannel('arms/left/joints', ts, {'position': left}, modality='joint_space', robot_part='left_arm', side='left'),
        _FakeChannel('arms/right/joints', ts, {'position': right}, modality='joint_space', robot_part='right_arm', side='right'),
        _FakeChannel('arms/left/gripper', ts, {'position': lgrip}, modality='gripper', robot_part='left_gripper', side='left', unit='1'),
        _FakeChannel('arms/right/gripper', ts, {'position': rgrip}, modality='gripper', robot_part='right_gripper', side='right', unit='1'),
    ]
    return _FakeEpisode(channels, parts=parts)


def _freeze_window(arr, t_rel, a, b, jitter=0.0, rng=None):
    out = arr.copy()
    mask = (t_rel >= a) & (t_rel <= b)
    idx = np.where(mask)[0]
    if len(idx):
        anchor = out[idx[0]].copy()
        out[mask] = anchor
        if jitter > 0:
            rng = rng or np.random.default_rng(42)
            out[mask] += rng.uniform(-jitter, jitter, size=out[mask].shape)
    return out


# 1. 双臂长时静止中途超限（带微抖动）
def test_whole_arm_idle_mid_violation_with_micro_jitter():
    rng = np.random.default_rng(7)

    def arm_motion(t):
        base = np.column_stack([0.5 * np.sin(1.3 * t + k * 0.4) for k in range(6)])
        return _freeze_window(base, t, 4.0, 7.6, jitter=0.006, rng=rng)

    ep = _dual_arm_episode(dur_s=12.0, left_fn=arm_motion, right_fn=arm_motion)
    rep = assess_whole_arm_idle(ep)
    assert rep is not None
    assert rep['verdict'] == 'DO_NOT_USE'
    assert rep['passed'] is False
    assert rep['whole_arm_idle']['longest_mid_idle_s'] >= 3.4
    assert num_result.target(rep, {}) == '双臂长时静止'
    msg = num_result.explain(rep, {})
    assert '全臂长时静止' in msg and '任务中途' in msg and '超过 3.35 秒上限' in msg


# 1b. 默认阈值边界验证（max_idle_s = 3.35s）：3.3s 放行，3.4s 排除
def test_whole_arm_idle_threshold_boundary_3_3s_pass_3_4s_fail():
    def freeze_exact(duration_s):
        def fn(t):
            # 高频大幅运动确保非静止帧不会落入静止窗口的 0.02 rad 容差内
            base = np.column_stack([2.0 * np.sin(5.0 * t + k * 0.5) for k in range(6)])
            return _freeze_window(base, t, 3.0 - 1e-9, 3.0 + duration_s + 1e-9, jitter=0.0)
        return fn

    ep_pass = _dual_arm_episode(dur_s=12.0, left_fn=freeze_exact(3.3), right_fn=freeze_exact(3.3))
    rep_pass = assess_whole_arm_idle(ep_pass)
    assert rep_pass is not None
    assert rep_pass['whole_arm_idle']['thresholds']['max_idle_s'] == 3.35
    assert rep_pass['whole_arm_idle']['longest_mid_idle_s'] == pytest.approx(3.3, abs=0.01)
    assert rep_pass['verdict'] == 'ACCEPTABLE'
    assert rep_pass['passed'] is True
    assert not rep_pass['whole_arm_idle']['violations']

    ep_fail = _dual_arm_episode(dur_s=12.0, left_fn=freeze_exact(3.4), right_fn=freeze_exact(3.4))
    rep_fail = assess_whole_arm_idle(ep_fail)
    assert rep_fail is not None
    assert rep_fail['whole_arm_idle']['longest_mid_idle_s'] == pytest.approx(3.4, abs=0.01)
    assert rep_fail['verdict'] == 'DO_NOT_USE'
    assert rep_fail['passed'] is False
    assert len(rep_fail['whole_arm_idle']['violations']) == 1
    assert '超过 3.35 秒上限' in num_result.explain(rep_fail, {})


# 2. 单臂等待不误杀
def test_whole_arm_idle_single_arm_wait_passes():
    def left_still(t):
        return np.zeros((len(t), 6))

    ep = _dual_arm_episode(dur_s=12.0, left_fn=left_still)
    rep = assess_whole_arm_idle(ep)
    assert rep is not None
    assert rep['verdict'] == 'ACCEPTABLE'
    assert rep['passed'] is True
    assert not rep['whole_arm_idle']['violations']


# 3. 原地转腕 / 夹爪开合不误杀
def test_whole_arm_idle_wrist_rotation_or_gripper_motion_passes():
    # 只转第 6 关节（腕部旋转 > 0.02 rad）
    def wrist_only(t):
        arr = np.zeros((len(t), 6))
        arr[:, 5] = 0.25 * np.sin(0.8 * t)
        return arr

    ep_wrist = _dual_arm_episode(dur_s=10.0, left_fn=wrist_only, right_fn=lambda t: np.zeros((len(t), 6)))
    rep_w = assess_whole_arm_idle(ep_wrist)
    assert rep_w['verdict'] == 'ACCEPTABLE'

    # 双臂完全不动，但左夹爪在持续开合（行程 > 3%）
    def grip_move(t):
        return (0.5 + 0.5 * np.sin(0.9 * t))[:, None]

    ep_grip = _dual_arm_episode(
        dur_s=10.0,
        left_fn=lambda t: np.zeros((len(t), 6)),
        right_fn=lambda t: np.zeros((len(t), 6)),
        lgrip_fn=grip_move,
    )
    rep_g = assess_whole_arm_idle(ep_grip)
    assert rep_g['verdict'] == 'ACCEPTABLE'

    # 模拟 SIEpisode：夹爪 read_signal 抛 UnitInputError 时回退 inspect_recorded_signal
    orig_read = ep_grip.read_signal

    def read_with_gripper_unit_err(ch_name, field):
        if 'gripper' in ch_name:
            raise ValueError('unknown gripper unit')
        return orig_read(ch_name, field)

    ep_grip.read_signal = read_with_gripper_unit_err
    rep_g2 = assess_whole_arm_idle(ep_grip)
    assert rep_g2['verdict'] == 'ACCEPTABLE'
    assert any('gripper' in c for c in rep_g2['whole_arm_idle']['checked_channels'])


# 4. 慢速精细操作不误杀（3.5s 内平稳移动 0.08 rad，全段极差 > 0.02）
def test_whole_arm_idle_slow_creeping_motion_passes():
    def slow_creep(t):
        arr = np.zeros((len(t), 6))
        # 每秒平滑移动 0.025 rad -> 3.5 秒移动 0.0875 rad > 0.02
        arr[:, 0] = 0.025 * t
        return arr

    ep = _dual_arm_episode(dur_s=10.0, left_fn=slow_creep, right_fn=lambda t: np.zeros((len(t), 6)))
    rep = assess_whole_arm_idle(ep)
    assert rep['verdict'] == 'ACCEPTABLE'
    assert rep['whole_arm_idle']['longest_mid_idle_s'] < 3.0


# 5. 首尾放宽规则：4.2s 通过，5.6s 判排除
def test_whole_arm_idle_edge_relaxation_4_2s_pass_5_6s_fail():
    def edge_pause(pause_s):
        def fn(t):
            base = np.column_stack([0.5 * np.sin(1.5 * t + k * 0.3) for k in range(6)])
            return _freeze_window(base, t, 0.0, pause_s, jitter=0.002)
        return fn

    ep_ok = _dual_arm_episode(dur_s=12.0, left_fn=edge_pause(4.2), right_fn=edge_pause(4.2))
    rep_ok = assess_whole_arm_idle(ep_ok)
    assert rep_ok['verdict'] == 'ACCEPTABLE'

    ep_bad = _dual_arm_episode(dur_s=14.0, left_fn=edge_pause(5.6), right_fn=edge_pause(5.6))
    rep_bad = assess_whole_arm_idle(ep_bad)
    assert rep_bad['verdict'] == 'DO_NOT_USE'
    assert rep_bad['whole_arm_idle']['violations'][0]['position'] == 'start'
    assert '超过 5 秒上限' in num_result.explain(rep_bad, {})


# 6. 跨越短切换停录空档串联并扣除空档时长（切前 2.0s + 0.5s 空档 + 切后 1.5s -> 有效 3.5s > 3.35s，不切碎漏检）
def test_whole_arm_idle_merges_across_short_pause_gap():
    def pause_around_gap(t):
        base = np.column_stack([0.5 * np.sin(1.4 * t + k * 0.2) for k in range(6)])
        return _freeze_window(base, t, 3.0, 7.0, jitter=0.003)

    ep = _dual_arm_episode(
        dur_s=12.0,
        left_fn=pause_around_gap,
        right_fn=pause_around_gap,
        gap_window=(5.0, 5.5),
    )
    rep = assess_whole_arm_idle(ep)
    assert rep['verdict'] == 'DO_NOT_USE'
    info = rep['whole_arm_idle']
    assert info['longest_mid_idle_s'] == pytest.approx(3.5, abs=0.15)
    v = info['violations'][0]
    assert v['wall_duration_s'] >= 3.8
    assert v['pause_gap_s'] == pytest.approx(0.5, abs=0.05)
    assert v['duration_s'] == pytest.approx(v['wall_duration_s'] - v['pause_gap_s'], abs=0.01)


# 6b. 录制暂停空档扣除：3.5s 静止含 0.7s 空档 -> 有效 2.8s（PASS，不误杀）；4.1s 含 0.6s 空档 -> 有效 3.5s（DO_NOT_USE）
def test_whole_arm_idle_deducts_recording_pause_gap_pass_and_fail():
    # Case 1: 3.5s wall idle (3.0 -> 6.5) with 0.7s pause gap (4.4 -> 5.1) => effective 2.8s < 3.35s -> PASS
    def freeze_3_5s(t):
        base = np.column_stack([0.5 * np.sin(1.4 * t + k * 0.2) for k in range(6)])
        return _freeze_window(base, t, 3.0 - 1e-9, 6.5 + 1e-9, jitter=0.002)

    ep_pass = _dual_arm_episode(
        dur_s=12.0,
        left_fn=freeze_3_5s,
        right_fn=freeze_3_5s,
        gap_window=(4.4 + 1e-9, 5.1 - 1e-9),
    )
    rep_pass = assess_whole_arm_idle(ep_pass)
    assert rep_pass is not None
    assert rep_pass['verdict'] == 'ACCEPTABLE'
    assert rep_pass['passed'] is True
    assert not rep_pass['whole_arm_idle']['violations']
    assert rep_pass['whole_arm_idle']['longest_mid_idle_s'] == pytest.approx(2.8, abs=0.05)
    seg_pass = max(rep_pass['whole_arm_idle']['segments'], key=lambda s: s['duration_s'])
    assert seg_pass['wall_duration_s'] == pytest.approx(3.5, abs=0.05)
    assert seg_pass['pause_gap_s'] == pytest.approx(0.7, abs=0.02)
    assert seg_pass['duration_s'] == pytest.approx(2.8, abs=0.05)

    # Case 2: 4.1s wall idle (3.0 -> 7.1) with 0.6s pause gap (4.6 -> 5.2) => effective 3.5s > 3.35s -> DO_NOT_USE
    def freeze_4_1s(t):
        base = np.column_stack([0.5 * np.sin(1.4 * t + k * 0.2) for k in range(6)])
        return _freeze_window(base, t, 3.0 - 1e-9, 7.1 + 1e-9, jitter=0.002)

    ep_fail = _dual_arm_episode(
        dur_s=12.0,
        left_fn=freeze_4_1s,
        right_fn=freeze_4_1s,
        gap_window=(4.6 + 1e-9, 5.2 - 1e-9),
    )
    rep_fail = assess_whole_arm_idle(ep_fail)
    assert rep_fail is not None
    assert rep_fail['verdict'] == 'DO_NOT_USE'
    assert rep_fail['passed'] is False
    assert rep_fail['whole_arm_idle']['longest_mid_idle_s'] == pytest.approx(3.5, abs=0.05)
    v = rep_fail['whole_arm_idle']['violations'][0]
    assert v['wall_duration_s'] == pytest.approx(4.1, abs=0.05)
    assert v['pause_gap_s'] == pytest.approx(0.6, abs=0.02)
    assert v['duration_s'] == pytest.approx(3.5, abs=0.05)
    msg_fail = num_result.explain(rep_fail, {})
    assert '已扣除 0.6 秒停录空档' in msg_fail
    assert '连续静止 3.5 秒' in msg_fail
    assert '超过 3.35 秒上限' in msg_fail


# 6c. 夹爪通道筛选：排除主臂 /master_*_gripper（即使 source_kind=unknown）和已被派生视图覆盖的原始 topic
def test_whole_arm_idle_filters_master_and_covered_raw_grippers():
    hz = 20.0
    t_rel = np.arange(0.0, 12.0 + 1e-9, 1.0 / hz)
    ts = 1765760000.0 + t_rel

    def arm_motion(t):
        base = np.column_stack([0.5 * np.sin(1.3 * t + k * 0.4) for k in range(6)])
        return _freeze_window(base, t, 4.0, 7.6, jitter=0.002)

    still_grip = np.zeros((len(t_rel), 1))
    # 主臂夹爪在从臂静止期间剧烈动作：若误混入会掩盖从臂真静止
    moving_master_grip = (0.5 + 0.5 * np.sin(1.8 * t_rel))[:, None]

    parts = {
        'left': {'type': 'arm', 'side': 'left', 'dof': 6},
        'right': {'type': 'arm', 'side': 'right', 'dof': 6},
    }

    ch_l_arm = _FakeChannel('joint/arm/left/feedback', ts, {'position': arm_motion(t_rel)},
                            modality='joint_space', robot_part='left', side='left', source_kind='feedback')
    ch_r_arm = _FakeChannel('joint/arm/right/feedback', ts, {'position': arm_motion(t_rel)},
                            modality='joint_space', robot_part='right', side='right', source_kind='feedback')

    # 原始从臂夹爪（将被派生视图 gripper/left, gripper/right 覆盖）
    ch_raw_lg = _FakeChannel('/left_gripper/joint_states', ts, {'position': still_grip},
                             modality='other', robot_part='left', side='unknown', source_kind='unknown', unit='unknown')
    ch_raw_rg = _FakeChannel('/right_gripper/joint_states', ts, {'position': still_grip},
                             modality='other', robot_part='right', side='unknown', source_kind='unknown', unit='unknown')

    # 原始主臂夹爪（source_kind=unknown，且模拟未覆盖和已覆盖两种情况）
    ch_master_lg = _FakeChannel('/master_left_gripper/joint_states', ts, {'position': moving_master_grip},
                                modality='other', robot_part='left', side='unknown', source_kind='unknown', unit='unknown')
    ch_master_rg = _FakeChannel('/master_right_gripper/joint_states', ts, {'position': moving_master_grip},
                                modality='other', robot_part='right', side='unknown', source_kind='unknown', unit='unknown')

    # 派生从臂夹爪视图
    ch_lg = _FakeChannel('gripper/left', ts, {'value': still_grip},
                         modality='other', robot_part='left', side='left', source_kind='feedback', unit='unknown')
    ch_lg.selection = {'channel': '/left_gripper/joint_states', 'field': 'position'}
    ch_rg = _FakeChannel('gripper/right', ts, {'value': still_grip},
                         modality='other', robot_part='right', side='right', source_kind='feedback', unit='unknown')
    ch_rg.selection = {'channel': '/right_gripper/joint_states', 'field': 'position'}

    # 派生主臂夹爪指令视图
    ch_cmd_lg = _FakeChannel('gripper_command/left', ts, {'value': moving_master_grip},
                             modality='other', robot_part='left', side='left', source_kind='command', unit='unknown')
    ch_cmd_lg.selection = {'channel': '/master_left_gripper/joint_states', 'field': 'position'}

    ep = _FakeEpisode(
        [ch_l_arm, ch_r_arm, ch_raw_lg, ch_raw_rg, ch_master_lg, ch_master_rg, ch_lg, ch_rg, ch_cmd_lg],
        parts=parts,
    )
    rep = assess_whole_arm_idle(ep)
    assert rep is not None
    assert rep['whole_arm_idle']['checked_channels'] == [
        'joint/arm/left/feedback',
        'joint/arm/right/feedback',
        'gripper/left',
        'gripper/right',
    ]
    # 即使主臂夹爪在动，从臂全臂静止 3.6s 仍应稳定检出 DO_NOT_USE
    assert rep['verdict'] == 'DO_NOT_USE'
    assert rep['whole_arm_idle']['longest_mid_idle_s'] >= 3.4


# 7. 参数可配、开关关闭及无手臂声明兼容
def test_whole_arm_idle_config_override_disable_and_no_arms():
    def arm_motion(t):
        base = np.column_stack([0.5 * np.sin(1.3 * t + k * 0.4) for k in range(6)])
        return _freeze_window(base, t, 4.0, 7.6, jitter=0.004)

    ep = _dual_arm_episode(dur_s=12.0, left_fn=arm_motion, right_fn=arm_motion)
    assert assess_whole_arm_idle(ep, {'enabled': False}) is None
    rep_relaxed = assess_whole_arm_idle(ep, {'max_idle_s': 5.0})
    assert rep_relaxed['verdict'] == 'ACCEPTABLE'

    # 无手臂声明的合成单通道数据不追加报告
    ch = _FakeChannel('sensor/x', np.linspace(0, 10, 100), {'position': np.zeros((100, 3))},
                      modality='joint_space', robot_part='other', side=None)
    ep_plain = _FakeEpisode([ch], parts={})
    assert assess_whole_arm_idle(ep_plain) is None


# 8. Check_Timestamp 跳帧双保险（末端位移 OR 图像变化 + 多相机去重）
def test_timestamp_dual_mode_jump_pose_image_and_dedup():
    base = 1765760000.0
    # 30Hz 双相机，在 5.0s -> 5.8s 处同步出现 800ms 空档
    t1 = np.concatenate([np.arange(0.0, 5.0, 1 / 30), np.arange(5.8, 10.0, 1 / 30)]) + base
    ts_map = {'cam_head': t1.tolist(), 'cam_left': t1.tolist()}
    cameras = {'cam_head', 'cam_left'}

    def make_pose(delta_m):
        pts = np.concatenate([np.arange(0.0, 5.0, 0.01), np.arange(5.8, 10.0, 0.01)]) + base
        pos = np.zeros((len(pts), 3))
        pos[pts >= base + 5.79, 0] = delta_m
        return {'arms/left/pose': {'side': 'left', 'timestamps': pts.tolist(), 'positions_m': pos}}

    # 8a: 末端位移 3.6cm，图像无变化 -> 命中 pose jump，且双相机去重只报 1 条
    img_still = np.full((120, 160, 3), 100, dtype=np.uint8)
    frames_still = lambda cam, idxs: {idx: img_still for idx in idxs}
    res_pose = ts_method.assess(ts_map, cameras, frames_at=frames_still, pose_streams=make_pose(0.036))
    assert res_pose['verdict'] == 'DO_NOT_USE'
    jumps = res_pose['pause_boundary_jumps']['jumps']
    assert len(jumps) == 1
    assert jumps[0]['kind'] == 'pose'
    assert jumps[0]['delta_cm'] == pytest.approx(3.6, abs=0.1)
    assert '末端位移 3.6 厘米' in ts_result.explain(res_pose, {})

    # 8b: 末端位移 0.5cm（原地转腕），图像像素差 100% -> 命中 image jump
    img_a = np.full((120, 160, 3), 40, dtype=np.uint8)
    img_b = np.full((120, 160, 3), 220, dtype=np.uint8)
    frames_jump = lambda cam, idxs: {idx: (img_a if idx == min(idxs) else img_b) for idx in idxs}
    res_img = ts_method.assess(ts_map, cameras, frames_at=frames_jump, pose_streams=make_pose(0.005))
    assert res_img['verdict'] == 'DO_NOT_USE'
    assert all(j['kind'] == 'image' for j in res_img['pause_boundary_jumps']['jumps'])
    assert '画面显著变化' in ts_result.explain(res_img, {})

    # 8c: 末端位移 1.2cm 且图像无变化 -> 通过
    res_ok = ts_method.assess(ts_map, cameras, frames_at=frames_still, pose_streams=make_pose(0.012))
    assert res_ok['verdict'] == 'ACCEPTABLE'
    assert not res_ok['pause_boundary_jumps']['jumps']


# 9. Numeric_Check 报告归类到 batch.py 的“长时静止”
def test_numeric_check_whole_arm_idle_batch_category_and_completeness():
    def arm_motion(t):
        base = np.column_stack([0.5 * np.sin(1.3 * t + k * 0.4) for k in range(6)])
        return _freeze_window(base, t, 4.0, 7.6, jitter=0.005)

    ep = _dual_arm_episode(dur_s=12.0, left_fn=arm_motion, right_fn=arm_motion)
    rep = assess_whole_arm_idle(ep)
    raw = [rep]
    emit('Numeric_Check', raw, {})
    wrapped = raw[0]['edc_item']
    result_dict = {
        'algorithm': 'Numeric_Check',
        'level': 'EXCLUDE',
        'note': '',
        'items': [{
            'target': wrapped['target'],
            'status': wrapped['status'],
            'verdict': wrapped['verdict'],
            'reason': wrapped['reason'],
        }],
    }
    rank, short_text, category = _dq_cause('Numeric_Check', result_dict, {'Numeric_Check': '数值检查'})
    assert category == '长时静止'
    assert '【长时静止】' in short_text and '双臂与夹爪' in short_text and '第 4.0–7.5 秒' in short_text

    # PASS 时通过 completeness 检查（不会误降级为 REVIEW）
    ep_ok = _dual_arm_episode(dur_s=12.0)
    rep_ok = assess_whole_arm_idle(ep_ok)
    raw_ok = [rep_ok]
    emit('Numeric_Check', raw_ok, {})
    assert raw_ok[0]['edc_item']['verdict'] == 'PASS'


# 10. cached_values 缓存复用：命中缓存时不再二次调用 ep.read_signal / inspect_recorded_signal
def test_whole_arm_idle_reuses_cached_values_without_rereading():
    ep = _dual_arm_episode(dur_s=10.0)
    cached = {
        (ch.name, 'position'): ch._arrays['position']
        for ch in ep.channels.values()
    }
    calls = []

    def fail_read(ch_name, field):
        calls.append((ch_name, field))
        raise AssertionError(f'should not re-read {ch_name}.{field}')

    ep.read_signal = fail_read
    ep.inspect_recorded_signal = fail_read

    rep = assess_whole_arm_idle(ep, cached_values=cached)
    assert rep is not None
    assert rep['verdict'] == 'ACCEPTABLE'
    assert calls == []
    assert len(rep['whole_arm_idle']['checked_channels']) == 4

