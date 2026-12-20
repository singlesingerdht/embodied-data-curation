"""Discover Stage1 results and validate the fields used by multiview fusion."""

import hashlib
import json
from pathlib import Path
import re

from ..flora_adapter import SCHEMA_VERSION, is_number, reject_constant
from ..layout import CAMERA_ID_PATTERN, DEFAULT_CAMERAS, camera_selection, validate_camera_id


DEFAULT_CONFIG = Path(__file__).resolve().parents[2] / "config" / "multiview.default.json"
STAGE1_SUFFIX = ".s07_stage1.json"
LEGACY_POLICY = "legacy_scores_1_2"
SUSTAINED_POLICY = "immediate_1_sustained_2"
ACTION_RATIO_POLICY = "immediate_1_action_ratio_2"
TRIPLE_POLICY = "triple_view_1_action_ratio_2"
UNIFIED_POLICY = "triple_view_qualified_low_score"
HEAD_POLICY = "head_front_priority_low_score"
TRIGGER_POLICIES = (LEGACY_POLICY, SUSTAINED_POLICY, ACTION_RATIO_POLICY, TRIPLE_POLICY, UNIFIED_POLICY, HEAD_POLICY)
WINDOW_PARAMETERS = ("core_merge_gap_s", "min_core_window_duration_s", "review_context_before_s", "review_context_after_s")
TRIPLE_PARAMETERS = (*WINDOW_PARAMETERS, "score1_required_cameras", "score2_independent_trigger_enabled", "core_window_rules_enabled")


def finite_float(value):
    number = float(value)
    if not is_number(number):
        reject_constant(value)
    return number


def unique_object(pairs):
    document = {}
    for key, value in pairs:
        if key in document:
            raise ValueError(f"Duplicate JSON object key: {key!r}")
        document[key] = value
    return document


def read_object(path, data=None):
    try:
        if data is None:
            data = path.read_bytes()
        document = json.loads(data.decode("utf-8-sig"), parse_constant=reject_constant,
                              parse_float=finite_float, object_pairs_hook=unique_object)
        if not isinstance(document, dict):
            raise ValueError("JSON root must be an object")
        return document
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"{path}: {exc}") from exc


def load_config(path=DEFAULT_CONFIG, *, reference_camera=None, alignment_mode=None, trigger_policy=None,
                score2_min_duration_s=None, score2_action_ratio_threshold=None, cameras=None,
                score2_independent_trigger_enabled=None, core_window_rules_enabled=None):
    config = read_object(DEFAULT_CONFIG)
    config.setdefault("cameras", DEFAULT_CAMERAS)
    overrides = {}
    if Path(path).resolve() != DEFAULT_CONFIG:
        overrides = read_object(path)
        if overrides.keys() - config.keys():
            raise ValueError(f"Unknown multiview configuration fields: {sorted(overrides.keys() - config.keys())}")
        config.update(overrides)
    if reference_camera is not None:
        config["reference_camera"] = reference_camera
    if alignment_mode is not None:
        config["alignment_mode"] = alignment_mode
    if trigger_policy is not None:
        config["trigger_policy"] = trigger_policy
    if config["trigger_policy"] != HEAD_POLICY and "min_core_window_duration_s" not in overrides:
        config["min_core_window_duration_s"] = 1.0
    if config["trigger_policy"] not in (HEAD_POLICY, UNIFIED_POLICY) and "score2_independent_trigger_enabled" not in overrides:
        config["score2_independent_trigger_enabled"] = True
    if score2_min_duration_s is not None:
        config["score2_min_duration_s"] = score2_min_duration_s
    if score2_action_ratio_threshold is not None:
        config["score2_action_ratio_threshold"] = score2_action_ratio_threshold
    if cameras is not None:
        config["cameras"] = cameras
    selected = camera_selection(config["cameras"])
    config["cameras"] = list(selected) if selected is not None else "all"
    required = camera_selection(config["score1_required_cameras"])
    if required is None or len(required) != 3:
        raise ValueError("score1_required_cameras must name exactly three distinct cameras")
    config["score1_required_cameras"] = list(required)
    for key, override in (("score2_independent_trigger_enabled", score2_independent_trigger_enabled),
                          ("core_window_rules_enabled", core_window_rules_enabled)):
        if override is not None:
            config[key] = override
        if type(config[key]) is not bool:
            raise ValueError(f"{key} must be a boolean")
    if config["trigger_policy"] == UNIFIED_POLICY and config["score2_independent_trigger_enabled"]:
        raise ValueError(f"{UNIFIED_POLICY} requires score2_independent_trigger_enabled=false; "
                         "qualified score 2 participates in the three-camera intersection")
    if config["trigger_policy"] == HEAD_POLICY:
        expected = dict(reference_camera="head_front", score1_required_cameras=list(DEFAULT_CAMERAS),
                        cameras=list(DEFAULT_CAMERAS), score2_action_ratio_threshold=0.30,
                        core_merge_gap_s=0.2, min_core_window_duration_s=0.5, review_context_before_s=1.0,
                        review_context_after_s=1.0, core_window_rules_enabled=True, score2_independent_trigger_enabled=False)
        for key, value in expected.items():
            if config[key] != value:
                raise ValueError(f"{HEAD_POLICY} requires {key}={value}")
    validate_camera_id(config["reference_camera"])
    if selected is not None and config["reference_camera"] not in selected:
        raise ValueError("reference_camera must be included in the selected cameras")
    if config["alignment_mode"] not in ("strict", "assume-zero"):
        raise ValueError("alignment_mode must be strict or assume-zero")
    scores = config["trigger_scores"]
    if (not isinstance(scores, list) or not scores or
            any(type(score) is not int or score not in (1, 2) for score in scores) or
            len(set(scores)) != len(scores)):
        raise ValueError("trigger_scores must be a nonempty list of distinct integers from {1, 2}")
    if config["trigger_policy"] not in TRIGGER_POLICIES:
        raise ValueError(f"trigger_policy must be one of {', '.join(TRIGGER_POLICIES)}")
    if config["trigger_policy"] != LEGACY_POLICY and set(scores) != {1, 2}:
        raise ValueError(f"{config['trigger_policy']} requires trigger_scores [1, 2]")
    ratio = config["score2_action_ratio_threshold"]
    if not is_number(ratio) or not 0 <= ratio <= 1:
        raise ValueError("score2_action_ratio_threshold must be a finite ratio between 0 and 1")
    for key in (*WINDOW_PARAMETERS, "merge_gap_s", "min_review_duration_s", "max_review_duration_s",
                "context_window_s", "score2_min_duration_s"):
        if not is_number(config[key]) or config[key] < 0:
            raise ValueError(f"{key} must be finite and nonnegative")
    if config["max_review_duration_s"] <= 0:
        raise ValueError("max_review_duration_s must be positive")
    rules = config["priority_rules"]
    if not isinstance(rules, dict) or rules.keys() != {"multiview_min_cameras"}:
        raise ValueError("priority_rules must contain multiview_min_cameras")
    count = rules["multiview_min_cameras"]
    if type(count) is not int or count < 2:
        raise ValueError("priority_rules.multiview_min_cameras must be an integer >= 2")
    return config


