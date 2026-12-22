from .records import AnnotationRecord, CameraRecord, EpisodeRecord, TimeMappingRecord, VideoSegmentRecord
from .store import signature


def thaw(raw):
    segs = {}
    for k, v in raw["segments"].items():
        segs[k] = VideoSegmentRecord(**dict(v, maps=[TimeMappingRecord(**c) for c in v["maps"]]))
    return EpisodeRecord(
        raw["id"],
        raw["primary"],
        {k: CameraRecord(**v) for k, v in raw["cameras"].items()},
        segs,
        {k: AnnotationRecord(**v) for k, v in raw["annotations"].items()},
        raw["inputs"],
        raw["ambiguous"],
    )


def episode_path(eid):
    return "episode-" + signature(eid)[:18]
