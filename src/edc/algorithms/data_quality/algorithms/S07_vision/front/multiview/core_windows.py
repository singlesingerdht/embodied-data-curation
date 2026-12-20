"""Build review windows from independently qualified, half-open reference-time cores."""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from decimal import Decimal
from math import fsum

from .action_ratio import union_spans
from .alignment import span
from .candidates import describe_group, describe_review, mapped_actions
from .inputs import HEAD_POLICY, UNIFIED_POLICY
from .head_priority import describe_head_evidence
from .qualified_low import COMMON_LOW, describe_intersection, eligible_score1
from .timeline import bounds, classify


TRIPLE = "triple_1"
RATIO = "action_ratio_2"


def triple_intersections(intervals, required):
    pieces = []
    for row in intervals:
        cameras = row["cameras"]
        triple = all(cam in cameras and eligible_score1(cameras[cam]) for cam in required)
        if triple:
            pieces.append(bounds(row))
    return union_spans(pieces)


def apply_triple_policy(intervals, intersections, config, status):
    ends = [end for _, end in intersections]
    result = []
    for row in intervals:
        cameras = row["cameras"]
        index = bisect_right(ends, row["start_s"])
        triple = (index < len(ends) and intersections[index][0] <= row["start_s"] and row["end_s"] <= ends[index])
        ones = config["score1_required_cameras"] if triple else []
        twos = [cam for cam in row["support_cameras"] if cameras[cam]["score"] == 2
                and config["score2_independent_trigger_enabled"]]
        support = {path: cams for path, cams in ((TRIPLE, ones), (RATIO, twos)) if cams}
        result.append(dict(row, trigger_sources=support,
                           **classify(cameras, (1, 2), status, qualified_score1_cameras=ones,
                                      qualified_score2_cameras=twos)))
    return result


def duration(spans):
    return fsum(end - start for start, end in union_spans(spans))


def raw_cores(timeline, path, qualified_actions):
    """Coalesce adjacent atoms only. Each atom retains its exact sources in the timeline."""
    cores = []
    dense_ids, action_ids = defaultdict(set), defaultdict(set)
    for row in timeline:
        cameras = row["trigger_sources"].get(path, [])
        if not cameras:
            continue
        if not cores or row["start_s"] != cores[-1]["end_s"]:
            dense_ids, action_ids = defaultdict(set), defaultdict(set)
            cores.append(dict(start_s=row["start_s"], core_id=f"{path}_{len(cores) + 1:04d}", trigger_type=path,
                              timeline_interval_ids=[], source_dense_segment_ids=dense_ids, qualifying_action_ids=action_ids))
        core = cores[-1]
        core["end_s"] = row["end_s"]
        core["timeline_interval_ids"].append(row["interval_id"])
        for camera in cameras:
            dense_ids[camera].update(d["dense_segment_id"] for d in row["cameras"][camera]["dense_segments"]
                                     if d["evidence_eligible"])
            if path == RATIO:
                for start, end, action_id in qualified_actions[camera]:
                    if start < row["end_s"] and row["start_s"] < end:
                        action_ids[camera].add(action_id)
            elif path in (COMMON_LOW, HEAD_POLICY):
                for action in row["cameras"][camera]["score2_actions"]:
                    if action["trigger_qualified"]:
                        action_ids[camera].add(action["action_id"])
    for core in cores:
        for field in ("source_dense_segment_ids", "qualifying_action_ids"):
            core[field] = {cam: sorted(ids) for cam, ids in core[field].items()}
        core["support_cameras"] = sorted(core["source_dense_segment_ids"])
        core["duration_s"] = core["end_s"] - core["start_s"]
    return cores


def merge_cores(cores, gap):
    groups = []
    for core in cores:
        if not groups or Decimal(str(core["start_s"])) - Decimal(str(groups[-1][-1]["end_s"])) > gap:
            groups.append([])
        groups[-1].append(core)
    return groups


def overlapping_reviews(groups):
    """Union already expanded windows in one sweep. No second expansion."""
    clusters = []
    for group in sorted(groups, key=lambda g: (g["review_start_s"], g["review_end_s"])):
        start, end = group["review_start_s"], group["review_end_s"]
        if clusters and start < clusters[-1]["end_s"]:
            cluster = clusters[-1]
            cluster["end_s"] = max(end, cluster["end_s"])
        else:
            cluster = dict(span(start, end), groups=[])
            clusters.append(cluster)
        cluster["groups"].append(group)
    return clusters


def with_support(row, cameras):
    return dict(row, support_cameras=cameras, support_camera_count=len(cameras))


