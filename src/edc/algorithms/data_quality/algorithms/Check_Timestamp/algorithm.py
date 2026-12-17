"""时间戳对齐：框架怎么调用这项检查（时钟平移、评分标准在这里，检查方法在 method.py）。"""
from edc.algorithms.data_quality.adapters.cpu import BuiltinAlgorithm, capabilities
from edc.algorithms.data_quality.shared.clock import clock_diagnosis, clock_shift, derived_copies, shift_note
from edc.algorithms.data_quality.shared.pause_windows import align_declared_pause_windows
from edc.algorithms.data_quality.shared.timing_scope import available_summary, recorded_timelines


def shared_row_timeline(episode):
    """True when every timed channel uses the one stored row time (e.g. an export already aligned frame by
    frame): there is no independent channel time to align, only the row intervals themselves."""
    timed = [c for c in episode.channels.values() if c.timestamps]
    return bool(timed) and all((c.time_evidence or {}).get('timeline_scope') == 'shared_dataset_rows' for c in timed)


def shared_row_intervals(episode, max_gap_s, cadence):
    """Check_Timestamp on a shared row timeline (per-robot `shared_row_max_gap_s`): rows must go forward and
    no interval may exceed the limit; a longer interval is a jump in every channel and video at once."""
    import numpy as np
    if not np.isfinite(max_gap_s) or max_gap_s <= 0:
        raise ValueError('shared_row_max_gap_s must be a positive number of seconds')
    channel = next(c for c in episode.channels.values() if c.timestamps)
    times = np.asarray(channel.timestamps, dtype=float)
    dt = np.diff(times)
    bad = np.flatnonzero(~(dt > 0) | (dt > max_gap_s))
    events = [{'row': int(i + 1), 'time_s': float(times[i]), 'interval_s': float(dt[i]),
               'type': 'gap' if dt[i] > max_gap_s else 'not_forward'} for i in bad]
    median = float(np.median(dt)) if len(dt) else None
    reasons = ([f'所有数据和画面共用一条行时间（导出时已逐帧对齐），只检查行间隔：中位数 {median * 1000:.0f} 毫秒，'
                f'没有超过 {max_gap_s:g} 秒的空档'] if not events else
               [f'行时间有 {sum(e["type"] == "gap" for e in events)} 处空档（超过 {max_gap_s:g} 秒）、'
                f'{sum(e["type"] == "not_forward" for e in events)} 处不前进；空档处所有数据和画面一起跳过']) if len(dt) else ['只有一行']
    return {'score': None, 'passed': not events, 'verdict': 'NEEDS_REVIEW' if events else 'ACCEPTABLE',
            'assessment_complete': True, 'method_version': 'shared_row_intervals_v1',
            'start_time_s': float(times[0]) if len(times) else None,
            'shared_row_intervals': {'channel': channel.name, 'rows': int(len(times)), 'max_gap_s': max_gap_s,
                                     'start_time_s': float(times[0]) if len(times) else None,
                                     'median_interval_s': median, 'largest_interval_s': float(dt.max()) if len(dt) else None,
                                     'events': events[:50], 'event_count': len(events)},
            'review_candidates': [{'type': e['type'], 'time_s': e['time_s'], 'interval_s': e['interval_s']}
                                  for e in events[:50]],
            'cadence': cadence, 'cross_channel_alignment': {'status': 'not_applicable',
                'reason': 'All channels share one stored row timeline; there is no independent channel time to align'},
            'reasons': reasons}


# Check_Timestamp's own command-line options (method.py argparse); values from timestamp_standard.
TIMESTAMP_SCORING = {'absolute_error_floor_ms': 'DEFAULT_ABSOLUTE_ERROR_FLOOR_MS',
                     'dt_cv_no_penalty': 'DEFAULT_DT_CV_NO_PENALTY', 'dt_cv_zero': 'DEFAULT_DT_CV_ZERO',
                     'long_gap_ratio_warning': 'DEFAULT_LONG_GAP_RATIO_WARNING',
                     'long_gap_ratio_zero': 'DEFAULT_LONG_GAP_RATIO_ZERO', 'iou_threshold': 'DEFAULT_IOU_THRESHOLD'}


def timestamp_standard(episode):
    """所有机型统一的时间戳评分标准：对齐误差的尺子取彩色／深度相机帧间隔最慢一路的 0.495 倍
    （深度与彩色同帧的机型按较慢的那路取尺子，不再只按最快彩色相机一帧的 1/3）；
    消息间隔的变异系数 1.5 起扣分、3.0 扣满（普通电脑录包、导出的调度抖动远高于旧的 0.3/0.6 口径）。"""
    import numpy as np
    periods = [p for p in (float(np.median(np.diff(c.timestamps))) for c in episode.channels.values()
               if c.modality in ('rgb', 'depth') and c.timestamps is not None and len(c.timestamps) > 1) if p > 0]
    floor = {'absolute_error_floor_ms': round(max(periods) * 500 * 0.99, 3)} if periods else {}
    return {'dt_cv_no_penalty': 1.5, 'dt_cv_zero': 3.0, **floor}


