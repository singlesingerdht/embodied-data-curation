"""Contract, math, runner, reporting, and robot-card tests for Projection_Alignment."""
import copy
import json
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest

from edc.algorithms.data_quality.adapters.cpu import preflight
from edc.algorithms.data_quality.algorithms.Projection_Alignment import algorithm as pa_mod
from edc.algorithms.data_quality.algorithms.Projection_Alignment.metrics import compute
from edc.algorithms.registry import algorithms
from edc.data.ir.dataset import Channel, Dataset, Episode
from edc.execution.runner import run as run_edc
from edc.robots.card import compile_card


class _SyntheticEpisode(Episode):
    def __init__(self, path, profile, channels, signals):
        super().__init__(id='ep_proj_001', path=Path(path), format='ros2_mcap', profile=profile)
        self._chan_map = channels
        self._signals = signals

    def open(self):
        self.channels = copy.deepcopy(self._chan_map)
        return self

    def read_signal(self, channel, field):
        return np.asarray(self._signals[(channel, field)], dtype=float)

    def iter_frames(self, channel):
        ch = self.channels[channel]
        for i in range(ch.count):
            yield {'index': i, 'image': np.zeros((480, 640, 3), dtype=np.uint8)}

    def materialize_video(self, channel, destination):
        dest = Path(destination)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b'synthetic-mp4-placeholder')
        return str(dest)

    def video_evidence(self, channel, inspection_input=None):
        return {'inspection_object': 'derived_preview', 'source_evidence': {'inspection_input': str(inspection_input)}}


class _SyntheticDataset(Dataset):
    def __init__(self, path, profile, episode):
        super().__init__(Path(path), profile, {'id': 'ds_proj'}, [episode])
        self.id = 'ds_proj'
        self.version = '1'


def _make_assets(tmp_path):
    sam2_dir = tmp_path / 'sam2'
    sam3_dir = tmp_path / 'sam3'
    sam2_dir.mkdir()
    sam3_dir.mkdir()
    (sam2_dir / 'sam2.1_hiera_large.pt').write_bytes(b'sam2-weights')
    (sam3_dir / 'config.json').write_text('{"model_type": "sam3"}', encoding='utf-8')
    (sam3_dir / 'model.safetensors').write_bytes(b'sam3-weights')
    return str(sam2_dir), str(sam3_dir)


