"""回归测试：Structure_Check 缺失相机/内参提示、Root_Cause 周期性丢帧明细、以及面向质检员的 HTML Summary 报告。"""
import re

from edc.algorithms.base import AlgorithmResult, Item, decide
from edc.algorithms.data_quality.algorithms.Root_Cause.method import assess as root_assess
from edc.algorithms.data_quality.algorithms.Structure_Check.algorithm import yaml_camera_pairs
from edc.algorithms.data_quality.algorithms.Structure_Check.method import assess as structure_assess
from edc.algorithms.data_quality.shared.verdicts import emit
from edc.data.ir.metadata import TopicInfo
from edc.reporting.batch import page


def _x1pro_profile():
    channels = {
        '/cam_h/color/image_raw/compressed': {'sensor_id': 'head', 'modality': 'rgb'},
        '/camera_chest_front/color/image_raw/compressed': {'sensor_id': 'chest', 'modality': 'rgb'},
        '/cam_l/color/image_raw/compressed': {'sensor_id': 'left_wrist', 'modality': 'rgb'},
        '/cam_r/color/image_raw/compressed': {'sensor_id': 'right_wrist', 'modality': 'rgb'},
        '/cam_h/depth/image_raw/compressedDepth': {'modality': 'depth'},
    }
    requirements = {'head': ['rgb'], 'chest': ['rgb'], 'left_wrist': ['rgb'], 'right_wrist': ['rgb']}
    labels = {
        '/cam_h/color/image_raw/compressed': '头部相机',
        '/camera_chest_front/color/image_raw/compressed': '胸前相机',
        '/cam_l/color/image_raw/compressed': '左手腕相机',
        '/cam_r/color/image_raw/compressed': '右手腕相机',
        'rgb/chest': '胸前相机',
        'rgb/head': '头部相机',
    }
    return {'channels': channels, 'camera_requirements': requirements, 'camera_info': {}, 'declared_only': True}, labels


def test_structure_check_missing_camera_names_sensor_and_hides_nonfatal_pairing_under_exclude(tmp_path):
    source = tmp_path / 'sample.mcap'
    source.touch()
    profile, labels = _x1pro_profile()
    # 缺少 chest 胸前相机，且全部 5 路相机均未写 camera_info（内参）
    topics = {
        n: TopicInfo(n, count=10, modality=c['modality'])
        for n, c in profile['channels'].items()
        if c.get('sensor_id') != 'chest'
    }
    raw = structure_assess(
        str(source),
        topics,
        camera_requirements=profile['camera_requirements'],
        channel_config=profile['channels'],
    )
    raw['structure']['camera_pairs'] = yaml_camera_pairs(profile, topics)
    emitted = emit('Structure_Check', raw, labels)

    item = emitted['edc_item']
    note = emitted['edc_note']

    assert item['verdict'] == 'EXCLUDE'
    # 明确点出缺失相机的原始 topic 与 sensor_id，绝不再出现截断 JSON
    assert '/camera_chest_front/color/image_raw/compressed（chest）' in item['reason']
    assert '[{"sensor_id"' not in item['reason']
    assert '非致命，仅扣分' in item['reason']
    # 单元格（排除标签下方）只显示致命原因，不显示非致命的“相机配对：5 路相机没写 info”
    assert '缺/camera_chest_front/color/image_raw/compressed（chest）' in note
    assert '没写 info' not in note
    assert '相机配对' not in note

    # 渲染到 HTML 时，表格里排除标签旁显示缺失相机原始 topic，Summary 也点出缺失相机
    algo_res = AlgorithmResult('Structure_Check', [Item(**item)], note)
    html = page(
        [{'name': 'ep_missing_chest', 'source': str(source), 'seconds': 1.0,
          'decision': decide([algo_res]), 'algos': {'Structure_Check': algo_res.to_dict()}}],
        {'robot': 'x1pro', 'inputs': str(tmp_path), 'finished': '2026-12-08 12:00',
         'seconds': 1.0, 'jobs': 1, 'profile': 'x1pro.yaml'},
        algorithm_ids=['Structure_Check'],
        title='质检报告',
    )
    assert '<script>' not in html
    assert '这条数据建议排除' in html
    assert '缺/camera_chest_front/color/image_raw/compressed' in html
    assert '[{"sensor_id"' not in html
    # 排除单元格中不会出现“相机配对：5 路相机没写 info”
    td_match = re.search(r'<td title="[^"]*"><span class="chip bad"[^>]*>排除</span><small>(.*?)</small></td>', html)
    assert td_match is not None
    assert '缺/camera_chest_front/color/image_raw/compressed（chest）' in td_match.group(1)
    assert '没写 info' not in td_match.group(1)


def test_structure_check_keeps_camera_pairing_note_when_not_excluded(tmp_path):
    source = tmp_path / 'ok.mcap'
    source.touch()
    profile, labels = _x1pro_profile()
    topics = {n: TopicInfo(n, count=10, modality=c['modality']) for n, c in profile['channels'].items()}
    raw = structure_assess(
        str(source),
        topics,
        camera_requirements=profile['camera_requirements'],
        channel_config=profile['channels'],
    )
    raw['structure']['camera_pairs'] = yaml_camera_pairs(profile, topics)
    emitted = emit('Structure_Check', raw, labels)

    assert emitted['edc_item']['verdict'] == 'PASS'
    assert '相机配对：5 路相机没写 info（内参），扣分' == emitted['edc_note']


def _periodic_timeline(step_s=0.033, gap_s=0.2, every=4, repeats=12):
    ts = [0.0]
    for _ in range(repeats):
        for _ in range(every - 1):
            ts.append(ts[-1] + step_s)
        ts.append(ts[-1] + gap_s)
    return ts


