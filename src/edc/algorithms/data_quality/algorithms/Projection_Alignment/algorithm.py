"""EDC built-in adapter for Projection_Alignment (calibrated EEF projection vs SAM3/SAM2 arm masks)."""
from importlib import util
import json
import os
from pathlib import Path
import subprocess
import sys

from edc.algorithms.base import CHECKED, EXCLUDE, Item, PASS, REVIEW, package
from edc.algorithms.channel_names import channel_parameter_bindings, resolve_channel, resolve_channel_parameters
from edc.algorithms.registry import AlgorithmSpec

REQUIRED_WORKER_MODULES = ('torch', 'cv2', 'sam2', 'transformers', 'PIL')
SIDE_TARGET = {'L': '左臂', 'R': '右臂'}
SAM2_CHECKPOINTS = {
    'large': 'sam2.1_hiera_large.pt',
    'base_plus': 'sam2.1_hiera_base_plus.pt',
    'small': 'sam2.1_hiera_small.pt',
}


def _path_option(params, key, *env_keys):
    value = params.get(key)
    if value:
        return str(value)
    for env_key in env_keys:
        found = os.environ.get(env_key, '').strip()
        if found:
            return found
    return ''


def _channel_mapping(episode, channel):
    return {
        'episode_id': episode.id,
        'channel': channel.name,
        'logical_name': getattr(channel, 'logical_name', None),
        'source': channel.source,
        'selector': getattr(episode, 'selector', {}),
        'time_source': channel.time_source,
        'clock': channel.clock,
        'count': channel.count,
        'source_mapping': getattr(channel, 'source_mapping', {}),
    }


def _probe_worker_dependencies(python_exe):
    exe = Path(python_exe)
    if not exe.is_file():
        return 'missing_dependency', f'Worker Python interpreter not found: {python_exe}'
    probe = (
        'import importlib.util, json; '
        f'mods = {list(REQUIRED_WORKER_MODULES)!r}; '
        'missing = [m for m in mods if importlib.util.find_spec(m) is None]; '
        'print(json.dumps(missing))'
    )
    try:
        done = subprocess.run([str(exe), '-c', probe], capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        return 'missing_dependency', f'Failed to probe worker interpreter {python_exe}: {exc}'
    if done.returncode != 0:
        detail = (done.stderr or done.stdout or '').strip().splitlines()
        return 'missing_dependency', f'Worker interpreter probe failed: {detail[-1] if detail else done.returncode}'
    try:
        missing = json.loads((done.stdout or '').strip().splitlines()[-1])
    except (ValueError, IndexError):
        return 'missing_dependency', 'Worker interpreter probe returned unreadable output'
    if missing:
        return 'missing_dependency', 'Missing worker dependencies: ' + ', '.join(missing)
    return 'runnable', ''


def _export_frames(episode, channel_name, frame_dir, expected_size, expected_count):
    """Export source RGB frames directly to JPEG files for SAM2/SAM3 without lossy MP4 re-encoding."""
    import numpy as np

    try:
        import cv2
    except ImportError:
        cv2 = None
    if cv2 is None:
        from PIL import Image

    frame_dir = Path(frame_dir)
    frame_dir.mkdir(parents=True, exist_ok=True)
    count = 0
    for item in episode.iter_frames(channel_name):
        img = np.asarray(item['image'] if isinstance(item, dict) else item)
        if img.ndim != 3 or img.shape[2] < 3:
            raise ValueError(f'Expected HxWx3 RGB frame from {channel_name}')
        height, width = img.shape[:2]
        if [width, height] != list(expected_size):
            raise ValueError(
                f'Decoded image dimensions {[width, height]} differ from camera calibration {list(expected_size)}; '
                'no implicit scaling'
            )
        out_path = frame_dir / f'{count:06d}.jpg'
        rgb = np.ascontiguousarray(img[:, :, :3], dtype=np.uint8)
        if cv2 is not None:
            bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
            if not cv2.imwrite(str(out_path), bgr, [cv2.IMWRITE_JPEG_QUALITY, 95]):
                raise RuntimeError(f'Failed to write frame {out_path.name}')
        else:
            Image.fromarray(rgb).save(out_path, format='JPEG', quality=95)
        count += 1
    if count != expected_count:
        raise ValueError(f'Decoded frame count {count} != expected {expected_count}')
    return str(frame_dir)


def _run_worker(context, payload, *, python_exe=None, timeout_seconds=3600):
    work = Path(context.workdir)
    req = work / 'worker-request.json'
    resp = work / 'worker-response.json'
    req.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
    exe = str(python_exe) if python_exe else sys.executable
    cmd = [exe, '-m', 'edc.algorithms.data_quality.algorithms.Projection_Alignment.worker', str(req), str(resp)]
    env = {**os.environ, 'HF_HUB_OFFLINE': '1', 'TRANSFORMERS_OFFLINE': '1'}
    done = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=timeout_seconds, check=False)
    if done.stdout:
        (work / 'worker-stdout.log').write_text(done.stdout, encoding='utf-8')
    if done.stderr:
        (work / 'worker-stderr.log').write_text(done.stderr, encoding='utf-8')
    if not resp.is_file():
        tail = (done.stderr or done.stdout or '').strip().splitlines()[-5:]
        raise RuntimeError(f'Projection worker exited ({done.returncode}) without response: ' + ' | '.join(tail))
    return json.loads(resp.read_text(encoding='utf-8'))


