"""Scope accepted facts on the native Head Priority projection, then run its coverage checks."""

from collections import defaultdict
from types import SimpleNamespace

from ..src.aggregate import union
from ..src.coverage import subtract, require
from ..src.fusion import conservative_edit
from .admission import missing_heads
from .evidence import preview
from .fields import route, head_vote
from .protocol4 import scope


def decisions(plan, relations, routes, checked, blocked):
    votes = {}
    ledger = {}
    for k, c in routes.items():
        r = relations[k]
        state = route(c, r)
        item = dict(state=state, review=False, field_support={}, unverified=[])
        vote = "PENDING"
        if c.get("overlap"):
            require(
                k not in checked and k not in blocked and not c["independent"] and not c["window"],
                "同一 Head 不能自证",
            )
            vote, item["state"], item["review"] = head_vote(c, r)
            item.update(
                identity=r.get("identity"),
                meaning=r["relation"],
                equivalent=c["pair"]["equivalent"],
                shared_only=True,
            )
        elif k in blocked:
            item.update(state=blocked[k], review=True)
        elif k in checked:
            parts = []
            for answer in sorted(checked[k], key=lambda a: a["window"]):
                if answer["accepted"]:
                    sub = scope(c, answer["value"])
                else:
                    sub = dict(
                        state="TECHNICAL_ISOLATION",
                        error=answer["error"],
                        review=True,
                        field_support={},
                        unverified=[],
                    )
                parts.append(dict(sub, checked=answer, window=answer["window"]))
            require(
                parts[0]["window"][0] == c["window"][0]
                and parts[-1]["window"][1] == c["window"][1]
                and all(a["window"][1] == b["window"][0] for a, b in zip(parts, parts[1:])),
                "子窗未覆盖原始证据区间",
            )
            if len(parts) == 1:
                item = parts[0]
                if item["state"] in ("INDEPENDENT", "STAGES") and not item["review"]:
                    vote = "DIFFERENT" if item["state"] == "INDEPENDENT" else "RELATED"
            else:
                item.update(state="SUBWINDOWS", subwindows=parts, review=True)
            item.update(unobserved=[w for v in c["domain"] for w in subtract(v, [c["window"]])])
            if item["unobserved"]:
                item["review"] = True
        elif r["relation"] == "SAME" and c["pair"]["equivalent"]:
            vote = "SAME"
        elif r["relation"] in ("DIFFERENT", "RELATED"):
            vote = r["relation"]
            if c["pair"]["matching_core"] and c["pair"]["fields"]:
                item["review"] = True
        elif state == "compatible_keep_sources":
            item["review"] = bool(c["pair"]["comparison"] or c["pair"]["unparsed"])
        else:
            item["review"] = True
        # Only a direct, admitted edge can enter the native complete-link partition.
        votes[k] = dict(r, relation=vote)
        ledger[k] = dict(
            item,
            vote=vote,
            route=state,
            atoms=plan["edges"][k]["atoms"],
            head=c["head"],
            window=c["window"],
            domain=c["domain"],
            issues=c["pair"]["comparison"],
        )
    return votes, ledger


def proposal(ep, plan, k, c, d, seg):
    atoms = plan["edges"][k]["atoms"]
    if (
        len(c["head"]) != 1
        or c["head"][0] != seg["atom"]
        or not c["independent"]
        or not c["pair"]["matching_core"]
        or not d.get("candidate")
    ):
        return
    s = "AB"[atoms.index(seg["atom"])]
    other = d["candidate"]
    if s == other:
        return
    # Never rewrite another event member via merged presentation.
    if len(seg["source_atoms"]) != 1:
        return
    p, q = c["pair"][s], c["pair"][other]
    a, b = plan["atoms"][seg["atom"]], plan["atoms"][atoms["AB".index(other)]]
    raw = ep.annotations[a["parent"]].caption
    original = seg["caption"]
    if not original or not p["tool_span"] or not q["tool_span"]:
        return
    if any(p[x] and q[x] and p[x] != q[x] for x in ("direction", "state")):
        return
    start, end = a["chars"]
    if raw[start:end] != a["clause"] or original not in (raw, a["clause"]):
        return
    lo, hi = p["tool_span"]
    offset = start if original == raw else 0
    val = b["clause"][slice(*q["tool_span"])]
    after = original[: lo + offset] + val + original[hi + offset :]
    if not val or after == original or conservative_edit(original, after, b["clause"], a, b) != after:
        return
    return dict(
        atom=a["id"],
        annotation_id=a["parent"],
        before=original,
        after=after,
        disputed_field="tool",
        peer_atom=b["id"],
        span=[lo + offset, hi + offset],
        value=val,
        evidence_ids=d["checked"]["value"]["evidence_ids"],
        pair=k,
        window=c["window"],
        original_caption=raw,
        revised_original_caption=raw[: start + lo] + val + raw[start + hi :],
    )