class timestamp_scoring:
    """Run Check_Timestamp with per-robot values for its own CLI options; restored afterwards.

    method.assess builds its options from these module defaults at call time; the method file is unchanged.
    """
    def __init__(self, module, values):
        unknown = set(values or {}) - set(TIMESTAMP_SCORING)
        if unknown:
            raise ValueError(f'Unknown Check_Timestamp scoring option: {sorted(unknown)}')
        self.module, self.values, self.saved = module, values or {}, {}

    def __enter__(self):
        for key, value in self.values.items():
            name = TIMESTAMP_SCORING[key]
            self.saved[name] = getattr(self.module, name)
            setattr(self.module, name, float(value))

    def __exit__(self, *exc):
        for name, value in self.saved.items():
            setattr(self.module, name, value)


def _feedback_pose_streams(ep, shift=None):
    """提取所有可用的反馈末端位姿通道（换算为米，并与 ts_map 使用同一时钟平移），供跳帧双保险检查使用。"""
    import numpy as np
    unit_scale = {'m': 1.0, 'meter': 1.0, 'meters': 1.0, 'mm': 0.001, 'cm': 0.01}
    shift = shift or {}
    candidates = []
    for name, c in ep.channels.items():
        if c.modality != 'pose' or not c.value_available:
            continue
        if c.fields is None or 'position' not in c.fields:
            continue
        if c.timestamps is None or len(c.timestamps) < 2:
            continue
        if c.time_source not in {'acquisition', 'container'}:
            continue
        try:
            spec = c.field_spec('position') or {}
        except Exception:
            spec = {}
        kind = spec.get('source_kind') or getattr(c, 'source_kind', None) or 'unknown'
        if kind == 'command':
            continue
        candidates.append((name, c, kind, spec))
    feedback = [item for item in candidates if item[2] == 'feedback']
    chosen = feedback or candidates
    streams = {}
    for name, c, _, spec in chosen:
        unit = spec.get('unit') or getattr(c, 'unit', None)
        scale = unit_scale.get(str(unit).lower()) if unit else None
        if scale is None:
            continue
        try:
            positions = np.asarray(ep.read_signal(name, 'position'), dtype=float)
        except Exception:
            continue
        if positions.ndim != 2 or positions.shape[1] != 3 or len(positions) != len(c.timestamps):
            continue
        offset = 0.0
        raw_ch = ep.raw(name) if hasattr(ep, 'raw') else None
        for key in (name, (c.selection or {}).get('channel'),
                    getattr(raw_ch, 'source', None), getattr(c, 'source', None)):
            if key and key in shift:
                offset = float(shift[key])
                break
        ts_shifted = [float(t) + offset for t in c.timestamps]
        streams[name] = {
            'side': getattr(c, 'side', 'unknown'),
            'timestamps': ts_shifted,
            'positions_m': positions * scale,
        }
    return streams


def alignment(ep, module, shift=None, drop=(), diagnosis=None, **params):
    """跨路对齐：取各路时间轴（先平移时钟、去掉派生副本）交给 method.assess，再记下哪些通道参与、哪些没参与。"""
    ts_map, excluded, unavailable = recorded_timelines(ep, shift, drop)
    if unavailable:
        from edc.data.readers.base import make_ir_report
        return make_ir_report('时间戳对齐质量', 'check_timestamp', unavailable)
    cameras = {n for n in ts_map if getattr(ep.raw(n), 'modality', None) in {'image', 'rgb'}}
    pose_streams = _feedback_pose_streams(ep, shift)
    meta = getattr(ep, 'metadata', None) or {}
    raw_windows = meta.get('declared_pause_windows') if 'declared_pause_windows' in meta else meta.get('subtask_switches')
    declared_pause_windows = align_declared_pause_windows(raw_windows, diagnosis)
    max_pause_s = params.pop('max_pause_s', None)
    if max_pause_s is not None:
        params['max_pause_ms'] = float(max_pause_s) * 1000.0
    result = module.assess(ts_map, cameras, ep.format, available_summary(ep),
                           frames_at=getattr(ep, "frames_at", None),
                           declared_pause_windows=declared_pause_windows,
                           pose_streams=pose_streams, **params)
    result['excluded_topics'] = excluded
    if excluded:
        result.setdefault('reasons', []).append(
            f"{len(excluded)} 个非采样 metadata/文本通道未参与评分，详见 excluded_topics。")
    result['timestamp_scope'] = {'included_topics': sorted(ts_map), 'metadata_in_score': False,
        'time_sources': {n: getattr(ep.raw(n), 'time_source', 'unknown') for n in ts_map}}
    result['method_version'] = 'timestamp_sampled_stream_pause_v3'
    return result


