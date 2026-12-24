"""结构完整性：把本算法的报告翻成统一检查项 Item（edc.algorithms.base）；各算法共用的规则在 data_quality/shared/verdicts.py。"""
from edc.algorithms.base import EXCLUDE


GUIDE = '缺少必需相机、必需通道、标定无效或录制时长过短：请核对数据源是否完整录齐对应话题、标定参数是否有效，或确认数据是否未录完即中断。'  # Shown above this algorithm's problems in the report.


def _camera_display(check, labels):
    """Show configured topic pattern or sensor_id without Chinese label remapping."""
    sensor = str(check.get('sensor_id') or '未知相机')
    modality = str(check.get('modality') or '')
    patterns = [str(p) for p in (check.get('configured_patterns') or []) if p]
    name = patterns[0] if patterns else sensor
    if patterns and sensor and sensor != name:
        extra = f'，{modality}' if modality and modality != 'rgb' else ''
        return f'{name}（{sensor}{extra}）'
    return f'{name}（{modality}）' if modality and modality != 'rgb' else name


def _short_list(items, unit=''):
    if not items:
        return ''
    if len(items) == 1:
        return items[0]
    return f'{items[0]}等 {len(items)} {unit}'.strip()


def _pairing_text(pairs, *, mark_nonfatal=False):
    if not isinstance(pairs, dict):
        return ''
    pair_rows = pairs.get('pairs') or []
    bad = [p for p in pair_rows if not p.get('paired')]
    suffix = '（非致命，仅扣分）' if mark_nonfatal else '，扣分'
    if bad:
        unwritten = sum(not p.get('camera_info') for p in bad)
        missing = len(bad) - unwritten
        parts = [p for p in (
            f'{unwritten} 路相机没写 info（内参）' if unwritten else '',
            f'{missing} 路写了 info 但数据里没有' if missing else '',
        ) if p]
        return '相机配对：' + '，'.join(parts) + suffix
    orphans = pairs.get('orphan_images') or []
    if orphans:
        return f'相机配对：{len(orphans)} 路相机未找到配对的 camera_info' + suffix
    return ''


