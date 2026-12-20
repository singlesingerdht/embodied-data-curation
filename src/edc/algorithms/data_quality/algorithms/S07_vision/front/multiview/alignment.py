"""Monotone mappings into a chosen reference video's clock."""

from bisect import bisect_right
from dataclasses import dataclass
from typing import Optional

from ..flora_adapter import is_number
from ..layout import DEFAULT_CAMERAS, camera_selection, validate_camera_id
from .inputs import read_object


SYNC_FILENAME = "multiview.sync.json"


def span(start, end):
    return {"start_s": start, "end_s": end}


def as_span(bounds):
    return span(*bounds) if bounds is not None else None


def intersect(left, right):
    if left is None or right is None:
        return None
    start, end = max(left[0], right[0]), min(left[1], right[1])
    return (start, end) if end > start else None


def video_duration(document):
    value = document.get("duration_s")
    return float(value) if is_number(value) and value > 0 else None


def warn(warnings, code, message, source=None):
    item = {"code": code, "severity": "warning", "message": message}
    if source is not None:
        item["source"] = source
    warnings.append(item)


def interpolate(value, inputs, outputs):
    if value == inputs[-1]:
        return outputs[-1]
    index = min(bisect_right(inputs, value) - 1, len(inputs) - 2)
    ratio = (value - inputs[index]) / (inputs[index + 1] - inputs[index])
    return outputs[index] + ratio * (outputs[index + 1] - outputs[index])


@dataclass(frozen=True)
class TimeMapping:
    method: str
    source: str
    duration_s: Optional[float]
    reference_duration_s: float
    offset_s: float = 0.0
    camera_anchors: tuple = ()
    reference_anchors: tuple = ()

    @property
    def status(self):
        if self.method == "reference_identity":
            return "reference"
        return "assumed" if self.method == "assumed_zero_offset" else "provided"

    @property
    def domain(self):
        if self.duration_s is None:
            return None
        if self.camera_anchors:
            return self.camera_anchors[0], self.camera_anchors[-1]
        return 0.0, self.duration_s

    def to_reference(self, value):
        """Evaluate a time within the calibrated camera domain."""
        domain = self.domain
        if domain is None or not is_number(value) or not domain[0] <= value <= domain[1]:
            raise ValueError(f"Camera time {value!r} is outside the mapping domain {domain}")
        if self.camera_anchors:
            return interpolate(value, self.camera_anchors, self.reference_anchors)
        return value + self.offset_s

    def to_camera(self, value):
        """Invert a reference time within the mapped camera domain."""
        domain = self.mapped_domain
        if domain is None or not is_number(value) or not domain[0] <= value <= domain[1]:
            raise ValueError(f"Reference time {value!r} is outside the mapped domain {domain}")
        if self.camera_anchors:
            return interpolate(value, self.reference_anchors, self.camera_anchors)
        return value - self.offset_s

    @property
    def mapped_domain(self):
        domain = self.domain
        return tuple(map(self.to_reference, domain)) if domain is not None else None

    @property
    def reference_coverage(self):
        return intersect(self.mapped_domain, (0.0, self.reference_duration_s))

    def metadata(self):
        params = {"offset_s": self.offset_s, "formula": "t_reference = t_camera + offset_s"}
        if self.camera_anchors:
            params = {"anchors": [dict(camera_s=camera, reference_s=reference)
                                  for camera, reference in zip(self.camera_anchors, self.reference_anchors)],
                      "extrapolation": False}
        return {"alignment_method": self.method, "alignment_status": self.status,
                "trust_source": self.source, "parameters": params,
                "camera_domain": as_span(self.domain), "mapped_domain": as_span(self.mapped_domain),
                "reference_coverage": as_span(self.reference_coverage)}


