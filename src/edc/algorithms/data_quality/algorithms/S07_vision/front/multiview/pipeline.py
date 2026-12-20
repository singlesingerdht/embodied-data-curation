"""Build the three structured results without writing to the episode directory."""

from collections import Counter

from ..layout import DEFAULT_CAMERAS
from . import SCHEMA_VERSION
from .action_ratio import apply_action_ratio_policy, measure_actions, project_qualified
from .alignment import prepare_alignment
from .candidates import build_candidates
from .core_windows import apply_triple_policy, build_core_windows, triple_intersections
from .inputs import HEAD_POLICY, TRIPLE_POLICY, UNIFIED_POLICY, load_episode
from .head_priority import apply_head_priority, attach_provenance
from .qualified_low import action_events, intersect_low_scores
from .timeline import camera_catalog, coverage_statistics, make_timeline
from .trigger_policy import (apply_sustained_policy, has_action_ratio_policy, has_sustained_policy,
                             result_configuration)


TASK_FIELDS = ("task", "task_name", "task_description", "instruction")


def task_information(sources):
    tasks = {}
    for camera, source in sources.items():
        document = source["document"]
        metadata = [document.get("annotation_metadata"), document.get("annotation_raw"),
                    *(row.get("raw") for row in document.get("dense_records") or [])]
        fields = {}
        for item in metadata:
            if isinstance(item, dict):
                for key in TASK_FIELDS:
                    value = item.get(key)
                    if value is not None and value != "" and value not in fields.get(key, []):
                        fields.setdefault(key, []).append(value)
        if fields:
            tasks[camera] = fields
    return tasks


def process_episode(directory, config, sync_file=None):
    episode_id, sources = load_episode(directory, config.get("cameras", DEFAULT_CAMERAS))
    return build_results(episode_id, sources, config, sync_file)


def build_results(episode_id, sources, config, sync_file=None):
    warnings = []
    policy = config.get("trigger_policy")
    unified = policy in (UNIFIED_POLICY, HEAD_POLICY)
    triple = unified or policy == TRIPLE_POLICY
    if unified and config.get("score2_independent_trigger_enabled"):
        raise ValueError(f"{UNIFIED_POLICY} requires score2_independent_trigger_enabled=false")
    audit = None
    if not triple and has_action_ratio_policy(config):
        qualified, audit = measure_actions(sources, config["score2_action_ratio_threshold"], warnings)
    missing = sorted(set(config["score1_required_cameras"]) - sources.keys()) if triple else []
    if missing and policy == HEAD_POLICY:
        raise ValueError(f"{HEAD_POLICY}: missing Stage1 input: {', '.join(missing)}")
    if missing:
        kind = "low-score" if unified else "score-1"
        warnings.append({"code": "MISSING_LOW_SCORE_REQUIRED_CAMERAS" if unified else "MISSING_SCORE1_REQUIRED_CAMERAS",
                         "severity": "error", "message": f"Three-view {kind} intersection unavailable. Missing: " + ", ".join(missing)})
    try:
        mappings, alignment = prepare_alignment(episode_id, sources, config, sync_file, warnings)
    except ValueError as exc:
        if missing:
            raise ValueError(f"{warnings[0]['message']} | {exc}") from exc
        raise
    cameras = camera_catalog(sources, mappings, warnings)
    reference = config["reference_camera"]
    duration = mappings[reference].reference_duration_s
    alignment_status = alignment["alignment_status"]
    timeline_args = (cameras, mappings, reference, duration, config["trigger_scores"], alignment_status)
    if triple:
        if not unified:
            baseline, boundaries = make_timeline(*timeline_args)
            intersections = triple_intersections(baseline, config["score1_required_cameras"])
        qualified, audit = measure_actions(sources, config["score2_action_ratio_threshold"], warnings)
    projected = project_qualified(qualified, mappings) if audit is not None else {}
    extra_edges = {edge for spans in projected.values() for span in spans for edge in span}
    if unified:
        events = action_events(cameras, audit)
        for edges in events:
            extra_edges.update(edges)
    if policy != TRIPLE_POLICY or extra_edges.difference({0.0, *(row["end_s"] for row in baseline)}):
        baseline, boundaries = make_timeline(*timeline_args, extra_edges=extra_edges)
    if audit is not None:
        intervals, suppressed = apply_action_ratio_policy(baseline, projected, alignment_status)
    elif has_sustained_policy(config):
        intervals, suppressed = apply_sustained_policy(baseline, config["score2_min_duration_s"], alignment_status)
    else:
        intervals, suppressed = baseline, []
    diagnostics = None
    if triple:
        if policy == HEAD_POLICY:
            intervals = apply_head_priority(intervals, events, alignment_status)
        elif unified:
            intervals = intersect_low_scores(intervals, config["score1_required_cameras"], events, alignment_status)
        else:
            intervals = apply_triple_policy(intervals, intersections, config, alignment_status)
        groups, candidates, diagnostics = build_core_windows(intervals, cameras, boundaries, config,
                                                             alignment_status, audit, duration)
    else:
        groups, candidates = build_candidates(intervals, cameras, boundaries, config, alignment_status)
    statistics = coverage_statistics(intervals, cameras, duration, warnings)
    if not statistics["usable_evidence_s"]:
        status = "no_usable_evidence"
    elif any(warning.get("severity") == "error" for warning in warnings):
        status = "partial"
    else:
        status = "completed_with_warnings" if warnings else "completed"
    summary = {"camera_count": len(cameras), "time_interval_count": len(intervals),
               "stage1_candidate_count_by_camera": {camera: len(row["stage1_candidates"]) for camera, row in cameras.items()},
               "stage1_candidate_count": sum(len(row["stage1_candidates"]) for row in cameras.values()),
               "evidence_group_count": len(groups), "episode_candidate_count": len(candidates),
               "diagnostic_counts": dict(Counter(warning.get("severity", "unknown") for warning in warnings))}
    common = {"schema_version": SCHEMA_VERSION, "episode_id": episode_id, "reference_camera": reference,
              "reference_duration_s": duration, "reference_time_unit": "seconds",
              "interval_convention": "half_open_[start_s,end_s)", "alignment_status": alignment_status,
              "alignment_method": alignment["alignment_method"], "processing_status": status, "warnings": warnings}
    configuration = result_configuration(config)
    timeline = dict(common, alignment_metadata=alignment, cameras=cameras, time_intervals=intervals,
                    evidence_statistics=statistics, task_information=task_information(sources),
                    configuration=configuration, summary=summary)
    reviews = dict(common, evidence_groups=groups, episode_candidates=candidates,
                   candidate_time_basis="review_window_in_reference_video_seconds",
                   configuration=configuration, summary=summary)
    if diagnostics is not None:
        reviews.update(trigger_diagnostics=diagnostics, action_score2_audit=audit)
    if policy == HEAD_POLICY:
        attach_provenance(reviews, sources)
    sync = dict(common, alignment_metadata=alignment, cameras={
        camera: dict(item["alignment"], input_file=item["input_file"], input_sha256=item["sha256"],
                     duration_s=item["duration_s"], evidence_coverage=statistics["cameras"][camera],
                     diagnostics=[warning for warning in warnings
                                  if (warning.get("stage1_source") or warning.get("source") or {}).get("camera_id") == camera])
        for camera, item in cameras.items()})
    return timeline, reviews, sync
