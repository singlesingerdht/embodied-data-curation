from ..src.flash_http import Stop
from ..src.protocol import Invalid


def require(ok, reason):
    if not ok:
        raise Stop(reason)


def valid(ok, reason):
    if not ok:
        raise Invalid(reason)


def check_frame_order(ids, reg, notes):
    valid(isinstance(ids, list) and all(isinstance(i, str) and i in reg for i in ids), "foreign_evidence_id")
    if not ids:
        return ids
    valid(
        len(ids) == len(set(ids)) == 4 and all(reg[i]["phase"] == "during" for i in ids),
        "invalid_evidence_order",
    )
    order = "".join(reg[i]["side"] for i in ids)
    valid(order in ("AABB", "BBAA"), "invalid_evidence_order")
    for i, j in (ids[:2], ids[2:]):
        valid(reg[i]["pts"] < reg[j]["pts"], "nonchronological_evidence")
    if order == "BBAA":
        notes.append("stable_groups_BBAA")
        return ids[2:] + ids[:2]
    return ids
