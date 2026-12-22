"""Project each certified evidence interval onto its active primary-camera clause."""

from collections import defaultdict
from difflib import SequenceMatcher
import re

from ..src.aggregate import assemble, union
from ..src.store import signature


def conservative_edit(before, suggestion, support, head_atom=None, peer_atom=None):
    """Only one local substitution grounded in the selected source; never import an extra clause."""
    if not suggestion or not support:
        return None
    words = lambda t: list(re.finditer(r"\w+(?:['’-]\w+)*|[^\w\s]", t))
    left, right = words(before), words(suggestion)
    tokens = lambda w: [x.group().casefold() for x in w]
    a, b = tokens(left), tokens(right)
    ops = [op for op in SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if op[0] != "equal"]
    if len(ops) != 1:
        return None
    op, i, j, k, l = ops[0]
    if op != "replace" or j - i > 3 or l - k > 3:
        return None
    if not any(
        re.search(r"\w", t) and t not in ("a", "an", "the", "to", "of", "on", "with", "by", "at", "in", "and")
        for t in a[:i] + a[j:]
    ):
        return None
    if max(j - i, l - k) > 1:
        if not head_atom or not peer_atom:
            return None
        differences = [
            field for field in ("actor", "action", "object") if head_atom.get(field) != peer_atom.get(field)
        ]
        if len(differences) != 1:
            return None
        field = differences[0]
        if not head_atom.get(field) or not peer_atom.get(field):
            return None
        contains = lambda seq, part: any(seq[n : n + len(part)] == part for n in range(len(seq)))
        if not contains(tokens(words(head_atom[field])), a[i:j]) or not contains(
            tokens(words(peer_atom[field])), b[k:l]
        ):
            return None
    inserted = b[k:l]
    peer = tokens(words(support))
    if not any(peer[n : n + len(inserted)] == inserted for n in range(len(peer))):
        return None
    return (
        before[: left[i].start()]
        + suggestion[right[k].start() : right[l - 1].end()]
        + before[left[j - 1].end() :]
    )


