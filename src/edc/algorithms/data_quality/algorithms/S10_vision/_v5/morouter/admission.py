"""Only decisions admitted here may vote in the API coverage projection."""

import re

from ..src.aggregate import union


def norm(value):
    # Retain negation, word order, punctuation inside a clause, direction and stage.
    return " ".join((value or "").casefold().strip().rstrip(".").split())


def equivalent(a, b):
    # Full clause equality modulo surface formatting and the optional definite
    # article inside a partitive. Equal parsed triples alone never suffice.
    def form(v):
        return re.sub(r"\bof the\b", "of", norm(v))

    if not form(a["clause"]) or form(a["clause"]) != form(b["clause"]):
        return False
    if a.get("actor_inherited") or b.get("actor_inherited"):
        return False
    return all(
        form(a.get(k)) == form(b.get(k))
        for k in ("actor", "action", "object", "tool", "stage", "direction", "result")
    )


def missing_heads(records, atoms, *, admitted=None):
    """Check each Head piece against the actual emitted owner, not catalogue membership."""
    from ..src.planning import pair_id

    def represents(p, q):
        if (
            q.get("top") != p["top"]
            or q.get("event") != p["event"]
            or q.get("handling") not in ("EMITTED", "HEAD_FALLBACK")
            or q.get("selected") != p.get("selected")
            or q.get("text") != p.get("text")
        ):
            return False
        if equivalent(atoms[p["atom"]], atoms[q["atom"]]):
            return True
        # A direct compatibility vote authorizes representation only where
        # both original claims are active. The chosen words must remain original.
        if not admitted or q.get("revision"):
            return False
        key = pair_id(p["atom"], q["atom"])
        return any(l <= p["top"][0] < p["top"][1] <= h for l, h in union(admitted.get(key, [])))

    missing = []
    for record in records["records"]:
        if record["camera"] != records["primary"]:
            continue
        for p in record["pieces"]:
            if not p["top"]:
                continue
            if p["handling"] == "MERGED":
                owner = next((v for v in records["records"] if v["id"] == p["selected"]), None)
                if (
                    owner
                    and owner["camera"] == records["primary"]
                    and any(represents(p, q) for q in owner["pieces"])
                ):
                    continue
            elif p["handling"] in ("EMITTED", "HEAD_FALLBACK") and p["selected"] == record["id"]:
                before = record["caption"] if len(record["atoms"]) == 1 else atoms[p["atom"]]["clause"]
                if norm(p["text"]) == norm(before) or p.get("revision"):
                    continue
            missing.append(
                dict(
                    annotation=record["id"],
                    atom=p["atom"],
                    top=p["top"],
                    selected=p.get("selected"),
                    displayed=p["text"],
                    reason="被归并后主叙述缺少动作",
                )
            )
    return missing