def test_root_cause_periodic_drop_lists_channel_counts_and_intervals():
    # 构造 3 路不同严重度的周期性丢帧通道 + 1 路正常通道
    ts_map = {
        '/cam_l/rgb': _periodic_timeline(step_s=0.033, gap_s=0.25, every=4, repeats=14),
        '/cam_h/rgb': _periodic_timeline(step_s=0.033, gap_s=0.18, every=5, repeats=11),
        '/cam_r/rgb': _periodic_timeline(step_s=0.050, gap_s=0.22, every=4, repeats=10),
        '/arm/joints': [i * 0.01 for i in range(600)],
    }
    labels = {
        '/cam_l/rgb': '左手腕相机',
        '/cam_h/rgb': '头部相机',
        '/cam_r/rgb': '右手腕相机',
    }
    raw = root_assess(ts_map)
    periodic_sub = next(s for s in raw['sub_indicators'] if s['name'] == '周期性丢帧')
    assert periodic_sub['score'] == 0.0
    # method.py 原始 raw_value 点名全部异常通道及未解释次数、中位间隔、最大间隔
    for ch in ('/cam_l/rgb', '/cam_h/rgb', '/cam_r/rgb'):
        assert ch in periodic_sub['raw_value']
    assert '未解释14/14次' in periodic_sub['raw_value']
    assert '中位间隔33.0ms' in periodic_sub['raw_value']
    assert '最大间隔250.0ms' in periodic_sub['raw_value']

    emitted = emit('Root_Cause', raw, labels)
    reason = emitted['edc_item']['reason']
    note = emitted['edc_note']

    assert emitted['edc_item']['verdict'] == 'EXCLUDE'
    # result.py explain() 保留原始 topic 名、未解释次数、中位间隔、最大间隔
    assert '/cam_l/rgb：未解释 14/14 次' in reason
    assert '/cam_h/rgb：未解释 11/11 次' in reason
    assert '/cam_r/rgb：未解释 10/10 次' in reason
    assert '中位间隔 33.0 ms' in reason
    assert '最大间隔 250.0 ms' in reason
    assert '左手腕相机' not in reason
    # 3 路异常时，单元格 note 精简点名最严重的 2 路原始 topic + “等 3 路”
    assert note == '周期性丢帧：/cam_l/rgb、/cam_h/rgb等 3 路'


def test_root_cause_periodic_drop_single_channel_note():
    ts_map = {
        '/cam_l/rgb': _periodic_timeline(step_s=0.033, gap_s=0.24, every=4, repeats=12),
        '/arm/joints': [i * 0.01 for i in range(500)],
    }
    emitted = emit('Root_Cause', root_assess(ts_map), {'/cam_l/rgb': '左手腕相机'})
    assert emitted['edc_note'] == '周期性丢帧：/cam_l/rgb（未解释 12 次，最大 240 ms）'


def test_batch_html_report_has_inspector_summary_brief_list_and_collapsed_tech_panels():
    ep_ok = AlgorithmResult('Structure_Check', [Item('本条', verdict='PASS')], '')
    ep_missing = AlgorithmResult(
        'Structure_Check',
        [Item('本条', verdict='EXCLUDE', reason='缺少必需相机：胸前相机（chest）')],
        '缺胸前相机（chest）',
    )
    ep_periodic = AlgorithmResult(
        'Root_Cause',
        [Item('本条', verdict='EXCLUDE',
              reason='周期性丢帧（共 1 路）：左手腕相机（/cam_l/rgb）：未解释 12/12 次，中位间隔 33.0 ms，最大间隔 240.0 ms')],
        '周期性丢帧：左手腕相机（未解释 12 次，最大 240 ms）',
    )
    ep_review = AlgorithmResult(
        'Action_Smoothness',
        [Item('左臂', verdict='REVIEW', reason='停住时抖动加速度 0.85 米/秒²（复核线 0.5）')],
        '左臂复核',
    )

    bags = [
        {'name': 'ep_01_ok', 'source': '/data/ep_01', 'seconds': 2.0, 'decision': 'keep',
         'algos': {'Structure_Check': ep_ok.to_dict()}},
        {'name': 'ep_02_miss1', 'source': '/data/ep_02', 'seconds': 2.0, 'decision': 'exclude',
         'algos': {'Structure_Check': ep_missing.to_dict()}},
        {'name': 'ep_03_miss2', 'source': '/data/ep_03', 'seconds': 2.0, 'decision': 'exclude',
         'algos': {'Structure_Check': ep_missing.to_dict()}},
        {'name': 'ep_04_periodic', 'source': '/data/ep_04', 'seconds': 2.0, 'decision': 'exclude',
         'algos': {'Root_Cause': ep_periodic.to_dict()}},
        {'name': 'ep_05_review', 'source': '/data/ep_05', 'seconds': 2.0, 'decision': 'review',
         'algos': {'Action_Smoothness': ep_review.to_dict()}},
    ]
    html = page(
        bags,
        {'robot': 'x1pro', 'inputs': '/data', 'finished': '2026-12-08 12:00',
         'seconds': 10.0, 'jobs': 2, 'profile': 'x1pro.yaml'},
        algorithm_ids=['Structure_Check', 'Root_Cause', 'Action_Smoothness'],
        title='批量质检报告',
    )

    assert '<script>' not in html
    # 顶部极简 Summary：总数、白话分布、高频问题归类
    assert '共 5 条数据：可直接用 1 条，需人工复核 1 条，建议排除 3 条。' in html
    assert '主要问题：' in html
    assert '缺胸前相机（chest） <b>2 条</b>' in html
    assert '周期性丢帧 <b>1 条</b>' in html
    # 主视图精简逐条结论清单
    assert '<h2>逐条结论清单' in html
    assert '各项检查通过，可直接使用' in html
    assert '周期性丢帧：左手腕相机（未解释 12 次，最大 240 ms）' in html
    # 技术明细默认折叠（<details class="tech-panel"> 且未带 open）；结论说明与运行信息不折叠且在最底部
    assert '<details class="tech-panel"><summary>逐算法检查矩阵' in html
    assert '<details class="tech-panel"><summary>按算法汇总问题' in html
    assert '<details class="tech-panel"><summary>结论说明与运行信息' not in html
    assert '<section class="footer-meta">' in html
    assert html.index('<section class="footer-meta">') > html.index('id="bag4"')
    assert '<details class="tech-panel" open' not in html
    # 只有被判为 REVIEW 的算法（Action_Smoothness）显示“怎么复核”，纯 EXCLUDE 的 Root_Cause 不显示
    assert html.count('怎么复核：') == 1
    assert 'Action_Smoothness' not in html  # 已中文化为“动作平滑度”
    rc_sec = html.split('<summary>时间异常归因', 1)[1].split('</details>', 1)[0]
    assert '怎么复核：' not in rc_sec
    as_sec = html.split('<summary>动作平滑度', 1)[1].split('</details>', 1)[0]
    assert '怎么复核：' in as_sec


