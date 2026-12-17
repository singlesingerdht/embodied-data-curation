"""数值检查：把本算法的报告翻成统一检查项 Item（edc.algorithms.base）；各算法共用的规则在 data_quality/shared/verdicts.py。"""
from edc.algorithms.data_quality.shared.verdicts import SIDE, rel_span, rel_time, report_start_time


GUIDE = '在回放工具里跳到所列时刻（相对录包开头的秒数）看手臂。速度超限：确实在快速运动就放过，只有一两帧突然跳变则是数据毛刺。数值连续不变：持续很久且画面里手臂在动才是冻结。关节读数卡住判“可救”：整条手臂关节读数不变、但末端位置和画面在动，是关节数据没更新；末端位姿是对的，可以用逆运动学从末端位姿反算出这段关节角。'  # Shown above this algorithm's problems in the report.


def _format_nonfinite(report):
    count = int(report.get('nonfinite_count') or 0)
    if count <= 0:
        return ''
    shape = report.get('shape') or []
    rows_txt = f'（共 {shape[0]} 行）' if shape else ''
    parts = []
    if report.get('nan_count'):
        parts.append(f"{report['nan_count']} 个 NaN")
    inf_cnt = int(report.get('posinf_count') or 0) + int(report.get('neginf_count') or 0)
    if inf_cnt:
        parts.append(f'{inf_cnt} 个 Inf')
    kind_txt = '、'.join(parts) or f'{count} 个非有限值'
    examples = report.get('nonfinite_examples') or []
    where = ''
    if examples:
        first_idx = examples[0].get('indices') or []
        if first_idx:
            where = f'，最早出现在第 {int(first_idx[0]) + 1} 行'
    return f'数值包含 {kind_txt}{rows_txt}{where}，无法用于训练'


def _format_numeric_method_events(report, start_s=None):
    numeric = report.get('numeric') or {}
    parts = []

    joint = numeric.get('joint') or {}
    for e in joint.get('events') or []:
        kind = e.get('type')
        if kind == 'joint_range':
            parts.append(f"第 {int(e.get('joint', 0)) + 1} 关节有 {e.get('count', 0)} 行超出关节限位")
        elif kind == 'joint_jump':
            cnt = int(e.get('count', 0))
            examples = e.get('examples') or []
            if examples:
                ordered = sorted(
                    examples,
                    key=lambda ex: (-float(ex.get('absolute_difference') or 0.0), int(ex.get('current_row') or 0)),
                )
                shown = []
                for ex in ordered[:3]:
                    j_idx = int(ex.get('joint_index', 0)) + 1
                    diff = ex.get('absolute_difference')
                    diff_txt = f'跳变 {float(diff):.2f} rad' if isinstance(diff, (int, float)) else ''
                    row1 = int(ex['current_row']) + 1 if ex.get('current_row') is not None else None
                    t_txt = rel_time(ex.get('time_s'), start_s) if ex.get('time_s') is not None else ''
                    if t_txt and row1 is not None:
                        inner = f'{diff_txt}，第 {row1} 行' if diff_txt else f'第 {row1} 行'
                        shown.append(f'第 {j_idx} 关节 {t_txt}（{inner}）')
                    elif t_txt:
                        shown.append(f'第 {j_idx} 关节 {t_txt}' + (f'（{diff_txt}）' if diff_txt else ''))
                    elif row1 is not None:
                        shown.append(f'第 {j_idx} 关节 第 {row1} 行' + (f'（{diff_txt}）' if diff_txt else ''))
                    else:
                        shown.append(f'第 {j_idx} 关节' + (f'（{diff_txt}）' if diff_txt else ''))
                more = f'（另有 {cnt - len(shown)} 处）' if cnt > len(shown) else ''
                parts.append(f"关节相邻帧位置跳变超阈值 {cnt} 处：{'；'.join(shown)}{more}")
            else:
                parts.append(f"关节相邻帧位置跳变超阈值 {cnt} 处")
        elif kind == 'joint_step_peak':
            parts.append(f"关节相邻帧最大跳变 {e.get('max', '?')} rad，超过上限")
        elif kind == 'frequent_joint_steps':
            parts.append(f"关节相邻帧频繁大跳变（共 {e.get('count', 0)} 处）")
        elif kind == 'joint_nan':
            parts.append(f"关节数据含 {e.get('count', 0)} 个 NaN/Inf")

    cmd = numeric.get('cmd') or {}
    for e in cmd.get('events') or []:
        kind = e.get('type')
        if kind == 'cmd_nan':
            parts.append(f"控制指令含 {e.get('count', 0)} 个 NaN/Inf")
        elif kind == 'cmd_second_sample_difference':
            parts.append(f"控制指令相邻变化剧烈（二阶差超阈值 {e.get('count', 0)} 处）")
        elif kind:
            parts.append(f"控制指令异常 {e.get('count', 0)} 处")

    imu = numeric.get('imu') or {}
    for e in imu.get('events') or []:
        kind = e.get('type')
        if kind == 'imu_gyro_over':
            parts.append(f"IMU 角速度超限 {e.get('count', 0)} 帧")
        elif kind == 'imu_acc_over':
            parts.append(f"IMU 加速度超限 {e.get('count', 0)} 帧")
        elif kind == 'imu_gyro_bias':
            parts.append(f"IMU 静止段角速度存在零偏（持续 {e.get('frames', 0)} 帧）")
        elif kind == 'imu_acc_bias':
            parts.append(f"IMU 静止段加速度存在零偏（持续 {e.get('frames', 0)} 帧）")

    pose = numeric.get('pose_freeze') or {}
    if pose.get('has_freeze') and not report.get('short_pose_holds'):
        segs = pose.get('segments') or []
        cnt = int(pose.get('freeze_count') or len(segs))
        max_len = max((int(s.get('length', 0)) for s in segs), default=0)
        len_txt = f'（最长连续 {max_len} 帧）' if max_len else ''
        parts.append(f'末端位姿连续多帧读数完全不变，共 {cnt} 段{len_txt}')

    return parts


