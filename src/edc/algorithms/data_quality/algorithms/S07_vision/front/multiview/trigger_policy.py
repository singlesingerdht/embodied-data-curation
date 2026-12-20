"""Gate candidate triggers without changing the resolved Dense evidence."""

from collections import defaultdict
from math import isclose

from .inputs import ACTION_RATIO_POLICY, HEAD_POLICY, LEGACY_POLICY, SUSTAINED_POLICY, TRIPLE_POLICY, TRIPLE_PARAMETERS, UNIFIED_POLICY
from .timeline import classify


def has_sustained_policy(config):
    return config.get("trigger_policy", LEGACY_POLICY) == SUSTAINED_POLICY


def has_action_ratio_policy(config):
    return config.get("trigger_policy") in (ACTION_RATIO_POLICY, TRIPLE_POLICY, UNIFIED_POLICY, HEAD_POLICY)


def has_trigger_comparison(config):
    return has_sustained_policy(config) or has_action_ratio_policy(config)


def result_configuration(config):
    if config.get("trigger_policy") in (TRIPLE_POLICY, UNIFIED_POLICY, HEAD_POLICY):
        # The comparison sidecar still uses the historic merge gap and split limit.
        return {key: value for key, value in config.items() if key != "score2_min_duration_s"}
    config = {key: value for key, value in config.items() if key not in TRIPLE_PARAMETERS}
    if has_action_ratio_policy(config):
        return {key: value for key, value in config.items() if key != "score2_min_duration_s"}
    if has_sustained_policy(config):
        return {key: value for key, value in config.items() if key not in ("score2_action_ratio_threshold", "cameras")}
    # Preserve the serialized configuration of legacy results, including older screening fingerprints.
    return {key: value for key, value in config.items()
            if key not in ("trigger_policy", "score2_min_duration_s", "score2_action_ratio_threshold", "cameras")}


def _score2_runs(intervals, camera):
    run = []
    for interval in intervals:
        row = interval["cameras"][camera]
        if row["evidence_eligible"] and row["score"] == 2:
            run.append(interval)
        elif run:
            yield run
            run = []
    if run:
        yield run


def apply_sustained_policy(intervals, threshold, alignment_status):
    """Use per-camera time in the mapped coverage domain and never bridge a gap."""
    qualifying = defaultdict(set)
    suppressed = []
    for camera in intervals[0]["cameras"]:
        for run in _score2_runs(intervals, camera):
            first, last = run[0], run[-1]
            start = first["cameras"][camera]["original_interval"]["start_s"]
            end = last["cameras"][camera]["original_interval"]["end_s"]
            duration = end - start
            interval_ids = [row["interval_id"] for row in run]
            if duration > 0 and (duration >= threshold or isclose(duration, threshold, rel_tol=1e-12, abs_tol=0)):
                for interval_id in interval_ids:
                    qualifying[interval_id].add(camera)
            else:
                dense_ids = sorted({dense["dense_segment_id"] for row in run for dense in row["cameras"][camera]["dense_segments"]
                                    if dense["evidence_eligible"]})
                suppressed.append({"camera_id": camera, "start_s": first["start_s"], "end_s": last["end_s"],
                                   "camera_start_s": start, "camera_end_s": end, "camera_duration_s": duration,
                                   "timeline_interval_ids": interval_ids, "dense_segment_ids": dense_ids})
    triggered = [dict(row, **classify(row["cameras"], (1, 2), alignment_status,
                                     qualified_score2_cameras=qualifying.get(row["interval_id"], ()))) for row in intervals]
    return triggered, sorted(suppressed, key=lambda row: (row["start_s"], row["camera_id"]))
