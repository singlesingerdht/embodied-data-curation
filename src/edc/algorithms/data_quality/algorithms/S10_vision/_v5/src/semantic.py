"""Identity is classified first. Only identified occurrences can receive a semantic conflict."""

import json
import re
from ..src.planning import card

IDENTITY = {"SAME": "SAME", "STAGES": "RELATED", "DIFFERENT": "DIFFERENT", "UNKNOWN": "UNRESOLVED"}
MEANING = {"AGREE": "SAME", "CONFLICT": "CONFLICT", "UNKNOWN": "UNRESOLVED"}


def classify(identity, meaning=None):
    if identity != "SAME":
        return IDENTITY[identity]
    return MEANING[meaning or "UNKNOWN"]


def normalize(s):
    return " ".join(re.findall(r"[\w'-]+", (s or "").casefold()))


def model_cards(ep, plan, key):
    result = {}
    for alias, atom in zip("AB", plan["edges"][key]["atoms"], strict=True):
        c = card(ep, plan, atom)
        result[alias] = dict(
            clause=c["clause"],
            original=c["original_caption"],
            camera=c["camera"],
            local=c["local"],
            before_after=[n["caption"] for n in c["neighbors"]],
        )
    return dict(claims=result, certified_windows=plan["edges"][key]["windows"])


def card_context(stage, card):
    context = card
    if stage == "identity":
        a, b = (v["clause"] for v in card["claims"].values())
        side = lambda t: set(re.findall(r"\b(?:left|right|both)\b", t, re.I))
        if side(a) and side(b) and side(a) != side(b):
            # Keep the two originals and all context. Also expose the independently
            # assessable occurrence cues with the disputed effector obscured.
            neutral = [
                re.sub(
                    r"\b(?:the )?(?:left|right|both) (?:hands?|arms?|grippers?|effectors?)\b",
                    "the effector",
                    t,
                    flags=re.I,
                )
                for t in (a, b)
            ]
            context = dict(
                card,
                identity_only_comparison=neutral,
                question=(
                    "Set aside the disputed effector. Do the remaining references establish ONE specific attempt? "
                    "Explicit references to the same unique occurrence count. Merely sharing a verb, object and time is insufficient."
                ),
            )
    text = json.dumps(context, ensure_ascii=True, separators=(",", ":")).replace("<", "\\u003c")
    return text


def reconcile_votes(plan, key, vote, old):
    """Disagreement about one occurrence is not independent evidence of two occurrences."""
    atoms = [plan["atoms"][a] for a in plan["edges"][key]["atoms"]]
    verbs = [normalize(a["action"]) for a in atoms]
    prior = old.get("relation")
    if vote["identity"] == "DIFFERENT" and (
        prior == "SAME" or (prior == "CONFLICT" and verbs[0] and verbs[0] == verbs[1])
    ):
        return dict(
            vote,
            identity="UNKNOWN",
            relation="UNRESOLVED",
            basis="identity_votes_disagree",
            identity_review=True,
        )
    if (
        vote["relation"] == "SAME"
        and prior == "RELATED"
        and old.get("field") == "distinct_stage"
        and verbs[0] != verbs[1]
        and any(re.match(r"^(?:hold|holding|holds|held|keep|maintain)", v) for v in verbs)
    ):
        return dict(
            vote,
            identity="UNKNOWN",
            relation="UNRESOLVED",
            basis="transition_vs_maintenance_disagreement",
            identity_review=True,
        )
    if vote["identity"] == "UNKNOWN" and prior in ("SAME", "CONFLICT"):
        return dict(vote, identity_review=True)
    return vote
