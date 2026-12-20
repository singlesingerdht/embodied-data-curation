"""Build review windows from Dense quality evidence, never event decisions."""

from .flora_adapter import is_number


def interval_union_duration(intervals):
    ordered = sorted(intervals)
    if not ordered:
        return 0.0
    total = 0.0
    start, end = ordered[0]
    for left, right in ordered[1:]:
        if left <= end:
            end = max(end, right)
        else:
            total += end - start
            start, end = left, right
    return total + end - start


def validate_config(config):
    required = ("trigger_scores", "merge_gap_s", "normal_gap_policy", "duration_tolerance_s", "context_window_s")
    for key in required:
        if key not in config:
            raise ValueError("Missing config field: " + key)
    scores = config["trigger_scores"]
    if not isinstance(scores, list) or not scores or any(type(s) is not int or s not in (1, 2) for s in scores) or len(set(scores)) != len(scores):
        raise ValueError("trigger_scores must be a non-empty unique subset of [1, 2].")
    for key in ("merge_gap_s", "duration_tolerance_s", "context_window_s"):
        value = config[key]
        if not is_number(value) or value < 0:
            raise ValueError(key + " must be finite and non-negative.")
    if config["normal_gap_policy"] not in ("bridge", "split"):
        raise ValueError("normal_gap_policy must be bridge or split.")
    return config


def build_candidates(dense_segments, config):
    """Merge only in time, preserving components and all intervening records.

    bridge: span a short normal or unobserved gap, retaining it explicitly.
    split: any eligible normal interval between adjacent triggers prevents merging.
    Ineligible intervals form barriers in both policies. Equality at threshold is
    inclusive; numerical tolerance only compensates binary float roundoff.
    """
    validate_config(config)
    trigger_scores = set(config["trigger_scores"])
    triggers = sorted(
        (s for s in dense_segments if s["evidence_eligible"] and s["score"] in trigger_scores),
        key=lambda s: (s["start_s"], s["end_s"], s["dense_segment_id"])
    )
    normals = [s for s in dense_segments if s["evidence_eligible"] and s["score"] == 3]
    barriers = [s for s in dense_segments if not s["evidence_eligible"] and
                s["start_s"] is not None and s["end_s"] is not None and s["end_s"] > s["start_s"]]
    groups = []
    for segment in triggers:
        if not groups:
            groups.append([segment])
            continue
        group = groups[-1]
        end = max(s["end_s"] for s in group)
        left, right = end, segment["start_s"]
        gap = right - left
        blocked = gap > 0 and any(min(right, s["end_s"]) > max(left, s["start_s"]) for s in barriers)
        has_normal = gap > 0 and any(min(right, s["end_s"]) > max(left, s["start_s"]) for s in normals)
        if gap <= config["merge_gap_s"] + 1e-9 and not blocked and not (has_normal and config["normal_gap_policy"] == "split"):
            group.append(segment)
        else:
            groups.append([segment])
    candidates = []
    for index, group in enumerate(groups, 1):
        start = min(s["start_s"] for s in group)
        end = max(s["end_s"] for s in group)
        evidence = [s for s in dense_segments if s["start_s"] is not None and s["end_s"] is not None and
                    min(end, s["end_s"]) > max(start, s["start_s"])]
        gaps = []
        cursor = start
        for segment in group:
            if segment["start_s"] > cursor:
                a, b = cursor, segment["start_s"]
                covering_normal = [s for s in normals if min(b, s["end_s"]) > max(a, s["start_s"])]
                covered = interval_union_duration([(max(a, s["start_s"]), min(b, s["end_s"])) for s in covering_normal])
                gaps.append({
                    "start_s": a, "end_s": b, "duration_s": b - a,
                    "normal_dense_segment_ids": [s["dense_segment_id"] for s in covering_normal],
                    "normal_coverage_s": covered, "unobserved_duration_s": max(0.0, b - a - covered)
                })
            cursor = max(cursor, segment["end_s"])
        candidates.append({
            "candidate_id": "candidate_{:04d}".format(index),
            "start_s": start, "end_s": end, "duration_s": end - start,
            "trigger_source": "flora_rewarder_dense",
            "trigger_scores": sorted({s["score"] for s in group}),
            "source_dense_segment_ids": [s["dense_segment_id"] for s in group],
            "all_overlapping_dense_segment_ids": [s["dense_segment_id"] for s in evidence],
            "normal_dense_segment_ids": [s["dense_segment_id"] for s in evidence if s["evidence_eligible"] and s["score"] == 3],
            "excluded_dense_segment_ids": [s["dense_segment_id"] for s in evidence if not s["evidence_eligible"]],
            "components": [{key: s[key] for key in ("dense_segment_id", "record_id", "start_s", "end_s", "score", "label", "rationale", "source")} for s in group],
            "bridged_gaps": gaps,
            "trigger_coverage_s": interval_union_duration([(s["start_s"], s["end_s"]) for s in group]),
            "flora_rationales": [{"dense_segment_id": s["dense_segment_id"], "rationale": s["rationale"], "source": s["source"]} for s in group],
            "related_actions": [], "context_actions": {"before": [], "after": []},
            "alignment_status": "unmatched", "status": "pending_s07",
            "interpretation": "Temporal anomaly candidate only; not a confirmed event or operation attempt."
        })
    return candidates
