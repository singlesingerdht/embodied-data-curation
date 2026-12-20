"""Project Stage1 evidence and sweep its boundaries into disjoint intervals."""

from collections import Counter, defaultdict

from ..flora_adapter import is_number
from .alignment import as_span, intersect, span, video_duration, warn


def bounds(interval):
    return interval["start_s"], interval["end_s"]


def project_row(row, collection, index, source, mapping, warnings):
    camera = source["document"]["camera_id"]
    ref = {"camera_id": camera, "input_file": source["input_file"],
           "stage1_json_pointer": f"/{collection}/{index}", "flora_source": row.get("source")}
    original = span(row.get("start_s"), row.get("end_s"))
    start, end = bounds(original)
    source_span = mapped = usable = None
    if not (is_number(start) and is_number(end) and 0 <= start < end):
        warn(warnings, "INVALID_SOURCE_INTERVAL", "Expected finite camera times with 0 <= start < end.", ref)
    elif mapping.domain is not None:
        source_span = intersect((start, end), mapping.domain)
        if source_span != (start, end):
            warn(warnings, "INTERVAL_OUTSIDE_CAMERA_DOMAIN", "Source interval extends outside the usable camera domain.", ref)
        if source_span is not None:
            mapped = tuple(map(mapping.to_reference, source_span))
            if not all(map(is_number, mapped)) or mapped[1] <= mapped[0]:
                warn(warnings, "INVALID_MAPPED_INTERVAL", "Mapped endpoints do not define a finite positive interval.", ref)
                mapped = None
            else:
                usable = intersect(mapped, (0.0, mapping.reference_duration_s))
                if usable != mapped:
                    warn(warnings, "INTERVAL_OUTSIDE_REFERENCE", "Mapped interval extends outside the reference video.", ref)
    return {"original_interval": original, "mapped_camera_interval": as_span(source_span),
            "mapped_interval": as_span(mapped), "reference_interval": as_span(usable), "source_ref": ref}


def camera_catalog(sources, mappings, warnings):
    cameras = {}
    for camera, source in sources.items():
        document, mapping = source["document"], mappings[camera]
        ref = {"camera_id": camera, "input_file": source["input_file"]}
        stage1_warnings = document.get("warnings") or []
        for row in stage1_warnings:
            warnings.append(dict(row, stage1_source=dict(ref)))
        entry = {"input_file": source["input_file"], "sha256": source["sha256"],
                 "size_bytes": source["size_bytes"], "duration_s": video_duration(document),
                 "stage1_schema_version": document["schema_version"],
                 "stage1_processing_status": document.get("processing_status"),
                 "stage1_summary": document.get("summary", {}), "stage1_warnings": stage1_warnings,
                 "stage1_source_files": document.get("source_files", []),
                 "annotation_metadata": document.get("annotation_metadata", {}),
                 "invalid_clips": document.get("invalid_clips"), "alignment": mapping.metadata(),
                 "dense_segments": [], "actions": [], "stage1_candidates": []}
        for index, row in enumerate(document.get("dense_segments") or []):
            item = project_row(row, "dense_segments", index, source, mapping, warnings)
            score = row.get("score")
            score_valid = type(score) is int and score in (1, 2, 3)
            stage1_eligible = row.get("evidence_eligible") is True
            raw = row.get("raw")
            if not score_valid:
                warn(warnings, "UNUSABLE_DENSE_SCORE", "Dense score is not an integer quality grade from 1 to 3.",
                     item["source_ref"])
            item.update(dense_segment_id=row["dense_segment_id"], record_id=row.get("record_id"),
                        score=score, raw_score=raw.get("score") if isinstance(raw, dict) else score,
                        score_valid=score_valid, stage1_valid=row.get("valid") is True,
                        stage1_evidence_eligible=stage1_eligible,
                        evidence_eligible=stage1_eligible and row.get("valid") is True and score_valid
                        and item["reference_interval"] is not None,
                        label=row.get("label"), rationale=row.get("rationale"),
                        exclusion_reasons=row.get("exclusion_reasons", []),
                        blocking_clip_ids=row.get("blocking_clip_ids", []),
                        stage1_candidate_ids=row.get("candidate_ids", []),
                        overlapping_stage1_candidate_ids=row.get("overlapping_candidate_ids", []))
            entry["dense_segments"].append(item)
        for index, row in enumerate(document.get("actions") or []):
            item = project_row(row, "actions", index, source, mapping, warnings)
            item.update(action_id=row["action_id"], description=row.get("description"),
                        annotation_status=row.get("annotation_status"), stage1_valid=row.get("valid") is True,
                        stage1_candidate_ids=row.get("anomaly_candidate_ids", []))
            entry["actions"].append(item)
        for index, row in enumerate(document.get("anomaly_candidates") or []):
            item = project_row(row, "anomaly_candidates", index, source, mapping, warnings)
            item.update(candidate_id=row["candidate_id"], source_dense_segment_ids=row.get("source_dense_segment_ids", []))
            entry["stage1_candidates"].append(item)
        if not entry["dense_segments"]:
            warn(warnings, "MISSING_DENSE", "No fine-grained Dense segments are available for this camera.", ref)
        if not any(action["stage1_valid"] and action["reference_interval"] for action in entry["actions"]):
            warn(warnings, "NO_USABLE_ACTIONS", "No reliable mapped actions are available for this camera.", ref)
        cameras[camera] = entry
    return cameras


