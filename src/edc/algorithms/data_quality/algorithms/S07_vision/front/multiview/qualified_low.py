"""Intersect camera-local low-score eligibility and account for the observed grade combinations."""

from collections import defaultdict
from math import fsum

from .action_ratio import union_spans
from .alignment import span
from .timeline import bounds, classify


COMMON_LOW = "triple_low_score"
TYPES = ("triple_score1", "mixed_low_score", "triple_qualified_score2")


def eligible_score1(evidence):
    # Preserve the score-1 veto when an excluded observation overlaps a valid 1.
    return (evidence["score"] == 1 and evidence["evidence_eligible"]
            and all(d["evidence_eligible"] for d in evidence["dense_segments"]))


def evidence_type(scores):
    grades = set(scores)
    if grades == {1}:
        return TYPES[0]
    return TYPES[2] if grades == {2} else TYPES[1]


def action_events(catalog, audit):
    """Use mapped boundaries for membership and the full native action for its measured ratio."""
    measured = {(a["camera_id"], a["action_id"]): a for a in audit["actions"]}
    entering, leaving = defaultdict(list), defaultdict(list)
    for cam, entry in catalog.items():
        for action in entry["actions"]:
            if not action["stage1_valid"] or not action["reference_interval"]:
                continue
            start, end = bounds(action["reference_interval"])
            action_id = action["action_id"]
            native = measured[cam, action_id]
            entering[start].append((cam, action_id, {k: native[k] for k in
                                   ("action_id", "score2_ratio", "trigger_qualified", "score2_duration_s",
                                    "action_duration_s", "source_ref")}))
            leaving[end].append((cam, action_id))
    return entering, leaving


def eligible_atoms(intervals, events, *, include_action_ids=False):
    entering, leaving = events
    active = defaultdict(dict)
    for row in intervals:
        start = row["start_s"]
        for cam, action_id in leaving.get(start, ()):
            del active[cam][action_id]
        for cam, action_id, measured in entering.get(start, ()):
            active[cam][action_id] = measured
        cameras = {}
        for cam, evidence in row["cameras"].items():
            score = evidence["score"]
            two = score == 2 and cam in row["support_cameras"]  # native action-ratio gate already applied
            cameras[cam] = dict(evidence, low_score_eligible=eligible_score1(evidence) or two,
                                score2_qualified=two if score == 2 else None,
                                score2_actions=list(active[cam].values()) if score == 2 else [])
            if include_action_ids:
                cameras[cam]["action_ids"] = list(active[cam])
        yield row, cameras


def intersect_low_scores(intervals, required, events, status):
    result = []
    for row, cameras in eligible_atoms(intervals, events):
        common = all(cam in cameras and cameras[cam]["low_score_eligible"] for cam in required)
        support = required if common else []
        scores = {cam: cameras[cam]["score"] if cam in cameras else None for cam in required}
        result.append(dict(row, cameras=cameras, scores_by_camera=scores,
                           trigger_type=evidence_type(scores.values()) if common else None,
                           trigger_sources={COMMON_LOW: support} if common else {},
                           **classify(cameras, (1, 2), status, qualified_score1_cameras=support,
                                      qualified_score2_cameras=support)))
    return result


def coverage(pieces):
    intervals = union_spans(pieces)
    return {"intervals": [span(a, b) for a, b in intervals],
            "duration_s": fsum(b - a for a, b in intervals)}


def breakdown(atoms, required):
    """All spans here are real triggering atoms, excluding bridges, context and discarded cores."""
    by_combo, by_type = defaultdict(list), defaultdict(list)
    for atom in atoms:
        combo = tuple(atom["scores_by_camera"][cam] for cam in required)
        by_combo[combo].append(bounds(atom))
        by_type[atom["trigger_type"]].append(bounds(atom))
    return {"score_combinations": [dict(scores_by_camera=dict(zip(required, combo)), trigger_type=evidence_type(combo),
                                        **coverage(pieces)) for combo, pieces in sorted(by_combo.items())],
            "evidence_by_type": {kind: coverage(by_type[kind]) for kind in TYPES if kind in by_type}}


def describe_evidence(record, atoms, required):
    record.update(breakdown(atoms, required))
    kinds = list(record["evidence_by_type"])
    record.update(trigger_types=kinds, trigger_type=kinds[0] if len(kinds) == 1 else "multiple_evidence_types")


def describe_intersection(timeline, groups, reviews, diag, required):
    atoms = {row["interval_id"]: row for row in timeline if row["trigger_type"]}
    for core in diag["raw_cores"]:
        describe_evidence(core, (atoms[i] for i in core["timeline_interval_ids"]), required)
    for record in [*groups, *diag["filtered_core_windows"], *reviews]:
        describe_evidence(record, (atoms[p["timeline_interval_id"]] for p in record["core_evidence_intervals"]), required)
    parents = {g["evidence_group_id"]: g for g in groups}
    for review in reviews:
        for part in review["merged_core_windows"]:
            part["trigger_type"] = parents[part["evidence_group_id"]]["trigger_type"]

    detail = breakdown(atoms.values(), required)
    diag["required_camera_order"] = list(required)
    diag["score_combinations"] = detail["score_combinations"]
    diag["by_trigger_type"] = {}
    for kind in TYPES:
        info = detail["evidence_by_type"].get(kind, coverage(()))
        diag["by_trigger_type"][kind] = dict(raw_core_count=len(info["intervals"]), intervals=info["intervals"],
                                             actual_trigger_duration_s=info["duration_s"])
    diag["score2_added_evidence"] = coverage(bounds(row) for row in atoms.values() if row["trigger_type"] != TYPES[0])
    per_camera = {}
    for cam in dict.fromkeys([*required, *timeline[0]["cameras"]]):
        parts = {1: [], 2: []}
        for row in timeline:
            evidence = row["cameras"].get(cam)
            if evidence and evidence["low_score_eligible"]:
                parts[evidence["score"]].append(bounds(row))
        per_camera[cam] = {"camera_present": cam in timeline[0]["cameras"], "score1": coverage(parts[1]),
                           "qualified_score2": coverage(parts[2]), "low_score_union": coverage(parts[1] + parts[2])}
    diag["camera_low_score_evidence"] = per_camera
