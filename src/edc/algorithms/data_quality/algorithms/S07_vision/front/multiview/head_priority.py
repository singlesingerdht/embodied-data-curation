"""Formal H fusion on eligible final Dense atoms, in reference-video time."""

from collections import defaultdict
from functools import lru_cache
import hashlib
import json
from pathlib import Path

from ..layout import DEFAULT_CAMERAS
from .inputs import HEAD_POLICY
from .qualified_low import coverage, eligible_atoms
from .timeline import bounds, classify


def apply_head_priority(intervals, events, status):
    result = []
    for row, cameras in eligible_atoms(intervals, events, include_action_ids=True):
        head = cameras["head_front"]
        sides = [cam for cam in ("camera1", "camera3")
                 if cameras[cam]["score"] == 1 and cameras[cam]["low_score_eligible"]]
        condition = None
        if head["score"] == 1 and head["low_score_eligible"] and sides:
            condition = "A"
        elif head["score2_qualified"] and len(sides) == 2:
            condition = "B"
        support = ["head_front", *sides] if condition else []
        result.append(dict(row, cameras=cameras, trigger_type=condition,
                           scores_by_camera={c: cameras[c]["score"] for c in DEFAULT_CAMERAS},
                           trigger_sources={HEAD_POLICY: support} if support else {},
                           **classify(cameras, (1, 2), status, qualified_score1_cameras=support,
                                      qualified_score2_cameras=support)))
    return result


def describe_head_evidence(timeline, groups, candidates, diag):
    atoms = {r["interval_id"]: r for r in timeline if r["trigger_type"]}
    for record in [*diag["raw_cores"], *groups, *diag["filtered_core_windows"], *candidates]:
        ids = ([p["timeline_interval_id"] for p in record["core_evidence_intervals"]]
               if "core_evidence_intervals" in record else record["timeline_interval_ids"])
        combos, conditions = defaultdict(list), defaultdict(list)
        details = []
        for key in ids:
            row = atoms[key]
            condition = row["trigger_type"]
            scores = row["scores_by_camera"]
            support = row["support_cameras"]
            combos[condition, tuple(scores.values()), tuple(support)].append(bounds(row))
            conditions[condition].append(bounds(row))
            details.append(dict(timeline_interval_id=key, start_s=row["start_s"], end_s=row["end_s"],
                                condition=condition, support_cameras=support,
                                non_support_cameras=[c for c in DEFAULT_CAMERAS if c not in support],
                                cameras={c: dict(score=v["score"], state=v["state"], evidence_eligible=v["evidence_eligible"],
                                                 low_score_eligible=v["low_score_eligible"], score2_qualified=v["score2_qualified"],
                                                 dense_segment_ids=[d["dense_segment_id"] for d in v["dense_segments"]],
                                                 action_ids=v["action_ids"], score2_actions=v["score2_actions"])
                                         for c, v in row["cameras"].items()}))
        record.update(trigger_types=sorted(conditions), trigger_type="+".join(sorted(conditions)),
                      score_combinations=[dict(trigger_type=k, scores_by_camera=dict(zip(DEFAULT_CAMERAS, scores)),
                                               support_cameras=list(support), **coverage(spans))
                                          for (k, scores, support), spans in combos.items()],
                      evidence_by_type={k: coverage(v) for k, v in conditions.items()}, evidence_atoms=details)
    parents = {g["evidence_group_id"]: g for g in groups}
    for candidate in candidates:
        for part in candidate["merged_core_windows"]:
            group = parents[part["evidence_group_id"]]
            part.update(trigger_type=group["trigger_type"], envelope_duration_s=group["merged_core_duration_s"],
                        bridged_gap_intervals=group["bridged_gap_intervals"])
    diag["condition_evidence"] = {k: coverage(bounds(r) for r in atoms.values() if r["trigger_type"] == k)
                                  for k in ("A", "B")}


@lru_cache(maxsize=1)
def implementation_digest():
    root = Path(__file__).parent
    files = sorted(root.glob("*.py"))
    return digest({f.name: hashlib.sha256(f.read_bytes().replace(b"\r\n", b"\n")).hexdigest() for f in files})


def digest(value):
    data = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(data).hexdigest()


def attach_provenance(reviews, sources):
    reviews["strategy_provenance"] = dict(schema="s07_head_priority_v1", implementation_sha256=implementation_digest(),
                                         configuration_sha256=digest(reviews["configuration"]),
                                         stage1_sha256={c: sources[c]["sha256"] for c in DEFAULT_CAMERAS})
