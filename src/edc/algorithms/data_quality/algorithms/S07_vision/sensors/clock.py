"""Local image-based clock checks. No legacy clock, event file or learned model."""
from dataclasses import dataclass
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

import av
import numpy as np


NS = 1_000_000_000
ALGORITHM = "head_luma_mutual_nearest_piecewise_holdout_v1"
THUMBNAIL = dict(width=64, height=36, format="gray", interpolation="AREA")
DECODER_THREADS = 4
MATCH_BATCH = 256
MAX_RMSE = 6.0
ALTERNATIVE_NS = 200_000_000
MARGIN = 0.12
RATIO = 0.85
MAX_FRAME_STEP_NS = 120_000_000
MAX_MATCH_STEP_NS = 400_000_000
MAX_RESIDUAL_NS = 65_000_000
MIN_HOLDOUTS = 2
FIT_STEP = 12
MIN_SLOPE, MAX_SLOPE = 0.72, 1.35
MAX_SPAN_NS = 2 * NS


def parameters(head):
    """The actual parameters used below, also bound into the clock cache key."""
    return dict(algorithm=ALGORITHM, sampling=dict(stride=1, thumbnail=THUMBNAIL.copy(),
                decoder_threads=DECODER_THREADS, topic=head, pts="message_ns,mp4_first_pts"),
                match=dict(batch=MATCH_BATCH, max_rmse=MAX_RMSE, alternative_ns=ALTERNATIVE_NS,
                           margin=MARGIN, ratio=RATIO, max_frame_step_ns=MAX_FRAME_STEP_NS,
                           max_match_step_ns=MAX_MATCH_STEP_NS, max_residual_ns=MAX_RESIDUAL_NS,
                           min_holdouts=MIN_HOLDOUTS, fit_step=FIT_STEP, min_slope=MIN_SLOPE,
                           max_slope=MAX_SLOPE, max_span_ns=MAX_SPAN_NS),
                numpy=np.__version__, pyav=av.__version__)


def _thumbnail(frame, scaler):
    image = scaler.reformat(frame, **THUMBNAIL)
    return np.asarray(image.to_ndarray(), dtype=np.float32).ravel()


def _bag_frames(recording):
    codec = av.CodecContext.create("h264", "r")
    codec.thread_count = DECODER_THREADS
    scaler = av.video.reformatter.VideoReformatter()
    stamps = recording.streams[recording.head].native
    origin = int(stamps[0])
    for t, payload in zip(stamps, recording.packets, strict=True):
        packet = av.Packet(payload)
        packet.time_base = Fraction(1, NS)
        packet.pts = int(t) - origin
        for frame in codec.decode(packet):
            if frame.pts is not None:
                yield origin + frame.pts, _thumbnail(frame, scaler)
    for frame in codec.decode(None):
        if frame.pts is not None:
            yield origin + frame.pts, _thumbnail(frame, scaler)


def _mp4_frames(path):
    with av.open(str(path)) as reader:
        video = reader.streams.video[0]
        video.thread_count = DECODER_THREADS
        scaler = av.video.reformatter.VideoReformatter()
        origin = None
        for frame in reader.decode(video):
            if frame.pts is None:
                raise ValueError("reference video lacks a PTS")
            pts = frame.pts * frame.time_base
            if origin is None:
                origin = pts
            yield round((pts - origin) * NS), _thumbnail(frame, scaler)


def _samples(frames):
    stamps, images = zip(*frames)
    stamps = np.asarray(stamps, dtype=np.int64)
    if len(stamps) < 4 or np.any(np.diff(stamps) <= 0):
        raise ValueError("non-monotone or insufficient image times")
    return stamps, np.stack(images)


def match(source, reference):
    """Mutual nearest luma thumbnails, with a distinct alternative outside 0.20 s."""
    src_t, x = source
    ref_t, y = reference
    # Keep a bounded working matrix; reject indistinguishable still/repeated images.
    xx = np.sum(x*x, axis=1)
    yy = np.sum(y*y, axis=1)
    best = np.full(len(x), np.inf)
    inverse = np.full(len(x), -1)
    candidates = []
    for base in range(0, len(y), MATCH_BATCH):
        z = y[base:base+MATCH_BATCH]
        dist = z @ x.T
        dist *= -2
        dist += xx
        dist += yy[base:base+len(z), None]
        np.maximum(dist, 0, out=dist)
        idx = dist.argmin(axis=0)
        val = dist[idx, np.arange(len(x))]
        better = val < best
        inverse[better] = base + idx[better]
        best[better] = val[better]
        for j, i in enumerate(dist.argmin(axis=1)):
            row = dist[j]
            error = float(np.sqrt(row[i] / x.shape[1]))
            if error > MAX_RMSE:
                continue
            a, b = np.searchsorted(src_t, [src_t[i]-ALTERNATIVE_NS, src_t[i]+ALTERNATIVE_NS])
            other = min(row[:a].min(initial=np.inf), row[b:].min(initial=np.inf))
            if error + MARGIN < RATIO * np.sqrt(other / x.shape[1]):
                candidates.append((int(i), base+j))
    return [(i, j) for i, j in candidates if inverse[i] == j]


