"""SAM3-seeded windowed SAM2 arm tracking and optional projection overlay rendering.

All model dependencies (torch, cv2, PIL, transformers, sam2) are imported lazily
inside functions so algorithm discovery stays lightweight in CPU-only environments.
"""
import gc
import glob
import json
import os
from pathlib import Path
import shutil
import tempfile

import numpy as np

DETECT_PROMPT = 'robot arm'
DETECT_GATE = 0.30
RESEED_STRIDE = 5
MIN_AREA = 300
MAX_AREA_FRAC = 0.60
WINDOW = 2000

SAM2_CFG = {
    'large': ('sam2.1_hiera_large.pt', 'configs/sam2.1/sam2.1_hiera_l.yaml'),
    'base_plus': ('sam2.1_hiera_base_plus.pt', 'configs/sam2.1/sam2.1_hiera_b+.yaml'),
    'small': ('sam2.1_hiera_small.pt', 'configs/sam2.1/sam2.1_hiera_s.yaml'),
}


def read_video(path):
    import cv2

    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise ValueError(f'Failed to open video: {path}')
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
    frames = []
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        frames.append(frame)
    cap.release()
    if not frames:
        raise ValueError(f'Video contains zero decodable frames: {path}')
    return frames, fps


class Sam3Detector:
    """SAM3 image detector returning highest-scoring non-fullscreen box per image half."""

    def __init__(self, sam3_dir, *, prompt=DETECT_PROMPT, gate=DETECT_GATE):
        from transformers import Sam3Model, Sam3Processor

        self.prompt = prompt
        self.gate = float(gate)
        self.model = Sam3Model.from_pretrained(str(sam3_dir), local_files_only=True).to('cuda').eval()
        self.proc = Sam3Processor.from_pretrained(str(sam3_dir), local_files_only=True)

    @staticmethod
    def _to_numpy(value):
        import torch

        if torch.is_tensor(value):
            return value.detach().to(torch.float32).cpu().numpy()
        items = list(value)
        if items and torch.is_tensor(items[0]):
            return np.stack([t.detach().to(torch.float32).cpu().numpy() for t in items])
        return np.asarray(items, dtype=np.float32)

    def detect(self, frame_bgr, width, height):
        import cv2
        from PIL import Image
        import torch

        pil = Image.fromarray(cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB))
        inp = self.proc(images=pil, text=self.prompt, return_tensors='pt').to('cuda')
        with torch.no_grad(), torch.autocast('cuda', enabled=False):
            out = self.model(**inp)
            res = self.proc.post_process_instance_segmentation(
                out, threshold=self.gate, mask_threshold=0.5, target_sizes=[(height, width)]
            )[0]
        boxes = self._to_numpy(res['boxes'])
        scores = self._to_numpy(res['scores'])
        rmasks = self._to_numpy(res['masks']) if len(res['masks']) else np.zeros((0, height, width))
        per = {
            'L': {'conf': 0.0, 'box': None, 'mask': None},
            'R': {'conf': 0.0, 'box': None, 'mask': None},
        }
        for i, (box, score) in enumerate(zip(boxes, scores)):
            if (box[2] - box[0]) > 0.85 * width:
                continue
            side = 'L' if (box[0] + box[2]) / 2 < width / 2 else 'R'
            if float(score) > per[side]['conf']:
                mask = np.asarray(rmasks[i]).reshape(height, width) > 0.5 if i < len(rmasks) else None
                per[side] = {
                    'conf': float(score),
                    'mask': mask,
                    'box': [
                        max(0.0, float(box[0])),
                        max(0.0, float(box[1])),
                        min(float(width), float(box[2])),
                        min(float(height), float(box[3])),
                    ],
                }
        return per

    def detect_batch(self, frames_bgr, width, height):
        import cv2
        from PIL import Image
        import torch

        pils = [Image.fromarray(cv2.cvtColor(f, cv2.COLOR_BGR2RGB)) for f in frames_bgr]
        inp = self.proc(images=pils, text=[self.prompt] * len(pils), return_tensors='pt').to('cuda')
        with torch.no_grad(), torch.autocast('cuda', dtype=torch.bfloat16):
            out = self.model(**inp)
            results = self.proc.post_process_instance_segmentation(
                out, threshold=self.gate, mask_threshold=0.5, target_sizes=[(height, width)] * len(pils)
            )
        out_list = []
        for res in results:
            boxes = self._to_numpy(res['boxes'])
            scores = self._to_numpy(res['scores'])
            rmasks = self._to_numpy(res['masks']) if len(res['masks']) else np.zeros((0, height, width))
            per = {'L': {'conf': 0.0, 'mask': None}, 'R': {'conf': 0.0, 'mask': None}}
            for i, (box, score) in enumerate(zip(boxes, scores)):
                if (box[2] - box[0]) > 0.85 * width:
                    continue
                side = 'L' if (box[0] + box[2]) / 2 < width / 2 else 'R'
                if float(score) > per[side]['conf']:
                    mask = np.asarray(rmasks[i]).reshape(height, width) > 0.5 if i < len(rmasks) else None
                    per[side] = {'conf': float(score), 'mask': mask}
            out_list.append(per)
        return out_list


