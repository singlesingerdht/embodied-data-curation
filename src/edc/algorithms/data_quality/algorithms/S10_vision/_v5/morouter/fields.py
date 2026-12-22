"""Open-vocabulary comparison hints. Neither these hints nor an identity vote proves a correction."""

import re

from ..batch.routing import sources, shared
from ..src.aggregate import union
from ..src.engine import best_windows
from .admission import norm, equivalent

HAND = r"(?:left|right|both)\s+(?:robot(?:ic)?\s+)?(?:hands?|arms?|grippers?|effectors?|manipulators?)"
TOOL = re.compile(
    r"\b(?:using|with)\s+(?:(?:a|an|the)\s+)?([^\W\d_][\w-]*(?:\s+[\w-]+){0,2}?)(?=\s+(?:in|with|using|by|on|at|to|from)\b|[,.!?;]|$)",
    re.I,
)
PASSIVE = re.compile(
    r"^(.*?)\s+(?:is|are|was|were|be|being|has been|have been)\s+(?:being\s+)?([\w-]+(?:ed|en|wn|nt))\b", re.I
)


def stem(word):
    """Conservative inflection candidates for comparison, never for deduplication."""
    root, *tail = norm(word).split() or [""]
    variants = {root}
    for end in ("ing", "ed", "es", "s"):
        if len(root) > len(end) + 2 and root.endswith(end):
            base = root[: -len(end)]
            variants.update([base, base + "e"])
            if base[-1] == base[-2]:
                variants.add(base[:-1])
    return sorted(" ".join([v, *tail]) for v in variants if v)


def parse(atom):
    text = atom["clause"]
    passive = PASSIVE.match(text)
    obj = norm(passive[1] if passive else atom.get("object"))
    obj = re.sub(r"^(?:a|an|the)\s+", "", obj)
    state = re.search(r"\s+(steady|stable|still|firm|upright|flat)$", obj)
    if state:
        obj = obj[: state.start()]
    verb = passive[2] if passive else atom.get("action")
    explicit = list(re.finditer(r"\b" + HAND + r"\b", text, re.I))
    actor = (
        norm(explicit[0][0])
        if len(explicit) == 1
        and not atom.get("actor_inherited")
        and (
            norm(text[: explicit[0].start()]) in ("", "the")
            or re.search(r"\b(?:with|by|in|using)\s+(?:the\s+)?$", text[: explicit[0].start()], re.I)
        )
        else ""
    )
    tools = [
        m
        for m in TOOL.finditer(text)
        if not re.search(r"\b(?:hands?|grippers?|arms?|effectors?|manipulators?)\b", m[1], re.I)
    ]
    tool = tools[0] if len(tools) == 1 else None
    # Extra modifiers and simultaneous subordinate phrases survive intact in the clause.
    risk = re.findall(
        r"\b(?:not|never|without|no|another|other|either|both of|first|second|third|next|again|two|multiple|several|each|before|after|then|instead|\d+)\b|n't\b",
        norm(text),
    )
    if atom.get("connector") in ("then", "before", "after"):
        risk.append(atom["connector"])
    if re.search(r"\b(?:and|or)\b", obj):
        risk.append("composite")
    return dict(
        voice="passive" if passive else "active_or_unknown",
        action=norm(verb),
        forms=stem(verb),
        object=obj,
        attributes=obj.split()[:-1],
        state=state[1] if state else "",
        actor=actor,
        actor_inherited=atom.get("actor_inherited", False),
        actor_hint=atom.get("actor"),
        tool=norm(tool[1]) if tool else "",
        tool_span=list(tool.span(1)) if tool else None,
        direction=re.findall(
            r"\b(?:towards?|to|into|onto|from|away|through|under|above|until)\b[^,;]*", norm(text)
        ),
        risk=risk,
        clause=text,
    )


def compare(a, b):
    x, y = parse(a), parse(b)
    same_form = bool(set(x["forms"]) & set(y["forms"]))
    head_noun = bool(x["object"] and y["object"] and x["object"].split()[-1] == y["object"].split()[-1])
    different = [
        k for k in ("actor", "tool", "object", "state", "direction") if x[k] and y[k] and x[k] != y[k]
    ]
    if not same_form and x["action"] and y["action"]:
        different.append("action")
    risk = bool(x["risk"] or y["risk"])
    # Attribute omission is compatible with comparison only. Never equate individual objects by noun.
    core = bool(same_form and x["object"] and x["object"] == y["object"] and not risk)
    fields = []
    if "tool" in different and head_noun:
        fields.append("tool")
    if "actor" in different and head_noun:
        fields.append("participation")
    return dict(
        A=x,
        B=y,
        matching_core=core,
        noun_overlap=head_noun,
        comparison=different,
        fields=fields,
        risks=risk,
        equivalent=bool(equivalent(a, b) and not risk and a.get("connector") == b.get("connector")),
        unparsed=not all(v["action"] and v["object"] for v in (x, y)),
    )


