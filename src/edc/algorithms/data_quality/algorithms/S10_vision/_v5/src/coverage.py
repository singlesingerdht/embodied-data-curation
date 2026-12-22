from collections import Counter, defaultdict
from math import isclose, nextafter, inf
from .records import interp

LEGAL = {"EMITTED", "MERGED", "SPLIT", "HEAD_FALLBACK", "UNMAPPED", "REVIEW_REQUIRED"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def windows(items):
    out = []
    for lo, hi in sorted(tuple(w) for w in items):
        require(lo < hi, "empty or reversed interval")
        if out and lo <= out[-1][1]:
            out[-1][1] = max(hi, out[-1][1])
        else:
            out.append([lo, hi])
    return out


def subtract(interval, covered):
    lo, hi = interval
    result = []
    for a, b in windows(covered):
        if lo < min(a, hi):
            result.append([lo, min(a, hi)])
        lo = max(lo, b)
        if lo >= hi:
            break
    if hi > lo:
        result.append([lo, hi])
    return result


def disposition(pieces, owners):
    mapped = [p for p in pieces if p["top"] is not None]
    if not mapped:
        return "UNMAPPED"
    if any(p["handling"] == "REVIEW_REQUIRED" for p in mapped):
        return "REVIEW_REQUIRED"
    if len(owners) > 1:
        return "SPLIT"
    if any(p["handling"] == "HEAD_FALLBACK" for p in mapped):
        return "HEAD_FALLBACK"
    if any(p["handling"] == "MERGED" for p in mapped):
        return "MERGED"
    return "EMITTED"


def restore_native(native, extra):
    start, end = native["local"]
    slices = []
    for c in extra:
        lo, hi = max(start, c.local[0]), min(end, c.local[-1])
        if lo < hi:
            slices.append(([lo, hi], [interp(c.local, c.top, lo), interp(c.local, c.top, hi)], c.source))
    for w in subtract([start, end], [loc for loc, _, _ in slices]):
        slices.append((w, None, None))
    return sorted(slices)


def project(raw, timeline, ep, extra, proof):
    rows = {a["id"]: a for a in raw["annotations"]}
    require(
        len(rows) == len(raw["annotations"]) and rows.keys() == ep["annotations"].keys(),
        "annotation identity mismatch",
    )
    atoms = raw["atoms"]
    atom_counts = Counter(a["parent"] for a in atoms.values())
    ledger = defaultdict(list)
    assigned = {}
    events = {}
    old_visible = set()
    for e in timeline["events"]:
        event = e["event_id"]
        sources = e["sources"]
        members = []
        for s in sources:
            atom, aid = s["atom"], s["annotation_id"]
            require(
                atom not in assigned
                and atoms[atom]["parent"] == aid
                and s["original_caption"] == rows[aid]["caption"]
                and s["local"] == rows[aid]["local"]
                and s["camera"] == rows[aid]["camera"],
                "unbound event source",
            )
            assigned[atom] = event
            members.append(atom)
        events[event] = members
        for i, s in enumerate(e["segments"]):
            for atom in s["source_atoms"]:
                require(assigned[atom] == event, "cross-event source")
                aid = atoms[atom]["parent"]
                a = rows[aid]
                seg = ep["segments"][a["segment"]]
                curve = next(
                    c
                    for c in seg["maps"]
                    if nextafter(c["top"][0], -inf) <= s["top"][0]
                    and s["top"][1] <= nextafter(c["top"][-1], inf)
                )
                local = [
                    max(a["local"][0], min(a["local"][1], interp(curve["top"], curve["local"], t)))
                    for t in s["top"]
                ]
                # Use the stored exact endpoints when inverting recorded coverage boundaries.
                for span in a["spans"]:
                    for j in (0, 1):
                        if s["top"][j] == span[j + 2]:
                            local[j] = span[j]
                owner = s["atom"] == atom
                if owner and s["caption"]:
                    old_visible.add(aid)
                status = s["status"]
                final = s["caption"]
                if not final:
                    mode = "REVIEW_REQUIRED" if status != "PEER_CONTEXT_ONLY" else "CONTEXT_ONLY"
                    final = a["caption"] if atom_counts[aid] == 1 else atoms[atom]["clause"]
                elif not owner:
                    mode = "MERGED"
                elif status == "HEAD_FALLBACK":
                    mode = "HEAD_FALLBACK"
                else:
                    mode = "EMITTED"
                ledger[aid].append(
                    dict(
                        atom=atom,
                        event=event,
                        local=local,
                        top=s["top"],
                        handling=mode,
                        text=final,
                        formal_status=status,
                        selected=s["annotation_id"],
                        segment_index=i,
                        reason=s["reason"],
                        observations=s["observation_ids"],
                        disputed_pairs=s["disputed_pairs"],
                        unresolved_fields=s["unresolved_fields"],
                        evidence_ids=s["evidence_ids"],
                        source_role=("selected" if owner else "support") if s["caption"] else "attributed",
                        revision=s["revision"],
                        clock="formal",
                    )
                )
        for i, n in enumerate(e["native"]):
            atom, aid = n["atom"], n["annotation_id"]
            require(assigned[atom] == event and atoms[atom]["parent"] == aid, "unbound native interval")
            for local, top, basis in restore_native(n, extra.get(rows[aid]["segment"], [])):
                ledger[aid].append(
                    dict(
                        atom=atom,
                        event=event,
                        local=local,
                        top=top,
                        handling="EMITTED" if top else "UNMAPPED",
                        text=n["caption"],
                        formal_status="SOURCE_ONLY",
                        native_index=i,
                        source_role="attributed",
                        clock="split_source" if top else "native",
                        mapping_source=basis,
                        selected=aid,
                    )
                )
    require(assigned.keys() == atoms.keys() and rows.keys() == ledger.keys(), "missing source or atom")
    records = []
    for aid, a in rows.items():
        pieces = ledger[aid]
        children = [k for k, v in atoms.items() if v["parent"] == aid]
        for atom in children:
            parts = [p for p in pieces if p["atom"] == atom]
            spans = sorted(p["local"] for p in parts)
            require(
                spans
                and spans[0][0] == a["local"][0]
                and spans[-1][1] == a["local"][1]
                and all(isclose(s[1], t[0], abs_tol=2e-12, rel_tol=0) for s, t in zip(spans, spans[1:]))
                and all(x <= y for x, y in spans),
                "source interval gap/overlap " + aid,
            )
            old = windows(p["top"] for p in parts if p["clock"] == "formal")
            require(old == windows(s[2:] for s in a["spans"]), "certified coverage changed " + aid)
        targets = sorted({assigned[k] for k in children})
        status = disposition(pieces, targets)
        # Context-only singletons have a destination but no independent final claim.
        if all(p["handling"] in ("CONTEXT_ONLY", "UNMAPPED") for p in pieces) and status != "UNMAPPED":
            status = "REVIEW_REQUIRED"
        records.append(
            dict(
                **{
                    k: a[k]
                    for k in (
                        "id",
                        "caption",
                        "camera",
                        "local",
                        "source",
                        "segment",
                        "native_pts",
                        "time_base",
                        "spans",
                        "sync",
                    )
                },
                status=status,
                events=targets,
                atoms=children,
                pieces=pieces,
                old_visible=aid in old_visible,
            )
        )
    head_domain = windows(
        (interp(c["local"], c["top"], c["local"][0]), interp(c["local"], c["top"], c["local"][-1]))
        for s in ep["segments"].values()
        if s["camera"] == ep["primary"]
        for c in s["maps"]
    )
    restored_domain = [
        (c.top[0], c.top[-1])
        for sid, curves in extra.items()
        if ep["segments"][sid]["camera"] == ep["primary"]
        for c in curves
    ]
    head_domain = windows(head_domain + restored_domain)
    head = [r for r in records if r["camera"] == ep["primary"]]
    source_top = windows(p["top"] for r in head for p in r["pieces"] if p["top"])
    shown_top = windows(p["top"] for r in head for p in r["pieces"] if p["top"] and p["handling"] != "MERGED")
    # A peer selected within a frozen event may represent a merged Head source.
    merged_top = [p["top"] for r in head for p in r["pieces"] if p["handling"] == "MERGED"]
    require(windows(shown_top + merged_top) == source_top, "missing Head interval")
    gaps = [gap for w in head_domain for gap in subtract(w, source_top)]
    return dict(
        episode=ep["id"],
        primary=ep["primary"],
        records=records,
        events=events,
        seams=proof,
        head_domain=head_domain,
        head_source_gaps=gaps,
    )