def test_batch_html_concise_plain_causes_for_timestamp_root_cause_and_numeric():
    ep_ts = AlgorithmResult(
        'Check_Timestamp',
        [Item('本条', verdict='EXCLUDE',
              reason='其他每一路都拿来和头部相机对比打分，头部相机自己只看节奏、比其他路差时才计入平均，'
                     '17 路平均 69.1 分（85 分及以上通过，75–85 复核，75 以下排除）。'
                     '分数最低的：头部相机（/camera_head/rgb）是对照相机，只看自身节奏，35 分：本该每 32 毫秒发一帧')],
        '',
    )
    ep_gap = AlgorithmResult(
        'Root_Cause',
        [Item('本条', verdict='REVIEW',
              reason='跨通道长间隔: 49次关联事件, 最大2200ms（第 1.0–1.1 秒（最长断 0.2 秒）、第 3.2–3.5 秒）')],
        '',
    )
    ep_num = AlgorithmResult(
        'Numeric_Check',
        [
            Item('左臂关节 position', verdict='REVIEW',
                 reason='1 处“动过之后数值连续不变”（可能是冻结，也可能只是正常停住）：第 1 关节 09:26:31.07 起 15099 毫秒（3190 个样本）'),
            Item('右臂关节 position', verdict='REVIEW',
                 reason='1 处“动过之后数值连续不变”（可能是冻结，也可能只是正常停住）：第 6 关节 09:26:23.65 起 10312 毫秒（1601 个样本）'),
        ],
        '18 项：通过16 复核2',
    )

    bags = [
        {'name': 'ep_a', 'source': '/data/a', 'seconds': 2.0, 'decision': 'exclude',
         'algos': {'Check_Timestamp': ep_ts.to_dict()}},
        {'name': 'ep_b', 'source': '/data/b', 'seconds': 2.0, 'decision': 'review',
         'algos': {'Root_Cause': ep_gap.to_dict(), 'Numeric_Check': ep_num.to_dict()}},
    ]
    html = page(
        bags,
        {'robot': 'x1pro', 'inputs': '/data', 'finished': '2026-12-08 13:18',
         'seconds': 4.0, 'jobs': 2, 'profile': 'x1pro.yaml'},
        algorithm_ids=['Check_Timestamp', 'Root_Cause', 'Numeric_Check'],
        title='批量质检报告',
    )
    assert '【时间戳对齐排除】 /camera_head/rgb（全程）：17 路平均 69.1 分，最差 35 分' in html
    assert '10<code>/15</code>' not in html
    assert '其他每一路都拿来和头部相机对比打分，头部相机自己只看节奏、比其他路差时才计入平均…' not in html
    assert '【跨通道长间隔】 多路同步（第 1.0–1.1 秒，最长断 0.2 秒）：共 49 次，最大 2200 ms' in html
    assert '【疑似数值冻结】 左臂关节 position（09:26:31.07 起，持续 15.1 秒）：第 1 关节连续不变（3190 个样本）' in html
    assert '【疑似数值冻结】 右臂关节 position（09:26:23.65 起，持续 10.3 秒）：第 6 关节连续不变（1601 个样本）' in html
    # 批量清单里同一条存在 >=2 项问题时，改为竖列编号列表而不是纯分号拼接
    assert '<ol class="cause-list"><li>' in html

    # 单条顶部 Summary 使用结构化定位表格逐项展示（级别 / 问题分类 / Topic / 时间位置 / 问题详情）
    single_html = page(
        [bags[1]],
        {'robot': 'x1pro', 'inputs': '/data/b', 'finished': '2026-12-08 13:48',
         'seconds': 2.0, 'jobs': 1, 'profile': 'x1pro.yaml'},
        algorithm_ids=['Check_Timestamp', 'Root_Cause', 'Numeric_Check'],
        title='批量质检报告',
    )
    assert '共发现 3 项问题：' in single_html
    assert '<table class="summary-table">' in single_html
    assert '<th>涉及通道 / Topic</th><th>时间位置</th><th>问题详情</th>' in single_html
    assert '09:26:31.07 起，持续 15.1 秒' in single_html
    assert '09:26:23.65 起，持续 10.3 秒' in single_html


def test_root_cause_cross_channel_is_concise_and_periodic_comes_first():
    # 构造 12 个跨通道长间隔事件 + 周期性丢帧，验证：
    # 1) 周期性丢帧排最前，不被跨通道流水账淹没；
    # 2) 跨通道长间隔最多展示最长的 3 处且不出现“最长断 0.0 秒”。
    correlated = [
        {'max_gap_ms': 40.0 + i * 35.0,
         'gaps': [{'time': 100.0 + i * 2.0, 'gap_s': (40.0 + i * 35.0) / 1000.0}]}
        for i in range(12)
    ]
    fake_report_only_stall = {
        'verdict': 'NEEDS_REVIEW',
        'sub_indicators': [
            {'name': '跨通道Stall', 'score': 60.0, 'raw_value': 'fallback'},
            {'name': '单路断档', 'score': 100.0, 'raw_value': ''},
            {'name': '周期性丢帧', 'score': 100.0, 'raw_value': ''},
        ],
        'root_cause': {
            'start_time_s': 100.0,
            'correlated_gaps': correlated,
            'correlated_is_real_hole': True,
            'has_benign_pauses': False,
            'single_gaps': {},
            'gap_patterns': {},
        },
    }
    emitted_stall = emit('Root_Cause', fake_report_only_stall, {})
    reason_stall = emitted_stall['edc_item']['reason']
    assert '共 12 次' in reason_stall
    assert '最长 3 处：' in reason_stall
    assert reason_stall.count('第 ') == 3
    assert '最长断 0.0 秒' not in reason_stall

    fake_report_both = {
        'verdict': 'DO_NOT_USE',
        'sub_indicators': [
            {'name': '跨通道Stall', 'score': 85.0, 'raw_value': 'fallback'},
            {'name': '单路断档', 'score': 100.0, 'raw_value': ''},
            {'name': '周期性丢帧', 'score': 0.0, 'raw_value': 'fallback'},
        ],
        'root_cause': {
            'start_time_s': 100.0,
            'correlated_gaps': correlated,
            'correlated_is_real_hole': True,
            'has_benign_pauses': True,
            'single_gaps': {},
            'gap_patterns': {
                '/right_arm/end_pose': {
                    'periodic': True, 'gap_count': 98, 'unexplained_gap_count': 30,
                    'median_interval_ms': 4.0, 'max_gap_ms': 603.7,
                }
            },
        },
    }
    emitted_both = emit('Root_Cause', fake_report_both, {})
    reason_both = emitted_both['edc_item']['reason']
    assert reason_both.startswith('周期性丢帧（共 1 路')
    assert '另检测到 12 次多路同步长间隔' in reason_both
    assert '第 ' not in reason_both  # 已有周期性丢帧熔断时，良性系统暂停不再铺开时间列表