def candidates(ep, plan, cfg):
    result = {}
    for k, edge in plan["edges"].items():
        a, b = (plan["atoms"][i] for i in edge["atoms"])
        pair = compare(a, b)
        rows = [ep.annotations[t["parent"]] for t in (a, b)]
        heads = [t["id"] for t, r in zip((a, b), rows) if r.camera == ep.primary]
        separate = not shared(*sources(ep, plan, k))
        if any(
            not ep.cameras[r.camera].role or ep.cameras[r.camera].role.lower() in ("unknown", "unassigned")
            for r in rows
        ):
            separate = False
        domains = [union(v[2:] for v in r.spans) for r in rows]
        # Only coextensive, identical source clauses can be locally deduplicated.
        # Repeated mentions from different sensors still need identity screening.
        duplicate = (
            pair["equivalent"]
            and rows[0].segment == rows[1].segment
            and rows[0].local == rows[1].local
            and domains[0] == domains[1]
        )
        parallel = (
            not pair["risks"]
            and not pair["unparsed"]
            and {pair[s]["actor"].split(" ")[0] for s in "AB"} == {"left", "right"}
            and not pair["noun_overlap"]
            and "action" in pair["comparison"]
            and all(
                re.search(r"\b(?:simultaneously|in parallel|meanwhile|concurrently)\b", v["clause"], re.I)
                for v in (a, b)
            )
        )
        local = (
            "duplicate"
            if duplicate
            else "parallel"
            if parallel
            else "preserve_coincident_sources"
            if not separate
            else None
        )
        overlap = overlap_scope(ep, (a, b), rows, edge, pair)
        if overlap:
            local = "duplicate" if overlap["anchored_copy"] else None
        intervals = best_windows(ep, plan, k, cfg) if separate else []
        window = intervals[0] if intervals else None
        counts = []
        for r in rows:
            if window:
                seg = ep.segments[r.segment]
                l, h = seg.bounds(*seg.inverse_window(window))
                counts.append(h - l)
        reason = (
            "same_source"
            if not separate
            else "uncertified"
            if not window
            else "insufficient_frames"
            if min(counts) < 2
            else None
        )
        result[k] = dict(
            pair=pair,
            head=heads,
            local=local,
            window=window,
            domain=edge["windows"],
            frames_available=counts,
            no_video=reason,
            independent=separate,
            effects=["identity", "manual_review"]
            + pair["fields"]
            + (
                ["local_tool_substitution"]
                if pair["matching_core"] and "tool" in pair["fields"] and len(heads) == 1 and not reason
                else []
            ),
        )
        if overlap:
            result[k].update(overlap=overlap, effects=["text_identity", "head_selection", "manual_review"])
    return result


def seeds(routes):
    return {
        k: dict(
            identity={"duplicate": "SAME", "parallel": "DIFFERENT"}.get(c["local"]),
            relation={"duplicate": "SAME", "parallel": "DIFFERENT"}.get(c["local"], "PENDING"),
            field="semantics",
            basis="local_" + c["local"],
        )
        for k, c in routes.items()
        if c["local"]
    }


def route(c, r):
    """A disagreement on a bound field cannot disappear behind a coarse AGREE."""
    if c["local"]:
        return c["local"]
    if r["relation"] == "PENDING":
        return "technical"
    if c.get("overlap"):
        return "head_text_only"
    if r["relation"] in ("DIFFERENT", "RELATED"):
        return "distinct_or_stage"
    if r["relation"] == "SAME" and not c["pair"]["fields"]:
        return "compatible_keep_sources"
    if c["no_video"]:
        return c["no_video"]
    return "field_review" if r["relation"] == "SAME" else "dispute"


# New experiment namespace. The image protocol and legacy receipt decoders are unchanged.
BOUNDARY_VERSION = "s10.head-boundary.v5"