def camera_evidence(start, end, entry, mapping, active):
    coverage = mapping.reference_coverage
    mapped = coverage is not None and coverage[0] <= start and end <= coverage[1]
    scores = sorted({item["score"] for item in active if item["evidence_eligible"]})
    if not mapped:
        state = "unmapped"
    elif not entry["dense_segments"]:
        state = "missing_dense"
    elif not active:
        state = "uncovered"
    elif not scores:
        state = "invalid"
    else:
        state = "valid" if len(scores) == 1 else "overlapping_score_conflict"
    original = None
    if mapped:
        low, high = mapping.domain
        original = span(max(low, mapping.to_camera(start)), min(high, mapping.to_camera(end)))
    return {"state": state, "original_interval": original, "score": scores[0] if state == "valid" else None,
            "score_valid": bool(scores) or any(item["score_valid"] for item in active),
            "evidence_eligible": state == "valid", "eligible_coverage_ratio": float(state == "valid"),
            "stage1_eligible_coverage_ratio": float(bool(scores)), "eligible_scores": scores,
            "dense_segments": list(active), "alignment_status": mapping.status}


def classify(camera_rows, trigger_scores, alignment_status, *, qualified_score2_cameras=None, qualified_score1_cameras=None):
    resolved = {camera: row["score"] for camera, row in camera_rows.items() if row["evidence_eligible"]}
    support = [camera for camera, score in resolved.items() if score in trigger_scores
               and (score != 2 or qualified_score2_cameras is None or camera in qualified_score2_cameras)
               and (score != 1 or qualified_score1_cameras is None or camera in qualified_score1_cameras)]
    grade_3 = [camera for camera, score in resolved.items() if score == 3]
    conflicts = [{"type": "within_camera_overlap", "camera_id": camera, "scores": row["eligible_scores"],
                  "dense_segment_ids": [item["dense_segment_id"] for item in row["dense_segments"]
                                        if item["evidence_eligible"]], "provisional": False}
                 for camera, row in camera_rows.items() if row["state"] == "overlapping_score_conflict"]
    disagreement = len(set(resolved.values())) > 1
    if disagreement:
        conflicts.append({"type": "cross_camera_score_disagreement", "scores_by_camera": resolved,
                          "provisional": alignment_status == "assumed"})
    if disagreement:
        state = "multi_view_score_disagreement"
    elif len(support) > 1:
        state = "multi_view_low_support"
    elif support:
        state = "single_view_low_support"
    elif resolved:
        state = "no_low_score_support"
    else:
        state = "no_usable_evidence"
    return {"evidence_state": state, "support_cameras": support, "grade_3_cameras": grade_3,
            "unavailable_cameras": {camera: row["state"] for camera, row in camera_rows.items() if camera not in resolved},
            "support_camera_count": len(support), "effective_coverage_ratio": len(resolved) / len(camera_rows),
            "evidence_conflicts": conflicts}


