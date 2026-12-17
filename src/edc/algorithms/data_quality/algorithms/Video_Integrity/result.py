"""视频完整性：把本算法的报告翻成统一检查项 Item（edc.algorithms.base）；各算法共用的规则在 data_quality/shared/verdicts.py。"""
import re

from edc.algorithms.data_quality.shared.verdicts import frames_only, rel_span, report_start_time

GUIDE = ('默认每 5 帧抽 1 帧检查画面。某一类问题（如模糊、遮挡）占抽检帧的 30% 及以上判排除；不到 30% 保留问题帧数与占比。'
         '镜头污渍另均匀抽 30 帧，达到暗度阈值判复核，附红框证据图；暗度不参与视频综合分。')


QUALITY = {'black_ratio': '黑屏', 'white_ratio': '白屏', 'garbled_ratio': '花屏', 'freeze_ratio': '画面冻结',
           'occlusion_ratio': '遮挡', 'blur_ratio': '模糊', 'overexpo_ratio': '过曝', 'underexpo_ratio': '欠曝',
           'color_anomaly_ratio': '偏色'}


def _freeze_locations(report, quality):
    start_s = report_start_time(report)
    review_segs = (report.get('freeze_motion_review') or {}).get('segments') or []
    spans = []
    for seg in review_segs:
        tr = seg.get('time_range_s')
        if isinstance(tr, (list, tuple)) and len(tr) == 2:
            spans.append(rel_span(tr[0], tr[1], start_s))
    if not spans:
        fsegs = quality.get('freeze_segments') or []
        fps = (report.get('video_info') or {}).get('fps') or quality.get('fps')
        for seg in fsegs[:3]:
            a, b = seg.get('start'), seg.get('end')
            if a is None or b is None:
                continue
            if isinstance(fps, (int, float)) and fps > 0:
                spans.append(f'第 {float(a) / fps:.1f}–{float(b) / fps:.1f} 秒')
            else:
                spans.append(f'第 {int(a) + 1}–{int(b) + 1} 帧')
    if not spans:
        return ''
    shown = '、'.join(spans[:3])
    total_segs = len(review_segs) or len(quality.get('freeze_segments') or [])
    more = f' 等 {total_segs} 段' if total_segs > 3 else ''
    return f'（出现在 {shown}{more}）'


def _clean_fq_reason(text):
    text = str(text or '')
    text = re.sub(r'\s*\((?:BBD\+强梯度|xxhash,?\s*|积分图平坦网格|VoL中位=[^)]*|均值[^)]*|通道差[^)]*)\)', '', text)
    return text.strip()


def frame_counts(report):
    """'抽检 173 帧（每 5 帧抽 1）中：模糊 16 帧（9.2%）' from the frame check, or '' if no bad frame."""
    quality = report.get('frame_quality') or {}
    total = quality.get('total_frames') or 0
    bad = []
    for k in QUALITY:
        ratio = quality.get(k) or 0
        if ratio <= 0:
            continue
        pct = f'{ratio:.1%}' if ratio < 0.1 else f'{ratio:.0%}'
        if k == 'freeze_ratio':
            frames = quality.get('freeze_frames', 0)
            loc = _freeze_locations(report, quality)
            bad.append(f'{QUALITY[k]} {frames} 帧（{pct}）{loc}' if frames else f'{QUALITY[k]} {pct}{loc}')
        elif total:
            bad.append(f'{QUALITY[k]} {round(ratio * total)} 帧（{pct}）')
        else:
            bad.append(f'{QUALITY[k]} {pct}')
    step = (quality.get('sampling') or {}).get('sample_step')
    head = f'抽检 {total} 帧（每 {step} 帧抽 1）中：' if total and step else '画面问题帧：'
    return head + '，'.join(bad) if bad else ''


def explain(report, labels):
    fq_reasons = [_clean_fq_reason(r) for r in ((report.get('frame_quality') or {}).get('reasons') or [])]
    frame_reason = frame_counts(report) or '；'.join(filter(None, fq_reasons))
    smudge_reason = '；'.join((report.get('lens_smudge') or {}).get('reasons') or [])
    return '；'.join(filter(None, [frame_reason, smudge_reason]))


def target(report, labels):
    return report.get('input_channel') or ''


def note(reports, items, labels, common):
    if any(frames_only(r) for r in reports):
        from edc.algorithms.data_quality.algorithms.Video_Integrity.inputs import VIDEO_STREAM_NOTE
        text = VIDEO_STREAM_NOTE if any(r.get('video_stream') for r in reports) else '逐帧图片，无视频容器可查'
        common += ('（' if common else '') + text + ('）' if common else '')
    flagged = [f'{i.target} {frame_counts(r)}' for r, i in zip(reports, items) if i.verdict == 'PASS' and frame_counts(r)]
    return common + ('；通过但有问题帧：' + '；'.join(flagged) if flagged else '')