def supplied_mapping(spec, camera_id, duration, reference_duration):
    message = f"Invalid synchronization for {camera_id}"
    if not isinstance(spec, dict) or not isinstance(spec.get("source"), str) or not spec["source"].strip():
        raise ValueError(f"{message}: a nonempty source for trusted timing is required")
    method = spec.get("method")
    if method == "fixed_offset" and spec.keys() == {"method", "source", "offset_s"}:
        offset = spec["offset_s"]
        if not is_number(offset):
            raise ValueError(f"{message}: offset_s must be finite")
        if duration is not None and (not is_number(duration + offset) or duration + offset <= offset):
            raise ValueError(f"{message}: offset does not preserve a finite positive mapped video span")
        return TimeMapping(method, spec["source"], duration, reference_duration, float(offset))
    if method == "piecewise_linear" and spec.keys() == {"method", "source", "anchors"}:
        anchors = spec["anchors"]
        if not isinstance(anchors, list) or len(anchors) < 2:
            raise ValueError(f"{message}: at least two anchors are required")
        camera_times, reference_times = [], []
        for anchor in anchors:
            if not isinstance(anchor, dict) or anchor.keys() != {"camera_s", "reference_s"}:
                raise ValueError(f"{message}: every anchor needs camera_s and reference_s")
            for key, series, limit in (("camera_s", camera_times, duration),
                                       ("reference_s", reference_times, reference_duration)):
                value = anchor[key]
                if not is_number(value) or value < 0 or (limit is not None and value > limit):
                    raise ValueError(f"{message}: anchor {key}={value!r} is outside the video time range")
                if series and value <= series[-1]:
                    raise ValueError(f"{message}: anchors must be strictly increasing in both clocks")
                series.append(float(value))
        return TimeMapping(method, spec["source"], duration, reference_duration,
                           camera_anchors=tuple(camera_times), reference_anchors=tuple(reference_times))
    raise ValueError(f"{message}: use fixed_offset with offset_s or piecewise_linear with anchors")


def prepare_alignment(episode_id, sources, config, sync_file, warnings):
    reference = config["reference_camera"]
    if reference not in sources:
        raise ValueError(f"Reference camera {reference!r} is missing; available: {', '.join(sources)}")
    reference_duration = video_duration(sources[reference]["document"])
    if reference_duration is None:
        raise ValueError(f"Reference camera {reference!r} has no valid positive duration_s")
    specs = {}
    if sync_file is not None:
        manifest = read_object(sync_file)
        if (manifest.keys() != {"episode_id", "reference_camera", "cameras"} or
                manifest["episode_id"] != episode_id or manifest["reference_camera"] != reference or
                not isinstance(manifest["cameras"], dict)):
            raise ValueError(f"{sync_file}: expected matching episode_id, reference_camera and a cameras object")
        selected = camera_selection(config.get("cameras", DEFAULT_CAMERAS))
        specs = {}
        for camera, spec in manifest["cameras"].items():
            validate_camera_id(camera)
            if selected is not None and camera not in selected:
                continue
            if camera not in sources or camera == reference:
                raise ValueError(f"{sync_file}: unexpected mapped camera {camera!r}")
            specs[camera] = spec
    missing = [camera for camera in sources if camera != reference and camera not in specs]
    if missing and config["alignment_mode"] == "strict":
        raise ValueError(f"Strict alignment requires trusted synchronization for: {', '.join(missing)}. "
                         f"Provide {SYNC_FILENAME} or --sync-file, or explicitly use --alignment-mode assume-zero for testing.")

    mappings = {}
    for camera, source in sources.items():
        duration = video_duration(source["document"])
        if camera == reference:
            mapping = TimeMapping("reference_identity", "Reference video clock", duration, reference_duration)
        elif camera in specs:
            mapping = supplied_mapping(specs[camera], camera, duration, reference_duration)
        else:
            mapping = TimeMapping("assumed_zero_offset", "Explicit assume-zero mode; synchronization unverified",
                                  duration, reference_duration)
        mappings[camera] = mapping
        ref = {"camera_id": camera, "input_file": source["input_file"]}
        if duration is None:
            warn(warnings, "INVALID_CAMERA_DURATION", "Video duration unavailable; camera has no usable mapped coverage.", ref)
        elif mapping.reference_coverage is None:
            warn(warnings, "NO_CAMERA_TIME_OVERLAP", "Mapped video domain does not intersect the reference video.", ref)
        elif mapping.reference_coverage != (0.0, reference_duration):
            warn(warnings, "PARTIAL_CAMERA_TIME_COVERAGE", "Mapped video domain covers only part of the reference video.", ref)
        if mapping.camera_anchors and mapping.domain != (0.0, duration):
            warn(warnings, "PARTIAL_ANCHOR_DOMAIN", "Times outside the anchor domain are retained without extrapolation.", ref)
        if mapping.mapped_domain and mapping.mapped_domain != mapping.reference_coverage:
            warn(warnings, "MAPPED_VIDEO_OUTSIDE_REFERENCE", "Part or all of the mapped video lies outside the reference video.", ref)
    if missing:
        warn(warnings, "ASSUMED_SYNCHRONIZATION", "Real cross-camera synchronization was not verified. "
             "Zero offset is assumed only for these cameras: " + ", ".join(missing))
        status, method = "assumed", "assumed_zero_offset"
    elif len(mappings) == 1:
        status, method = "reference_only", "reference_identity"
    else:
        status, method = "aligned", "provided_mappings"
    return mappings, {"alignment_status": status, "alignment_method": method,
                      "alignment_mode": config["alignment_mode"], "sync_file": str(sync_file) if sync_file else None,
                      "assumed_cameras": missing}
