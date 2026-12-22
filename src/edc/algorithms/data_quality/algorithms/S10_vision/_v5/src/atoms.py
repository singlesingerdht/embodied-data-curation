"""Lossless clause extraction. Grammatical hints never decide event identity."""

import re
from .store import signature

ACTOR = r"(?:(?:left|right|both)\s+(?:robot(?:ic)?\s+)?(?:hands?|arms?|grippers?|manipulators?)|(?:the\s+)?robot(?:ic arm)?|gripper|manipulator|end effector|robot arm)"
SUBJECT = re.compile(r"^(?:the\s+)?(" + ACTOR + r")\s+", re.I)
INSTRUMENT_ACTOR = re.compile(r"\b(?:with|using|by)\s+(?:the\s+)?(" + ACTOR + r")\b", re.I)
VERB = re.compile(r"([A-Za-z][A-Za-z'-]*(?:\s+(?:up|down|out|off|over)\b)?)\s+(.+)", re.I)
CONNECT = re.compile(
    r"\s*[,;]?\s*\b(while|then|before|after)\b\s+|;\s*|[.!?]\s+(?=[A-Z])|\s*[,]?\s+\band\s+(?=(?:the\s+)?"
    + ACTOR
    + r"\b|(?:[a-z][a-z'-]*(?:\s+(?:up|down|out))?\s+(?:the|a|an|both|its)\s+))",
    re.I,
)
PREP = re.compile(
    r"\s+\b(?:from|with|using|toward[s]?|into|onto|on|off|above|under|to|while|until|by|at|in)\b", re.I
)


def extract(row):
    text = row.caption
    boundaries = [(0, None)]
    ends = []
    for match in CONNECT.finditer(text):
        ends.append(match.start())
        boundaries.append((match.end(), match.group().strip(" ,;").lower()))
    ends.append(len(text))
    atoms = []
    previous_actor = None
    for (start, link), end in zip(boundaries, ends):
        raw = text[start:end]
        clause = raw.strip(" \t\r\n,.;")
        if not clause:
            continue
        start += raw.index(clause)
        subject = SUBJECT.match(clause)
        tail_actor = INSTRUMENT_ACTOR.search(clause)
        actor = subject[1] if subject else tail_actor[1] if tail_actor else None
        body = clause[subject.end() :] if subject else clause
        verb = VERB.fullmatch(body)
        action = obj = None
        if verb and verb[1].lower() not in ("the", "a", "an", "it", "there", "is", "are", "was", "were"):
            action = verb[1]
            obj = PREP.split(verb[2], maxsplit=1)[0]
            obj = re.sub(r"^(?:the|a|an)\s+", "", obj, flags=re.I).strip(" ,.")
            if not obj:
                obj = None
        inferred = False
        if not actor and previous_actor and link in ("and", "then") and action:
            actor = previous_actor
            inferred = True
        atoms.append(
            dict(
                parent=row.id,
                ordinal=len(atoms),
                clause=clause,
                chars=[start, start + len(clause)],
                actor=actor,
                action=action,
                object=obj,
                actor_inherited=inferred,
                connector=link,
                parsing="hints" if action and obj else "retain_full_text",
            )
        )
        previous_actor = actor
    if not atoms:
        atoms.append(
            dict(
                parent=row.id,
                ordinal=0,
                clause=text,
                chars=[0, len(text)],
                actor=None,
                action=None,
                object=None,
                actor_inherited=False,
                connector=None,
                parsing="retain_full_text",
            )
        )
    for atom in atoms:
        atom["id"] = "a-" + signature([row.id, atom["ordinal"]])[:18]
    return atoms
