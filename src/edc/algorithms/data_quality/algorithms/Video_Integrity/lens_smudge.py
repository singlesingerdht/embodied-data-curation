"""视频完整性的镜头污渍子检查。

污渍粘在镜头上，有三个特点，在均匀抽出的若干帧上逐像素检查：
    1. 每帧都在：同一位置 90% 以上的帧都比周围暗
    2. 中间浓、往外变淡、边缘发虚：由内到外暗度逐圈下降，附近最陡的边缘不超过 MAX_SHARP（笔、洞、黑色物体边缘清楚）
    3. 是圆的一团：往外 RADIUS 像素的 8 个方向都明显变淡（桌子边缘的阴影是长条，会被排除）
满足三点、且中心比周围暗 min_dark 以上就报。
"""
import cv2
import numpy as np
from pathlib import Path

WIDTH = 320         # 抽出的帧缩到这个宽度
MIN_PERSIST = 0.9   # 至少多少比例的帧这里偏暗
MAX_SHARP = 9       # 附近最陡的边不能超过这个值（越小越虚）；笔、黑色物体一般 10 以上
RADIUS = 10         # 往外走多少像素检查是否变淡
BORDER = 12         # 画面边缘不判（鱼眼边缘本来就暗）


def box(m, k):
    """以每个像素为中心、半径 k 的方框平均。"""
    return cv2.blur(m, (2 * k + 1, 2 * k + 1))


def find_smudge(frames):
    """frames: (N, 高, 宽, 3) RGB。返回 (中心暗度, 位置信息)；没找到返回 (0.0, None)。"""
    darks, grads = [], []
    for im in frames:
        g = cv2.cvtColor(im, cv2.COLOR_RGB2GRAY).astype(np.float32)
        small = cv2.GaussianBlur(g, (0, 0), 1.5)
        big = cv2.GaussianBlur(g, (0, 0), 15)
        darks.append((big - small) / (big + 10))   # 比周围暗多少（相对亮度）
        gm = np.hypot(cv2.Sobel(small, cv2.CV_32F, 1, 0), cv2.Sobel(small, cv2.CV_32F, 0, 1)) / 8
        grads.append(cv2.dilate(gm, np.ones((21, 21), np.uint8)))  # 附近 10 像素内最陡的边
    darks, grads = np.array(darks), np.array(grads)
    md = np.median(darks, 0)
    p3, p6, p10, p15 = (box(md, k) for k in (3, 6, 10, 15))
    persist = (np.array([box(d, 3) for d in darks]) > 0.05).mean(0)
    sharp = np.median(grads, 0)

    ok = (persist > MIN_PERSIST) & (sharp < MAX_SHARP)                        # 特点 1 + 边缘发虚
    ok &= (p3 > p6) & (p6 > p10) & (p10 > p15) & (p15 < 0.5 * p3)           # 特点 2：由内到外变淡
    sm = box(md, 2)
    around = [np.roll(sm, (int(round(RADIUS * np.sin(a))), int(round(RADIUS * np.cos(a)))), (0, 1))
              for a in np.arange(8) * np.pi / 4]
    ok &= np.max(around, 0) < 0.5 * sm                                       # 特点 3：8 个方向都变淡
    ok[:BORDER] = ok[-BORDER:] = False
    ok[:, :BORDER] = ok[:, -BORDER:] = False
    if not ok.any():
        return 0.0, None
    score = np.where(ok, p3, 0)
    y, x = np.unravel_index(score.argmax(), score.shape)
    h, w = md.shape
    return float(score[y, x]), {'x': round(x / w, 3), 'y': round(y / h, 3), 'dark': round(float(p3[y, x]), 3),
                                'sharpness': round(float(sharp[y, x]), 1)}