def visible_of(masks, shape):
    height, width = shape
    areas = masks.reshape(len(masks), -1).sum(1)
    return (areas >= MIN_AREA) & (areas <= MAX_AREA_FRAC * height * width), areas


def _bbox_of(mask, shape):
    height, width = shape
    area = int(mask.sum())
    if area < MIN_AREA or area > MAX_AREA_FRAC * height * width:
        return None
    ys, xs = np.nonzero(mask)
    return [float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max())]


def track_hybrid(predictor, det, frames, frame_dir, n, shape, *, window=WINDOW, gate=DETECT_GATE):
    import torch

    height, width = shape
    d0 = det.detect(frames[0], width, height)
    obj, obj_of = {}, {}
    for side in ('L', 'R'):
        if d0[side]['conf'] >= gate and d0[side]['box']:
            oid = len(obj) + 1
            obj[side] = oid
            obj_of[oid] = side
    detect_conf = {s: round(d0[s]['conf'], 3) for s in ('L', 'R')}
    out = {side: np.zeros((n, height, width), dtype=bool) for side in obj}
    reseed_count = {side: 0 for side in obj}
    if not obj:
        return out, detect_conf, {}, reseed_count

    all_jpgs = sorted(glob.glob(os.path.join(frame_dir, '[0-9]*.jpg')))
    seed_box = {side: d0[side]['box'] for side in obj}

    for wstart in range(0, n, window):
        wend = min(wstart + window, n)
        wobj = {s: obj[s] for s in obj if seed_box[s] is not None}
        if wobj:
            wdir = os.path.join(frame_dir, f'win_{wstart}')
            os.makedirs(wdir, exist_ok=True)
            for li, gi in enumerate(range(wstart, wend)):
                link = os.path.join(wdir, f'{li:06d}.jpg')
                if not os.path.exists(link):
                    os.symlink(all_jpgs[gi], link)
            with torch.inference_mode(), torch.autocast('cuda', dtype=torch.bfloat16):
                state = predictor.init_state(
                    video_path=wdir, offload_video_to_cpu=True, offload_state_to_cpu=True
                )
                predictor.reset_state(state)
                for side, oid in wobj.items():
                    predictor.add_new_points_or_box(
                        inference_state=state,
                        frame_idx=0,
                        obj_id=oid,
                        box=np.array(seed_box[side], np.float32),
                    )
                for fi_local, ids, logits in predictor.propagate_in_video(state, start_frame_idx=0, reverse=False):
                    gfi = wstart + fi_local
                    for k, oi in enumerate(list(ids)):
                        side = obj_of.get(int(oi))
                        if side is not None:
                            out[side][gfi] = (logits[k, 0] > 0.0).cpu().numpy()
            del state
            gc.collect()
            torch.cuda.empty_cache()
            shutil.rmtree(wdir, ignore_errors=True)

        dd = det.detect(frames[wend], width, height) if wend < n else None
        for side in obj:
            seed_box[side] = None
            if dd is not None and dd[side]['conf'] >= gate and dd[side]['box']:
                seed_box[side] = dd[side]['box']
            else:
                for gfi in range(wend - 1, wstart - 1, -1):
                    bb = _bbox_of(out[side][gfi], shape)
                    if bb is not None:
                        seed_box[side] = bb
                        break

    lost = {side: ~visible_of(out[side], shape)[0] for side in obj}
    any_lost = np.zeros(n, dtype=bool)
    for side in obj:
        any_lost |= lost[side]
    lost_frames = np.nonzero(any_lost)[0].tolist()
    batch_size = 6
    for k in range(0, len(lost_frames), batch_size):
        chunk = lost_frames[k:k + batch_size]
        results = det.detect_batch([frames[f] for f in chunk], width, height)
        for f, dd in zip(chunk, results):
            for side in obj:
                if lost[side][f] and dd[side]['conf'] >= gate and dd[side]['mask'] is not None:
                    out[side][f] = dd[side]['mask']
                    reseed_count[side] += 1

    return out, detect_conf, {s: {'frame': 0, 'box': d0[s]['box']} for s in obj}, reseed_count


def load_frames_dir(frame_dir):
    import cv2

    jpgs = sorted(glob.glob(os.path.join(str(frame_dir), '[0-9]*.jpg')))
    if not jpgs:
        raise ValueError(f'Frame directory contains zero JPEG frames: {frame_dir}')
    frames = []
    for path in jpgs:
        frame = cv2.imread(path)
        if frame is None:
            raise ValueError(f'Failed to decode frame: {path}')
        frames.append(frame)
    return frames, jpgs