def test_task_value_multi_report_prioritizes_fatal_reason_over_salvage():
    """When one task_value check emits S08 SALVAGE + S19 FAIL, exclude cause must appear first in summary."""
    from edc.execution.decisions import _task_value_record_decision

    rec = {
        'status': 'completed',
        'result': {
            'reports': [
                {
                    'kind': 'placement', 'sow': 'S08', 'verdict': 'SALVAGE', 'assessment_complete': True,
                    'reason': '位置和 SOP 不符：碗：SOP 右下，实际 右中（差 0.74 格）',
                },
                {
                    'kind': 'target_uniqueness', 'sow': 'S19', 'verdict': 'FAIL', 'assessment_complete': True,
                    'reason': '目标不唯一：装有水的杯子（符合描述的有 3 个）',
                },
            ]
        },
    }
    dec = _task_value_record_decision(rec)
    assert dec['decision'] == 'exclude'
    assert dec['verdict'] == 'FAIL / SALVAGE'
    assert dec['reason'].startswith('目标不唯一：装有水的杯子（符合描述的有 3 个）')

    bag = {
        'name': 's08_s19.mcap',
        'source': '/data/s08_s19.mcap',
        'seconds': 1.0,
        'decision': 'exclude',
        'data_quality_decision': 'keep',
        'task_value_decision': 'exclude',
        'algos': {},
        'task_value': {'Initial_Placement_Assessment': dec},
    }
    html = page([bag], {'robot': 'x1pro', 'inputs': '/data', 'profile': 'x1pro_mcap.yaml',
                        'finished': '2026-12-08', 'seconds': 1.0, 'jobs': 1})
    assert '<table class="summary-table">' in html
    assert '<td class="cat-cell">首帧摆放检查：目标不唯一</td>' in html
    assert '首帧，第 0.0 秒' in html
    assert '装有水的杯子（符合描述的有 3 个）' in html
    assert '<script>' not in html


def test_raw_topics_keep_original_names_in_card_compile():
    from pathlib import Path
    from edc.data.channel_registry import read_unique_yaml
    from edc.robots.card import compile_card

    robots_dir = Path(__file__).resolve().parents[2] / 'configs' / 'robots'
    x1_card = read_unique_yaml((robots_dir / 'x1pro_mcap.yaml').read_text(encoding='utf-8'))
    _, _, x1_names = compile_card(x1_card, robots_dir)
    assert x1_names['/left_arm/joint_states'] == '/left_arm/joint_states'
    assert x1_names['/right_arm/joint_states'] == '/right_arm/joint_states'
    assert x1_names['/left_arm/end_pose'] == '/left_arm/end_pose'
    assert x1_names['/left_gripper/joint_states'] == '/left_gripper/joint_states'

    kuavo_card = read_unique_yaml((robots_dir / 'leju_kuavo.yaml').read_text(encoding='utf-8'))
    _, _, kuavo_names = compile_card(kuavo_card, robots_dir)
    assert kuavo_names['/sensors_data_raw'] == '/sensors_data_raw'
    assert kuavo_names['/kuavo_arm_traj'] == '/kuavo_arm_traj'
    assert kuavo_names['/dexhand/state'] == '/dexhand/state'


def _even_ts(rate_hz=30.0, n=220, pause_idx=None, pause_s=0.0):
    base = [1700000000.0 + i / rate_hz for i in range(n)]
    if pause_idx is None or pause_s <= 0:
        return base
    return [t + pause_s if i >= pause_idx else t for i, t in enumerate(base)]


def test_over_limit_dropout_clearly_names_all_or_specific_joint_channels_without_changing_structure():
    import numpy as np
    from edc.algorithms.data_quality.algorithms.Check_Timestamp.method import assess as ct_assess

    labels = {
        '/cam_head/rgb': '头部相机',
        '/cam_l/rgb': '左腕相机',
        '/cam_r/rgb': '右腕相机',
        '/left_arm/joint_states': '左臂关节',
        '/right_arm/joint_states': '右臂关节',
        '/left_gripper/joint_states': '左臂夹爪',
        '/right_gripper/joint_states': '右臂夹爪',
        '/head/joint_states': '头部关节',
    }
    cameras = {'/cam_head/rgb', '/cam_l/rgb', '/cam_r/rgb'}
    img = np.zeros((120, 160, 3), dtype=np.uint8)
    frames_at = lambda name, idxs: {int(i): img for i in idxs}

    # 1) 声明切换区间内，全部 8 路同时停录 3.10 秒，使用相对秒数且保留原始 topic 名
    ts_all = _even_ts(pause_idx=60, pause_s=3.07)
    all_map = {k: ts_all for k in labels}
    switches = [{'start_time': ts_all[59], 'end_time': ts_all[60], 'source': 'distribute_data'}]
    ct_all = emit('Check_Timestamp', ct_assess(all_map, cameras, frames_at=frames_at, declared_pause_windows=switches), labels)
    rc_all = emit('Root_Cause', root_assess(all_map, cameras=cameras, declared_pause_windows=switches), labels)

    assert ct_all['edc_item']['verdict'] == 'EXCLUDE'
    assert '全部 8 路同时中断' in ct_all['edc_item']['reason']
    assert '第 2.0 秒处' in ct_all['edc_item']['reason']
    assert not re.search(r'\d{2}:\d{2}:\d{2}', ct_all['edc_item']['reason'])  # 不再使用北京时间
    assert '全部 8 路断流超 3 秒' in ct_all['edc_note']
    assert ct_all['edc_item']['evidence'] == []  # 不改动报告结构

    assert rc_all['edc_item']['verdict'] == 'EXCLUDE'
    assert '全部 8 路同时中断' in rc_all['edc_item']['reason']
    assert '全部 8 路断流超 3 秒' in rc_all['edc_note']

    # 2) 声明切换区间内，相机停 2.8s 未超限，仅 /left_arm/joint_states 停 3.2s 超限 → 直接点出原始 topic
    ts_ok_pause = _even_ts(pause_idx=60, pause_s=2.8)
    ts_joint_over = _even_ts(pause_idx=60, pause_s=3.2)
    joint_lag_map = {k: ts_ok_pause for k in labels}
    joint_lag_map['/left_arm/joint_states'] = ts_joint_over
    sw_lag = [{'start_time': ts_ok_pause[59], 'end_time': ts_joint_over[60], 'source': 'distribute_data'}]
    ct_lag = emit('Check_Timestamp', ct_assess(joint_lag_map, cameras, frames_at=frames_at, declared_pause_windows=sw_lag), labels)
    rc_lag = emit('Root_Cause', root_assess(joint_lag_map, cameras=cameras, declared_pause_windows=sw_lag), labels)

    assert '/left_arm/joint_states 3.23 秒' in ct_lag['edc_item']['reason']
    assert '左臂关节' not in ct_lag['edc_item']['reason']
    assert '/left_arm/joint_states断流超 3 秒' in ct_lag['edc_note']
    assert '/left_arm/joint_states 3.23 秒' in rc_lag['edc_item']['reason']
    assert '/left_arm/joint_states断流超 3 秒' in rc_lag['edc_note']

    # 3) 仅两路关节断流超 3 秒（无声明切换），两路原始 topic 都要完整点名
    ts_clean = _even_ts()
    two_joint_map = {k: ts_clean for k in labels}
    two_joint_map['/left_arm/joint_states'] = _even_ts(pause_idx=60, pause_s=3.4)
    two_joint_map['/left_gripper/joint_states'] = _even_ts(pause_idx=60, pause_s=3.2)
    ct_two = emit('Check_Timestamp', ct_assess(two_joint_map, cameras, frames_at=frames_at, declared_pause_windows=[]), labels)
    rc_two = emit('Root_Cause', root_assess(two_joint_map, cameras=cameras, declared_pause_windows=[]), labels)

    assert '/left_arm/joint_states' in ct_two['edc_item']['reason']
    assert '/left_gripper/joint_states' in ct_two['edc_item']['reason']
    assert '/left_arm/joint_states、/left_gripper/joint_states断流超 3 秒' in ct_two['edc_note']
    assert '/left_arm/joint_states' in rc_two['edc_item']['reason']
    assert '/left_gripper/joint_states' in rc_two['edc_item']['reason']

    ct_res = AlgorithmResult('Check_Timestamp', [Item(**ct_two['edc_item'])], ct_two['edc_note'])
    rc_res = AlgorithmResult('Root_Cause', [Item(**rc_two['edc_item'])], rc_two['edc_note'])
    html = page(
        [{'name': 'ep_two_joints', 'source': '/data/ep.mcap', 'seconds': 2.0,
          'decision': decide([ct_res, rc_res]),
          'algos': {'Check_Timestamp': ct_res.to_dict(), 'Root_Cause': rc_res.to_dict()}}],
        {'robot': 'x1pro_mcap', 'inputs': '/data', 'finished': '2026-12-16 16:50',
         'seconds': 2.0, 'jobs': 1, 'profile': 'x1pro_mcap.yaml'},
        algorithm_ids=['Check_Timestamp', 'Root_Cause'],
        title='质检报告',
    )
    assert '/left_arm/joint_states、/left_gripper/joint_states' in html


