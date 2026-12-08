"""Isolated GPU worker for Projection_Alignment. Imported only on explicit execution."""
import hashlib
import json
import os
from pathlib import Path
import sys
import traceback


def _unavailable(exc):
    missing = isinstance(exc, (ImportError, FileNotFoundError))
    message = f'{type(exc).__name__}: {exc}'
    return {
        'score': None,
        'grade': 'N/A',
        'passed': None,
        'verdict': 'NOT_APPLICABLE',
        'assessment_complete': False,
        'processing_status': 'missing_dependency' if missing else 'processing_error',
        'reasons': [message],
        'ir_unavailable': {'dependency_missing' if missing else 'error': message},
    }


def _hashes(paths):
    result = {}
    for path in paths:
        digest = hashlib.sha256()
        with Path(path).open('rb') as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(block)
        result[str(path)] = digest.hexdigest()
    return result


def run_job(job):
    import numpy as np
    from .metrics import compute
    from .tracker import SAM2_CFG, render_overlay_video, run_tracking

    settings = job['settings']
    work = Path(job['workdir'])
    os.environ['HF_HUB_OFFLINE'] = '1'
    os.environ['TRANSFORMERS_OFFLINE'] = '1'
    if settings.get('gpu') is not None:
        os.environ['CUDA_VISIBLE_DEVICES'] = str(settings['gpu'])

    model = settings['model']
    if model not in SAM2_CFG:
        raise ValueError(f'Unsupported SAM2 model: {model}')
    ckpt, _ = SAM2_CFG[model]
    sam2_ckpt = Path(settings['sam2_dir']) / ckpt
    sam3_dir = Path(settings['sam3_dir'])
    sam3_cfg = sam3_dir / 'config.json'
    sam3_weights = sorted(sam3_dir.glob('*.safetensors'))
    if not sam2_ckpt.is_file() or not sam3_cfg.is_file() or not sam3_weights:
        raise FileNotFoundError('Local SAM2/SAM3 model assets are incomplete')

    assets = _hashes([sam2_ckpt, sam3_cfg, *sam3_weights])
    (work / 'model-assets.json').write_text(json.dumps(assets, ensure_ascii=False, indent=2), encoding='utf-8')

    media_input = job.get('frames_dir') or job['video']
    tracked = run_tracking(
        media_input,
        work,
        sam2_dir=settings['sam2_dir'],
        sam3_dir=settings['sam3_dir'],
        model=model,
        fps=float(job.get('fps') or 0.0),
    )
    if [tracked.get('width'), tracked.get('height')] != job['image_size']:
        raise ValueError('Decoded image dimensions differ from camera calibration; no implicit scaling')

    projected = json.loads((work / 'projected.json').read_text(encoding='utf-8'))['sides']
    with np.load(work / 'masks.npz', allow_pickle=False) as masks:
        expected_packed_cols = (job['image_size'][0] * job['image_size'][1] + 7) // 8
        for side in job['sides']:
            tr = tracked.get('sides', {}).get(side)
            if tr is not None:
                n = len(tr['visible'])
                if n != job['count'] or len(projected[side]['uv']) != n:
                    raise ValueError('Video/mask/projection frame counts differ')
                key = f'{side}_packed'
                if key not in masks or masks[key].shape != (n, expected_packed_cols):
                    raise ValueError('Missing or truncated mask data; coverage-only fallback is forbidden')

    metrics = {side: compute(work, side) for side in job['sides']}
    (work / 'metrics.json').write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding='utf-8')

    overlay = None
    if settings.get('render_vis'):
        missed = set()
        n_total = int(job.get('count') or 0)
        for side in job['sides']:
            per_cov = (metrics.get(side, {}).get('per_frame') or {}).get('covered')
            if isinstance(per_cov, list):
                for idx, ok in enumerate(per_cov):
                    if not ok:
                        for ctx_i in range(max(0, idx - 3), min(n_total, idx + 4)):
                            missed.add(ctx_i)
        if missed:
            overlay = Path(
                render_overlay_video(
                    media_input,
                    work,
                    job['sides'],
                    work / 'projection_vis.mp4',
                    fps=float(job.get('fps') or 0.0),
                    frame_indices=sorted(missed),
                )
            ).name

    return {'metrics': metrics, 'model_assets_sha256': assets, 'overlay_video': overlay}


def main(request_path, response_path):
    try:
        job = json.loads(Path(request_path).read_text(encoding='utf-8'))
        result = run_job(job)
    except Exception as exc:
        traceback.print_exc()
        result = _unavailable(exc)
    Path(response_path).write_text(json.dumps(result, ensure_ascii=False, allow_nan=False), encoding='utf-8')


if __name__ == '__main__':
    main(*sys.argv[1:])