def run_tracking(video_or_dir, out_dir, *, sam2_dir, sam3_dir, model='large', gate=DETECT_GATE, fps=0.0):
    import cv2
    from sam2.build_sam import build_sam2_video_predictor
    import torch

    if not torch.cuda.is_available():
        raise ImportError('SAM2/SAM3 tracking requires CUDA')
    if model not in SAM2_CFG:
        raise ValueError(f'Unsupported SAM2 model: {model}')

    source = Path(video_or_dir)
    temp_frame_dir = None
    if source.is_dir():
        frames, _ = load_frames_dir(source)
        frame_dir = str(source)
        effective_fps = float(fps or 0.0)
    else:
        frames, effective_fps = read_video(source)
        temp_frame_dir = tempfile.mkdtemp(prefix='edc_sam2_')
        frame_dir = temp_frame_dir
        for i, frame in enumerate(frames):
            cv2.imwrite(os.path.join(frame_dir, f'{i:06d}.jpg'), frame)

    height, width = frames[0].shape[:2]
    n = len(frames)

    try:
        det = Sam3Detector(sam3_dir, gate=gate)
        ckpt, cfg = SAM2_CFG[model]
        predictor = build_sam2_video_predictor(cfg, str(Path(sam2_dir) / ckpt), device=torch.device('cuda'))
        masks_by_side, detect_conf, anchors, reseed_count = track_hybrid(
            predictor, det, frames, frame_dir, n, (height, width), gate=gate
        )
    finally:
        if temp_frame_dir is not None:
            shutil.rmtree(temp_frame_dir, ignore_errors=True)

    sides, packed = {}, {}
    for side, masks in masks_by_side.items():
        vis, areas = visible_of(masks, (height, width))
        centers = [None] * n
        for i in np.nonzero(vis)[0]:
            ys, xs = np.nonzero(masks[i])
            centers[i] = [float(xs.mean()), float(ys.mean())]
        sides[side] = {
            'center': centers,
            'area': [int(a) for a in areas],
            'visible': [bool(v) for v in vis],
            'bbox': [None] * n,
            'score': [None] * n,
            'anchor': anchors[side],
            'reseeds': reseed_count[side],
        }
        packed[f'{side}_packed'] = np.packbits(masks.reshape(n, -1), axis=1)

    out_root = Path(out_dir)
    np.savez_compressed(out_root / 'masks.npz', **packed)
    tracked = {
        'width': width,
        'height': height,
        'fps': effective_fps,
        'tracker': 'sam2win+sam3fill',
        'model': model,
        'detect_gate': gate,
        'reseed_stride': RESEED_STRIDE,
        'detect': detect_conf,
        'sides': sides,
    }
    (out_root / 'tracked.json').write_text(json.dumps(tracked, ensure_ascii=False), encoding='utf-8')
    return tracked


def render_overlay_video(video_or_dir, workdir, sides, output_path, *, fps=0.0, frame_indices=None):
    """Render SAM arm masks and calibrated EEF projections for visual review (optionally sliced to problem frames)."""
    import cv2
    from .metrics import load_masks

    root = Path(workdir)
    source = Path(video_or_dir)
    if source.is_dir():
        frames, _ = load_frames_dir(source)
        effective_fps = float(fps or 20.0)
    else:
        frames, effective_fps = read_video(source)
    height, width = frames[0].shape[:2]
    projected = json.loads((root / 'projected.json').read_text(encoding='utf-8')).get('sides', {})
    masks_map = {side: load_masks(root, side, (height, width)) for side in sides}
    colors = {'L': (255, 160, 0), 'R': (0, 215, 255)}
    selected_indices = sorted({i for i in frame_indices if 0 <= i < len(frames)}) if frame_indices is not None else list(range(len(frames)))

    writer = cv2.VideoWriter(
        str(output_path),
        cv2.VideoWriter_fourcc(*'mp4v'),
        effective_fps if effective_fps > 0 else 20.0,
        (width, height),
    )
    try:
        for i in selected_indices:
            canvas = frames[i].copy()
            for side in sides:
                color = colors.get(side, (0, 255, 0))
                masks = masks_map.get(side)
                if masks is not None and i < len(masks) and masks[i].any():
                    tint = np.zeros_like(canvas)
                    tint[masks[i]] = color
                    canvas = cv2.addWeighted(canvas, 1.0, tint, 0.35, 0.0)
                proj = projected.get(side)
                if proj and i < len(proj.get('in_frame', [])) and proj['in_frame'][i]:
                    u, v = int(round(proj['uv'][i][0])), int(round(proj['uv'][i][1]))
                    if 0 <= u < width and 0 <= v < height:
                        cv2.circle(canvas, (u, v), 7, (0, 0, 255), -1)
                        cv2.circle(canvas, (u, v), 9, color, 2)
                        cv2.putText(canvas, side, (u + 10, max(20, v - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)
            cv2.putText(canvas, f'#{i}', (14, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 3)
            cv2.putText(canvas, f'#{i}', (14, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (20, 20, 20), 1)
            writer.write(canvas)
    finally:
        writer.release()
    return str(output_path)