def explain(report, labels):
    if report.get('adapter_check') == 'whole_arm_idle':
        info = report.get('whole_arm_idle') or {}
        violations = info.get('violations') or []
        if not violations:
            return ''
        pos_label = {'mid': '任务中途', 'start': '开头', 'end': '结尾', 'edge': '首尾'}
        arm_word = '双臂与夹爪' if (info.get('arms_checked') or 0) >= 2 else '机械臂与夹爪'
        start_s = report_start_time(report)
        shown_parts = []
        for v in violations[:3]:
            if v.get('offset_start_s') is not None:
                o0 = float(v['offset_start_s'])
                o1 = float(v['offset_end_s']) if v.get('offset_end_s') is not None else o0 + float(v['duration_s'])
                span_txt = f'第 {o0:.1f}–{o1:.1f} 秒'
            else:
                span_txt = rel_span(v.get('start_time_s'), v.get('end_time_s'), start_s)
            gap_s = float(v.get('pause_gap_s') or 0.0)
            gap_note = f'已扣除 {gap_s:.1f} 秒停录空档，' if gap_s >= 0.05 else ''
            shown_parts.append(
                f"{span_txt}（{pos_label.get(v.get('position'), '任务中途')}）"
                f"连续静止 {v['duration_s']:.1f} 秒（{gap_note}超过 {v['limit_s']:g} 秒上限）"
            )
        shown = '；'.join(shown_parts)
        more = f'（另有 {len(violations) - 3} 段）' if len(violations) > 3 else ''
        return f'全臂长时静止：{shown}{more}，{arm_word}在此期间均未明显运动'

    start_s = report_start_time(report)
    parts = []

    nf = _format_nonfinite(report)
    if nf:
        parts.append(nf)

    def events(kind):
        return [e for c in report.get('review_candidates') or [] for e in c.get('events') or [] if e.get('type') == kind]

    outside = next((c for c in report.get('supplemental_checks') or []
                    if c.get('id') == 'declared_range' and c.get('verdict') == 'DO_NOT_USE'), None)
    if outside:
        low, high = outside['threshold']
        shown = '；'.join(f"第 {e['component_index'] + 1} 个数 {e['rows']} 行，最远 {e['value']:g}" for e in outside['events'][:3])
        parts.append(f"{outside['rows_over']}/{outside['rows']} 行超出 yaml 写的范围 [{low:g}, {high:g}]（{shown}）")

    stuck = events('joint_stuck_while_pose_moves')
    if stuck:
        stuck.sort(key=lambda e: -e['duration_s'])
        channel = report.get('input_channel', '')
        arm = SIDE.get(report.get('side') or (channel.split('/')[2] if channel.count('/') >= 3 else ''), '手臂')
        shown = '；'.join(
            f"{rel_time(e.get('start_time_s'), start_s)}起 {e['duration_s']:.1f} 秒读数不变，其中 "
            f"{e.get('pose_moving_s', e['duration_s']):.1f} 秒末端确实在动（最远 {e['pose_move_m'] * 100:.0f} cm）"
            + ('，一直到数据结尾' if e.get('reaches_end') else '')
            for e in stuck[:3]
        )
        parts.append(
            f'{arm}关节读数卡住：关节读数一个都没变，但{arm}末端在动（{shown}）。'
            '这段时间关节数据没有更新，末端位置、姿态和画面是对的'
        )

    fast = events('joint_velocity_over_limit')
    if fast:
        fast.sort(key=lambda e: -abs(e['peak_value']))
        shown = '；'.join(
            f"第 {e['component_index'] + 1} 关节"
            + (f" {rel_time(e.get('start_time_s'), start_s)}起 {e['duration_s']:.2f} 秒" if e.get('start_time_s') is not None else '')
            + f"，峰值 {abs(e['peak_value']):.2f}"
            + (f"（上限 {e['limit']:g}）" if len({x['limit'] for x in fast}) > 1 else '')
            for e in fast[:3]
        )
        more = f'（另有 {len(fast) - 3} 段）' if len(fast) > 3 else ''
        limits = sorted({e['limit'] for e in fast})
        parts.append(
            (f"{len(fast)} 段速度超过 {limits[0]:g} rad/s：" if len(limits) == 1 else
             f"{len(fast)} 段速度超过本关节上限（rad/s）：") + f"{shown}{more}"
        )

    frozen = events('constant_after_motion_candidate')
    if frozen:
        frozen.sort(key=lambda e: -(e.get('duration_s') or 0))
        part = '分量' if report.get('input_channel', '').startswith('imu') else '关节'
        shown = '；'.join(
            f"第 {e['component_index'] + 1} {part}"
            + (f" {rel_time(e.get('start_time_s'), start_s)}起 {e['duration_s'] * 1000:.0f} 毫秒" if e.get('start_time_s') is not None else '')
            + f"（{e['sample_count']} 个样本）"
            for e in frozen[:3]
        )
        more = f'（另有 {len(frozen) - 3} 处）' if len(frozen) > 3 else ''
        parts.append(f'{len(frozen)} 处“动过之后数值连续不变”（可能是冻结，也可能只是正常停住）：{shown}{more}')

    if not parts:
        parts.extend(_format_numeric_method_events(report, start_s=start_s))

    return '；'.join(parts)


def target(report, labels):
    """Keep raw topic name + field (e.g. /left_arm/joint_states.position); whole_arm_idle stays readable."""
    if report.get('adapter_check') == 'whole_arm_idle':
        arms = (report.get('whole_arm_idle') or {}).get('arms_checked') or 0
        return '双臂长时静止' if arms >= 2 else '机械臂长时静止'
    src = (report.get('source_mapping') or {}).get('channel')
    channel = src or report.get('input_channel', '')
    field = (report.get('source_mapping') or {}).get('field') or report.get('input_field')
    if field and channel:
        return f'{channel}.{field}'
    return channel or ''


def note(reports, items, labels, common):
    return common