def project(ep, plan, relations, obs, phase):
    fine, groups = assemble(ep, plan, relations, obs, phase)
    byobs = {v["id"]: v for v in obs}
    atoms = plan["atoms"]

    def row(a):
        return ep.annotations[atoms[a]["parent"]]

    def text(a):
        r = row(a)
        return r.caption if len(plan["byrow"][r.id]) == 1 else atoms[a]["clause"]

    paired = defaultdict(list)
    for key, edge in plan["edges"].items():
        for a in edge["atoms"]:
            paired[a].append(key)
    with_head = {
        e["event_id"] for e in groups["events"] if any(v["camera"] == ep.primary for v in e["originals"])
    }
    runs = defaultdict(list)
    fallbacks = []
    reviews = []
    for sl in fine["intervals"]:
        current = sl["atoms"]
        w = sl["top"]
        mid = sum(w) / 2
        valid = [a for a in current if row(a).status == "complete" and text(a).strip()]
        primary = sorted(
            (a for a in valid if row(a).camera == ep.primary), key=lambda a: (row(a).local[0], row(a).id, a)
        )
        observed = [byobs[n] for n in sl["observations"]]
        active_keys = sorted(
            {
                k
                for a in current
                for k in paired[a]
                if any(lo <= mid < hi for lo, hi in plan["edges"][k]["windows"])
            }
        )
        contested = [
            k
            for k in active_keys
            if relations[k]["relation"] in ("CONFLICT", "UNRESOLVED")
            and not any(v["pair"] == k and v["result"]["event_identity"] == "DIFFERENT" for v in observed)
        ]
        uncertain = [
            v
            for v in observed
            if v["result"]["event_identity"] != "DIFFERENT" and v["result"]["decision"] == "UNDECIDED"
        ]
        supported = {a for v in observed for a in v["result"]["supported_atoms"]}
        rejected = {a for v in observed for a in v["result"]["contradicted_atoms"]}
        who = (
            next((a for a in primary if a in supported), primary[0])
            if primary
            else next(iter(sorted(set(valid) & supported)), min(valid, default=None))
        )
        status = "SOURCE_ONLY"
        canonical = text(who) if who else None
        edit = None
        reason = None
        anchor_conflict = any(
            relations[k]["relation"] == "CONFLICT"
            and all(row(a).camera == ep.primary for a in plan["edges"][k]["atoms"])
            for k in contested
        )
        if who is None:
            status = "UNRESOLVED"
            reason = "missing valid source"
        elif who in rejected or set(current) & supported & rejected:
            status = "MANUAL_REVIEW"
            canonical = None
            reason = "visual contradiction; no safe primary replacement"
            proposals = []
            for v in observed:
                r = v["result"]
                suggest = r.get("revision_suggestion")
                if (
                    who not in rejected
                    or not primary
                    or who not in r["contradicted_atoms"]
                    or len(r["supported_atoms"]) != 1
                ):
                    continue
                if suggest and (suggest["atom"] != who or suggest["annotation_id"] != row(who).id):
                    continue
                peer = r["supported_atoms"][0]
                after = conservative_edit(
                    text(who), suggest["text"] if suggest else text(peer), text(peer), atoms[who], atoms[peer]
                )
                original = row(who).caption
                occurrences = list(re.finditer(re.escape(text(who)), original, re.IGNORECASE))
                if after and len(occurrences) == 1:
                    span = occurrences[0]
                    proposals.append(
                        dict(
                            annotation_id=row(who).id,
                            before=text(who),
                            after=after,
                            original_caption=original,
                            revised_original_caption=original[: span.start()]
                            + after
                            + original[span.end() :],
                            disputed_field=relations[v["pair"]]["field"],
                            problem=r["reason"],
                            evidence_ids=r["evidence_ids"],
                            observation_id=v["id"],
                        )
                    )
            if (
                proposals
                and len({p["after"] for p in proposals}) == 1
                and who not in supported
                and not any(v["result"]["decision"] == "NEITHER" for v in observed)
            ):
                edit = proposals[0]
                canonical = edit["after"]
                status = "VIDEO_VERIFIED"
                reason = edit["problem"]
        elif who in supported:
            status = "VIDEO_VERIFIED"
        elif anchor_conflict:
            status = "MANUAL_REVIEW"
            canonical = None
            reason = "incompatible primary claims"
        elif contested or uncertain:
            reason = (
                " | ".join(dict.fromkeys(v["result"]["reason"] for v in uncertain))
                or "unresolved semantic disagreement"
            )
            status = "HEAD_FALLBACK" if primary else "UNRESOLVED"
            if not primary:
                canonical = None
        elif len(current) > 1 and sl["status"] == "SEMANTIC_SAME":
            status = "SEMANTIC_SAME"
        elif not primary:
            # A peer cannot extend a known primary operation before or after the primary's coverage.
            attached = any(
                relations[k]["relation"] == "SAME"
                and any(row(other).camera == ep.primary for other in plan["edges"][k]["atoms"])
                for a in current
                for k in paired[a]
            )
            if attached or sl["event_id"] in with_head:
                status = "PEER_CONTEXT_ONLY"
                canonical = None
                reason = "outside certified primary interval"
            else:
                primary_links = [
                    k
                    for k in active_keys
                    if any(row(other).camera == ep.primary for other in plan["edges"][k]["atoms"])
                ]
                distinct = any(
                    relations[k]["relation"] in ("RELATED", "DIFFERENT")
                    or any(v["pair"] == k and v["result"]["event_identity"] == "DIFFERENT" for v in obs)
                    for k in primary_links
                )
                if (
                    primary_links
                    and not distinct
                    and all(relations[k]["relation"] == "PENDING" for k in primary_links)
                ):
                    status = "PEER_CONTEXT_ONLY"
                    canonical = None
                    reason = "primary correspondence pending"
        record = dict(
            event_id=sl["event_id"],
            atom=who,
            annotation_id=row(who).id if who else None,
            caption=canonical,
            status=status,
            source_atoms=current,
            primary=bool(primary),
            disputed_pairs=contested,
            observation_ids=sl["observations"],
            evidence_ids=sl["evidence_ids"],
            unresolved_fields=sorted({f for v in uncertain for f in v["result"]["unresolved_fields"]}),
            reason=reason,
            revision=edit,
        )
        key = signature(record)
        bucket = runs[sl["event_id"]]
        if bucket and bucket[-1][0] == key and bucket[-1][1]["top"][1] == w[0]:
            bucket[-1][1]["top"][1] = w[1]
        else:
            bucket.append((key, dict(**record, top=w.copy())))
    events = []
    for e in groups["events"]:
        segments = [r for _, r in runs[e["event_id"]]]
        for r in segments:
            if r["status"] == "HEAD_FALLBACK":
                members = sorted(
                    {a for k in r["disputed_pairs"] for a in plan["edges"][k]["atoms"]}
                    | {a for n in r["observation_ids"] for a in plan["edges"][byobs[n]["pair"]]["atoms"]}
                )
                fallbacks.append(
                    dict(
                        **r,
                        basis="active original primary-camera claim; disagreement unconfirmed",
                        alternatives=[
                            dict(
                                atom=a,
                                annotation_id=row(a).id,
                                camera=row(a).camera,
                                clause=atoms[a]["clause"],
                                original_caption=row(a).caption,
                                local=row(a).local,
                                source=row(a).source,
                            )
                            for a in members
                            if a != r["atom"]
                        ],
                    )
                )
            if r["status"] == "MANUAL_REVIEW":
                reviews.append(r)
        native = [
            dict(**fine["native_intervals"][i], caption=text(fine["native_intervals"][i]["atom"]))
            for i in e["native_interval_ids"]
        ]
        display = defaultdict(list)
        for r in segments:
            display[(r["caption"], r["annotation_id"], r["status"])].append(r["top"])
        events.append(
            dict(
                event_id=e["event_id"],
                sources=e["originals"],
                segments=segments,
                native=native,
                display=[
                    dict(caption=c, annotation_id=a, status=s, top_intervals=union(ws))
                    for (c, a, s), ws in display.items()
                ],
            )
        )

    # Interleave intervals across events for consumers needing one ordered clock.
    def first_anchor(e):
        primary = [s["top"][0] for s in e["segments"] if s["primary"]]
        return (
            min(primary, default=min((s["top"][0] for s in e["segments"]), default=float("inf"))),
            e["event_id"],
        )

    events.sort(key=first_anchor)
    order = sorted(
        (s["top"][0], s["top"][1], e["event_id"], i) for e in events for i, s in enumerate(e["segments"])
    )
    timeline = dict(episode=ep.id, primary_camera=ep.primary, phase=phase, events=events, chronological=order)
    return timeline, fallbacks, reviews