@dataclass(frozen=True)
class Segment:
    start: int
    stop: int
    a: int
    b: int
    residual: int
    uncertainty: int
    held_out: int

    def at(self, t):
        return self.a + round((int(t)-self.start) * (self.b-self.a) / (self.stop-self.start))


def fit(src, ref, matches):
    """Fit short spans to endpoints, validate on interior image pairs withheld from fitting."""
    blocks = []
    for pair in matches:
        i, j = pair
        if blocks:
            p, q = blocks[-1][-1]
            new = (i <= p or j <= q or src[i]-src[p] > MAX_MATCH_STEP_NS
                   or ref[j]-ref[q] > MAX_MATCH_STEP_NS
                   or np.any(np.diff(src[p:i+1]) > MAX_FRAME_STEP_NS)
                   or np.any(np.diff(ref[q:j+1]) > MAX_FRAME_STEP_NS))
        if not blocks or new:
            blocks.append([])
        blocks[-1].append(pair)
    segments = []
    for block in blocks:
        start = 0
        while start + MIN_HOLDOUTS + 1 < len(block):
            end = min(start + FIT_STEP, len(block)-1)
            if len(block) - 1 - end < MIN_HOLDOUTS + 1:
                end = len(block)-1
            p, q = block[start]
            i, j = block[end]
            points = block[start+1:end]
            start = end
            x, y, a, b = map(int, (src[p], src[i], ref[q], ref[j]))
            slope = (b-a) / (y-x)
            if not MIN_SLOPE <= slope <= MAX_SLOPE or y-x > MAX_SPAN_NS:
                continue
            residual = max(abs(int(ref[v])-a-round((int(src[u])-x)*slope)) for u, v in points)
            if residual > MAX_RESIDUAL_NS:
                continue
            frame_margin = int(np.max(np.diff(ref[q:j+1]))) + round(np.max(np.diff(src[p:i+1])) * slope)
            segments.append(Segment(x, y, a, b, residual, residual + frame_margin, len(points)))
    # Drop out-of-order support rather than creating a second mapping of the same time.
    clean = []
    for seg in segments:
        if not clean or (seg.start >= clean[-1].stop and seg.a >= clean[-1].b):
            clean.append(seg)
    return clean


class Clock:
    def __init__(self, segments, duration_s, diagnostics=None):
        self.segments = segments
        self.runs = []
        for seg in segments:
            if not self.runs or self.runs[-1][-1].stop != seg.start or self.runs[-1][-1].b != seg.a:
                self.runs.append([])
            self.runs[-1].append(seg)
        holes = []
        last = 0
        for group in self.runs:
            if group[0].a > last:
                holes.append([last/NS, group[0].a/NS])
            last = group[-1].b
        if last/NS < duration_s:
            holes.append([last/NS, duration_s])
        self.report = dict(method=ALGORITHM,
                           status="partial" if segments and holes else ("covered" if segments else "unmapped"),
                           diagnostics=diagnostics or {}, reference_gaps_s=holes,
                           coverage_s=sum((g[-1].b-g[0].a) / NS for g in self.runs),
                           max_holdout_error_s=max((s.residual / NS for s in segments), default=None),
                           segment_columns=["native_first_ns", "native_last_ns", "ref_first_s", "ref_last_s",
                                            "max_residual_s", "estimated_error_s", "holdout_count"],
                           segments=[[str(s.start), str(s.stop), s.a/NS, s.b/NS, s.residual/NS,
                                      s.uncertainty/NS, s.held_out] for s in segments])

    def project(self, start, stop):
        """Only project a fully covered native span within one continuous run."""
        for group in self.runs:
            if group[0].start <= start <= stop <= group[-1].stop:
                hit = [s for s in group if s.start <= stop and s.stop >= start]
                return [hit[0].at(start)/NS, hit[-1].at(stop)/NS], max(s.uncertainty for s in hit)/NS
        return None, None


def build_clock(ep, recording, shared=None):
    with ThreadPoolExecutor(max_workers=2) as pool:
        src = shared.get("samples") if shared is not None else None
        if src is None:
            bag = pool.submit(_samples, _bag_frames(recording))
        ref = _samples(_mp4_frames(ep.reference))
        if src is None:
            src = bag.result()
            if shared is not None:
                shared["samples"] = src
    if not np.array_equal(src[0], recording.streams[recording.head].native):
        raise ValueError("H.264 presentation stamps differ from recorded image stamps")
    if len(ref[0]) != ep.context["views"]["head_front"]["dense_records"][0]["num_frames"]:
        raise ValueError("reference video frame count differs from FLORA")
    matches = match(src, ref)
    segments = fit(src[0], ref[0], matches)
    return Clock(segments, ep.context["reference_duration_s"],
                 dict(ros_frames=len(src[0]), reference_frames=len(ref[0]), mutual_pairs=len(matches),
                      holdouts=sum(s.held_out for s in segments), continuous_runs=sum(
                          i == 0 or s.start != segments[i-1].stop or s.a != segments[i-1].b
                          for i, s in enumerate(segments))))
