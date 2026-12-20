"""Read FLORA exports without repairing or discarding original evidence.

All normalized times are episode-relative seconds. Invalid records remain in the
output but cannot trigger candidates. Action completion is annotation metadata.
"""

import hashlib
import json
import math
from pathlib import Path

from .layout import camera_files


SCHEMA_VERSION = "s07_stage1_v1.1"


def issue(document, code, message, source=None, severity="warning"):
    item = {"code": code, "severity": severity, "message": message}
    if source is not None:
        item["source"] = source
    document["warnings"].append(item)


def is_number(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def reject_constant(value):
    raise ValueError("Non-finite JSON number: " + value)


def empty_document(episode_id, camera_id):
    return {
        "schema_version": SCHEMA_VERSION,
        "episode_id": episode_id,
        "camera_id": camera_id,
        "duration_s": None,
        "time_unit": "seconds",
        "interval_convention": "half_open_[start_s,end_s)",
        "source_files": [],
        "annotation_metadata": {},
        "actions": [],
        "dense_records": [],
        "dense_segments": [],
        "clips": [],
        "invalid_clips": None,
        "anomaly_candidates": [],
        "warnings": [],
        "processing_status": "failed",
        "extension_interfaces": {
            "grm_progress": {"status": "not_deployed", "observations": []},
            "reserved_event_fields": [
                "operation_failure", "state_regression", "no_progress",
                "retry", "stagnation_cause"
            ],
            "note": "Stage 2 supplies event decisions and progress observations; dense scores are quality evidence, not progress or attempt identifiers."
        }
    }


def source_ref(file_id, pointer="", line=None, record_index=None):
    ref = {"file_id": file_id, "json_pointer": pointer}
    if line is not None:
        ref["line_number"] = line
    if record_index is not None:
        ref["record_index"] = record_index
    return ref


def read_source(path, file_id, document):
    entry = {"file_id": file_id, "path": path.name, "exists": path.is_file()}
    document["source_files"].append(entry)
    try:
        data = path.read_bytes()
        entry.update(sha256=hashlib.sha256(data).hexdigest(), size_bytes=len(data))
        return data.decode("utf-8-sig")
    except (OSError, UnicodeError) as exc:
        issue(document, "SOURCE_READ_ERROR", str(exc), source_ref(file_id), "error")
        return None


def time_value(raw, stem, document, ref):
    """Accept explicit seconds or milliseconds; never infer an unlabelled unit."""
    key, ms_key = stem + "_s", stem + "_ms"
    if key in raw:
        value = raw[key]
        if not is_number(value):
            issue(document, "INVALID_TIME", key + " must be a finite number.", ref, "error")
            return None
        if ms_key in raw:
            if not is_number(raw[ms_key]) or abs(value - raw[ms_key] / 1000) > 1e-9:
                issue(document, "CONFLICTING_TIME_UNITS", key + " and " + ms_key + " disagree; seconds retained.", ref, "error")
                return None
        return value
    if ms_key in raw:
        value = raw[ms_key]
        if is_number(value):
            issue(document, "TIME_UNIT_CONVERTED", ms_key + " converted to seconds; original retained.", ref)
            return value / 1000
        issue(document, "INVALID_TIME", ms_key + " must be a finite number.", ref, "error")
    else:
        issue(document, "MISSING_TIME", "Missing " + key + " (or " + ms_key + ").", ref, "error")
    return None


def duration_value(raw, document, ref):
    value = time_value(raw, "duration", document, ref)
    if value is not None and value <= 0:
        issue(document, "INVALID_DURATION", "Video duration must be positive.", ref, "error")
        return None
    return value


def interval(raw, duration, document, ref):
    if not isinstance(raw, dict):
        issue(document, "INVALID_SEGMENT", "Interval record must be an object.", ref, "error")
        return None, None, False
    start = time_value(raw, "start", document, ref)
    end = time_value(raw, "end", document, ref)
    valid = start is not None and end is not None
    if valid and (start < 0 or end <= start):
        issue(document, "INVALID_INTERVAL", "Require 0 <= start_s < end_s; values retained without clipping.", ref, "error")
        valid = False
    if start is not None and end is not None and duration is not None and (start > duration or end > duration):
        issue(document, "TIME_OUT_OF_BOUNDS", "Interval exceeds its own source duration; values retained.", ref, "error")
        valid = False
    if duration is None:
        valid = False
    return start, end, valid


def array_field(raw, name, document, ref, required=False):
    if name not in raw:
        issue(document, "MISSING_FIELD", "Missing " + name + ".", ref, "error" if required else "warning")
        return []
    if not isinstance(raw[name], list):
        issue(document, "INVALID_FIELD", name + " must be an array.", ref, "error")
        return []
    return raw[name]


def parse_annotation(text, document):
    ref = source_ref("annotation")
    try:
        raw = json.loads(text, parse_constant=reject_constant)
    except (ValueError, RecursionError) as exc:
        issue(document, "ANNOTATION_PARSE_ERROR", str(exc), ref, "error")
        return None
    if not isinstance(raw, dict):
        issue(document, "ANNOTATION_TYPE_ERROR", "Annotation root must be an object.", ref, "error")
        return None
    document["annotation_raw"] = raw
    document["annotation_metadata"] = {key: value for key, value in raw.items() if key != "segments"}
    duration = duration_value(raw, document, ref)
    segments = array_field(raw, "segments", document, ref, required=True)
    if not segments:
        issue(document, "EMPTY_ACTIONS", "No action records supplied.", ref)
    for index, item in enumerate(segments):
        item_ref = source_ref("annotation", "/segments/" + str(index))
        start, end, valid = interval(item, duration, document, item_ref)
        data = item if isinstance(item, dict) else {}
        caption = data.get("caption")
        if not isinstance(caption, str) or not caption.strip():
            issue(document, "MISSING_ACTION_DESCRIPTION", "Action caption is missing or is not a non-empty string.", item_ref)
        document["actions"].append({
            "action_id": "action_{:04d}".format(index + 1),
            "start_s": start, "end_s": end, "description": caption if isinstance(caption, str) else None,
            "annotation_status": data.get("status"),
            "segmentation_provenance": data.get("segmentation_provenance"),
            "valid": valid, "source": item_ref, "raw": item,
            "anomaly_candidate_ids": []
        })
    ordered = sorted((a for a in document["actions"] if a["valid"]), key=lambda a: a["start_s"])
    active = []
    for action in ordered:
        active = [previous for previous in active if previous["end_s"] > action["start_s"]]
        for previous in active:
            issue(document, "ACTION_OVERLAP", previous["action_id"] + " overlaps " + action["action_id"] + "; both retained.", action["source"])
        active.append(action)
    return duration


def parse_clips(raw, record_id, duration, document, ref):
    clips = array_field(raw, "clips", document, ref)
    invalid_ids, blocked_spans = [], []
    unknown_validity = False
    unlocated_invalid = 0
    for index, clip in enumerate(clips):
        clip_ref = dict(ref, json_pointer="/clips/" + str(index))
        start, end, time_valid = interval(clip, duration, document, clip_ref)
        data = clip if isinstance(clip, dict) else {}
        flag = data.get("valid")
        clip_id = record_id + "_clip_{:04d}".format(index + 1)
        if type(flag) is not bool:
            unknown_validity = True
            issue(document, "UNKNOWN_CLIP_VALIDITY", "Clip valid must be explicitly true or false; its span is not trusted.", clip_ref)
        if flag is False:
            invalid_ids.append(clip_id)
            if not time_valid:
                unlocated_invalid += 1
        if flag is not True or not time_valid:
            if time_valid:
                blocked_spans.append((start, end, clip_id))
            else:
                unknown_validity = True
        document["clips"].append({
            "clip_id": clip_id, "record_id": record_id, "start_s": start, "end_s": end,
            "valid": flag if type(flag) is bool else None, "time_valid": time_valid,
            "source": clip_ref, "raw": clip
        })
    reported = raw.get("invalid_clips")
    count_valid = type(reported) is int and reported >= 0
    if not count_valid:
        issue(document, "INVALID_CLIP_COUNT", "invalid_clips missing or not a non-negative integer; observed flags retained.", ref)
        reported = None
    observed = len(invalid_ids)
    if reported is not None and reported != observed:
        issue(document, "INVALID_CLIP_COUNT_MISMATCH", "Reported invalid_clips={} but observed {} false clip flags.".format(reported, observed), ref)
    # No location means no way to distinguish normal fallback scores from evidence.
    record_blocked = (reported is not None and reported > observed) or unlocated_invalid > 0
    if "clips" in raw and not isinstance(raw["clips"], list):
        record_blocked = True
    if unknown_validity and any(c["record_id"] == record_id and not c["time_valid"] for c in document["clips"]):
        record_blocked = True
    if reported is None and not clips:
        record_blocked = True
    if reported or observed or unknown_validity:
        issue(document, "INVALID_OR_UNKNOWN_CLIPS", "Invalid/unknown clip spans are excluded from candidate evidence; unlocated invalid clips exclude the whole Dense record.", ref)
    return {
        "reported_count": reported, "observed_invalid_count": observed,
        "effective_count": max(reported or 0, observed), "invalid_clip_ids": invalid_ids,
        "unlocated_invalid_count": max((reported or 0) - observed, 0) + unlocated_invalid,
        "record_evidence_blocked": record_blocked
    }, blocked_spans


def parse_dense(text, document):
    durations = []
    nonempty_lines = 0
    for line_number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        nonempty_lines += 1
        ref = source_ref("dense", line=line_number, record_index=nonempty_lines - 1)
        record_id = "dense_record_{:04d}".format(nonempty_lines)
        try:
            raw = json.loads(line, parse_constant=reject_constant)
        except (ValueError, RecursionError) as exc:
            issue(document, "DENSE_PARSE_ERROR", str(exc), ref, "error")
            document["dense_records"].append({"record_id": record_id, "source": ref, "parsed": False, "raw_text": line})
            continue
        if not isinstance(raw, dict):
            issue(document, "DENSE_TYPE_ERROR", "Each JSONL line must be an object.", ref, "error")
            document["dense_records"].append({"record_id": record_id, "source": ref, "parsed": False, "raw": raw})
            continue
        duration = duration_value(raw, document, ref)
        if duration is not None:
            durations.append({"record_id": record_id, "duration_s": duration})
        validity, blocked_spans = parse_clips(raw, record_id, duration, document, ref)
        document["dense_records"].append({
            "record_id": record_id, "source": ref, "parsed": True, "duration_s": duration,
            "clip_validity": validity, "raw": raw
        })
        segments = array_field(raw, "segments", document, ref, required=True)
        if not segments:
            issue(document, "EMPTY_DENSE_SEGMENTS", "No fine-grained Dense segments; per_second is not substituted.", ref)
        for index, item in enumerate(segments):
            item_ref = dict(ref, json_pointer="/segments/" + str(index))
            start, end, valid = interval(item, duration, document, item_ref)
            data = item if isinstance(item, dict) else {}
            score = data.get("score")
            score_valid = type(score) is int and score in (1, 2, 3)
            if not score_valid:
                issue(document, "INVALID_SCORE", "score must be integer 1, 2 or 3; raw value retained.", item_ref, "error")
            for field in ("label", "rationale"):
                if field not in data:
                    issue(document, "MISSING_FIELD", "Missing Dense " + field + ".", item_ref)
            reasons = []
            if not valid:
                reasons.append("invalid_time_or_duration")
            if not score_valid:
                reasons.append("invalid_score")
            if validity["record_evidence_blocked"]:
                reasons.append("unlocated_invalid_or_unknown_clip")
            blocking_ids = []
            if start is not None and end is not None:
                blocking_ids = [cid for a, b, cid in blocked_spans if min(end, b) > max(start, a)]
            if blocking_ids:
                reasons.append("overlaps_invalid_or_unknown_clip")
            if blocking_ids or validity["record_evidence_blocked"]:
                issue(document, "DENSE_EVIDENCE_EXCLUDED", "Dense interval retained but not trusted, including any score 3 fallback.", item_ref)
            document["dense_segments"].append({
                "dense_segment_id": record_id + "_segment_{:04d}".format(index + 1),
                "record_id": record_id, "start_s": start, "end_s": end,
                "score": score if score_valid else None, "label": data.get("label"),
                "rationale": data.get("rationale"), "valid": valid and score_valid,
                "evidence_eligible": not reasons, "exclusion_reasons": reasons,
                "blocking_clip_ids": blocking_ids, "source": item_ref, "raw": item
            })
    if not nonempty_lines:
        issue(document, "EMPTY_DENSE_FILE", "Dense JSONL contains no records.", source_ref("dense"), "error")
    return durations


def adapt_episode(episode_dir, camera_id, duration_tolerance_s=0.001):
    """Normalize exactly one named camera; never look for alternate inputs."""
    episode_dir = Path(episode_dir)
    files = camera_files(episode_dir, camera_id)
    document = empty_document(episode_dir.name, camera_id)
    annotation_text = read_source(files.annotation, "annotation", document)
    dense_text = read_source(files.dense, "dense", document)
    annotation_duration = parse_annotation(annotation_text, document) if annotation_text is not None else None
    dense_durations = parse_dense(dense_text, document) if dense_text is not None else []
    canonical = annotation_duration
    if canonical is None and dense_durations:
        canonical = dense_durations[0]["duration_s"]
        issue(document, "DURATION_FALLBACK", "Canonical duration uses the first valid Dense duration because annotation duration is unavailable.")
    document["duration_s"] = canonical
    document["duration_sources"] = {"annotation_duration_s": annotation_duration, "dense_records": dense_durations}
    if canonical is not None:
        for item in dense_durations:
            delta = abs(item["duration_s"] - canonical)
            if delta > 0:
                mismatch = delta > duration_tolerance_s
                issue(document, "DURATION_MISMATCH" if mismatch else "DURATION_PRECISION_DIFFERENCE",
                      "{} duration differs from canonical by {:.9f} s; original endpoints retained, tolerance={} s.".format(item["record_id"], delta, duration_tolerance_s),
                      {"record_id": item["record_id"]}, "error" if mismatch else "warning")
    records = [r for r in document["dense_records"] if r.get("parsed")]
    if records and len(records) == len(document["dense_records"]) and all(r["clip_validity"]["reported_count"] is not None for r in records):
        document["invalid_clips"] = sum(r["clip_validity"]["effective_count"] for r in records)
    # Surface original model/version fields without inventing missing metadata.
    document["model_metadata"] = {
        "annotation": {key: value for key, value in document["annotation_metadata"].items()
                       if "model" in key.lower() or key == "profile"},
        "dense_records": [
            {"record_id": record["record_id"],
             "metadata": {key: value for key, value in record["raw"].items()
                          if "model" in key.lower() or key == "profile"}}
            for record in records
        ]
    }
    return document
