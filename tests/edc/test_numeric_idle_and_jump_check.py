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
    assert '全臂长时静止' in msg and '任务中途' in msg and '超过 3 秒上限' in msg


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


# 6. 跨越短切换停录空档串联（切前 2.0s + 0.5s 空档 + 切后 1.2s = 3.7s）
def test_whole_arm_idle_merges_across_short_pause_gap():
    def pause_around_gap(t):
        base = np.column_stack([0.5 * np.sin(1.4 * t + k * 0.2) for k in range(6)])
        return _freeze_window(base, t, 3.0, 6.7, jitter=0.003)

    ep = _dual_arm_episode(
        dur_s=12.0,
        left_fn=pause_around_gap,
        right_fn=pause_around_gap,
        gap_window=(5.0, 5.5),
    )
    rep = assess_whole_arm_idle(ep)
    assert rep['verdict'] == 'DO_NOT_USE'
    assert rep['whole_arm_idle']['longest_mid_idle_s'] >= 3.5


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
    assert '双臂长时静止' in short_text and '最长' in short_text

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

