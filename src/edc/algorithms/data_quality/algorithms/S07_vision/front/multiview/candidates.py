"""Build continuous evidence groups and bounded windows for human review."""

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict

from .alignment import intersect, span
from .timeline import bounds


def interval_ref(row, start, end):
    return dict(span(start, end), timeline_interval_id=row["interval_id"])


def group_slices(timeline, merge_gap_s):
    start = last = None
    for index, row in enumerate(timeline):
        if not row["support_cameras"]:
            continue
        if last is None:
            start = index
        elif row["start_s"] > timeline[last]["end_s"] + merge_gap_s:
            yield timeline[start:last + 1]
            start = index
        last = index
    if last is not None:
        yield timeline[start:last + 1]


def describe_group(rows, group_id, action_edges, alignment_status):
    start, end = rows[0]["start_s"], rows[-1]["end_s"]
    reasons, changes, gaps = set(), [], []
    previous, gap = None, []
    for row in rows:
        if not row["support_cameras"]:
            if not row["effective_coverage_ratio"]:
                kind = "unknown_evidence"
            elif row["grade_3_cameras"] and all(
                    evidence["score"] == 3 for evidence in row["cameras"].values() if evidence["evidence_eligible"]):
                kind = "grade_3_only"
            else:
                kind = "resolved_non_trigger_scores"
            gap.append(dict(interval_ref(row, *bounds(row)), kind=kind,
                            grade_3_cameras=row["grade_3_cameras"], unavailable_cameras=row["unavailable_cameras"],
                            evidence_conflicts=row["evidence_conflicts"]))
            continue
        if gap:
            gap_start, gap_end = gap[0]["start_s"], gap[-1]["end_s"]
            kinds = sorted({part["kind"] for part in gap})
            gaps.append(dict(span(gap_start, gap_end), duration_s=gap_end - gap_start, kinds=kinds, intervals=gap))
            reasons.update("bridge_" + kind for kind in kinds)
            gap = []
        elif previous is not None:
            reasons.add("continuous_low_support")
        if previous is not None and previous["support_cameras"] != row["support_cameras"]:
            handoff = not set(previous["support_cameras"]).intersection(row["support_cameras"])
            change = "support_handoff" if handoff else "support_pattern_change"
            reasons.add(change)
            changes.append({"time_s": row["start_s"], "previous_support_end_s": previous["end_s"],
                            "previous_cameras": previous["support_cameras"], "next_cameras": row["support_cameras"],
                            "change": change})
        previous = row
    core = [row for row in rows if row["support_cameras"]]
    return dict(span(start, end), evidence_group_id=group_id, duration_s=end - start,
                alignment_status=alignment_status, timeline_interval_ids=[row["interval_id"] for row in rows],
                core_evidence_intervals=[dict(interval_ref(row, *bounds(row)), support_cameras=row["support_cameras"])
                                         for row in core],
                core_duration_s=sum(row["duration_s"] for row in core), bridged_gaps=gaps,
                support_changes=changes, support_cameras=sorted({camera for row in core for camera in row["support_cameras"]}),
                evidence_conflicts=[dict(interval_ref(row, *bounds(row)), conflicts=row["evidence_conflicts"])
                                    for row in rows if row["evidence_conflicts"]],
                reference_action_boundaries_s=action_edges[bisect_right(action_edges, start):bisect_left(action_edges, end)],
                merge_reason=sorted(reasons) or ["single_core_interval"])


def review_slices(rows, group, max_duration):
    """Prefer action boundaries, then nearby support changes, then a duration cap."""
    core = [row for row in rows if row["support_cameras"]]
    starts = [row["start_s"] for row in core]
    ends = [row["end_s"] for row in core]
    action_edges = group["reference_action_boundaries_s"]
    action_splits = []
    for previous_end, next_start in zip(ends, starts[1:]):
        index = bisect_left(action_edges, previous_end)
        if index < len(action_edges) and action_edges[index] <= next_start:
            action_splits.append((action_edges[index], "reference_action_boundary"))
    support_edges = [change["time_s"] for change in group["support_changes"]]
    split_points = [(group["start_s"], None), *action_splits, (group["end_s"], None)]
    for (cursor, left_reason), (end, end_reason) in zip(split_points, split_points[1:]):
        while cursor < end:
            left_boundary = cursor
            first = bisect_right(ends, cursor)
            cursor = max(cursor, starts[first])
            if cursor >= end:
                break
            last = bisect_left(starts, end) - 1
            final_core_end = min(end, ends[last])
            limit = cursor + max_duration
            if final_core_end <= limit:
                cut, right_reason = end, end_reason
            else:
                if limit <= cursor:
                    raise ValueError("max_review_duration_s is too small at the scale of the reference clock")
                index = bisect_right(support_edges, limit) - 1
                if index >= 0 and cursor + max_duration / 2 < support_edges[index] <= limit:
                    cut, right_reason = support_edges[index], "support_pattern_change"
                else:
                    cut, right_reason = limit, "review_window_limit"
            last = bisect_left(starts, cut) - 1
            review_end = min(cut, ends[last])
            split = {"start": {"time_s": left_boundary, "reason": left_reason} if left_reason else None,
                     "end": {"time_s": cut, "reason": right_reason} if right_reason else None}
            yield cursor, review_end, split
            cursor, left_reason = cut, right_reason