def _compress_ranges(indices, *, max_segments=6):
    """Compress sorted integer frame indices into compact intervals like '0–5、12、20–48'."""
    if not indices:
        return ''
    segments = []
    start = prev = indices[0]
    for idx in indices[1:]:
        if idx == prev + 1:
            prev = idx
        else:
            segments.append(f'{start}' if start == prev else f'{start}–{prev}')
            start = prev = idx
    segments.append(f'{start}' if start == prev else f'{start}–{prev}')
    if len(segments) > max_segments:
        return '、'.join(segments[:max_segments]) + f' 等共 {len(segments)} 段'
    return '、'.join(segments)


def _diagnose_reason(metric, proj_data, image_size):
    """Build a concise, human-readable text diagnosis explaining why a side passed or flagged."""
    if not proj_data or not image_size:
        return ''
    width, height = int(image_size[0]), int(image_size[1])
    uvs = proj_data.get('uv') or []
    zs = proj_data.get('z') or []
    in_flags = proj_data.get('in_frame') or []
    n_frames = len(in_flags)
    if not n_frames:
        return ''

    in_count = sum(1 for flag in in_flags if flag)
    out_count = n_frames - in_count
    covered = int(metric.get('covered_frames') or 0)
    visible = int(metric.get('visible_frames') or 0)
    per_covered = (metric.get('per_frame') or {}).get('covered')
    parts = []

    if out_count > 0:
        dirs = {'左边界': 0, '右边界': 0, '上边界': 0, '下边界': 0, '相机后方': 0}
        out_indices = []
        for idx, (uv, z, flag) in enumerate(zip(uvs, zs, in_flags)):
            if flag:
                continue
            out_indices.append(idx)
            if z <= 0.01:
                dirs['相机后方'] += 1
                continue
            u, v = uv[0], uv[1]
            if u < 0:
                dirs['左边界'] += 1
            elif u >= width:
                dirs['右边界'] += 1
            if v < 0:
                dirs['上边界'] += 1
            elif v >= height:
                dirs['下边界'] += 1
        top_dirs = [f'{name} {cnt} 帧' for name, cnt in sorted(dirs.items(), key=lambda x: -x[1]) if cnt > 0]
        dir_text = '、'.join(top_dirs) if top_dirs else f'{out_count} 帧在画面外'
        out_ranges = _compress_ranges(out_indices)
        range_note = f'（帧区间：{out_ranges}）' if out_ranges else ''
        if in_count > 0 and covered >= in_count * 0.9:
            parts.append(
                f'原因：{out_count}/{n_frames} 帧末端投影超出画面（{dir_text}{range_note}），'
                f'而画内 {in_count} 帧命中 {covered}/{in_count}，说明投影与画面一致、主因为末端出画而非标定错位'
            )
        else:
            parts.append(f'原因：{out_count}/{n_frames} 帧末端投影超出画面（{dir_text}{range_note}）')

    if in_count > 0 and visible > 0:
        in_visible_approx = min(in_count, visible)
        missed_in_frame = max(0, in_visible_approx - covered)
        if missed_in_frame > max(0, int(0.1 * in_visible_approx)):
            in_miss_note = ''
            if isinstance(per_covered, list) and len(per_covered) == n_frames:
                in_miss_idx = [i for i in range(n_frames) if in_flags[i] and not per_covered[i]]
                in_miss_ranges = _compress_ranges(in_miss_idx)
                if in_miss_ranges:
                    in_miss_note = f'（帧区间：{in_miss_ranges}）'
            parts.append(
                f'画内可见帧有 {missed_in_frame}/{in_visible_approx} 帧末端投影偏离手臂 mask{in_miss_note}'
                '（请核查外参标定、左右臂绑定或时钟同步）'
            )

    if visible < n_frames:
        lost = n_frames - visible
        if lost > max(0, int(0.1 * n_frames)):
            parts.append(f'有 {lost}/{n_frames} 帧未追踪到手臂 mask')

    return '；'.join(parts)