def _make_fixture(tmp_path, *, clock_mapped=False, pose_source_kind='feedback', pose_unit='m',
                  pose_frame='base_link', pose_cal_status='confirmed', confirm_algo_cal=True,
                  video_time_source='acquisition', pose_time_source='acquisition',
                  pose_timestamps=None, video_timestamps=None):
    width, height = 640, 480
    v_ts = [100.0, 100.1, 100.2, 100.3, 100.4] if video_timestamps is None else video_timestamps
    p_ts = [99.98, 100.09, 100.21, 100.30, 100.42] if pose_timestamps is None else pose_timestamps

    cam_clock = 'cam_clock'
    pose_clock = 'arm_clock' if clock_mapped else cam_clock

    transforms = {
        'frames': {
            'base_to_cam': {
                'source': 'base_link',
                'target': 'head_cam_optical',
                'matrix': [
                    [1.0, 0.0, 0.0, 0.0],
                    [0.0, 1.0, 0.0, 0.0],
                    [0.0, 0.0, 1.0, 0.0],
                    [0.0, 0.0, 0.0, 1.0],
                ],
                'translation_unit': 'm',
            }
        },
        'cameras': {
            'head': {
                'frame': 'head_cam_optical',
                'channel': '/head/rgb',
                'image_size': [width, height],
                'K': [[500.0, 0.0, 320.0], [0.0, 500.0, 240.0], [0.0, 0.0, 1.0]],
                'distortion_model': 'none',
                'distortion': [],
            }
        },
    }
    if clock_mapped:
        transforms['clocks'] = {
            'arm_to_cam': {'source': 'arm_clock', 'target': 'cam_clock', 'scale': 1.0, 'offset_seconds': 2.0}
        }
        p_ts = [t - 2.0 for t in p_ts]

    profile = {
        'schema_version': 1,
        'id': 'test_bot',
        'version': '1',
        'transforms': transforms,
        'calibration': {'Projection_Alignment': {'status': 'confirmed'}} if confirm_algo_cal else {},
        'channels': {},
    }

    pos_meta = {
        'position': {
            'unit': pose_unit,
            'quantity': 'position',
            'semantic_status': 'confirmed',
            'source_kind': pose_source_kind,
            'coordinate_frame': pose_frame,
            'calibration_status': pose_cal_status,
        }
    }
    channels = {
        '/head/rgb': Channel(
            name='/head/rgb',
            modality='rgb',
            fields=('image',),
            source=str(tmp_path / 'src.mcap'),
            time_source=video_time_source,
            clock=cam_clock,
            count=len(v_ts),
            timestamps=v_ts,
            image_available=True,
            value_available=False,
            logical_name='rgb/head',
        ),
        '/left/eef': Channel(
            name='/left/eef',
            modality='pose',
            fields=('position',),
            source=str(tmp_path / 'src.mcap'),
            time_source=pose_time_source,
            clock=pose_clock,
            count=len(p_ts),
            timestamps=p_ts,
            value_available=True,
            unit=pose_unit,
            source_kind=pose_source_kind,
            field_metadata=pos_meta,
            logical_name='pose/arm/left/feedback',
        ),
        '/right/eef': Channel(
            name='/right/eef',
            modality='pose',
            fields=('position',),
            source=str(tmp_path / 'src.mcap'),
            time_source=pose_time_source,
            clock=pose_clock,
            count=len(p_ts),
            timestamps=p_ts,
            value_available=True,
            unit=pose_unit,
            source_kind=pose_source_kind,
            field_metadata=copy.deepcopy(pos_meta),
            logical_name='pose/arm/right/feedback',
        ),
    }

    # Left projects to (220, 240); Right projects to (420, 240)
    left_xyz = np.tile(np.array([[-0.2, 0.0, 1.0]]), (len(p_ts), 1))
    right_xyz = np.tile(np.array([[0.2, 0.0, 1.0]]), (len(p_ts), 1))
    signals = {('/left/eef', 'position'): left_xyz, ('/right/eef', 'position'): right_xyz}

    tmp_path.mkdir(parents=True, exist_ok=True)
    src_file = tmp_path / 'src.mcap'
    src_file.write_bytes(b'synthetic-mcap')
    ep = _SyntheticEpisode(src_file, profile, channels, signals).open()
    ds = _SyntheticDataset(src_file, profile, ep)
    sam2_dir, sam3_dir = _make_assets(tmp_path)
    params = {
        'camera': 'head',
        'camera_channel': 'rgb/head',
        'channels': ['rgb/head', 'pose/arm/left/feedback', 'pose/arm/right/feedback'],
        'poses': {
            'L': {'channel': 'pose/arm/left/feedback', 'field': 'position'},
            'R': {'channel': 'pose/arm/right/feedback', 'field': 'position'},
        },
        'max_time_delta_s': 0.05,
        'sam2_dir': sam2_dir,
        'sam3_dir': sam3_dir,
        'model': 'large',
    }
    return ds, ep, params