def associate_actions(start, end, core, actions, context_window):
    related, before, after = [], [], []
    core_starts = [part["start_s"] for part in core]
    core_ends = [part["end_s"] for part in core]
    for action in actions:
        action_start, action_end = bounds(action["reference_interval"])
        overlap = intersect((start, end), (action_start, action_end))
        if overlap is not None:
            left, right = overlap
            first = bisect_right(core_ends, left)
            last = bisect_left(core_starts, right)
            core_overlap = sum(min(right, core_ends[index]) - max(left, core_starts[index])
                               for index in range(first, last))
            related.append(dict(action, overlap_start_s=left, overlap_end_s=right,
                                overlap_duration_s=right - left, core_overlap_duration_s=core_overlap))
        elif action_end <= start and start - action_end <= context_window:
            before.append(dict(action, distance_s=start - action_end))
        elif action_start >= end and action_start - end <= context_window:
            after.append(dict(action, distance_s=action_start - end))
    return related, {"before": before, "after": after}


def describe_review(start, end, rows, splits, group, actions, config, alignment_status):
    core, support, other, conflicts = [], {}, {}, []
    coverage = defaultdict(Counter)
    concurrent_s = 0.0
    threshold = config["priority_rules"]["multiview_min_cameras"]
    for row in rows:
        left, right = max(start, row["start_s"]), min(end, row["end_s"])
        time = interval_ref(row, left, right)
        if row["support_cameras"]:
            core.append(dict(time, support_cameras=row["support_cameras"]))
        if row["support_camera_count"] >= threshold:
            concurrent_s += right - left
        if row["evidence_conflicts"]:
            conflicts.append(dict(time, conflicts=row["evidence_conflicts"]))
        for camera, item in row["cameras"].items():
            coverage[camera][item["state"]] += right - left
            for dense in item["dense_segments"]:
                supports = camera in row["support_cameras"] and dense["evidence_eligible"]
                if supports:
                    records, role = support, "resolved_trigger"
                elif not dense["evidence_eligible"]:
                    records, role = other, "excluded"
                else:
                    records, role = other, item["state"] if not item["evidence_eligible"] else "resolved_non_trigger"
                key = camera, dense["dense_segment_id"]
                record = records.setdefault(key, dict(dense, camera_id=camera, contributing_intervals=[]))
                record["contributing_intervals"].append(dict(time, role=role))
    core_duration = sum(right - left for left, right in map(bounds, core))
    if core_duration < config["min_review_duration_s"]:
        priority = "low"
    else:
        priority = "high" if concurrent_s > 0 else "normal"
    associated, context = associate_actions(start, end, core, actions, config["context_window_s"])
    first_split = splits["start"] or splits["end"]
    refs = {key: dict(row["source_ref"], dense_segment_id=row["dense_segment_id"])
            for key, row in {**support, **other}.items()}
    action_refs = [dict(action["source_ref"], action_id=action["action_id"])
                   for action in associated + context["before"] + context["after"]]
    support_cameras = sorted({camera for camera, _ in support})
    return dict(span(start, end), duration_s=end - start, parent_group_id=group["evidence_group_id"],
                review_window=span(start, end), core_evidence_intervals=core, core_duration_s=core_duration,
                support_cameras=support_cameras, support_camera_count=len(support_cameras), supporting_evidence=list(support.values()),
                other_camera_evidence=list(other.values()), evidence_conflicts=conflicts,
                camera_coverage_s_by_state={camera: dict(states) for camera, states in coverage.items()},
                timeline_interval_ids=[row["interval_id"] for row in rows],
                associated_actions=associated, context_actions=context,
                split_reason=first_split["reason"] if first_split else None, split_boundaries=splits,
                merge_reason=group["merge_reason"], alignment_status=alignment_status, priority=priority,
                concurrent_priority_support_duration_s=concurrent_s, review_status="pending_review",
                source_refs=[*refs.values(), *action_refs])


def mapped_actions(camera_catalog, reference):
    return sorted((action for camera in camera_catalog.values() for action in camera["actions"]
                      if action["stage1_valid"] and action["reference_interval"]),
                     key=lambda a: (a["source_ref"]["camera_id"] != reference, a["reference_interval"]["start_s"],
                                    a["source_ref"]["camera_id"], a["action_id"]))


def build_candidates(timeline, camera_catalog, action_edges, config, alignment_status):
    actions = mapped_actions(camera_catalog, config["reference_camera"])
    groups, candidates = [], []
    for rows in group_slices(timeline, config["merge_gap_s"]):
        group_id = f"group_{len(groups) + 1:04d}"
        group = describe_group(rows, group_id, action_edges, alignment_status)
        starts, ends = [row["start_s"] for row in rows], [row["end_s"] for row in rows]
        group["review_candidate_ids"] = []
        for start, end, splits in review_slices(rows, group, config["max_review_duration_s"]):
            relevant = rows[bisect_right(ends, start):bisect_left(starts, end)]
            candidate = describe_review(start, end, relevant, splits, group, actions, config, alignment_status)
            candidate["episode_candidate_id"] = f"review_{len(candidates) + 1:04d}"
            group["review_candidate_ids"].append(candidate["episode_candidate_id"])
            candidates.append(candidate)
        groups.append(group)
    return groups, candidates
