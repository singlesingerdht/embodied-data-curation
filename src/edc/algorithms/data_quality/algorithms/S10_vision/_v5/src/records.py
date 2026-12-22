"""All domain times are seconds, source display timestamps are integer PTS."""

from dataclasses import dataclass, field
from bisect import bisect_left, bisect_right
from fractions import Fraction
from math import isfinite


def interp(x, y, v):
    if not x[0] - 1e-8 <= v <= x[-1] + 1e-8:
        return None
    i = min(max(0, bisect_right(x, v) - 1), len(x) - 2)
    return y[i] + (min(x[-1], max(x[0], v)) - x[i]) * (y[i + 1] - y[i]) / (x[i + 1] - x[i])


@dataclass
class TimeMappingRecord:
    local: list
    top: list
    source: str

    def __post_init__(self):
        if (
            not self.source
            or len(self.local) != len(self.top)
            or len(self.top) < 2
            or any(
                not all(isfinite(x) for x in a) or any(n <= p for p, n in zip(a, a[1:]))
                for a in (self.local, self.top)
            )
        ):
            raise ValueError("invalid certified curve")

    def clip(self, lo, hi):
        a, b = max(lo, self.top[0]), min(hi, self.top[-1])
        if b - a < 1e-8:
            return None
        if a == self.top[0] and b == self.top[-1]:
            return self
        t = [a] + [v for v in self.top if a + 1e-8 < v < b - 1e-8] + [b]
        return TimeMappingRecord([interp(self.top, self.local, v) for v in t], t, self.source)


@dataclass
class CameraRecord:
    id: str
    role: str


@dataclass
class VideoSegmentRecord:
    id: str
    camera: str
    path: str
    sha256: str
    pts: list
    time_base: str
    duration: float
    maps: list
    archive: dict = field(default_factory=dict)

    origin: dict = field(default_factory=dict)

    def local(self, i):
        return float((self.pts[i] - self.pts[0]) * Fraction(self.time_base))

    def bounds(self, lo, hi):
        base = Fraction(self.time_base)
        return [bisect_left(self.pts, self.pts[0] + Fraction(str(t)) / base) for t in (lo, hi)]

    def mapped(self, t):
        for curve in self.maps:
            if curve.local[0] <= t <= curve.local[-1]:
                return interp(curve.local, curve.top, t)

    def spans(self, lo, hi):
        out = []
        for c in self.maps:
            a, b = max(lo, c.local[0]), min(hi, c.local[-1])
            if a < b:
                out.append([a, b, interp(c.local, c.top, a), interp(c.local, c.top, b)])
        return out

    def inverse_window(self, w):
        for c in self.maps:
            if c.top[0] - 1e-8 <= w[0] < w[1] <= c.top[-1] + 1e-8:
                return [interp(c.top, c.local, t) for t in w]
        raise ValueError("window outside a single certified curve")


@dataclass
class AnnotationRecord:
    id: str
    caption: str
    camera: str
    segment: str
    local: list
    source: dict
    original: dict
    status: str = "complete"
    spans: list = field(default_factory=list)
    native_pts: list = field(default_factory=list)
    time_base: str = ""
    sync: str = "unmapped"
    cues: dict = field(default_factory=dict)


@dataclass
class EpisodeRecord:
    id: str
    primary: str
    cameras: dict
    segments: dict
    annotations: dict
    inputs: dict
    ambiguous: list = field(default_factory=list)


@dataclass
class EvidenceRecord:
    camera: str
    segment: str
    annotation_id: str
    frame_index: int
    pts: int
    time_base: str
    local_s: float
    top_s: float | None
    video: str
    video_sha256: str
    rgb_sha256: str
    pixel_path: str


@dataclass
class VerificationCase:
    id: str
    cohort: str
    members: list
    reason: str
    priority: int
    top_window: list | None = None
    selector: dict = field(default_factory=dict)


@dataclass
class VerificationResult:
    annotation_id: str
    status: str
    field: str
    reason: str
    observation: str
    evidence: list
    suggestion: str = ""
    scope: str = "sampled_window"


def finish(ep):
    if ep.primary not in ep.cameras:
        raise ValueError("missing primary camera")
    # If distinct source segments cover the same physical camera at the same
    # primary time, exclude that ambiguous region from BOTH mappings.
    cuts = {s: [] for s in ep.segments}
    for i, s in enumerate(ep.segments.values()):
        if s.camera not in ep.cameras:
            raise ValueError("unknown camera")
        for p, n in zip(s.maps, s.maps[1:]):
            if p.local[-1] >= n.local[0] or p.top[-1] >= n.top[0]:
                raise ValueError("overlapping clock curves")
        for other in list(ep.segments.values())[i + 1 :]:
            if s.camera != other.camera:
                continue
            for a in s.maps:
                for b in other.maps:
                    lo, hi = max(a.top[0], b.top[0]), min(a.top[-1], b.top[-1])
                    if hi - lo > 1e-7:
                        cuts[s.id].append((lo, hi))
                        cuts[other.id].append((lo, hi))
                        ep.ambiguous.append(dict(segments=[s.id, other.id], top=[lo, hi]))
    for sid, windows in cuts.items():
        s = ep.segments[sid]
        for lo, hi in windows:
            s.maps = [m for c in s.maps for m in (c.clip(c.top[0], lo), c.clip(hi, c.top[-1])) if m]
    for r in ep.annotations.values():
        s = ep.segments[r.segment]
        lo, hi = r.local
        if r.camera != s.camera or not isinstance(r.caption, str) or not 0 <= lo < hi <= s.duration + 1e-5:
            raise ValueError("invalid annotation " + r.id)
        r.spans = s.spans(lo, hi)
        i, j = s.bounds(lo, hi)
        r.native_pts = [s.pts[i], s.pts[j - 1]] if j > i else []
        r.time_base = s.time_base
        covered = sum(b - a for a, b, *_ in r.spans)
        r.sync = "verified" if abs(covered - (hi - lo)) < 1e-6 else "partial" if r.spans else "unmapped"
    return ep