def test_root_cause_single_and_non_benign_cross_channel_name_dropped_joint_channels():
    labels = {
        '/cam_head/rgb': '头部相机',
        '/cam_l/rgb': '左腕相机',
        '/cam_r/rgb': '右腕相机',
        '/left_arm/joint_states': '左臂关节',
        '/right_arm/joint_states': '右臂关节',
        '/left_gripper/joint_states': '左臂夹爪',
        '/right_gripper/joint_states': '右臂夹爪',
        '/head/joint_states': '头部关节',
    }
    # 1) 多路单路中断：/head/joint_states 断 4 次，/left_arm/joint_states 断 1 次 → 两路原始 topic 都要展示
    fake_single = {
        'verdict': 'NEEDS_REVIEW',
        'timestamp_scope': {'included_topics': list(labels)},
        'sub_indicators': [
            {'name': '跨通道Stall', 'score': 100.0, 'raw_value': ''},
            {'name': '单路断档', 'score': 70.0, 'raw_value': 'fallback'},
            {'name': '周期性丢帧', 'score': 100.0, 'raw_value': ''},
        ],
        'root_cause': {
            'start_time_s': 100.0,
            'correlated_gaps': [],
            'over_limit_gaps': [],
            'single_gaps': {
                '/head/joint_states': [
                    {'before_time_s': 110.0, 'after_time_s': 112.0, 'gap_s': 2.0},
                    {'before_time_s': 120.0, 'after_time_s': 121.8, 'gap_s': 1.8},
                    {'before_time_s': 130.0, 'after_time_s': 131.6, 'gap_s': 1.6},
                    {'before_time_s': 140.0, 'after_time_s': 141.5, 'gap_s': 1.5},
                ],
                '/left_arm/joint_states': [
                    {'before_time_s': 150.0, 'after_time_s': 151.0, 'gap_s': 1.0},
                ],
            },
            'gap_patterns': {},
        },
    }
    emitted_single = emit('Root_Cause', fake_single, labels)
    assert '/head/joint_states 第 10.0–12.0 秒' in emitted_single['edc_item']['reason']
    assert '/left_arm/joint_states 第 50.0–51.0 秒' in emitted_single['edc_item']['reason']
    assert '共 4 处' in emitted_single['edc_item']['reason']
    assert emitted_single['edc_note'] == '单路中断：/head/joint_states、/left_arm/joint_states'

    # 2) 非超限跨通道卡顿：相机正常，仅 5 路机械臂/关节停 1.2s → 明确写出涉及 5/8 路及具体原始 topic
    base_cam = _even_ts()
    arm_stall = _even_ts(pause_idx=120, pause_s=1.2)
    cameras = {'/cam_head/rgb', '/cam_l/rgb', '/cam_r/rgb'}
    ts_map = {k: (base_cam if k in cameras else arm_stall) for k in labels}
    raw_cross = root_assess(ts_map, cameras=cameras, declared_pause_windows=[])
    emitted_cross = emit('Root_Cause', raw_cross, labels)
    assert '涉及 5/8 路' in emitted_cross['edc_item']['reason']
    assert '/left_arm/joint_states' in emitted_cross['edc_item']['reason']
    assert '/cam_head/rgb' not in emitted_cross['edc_item']['reason']