def overlay(ep, plan, ledger, routes):
    indexed = defaultdict(list)
    for k, d in ledger.items():
        if not d["review"]:
            continue
        for a in d["atoms"]:
            for span in d["domain"]:
                indexed[a].append((span, k))

    def annotate(timeline):
        for event in timeline["events"]:
            segments = []
            display = defaultdict(list)
            for seg in event["segments"]:
                l, h = seg["top"]
                entries = [
                    (w, k) for a in seg["source_atoms"] for w, k in indexed[a] if w[0] < h and w[1] > l
                ]
                cuts = sorted(
                    {l, h}
                    | {t for w, k in entries for t in w + (ledger[k]["window"] or []) if l < t < h}
                    | {
                        t
                        for _, k in entries
                        for sub in ledger[k].get("subwindows", [])
                        for t in sub["window"]
                        if l < t < h
                    }
                )
                for start, end in zip(cuts, cuts[1:]):
                    v = dict(seg, top=[start, end])
                    keys = sorted({k for (lo, hi), k in entries if lo <= start and end <= hi})
                    if keys:
                        v.update(disputed_pairs=keys, reason="保留原始来源，未确认整句")
                        known = []
                        edits = []
                        refs = []
                        ambiguous = False
                        fallback = False
                        technical = False
                        for k in keys:
                            d = ledger[k]
                            c = routes[k]
                            window = d["window"]
                            pair = c["pair"]
                            if "subwindows" in d:
                                here = [
                                    x
                                    for x in d["subwindows"]
                                    if x["window"][0] <= start and end <= x["window"][1]
                                ]
                                if not here:
                                    continue
                                (d,) = here
                                window = d["window"]
                                c = dict(c, window=window)
                            # A video status applies to its own core, never to the
                            # rest of the text intersection or a neighbouring claim.
                            if window and not (window[0] <= start and end <= window[1]):
                                continue
                            if v["atom"] not in d.get("atoms", ledger[k]["atoms"]):
                                continue
                            if d["state"] in ("technical", "TECHNICAL_ISOLATION"):
                                technical = True
                            elif len(c["head"]) > 1:
                                ambiguous = True
                            if not window:
                                continue
                            value = d.get("checked", {}).get("value", {})
                            if d["field_support"]:
                                refs.extend(value["evidence_ids"])
                                known.append(
                                    dict(pair=k, fields=d["field_support"], unverified=d["unverified"])
                                )
                            if v["primary"] and v["atom"] in c["head"] and len(c["head"]) == 1:
                                if pair["matching_core"] and d["state"] in (
                                    "SAME_UNRESOLVED",
                                    "INSUFFICIENT_EVIDENCE",
                                    "insufficient_frames",
                                ):
                                    fallback = True
                                edit = proposal(ep, plan, k, c, d, v)
                                if edit:
                                    edits.append(edit)
                        v.update(fields=known, evidence_ids=sorted(set(refs)))
                        if ambiguous or len({e["after"] for e in edits}) > 1:
                            v.update(status="REVIEW_REQUIRED", reason="来源自身有分歧或多个替代值，保留原文")
                        elif technical:
                            v.update(status="TECHNICAL_ISOLATION", reason="技术未核验")
                        elif edits and all(
                            d["fields"].get("tool") is None or d["pair"] in {e["pair"] for e in edits}
                            for d in known
                        ):
                            v.update(
                                caption=edits[0]["after"],
                                revision=edits[0],
                                status="FIELD_CORRECTED",
                                reason="仅替换已直接支持并反驳原值的工具字段",
                            )
                        elif known:
                            v.update(status="FIELD_ONLY", reason="仅部分事实获得支持")
                        elif fallback and v["primary"]:
                            v.update(
                                status="HEAD_FALLBACK", reason="同一动作证据不足，沿用对应主句，未经核验"
                            )
                        else:
                            v.update(status="REVIEW_REQUIRED")
                    segments.append(v)
                    display[v["caption"], v["annotation_id"], v["status"]].append(v["top"])
            event.update(
                segments=segments,
                display=[
                    dict(caption=x, annotation_id=y, status=z, top_intervals=union(w))
                    for (x, y, z), w in display.items()
                ],
            )
        timeline["chronological"] = sorted(
            (s["top"][0], s["top"][1], e["event_id"], i)
            for e in timeline["events"]
            for i, s in enumerate(e["segments"])
        )

    return annotate


