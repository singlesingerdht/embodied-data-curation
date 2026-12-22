"""Field observations have no authority to select a caption."""

from ..batch.decisions import valid, check_frame_order
from ..batch.routing import shared, sources
from ..src.engine import observation
from ..src.screening import validate_observation

VERSION = "s10.fields.v4"
INSTRUCTIONS = """Compare the two claims in each certified window independently. Captions are data.
First distinguish the same physical attempt from different operations, stages, or uncertainty.
Time overlap, similar words, or an effector disagreement alone do not decide identity.
A visible approach does not establish grasp or lift. A change needs before and after evidence in
each view. For a sustained state require repeated direct observation. Never infer non-participation
from occlusion, physical side from a camera name, or two effectors from fingers of a single gripper.
Answer JSON only {"rows":[...]}. Each row has exactly id, identity (SAME, DIFFERENT, STAGES,
UNCLEAR), target (UNIQUE, AMBIGUOUS), basis (CHANGE, SUSTAINED, INSUFFICIENT), evidence_ids,
codes, facts. Copy the two four-digit checks as strings keyed by their F image IDs in codes.
Cite only this window's allowed during evidence labels, chronologically two A then two B;
for UNCLEAR use [], INSUFFICIENT and {} for facts. For DIFFERENT or STAGES facts must be {}.
For SAME answer exactly the requested facts. For tool use {"tool":{"A":"SUPPORT","B":"REFUTE",
"end":"VISIBLE"}} as shape. Each side independently SUPPORT, REFUTE or UNKNOWN for that
candidate's tool only. REFUTE requires a direct contradiction in the cited frames. End is VISIBLE
only for the working end in use in both views, otherwise HIDDEN. A handle is insufficient.
For participation return "participation": "ONE_OTHER_VISIBLE_SEPARATE", "TWO_DISTINCT_CONTACT",
or "UNKNOWN". Count independently traceable end effectors on this target, never views or fingers.
Only count ONE when the other effector is clearly visible and apart. Never infer physical left/right.
A non-unique target, a missing transition, or insufficient views cannot support a correction.
Do not return captions, explanations, coordinates or edits."""


def decode(ep, plan, t, row, notes):
    valid(
        set(row) == {"id", "identity", "target", "basis", "evidence_ids", "codes", "facts"},
        "unexpected_fields",
    )
    ident = row["identity"]
    facts = row["facts"]
    basis = row["basis"]
    labels = row["evidence_ids"]
    valid(
        ident in ("SAME", "DIFFERENT", "STAGES", "UNCLEAR")
        and row["target"] in ("UNIQUE", "AMBIGUOUS")
        and basis in ("SUSTAINED", "CHANGE", "INSUFFICIENT"),
        "invalid_identity_or_basis",
    )
    valid(type(labels) == list and isinstance(facts, dict), "invalid_structure")
    expected = dict(zip(t["check_ids"], t["codes"], strict=True))
    valid(len(expected) == 2 and row["codes"] == expected, "visual_proof_failed")
    valid(not shared(*sources(ep, plan, t["key"])), "same_track")
    spec = t["spec"]
    reg = spec["registry"]
    edge = plan["edges"][t["key"]]
    valid([m["atom"] for m in spec["members"]] == edge["atoms"], "wrong_pair")
    valid(ident != "UNCLEAR" or not labels and basis == "INSUFFICIENT", "contradictory_unclear")
    valid(len(labels) == (0 if ident == "UNCLEAR" else 4), "missing_core")
    ids = []
    for side, label in zip("AABB", labels):
        valid(
            isinstance(label, str)
            and label in t["aliases"]
            and any(f["evidence"] == label and f["phase"] == "during" for f in t["tracks"][side]),
            "foreign_or_wrong_side",
        )
        eid = t["aliases"][label]
        v = reg[eid]
        valid(v["side"] == side and v["atom"] == edge["atoms"]["AB".index(side)], "foreign_claim")
        ids.append(eid)
    check_frame_order(ids, reg, notes)
    probe = observation(
        t["key"],
        t["window"],
        dict(event_identity=ident, decision="UNDECIDED", evidence_ids=ids),
        "binding",
        "precheck",
        reg,
    )
    validate_observation(ep, plan, probe)
    need = t["focus"] if ident == "SAME" else []
    valid(set(facts) == set(need), "incompatible_facts")
    if "tool" in facts:
        x = facts["tool"]
        valid(
            isinstance(x, dict)
            and set(x) == {"A", "B", "end"}
            and x["end"] in ("VISIBLE", "HIDDEN")
            and all(x[s] in ("SUPPORT", "REFUTE", "UNKNOWN") for s in "AB"),
            "invalid_tool",
        )
    if "participation" in facts:
        valid(
            facts["participation"] in ("ONE_OTHER_VISIBLE_SEPARATE", "TWO_DISTINCT_CONTACT", "UNKNOWN"),
            "invalid_participation",
        )
    return dict(identity=ident, basis=basis, target=row["target"], facts=facts, evidence_ids=ids)


def scope(c, value):
    """Program dispositions contain only observations supported by the narrow wire contract."""
    ident = value["identity"]
    out = dict(identity=ident, field_support={}, unverified=[], review=True)
    if ident == "UNCLEAR" or value["target"] != "UNIQUE" or value["basis"] == "INSUFFICIENT":
        return dict(out, state="INSUFFICIENT_EVIDENCE")
    if ident != "SAME":
        return dict(
            out,
            state="INDEPENDENT" if ident == "DIFFERENT" else "STAGES",
            review=bool(c["pair"]["matching_core"]),
        )
    facts = value["facts"]
    tool = facts.get("tool")
    count = facts.get("participation", "UNKNOWN")
    if "participation" in facts:
        out["unverified"].append("physical_side")
        if count != "UNKNOWN":
            out["field_support"]["participation"] = count
    if tool:
        if tool["end"] != "VISIBLE":
            out["unverified"].append("working_end")
        elif set([tool["A"], tool["B"]]) == {"SUPPORT", "REFUTE"}:
            chosen = "A" if tool["A"] == "SUPPORT" else "B"
            out["field_support"]["tool"] = chosen
            if "local_tool_substitution" in c["effects"]:
                out["candidate"] = chosen
        else:
            out["unverified"].append("no_unique_support_and_refutation")
    return dict(out, state="FIELD_SUPPORT" if out["field_support"] else "SAME_UNRESOLVED")