class Algorithm(BuiltinAlgorithm):
    name = '时间戳对齐'
    version = 'ir-adapter-25'
    inputs = ('timestamps',)
    timed = True
    descriptions = ('已有、单位明确的记录时间可逐路观察间隔；公共行时间只表示公共行节奏。',
                    '跨通道对齐评分另需独立时间轴、共同 clock、有效时间以及相机参考。')
    parameters = {'shared_row_max_gap_s': {'type': 'number', 'exclusiveMinimum': 0,
        'description': '所有通道共用一条行时间（导出时已逐帧对齐）时，相邻两行最多相隔多少秒；超过算空档、进复核。不填按中位行间隔的 3 倍'},
        'pause_jump_threshold_m': {'type': 'number', 'exclusiveMinimum': 0, 'default': 0.03,
            'description': '相机空档前后机械臂末端物理位移阈值（米，默认 0.03 米），与画面像素差阈值构成 OR 联合判据'},
        'pause_jump_image_frac': {'type': 'number', 'exclusiveMinimum': 0, 'maximum': 1, 'default': 0.26,
            'description': '相机空档前后两帧在 160×120 灰度图中差值超过 25 的像素占比；超过此阈值判画面跳变'},
        'max_pause_s': {'type': 'number', 'exclusiveMinimum': 0, 'default': 3.0,
            'description': '允许的最长停顿/断流上限（秒），超过此上限（含声明停顿区间超限）直接判不合格；默认 3.0 秒'}}

    def available(self, episode, params):
        if 'multi_timestamps' not in capabilities(episode) or not any(
                c.modality == 'rgb' and c.timestamps for c in episode.channels.values()):
            return {'availability': 'partial', 'scope': 'single_timeline_observation',
                    'inputs': [{'channel': c.name, 'time_source': c.time_source, 'clock': c.clock}
                               for c in episode.channels.values()],
                    'reason': '可观察现有单路或公共行时间的间隔；缺少独立时间轴、共同 clock 或相机参考，跨通道对齐不评估。'}

    def assess(self, ep, params, context):
        module = self.method()
        from edc.algorithms.data_quality.algorithms.Check_Timestamp.cadence import cadence_report
        cadence = cadence_report(ep)
        params = dict(params)
        row_gap = params.pop('shared_row_max_gap_s', None)
        if shared_row_timeline(ep):
            if row_gap is None:  # Default: a gap is an interval over 3 times the median row interval.
                import numpy as np
                times = np.asarray(next(c for c in ep.channels.values() if c.timestamps).timestamps, float)
                steps = np.diff(times)
                row_gap = 3 * float(np.median(steps[steps > 0])) if (steps > 0).any() else 1.0
            return shared_row_intervals(ep, float(row_gap), cadence)
        has_camera = any(c.modality == 'rgb' and c.timestamps and
                         c.time_source in {'acquisition', 'container'} for c in ep.channels.values())
        invalid = any(row.get('backward_interval_count', 0) or
                      (row['status'] == 'missing_input' and row.get('time_source') in {'container', 'acquisition'})
                      for row in cadence['channels'])
        if 'multi_timestamps' not in capabilities(ep) or not has_camera or invalid:
            return {'score': None, 'passed': None, 'verdict': 'OBSERVATION',
                    'assessment_complete': False, 'cadence': cadence,
                    'cross_channel_alignment': {'status': 'missing_input',
                        'reason': 'Invalid timeline' if invalid else 'Common clock and camera reference not confirmed'},
                    'reasons': ['已逐路检查记录时间间隔；无效时间轴、共同 clock 或参考条件不足时不计算跨路得分'],
                    'method_version': 'native_cadence_with_clock_gate_v1'}
        diagnosis = clock_diagnosis(ep, [c.name for c in ep.channels.values()
            if c.time_source == 'acquisition' and c.clock and c.timestamps])
        # A fixed clock offset is already judged by Sync_Check; shift it out and judge the
        # alignment itself. A moving offset cannot be shifted out, so it is judged as recorded.
        shift = clock_shift(ep, diagnosis) if (diagnosis['salvage'] or {}).get('status') == 'fixed_offset' else {}
        params = dict(params)
        scoring = timestamp_standard(ep)  # 所有机型统一的评分标准，yaml 里不写
        drop = derived_copies(ep)
        with timestamp_scoring(module, scoring):
            result = alignment(ep, module, shift, drop, diagnosis=diagnosis, **params)
        result['cadence'] = cadence
        result['clock_diagnosis'] = diagnosis
        if scoring:
            result['scoring_overrides'] = dict(scoring)
        if drop:
            result['derived_copies_not_scored'] = drop
        if shift:
            result['clock_shift_s'] = shift
            result['reasons'] = [f'时钟有固定偏差（见采集同步），{shift_note(shift)}后再评价对齐'] + (result.get('reasons') or [])
        else:
            result['reasons'] = (result.get('reasons') or []) + diagnosis['notes']
        result['cross_channel_alignment'] = {'status': 'evaluated',
            'time_source': next(c.time_source for c in ep.channels.values() if c.timestamps),
            'establishes_acquisition_sync': False}
        return result