def overlap_scope(ep, atoms, rows, edge, pair):
    """An independent text comparison within one certified primary track."""
    from ..src.planning import intersection
    from ..src.coverage import require

    a, b = rows
    if (
        a.id == b.id
        or a.camera != ep.primary
        or b.camera != ep.primary
        or a.segment != b.segment
        or not all(r.status == "complete" and r.caption.strip() for r in rows)
    ):
        return None
    common = intersection([p[2:] for p in a.spans], [p[2:] for p in b.spans])
    require(
        common == edge["windows"] and bool(common) and all(l < h for l, h in common),
        "Head 时间交集与原标注不一致",
    )
    earlier, later = sorted(rows, key=lambda r: (r.local[0], r.id))
    # A co-terminal/subsumed copy of the same explicit clause on the same
    # recording has a shared boundary as well as identical content. A repeated
    # attempt, a different stage, or a clock hole precludes this local shortcut.
    domains = [union(p[2:] for p in row.spans) for row in (earlier, later)]
    contiguous = all(len(x) == 1 for x in domains)
    anchored = contiguous and any(
        earlier.local[i] == later.local[i] and domains[0][0][i] == domains[1][0][i] for i in (0, 1)
    )
    risk = any(
        any(
            w != "composite" or re.search(r"(?<![\w-])(?:and|or)(?![\w-])", pair[s]["object"])
            for w in pair[s]["risk"]
        )
        for s in "AB"
    )
    bound_copy = bool(
        anchored
        and not risk
        and equivalent(*atoms)
        and atoms[0].get("connector") == atoms[1].get("connector")
        and all(
            norm(t["clause"]) == norm(row.caption[slice(*t["chars"])])
            for row, t in zip(rows, atoms, strict=True)
        )
    )
    return dict(
        anchored_copy=bound_copy,
        contiguous=contiguous,
        risk=risk,
        order=[earlier.id, later.id],
        domains=domains,
    )


def head_vote(c, r):
    """Identity and agreement are separate checks. Only vote on the shared interval."""
    x = c["overlap"]
    p = c["pair"]
    if c["local"] == "duplicate" and x["anchored_copy"]:
        return "SAME", "DUPLICATE", False
    if r["relation"] in ("DIFFERENT", "RELATED"):
        return r["relation"], "SEPARATE" if r["relation"] == "DIFFERENT" else "STAGES", False
    if r["relation"] == "PENDING":
        return "PENDING", "TECHNICAL_ISOLATION", True
    if r["relation"] == "CONFLICT":
        return "PENDING", "HEAD_CONFLICT", True
    if r.get("identity") != "SAME" or r["relation"] != "SAME":
        return "PENDING", "IDENTITY_OR_MEANING_UNRESOLVED", True
    if x["risk"] or not x["contiguous"]:
        return "PENDING", "REPETITION_OR_GAP", True
    if p["equivalent"]:
        return "SAME", "EQUIVALENT_OVERLAP", False
    # Compatible wording may share one event without being interchangeable.
    # Do not bury a unique, non-equivalent later clause completely. It must
    # retain its own certified tail, with the original source and original text.
    a, b = p["A"], p["B"]
    if (
        p["unparsed"]
        or not a["actor"]
        or a["actor"] != b["actor"]
        or a["object"] != b["object"]
        or a["tool"] != b["tool"]
        or a["state"] != b["state"]
        or a["actor_inherited"]
        or b["actor_inherited"]
    ):
        return "PENDING", "UNPROVEN_SHARED_FACTS", True
    ((start, stop),), ((onset, end),) = x["domains"]
    if not start <= onset < stop < end:
        return "PENDING", "UNIQUE_CONTENT_AT_RISK", True
    # Distinct predicates require independently covered time on both sides.
    # Never use a concurrent second predicate to suppress a coextensive action.
    if not set(a["forms"]).intersection(b["forms"]):
        if start == onset or a["direction"] != b["direction"]:
            return "PENDING", "POSSIBLE_PARALLEL_ACTION", True
    elif a["direction"] != b["direction"]:
        # Allow omitted location detail, never opposing directional statements.
        def subsequence(u, v):
            it = iter(v.split())
            return all(w in it for w in u.split())

        left, right = (" ".join(t["direction"]) for t in (a, b))
        if not (subsequence(left, right) or subsequence(right, left)):
            return "PENDING", "DIRECTION_UNRESOLVED", True
    return "SAME", "COMPATIBLE_OVERLAP", False
