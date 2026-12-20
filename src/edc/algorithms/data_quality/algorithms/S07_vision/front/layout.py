"""Strict per-camera filenames shared by discovery and the FLORA adapter."""

from dataclasses import dataclass
from pathlib import Path, PurePath
import re


CAMERA_ID_PATTERN = r"[A-Za-z0-9][A-Za-z0-9_-]*"
DEFAULT_CAMERAS = ("head_front", "camera1", "camera3")


def validate_camera_id(camera_id):
    if not isinstance(camera_id, str) or re.fullmatch(CAMERA_ID_PATTERN, camera_id) is None:
        raise ValueError("camera_id must match " + CAMERA_ID_PATTERN + "; path separators and dots are forbidden.")
    return camera_id


def camera_selection(value):
    """Return selected IDs, or None for explicit discovery of all cameras."""
    if value == "all":
        return None
    if isinstance(value, str):
        value = [camera.strip() for camera in value.split(",")]
    if not isinstance(value, (tuple, list)) or not value:
        raise ValueError("cameras must be a nonempty camera list or 'all'")
    cameras = tuple(validate_camera_id(camera) for camera in value)
    if len(set(cameras)) != len(cameras):
        raise ValueError("cameras must not contain duplicate IDs")
    return cameras


@dataclass(frozen=True)
class CameraFiles:
    episode_dir: PurePath
    camera_id: str

    @property
    def annotation(self):
        return self.episode_dir / (self.camera_id + ".annotation.json")

    @property
    def dense(self):
        return self.episode_dir / (self.camera_id + ".dense.jsonl")

    @property
    def output(self):
        return self.episode_dir / (self.camera_id + ".s07_stage1.json")


def camera_files(episode_dir, camera_id):
    validate_camera_id(camera_id)
    directory = episode_dir if isinstance(episode_dir, PurePath) else Path(episode_dir)
    return CameraFiles(directory, camera_id)


def discover_cameras(episode_dir):
    """Union of exact new-format prefixes, including incomplete pairs.

    Matching is case-sensitive on every OS, as it will be on Linux. No fixed
    camera list, suffix fallback, content inference or recursive search.
    """
    cameras = set()
    for entry in Path(episode_dir).iterdir():
        for suffix in (".annotation.json", ".dense.jsonl"):
            if entry.name.endswith(suffix):
                prefix = entry.name[:-len(suffix)]
                if re.fullmatch(CAMERA_ID_PATTERN, prefix) and entry.is_file():
                    cameras.add(prefix)
    return sorted(cameras)
