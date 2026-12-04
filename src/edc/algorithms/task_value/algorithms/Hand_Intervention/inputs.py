"""Prepare RGB samples using EDC's declared frame and clock mappings."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import cv2
import numpy as np

from edc.execution.frames import inspect_frames

# 各路相机开始、结束录制本来就差零点几秒；首尾缺口不超过这个秒数不算没覆盖（缺口照样记在 input-mapping.json）
COVERAGE_TOLERANCE_SEC = 0.5


def read_view(episode, label, channel, selected, times, origin):
    """一路相机：顺序解码，取 selected 里的帧缩到 180 像素高，返回 [(秒, 图)]。"""
    rows = []
    with closing(episode.iter_frames(channel)) as iterator:
        for frame in iterator:
            i = frame['index']
            if i not in selected:
                continue
            image = np.asarray(frame['image'])
            if image.dtype.kind == 'f' and np.isfinite(image).all() and image.min() >= 0 and image.max() <= 1:
                image = np.rint(image * 255).astype(np.uint8)
            if image.dtype != np.uint8 or image.ndim != 3 or image.shape[2] != 3:
                raise ValueError(f'{label}/{i}: expected RGB uint8 or normalized RGB floats')
            h, w = image.shape[:2]
            rows.append((float(times[i] - origin), cv2.resize(image, (max(1, round(w * 180 / h)), 180),
                                                             interpolation=cv2.INTER_AREA)))
    if len(rows) != len(selected):
        raise ValueError(f'{label}: prepared source frames disappeared')
    return rows


def prepare(episode, views, fps, *, upstream=None):
    # Prefer the configured reference, but a single image cannot define a time axis.
    reference = next((label for label, name in views.items() if episode.channels[name].count >= 2), next(iter(views)))
    manifest = inspect_frames(episode, views, reference=reference, upstream=upstream)
    ref = manifest['views'][reference]
    source = ref['source_timestamps']
    basis = 'source' if source is not None else 'playback'
    axis = source if source is not None else ref['playback_timestamps']
    limitations, axes = [], {}
    if axis is None:
        limitations.append('参考视角缺少可用时间轴，不能生成秒级事件区间')
    else:
        for label, row in manifest['views'].items():
            times = None
            if label == reference:
                times = axis
            elif source is not None and row['pairing_basis'] == 'nearest_recorded_time':
                times = row['mapped_timestamps']
            elif row['pairing_basis'] in {'declared_shared_rows', 'same_channel_identity'}:
                if (source is not None and row['clock'] == ref['clock'] and row['clock']
                        and row['source_timestamps'] is not None):
                    times = row['source_timestamps']
                else:
                    times = [None] * row['count']
                    for i, j in enumerate(row['reference_indices']):
                        if j is not None:
                            times[j] = axis[i]
            if times is None or any(t is None for t in times):
                limitations.append(f'{label} 缺少到参考视角的完整时间或逐帧映射')
                continue
            axes[label] = times
    frames, jobs = {}, {}
    if axes:
        origin = min(times[0] for times in axes.values())
        end = max(times[-1] for times in axes.values())
        for label, times in axes.items():
            row = manifest['views'][label]
            missing = []
            if times[0] > origin:
                missing.append([0.0, float(times[0] - origin)])
            if times[-1] < end:
                missing.append([float(times[-1] - origin), float(end - origin)])
            if any(b - a > COVERAGE_TOLERANCE_SEC for a, b in missing) or len(times) < 2:
                limitations.append(f'{label} 未覆盖完整事件时间范围')
            row['uncovered_intervals_sec'] = missing
            row['event_timestamps_sec'] = [float(t - origin) for t in times]
            selected, last = [], -1
            for i, t in enumerate(times):
                bucket = int((t - times[0]) * fps)
                if bucket > last or i == len(times) - 1:
                    selected.append(i)
                    last = bucket
            row['sampled_frame_indices'] = selected
            jobs[label] = (row['channel'], set(selected), times)
        # 几路相机各自顺序解码、彼此独立，放到线程里并行（解码在 C 里会释放 GIL）
        with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
            done = {label: pool.submit(read_view, episode, label, *job, origin) for label, job in jobs.items()}
        frames = {label: done[label].result() for label in jobs}
        manifest.update(event_time_basis=basis, event_time_origin=float(origin),
                        requested_interval_sec=[0.0, float(end - origin)])
    manifest['limitations'] = limitations
    manifest['coverage_complete'] = bool(frames) and not limitations
    return frames, manifest
