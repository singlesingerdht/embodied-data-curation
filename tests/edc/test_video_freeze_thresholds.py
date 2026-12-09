"""Compression tolerance, duration boundaries and freeze-only decisions."""
from types import SimpleNamespace

import numpy as np
import pytest

from edc.algorithms.data_quality.algorithms.Video_Integrity.frame_quality import FrameQualityDetector
from edc.algorithms.data_quality.algorithms.Video_Integrity.inputs import assess
from edc.algorithms.data_quality.algorithms.Video_Integrity.scoring import build_video_integrity_module
from edc.data.ir.dataset import Channel


def image():
    import cv2
    gray = np.random.default_rng(17).integers(40, 180, (64, 80), dtype=np.uint8)
    gray = cv2.GaussianBlur(gray, (5, 5), 0)
    return np.repeat(gray[:, :, None], 3, axis=2)


def clip(hold, noisy=False):
    base = image()
    frames = [np.roll(base, i * 3, axis=1) for i in range(10)]
    rng = np.random.default_rng(9)
    for _ in range(hold):
        noise = (rng.random(base.shape[:2]) < .02).astype(np.uint8)
        frames.append(base + noise[:, :, None] if noisy else base.copy())
    frames += [np.roll(base, (i + 1) * 3, axis=1) for i in range(10)]
    return frames


def detect(frames, **params):
    return FrameQualityDetector(**params).detect_frames(
        ({'index': i, 'image': pixels} for i, pixels in enumerate(frames)), len(frames))


def test_small_pixel_changes_are_detected_and_zero_tolerance_remains_available():
    frames = clip(25, noisy=True)
    strict = detect(frames, freeze_diff_max=0)
    tolerant = detect(frames)
    assert strict['freeze_frames'] == 0
    assert tolerant['freeze_segments'] == [{'start': 10, 'end': 34, 'count': 24, 'frame_span': 25}]
    assert tolerant['verdict'] == 'DO_NOT_USE'


@pytest.mark.parametrize('hold, expected', [(14, 0), (15, 15), (16, 16)])
def test_exact_minimum_counts_frames_including_both_endpoints(hold, expected):
    assert detect(clip(hold))['freeze_frames'] == expected


def test_sampling_uses_observed_span_and_does_not_extrapolate():
    result = detect(clip(25), sample_step=5)
    assert result['freeze_segments'] == [{'start': 10, 'end': 30, 'count': 4, 'frame_span': 21}]
    assert result['freeze_frames'] == 21
    assert detect(clip(15), sample_step=5)['freeze_frames'] == 0


def test_slow_cumulative_drift_cannot_chain_near_equal_frames():
    base = image().astype(np.int16)
    ramp = np.arange(64 * 80).reshape(64, 80)
    frames = [(base + ((ramp + i * 640) // (64 * 80))[:, :, None]).astype(np.uint8)
              for i in range(80)]
    assert max(float(np.abs(b.astype(float) - a).mean()) for a, b in zip(frames, frames[1:])) < .35
    assert detect(frames, freeze_diff_max=.35)['freeze_frames'] == 0


def test_lossy_mpeg4_freeze_survives_encoding(tmp_path):
    import cv2
    path = tmp_path / 'compressed.mp4'
    frames = clip(95)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*'mp4v'), 25, (80, 64))
    assert writer.isOpened()
    for pixels in frames:
        writer.write(pixels[:, :, ::-1])
    writer.release()
    result = FrameQualityDetector().detect(path)
    assert result['freeze_frames'] >= 60
    assert result['verdict'] == 'DO_NOT_USE'


def test_static_scene_remains_a_candidate_without_claiming_capture_failure():
    result = detect([image()] * 40)
    assert result['freeze_frames'] == 40
    assert '候选' in next(r for r in result['reasons'] if '灰度' in r)


