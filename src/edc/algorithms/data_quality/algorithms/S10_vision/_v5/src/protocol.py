"""Grounding and strict, program-bound video decisions."""

from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import json
from PIL import Image
from .locations import locate, cache_roots
from .store import load, digest, signature


class Invalid(ValueError):
    def __init__(self, code, detail=""):
        self.code = code
        super().__init__(code + (" " + detail if detail else ""))


def strict_json(raw):
    def unique(items):
        result = {}
        for k, v in items:
            if k in result:
                raise Invalid("duplicate_key", k)
            result[k] = v
        return result

    try:
        data = json.loads(
            raw,
            object_pairs_hook=unique,
            parse_constant=lambda _: (_ for _ in ()).throw(Invalid("nonfinite")),
        )
    except json.JSONDecodeError as err:
        text = raw.rstrip()
        tail = text[err.pos :]
        truncated = (
            err.msg.startswith("Unterminated string")
            or err.pos >= len(text)
            or (
                err.msg == "Expecting value"
                and any(word.startswith(tail) for word in ("true", "false", "null"))
            )
        )
        raise Invalid("truncated_json" if truncated else "malformed_json", str(err)) from err
    if not isinstance(data, dict):
        raise Invalid("not_object")
    return data


@lru_cache(maxsize=1024)
def _pixels(path, size, png_stamp, receipt_stamp):
    f = Path(path)
    info = load(f.with_suffix(".json"))
    if digest(f) != info["png"]:
        raise Invalid("cache_file_digest")
    with Image.open(f) as img:
        pixels = img.convert("RGB")
    if sha256(pixels.tobytes()).hexdigest() != info["rgb"]:
        raise Invalid("cache_rgb_digest")
    if pixels.size != size:
        pixels = pixels.resize(size, Image.Resampling.LANCZOS)
    return info["rgb"], sha256(pixels.tobytes()).hexdigest()


def manifest(ep, plan, key, window, refs, request_tag):
    members = plan["edges"][key]["atoms"]
    scope = signature([ep.id, key, window, request_tag])[:16]
    records = {}
    labels = {}
    if not any(a <= window[0] < window[1] <= b for a, b in plan["edges"][key]["windows"]):
        raise Invalid("clock_hole")
    for label, r in refs.items():
        seg = ep.segments[r["segment"]]
        i = r["frame_index"]
        t = seg.local(i)
        top = seg.mapped(t)
        if not 0 <= i < len(seg.pts) or (
            seg.sha256,
            seg.path,
            seg.pts[i],
            seg.time_base,
            t,
            top,
            seg.camera,
        ) != (r["video_sha256"], r["video"], r["pts"], r["time_base"], r["local_s"], r["top_s"], r["camera"]):
            raise Invalid("clock_or_source")
        path = locate(r["pixel_path"]).resolve(strict=True)
        if not any(path.is_relative_to(root) for root in cache_roots()):
            raise Invalid("foreign_cache")
        if (path.parent.parent.name, path.stem) != (seg.sha256, str(seg.pts[i])):
            raise Invalid("pixel_source")
        receipt = path.with_suffix(".json")
        if _pixels(
            str(path), tuple(r["input_size"]), path.stat().st_mtime_ns, receipt.stat().st_mtime_ns
        ) != (r["rgb_sha256"], r["input_rgb_sha256"]):
            raise Invalid("image_hash")
        attachments = r["attached_atoms"]
        if not attachments or any(a not in members for a in attachments):
            raise Invalid("foreign_atom")
        if r["annotation_id"] not in [plan["atoms"][a]["parent"] for a in attachments]:
            raise Invalid("foreign_annotation")
        for atom in attachments:
            row = ep.annotations[plan["atoms"][atom]["parent"]]
            if row.segment != seg.id or row.camera != seg.camera:
                raise Invalid("foreign_track")
            lo, hi = seg.inverse_window(window)
            phase = "before" if t < lo - 1e-8 else "after" if t >= hi else "during"
            if (
                phase != r["phase"]
                or phase == "during"
                and (
                    top is None
                    or not window[0] - 1e-7 <= top <= window[1] + 1e-7
                    or not row.local[0] - 1e-7 <= t < row.local[1] + 1e-7
                )
            ):
                raise Invalid("foreign_time")
            alias = "AB"[members.index(atom)]
            eid = f"{scope}.{alias}{i}"
            if eid in records:
                raise Invalid("duplicate_frame")
            records[eid] = dict(
                evidence_id=eid,
                episode_id=ep.id,
                annotation_id=row.id,
                atom=atom,
                side=alias,
                camera_id=row.camera,
                original_video_id=seg.id,
                original_video=seg.path,
                video_sha256=seg.sha256,
                frame_index=i,
                pts=seg.pts[i],
                time_base=seg.time_base,
                native_timestamp=t,
                top_timestamp=top,
                image_hash=r["input_rgb_sha256"],
                phase=phase,
                pixel_path=str(path),
                input_size=r["input_size"],
                source=row.source,
                clock_scope="joint_core" if phase == "during" else "local_context",
            )
            labels[label, atom] = eid
    return records, labels
