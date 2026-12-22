from collections import Counter

from ..batch.decisions import valid


def regroup(t, row, notes):
    """Stable grouping only. No substitutions, sorting by time, or evidence selection."""
    valid(row.get("id") == t["id"], "wrong_id")
    labels = row.get("evidence_ids")
    if not (isinstance(labels, list) and len(labels) == 4 and all(type(x) is str for x in labels)):
        return row
    lookup = {}
    for side in "AB":
        for f in t["tracks"][side]:
            label = f["evidence"]
            if not label:
                continue
            valid(
                label not in lookup and f["phase"] == "during" and label in t["aliases"], "ambiguous_evidence"
            )
            lookup[label] = side
    if not all(x in lookup for x in labels):
        return row
    sides = [lookup[x] for x in labels]
    if sides == list("AABB"):
        return row
    valid(len(set(labels)) == 4 and Counter(sides) == Counter("AABB"), "foreign_or_wrong_side")
    ordered = [x for s in "AB" for x in labels if lookup[x] == s]
    notes.append(dict(change="stable_side_grouping", original=list(labels), local=ordered))
    return dict(row, evidence_ids=ordered)