def evidence(frames, spot, path):
    """开头、中间、结尾 3 帧并排，红框标出污渍位置。"""
    h, w = frames.shape[1:3]
    x, y, r = int(spot['x'] * w), int(spot['y'] * h), 20
    row = []
    for k in (0, len(frames) // 2, len(frames) - 1):
        im = frames[k].copy()
        cv2.rectangle(im, (x - r, y - r), (x + r, y + r), (255, 0, 0), 1)
        row.append(im)
    if not cv2.imwrite(str(path), cv2.cvtColor(np.concatenate(row, 1), cv2.COLOR_RGB2BGR)):
        raise OSError(f"Cannot write lens-smudge evidence: {path}")


class Sampler:
    """Keep only uniform smudge samples from the frame-quality decode pass."""

    def __init__(self, count, n=30, min_dark=.2):
        if type(count) is not int or count <= 0:
            raise ValueError('Lens-smudge check requires a positive source frame count')
        self.count = count
        self.indices = sorted(set(np.linspace(0, count - 1, n).astype(int).tolist()))
        self.wanted = set(self.indices)
        self.frames = {}
        self.min_dark = min_dark
        self.error = None

    def wants(self, index):
        return index in self.wanted

    def observe(self, index, bgr):
        if not self.wants(index) or self.error is not None:
            return
        try:
            h, w = bgr.shape[:2]
            self.frames[index] = cv2.resize(bgr[:, :, ::-1],
                (WIDTH, round(h * WIDTH / w)), interpolation=cv2.INTER_AREA)
        except Exception as exc:
            self.error = exc

    def read_source(self, episode, name):
        """Read original pixels when the container check uses a derived video."""
        iterator = None
        count = 0
        try:
            iterator = iter(episode.iter_frames(name))
            for frame in iterator:
                if frame['index'] != count:
                    raise ValueError('Lens-smudge input requires contiguous source frame indices')
                pixels = np.asarray(frame['image'])
                if pixels.dtype != np.uint8 or pixels.ndim != 3 or pixels.shape[2] != 3 or not pixels.size:
                    raise ValueError('Lens-smudge input requires nonempty uint8 RGB pixels')
                self.observe(count, pixels[:, :, ::-1])
                count += 1
            if count != self.count:
                raise ValueError(f'Decoded {count} frames, expected {self.count}')
        except Exception as exc:
            self.error = exc
        finally:
            close = getattr(iterator, 'close', None)
            if close:
                try:
                    close()
                except Exception as exc:
                    self.error = exc

    def report(self, name, workdir=None):
        report = {'input_channel': name, 'threshold': self.min_dark,
                  'sample_indices': sorted(self.frames), 'expected_sample_indices': self.indices,
                  'sampled_frames': len(self.frames), 'sampling': 'uniform_source_frames',
                  'score_unit': 'relative_darkness'}
        try:
            if self.error is not None:
                raise self.error
            missing = sorted(self.wanted - self.frames.keys())
            if missing:
                raise ValueError(f'Lens-smudge samples unavailable at source frames: {missing}')
            frames = np.stack([self.frames[i] for i in self.indices])
            dark, spot = find_smudge(frames)
            found = dark >= self.min_dark
            report.update(score=round(dark, 3), smudge=spot,
                verdict='NEEDS_REVIEW' if found else 'ACCEPTABLE', passed=not found,
                assessment_complete=True, processing_status='completed',
                reasons=[f"疑似镜头污渍：画面 ({spot['x']:.2f}, {spot['y']:.2f}) 处持续出现边缘发虚的暗斑，"
                         f"比周围暗 {dark:.0%}"] if found else [])
            if found and workdir is not None:
                path = Path(workdir) / f"smudge-{name.strip('/').replace('/', '_')}.jpg"
                evidence(frames, spot, path)
                report['evidence'] = path.name
        except Exception as exc:
            report.update(assessment_complete=False, processing_status='processing_error',
                passed=None, verdict='NOT_APPLICABLE', reasons=[f'{type(exc).__name__}: {exc}'])
        return report


def attach(result, report):
    """Keep native darkness separate from video scores and preserve failure status."""
    result['lens_smudge'] = report
    result['score_scope'] = 'frame_and_container_checks_excluding_lens_smudge'
    if report.get('score') is not None:
        result.setdefault('item_metrics', {})['lens_smudge_darkness'] = report['score']
    if not report['assessment_complete']:
        # Keep the completed subchecks' native decision as evidence, without
        # assigning a data verdict to this incomplete combined assessment.
        result['frame_and_container_verdict'] = result.get('verdict')
        result.update(assessment_complete=False, passed=None, verdict=None)
        if 'ir_unavailable' not in result:
            result.update(processing_status='processing_error',
                ir_unavailable={'error': '镜头污渍检查未完成：' + '；'.join(report['reasons'])})
        return
    if report['verdict'] == 'NEEDS_REVIEW' and result.get('verdict') == 'ACCEPTABLE':
        result.update(verdict='NEEDS_REVIEW', passed=False)
