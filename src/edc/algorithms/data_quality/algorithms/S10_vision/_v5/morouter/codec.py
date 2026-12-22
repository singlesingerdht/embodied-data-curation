"""Strict envelopes, row-level quarantine and local, request-scoped aliases."""

from collections import defaultdict
import json
import math
import re
from ..src.protocol import Invalid
from . import protocol4, field_contract

from ..src.semantic import IDENTITY, MEANING
from ..batch.decisions import valid


class Object(dict):
    def __init__(self, pairs):
        super().__init__(pairs)
        self.duplicates = {k for k, v in pairs if sum(name == k for name, _ in pairs) > 1}


def duplicate(obj):
    if isinstance(obj, dict):
        return bool(obj.duplicates) or any(duplicate(x) for x in obj.values())
    return isinstance(obj, list) and any(duplicate(x) for x in obj)


def split(text, expected, *, recover=False):
    """No substring repair. A duplicate id key cannot claim either row."""
    valid(isinstance(text, str) and text.strip(), "empty_response")
    s = text.strip()
    notes = []
    match = re.fullmatch(r"\x60{3}(?:json)?[ \t]*\r?\n(.*?)\r?\n[ \t]*\x60{3}", s, re.S | re.I)
    if match:
        s = match[1]
        notes.append("unfenced")

    def finite(x):
        n = float(x)
        valid(math.isfinite(n), "nonfinite")
        return n

    try:
        doc = json.loads(s, object_pairs_hook=Object, parse_float=finite, parse_constant=finite)
    except (ValueError, RecursionError) as exc:
        # A complete sequence of comma-delimited objects has a unique lossless
        # interpretation. Never extract a prefix or repair a broken object.
        if not (recover and s.strip().startswith("{") and s.strip().endswith("}")):
            raise Invalid("malformed_or_truncated") from exc
        try:
            doc = json.loads(
                "[" + s + "]", object_pairs_hook=Object, parse_float=finite, parse_constant=finite
            )
        except (ValueError, RecursionError) as bad:
            raise Invalid("malformed_or_truncated") from bad
        valid(len(doc) > 1 and all(isinstance(v, dict) for v in doc), "malformed_or_truncated")
        notes.append("complete_object_sequence")
    if isinstance(doc, list):
        items = doc
        notes.append("array")
    elif isinstance(doc, dict) and "id" in doc:
        items = [doc]
        notes.append("single")
    elif (
        isinstance(doc, dict)
        and not doc.duplicates
        and len(doc) == 1
        and next(iter(doc)) in ("rows", "windows", "answers", "results")
    ):
        key = next(iter(doc))
        items = doc[key]
        if key != "rows":
            notes.append("wrapper_" + key)
    else:
        raise Invalid("invalid_envelope")
    valid(type(items) == list and items, "empty_or_invalid_rows")
    rows = defaultdict(list)
    extras = []
    for j, row in enumerate(items):
        uid = row.get("id") if isinstance(row, dict) else None
        if isinstance(row, dict) and "id" in row.duplicates:
            extras.append(dict(index=j, error="duplicate_id_key"))
            continue
        if type(uid) != str or uid not in expected:
            extras.append(dict(index=j, error="unknown_id"))
            continue
        rows[uid].append(row)
    out = {}
    for uid in expected:
        choices = rows[uid]
        error = (
            "missing_id"
            if not choices
            else "duplicate_id"
            if len(choices) > 1
            else "duplicate_key"
            if duplicate(choices[0])
            else None
        )
        out[uid] = (None if error else dict(choices[0]), error)
    return out, extras, notes


def text_vote(stage, row):
    valid(
        set(row) == {"id", "word"}
        and type(row["word"]) == str
        and row["word"] in (IDENTITY if stage == "identity" else MEANING),
        "invalid_choice",
    )
    return row["word"]


def parse(stage, content, tasks, ep=None, plan=None, *, recover=False):
    ids = [t["id"] for t in tasks]
    valid(len(set(ids)) == len(tasks), "duplicate_task_id")
    try:
        rows, extras, changes = split(content, ids, recover=recover)
    except Invalid as e:
        return dict(
            envelope=e.code,
            extra=[],
            changes=[],
            items=[dict(id=t["id"], key=t["key"], error=e.code, accepted=False) for t in tasks],
        )
    items = []
    for t in tasks:
        uid = t["id"]
        r, error = rows[uid]
        notes = []
        item = dict(id=uid, key=t["key"], error=error, accepted=False, changes=notes)
        if not error:
            try:
                if stage == "video":
                    valid(t.get("protocol") == protocol4.VERSION, "unsupported_video_protocol")
                    if recover:
                        r = field_contract.regroup(t, r, notes)
                    item["value"] = protocol4.decode(ep, plan, t, r, notes)
                else:
                    item["value"] = text_vote(stage, r)
                item["accepted"] = True
            except (ValueError, TypeError, KeyError, IndexError) as exc:
                item["error"] = getattr(exc, "code", "invalid_row")
        item["initial_state"] = (
            "rejected" if not item["accepted"] else "normalized" if changes or notes else "direct"
        )
        items.append(item)
    return dict(envelope=None, extra=extras, changes=changes, items=items)