def test_dedup_check_plain_language_evidence_with_relative_seconds_and_no_jargon():
    from edc.algorithms.data_quality.algorithms.Dedup_Check.method import assess as dedup_assess

    t0 = 1765760000.0
    ts = [t0 + i * 0.02 for i in range(1000)]
    ts[250] = ts[249]  # 相邻重复 1 次（第 5.0 秒附近）
    ts[500] = ts[499]  # 相邻重复 1 次（第 10.0 秒附近）
    raw = dedup_assess(ts)
    raw.update(input_channel='/head/joint_states', timestamp_unit='s', start_time_s=t0)
    emitted = emit('Dedup_Check', [raw], {'/head/joint_states': '头部关节'})

    item = emitted[0]['edc_item']
    note = emitted[0]['edc_note']
    assert item['target'] == '/head/joint_states'
    assert item['verdict'] == 'REVIEW'
    # 绝不暴露内部迁移术语
    assert '已登记' not in item['reason']
    assert '新判定阈值' not in item['reason']
    assert '旧评分比例阈值' not in item['reason']
    # 必须给出总条数、重复次数、占比、形态、相对秒数和行号
    assert '共 1000 条记录，发现 2 次时间戳重复（占 0.20%，涉及 4 条）' in item['reason']
    assert '相邻重复 2 次（最长连续 2 条相同）' in item['reason']
    assert '第 5.0 秒（第 250 条起，共 2 条）' in item['reason']
    assert not re.search(r'\d{2}:\d{2}:\d{2}', item['reason'])
    assert note == '/head/joint_states 时间戳重复 2 次（最长连 2 条）'

    # 渲染到按算法汇总时，无冗余“17 项：通过16 复核1”，且顶部摘要清晰点名
    res = AlgorithmResult('Dedup_Check', [Item(**item)], note)
    html = page(
        [{'name': 'ep_dedup.mcap', 'source': '/data/ep_dedup.mcap', 'seconds': 1.0,
          'decision': decide([res]), 'algos': {'Dedup_Check': res.to_dict()}}],
        {'robot': 'x1pro_mcap', 'inputs': '/data', 'finished': '2026-12-17 11:00',
         'seconds': 1.0, 'jobs': 1, 'profile': 'x1pro_mcap.yaml'},
        algorithm_ids=['Dedup_Check'],
        title='质检报告',
    )
    assert '/head/joint_states 时间戳重复 2 次（最长连 2 条）' in html
    assert '已登记' not in html


def test_sync_check_combines_all_findings_with_raw_topics():
    from edc.algorithms.data_quality.algorithms.Sync_Check.method import assess as sync_assess

    t0 = 1765760000.0
    ts_map = {
        '/cam_head/rgb': [t0 + i * 0.033 for i in range(600)],        # 0..20s
        '/left_arm/joint_states': [t0 + 6.0 + i * 0.01 for i in range(1400)],  # 晚开始 6s
        '/right_arm/joint_states': [t0 + i * 0.01 for i in range(1300)],       # 早结束 7s
    }
    clock = {
        'channels': {
            '/cam_head/rgb': {'record_minus_header_ms': 10.0, 'record_minus_header_change_ms': 5.0},
            '/left_arm/joint_states': {'record_minus_header_ms': 15.0, 'record_minus_header_change_ms': 250.0},
            '/right_arm/joint_states': {'record_minus_header_ms': 12.0, 'record_minus_header_change_ms': 4.0},
        }
    }
    raw = sync_assess(ts_map, clock=clock, record=ts_map)
    emitted = emit('Sync_Check', raw, {'/left_arm/joint_states': '左臂关节'})
    reason = emitted['edc_item']['reason']
    # 同时保留时钟漂移、晚开始、早结束和共同时段占比，不再只显示第一条
    assert '/left_arm/joint_states 偏差变化 250 ms' in reason
    assert '/left_arm/joint_states 比最早一路晚开始 6.0 秒' in reason
    assert '/right_arm/joint_states 比最晚一路早结束' in reason
    assert '各路共同时段' in reason
    assert '左臂关节' not in reason
    assert emitted['edc_note'] == '/left_arm/joint_states 时钟漂移 250 ms'


def test_numeric_and_reset_use_relative_seconds_and_raw_topics():
    t0 = 1765760000.0
    # 1) Numeric_Check: 并发命中超速 + 疑似冻结，全部用相对秒数，且 target 保留原始 topic.field
    num_rep = {
        'verdict': 'NEEDS_REVIEW',
        'assessment_complete': True,
        'episode_start_s': t0,
        'input_channel': 'joint/arm/left/feedback',
        'input_field': 'position',
        'source_mapping': {'channel': '/left_arm/joint_states', 'field': 'position'},
        'review_candidates': [
            {'check': 'joint_velocity_limit', 'events': [
                {'type': 'joint_velocity_over_limit', 'component_index': 2,
                 'start_time_s': t0 + 12.4, 'duration_s': 0.35, 'peak_value': 4.8, 'limit': 3.5}
            ]},
            {'check': 'joint_freeze', 'events': [
                {'type': 'constant_after_motion_candidate', 'component_index': 0,
                 'start_time_s': t0 + 20.1, 'duration_s': 6.2, 'sample_count': 620}
            ]},
        ],
    }
    emitted_num = emit('Numeric_Check', num_rep, {'joint/arm/left/feedback': '左臂关节'})
    assert emitted_num['edc_item']['target'] == '/left_arm/joint_states.position'
    assert '第 12.4 秒起 0.35 秒' in emitted_num['edc_item']['reason']
    assert '第 20.1 秒起 6200 毫秒' in emitted_num['edc_item']['reason']
    assert not re.search(r'\d{2}:\d{2}:\d{2}', emitted_num['edc_item']['reason'])

    # 2) Numeric_Check: NaN 数值和全臂长时静止（相对秒数）
    nan_rep = {
        'verdict': 'DO_NOT_USE',
        'assessment_complete': True,
        'input_channel': '/head/joint_states',
        'input_field': 'position',
        'shape': [500, 2],
        'nan_count': 3,
        'posinf_count': 0,
        'neginf_count': 0,
        'nonfinite_count': 3,
        'nonfinite_examples': [{'indices': [44, 1], 'kind': 'NaN'}],
    }
    emitted_nan = emit('Numeric_Check', nan_rep, {})
    assert '3 个 NaN（共 500 行），最早出现在第 45 行' in emitted_nan['edc_item']['reason']

    idle_rep = {
        'adapter_check': 'whole_arm_idle',
        'verdict': 'DO_NOT_USE',
        'assessment_complete': True,
        'whole_arm_idle': {
            'arms_checked': 2,
            'violations': [{
                'start_time_s': t0 + 8.5, 'end_time_s': t0 + 13.0,
                'offset_start_s': 8.5, 'offset_end_s': 13.0,
                'duration_s': 4.5, 'limit_s': 3.0, 'position': 'mid',
            }],
        },
    }
    emitted_idle = emit('Numeric_Check', idle_rep, {})
    assert '第 8.5–13.0 秒（任务中途）连续静止 4.5 秒' in emitted_idle['edc_item']['reason']
    assert not re.search(r'\d{2}:\d{2}:\d{2}', emitted_idle['edc_item']['reason'])

    # 3) Reset_Detection: 相对秒数
    reset_rep = {
        'verdict': 'NEEDS_REVIEW',
        'assessment_complete': True,
        'episode_start_s': t0,
        'calibration': {'tolerance': 0.03, 'unit': 'm'},
        'evidence': [{
            'channel': 'pose/arm/left',
            'start_error': 0.08,
            'start_joint_index': 0,
            'start_joint_offset': 0.08,
            'start_time_s': t0 + 0.2,
        }],
    }
    emitted_reset = emit('Reset_Detection', reset_rep, {})
    assert '第 0.2 秒' in emitted_reset['edc_item']['reason']
    assert not re.search(r'\d{2}:\d{2}:\d{2}', emitted_reset['edc_item']['reason'])


