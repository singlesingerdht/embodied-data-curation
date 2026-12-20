"""Measure eligible score-2 coverage within each camera's native Annotation actions."""

from bisect import bisect_right
from collections import defaultdict
from math import fsum, isclose

from ..flora_adapter import is_number
from .alignment import intersect, warn
from .timeline import classify


def valid_bounds(row):
    start, end = row.get("start_s"), row.get("end_s")
    if row.get("valid") is True and is_number(start) and is_number(end) and 0 <= start < end:
        return start, end
    return None


def score2_atoms(segments):
    """Resolve same-camera overlaps as the timeline does, counting equal grades once."""
    entering, leaving = defaultdict(list), defaultdict(list)
    for row in segments:
        bounds = valid_bounds(row)
        score = row.get("score")
        if bounds and row.get("evidence_eligible") is True and type(score) is int and score in (1, 2, 3):
            start, end = bounds
            item = row["dense_segment_id"], score
            entering[start].append(item)
            leaving[end].append(item)
    edges = sorted(entering.keys() | leaving.keys())
    active = {1: set(), 2: set(), 3: set()}
    for start, end in zip(edges, edges[1:]):
        for segment_id, score in leaving[start]:
            active[score].remove(segment_id)
        for segment_id, score in entering[start]:
            active[score].add(segment_id)
        if active[2] and not (active[1] or active[3]):
            yield start, end, sorted(active[2])


def union_spans(spans):
    union = []
    for start, end in sorted(spans):
        if union and start <= union[-1][1]:
            union[-1] = (union[-1][0], max(end, union[-1][1]))
        else:
            union.append((start, end))
    return union


def _unassociated(atoms, actions):
    coverage = union_spans(actions)
    ends = [end for _, end in coverage]
    for start, end, ids in atoms:
        cursor = start
        index = bisect_right(ends, cursor)
        while index < len(coverage) and coverage[index][0] < end:
            left, right = coverage[index]
            if left > cursor:
                yield {"camera_start_s": cursor, "camera_end_s": left, "dense_segment_ids": ids}
            cursor = max(cursor, right)
            index += 1
        if cursor < end:
            yield {"camera_start_s": cursor, "camera_end_s": end, "dense_segment_ids": ids}


def measure_actions(sources, threshold, warnings):
    """Return native qualifying coverage and audit records before time alignment."""
    qualified, audit = {}, {"actions": [], "unassociated_score2_intervals": []}
    for camera, source in sources.items():
        document = source["document"]
        atoms = list(score2_atoms(document.get("dense_segments") or []))
        atom_ends = [end for _, end, _ in atoms]
        valid_actions, accepted = [], []
        for index, action in enumerate(document.get("actions") or []):
            bounds = valid_bounds(action)
            row = {"camera_id": camera, "action_id": action["action_id"], "action_start_s": action.get("start_s"),
                   "action_end_s": action.get("end_s"), "action_duration_s": None, "score2_duration_s": 0.0,
                   "score2_ratio": None, "threshold": threshold, "trigger_qualified": False,
                   "dense_segment_ids": [], "score2_intervals": [], "action_valid": bounds is not None,
                   "source_ref": {"camera_id": camera, "input_file": source["input_file"],
                                  "stage1_json_pointer": f"/actions/{index}"}}
            if bounds is not None:
                start, end = bounds
                valid_actions.append(bounds)
                pieces = []
                left = bisect_right(atom_ends, start)
                while left < len(atoms) and atoms[left][0] < end:
                    atom_start, atom_end, ids = atoms[left]
                    pieces.append((max(start, atom_start), min(end, atom_end), ids))
                    left += 1
                duration = end - start
                covered = fsum(right - left for left, right, _ in pieces)
                ratio = min(1.0, covered / duration)
                qualifies = covered > 0 and (ratio >= threshold or isclose(ratio, threshold, rel_tol=1e-12, abs_tol=0))
                row.update(action_duration_s=duration, score2_duration_s=covered, score2_ratio=ratio,
                           trigger_qualified=qualifies, dense_segment_ids=sorted({sid for _, _, ids in pieces for sid in ids}),
                           score2_intervals=[{"camera_start_s": left, "camera_end_s": right, "dense_segment_ids": ids}
                                             for left, right, ids in pieces])
                if qualifies:
                    accepted.extend((left, right) for left, right, _ in pieces)
            audit["actions"].append(row)
        outside = [dict(row, camera_id=camera) for row in _unassociated(atoms, valid_actions)]
        if outside:
            warn(warnings, "UNASSOCIATED_SCORE2", "Some eligible score-2 coverage has no valid same-camera action.",
                 {"camera_id": camera, "input_file": source["input_file"], "interval_count": len(outside)})
            audit["unassociated_score2_intervals"].extend(outside)
        qualified[camera] = union_spans(accepted)
    return qualified, audit


def project_qualified(qualified, mappings):
    result = {}
    for camera, spans in qualified.items():
        mapping = mappings[camera]
        projected = []
        for span in spans:
            clipped = intersect(span, mapping.domain)
            if clipped is not None:
                mapped = tuple(map(mapping.to_reference, clipped))
                visible = intersect(mapped, mapping.reference_coverage)
                if visible is not None:
                    projected.append(visible)
        result[camera] = union_spans(projected)
    return result


def apply_action_ratio_policy(intervals, qualified, alignment_status):
    ends = {camera: [end for _, end in spans] for camera, spans in qualified.items()}
    triggered, suppressed = [], []
    for row in intervals:
        eligible = set()
        start, end = row["start_s"], row["end_s"]
        for camera, evidence in row["cameras"].items():
            if not evidence["evidence_eligible"] or evidence["score"] != 2:
                continue
            index = bisect_right(ends[camera], start)
            spans = qualified[camera]
            if index < len(spans) and spans[index][0] <= start and end <= spans[index][1]:
                eligible.add(camera)
            else:
                original = evidence["original_interval"]
                suppressed.append({"camera_id": camera, "start_s": start, "end_s": end,
                                   "camera_start_s": original["start_s"], "camera_end_s": original["end_s"],
                                   "camera_duration_s": original["end_s"] - original["start_s"],
                                   "timeline_interval_ids": [row["interval_id"]],
                                   "dense_segment_ids": sorted(item["dense_segment_id"] for item in evidence["dense_segments"]
                                                               if item["evidence_eligible"])})
        triggered.append(dict(row, **classify(row["cameras"], (1, 2), alignment_status,
                                              qualified_score2_cameras=eligible)))
    return triggered, suppressed
