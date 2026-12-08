"""视频完整性：合成画面上找镜头污渍。"""
import numpy as np
import pytest
from types import SimpleNamespace

from edc.algorithms.data_quality.algorithms.Video_Integrity.lens_smudge import find_smudge


def frames(blob):
    rng = np.random.default_rng(0)
    yy, xx = np.mgrid[:240, :320]
    shade = 1 - .35 * np.exp(-((xx - 160) ** 2 + (yy - 120) ** 2) / (2 * 6 ** 2)) if blob else 1
    out = []
    for _ in range(30):  # 每帧亮度不同、带噪声，污渍位置不变
        base = rng.uniform(150, 200) + rng.normal(0, 2, (240, 320))
        out.append(np.repeat((base * shade)[..., None], 3, 2).clip(0, 255).astype(np.uint8))
    return np.stack(out)


def test_soft_round_blob_is_found_at_its_position():
    dark, spot = find_smudge(frames(True))
    assert dark >= .2 and abs(spot['x'] - .5) < .05 and abs(spot['y'] - .5) < .05


def test_clean_lens_is_not_flagged():
    assert find_smudge(frames(False))[0] < .2


@pytest.mark.parametrize('step', [1, 5, 11])
def test_shared_decode_preserves_frame_quality_and_smudge_samples(step, tmp_path):
    from edc.algorithms.data_quality.algorithms.Video_Integrity.frame_quality import FrameQualityDetector
    from edc.algorithms.data_quality.algorithms.Video_Integrity.lens_smudge import Sampler
    images = frames(True)
    original = images.copy()
    rows = lambda: ({'index': i, 'image': im} for i, im in enumerate(images))
    detector = FrameQualityDetector(sample_step=step)
    baseline = detector.detect_frames(rows(), len(images))
    sampler = Sampler(len(images))
    assert detector.detect_frames(rows(), len(images), sampler) == baseline
    report = sampler.report('camera', tmp_path)
    assert report['assessment_complete'] and report['verdict'] == 'NEEDS_REVIEW'
    assert report['score'] == round(find_smudge(images)[0], 3)
    assert report['sample_indices'] == list(range(30))
    assert np.array_equal(images, original)
    assert np.array_equal(np.stack(list(sampler.frames.values())), original)
    assert (tmp_path / report['evidence']).is_file()


def test_lossless_video_and_image_samples_match(tmp_path):
    import cv2
    from edc.algorithms.data_quality.algorithms.Video_Integrity.frame_quality import FrameQualityDetector
    from edc.algorithms.data_quality.algorithms.Video_Integrity.lens_smudge import Sampler
    images = frames(True)
    path = tmp_path / 'rgb.avi'
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*'FFV1'), 17, (320, 240))
    assert writer.isOpened(), 'Lossless fixture requires FFV1 support'
    for im in images:
        writer.write(im[:, :, ::-1])
    writer.release()
    detector = FrameQualityDetector(sample_step=7)
    sampler = Sampler(30, 11)
    baseline = detector.detect(path)
    assert detector.detect(path, sampler) == baseline
    for i, im in sampler.frames.items():
        assert np.array_equal(im, images[i])
    wanted = np.linspace(0, 29, 11).astype(int)
    assert sampler.report('camera')['score'] == round(find_smudge(images[wanted])[0], 3)


@pytest.mark.parametrize(('base', 'dark', 'expected'), [
    ('ACCEPTABLE', .3, 'REVIEW'), ('ACCEPTABLE', .1, 'PASS'),
    ('DO_NOT_USE', .3, 'EXCLUDE'), ('DO_NOT_USE', .1, 'EXCLUDE'),
])
def test_smudge_review_does_not_change_video_score_or_override_exclusion(base, dark, expected):
    from edc.algorithms.data_quality.algorithms.Video_Integrity.lens_smudge import attach
    from edc.algorithms.data_quality.shared.verdicts import emit
    native = {'score': 76, 'passed': base == 'ACCEPTABLE', 'verdict': base,
              'assessment_complete': True, 'frame_quality': {'reasons': ['画面检查结果']}}
    attach(native, {'score': dark, 'assessment_complete': True,
                    'verdict': 'NEEDS_REVIEW' if dark >= .2 else 'ACCEPTABLE',
                    'reasons': ['疑似镜头污渍'] if dark >= .2 else []})
    report = emit('Video_Integrity', native, {})
    assert report['score'] == 76 and report['edc_item']['verdict'] == expected
    assert report['edc_item']['metrics']['lens_smudge_darkness'] == dark
    if dark >= .2:
        assert '镜头污渍' in report['edc_item']['reason']