def test_video_integrity_reports_percent_relative_span_and_no_english_freeze_reason():
    t0 = 1765760000.0
    vid_rep = {
        'verdict': 'DO_NOT_USE',
        'assessment_complete': True,
        'episode_start_s': t0,
        'input_channel': '/camera_head_front/color/image_raw/compressed',
        'frame_quality': {
            'total_frames': 200,
            'sampling': {'sample_step': 5},
            'freeze_ratio': 0.35,
            'freeze_frames': 70,
            'freeze_segments': [{'start': 100, 'end': 170}],
        },
        'freeze_motion_review': {
            'status': 'unavailable',
            'segments': [{'status': 'unavailable', 'time_range_s': [t0 + 10.0, t0 + 15.0]}],
            'reason': 'No eligible motion feedback could be associated; image result retained',
        },
    }
    emitted = emit('Video_Integrity', vid_rep, {'/camera_head_front/color/image_raw/compressed': '头部相机'})
    assert emitted['edc_item']['target'] == '/camera_head_front/color/image_raw/compressed'
    assert '画面冻结 70 帧（35%）（出现在 第 10.0–15.0 秒）' in emitted['edc_item']['reason']
    assert 'No eligible motion feedback' not in emitted['edc_note']
    assert '未找到可对齐的运动反馈' in emitted['edc_note']


def test_summary_table_and_unified_format_show_topic_start_and_duration():
    num_res = AlgorithmResult(
        'Numeric_Check',
        [
            Item(
                '/right_arm/joint_states.position',
                verdict='REVIEW',
                reason='1 处“动过之后数值连续不变”（可能是冻结，也可能只是正常停住）：第 6 关节 第 20.1 秒起 5310 毫秒（531 个样本）',
            ),
            Item(
                '双臂长时静止',
                verdict='EXCLUDE',
                reason='全臂长时静止：第 41.7–47.8 秒（任务中途）连续静止 3.5 秒（已扣除 2.6 秒停录空档，超过 3 秒上限），双臂与夹爪在此期间均未明显运动',
            ),
        ],
        '17 项：通过15 复核1 排除1',
    )
    dedup_res = AlgorithmResult(
        'Dedup_Check',
        [
            Item(
                '/head/joint_states',
                verdict='REVIEW',
                reason='共 1000 条记录，发现 2 次时间戳重复（占 0.20%，涉及 4 条）：相邻重复 2 次（最长连续 2 条相同）；'
                       '主要出现在 第 5.0 秒（第 250 条起，共 2 条）、第 10.0 秒（第 500 条起，共 2 条）。均为短段偶发',
            )
        ],
        '/head/joint_states 时间戳重复 2 次（最长连 2 条）',
    )
    bag = {
        'name': 'take_tea_bag.mcap',
        'source': '/data/take_tea_bag.mcap',
        'seconds': 10.0,
        'decision': decide([num_res, dedup_res]),
        'algos': {'Numeric_Check': num_res.to_dict(), 'Dedup_Check': dedup_res.to_dict()},
    }
    info = {'robot': 'x1pro_mcap', 'inputs': '/data', 'finished': '2026-12-17 16:30',
            'seconds': 10.0, 'jobs': 1, 'profile': 'x1pro_mcap.yaml'}

    # 单条报告顶部直接展示结构化定位表，无需展开下方即可看到 topic、开始与持续时间、问题详情
    single_html = page([bag], info, algorithm_ids=['Numeric_Check', 'Dedup_Check'], title='质检报告')
    assert '<table class="summary-table">' in single_html
    assert '<code>/right_arm/joint_states.position</code>' in single_html
    assert '第 20.1 秒起，持续 5.3 秒' in single_html
    assert '第 6 关节连续不变（531 个样本）' in single_html
    assert '<code>/head/joint_states</code>' in single_html
    assert '第 5.0 秒，第 250 条起 等 2 处' in single_html
    assert '重复 2 次（占 0.20%），相邻最长连 2 条' in single_html
    assert '第 41.7–47.8 秒，有效 3.5 秒' in single_html
    assert '已扣除 2.6 秒停录空档' in single_html

    # 批量清单统一采用【问题分类】 topic（时间位置）：问题详情
    bag_ok = {'name': 'ok.mcap', 'source': '/data/ok.mcap', 'seconds': 5.0, 'decision': 'keep', 'algos': {}}
    batch_html = page([bag, bag_ok], info, algorithm_ids=['Numeric_Check', 'Dedup_Check'], title='批量质检报告')
    assert '【长时静止】 双臂与夹爪（第 41.7–47.8 秒，有效 3.5 秒）：任务中途连续静止超 3 秒上限（已扣除 2.6 秒停录空档）' in batch_html
    assert '【疑似数值冻结】 /right_arm/joint_states.position（第 20.1 秒起，持续 5.3 秒）：第 6 关节连续不变（531 个样本）' in batch_html
    assert '【时间戳重复】 /head/joint_states（第 5.0 秒，第 250 条起 等 2 处）：重复 2 次（占 0.20%），相邻最长连 2 条' in batch_html