def _side_item(side, metric, *, overlay_video=None, proj_data=None, image_size=None):
    from .scoring import COVERAGE_WARN, SCORE_PASS

    target = SIDE_TARGET.get(side, side)
    status = metric.get('status')
    evidence = [{'artifact': 'projected.json'}, {'artifact': 'source-mapping.json'}]
    if overlay_video:
        evidence.append({'artifact': overlay_video})

    if status != 'ok':
        conf = metric.get('detect_conf')
        gate = metric.get('detect_gate')
        reason = {
            'gated': f'SAM3 手臂检测置信度 {conf} 低于闸门 {gate}，无法验证末端位姿投影对齐',
            'no_track': '未能稳定追踪到手臂 mask，无法验证末端位姿投影对齐',
        }.get(status, f'手臂追踪状态异常：{status}')
        return Item(
            target=target,
            status=CHECKED,
            verdict=EXCLUDE,
            reason=reason,
            evidence=evidence,
            metrics={'status': status, 'detect_conf': conf, 'detect_gate': gate, 'score': 0.0},
        )

    score = float(metric['score'])
    cov = float(metric['mask_visible_frac'])
    proj_in = float(metric['proj_in_frame_frac'])
    verdict = PASS if score >= SCORE_PASS else REVIEW
    reason = (
        f"投影对齐得分 {score:.1f}（通过线 {SCORE_PASS:g}；mask 可见 {cov:.1%}，"
        f"投影入画 {proj_in:.1%}，覆盖 {metric['covered_frames']}/{metric['visible_frames']} 可见帧）"
    )
    if cov < COVERAGE_WARN:
        reason += f'；注意 mask 覆盖率低于 {COVERAGE_WARN:.0%}，得分可信度偏低'
    diagnosis = _diagnose_reason(metric, proj_data, image_size)
    if verdict == REVIEW and diagnosis:
        reason += f'；{diagnosis}'
    return Item(
        target=target,
        status=CHECKED,
        verdict=verdict,
        reason=reason,
        evidence=evidence,
        metrics={
            'score': score,
            'mask_visible_frac': cov,
            'proj_in_frame_frac': proj_in,
            'detect_conf': metric.get('detect_conf'),
            'covered_frames': metric.get('covered_frames'),
            'visible_frames': metric.get('visible_frames'),
            'n_frames': metric.get('n_frames'),
        },
    )