def test_discovery_does_not_import_gpu_dependencies():
    result = subprocess.run(
        [
            sys.executable,
            '-c',
            (
                "import builtins\n"
                "orig = builtins.__import__\n"
                "def guard(name, *a, **kw):\n"
                "    if name.split('.')[0] in {'torch', 'cv2', 'sam2', 'transformers'}:\n"
                "        raise ModuleNotFoundError('Blocked optional dep: ' + name)\n"
                "    return orig(name, *a, **kw)\n"
                "builtins.__import__ = guard\n"
                "from edc.algorithms.registry import algorithms\n"
                "reg = algorithms()\n"
                "assert 'Projection_Alignment' in reg.plugins\n"
                "spec = reg.plugins['Projection_Alignment'].spec\n"
                "assert spec.category == 'data_quality' and spec.device == 'cuda'\n"
                "assert 'quality_cpu' not in spec.presets and 'quality' in spec.presets\n"
            ),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_preflight_enforces_calibration_channels_clock_and_units(tmp_path, monkeypatch):
    plugin = algorithms().plugins['Projection_Alignment']
    monkeypatch.setattr(pa_mod.util, 'find_spec', lambda name: object())

    # Happy path with logical channel names and explicit clock mapping
    _, ep, params = _make_fixture(tmp_path / 'ok', clock_mapped=True)
    assert preflight(plugin, ep, params) == ('runnable', '')

    # Missing confirmed calibration
    _, ep, params = _make_fixture(tmp_path / 'nocal', confirm_algo_cal=False)
    status, _ = preflight(plugin, ep, params)
    assert status == 'needs_calibration'

    # Command pose cannot substitute feedback pose
    _, ep, params = _make_fixture(tmp_path / 'cmd', pose_source_kind='command')
    status, reason = preflight(plugin, ep, params)
    assert status == 'missing_input' and 'feedback' in reason

    # Unknown pose unit rejected
    _, ep, params = _make_fixture(tmp_path / 'unit', pose_unit='unknown')
    status, _ = preflight(plugin, ep, params)
    assert status == 'missing_input'

    # Synthetic video timeline rejected
    _, ep, params = _make_fixture(tmp_path / 'synth', video_time_source='synthetic')
    status, reason = preflight(plugin, ep, params)
    assert status == 'missing_input' and 'timeline' in reason

    # Extrapolation beyond pose support + tolerance rejected
    _, ep, params = _make_fixture(tmp_path / 'extrap', pose_timestamps=[100.06, 100.1, 100.2, 100.3, 100.46])
    status, reason = preflight(plugin, ep, params)
    assert status == 'missing_input' and 'extrapolation' in reason

    # Small boundary offset within max_time_delta_s is accepted
    _, ep, params = _make_fixture(tmp_path / 'boundary_ok', pose_timestamps=[100.002, 100.1, 100.2, 100.3, 100.398])
    status, reason = preflight(plugin, ep, params)
    assert status == 'runnable', reason

    # Time gap exceeding max_time_delta_s rejected
    _, ep, params = _make_fixture(tmp_path / 'gap', pose_timestamps=[99.9, 100.18, 100.2, 100.3, 100.5])
    status, reason = preflight(plugin, ep, params)
    assert status == 'missing_input' and 'max_time_delta_s' in reason

    # channels mismatch rejected
    _, ep, params = _make_fixture(tmp_path / 'ch_mismatch')
    bad_params = {**params, 'channels': ['rgb/head', 'pose/arm/left/feedback']}
    status, reason = preflight(plugin, ep, bad_params)
    assert status == 'missing_input' and 'missing=' in reason

    # Missing model assets -> missing_dependency
    _, ep, params = _make_fixture(tmp_path / 'no_assets')
    status, _ = preflight(plugin, ep, {**params, 'sam2_dir': str(tmp_path / 'absent')})
    assert status == 'missing_dependency'


def test_metrics_point_in_mask_tolerance_and_no_coverage_only(tmp_path):
    pytest.importorskip('cv2')
    height, width, n = 100, 120, 4
    # Mask is a 20x20 square at y=[40:60), x=[40:60) on frames 0,1,2; invisible on frame 3
    masks = np.zeros((n, height, width), dtype=bool)
    masks[0:3, 40:60, 40:60] = True
    np.savez_compressed(tmp_path / 'masks.npz', R_packed=np.packbits(masks.reshape(n, -1), axis=1))
    (tmp_path / 'tracked.json').write_text(
        json.dumps({
            'width': width, 'height': height, 'detect_gate': 0.30,
            'detect': {'R': 0.85}, 'sides': {'R': {'visible': [True, True, True, False]}},
        }),
        encoding='utf-8',
    )
    # Frame 0: inside mask (50,50) -> hit
    # Frame 1: 15px outside mask edge (74,50) <= 20px tol -> hit
    # Frame 2: projected outside image (in_frame=False) -> miss (remains in denominator!)
    # Frame 3: mask invisible -> excluded from denominator
    (tmp_path / 'projected.json').write_text(
        json.dumps({
            'sides': {
                'R': {
                    'uv': [[50.0, 50.0], [74.0, 50.0], [-10.0, 50.0], [50.0, 50.0]],
                    'in_frame': [True, True, False, True],
                }
            }
        }),
        encoding='utf-8',
    )
    metric = compute(tmp_path, 'R')
    assert metric['status'] == 'ok'
    assert metric['covered_frames'] == 2
    assert metric['visible_frames'] == 3
    assert metric['score'] == pytest.approx(66.7, abs=0.1)

    # Missing masks must raise rather than silently falling back to coverage_only
    (tmp_path / 'masks.npz').unlink()
    with pytest.raises(ValueError, match='coverage-only fallback is forbidden'):
        compute(tmp_path, 'R')


@pytest.mark.parametrize(
    ('left_metric', 'right_metric', 'expected_decision'),
    [
        (
            {'side': 'L', 'status': 'ok', 'n_frames': 5, 'detect_conf': 0.9, 'detect_gate': 0.3,
             'score': 92.0, 'scoring': 'coverage+proj_in_mask(容差20px, 分母=mask在画面)',
             'mask_visible_frac': 0.95, 'proj_in_frame_frac': 1.0, 'covered_frames': 5, 'visible_frames': 5},
            {'side': 'R', 'status': 'ok', 'n_frames': 5, 'detect_conf': 0.88, 'detect_gate': 0.3,
             'score': 88.0, 'scoring': 'coverage+proj_in_mask(容差20px, 分母=mask在画面)',
             'mask_visible_frac': 0.90, 'proj_in_frame_frac': 1.0, 'covered_frames': 4, 'visible_frames': 5},
            'keep',
        ),
        (
            {'side': 'L', 'status': 'ok', 'n_frames': 5, 'detect_conf': 0.9, 'detect_gate': 0.3,
             'score': 45.0, 'scoring': 'coverage+proj_in_mask(容差20px, 分母=mask在画面)',
             'mask_visible_frac': 0.80, 'proj_in_frame_frac': 1.0, 'covered_frames': 2, 'visible_frames': 4},
            {'side': 'R', 'status': 'ok', 'n_frames': 5, 'detect_conf': 0.88, 'detect_gate': 0.3,
             'score': 85.0, 'scoring': 'coverage+proj_in_mask(容差20px, 分母=mask在画面)',
             'mask_visible_frac': 0.90, 'proj_in_frame_frac': 1.0, 'covered_frames': 4, 'visible_frames': 5},
            'review',
        ),
        (
            {'side': 'L', 'status': 'gated', 'detect_conf': 0.12, 'detect_gate': 0.3, 'score': 0.0},
            {'side': 'R', 'status': 'ok', 'n_frames': 5, 'detect_conf': 0.88, 'detect_gate': 0.3,
             'score': 90.0, 'scoring': 'coverage+proj_in_mask(容差20px, 分母=mask在画面)',
             'mask_visible_frac': 0.90, 'proj_in_frame_frac': 1.0, 'covered_frames': 4, 'visible_frames': 5},
            'exclude',
        ),
    ],
)
def test_runner_end_to_end_records_quality_and_html(tmp_path, monkeypatch, left_metric, right_metric, expected_decision):
    ds, _, params = _make_fixture(tmp_path / 'case', clock_mapped=True)
    monkeypatch.setattr(pa_mod.util, 'find_spec', lambda name: object())

    def fake_worker(context, payload, *, python_exe=None, timeout_seconds=3600):
        # Verify real projection geometry and exported frames were written before invoking worker
        frames_dir = Path(payload['frames_dir'])
        assert len(list(frames_dir.glob('[0-9]*.jpg'))) == payload['count']
        proj = json.loads((Path(context.workdir) / 'projected.json').read_text(encoding='utf-8'))
        assert np.allclose(proj['sides']['L']['uv'][0], [220.0, 240.0])
        assert np.allclose(proj['sides']['R']['uv'][0], [420.0, 240.0])
        src_map = json.loads((Path(context.workdir) / 'source-mapping.json').read_text(encoding='utf-8'))
        assert src_map['proves_acquisition_sync'] is False
        return {'metrics': {'L': left_metric, 'R': right_metric}, 'model_assets_sha256': {'ckpt': 'abc'}, 'overlay_video': None}

    monkeypatch.setattr(pa_mod, '_run_worker', fake_worker)

    out_dir = tmp_path / 'out'
    summary = run_edc(ds, output=out_dir, algorithm_ids=['Projection_Alignment'],
                      params={'Projection_Alignment': params}, html_report=True)
    assert summary['status'] == 'completed'
    run_dir = out_dir / '_runs' / summary['run_id']
    quality = json.loads((run_dir / 'quality.json').read_text(encoding='utf-8'))
    selection = json.loads((run_dir / 'selection.json').read_text(encoding='utf-8'))
    assert quality[0]['decision'] == expected_decision
    assert selection[0]['decision'] == expected_decision
    assert not list(run_dir.glob('Projection_Alignment/artifacts/*/_frames'))
    report_html = (out_dir / 'report.html').read_text(encoding='utf-8')
    assert '投影对齐' in report_html
    assert '<img ' not in report_html and '<video ' not in report_html
    if expected_decision == 'review':
        assert '偏离手臂 mask' in report_html
        assert '怎么复核' in report_html
        assert '投影叠加视频' in report_html
    elif expected_decision == 'exclude':
        assert '怎么复核' not in report_html


def test_export_frames_rejects_dimension_mismatch(tmp_path):
    _, ep, _ = _make_fixture(tmp_path / 'dim', clock_mapped=True)
    with pytest.raises(ValueError, match='no implicit scaling'):
        pa_mod._export_frames(ep, '/head/rgb', tmp_path / 'frames', [1280, 720], 5)


def test_runner_rejects_coverage_only_and_isolates_worker_failure(tmp_path, monkeypatch):
    ds, _, params = _make_fixture(tmp_path / 'cov', clock_mapped=True)
    monkeypatch.setattr(pa_mod.util, 'find_spec', lambda name: object())

    def bad_worker(context, payload, *, python_exe=None, timeout_seconds=3600):
        return {
            'metrics': {
                'L': {'side': 'L', 'status': 'ok', 'score': 90.0, 'scoring': 'coverage_only', 'proj_in_frame_frac': None},
                'R': {'side': 'R', 'status': 'ok', 'score': 90.0, 'scoring': 'coverage_only', 'proj_in_frame_frac': None},
            }
        }

    monkeypatch.setattr(pa_mod, '_run_worker', bad_worker)
    out_dir = tmp_path / 'out_bad'
    summary = run_edc(ds, output=out_dir, algorithm_ids=['Projection_Alignment'],
                      params={'Projection_Alignment': params}, html_report=False)
    assert summary['status'] == 'partial_success'
    run_dir = out_dir / '_runs' / summary['run_id']
    record = json.loads((run_dir / 'Projection_Alignment/records.jsonl').read_text(encoding='utf-8').splitlines()[0])
    assert record['status'] == 'processing_error'
    selection = json.loads((run_dir / 'selection.json').read_text(encoding='utf-8'))
    assert selection[0]['decision'] == 'unassessed'


def test_robot_card_supports_optional_transforms_calibration_and_eef_frame():
    card = {
        'robot': {'name': 'demo_bot', 'confirmed_by': 'tester'},
        'arms': {
            'left': {
                'eef_position': {'source': '/left/eef', 'field': 'position', 'index': '0-2', 'unit': 'm', 'frame': 'base_link'},
            }
        },
        'cameras': {
            'head': {'source': '/head/rgb', 'mount': 'head'},
        },
        'transforms': {
            'frames': {
                'base_to_head': {
                    'source': 'base_link', 'target': 'head_cam',
                    'matrix': [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
                    'translation_unit': 'm',
                }
            },
            'cameras': {
                'head': {
                    'frame': 'head_cam', 'channel': 'rgb/head', 'image_size': [640, 480],
                    'K': [[500.0, 0.0, 320.0], [0.0, 500.0, 240.0], [0.0, 0.0, 1.0]],
                    'distortion_model': 'none', 'distortion': [],
                }
            },
        },
        'calibration': {'Projection_Alignment': {'status': 'confirmed'}},
    }
    profile, _, _ = compile_card(card)
    assert profile['channels']['pose/arm/left/feedback']['field_metadata']['position']['coordinate_frame'] == 'base_link'
    assert profile['calibration']['Projection_Alignment']['status'] == 'confirmed'
    assert 'head' in profile['transforms']['cameras']