@pytest.mark.parametrize('failure', ['decode', 'compute', 'evidence'])
def test_smudge_failures_are_incomplete_and_never_quality_pass(tmp_path, monkeypatch, failure):
    import edc.algorithms.data_quality.algorithms.Video_Integrity.lens_smudge as smudge
    from edc.algorithms.data_quality.algorithms.Video_Integrity.inputs import assess
    from edc.algorithms.data_quality.shared.verdicts import emit
    from edc.algorithms.data_quality.adapters.results import to_result
    from edc.algorithms.base import FAILED
    from edc.data.ir.dataset import Channel
    from edc.execution.completeness import report_complete
    images = frames(True)
    channel = Channel('rgb', 'rgb', [], 30, 'synthetic', image_available=True)
    calls = []
    def read(name):
        calls.append(name)
        for i, im in enumerate(images[:12] if failure == 'decode' else images):
            yield {'index': i, 'image': im}
    ep = SimpleNamespace(channels={'rgb': channel}, iter_frames=read, path=tmp_path,
                         image_storage=lambda _: 'frames', id='synthetic', selector={})
    if failure == 'compute':
        def fail(_):
            raise RuntimeError('synthetic smudge failure')
        monkeypatch.setattr(smudge, 'find_smudge', fail)
    if failure == 'evidence':
        monkeypatch.setattr(smudge.cv2, 'imwrite', lambda *args: False)
    report = assess(ep, {}, SimpleNamespace(workdir=tmp_path, episode=ep))[0]
    assert calls == ['rgb']
    assert not report['lens_smudge']['assessment_complete'] and not report_complete(report)
    assert report['processing_status'] == 'processing_error'
    if failure != 'decode':
        assert report['frame_quality']['real_frames'] == 30
    emit('Video_Integrity', report, {})
    assert report['verdict'] is None and report['passed'] is None
    assert report['edc_item']['status'] == FAILED and report['edc_item']['verdict'] is None
    result = to_result('Video_Integrity', [{'status': 'processing_error', 'reason': '',
        'result': {'reports': [report]}}])
    assert result.items[0].status == FAILED and result.items[0].verdict is None


def test_only_combined_algorithm_is_registered_and_old_results_still_read():
    from edc.algorithms.data_quality.adapters.cpu import builtins
    from edc.algorithms.data_quality.adapters.results import to_result
    from edc.algorithms.base import Item
    ids = [p.spec.id for p in builtins()]
    assert len(ids) == 9 and ids[-1] == 'Video_Integrity' and 'View_Coverage' not in ids
    old = {'edc_item': Item('camera', verdict='REVIEW', reason='疑似镜头污渍').__dict__}
    record = {'status': 'completed', 'result': {'reports': [old]}}
    assert to_result('View_Coverage', [record]).items[0].verdict == 'REVIEW'


def test_nested_smudge_parameters_and_retired_fields():
    from edc.algorithms.contracts import resolve_parameters
    from edc.algorithms.data_quality.adapters.cpu import builtin
    spec = builtin('Video_Integrity').spec
    params = resolve_parameters(spec, {'lens_smudge': {'frames': 11, 'min_dark': .4}})
    assert params['lens_smudge'] == {'frames': 11, 'min_dark': .4}
    for invalid in ({'frames': 30}, {'lens_smudge': {'frames': 0}},
                    {'lens_smudge': {'min_dark': 0}}, {'lens_smudge': {'unknown': True}}):
        with pytest.raises(ValueError):
            resolve_parameters(spec, invalid)


def test_cli_records_combined_findings_and_discoverable_evidence(tmp_path):
    import hashlib
    import json
    import yaml
    from pathlib import Path
    from edc.execution.cli import main
    h5py = pytest.importorskip('h5py')
    source = tmp_path / 'synthetic.h5'
    with h5py.File(source, 'w') as handle:
        handle['head_rgb'] = frames(True)
        handle['timestamps'] = np.arange(30) * .5
    profile = tmp_path / 'robot.yaml'
    profile.write_text(yaml.safe_dump({'schema_version': 1, 'id': 'synthetic',
        'version': '1', 'timestamp_unit': 's',
        'channels': {'head_rgb': {'modality': 'rgb', 'time_source': 'synthetic'}},
        'checks': {'Video_Integrity': {'channels': ['head_rgb']}}}))
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    output = tmp_path / 'results'
    assert main(['run', str(source), '--robot', str(profile), '--algorithm',
                 'Video_Integrity', '--output', str(output)]) == 0
    entry, = json.loads((output / 'catalog.json').read_text())['runs']
    record_path, = entry['records']
    record, = [json.loads(line) for line in (output / record_path).read_text().splitlines()]
    assert record['schema_version'] == 'edc_record_v1'
    assert record['algorithm']['id'] == 'Video_Integrity' and record['status'] == 'completed'
    report, = record['result']['reports']
    assert report['lens_smudge']['assessment_complete']
    assert report['lens_smudge']['score'] == round(find_smudge(frames(True))[0], 3)
    assert '镜头污渍' in report['edc_item']['reason']
    artifact = next(p for p in record['artifacts'] if p.endswith('/' + report['lens_smudge']['evidence']))
    assert (output / artifact).is_file()
    quality = json.loads((output / Path(entry['run']).parent / 'quality.json').read_text())
    assert [r['algorithm'] for r in quality[0]['results']] == ['Video_Integrity']
    html = (output / entry['report']).read_text()
    assert '视频完整性' in html and '镜头污渍' in html
    assert 'View_Coverage' not in html and html.count('<details') == 5
    assert not list(output.rglob('*.mp4'))
    assert hashlib.sha256(source.read_bytes()).hexdigest() == before