def make_timeline(cameras, mappings, reference, duration, trigger_scores, alignment_status, *, extra_edges=()):
    edges = {0.0, duration, *extra_edges}
    action_edges = {edge for action in cameras[reference]["actions"]
                    if action["stage1_valid"] and action["reference_interval"]
                    for edge in bounds(action["reference_interval"])}
    edges.update(action_edges)
    entries, exits = defaultdict(list), defaultdict(list)
    for camera, entry in cameras.items():
        mapping = mappings[camera]
        if mapping.reference_coverage is not None:
            edges.update(mapping.reference_coverage)
            edges.update(edge for edge in mapping.reference_anchors if 0 < edge < duration)
        for item in entry["dense_segments"]:
            if item["reference_interval"] is not None:
                start, end = bounds(item["reference_interval"])
                edges.update((start, end))
                entries[start].append((camera, item))
                exits[end].append((camera, item["dense_segment_id"]))
    active = {camera: {} for camera in cameras}
    intervals = []
    times = sorted(edges)
    for index, (start, end) in enumerate(zip(times, times[1:]), 1):
        for camera, item_id in exits[start]:
            del active[camera][item_id]
        for camera, item in entries[start]:
            active[camera][item["dense_segment_id"]] = item
        rows = {camera: camera_evidence(start, end, entry, mappings[camera], active[camera].values())
                for camera, entry in cameras.items()}
        intervals.append(dict(span(start, end), duration_s=end - start, alignment_status=alignment_status,
                              interval_id=f"interval_{index:05d}", cameras=rows,
                              **classify(rows, trigger_scores, alignment_status)))
    return intervals, sorted(action_edges)


def coverage_statistics(intervals, cameras, duration, warnings):
    states, counts = Counter(), Counter()
    support_s = usable_s = conflict_s = 0.0
    per_camera = {camera: defaultdict(list) for camera in cameras}
    for row in intervals:
        length = row["duration_s"]
        state = row["evidence_state"]
        states[state] += length
        counts[state] += 1
        support_s += length if row["support_cameras"] else 0
        usable_s += length if row["effective_coverage_ratio"] else 0
        conflict_s += length if row["evidence_conflicts"] else 0
        for camera, evidence in row["cameras"].items():
            spans = per_camera[camera][evidence["state"]]
            if spans and spans[-1]["end_s"] == row["start_s"]:
                spans[-1]["end_s"] = row["end_s"]
            else:
                spans.append(span(*bounds(row)))
    statistics = {}
    for camera, states_by_camera in per_camera.items():
        state_durations = {state: sum(end - start for start, end in map(bounds, spans))
                           for state, spans in states_by_camera.items()}
        valid_s = state_durations.get("valid", 0)
        statistics[camera] = {"state_intervals": dict(states_by_camera), "duration_s_by_state": state_durations,
                              "usable_evidence_s": valid_s, "usable_evidence_ratio": valid_s / duration}
        if states_by_camera.keys() - {"valid"}:
            warn(warnings, "INCOMPLETE_DENSE_COVERAGE", "Some reference time lacks a usable camera score. See state_intervals.",
                 {"camera_id": camera, "input_file": cameras[camera]["input_file"]})
    return {"duration_s_by_state": dict(states), "interval_count_by_state": dict(counts),
            "low_support_s": support_s, "usable_evidence_s": usable_s, "usable_evidence_ratio": usable_s / duration,
            "conflict_s": conflict_s, "cameras": statistics}
