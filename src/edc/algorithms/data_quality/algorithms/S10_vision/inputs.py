"""Explicit episode-to-file binding. No discovery by name, FPS or timestamp proximity."""

import json
from math import isfinite
from pathlib import Path, PureWindowsPath
import re


def local(root, value):
    if (
        not isinstance(value, str)
        or not value
        or "\\" in value
        or ":" in value
        or (
            PureWindowsPath(value).anchor
            or any(p in ("", ".", "..") or p.endswith((" ", ".")) for p in value.split("/"))
        )
    ):
        raise ValueError(f"Expected a relative local file: {value!r}")
    p = (root / value).resolve()
    if not p.is_relative_to(root) or not p.is_file():
        raise ValueError(f"Missing file or path outside episode: {value}")
    return p


def unique(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"Duplicate key: {key}")
        out[key] = value
    return out


def manifest(episode, params):
    source = Path(episode.path).resolve()
    path = local(source if source.is_dir() else source.parent, params["manifest"])
    doc = json.loads(path.read_bytes(), object_pairs_hook=unique)
    matches = [s for s in doc["episodes"] if s["id"] == episode.id]
    if len(matches) != 1 or matches[0].get("selector") != episode.selector:
        raise ValueError(f"Expected one matching episode ID and selector for {episode.id}")
    spec = matches[0]
    if spec.get("unit") != "s":
        raise ValueError("Declare segment-local seconds (unit=s)")
    roles = {c["id"]: c["role"] for c in spec["cameras"]}
    primary = spec["primary_camera"]
    if not primary or roles.get(primary) not in ("head", "top"):
        raise ValueError("Declare the Head primary_camera and role head or top")
    if len(roles) != len(spec["cameras"]) or any(not isinstance(v, str) or not v for v in roles.values()):
        raise ValueError("Duplicate cameras or missing roles")
    root = path.parent
    for ref in spec.get("companions", []):
        local(root, ref["path"])
    bindings = []
    seen, channels, videos, annotations = set(), set(), set(), set()
    for segment in spec["segments"]:
        sid, camera, name = segment["id"], segment["camera"], segment["channel"]
        if sid in seen or not sid or camera not in roles or "mcap" in segment:
            raise ValueError(f"Invalid segment, camera or media type: {sid}")
        seen.add(sid)
        channel = episode.channels.get(name)
        if not isinstance(name, str) or not isinstance(sid, str) or not isinstance(camera, str):
            raise ValueError("Channel, segment and camera IDs must be strings")
        if not channel or channel.modality != "rgb" or not channel.image_available:
            raise ValueError(f"{sid}: missing readable RGB channel {name}")
        # Each segment consumes the entire channel. Reusing it could duplicate the timeline.
        video = local(root, segment["video"])
        if name in channels or video in videos:
            raise ValueError(f"{sid}: reused complete channel or video source {name}")
        channels.add(name)
        videos.add(video)
        if not channel.source or video != Path(channel.source).resolve():
            raise ValueError(f"{sid}: video does not match channel source {name}")
        if (
            channel.side in ("left", "right")
            and roles[camera] in ("left_wrist", "right_wrist")
            and roles[camera] != channel.side + "_wrist"
        ):
            raise ValueError(f"{sid}: wrist conflicts with EDC channel side")
        if video.suffix.lower() not in {".mkv", ".mov", ".mp4", ".avi"}:
            raise ValueError(f"{sid}: expected a local video file")
        if not re.fullmatch("[a-f0-9]{64}", segment.get("video_sha256", "")):
            raise ValueError(f"{sid}: provide video_sha256")
        for ann in segment.get("annotations", []):
            file = local(root, ann["path"])
            pointer = ann.get("pointer", "/segments")
            if set(ann.get("fields", {})) - {"id", "start", "end", "caption", "status"}:
                raise ValueError(f"{sid}: unknown annotation field mapping")
            if not pointer.startswith("/") or (file, pointer) in annotations:
                raise ValueError(f"{sid}: invalid or reused annotation pointer")
            annotations.add((file, pointer))
            if not re.fullmatch("[a-f0-9]{64}", ann.get("sha256", "")):
                raise ValueError(f"{sid}: provide annotation sha256")
            if (
                ann.get("unit", "s") != "s"
                or ann.get("camera", camera) != camera
                or ann.get("segment_id", sid) != sid
            ):
                raise ValueError(f"{sid}: annotation unit or source mismatch")
        if "time_mapping" in segment:
            ref = segment["time_mapping"]
            local(root, ref["path"])
            if not re.fullmatch("[a-f0-9]{64}", ref.get("sha256", "")):
                raise ValueError(f"{sid}: provide clock certificate sha256")
        bindings.append(
            dict(
                parameter="manifest",
                channel=name,
                source=channel.source,
                selector=episode.selector,
                episode_id=episode.id,
                segment=sid,
                camera=camera,
                role=roles[camera],
                time_source=channel.time_source,
                clock=channel.clock,
                source_mapping=channel.source_mapping,
                count=channel.count,
                video_sha256=segment["video_sha256"],
            )
        )
    if not any(t["camera"] == primary and t.get("annotations") for t in spec["segments"]):
        raise ValueError("Missing Head video or FLORA annotation")
    return path, spec, bindings


def seconds(value):
    return type(value) in (int, float) and isfinite(value)


def validate_provenance(row, spec, segment):
    for key, expected in (
        ("camera", segment["camera"]),
        ("segment_id", segment["id"]),
        ("episode_id", spec["id"]),
        ("unit", "s"),
    ):
        if row.get(key, expected) != expected:
            raise ValueError(f"Annotation {key} mismatch in {segment['id']}")


def validate_row(row, fields, spec, segment):
    validate_provenance(row, spec, segment)
    if not all(seconds(row[fields[k]]) for k in ("start", "end")):
        raise ValueError("Expected finite annotation start/end seconds")


def validate_proof(proof, segment, duration):
    if proof.get("unit", "s") != "s" or proof.get("camera", segment["camera"]) != segment["camera"]:
        raise ValueError("Invalid clock unit or camera")
    if proof["status"] != "verified":
        return
    if proof.get("time_source") == "synthetic" or not proof["curves"]:
        raise ValueError("A verified clock needs explicit, non-synthetic curves")
    for curve in proof["curves"]:
        if not all(seconds(t) for t in curve["local"] + curve["top"]) or not all(
            0 <= t <= duration + 1e-5 for t in curve["local"]
        ):
            raise ValueError(f"Clock outside local video or non-finite time: {segment['id']}")


def packet_index(path, checksum):
    """In-process equivalent of the V5 first-video-stream packet / frame probe."""
    import av

    opts = {"protocol_whitelist": "file", "format_whitelist": "mov,matroska,avi"}
    with av.open(path, options=opts) as con:
        stream = con.streams.video[0]
        tb = stream.time_base
        duration = float(f"{float((stream.duration or 0) * tb):.6f}")
        count = stream.frames
        packets = sorted(
            (p.pts, p.duration or 0) for p in con.demux(stream) if p.pts is not None and not p.is_discard
        )
    pts = [p for p, _ in packets]
    if not pts or len(set(pts)) != len(pts) or len(pts) != count:
        with av.open(path, options=opts) as con:
            packets = [(f.pts, f.duration or 0) for f in con.decode(video=0)]
            pts = [p for p, _ in packets]
    if not pts or None in pts or any(b <= a for a, b in zip(pts, pts[1:])):
        raise ValueError("Unsupported display PTS")
    return pts, str(tb), max(duration, float((pts[-1] - pts[0] + packets[-1][1]) * tb))