def load_episode(directory, cameras=DEFAULT_CAMERAS):
    """Keep the whole Stage1 document available and pin each reference by hash."""
    episode_id = directory.name
    selected = camera_selection(cameras)
    sources = {}
    for path in sorted(directory.iterdir()):
        if not path.name.endswith(STAGE1_SUFFIX):
            continue
        camera = path.name[:-len(STAGE1_SUFFIX)]
        if (selected is not None and camera not in selected) or not re.fullmatch(CAMERA_ID_PATTERN, camera) or not path.is_file():
            continue
        blob = path.read_bytes()
        document = read_object(path, blob)
        if document.get("schema_version") != SCHEMA_VERSION or document.get("camera_id") != camera:
            raise ValueError(f"{path}: expected {SCHEMA_VERSION} and camera_id={camera}")
        identity = document.get("episode_id")
        if not isinstance(identity, str) or not identity.strip() or identity != episode_id:
            raise ValueError(f"{path}: Stage1 episode_id {identity!r} does not match directory name {episode_id!r}")
        if (document.get("time_unit") != "seconds" or
                document.get("interval_convention") != "half_open_[start_s,end_s)"):
            raise ValueError(f"{path}: expected Stage1 half-open intervals in seconds")
        for key in ("warnings", "dense_records"):
            rows = document.get(key)
            if rows is not None and (not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows)):
                raise ValueError(f"{path}: {key} must be an array of objects")
        for key, id_field in (("dense_segments", "dense_segment_id"), ("actions", "action_id"),
                              ("anomaly_candidates", "candidate_id")):
            rows = document.get(key)
            if rows is None:
                continue
            if not isinstance(rows, list):
                raise ValueError(f"{path}: {key} must be an array")
            ids = set()
            for row in rows:
                row_id = row.get(id_field) if isinstance(row, dict) else None
                if not isinstance(row_id, str) or not row_id or row_id in ids:
                    raise ValueError(f"{path}: {key} contains a missing or duplicate {id_field}")
                ids.add(row_id)
        sources[camera] = {"document": document, "input_file": path.name,
                           "sha256": hashlib.sha256(blob).hexdigest(), "size_bytes": len(blob)}
    if not sources:
        raise ValueError(f"{directory}: no canonical *{STAGE1_SUFFIX} inputs")
    return episode_id, sources
