"""Adapter registry and source/clock validation. The verification engine consumes records only."""

import json
from ...inputs import packet_index, validate_proof, validate_provenance, validate_row, unique
from pathlib import Path
import yaml

from ..src.records import (
    AnnotationRecord,
    CameraRecord,
    EpisodeRecord,
    TimeMappingRecord,
    VideoSegmentRecord,
    finish,
)
from .locations import locate
from .store import digest, signature, unique_map


def document(p):
    if p.suffix.lower() in (".yml", ".yaml"):

        class UniqueLoader(yaml.SafeLoader):
            def construct_mapping(self, node, deep=False):
                self.flatten_mapping(node)
                return unique(self.construct_pairs(node, deep=deep))

        return yaml.load(p.read_text(encoding="utf-8"), Loader=UniqueLoader)
    return json.loads(p.read_bytes(), object_pairs_hook=unique)


def bound(path, inputs, expected=None):
    path = str(locate(path).resolve(strict=True))
    if path not in inputs:
        inputs[path] = digest(path)
    if expected and inputs[path] != expected:
        raise ValueError("input hash mismatch " + path)
    return path


def manifest_adapter(spec, path):
    inputs = {}
    bound(path, inputs)
    cams = unique_map([CameraRecord(**c) for c in spec["cameras"]], lambda c: c.id)
    segs = []
    rows = []
    for entry in spec.get("companions", []):
        bound(path.parent / entry["path"], inputs, entry.get("sha256"))
    for t in spec["segments"]:
        origin = {}
        video = bound(path.parent / t["video"], inputs, t.get("video_sha256"))
        pts, tb, dur = packet_index(video, inputs[video])
        curves = []
        if "time_mapping" in t:
            k = t["time_mapping"]
            source = bound(path.parent / k["path"], inputs, k["sha256"])
            proof = document(Path(source))
            validate_proof(proof, t, dur)
            if proof["status"] == "verified":
                if (
                    proof["episode_id"],
                    proof["segment_id"],
                    proof["video_sha256"],
                    proof["primary_camera"],
                ) != (spec["id"], t["id"], inputs[video], spec["primary_camera"]):
                    raise ValueError("clock certificate belongs to another track")
                curves = [TimeMappingRecord(c["local"], c["top"], source) for c in proof["curves"]]
        segs.append(
            VideoSegmentRecord(
                t["id"], t["camera"], video, inputs[video], pts, tb, dur, curves, origin=origin
            )
        )
        for source in t.get("annotations", []):
            f = bound(path.parent / source["path"], inputs, source.get("sha256"))
            doc = document(Path(f))
            fields = dict(start="start_s", end="end_s", caption="caption", **{})
            fields.update(source.get("fields", {}))
            pointer = source.get("pointer", "/segments")
            raw = doc
            collection = None
            for token in pointer.split("/")[1:]:
                key = token.replace("~1", "/").replace("~0", "~")
                collection = raw
                raw = raw[int(key) if isinstance(raw, list) else key]
            if isinstance(collection, dict):
                validate_provenance(collection, spec, t)
            if not isinstance(raw, list):
                raise ValueError("annotation pointer must select a list")
            for n, row in enumerate(raw):
                validate_row(row, fields, spec, t)
                ptr = pointer + "/" + str(n)
                aid = (
                    row[fields["id"]]
                    if "id" in fields
                    else signature([spec["id"], t["id"], source["path"], ptr])
                )
                original_id = aid if "id" in fields else None
                if not isinstance(aid, str) or aid.startswith("~s10:"):
                    aid = "~s10:" + json.dumps(
                        aid, ensure_ascii=False, separators=(",", ":"), allow_nan=False
                    )
                rows.append(
                    AnnotationRecord(
                        aid,
                        row[fields["caption"]],
                        t["camera"],
                        t["id"],
                        [row[fields["start"]], row[fields["end"]]],
                        dict(file=f, sha256=inputs[f], pointer=ptr, original_id=original_id),
                        row,
                        row.get(fields.get("status", "status"), "complete"),
                    )
                )
    ep = EpisodeRecord(
        spec["id"],
        spec["primary_camera"],
        cams,
        unique_map(segs, lambda s: s.id),
        unique_map(rows, lambda r: r.id),
        inputs,
    )
    return finish(ep)