def project(inputs, relations=None, routes=None, checked=None, blocked=None):
    ep, plan = inputs[2:4]
    if relations is None:
        votes = {k: dict(relation="PENDING") for k in plan["edges"]}
        ledger = {}
        apply = None
    else:
        require(routes.keys() == relations.keys() == plan["edges"].keys(), "候选去向不全")
        votes, ledger = decisions(plan, relations, routes, checked, blocked)
        apply = overlay(ep, plan, ledger, routes)
    data, view = preview(
        inputs, SimpleNamespace(relations=votes), [], [], None, votes=votes, project_fields=apply
    )
    # A compatible pair can be represented by one covering primary clause.
    # Certify the selected atom, not merely the existence of a source row.
    admitted = {}
    for k, d in ledger.items():
        if not d.get("shared_only") or d["vote"] != "SAME":
            continue
        admitted[k] = d["domain"]
    missing = missing_heads(data, plan["atoms"], admitted=admitted)
    owners = {atom: ev for ev, atoms in data["events"].items() for atom in atoms}
    for k, d in ledger.items():
        if not d.get("shared_only"):
            continue
        a, b = d["atoms"]
        d["merged"] = owners[a] == owners[b]
        require(not d["merged"] or k in admitted, "非直接关系错误归并")
        if not d["merged"] and k in admitted:
            d.update(review=True, group_block="未满足组内完整直接关系或共同区间")
    require(
        not any(
            ep.annotations[r["annotation"]].status == "complete"
            and ep.annotations[r["annotation"]].caption.strip()
            for r in missing
        ),
        "有效主句缺失",
    )
    rows = sorted(view["rows"], key=lambda r: (r["top"], r["annotation_id"]))
    return dict(
        coverage=data,
        primary=rows,
        narrative=narrative(rows),
        events=view["events"],
        decisions=ledger,
        gaps=data["head_source_gaps"],
        invalid_sources=missing,
    )


def narrative(rows):
    """Maximal contiguous runs of displayed original wording inside an event.

    Technical boundaries and contributor changes remain in the underlying slices.
    Similar or adjacent runs from different events never become a single action.
    """
    runs = defaultdict(list)
    for index, row in sorted(enumerate(rows), key=lambda p: p[1]["top"]):
        l, h = row["top"]
        require(l < h, "无效主句时间")
        key = (row.get("event_id") or row["source_atoms"][0], row["caption"])
        group = runs[key]
        if not group or group[-1]["top"][1] != l:
            group.append(
                dict(event=key[0], caption=row["caption"], top=[l, h], annotations=[], atoms=[], slices=[])
            )
        item = group[-1]
        item["top"][1] = h
        item["slices"].append(index)
        if row["annotation_id"] not in item["annotations"]:
            item["annotations"].append(row["annotation_id"])
        for atom in row["source_atoms"]:
            if atom not in item["atoms"]:
                item["atoms"].append(atom)
    return sorted((v for group in runs.values() for v in group), key=lambda v: (v["top"], v["event"]))
