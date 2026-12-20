"""Small shared orchestration layer for the CLI and offline unit tests."""

from collections import Counter

from .aligner import align_candidates
from .candidate_builder import build_candidates, validate_config
from .flora_adapter import adapt_episode, issue


def process_episode(episode_dir, camera_id, config):
    validate_config(config)
    document = adapt_episode(episode_dir, camera_id, config["duration_tolerance_s"])
    candidates = build_candidates(document["dense_segments"], config)
    align_candidates(candidates, document["actions"], config["context_window_s"])
    document["anomaly_candidates"] = candidates
    for candidate in candidates:
        candidate["overlapping_clip_ids"] = [
            clip["clip_id"] for clip in document["clips"]
            if clip["start_s"] is not None and clip["end_s"] is not None
            and min(candidate["end_s"], clip["end_s"]) > max(candidate["start_s"], clip["start_s"])
        ]
        if candidate["alignment_status"] == "unmatched":
            issue(document, "UNMATCHED_CANDIDATE", "No valid action overlaps " + candidate["candidate_id"], {"candidate_id": candidate["candidate_id"]})
    document["configuration"] = dict(config)
    for segment in document["dense_segments"]:
        segment["candidate_ids"] = [c["candidate_id"] for c in candidates if segment["dense_segment_id"] in c["source_dense_segment_ids"]]
        segment["overlapping_candidate_ids"] = [c["candidate_id"] for c in candidates if segment["dense_segment_id"] in c["all_overlapping_dense_segment_ids"]]
    document["summary"] = {
        "action_count": len(document["actions"]),
        "valid_action_count": sum(a["valid"] for a in document["actions"]),
        "dense_record_count": len(document["dense_records"]),
        "dense_segment_count": len(document["dense_segments"]),
        "eligible_dense_segment_count": sum(s["evidence_eligible"] for s in document["dense_segments"]),
        "normal_dense_segment_count": sum(s["evidence_eligible"] and s["score"] == 3 for s in document["dense_segments"]),
        "trigger_segment_count": sum(s["evidence_eligible"] and s["score"] in config["trigger_scores"] for s in document["dense_segments"]),
        "clip_count": len(document["clips"]), "invalid_clip_count": document["invalid_clips"],
        "candidate_count": len(candidates),
        "related_action_count": len({a["action_id"] for c in candidates for a in c["related_actions"]}),
        "candidate_action_link_count": sum(len(c["related_actions"]) for c in candidates)
    }
    errors = any(w["severity"] == "error" for w in document["warnings"])
    usable = any(s["evidence_eligible"] for s in document["dense_segments"]) and any(a["valid"] for a in document["actions"])
    if not usable:
        document["processing_status"] = "partial" if candidates else "failed"
    elif errors:
        document["processing_status"] = "partial"
    else:
        document["processing_status"] = "completed_with_warnings" if document["warnings"] else "completed"
    document["summary"]["diagnostic_counts"] = dict(Counter(w["severity"] for w in document["warnings"]))
    return document