def build_core_windows(timeline, catalog, action_edges, config, status, audit, video_end):
    rules = config["core_window_rules_enabled"]
    gap = Decimal(str(config["core_merge_gap_s"])) if rules else Decimal(0)
    minimum = Decimal(str(config["min_core_window_duration_s"])) if rules else Decimal(0)
    before = config["review_context_before_s"] if rules else 0
    after = config["review_context_after_s"] if rules else 0
    starts = [r["start_s"] for r in timeline]
    ends = [r["end_s"] for r in timeline]
    actions = mapped_actions(catalog, config["reference_camera"])
    qualified_ids = {(a["camera_id"], a["action_id"]) for a in audit["actions"] if a["trigger_qualified"]}
    qualified_actions = defaultdict(list)
    for action in actions:
        cam = action["source_ref"]["camera_id"]
        if (cam, action["action_id"]) in qualified_ids:
            qualified_actions[cam].append((*bounds(action["reference_interval"]), action["action_id"]))

    raw, groups, filtered = [], [], []
    retained_support = defaultdict(set)
    path_stats = {}
    unified = config["trigger_policy"] == UNIFIED_POLICY
    head = config["trigger_policy"] == HEAD_POLICY
    paths = (HEAD_POLICY,) if head else (COMMON_LOW,) if unified else (TRIPLE, RATIO)
    for path in paths:
        cores = raw_cores(timeline, path, qualified_actions)
        raw.extend(cores)
        merged = merge_cores(cores, gap)
        path_stats[path] = {"raw_core_count": len(cores), "actual_trigger_duration_s": duration(map(bounds, cores)),
                            "merged_window_count": len(merged), "filtered_window_count": 0}
        for pieces in merged:
            start, end = pieces[0]["start_s"], pieces[-1]["end_s"]
            rows = [with_support(row, row["trigger_sources"].get(path, []))
                    for row in timeline[bisect_right(ends, start):bisect_left(starts, end)]]
            group_id = f"group_{len(groups) + len(filtered) + 1:04d}"
            group = describe_group(rows, group_id, action_edges, status)
            actual = duration(map(bounds, pieces))
            group.update(trigger_type=path, raw_core_ids=[c["core_id"] for c in pieces],
                         raw_core_intervals=[span(*bounds(c)) for c in pieces],
                         core_start_s=start, core_end_s=end, merged_core_duration_s=end - start,
                         actual_trigger_duration_s=actual, core_evidence_coverage_ratio=actual / (end - start),
                         bridged_gap_intervals=[span(a["end_s"], b["start_s"]) for a, b in zip(pieces, pieces[1:])],
                         review_candidate_ids=[])
            if Decimal(str(end)) - Decimal(str(start)) < minimum:
                group["filter_reason"] = "below_min_core_window_duration"
                filtered.append(group)
                path_stats[path]["filtered_window_count"] += 1
                continue
            group.update(review_start_s=max(0.0, start - before), review_end_s=min(video_end, end + after))
            groups.append(group)
            for row in rows:
                retained_support[row["interval_id"]].update(row["support_cameras"])

    candidates = []
    for cluster in overlapping_reviews(groups):
        start, end = bounds(cluster)
        parents = cluster["groups"]
        rows = [with_support(row, sorted(retained_support.get(row["interval_id"], ())))
                for row in timeline[bisect_right(ends, start):bisect_left(starts, end)]]
        review = describe_review(start, end, rows, {"start": None, "end": None}, parents[0], actions, config, status)
        physical = union_spans(bounds(part) for part in review["core_evidence_intervals"])
        actual = duration(physical)
        types = sorted({g["trigger_type"] for g in parents})
        cid = f"review_{len(candidates) + 1:04d}"
        review.update(episode_candidate_id=cid, parent_group_ids=[g["evidence_group_id"] for g in parents],
                      merged_core_windows=[dict(span(*bounds(g)), trigger_type=g["trigger_type"],
                                                evidence_group_id=g["evidence_group_id"]) for g in parents],
                      trigger_type="mixed" if len(types) > 1 else types[0], trigger_types=types,
                      core_start_s=physical[0][0], core_end_s=physical[-1][1],
                      raw_core_intervals=[span(*part) for part in physical],
                      actual_trigger_duration_s=actual, review_start_s=start, review_end_s=end, review_duration_s=end - start,
                      merge_reason=sorted({reason for g in parents for reason in g["merge_reason"]}))
        for group in parents:
            group["review_candidate_ids"].append(cid)
        candidates.append(review)
    groups.sort(key=lambda g: (g["start_s"], g["trigger_type"]))
    filtered.sort(key=lambda g: (g["start_s"], g["trigger_type"]))
    covered = duration(map(bounds, candidates))
    diagnostics = {"raw_cores": sorted(raw, key=lambda r: (r["start_s"], r["trigger_type"])),
                   "filtered_core_windows": filtered, "by_trigger_type": path_stats,
                   "missing_required_cameras": sorted(set(config["score1_required_cameras"]) - catalog.keys()),
                   "raw_core_count": len(raw), "actual_trigger_duration_s": duration(map(bounds, raw)),
                   "qualified_score2_action_count": len(qualified_ids), "merged_window_count": len(groups) + len(filtered),
                   "filtered_window_count": len(filtered), "retained_core_window_count": len(groups),
                   "review_window_count": len(candidates), "review_coverage_s": covered, "review_coverage_ratio": covered / video_end}
    if unified:
        describe_intersection(timeline, groups, candidates, diagnostics, config["score1_required_cameras"])
    if head:
        describe_head_evidence(timeline, groups, candidates, diagnostics)
    return groups, candidates, diagnostics