def test_numeric_joint_jump_reports_relative_time_row_and_summary_table():
    t0 = 1765760000.0
    jump_rep = {
        'verdict': 'NEEDS_REVIEW',
        'assessment_complete': True,
        'episode_start_s': t0,
        'input_channel': 'joint/arm/right/feedback',
        'input_field': 'position',
        'source_mapping': {'channel': '/right_arm/joint_states', 'field': 'position'},
        'numeric': {
            'joint': {
                'severity': 'warning',
                'has_anomaly': True,
                'events': [{
                    'type': 'joint_jump',
                    'count': 1,
                    'threshold': 1.0,
                    'examples': [{
                        'previous_row': 1239,
                        'current_row': 1240,
                        'joint_index': 2,
                        'previous_value': 0.1,
                        'current_value': 1.42,
                        'absolute_difference': 1.32,
                        'previous_time_s': t0 + 12.39,
                        'time_s': t0 + 12.4,
                    }],
                }],
            }
        },
    }
    emitted = emit('Numeric_Check', jump_rep, {})
    item = emitted['edc_item']
    assert item['target'] == '/right_arm/joint_states.position'
    assert '关节相邻帧位置跳变超阈值 1 处：第 3 关节 第 12.4 秒（跳变 1.32 rad，第 1241 行）' in item['reason']

    res = AlgorithmResult('Numeric_Check', [Item(**item)], '')
    html = page(
        [{'name': 'ep_jump.mcap', 'source': '/data/ep_jump.mcap', 'seconds': 1.0,
          'decision': decide([res]), 'algos': {'Numeric_Check': res.to_dict()}}],
        {'robot': 'x1pro_mcap', 'inputs': '/data', 'finished': '2026-12-17 16:50',
         'seconds': 1.0, 'jobs': 1, 'profile': 'x1pro_mcap.yaml'},
        algorithm_ids=['Numeric_Check'],
        title='质检报告',
    )
    assert '<table class="summary-table">' in html
    assert '<th class="idx-cell">序号</th>' in html
    assert '<td class="idx-cell">1</td>' in html
    assert '<code>/right_arm/joint_states.position</code>' in html
    assert '第 12.4 秒，第 1241 行' in html
    assert '第 3 关节相邻帧跳变 1.32 rad' in html


def test_structured_json_issues_match_html_summary_table_without_row_numbers(tmp_path):
    import json
    from edc.execution.decisions import write_decisions
    from edc.reporting.batch import episode_issues, summarize

    ct_res = AlgorithmResult(
        'Check_Timestamp',
        [Item(
            '本条',
            verdict='EXCLUDE',
            reason='子任务切换跳帧：第 23.8 秒处相机空档（2378 毫秒）前后画面显著变化'
                   '（/camera3/usb_cam3/image_raw/image_compressed，变化像素占比 0.36）；'
                   '第 84.9 秒处相机空档（7258 毫秒）前后画面显著变化'
                   '（/camera3/usb_cam3/image_raw/image_compressed，变化像素占比 0.31）。超过 0.26 判定阈值',
        )],
        '子任务切换跳帧 2 处',
    )
    num_res = AlgorithmResult(
        'Numeric_Check',
        [Item(
            '/right_arm/joint_states.position',
            verdict='REVIEW',
            reason='1 处“动过之后数值连续不变”（可能是冻结，也可能只是正常停住）：第 6 关节 第 20.1 秒起 5310 毫秒（531 个样本）',
        )],
        '17 项：通过16 复核1',
    )
    bag = {
        'name': 'ep_sync_json.mcap',
        'source': '/data/ep_sync_json.mcap',
        'seconds': 5.0,
        'decision': decide([ct_res, num_res]),
        'algos': {'Check_Timestamp': ct_res.to_dict(), 'Numeric_Check': num_res.to_dict()},
    }

    # 1) episode_issues 输出结构化列表，不含行号，字段与 HTML 抬头表格一一对应
    issues = episode_issues(bag)
    assert len(issues) == 2
    assert issues[0] == {
        'level': '排除',
        'level_code': 'EXCLUDE',
        'algorithm': 'Check_Timestamp',
        'category': '子任务切换跳帧',
        'topic': '/camera3/usb_cam3/image_raw/image_compressed',
        'time_position': '第 23.8 秒处，空档 2.4 秒 等 2 处',
        'details': '空档前后画面显著变化（变化像素占比 0.36）',
        'summary': '【子任务切换跳帧】 /camera3/usb_cam3/image_raw/image_compressed（第 23.8 秒处，空档 2.4 秒 等 2 处）：空档前后画面显著变化（变化像素占比 0.36）',
    }
    assert issues[1] == {
        'level': '复核',
        'level_code': 'REVIEW',
        'algorithm': 'Numeric_Check',
        'category': '疑似数值冻结',
        'topic': '/right_arm/joint_states.position',
        'time_position': '第 20.1 秒起，持续 5.3 秒',
        'details': '第 6 关节连续不变（531 个样本）',
        'summary': '【疑似数值冻结】 /right_arm/joint_states.position（第 20.1 秒起，持续 5.3 秒）：第 6 关节连续不变（531 个样本）',
    }
    for row in issues:
        assert not any(k in row for k in ('index', 'row', 'no', 'line', '序号'))

    # 2) HTML 表格带 1-based 序号列，且每行内容与 JSON issues 完全一致
    html = page(
        [bag],
        {'robot': 'x1pro_mcap', 'inputs': '/data', 'finished': '2026-12-17 17:20',
         'seconds': 5.0, 'jobs': 1, 'profile': 'x1pro_mcap.yaml'},
        algorithm_ids=['Check_Timestamp', 'Numeric_Check'],
        title='质检报告',
    )
    assert '<th class="idx-cell">序号</th>' in html
    assert '<td class="idx-cell">1</td>' in html
    assert '<td class="idx-cell">2</td>' in html
    for row in issues:
        assert row['category'] in html
        assert row['topic'] in html
        assert row['time_position'] in html
        assert row['details'] in html

    # 3) decisions.json 与 summarize() 均写入完全一致的 issues 列表
    run_dir = tmp_path / '_runs' / 'r1'
    run_dir.mkdir(parents=True)
    meta = {
        'schema_version': 'edc_run_v1',
        'run_id': 'r1',
        'algorithms': [
            {'id': 'Check_Timestamp', 'version': '1', 'category': 'data_quality'},
            {'id': 'Numeric_Check', 'version': '1', 'category': 'data_quality'},
        ],
        'dataset': {'source': '/data', 'episodes': [{'id': 'ep_sync_json.mcap', 'source': '/data/ep_sync_json.mcap'}]},
        'profile': {'id': 'x1pro_mcap'},
    }
    (run_dir / 'run.json').write_text(json.dumps(meta), encoding='utf-8')
    quality = [{
        'episode': 'ep_sync_json.mcap',
        'decision': bag['decision'],
        'results': [ct_res.to_dict(), num_res.to_dict()],
    }]
    (run_dir / 'quality.json').write_text(json.dumps(quality, ensure_ascii=False), encoding='utf-8')
    decisions = write_decisions(run_dir, ['ep_sync_json.mcap'], quality)
    assert decisions[0]['issues'] == issues
    on_disk = json.loads((run_dir / 'decisions.json').read_text(encoding='utf-8'))
    assert on_disk[0]['issues'] == issues
    batch_summary = summarize(tmp_path)
    assert episode_issues(batch_summary) == issues