def _analyze_structure(report, labels):
    """Return (fatal_reasons, nonfatal_reasons, short_fatal_notes) in severity order."""
    fatal, nonfatal, short_fatal = [], [], []

    short = report.get('too_short')
    if isinstance(short, dict) and short.get('seconds') is not None:
        min_s = short.get('min_duration_s')
        if min_s is not None:
            fatal.append(f"数据太短：只有 {short['seconds']:.1f} 秒，本机型要求至少 {min_s:g} 秒")
        else:
            fatal.append(f"数据太短：只有 {short['seconds']:.1f} 秒")
        short_fatal.append(f"数据太短（{short['seconds']:.1f} 秒）")

    structure = report.get('structure')
    if not isinstance(structure, dict):
        return fatal, nonfatal, short_fatal

    fi = structure.get('file_integrity') or {}
    if fi.get('exists') is False:
        fatal.append('文件不存在')
        short_fatal.append('文件不存在')
    elif fi.get('readable') is False:
        fatal.append('文件不可读')
        short_fatal.append('文件不可读')
    elif fi.get('format') == 'unknown':
        nonfatal.append('文件格式无法识别')

    cs = structure.get('camera_configuration') or {}
    checks = cs.get('checks') or []
    missing_cams = [_camera_display(c, labels) for c in checks if c.get('status') == 'missing']
    empty_cams = [_camera_display(c, labels) for c in checks if c.get('status') == 'empty']
    mismatch_cams = [_camera_display(c, labels) for c in checks if c.get('status') == 'modality_mismatch']
    unmapped_cams = [_camera_display(c, labels) for c in checks if c.get('status') == 'unmapped']

    if missing_cams:
        fatal.append('缺少必需相机：' + '、'.join(missing_cams))
        short_fatal.append('缺' + _short_list(missing_cams, '路相机'))
    if empty_cams:
        fatal.append('必需相机无数据：' + '、'.join(empty_cams))
        short_fatal.append('相机无数据：' + _short_list(empty_cams, '路'))
    if mismatch_cams:
        fatal.append('必需相机模态不匹配：' + '、'.join(mismatch_cams))
        short_fatal.append('相机模态不匹配：' + _short_list(mismatch_cams, '路'))
    if unmapped_cams:
        nonfatal.append('必需相机未完成通道映射：' + '、'.join(unmapped_cams))
    elif cs and cs.get('evaluated') is False:
        nonfatal.append(cs.get('reason') or '未配置相机要求，未评估')

    topics = structure.get('topics') or {}
    missing_topics = [str(t) for t in (topics.get('missing_required') or [])]
    empty_topics = [str(t) for t in (topics.get('empty_topics') or [])]
    if missing_topics:
        fatal.append('缺少必需通道：' + '、'.join(missing_topics))
        short_fatal.append('缺必需通道：' + _short_list(missing_topics, '个'))
    if empty_topics:
        nonfatal.append('空通道：' + '、'.join(empty_topics))

    cal = structure.get('calibration') or {}
    if cal.get('configured') and cal.get('severity') == 'error':
        source = str(cal.get('source') or '标定话题')
        status = cal.get('status')
        if status == 'missing_topic':
            fatal.append(cal.get('reason') or f'缺少标定话题：{source}')
            short_fatal.append(f'缺标定话题（{source}）')
        elif status == 'empty':
            fatal.append(cal.get('reason') or f'标定话题无消息：{source}')
            short_fatal.append(f'标定无消息（{source}）')
        elif status == 'decode_error':
            fatal.append(cal.get('reason') or f'标定消息解码失败（{source}）')
            short_fatal.append(f'标定解码失败（{source}）')
        else:
            fatal.append(cal.get('reason') or f'标定无效（{source}）')
            failed = list(cal.get('failed_fields') or [])
            other_bad = list(dict.fromkeys([
                *(cal.get('missing_fields') or []),
                *(cal.get('invalid_type_fields') or []),
            ]))
            if failed and not other_bad:
                from edc.algorithms.data_quality.algorithms.Structure_Check.structure_check import _calibration_field_label
                names = list(dict.fromkeys(_calibration_field_label(f) for f in failed))
                short_fatal.append(f'{"、".join(names)}未标定')
            else:
                bad_fields = list(dict.fromkeys([*failed, *other_bad]))
                short_fatal.append(f'标定无效（{"、".join(bad_fields)}）' if bad_fields else f'标定无效（{source}）')

    pairing = _pairing_text(structure.get('camera_pairs'), mark_nonfatal=True)
    if pairing:
        nonfatal.append(pairing)

    return fatal, nonfatal, short_fatal


def explain(report, labels):
    """Structured plain-language explanation: fatal issues first, non-fatal pairing marked clearly."""
    fatal, nonfatal, _ = _analyze_structure(report, labels)
    parts = fatal + nonfatal
    return '；'.join(dict.fromkeys(p for p in parts if p))


def note(reports, items, labels, common):
    """Cell note: show fatal exclusion cause only when excluded; never mislead with non-fatal pairing note."""
    if any(i.verdict == EXCLUDE for i in items):
        short_notes = []
        for report in reports:
            _, _, short_fatal = _analyze_structure(report, labels)
            short_notes.extend(short_fatal)
        short_notes = list(dict.fromkeys(short_notes))
        if short_notes:
            return '；'.join(filter(None, [common, *short_notes]))
        return common

    pair_notes = []
    for report in reports:
        pairs = (report.get('structure') or {}).get('camera_pairs')
        text = _pairing_text(pairs, mark_nonfatal=False)
        if text:
            pair_notes.append(text)
    pair_notes = list(dict.fromkeys(pair_notes))
    if pair_notes:
        return '；'.join(filter(None, [common, *pair_notes]))
    return common
