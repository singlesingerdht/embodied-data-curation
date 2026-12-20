"""Many-to-many alignment using real half-open time intervals."""

from .candidate_builder import interval_union_duration


def action_summary(action):
    return {key: action[key] for key in ("action_id", "start_s", "end_s", "description", "annotation_status", "source")}


def align_candidates(candidates, actions, context_window_s):
    valid_actions = sorted((a for a in actions if a["valid"]), key=lambda a: (a["start_s"], a["action_id"]))
    for action in actions:
        action["anomaly_candidate_ids"] = []
    for candidate in candidates:
        start, end = candidate["start_s"], candidate["end_s"]
        relations, before, after = [], [], []
        for action in valid_actions:
            left, right = max(start, action["start_s"]), min(end, action["end_s"])
            if right > left:
                overlap = right - left
                relation = action_summary(action)
                trigger_overlap = interval_union_duration([
                    (max(action["start_s"], s["start_s"]), min(action["end_s"], s["end_s"]))
                    for s in candidate["components"]
                    if min(action["end_s"], s["end_s"]) > max(action["start_s"], s["start_s"])
                ])
                relation.update(
                    overlap_start_s=left, overlap_end_s=right, overlap_duration_s=overlap,
                    candidate_overlap_ratio=overlap / (end - start),
                    action_overlap_ratio=overlap / (action["end_s"] - action["start_s"]),
                    trigger_overlap_duration_s=trigger_overlap,
                    component_dense_segment_ids=[s["dense_segment_id"] for s in candidate["components"]
                                                 if min(action["end_s"], s["end_s"]) > max(action["start_s"], s["start_s"])],
                    overlap_basis="candidate_envelope; trigger overlap reported separately"
                )
                relations.append(relation)
                action["anomaly_candidate_ids"].append(candidate["candidate_id"])
            elif action["end_s"] <= start and start - action["end_s"] <= context_window_s:
                before.append(dict(action_summary(action), distance_s=start - action["end_s"]))
            elif action["start_s"] >= end and action["start_s"] - end <= context_window_s:
                after.append(dict(action_summary(action), distance_s=action["start_s"] - end))
        candidate["related_actions"] = relations
        candidate["context_actions"] = {"before": before, "after": after}
        candidate["alignment_status"] = "matched" if relations else "unmatched"
    return candidates
