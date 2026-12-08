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
    # 明确点出缺失的胸前相机与 sensor_id，绝不再出现截断 JSON
    assert '胸前相机（chest）' in item['reason']
    assert '[{"sensor_id"' not in item['reason']
    assert '非致命，仅扣分' in item['reason']
    # 单元格（排除标签下方）只显示致命原因，不显示非致命的“相机配对：5 路相机没写 info”
    assert '缺胸前相机（chest）' in note
    assert '没写 info' not in note
    assert '相机配对' not in note

    # 渲染到 HTML 时，表格里排除标签旁显示“缺胸前相机（chest）”，Summary 也用白话点出缺失胸前相机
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
    assert '缺胸前相机（chest）' in html
    assert '[{"sensor_id"' not in html
    # 排除单元格中不会出现“相机配对：5 路相机没写 info”
    td_match = re.search(r'<td title="[^"]*"><span class="chip bad"[^>]*>排除</span><small>(.*?)</small></td>', html)
    assert td_match is not None
    assert '缺胸前相机（chest）' in td_match.group(1)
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
    # result.py explain() 列出全部异常通道（含中文名、原通道名、未解释次数、中位间隔、最大间隔）
    assert '左手腕相机（/cam_l/rgb）' in reason
    assert '头部相机（/cam_h/rgb）' in reason
    assert '右手腕相机（/cam_r/rgb）' in reason
    assert '未解释 14/14 次' in reason
    assert '中位间隔 33.0 ms' in reason
    assert '最大间隔 250.0 ms' in reason
    # 3 路异常时，单元格 note 精简点名最严重的 2 路 + “等 3 路”
    assert note == '周期性丢帧：左手腕相机、头部相机等 3 路'


def test_root_cause_periodic_drop_single_channel_note():
    ts_map = {
        '/cam_l/rgb': _periodic_timeline(step_s=0.033, gap_s=0.24, every=4, repeats=12),
        '/arm/joints': [i * 0.01 for i in range(500)],
    }
    emitted = emit('Root_Cause', root_assess(ts_map), {'/cam_l/rgb': '左手腕相机'})
    assert emitted['edc_note'] == '周期性丢帧：左手腕相机（未解释 12 次，最大 240 ms）'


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
    assert '时间戳对齐 69.1 分（17 路平均，头部相机最差 35 分）' in html
    assert '其他每一路都拿来和头部相机对比打分，头部相机自己只看节奏、比其他路差时才计入平均…' not in html
    assert '跨通道长间隔（49 次，最大 2200 ms）' in html
    assert '左臂关节等 2 项疑似数值冻结（最长 15.1 秒）' in html
    # 批量清单里同一条存在 >=2 项问题时，改为竖列编号列表而不是纯分号拼接
    assert '<ol class="cause-list"><li>' in html

    # 单条存在 >=2 项问题时，顶部 Summary 也用竖列编号列表逐行展示
    single_html = page(
        [bags[1]],
        {'robot': 'x1pro', 'inputs': '/data/b', 'finished': '2026-12-08 13:48',
         'seconds': 2.0, 'jobs': 1, 'profile': 'x1pro.yaml'},
        algorithm_ids=['Check_Timestamp', 'Root_Cause', 'Numeric_Check'],
        title='批量质检报告',
    )
    assert '共发现 2 项问题：' in single_html
    assert '<ol class="summary-points"><li>' in single_html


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
    assert '首帧摆放检查：目标不唯一：装有水的杯子（符合描述的有 3 个）' in html
    assert '<script>' not in html