def observation_dispositions(ep, plan, relations, observations, timeline):
    """Local decision and episode narration have different scopes at overlapping disputes."""
    outputs = []
    all_segments = [s for e in timeline["events"] for s in e["segments"]]
    for obs in observations:
        key = obs["pair"]
        result = obs["result"]
        edge = plan["edges"][key]
        members = []
        for a in edge["atoms"]:
            row = ep.annotations[plan["atoms"][a]["parent"]]
            members.append(
                dict(
                    atom=a,
                    annotation_id=row.id,
                    camera=row.camera,
                    original_caption=row.caption,
                    local=row.local,
                    clause=row.caption if len(plan["byrow"][row.id]) == 1 else plan["atoms"][a]["clause"],
                    source=row.source,
                    valid=row.status == "complete" and bool(row.caption.strip()),
                )
            )
        primaries = [m for m in members if m["camera"] == ep.primary and m["valid"]]
        lo, hi = obs["window"]
        segments = [
            s
            for s in all_segments
            if any(m["atom"] in s["source_atoms"] for m in members)
            and max(lo, s["top"][0]) < min(hi, s["top"][1])
        ]
        cuts = sorted({lo, hi} | {t for s in segments for t in s["top"] if lo < t < hi})
        parts = []
        for left, right in zip(cuts, cuts[1:]):
            active = [s for s in segments if s["top"][0] <= left and right <= s["top"][1]]
            head = primaries[0] if primaries else None
            status = "UNRESOLVED"
            default = None
            why = result["reason"]
            if result["event_identity"] == "DIFFERENT":
                status = "INDEPENDENT_EVENTS"
            elif result["decision"] == "UNDECIDED":
                # Check for actual refutation of this particular primary atom during this interval.
                blocked = head and any(
                    head["atom"] in v["result"]["contradicted_atoms"]
                    and v["window"][0] <= left
                    and right <= v["window"][1]
                    for v in observations
                )
                if blocked or (len(primaries) > 1 and relations[key]["relation"] == "CONFLICT"):
                    status = "MANUAL_REVIEW"
                elif head:
                    status = "HEAD_FALLBACK"
                    default = head
            elif result["decision"] == "NEITHER":
                status = "MANUAL_REVIEW"
            elif head and head["atom"] in result["contradicted_atoms"]:
                safe = any((s["revision"] or {}).get("observation_id") == obs["id"] for s in active)
                status = "VIDEO_VERIFIED" if safe else "MANUAL_REVIEW"
            else:
                status = "VIDEO_VERIFIED"
            item = dict(status=status, default_head=default, reason=why)
            if parts and all(parts[-1][k] == v for k, v in item.items()):
                parts[-1]["top"][1] = right
            else:
                parts.append(dict(**item, top=[left, right]))
        outputs.append(
            dict(
                observation_id=obs["id"],
                pair=key,
                window=obs["window"],
                receipt=obs["receipt"],
                origin=obs["origin"],
                event_identity=result["event_identity"],
                decision=result["decision"],
                members=members,
                parts=parts,
                unresolved_fields=result["unresolved_fields"],
                evidence_ids=result["evidence_ids"],
            )
        )
    return outputs