def test_failed_camera_preserves_other_camera_findings_and_evidence(tmp_path):
    from edc.algorithms.data_quality.algorithms.Video_Integrity.inputs import assess
    from edc.algorithms.data_quality.shared.verdicts import emit
    from edc.algorithms.data_quality.adapters.results import to_result
    from edc.algorithms.base import CHECKED, FAILED
    from edc.data.ir.dataset import Channel
    images = frames(True)
    def read(name):
        if name == 'broken':
            raise OSError('synthetic unreadable camera')
        yield from ({'index': i, 'image': im} for i, im in enumerate(images))
    channels = {name: Channel(name, 'rgb', [], 30, 'synthetic', image_available=True)
                for name in ['broken', 'readable']}
    ep = SimpleNamespace(channels=channels, iter_frames=read, path=tmp_path,
                         image_storage=lambda _: 'frames', id='synthetic', selector={})
    reports = assess(ep, {}, SimpleNamespace(workdir=tmp_path, episode=ep))
    emit('Video_Integrity', reports, {})
    result = to_result('Video_Integrity', [{'status': 'processing_error', 'reason': '',
        'result': {'reports': reports}}])
    assert [item.status for item in result.items] == [FAILED, CHECKED]
    assert reports[0]['edc_item']['status'] == FAILED
    assert reports[0]['edc_item']['verdict'] is None
    assert result.items[0].verdict is None and 'unreadable camera' in result.items[0].reason
    assert reports[1]['lens_smudge']['assessment_complete']
    assert (tmp_path / reports[1]['lens_smudge']['evidence']).is_file()


@pytest.mark.parametrize('source_error', [False, True])
def test_derived_video_keeps_smudge_on_original_pixels(tmp_path, monkeypatch, source_error):
    from edc.algorithms.data_quality.algorithms.Video_Integrity import method
    from edc.algorithms.data_quality.algorithms.Video_Integrity.inputs import assess
    from edc.algorithms.data_quality.algorithms.Video_Integrity.frame_quality import FrameQualityDetector
    from edc.data.ir.dataset import Channel
    images = frames(True)
    clean_preview = frames(False)
    reads = []
    def read(name):
        reads.append(name)
        if source_error:
            raise OSError('source pixels unavailable')
        return ({'index': i, 'image': im} for i, im in enumerate(images))
    def video_assess(path, **kwargs):
        # The derived preview deliberately lacks the source smudge: it must
        # never become the evidence for a source lens-smudge decision.
        assert kwargs['frame_observer'] is None
        fq = FrameQualityDetector().detect_frames(
            ({'index': i, 'image': im} for i, im in enumerate(clean_preview)), 30)
        return {'score': 76, 'passed': True, 'verdict': 'ACCEPTABLE', 'frame_quality': fq}
    monkeypatch.setattr(method, 'assess', video_assess)
    ep = SimpleNamespace(channels={'rgb': Channel('rgb', 'rgb', [], 30, 'synthetic', image_available=True)},
        iter_frames=read, path=tmp_path, image_storage=lambda _: 'video',
        materialize_video=lambda name, path: str(path),
        video_evidence=lambda *args, **kwargs: {'inspection_object': 'derived_preview'})
    report, = assess(ep, {}, SimpleNamespace(workdir=tmp_path, episode=ep))
    assert reads == ['rgb'] and report['inspection_object'] == 'derived_preview'
    assert report['score'] == 76 and report['frame_quality']['real_frames'] == 30
    if source_error:
        assert report['processing_status'] == 'processing_error'
        assert report['verdict'] is None and report['assessment_complete'] is False
        assert 'source pixels unavailable' in report['ir_unavailable']['error']
    else:
        assert report['lens_smudge']['score'] == round(find_smudge(images)[0], 3)
        assert report['lens_smudge']['assessment_complete'] and report['verdict'] == 'NEEDS_REVIEW'
        assert (tmp_path / report['lens_smudge']['evidence']).is_file()
