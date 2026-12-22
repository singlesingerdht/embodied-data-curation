"""Native-PTS indexed image cache shared across cases. Clips remain in source presentation order."""

from dataclasses import asdict
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from time import monotonic
from zipfile import ZipFile

import av
from PIL import Image
from ..src.records import EvidenceRecord
from .locations import locate, cache_roots
from .store import digest, load, save, write


@lru_cache(maxsize=6)
def archive_index(path):
    return {(v["source_video_sha256"], v["native_pts"]): v for v in load(path).values()}


@lru_cache(maxsize=4)
def source_receipt(path):
    return load(path)


class Pixels:
    def __init__(self, edge, folder):
        self.edge = edge
        self.folder = folder
        self.decode_seconds = self.extract_seconds = 0.0
        self.decoded = self.archive_hits = self.cache_hits = 0

    def paths(self, s, i):
        relative = Path(s.sha256) / f"rgb-lanczos-{self.edge}" / str(s.pts[i])
        base = self.folder / relative
        for root in cache_roots():
            old = root / relative
            if not base.with_suffix(".json").exists() and old.with_suffix(".json").is_file():
                return old.with_suffix(".png"), old.with_suffix(".json")
        return base.with_suffix(".png"), base.with_suffix(".json")

    def store(self, s, i, image, source):
        image = image.convert("RGB")
        image.thumbnail((self.edge, self.edge), Image.Resampling.LANCZOS)
        b = BytesIO()
        image.save(b, format="PNG", compress_level=1)
        p, r = self.paths(s, i)
        write(p, b.getvalue())
        save(r, dict(rgb=sha256(image.tobytes()).hexdigest(), png=digest(p), source=source))

    def extract(self, s, indices):
        missing = []
        cached = archive_index(s.archive["index"]) if s.archive else {}
        archive = None
        try:
            for i in sorted(set(indices)):
                p, r = self.paths(s, i)
                if r.is_file():
                    if digest(p) != load(r)["png"]:
                        raise ValueError("pixel cache hash mismatch")
                    self.cache_hits += 1
                    continue
                f = cached.get((s.sha256, s.pts[i]))
                if f and f["native_frame_index"] == i and f["time_base"] == s.time_base:
                    if archive is None:
                        archive = ZipFile(locate(s.archive["zip"]))
                    raw = archive.read(f["frame_id"] + ".jpg")
                    if sha256(raw).hexdigest() != f["jpeg_sha256"]:
                        raise ValueError("archived pixels changed")
                    with Image.open(BytesIO(raw)) as im:
                        self.store(
                            s,
                            i,
                            im,
                            dict(
                                archive=s.archive["zip"], member=f["frame_id"] + ".jpg", hash=f["jpeg_sha256"]
                            ),
                        )
                    self.archive_hits += 1
                else:
                    missing.append(i)
        finally:
            if archive:
                archive.close()
        if not missing:
            return
        # Decode a contiguous interval once, stopping at the final required PTS.
        groups = []
        for i in missing:
            if not groups or s.local(i) - s.local(groups[-1][-1]) > 2:
                groups.append([])
            groups[-1].append(i)
        with av.open(
            str(locate(s.path)),
            mode="r",
            options={"protocol_whitelist": "file", "format_whitelist": "mov,matroska,avi"},
        ) as con:
            stream = con.streams.video[0]
            stream.codec_context.thread_count = 1
            for group in groups:
                need = {s.pts[i]: i for i in group}
                start = monotonic()
                extract = 0.0
                con.seek(s.pts[group[0]], stream=stream, backward=True)
                for f in con.decode(stream):
                    self.decoded += 1
                    if f.pts in need:
                        if str(f.time_base) != s.time_base:
                            raise ValueError("native time base changed")
                        tick = monotonic()
                        self.store(
                            s, need.pop(f.pts), f.to_image(), dict(source_video=s.path, native_pts=f.pts)
                        )
                        extract += monotonic() - tick
                    if not need or (f.pts is not None and f.pts > s.pts[group[-1]]):
                        break
                self.decode_seconds += monotonic() - start - extract
                self.extract_seconds += extract
                if need:
                    raise ValueError("unavailable native PTS " + str(sorted(need)))

    def get(self, ep, r, window, count):
        s = ep.segments[r.segment]
        lo, hi = window
        a, b = s.bounds(lo, hi)
        if b <= a:
            return [], []
        # Uniform in seconds, not frame ordinal. Attach actual VFR time.
        size = max(2, count - 2)
        times = [lo + (i + 0.5) * (hi - lo) / size for i in range(size)]
        indices = []
        for t in times:
            j = s.bounds(t, t)[0]
            pick = min(
                {max(a, min(b - 1, j)), max(a, min(b - 1, j - 1))}, key=lambda i: (abs(s.local(i) - t), i)
            )
            if not indices or pick != indices[-1]:
                indices.append(pick)
        mid = indices[len(indices) // 2]
        indices = sorted(set(indices) | {max(a, mid - 1), min(b - 1, mid + 1)})
        return self.read_indices(r, s, indices)

    def read_indices(self, r, s, indices):
        self.extract(s, indices)
        records = []
        images = []
        for i in indices:
            p, receipt = self.paths(s, i)
            info = load(receipt)
            with Image.open(p) as im:
                rgb = im.convert("RGB")
            if sha256(rgb.tobytes()).hexdigest() != info["rgb"]:
                raise ValueError("RGB cache drift")
            ev = EvidenceRecord(
                r.camera,
                s.id,
                r.id,
                i,
                s.pts[i],
                s.time_base,
                s.local(i),
                s.mapped(s.local(i)),
                s.path,
                s.sha256,
                info["rgb"],
                str(p),
            )
            row = dict(**asdict(ev), pixel_source=info["source"])
            if s.origin:
                proof = source_receipt(s.origin["receipt"])
                row["original_mcap"] = dict(
                    **s.origin,
                    source_pts=proof["frames"][i][0],
                    log_ns=proof["frames"][i][1],
                    message_sequence=proof["frames"][i][2],
                )
            records.append(row)
            images.append(rgb)
        return records, images

    def stats(self):
        return dict(
            video_decode_s=self.decode_seconds,
            frame_extract_s=self.extract_seconds,
            native_frames_decoded=self.decoded,
            archive_hits=self.archive_hits,
            frame_cache_hits=self.cache_hits,
        )