class ProjectionAlignment:
    input_bindings = staticmethod(channel_parameter_bindings)
    spec = AlgorithmSpec(
        id='Projection_Alignment',
        version='1.0.0',
        name='位姿投影对齐',
        author='Repository contributors',
        description='将标定后的末端位姿投影到相机画面，与 SAM3/SAM2 分割追踪的手臂／夹爪 mask 逐帧比对对齐率。',
        category='data_quality',
        granularity='episode',
        required_inputs=('video', 'pose'),
        dependencies=(),
        device='cuda',
        calibration=True,
        presets=('quality',),
        parameters={
            'channels': '可选的源名或逻辑名选区；若填写，必须恰好包含所选已标定相机与全部 poses 通道',
            'camera': 'transforms.cameras 中的已标定相机条目名',
            'camera_channel': '可选的 RGB 通道源名或逻辑名；若填写须与 transforms.cameras[camera].channel 一致',
            'poses': 'L/R 到 {channel, field} 的显式末端反馈位姿绑定（field 必须为 position）',
            'max_time_delta_s': '末端位姿与视频帧最近邻时间匹配的最大允许偏差（秒，正有限数）',
            'sam2_dir': '本地 SAM2 权重目录（内含对应 checkpoint；也可通过 EDC_SAM2_DIR 指定）',
            'sam3_dir': '本地 SAM3 模型目录（HF 格式 config.json + *.safetensors；也可通过 EDC_SAM3_DIR 指定）',
            'model': 'SAM2 模型规格：large | base_plus | small（默认 large）',
            'gpu': '可选 CUDA 设备编号',
            'python': '可选独立 GPU worker Python 解释器路径',
            'render_vis': '是否输出投影与 mask 叠加可视化视频（默认 false）',
            'timeout_seconds': 'worker 子进程超时秒数（默认 3600）',
            'skip': '由 yaml 的 checks.skip 生成：这项不查',
        },
        parameter_schema={
            'type': 'object',
            'additionalProperties': False,
            'properties': {
                'channels': {'type': 'array', 'minItems': 1, 'items': {'type': 'string'}},
                'camera': {'type': 'string'},
                'camera_channel': {'type': 'string'},
                'poses': {'type': 'object'},
                'max_time_delta_s': {'type': 'number', 'exclusiveMinimum': 0},
                'sam2_dir': {'type': 'string'},
                'sam3_dir': {'type': 'string'},
                'model': {'type': 'string', 'enum': ['large', 'base_plus', 'small'], 'default': 'large'},
                'gpu': {'type': ['integer', 'null'], 'minimum': 0},
                'python': {'type': 'string'},
                'render_vis': {'type': 'boolean', 'default': False},
                'timeout_seconds': {'type': 'integer', 'minimum': 1, 'default': 3600},
                'skip': {'type': 'boolean'},
            },
        },
        input_descriptions=(
            'channels 可限定源名或逻辑名称；必须恰好包含所选已标定相机和全部 poses 输入，不推测角色、不读取选区外通道。',
            '显式相机与左右末端反馈 Cartesian position 绑定、米制单位（可转 m）、坐标系及已确认的相机内外参。',
            '有效原始时间轴、共同 clock 或显式时钟映射、正时间匹配容差；另需本地 SAM2/SAM3 权重与 CUDA 环境。',
        ),
    )

    def settings(self, params):
        return {
            'sam2_dir': _path_option(params, 'sam2_dir', 'EDC_SAM2_DIR', 'DQS_SAM2_DIR'),
            'sam3_dir': _path_option(params, 'sam3_dir', 'EDC_SAM3_DIR', 'DQS_SAM3_DIR'),
            'model': params.get('model', 'large'),
            'gpu': params.get('gpu'),
            'python': params.get('python'),
            'render_vis': bool(params.get('render_vis', False)),
            'timeout_seconds': int(params.get('timeout_seconds', 3600)),
        }

    def bindings(self, episode, params):
        from edc.data.ir.units import require_si_field
        from edc.data.transforms.core import RobotTransforms

        try:
            resolved = resolve_channel_parameters(episode, params)
        except ValueError as exc:
            return 'missing_input', str(exc), None

        config = (episode.profile or {}).get('calibration', {}).get(self.spec.id, {})
        if not isinstance(config, dict) or config.get('status') != 'confirmed':
            return 'needs_calibration', 'Projection_Alignment calibration must be explicitly confirmed', None

        try:
            transforms = RobotTransforms(episode.profile or {})
        except ValueError as exc:
            return 'needs_calibration', f'Invalid transforms calibration: {exc}', None

        camera_name = resolved.get('camera')
        camera = transforms.cameras.get(camera_name) if isinstance(camera_name, str) else None
        if camera is None:
            return 'needs_calibration', 'Select an explicit calibrated transforms.cameras entry', None

        try:
            cam_source = resolve_channel(episode, camera['channel'])
        except ValueError:
            return 'missing_input', f"Calibrated camera channel is unavailable: {camera['channel']}", None

        if resolved.get('camera_channel') and resolved['camera_channel'] != cam_source:
            return 'missing_input', 'Explicit camera_channel conflicts with calibrated camera entry', None

        video = episode.channels.get(cam_source)
        if video is None or video.modality != 'rgb' or not video.image_available:
            return 'missing_input', f'Calibrated camera channel must be a decodable RGB channel: {cam_source}', None

        poses = resolved.get('poses')
        if not isinstance(poses, dict) or not poses or set(poses) - {'L', 'R'}:
            return 'missing_input', 'Provide explicit L/R pose bindings; no automatic arm assignment', None

        for side, binding in poses.items():
            if not isinstance(binding, dict) or set(binding) != {'channel', 'field'}:
                return 'missing_input', f'Pose binding {side} must contain exactly channel and field', None

        if 'channels' in resolved:
            required = {cam_source, *(b['channel'] for b in poses.values())}
            selected = set(resolved['channels'])
            if selected != required:
                return (
                    'missing_input',
                    'Projection channels must exactly match the calibrated camera and pose bindings; '
                    f'missing={sorted(required - selected)}, unused={sorted(selected - required)}',
                    None,
                )

        for side, binding in poses.items():
            pose_ch = episode.channels.get(binding['channel'])
            if (
                pose_ch is None
                or pose_ch.modality != 'pose'
                or not pose_ch.value_available
                or binding['field'] != 'position'
                or 'position' not in pose_ch.fields
            ):
                return 'missing_input', f'Side {side} requires a feedback Cartesian pose position channel', None
            require_si_field(episode, pose_ch.name, 'position', 'm')
            spec = pose_ch.field_spec('position')
            if spec.get('source_kind') != 'feedback':
                return 'missing_input', 'Projection requires feedback pose; command/joint values cannot substitute', None
            if not spec.get('coordinate_frame') or spec.get('calibration_status') != 'confirmed':
                return 'needs_calibration', f'Pose {pose_ch.name} requires coordinate_frame and confirmed calibration', None
            try:
                transforms.coordinates([[0.0, 0.0, 0.0]], spec['coordinate_frame'], camera['frame'], unit='m')
            except ValueError as exc:
                return 'needs_calibration', str(exc), None

        return 'runnable', '', (transforms, camera_name, camera, video, poses)

    def timelines(self, episode, params, binding):
        import numpy as np

        transforms, _, _, video, poses = binding
        tolerance = params.get('max_time_delta_s')
        if type(tolerance) not in (int, float) or not np.isfinite(tolerance) or tolerance <= 0:
            raise ValueError('max_time_delta_s must be an explicit positive finite tolerance')

        def timeline(channel):
            if channel.time_source not in {'acquisition', 'container', 'playback'} or not channel.clock:
                raise ValueError(f'Recorded timeline and explicit clock required: {channel.name}')
            times = np.asarray(channel.timestamps, dtype=float)
            if (
                times.ndim != 1
                or len(times) != channel.count
                or not len(times)
                or not np.isfinite(times).all()
                or np.any(np.diff(times) <= 0)
            ):
                raise ValueError(f'Finite strictly increasing per-row timestamps required: {channel.name}')
            return times

        target = timeline(video)
        output = {}
        for side, pose in poses.items():
            pose_ch = episode.channels[pose['channel']]
            native = timeline(pose_ch)
            mapped = transforms.clock(native, pose_ch.clock, video.clock, time_source=pose_ch.time_source)
            times = mapped.output
            if np.any(np.diff(times) <= 0):
                raise ValueError('Mapped pose timeline must be strictly increasing')
            if target[0] < times[0] - tolerance or target[-1] > times[-1] + tolerance:
                raise ValueError('Video timeline extends beyond pose support; extrapolation is forbidden')
            right = np.searchsorted(times, target).clip(0, len(times) - 1)
            left = (right - 1).clip(0, len(times) - 1)
            indices = np.where(np.abs(times[left] - target) <= np.abs(times[right] - target), left, right)
            delta = times[indices] - target
            if np.any(np.abs(delta) > tolerance):
                raise ValueError(f'Pose/video nearest time gap exceeds max_time_delta_s for side {side}')
            output[side] = {'indices': indices, 'delta_s': delta, 'clock_transform': mapped.params}
        return output

    def preflight(self, episode, params):
        if set(params) - set(self.spec.parameters):
            raise ValueError('Unknown Projection_Alignment parameters')
        status, reason, binding = self.bindings(episode, params)
        if status != 'runnable':
            return status, reason
        try:
            self.timelines(episode, params, binding)
        except ValueError as exc:
            return 'missing_input', str(exc)

        settings = self.settings(params)
        if settings['model'] not in SAM2_CHECKPOINTS:
            raise ValueError(f"Unsupported SAM2 model: {settings['model']}")
        if not settings['sam2_dir'] or not settings['sam3_dir']:
            return 'missing_dependency', 'Provide local sam2_dir and sam3_dir; models are not downloaded'
        ckpt = Path(settings['sam2_dir']) / SAM2_CHECKPOINTS[settings['model']]
        sam3_dir = Path(settings['sam3_dir'])
        if not ckpt.is_file() or not (sam3_dir / 'config.json').is_file() or not list(sam3_dir.glob('*.safetensors')):
            return 'missing_dependency', 'Local SAM2/SAM3 model assets are incomplete'

        if settings['python']:
            return _probe_worker_dependencies(settings['python'])

        missing = [mod for mod in REQUIRED_WORKER_MODULES if util.find_spec(mod) is None]
        if missing:
            return 'missing_dependency', 'Missing execution dependencies: ' + ', '.join(missing)
        return 'runnable', ''

    def run(self, context, params):
        import numpy as np
        from edc.algorithms.data_quality.shared.attribution import format_report
        from .scoring import SCORE_PASS, build_projection_alignment_module

        ep = context.episode
        status, reason, binding = self.bindings(ep, params)
        if status != 'runnable':
            raise ValueError(reason)
        transforms, camera_name, camera, video, poses = binding
        timing = self.timelines(ep, params, binding)

        projected, sources = {}, {}
        width, height = camera['image_size']
        for side, pose in poses.items():
            pose_ch = ep.channels[pose['channel']]
            spec = pose_ch.field_spec(pose['field'])
            values = np.asarray(ep.read_signal(pose_ch.name, pose['field']), dtype=float)
            if values.shape != (pose_ch.count, 3) or not np.isfinite(values).all():
                raise ValueError(f'Projection position must be finite Nx3 Cartesian feedback: {pose_ch.name}')
            sampled = values[timing[side]['indices']]
            xyz = transforms.coordinates(sampled, spec['coordinate_frame'], camera['frame'], unit='m').output
            positive = xyz[:, 2] > 0.01
            uv = np.zeros((video.count, 2), dtype=float)
            if positive.any():
                uv[positive] = transforms.project(
                    camera_name, xyz[positive], source_frame=camera['frame']
                ).output
            inside = positive & (uv[:, 0] >= 0) & (uv[:, 0] < width) & (uv[:, 1] >= 0) & (uv[:, 1] < height)
            projected[side] = {
                'uv': uv.tolist(),
                'z': xyz[:, 2].tolist(),
                'in_frame': inside.tolist(),
                'dt_ms': (timing[side]['delta_s'] * 1000.0).tolist(),
            }
            sources[side] = {
                **_channel_mapping(ep, pose_ch),
                'field': pose['field'],
                'source_rows': timing[side]['indices'].tolist(),
                'delta_s': timing[side]['delta_s'].tolist(),
                'clock_transform': timing[side]['clock_transform'],
                'frame': spec['coordinate_frame'],
            }

        context.write_result('projected.json', {'sides': projected})
        context.write_result(
            'source-mapping.json',
            {
                'camera': _channel_mapping(ep, video),
                'poses': sources,
                'params': params,
                'transforms': ep.profile.get('transforms'),
                'proves_acquisition_sync': False,
            },
        )
        import shutil
        v_times = np.asarray(video.timestamps, dtype=float)
        diffs = np.diff(v_times)
        pos_diffs = diffs[diffs > 0]
        fps = float(1.0 / np.median(pos_diffs)) if len(pos_diffs) else 20.0
        frames_dir = Path(context.workdir) / '_frames'
        settings = self.settings(params)
        try:
            exported = _export_frames(ep, video.name, frames_dir, camera['image_size'], video.count)
            worker_out = _run_worker(
                context,
                {
                    'settings': settings,
                    'frames_dir': exported,
                    'fps': fps,
                    'workdir': str(context.workdir),
                    'image_size': list(camera['image_size']),
                    'count': video.count,
                    'sides': list(poses),
                },
                python_exe=settings['python'],
                timeout_seconds=settings['timeout_seconds'],
            )
        finally:
            shutil.rmtree(frames_dir, ignore_errors=True)
        if 'ir_unavailable' in worker_out:
            return worker_out

        metrics_map = worker_out.get('metrics')
        if not isinstance(metrics_map, dict):
            raise RuntimeError('Projection worker response missing metrics')

        for side in poses:
            metric = metrics_map.get(side)
            if not isinstance(metric, dict) or metric.get('status') not in {'ok', 'gated', 'no_track'}:
                raise RuntimeError(f'Projection backend did not evaluate side {side}')
            if metric['status'] == 'ok' and (
                metric.get('scoring') == 'coverage_only' or metric.get('proj_in_frame_frac') is None
            ):
                raise RuntimeError('Coverage-only output cannot establish pose alignment')

        selected = {side: metrics_map[side] for side in poses}
        module_report = format_report(build_projection_alignment_module(selected), threshold=SCORE_PASS)
        overlay_video = worker_out.get('overlay_video')
        model_assets = worker_out.get('model_assets_sha256') or {}

        ordered_sides = [s for s in ('L', 'R') if s in selected]
        items = [
            _side_item(
                side,
                selected[side],
                overlay_video=overlay_video,
                proj_data=projected.get(side),
                image_size=camera['image_size'],
            )
            for side in ordered_sides
        ]
        note_parts = [
            f"{SIDE_TARGET[side]} {selected[side]['score']:.1f}"
            if selected[side]['status'] == 'ok'
            else f"{SIDE_TARGET[side]} {selected[side]['status']}"
            for side in ordered_sides
        ]
        note = '，'.join(note_parts)

        reports = []
        for side in ordered_sides:
            side_report = dict(module_report)
            side_report.update(
                side=side,
                metrics=selected,
                side_metric=selected[side],
                assessment_complete=True,
                input_channel=video.name,
                source_mapping={'camera': _channel_mapping(ep, video), 'poses': sources},
                model_assets_sha256=model_assets,
                overlay_video=overlay_video,
                method='sam3_sam2_calibrated_projection_v1',
            )
            reports.append(side_report)

        return package(items, note, reports)


plugin = ProjectionAlignment()
