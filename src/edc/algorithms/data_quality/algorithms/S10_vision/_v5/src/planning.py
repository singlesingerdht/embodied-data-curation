"""Enumerate all admissible pairs, then pack small model requests without dropping edges."""

from collections import defaultdict
from itertools import combinations
from .atoms import extract
from .store import signature


def intersection(left, right):
    i = j = 0
    out = []
    while i < len(left) and j < len(right):
        a, b = left[i]
        c, d = right[j]
        if max(a, c) < min(b, d):
            out.append([max(a, c), min(b, d)])
        if b <= d:
            i += 1
        else:
            j += 1
    return out


def make_plan(ep, limit):
    atoms = {}
    byrow = {}
    tracks = defaultdict(list)
    spans = []
    for r in ep.annotations.values():
        parts = extract(r)
        atoms.update((a["id"], a) for a in parts)
        byrow[r.id] = [a["id"] for a in parts]
        tracks[r.segment].append(r)
        if r.status == "complete" and r.caption.strip():
            spans.extend((x[2], x[3], r.id) for x in r.spans)
    context = {}
    for track in tracks.values():
        track.sort(key=lambda r: (r.local, r.id))
        for i, r in enumerate(track):
            context[r.id] = [other.id for other in track[max(0, i - 1) : i] + track[i + 1 : i + 2]]
    active = []
    windows = defaultdict(list)
    for start, end, rid in sorted(spans):
        active = [(t, other) for t, other in active if t > start]
        for t, other in active:
            a, b = ep.annotations[rid], ep.annotations[other]
            if rid == other or (a.camera == b.camera and a.camera != ep.primary):
                continue
            windows[tuple(sorted((rid, other)))].append([start, min(t, end)])
        active.append((end, rid))
    edges = {}
    for (a, b), ws in windows.items():
        for x in byrow[a]:
            for y in byrow[b]:
                ids = sorted((x, y))
                k = pair_id(*ids)
                edges[k] = dict(atoms=ids, windows=sorted(ws))
    # Sort by time to keep context local. Each scheduled pair has exactly one owner.
    remaining = dict(sorted(edges.items(), key=lambda it: (it[1]["windows"][0], it[0])))
    incident = defaultdict(set)
    for k, e in edges.items():
        for a in e["atoms"]:
            incident[a].add(k)
    groups = []
    while remaining:
        first = next(iter(remaining))
        members = set(remaining[first]["atoms"])
        while len(members) < limit:
            nearby = set.union(*(incident[a] for a in members)) & remaining.keys()
            scores = defaultdict(int)
            for k in sorted(nearby):
                for a in remaining[k]["atoms"]:
                    if a not in members:
                        scores[a] += 1
            if not scores:
                break
            members.add(min(scores, key=lambda a: (-scores[a], a)))
        ordered = sorted(members)
        inside = [pair_id(x, y) for x, y in combinations(ordered, 2) if pair_id(x, y) in remaining]
        for k in inside:
            del remaining[k]
        groups.append(dict(id="t-" + signature([ep.id, inside])[:18], members=ordered, pairs=inside))
    return dict(
        episode=ep.id,
        primary=ep.primary,
        atoms=atoms,
        byrow=byrow,
        context=context,
        edges=edges,
        groups=groups,
    )


def pair_id(a, b):
    return "|".join(sorted((a, b)))


def card(ep, plan, aid):
    atom = plan["atoms"][aid]
    r = ep.annotations[atom["parent"]]
    return dict(
        atom=aid,
        annotation_id=r.id,
        camera=r.camera,
        segment=r.segment,
        original_caption=r.caption,
        clause=atom["clause"],
        actor=atom["actor"],
        action=atom["action"],
        object=atom["object"],
        parser=atom["parsing"],
        connector=atom["connector"],
        local=r.local,
        top_intervals=[[v[2], v[3]] for v in r.spans],
        sync=r.sync,
        neighbors=[
            dict(id=j, caption=ep.annotations[j].caption, local=ep.annotations[j].local)
            for j in plan["context"][r.id]
        ],
    )


def text_request(ep, plan, g):
    letters = {a: chr(65 + i) for i, a in enumerate(g["members"])}
    cards = {letters[a]: card(ep, plan, a) for a in g["members"]}
    queries = {"".join(letters[a] for a in plan["edges"][k]["atoms"]): k for k in g["pairs"]}
    shared = {alias: plan["edges"][k]["windows"] for alias, k in queries.items()}
    return dict(episode=ep.id, members=cards, certified_common_windows=shared), queries