@pytest.mark.parametrize('held,total,excluded', [(29, 100, False), (30, 100, True), (31, 100, True)])
def test_existing_thirty_percent_exclusion_boundary(held, total, excluded):
    frames = clip(held)
    frames += [np.roll(image(), (i + 11) * 3, axis=1) for i in range(total - len(frames))]
    result = detect(frames)
    assert result['freeze_frames'] == held
    assert result['thresholds']['melt_ratio'] == .3
    assert (result['verdict'] == 'DO_NOT_USE') is excluded
    assert build_video_integrity_module({'is_healthy': True}, fq_result=result)['passed'] is not excluded


def test_display_rounding_does_not_exclude_a_ratio_below_thirty_percent():
    report = build_video_integrity_module({'is_healthy': True}, fq_result={'freeze_ratio': .299999})
    assert report['passed']


@pytest.mark.parametrize('settings', [
    {'freeze_min_frames': 1}, {'freeze_min_frames': 20.5}, {'freeze_min_frames': True},
    {'freeze_diff_max': -1}, {'freeze_diff_max': float('nan')}, {'freeze_diff_max': 256},
])
def test_invalid_freeze_settings_rejected(settings):
    with pytest.raises(ValueError):
        FrameQualityDetector(**settings)


@pytest.mark.parametrize('storage', ['frames', 'video'])
def test_public_input_paths_apply_and_record_overrides(tmp_path, storage):
    import cv2
    frames = clip(25)
    path = tmp_path / 'source.avi'
    if storage == 'video':
        writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*'FFV1'), 25, (80, 64))
        assert writer.isOpened()
        for pixels in frames:
            writer.write(pixels[:, :, ::-1])
        writer.release()
    channel = Channel('rgb', 'rgb', [], len(frames), str(path), image_available=True)
    ep = SimpleNamespace(path=path, id='synthetic', channels={'rgb': channel},
        selector={}, image_storage=lambda _: storage,
        iter_frames=lambda _: ({'index': i, 'image': pixels} for i, pixels in enumerate(frames)),
        materialize_video=lambda *args: str(path), video_source=lambda _: str(path),
        video_evidence=lambda *args, **kw: {})
    context = SimpleNamespace(episode=ep)
    params = {'sample_step': 1, 'downscale': 1, 'freeze_min_frames': 20,
              'freeze_diff_max': .2}
    report = assess(ep, params, context)[0]
    assert report['verdict'] == 'DO_NOT_USE'
    assert report['frame_quality']['thresholds']['freeze']['diff_max'] == .2
    relaxed = assess(ep, {**params, 'freeze_min_frames': 30}, context)[0]
    assert relaxed['verdict'] == 'ACCEPTABLE'


def test_public_defaults_and_explicit_sampling_override():
    from edc.algorithms.contracts import resolve_parameters
    from edc.algorithms.data_quality.algorithms.Video_Integrity.algorithm import Algorithm
    defaults = resolve_parameters(Algorithm().spec, {})
    assert defaults['freeze_min_frames'] == 15
    assert defaults['freeze_diff_max'] == .1
    assert defaults['sample_step'] == 1
    assert resolve_parameters(Algorithm().spec, {'sample_step': 5})['sample_step'] == 5


@pytest.mark.parametrize('hold,excluded', [(14, False), (15, True)])
def test_default_method_checks_every_frame_and_minimum_span(tmp_path, hold, excluded):
    import cv2
    from edc.algorithms.data_quality.algorithms.Video_Integrity.method import assess as assess_video
    frames = clip(hold)
    path = tmp_path / 'short-freeze.avi'
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*'FFV1'), 25, (80, 64))
    assert writer.isOpened()
    for frame in frames:
        writer.write(frame[:, :, ::-1])
    writer.release()
    report = assess_video(str(path))
    assert report['frame_quality']['sampling']['sample_step'] == 1
    assert bool(report['frame_quality']['freeze_segments']) is excluded
    assert (report['verdict'] == 'DO_NOT_USE') is excluded
