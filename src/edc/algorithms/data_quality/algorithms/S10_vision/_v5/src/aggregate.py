"""Complete-link identity plus separate fine evidence and readable event catalogues."""

from collections import defaultdict
from itertools import combinations
from ..src.cluster import cliques
from ..src.planning import intersection, pair_id
from .store import signature


def union(windows):
    out = []
    for lo, hi in sorted(windows):
        if out and lo <= out[-1][1]:
            out[-1][1] = max(hi, out[-1][1])
        else:
            out.append([lo, hi])
    return out


def active(windows, t):
    return any(lo <= t < hi for lo, hi in windows)


def assemble(ep, plan, relations, observations, phase):
    oks = {}
    by_pair = defaultdict(list)
    for obs in observations:
        by_pair[obs["pair"]].append(obs)
    for k, edge in plan["edges"].items():
        relation = relations[k]["relation"]
        videos = by_pair[k]
        if relation in ("DIFFERENT", "RELATED") or any(
            v["result"]["event_identity"] == "DIFFERENT" for v in videos
        ):
            continue
        if relation == "SAME":
            oks[k] = edge["windows"]
        elif any(
            v["result"]["event_identity"] == "SAME" and v["result"]["decision"] != "UNDECIDED" for v in videos
        ):
            oks[k] = [
                v["window"]
                for v in videos
                if v["result"]["event_identity"] == "SAME" and v["result"]["decision"] != "UNDECIDED"
            ]
    groups = []
    for clique in cliques(plan["atoms"], {tuple(plan["edges"][k]["atoms"]) for k in oks}):
        partitions = []
        for a in sorted(clique):
            for members, domain in partitions:
                common = domain
                for b in members:
                    common = intersection(common, sorted(oks[pair_id(a, b)]))
                if common:
                    members.append(a)
                    domain[:] = common
                    break
            else:
                partitions.append(([a], [[-float("inf"), float("inf")]]))
        groups.extend(g for g, _ in partitions)
    fine = []
    native = []
    events = []
    owner = {}
    incident = defaultdict(set)
    for k, v in plan["edges"].items():
        for a in v["atoms"]:
            incident[a].add(k)
    for members in groups:
        event = "event-" + signature([ep.id, members])[:18]
        owner.update({a: event for a in members})
        sources = {a: ep.annotations[plan["atoms"][a]["parent"]] for a in members}
        adjacent = sorted(set.union(*(incident[a] for a in members)))
        boundaries = {n for r in sources.values() for span in r.spans for n in span[2:]}
        for k in adjacent:
            boundaries.update(n for span in plan["edges"][k]["windows"] for n in span)
            boundaries.update(n for v in by_pair[k] for n in v["window"])
        slices = []
        segment_status = defaultdict(list)
        native_ids = []
        for a, r in sources.items():
            start = r.local[0]
            for lo, hi, *_ in r.spans + [[r.local[1], r.local[1]]]:
                if lo > start:
                    native_ids.append(len(native))
                    native.append(
                        dict(
                            event_id=event,
                            atom=a,
                            annotation_id=r.id,
                            camera=r.camera,
                            local=[start, lo],
                            top=None,
                            status="SOURCE_ONLY",
                        )
                    )
                start = hi
        cuts = sorted(boundaries)
        for lo, hi in zip(cuts, cuts[1:]):
            t = (lo + hi) / 2
            current = [a for a, r in sources.items() if any(x <= t < y for _, __, x, y in r.spans)]
            if not current:
                continue
            supported = set()
            rejected = set()
            disputed = set()
            conflicting_head = False
            refs = set()
            review = []
            unknown = set()
            links = []
            for k in adjacent:
                edge = plan["edges"][k]
                touched = set(edge["atoms"]) & set(current)
                if not touched or not active(edge["windows"], t):
                    continue
                rel = relations[k]["relation"]
                obs = [v for v in by_pair[k] if active([v["window"]], t)]
                if rel in ("RELATED", "DIFFERENT"):
                    links.append(k)
                    continue
                for v in obs:
                    res = v["result"]
                    refs.update(res["evidence_ids"])
                    review.append(v["id"])
                    if res["event_identity"] == "SAME":
                        supported.update(touched.intersection(res["supported_atoms"]))
                        rejected.update(touched.intersection(res["contradicted_atoms"]))
                    if (
                        res["event_identity"] == "UNCLEAR"
                        or res["decision"] == "UNDECIDED"
                        and res["event_identity"] != "DIFFERENT"
                    ):
                        unknown.update(touched)
                inconclusive = not obs or any(v["result"]["event_identity"] != "DIFFERENT" for v in obs)
                if rel in ("CONFLICT", "UNRESOLVED") and inconclusive:
                    disputed.update(touched)
                if (rel == "CONFLICT" or rejected.intersection(touched)) and all(
                    ep.annotations[plan["atoms"][a]["parent"]].camera == ep.primary for a in edge["atoms"]
                ):
                    conflicting_head = True
            valid = {
                a for a in current if sources[a].status == "complete" and plan["atoms"][a]["clause"].strip()
            }
            head = sorted(a for a in valid if sources[a].camera == ep.primary)
            selected = []
            common_same = len(current) > 1 and all(
                relations[pair_id(a, b)]["relation"] == "SAME" for a, b in combinations(current, 2)
            )
            if supported & rejected:
                status = "UNRESOLVED"
            elif supported:
                status = "VIDEO_VERIFIED"
                selected = sorted(supported)
            elif rejected or not valid:
                status = "UNRESOLVED"
            elif disputed or unknown:
                if head and not conflicting_head:
                    status = "HEAD_FALLBACK"
                    selected = head[:1]
                else:
                    status = "UNRESOLVED"
            elif common_same:
                status = "SEMANTIC_SAME"
                selected = sorted(valid)
            else:
                status = "SOURCE_ONLY"
                selected = sorted(valid)
            claims = {
                a: (
                    "CONTRADICTED"
                    if a in rejected and a not in supported
                    else "SUPPORTED"
                    if a in supported and a not in rejected
                    else "UNRESOLVED"
                    if a in disputed | unknown | rejected
                    else "SOURCE_ONLY"
                )
                for a in current
            }
            item = dict(
                event_id=event,
                top=[lo, hi],
                atoms=current,
                status=status,
                selected_atoms=selected,
                claims=claims,
                evidence_ids=sorted(refs),
                observations=sorted(set(review)),
                related_or_different=links,
            )
            slices.append(len(fine))
            fine.append(item)
            segment_status[status].append([lo, hi])
        display = defaultdict(list)
        for i in slices:
            value = fine[i]
            for a in value["selected_atoms"]:
                display[(a, value["status"])].append(value["top"])
        events.append(
            dict(
                event_id=event,
                display=[
                    dict(
                        atom=a,
                        annotation_id=sources[a].id,
                        text=plan["atoms"][a]["clause"],
                        status=s,
                        top_intervals=union(ws),
                    )
                    for (a, s), ws in display.items()
                ],
                top_intervals=union(fine[i]["top"] for i in slices),
                statuses={s: union(ws) for s, ws in segment_status.items()},
                fine_interval_ids=slices,
                native_interval_ids=native_ids,
                originals=[
                    dict(
                        atom=a,
                        annotation_id=r.id,
                        local=r.local,
                        camera=r.camera,
                        source=r.source,
                        original_caption=r.caption,
                        clause=plan["atoms"][a]["clause"],
                    )
                    for a, r in sources.items()
                ],
            )
        )
    for k, r in relations.items():
        if (
            r["relation"] in ("RELATED", "DIFFERENT")
            and len({owner[a] for a in plan["edges"][k]["atoms"]}) != 2
        ):
            raise ValueError("distinct events merged")
    if set(owner) != set(plan["atoms"]):
        raise ValueError("missing source atoms")
    for e in events:
        for src in e["originals"]:
            a = src["atom"]
            r = ep.annotations[src["annotation_id"]]
            covered = union(fine[i]["top"] for i in e["fine_interval_ids"] if a in fine[i]["atoms"])
            if covered != union(s[2:] for s in r.spans):
                raise ValueError("clock coverage mismatch")
    events.sort(
        key=lambda e: (
            not bool(e["top_intervals"]),
            e["top_intervals"][0][0] if e["top_intervals"] else 0,
            e["event_id"],
        )
    )
    return (
        dict(
            episode=ep.id,
            phase=phase,
            intervals=fine,
            native_intervals=native,
            chronological=sorted(range(len(fine)), key=lambda i: (fine[i]["top"], fine[i]["event_id"])),
        ),
        dict(episode=ep.id, phase=phase, primary_camera=ep.primary, events=events),
    )


def readable(human):
    def safe(t):
        return str(t).replace("|", "\\|").replace("\n", " ")

    lines = [
        "# " + safe(human["episode"]),
        "",
        "批次阶段 "
        + human["phase"]
        + "。每行对应一个独立事件。仅列首个认证区间，其余区间与每条证据可按事件 ID 在 JSON 中查阅。",
        "",
        "| 事件 | 首个认证顶部区间（秒） | 状态 | Head 临时回退来源 | 来源与原句子句 |",
        "|---|---|---|---|---|",
    ]
    for e in human["events"]:
        windows = e["top_intervals"]
        time = f"{windows[0][0]:.3f}–{windows[0][1]:.3f}（共 {len(windows)} 段）" if windows else "仅原生时钟"
        desc = " / ".join(safe(o["annotation_id"]) + " · " + safe(o["clause"]) for o in e["originals"])
        status = ", ".join(e["statuses"]) or "SOURCE_ONLY"
        head = (
            ", ".join(
                sorted({safe(v["annotation_id"]) for v in e["display"] if v["status"] == "HEAD_FALLBACK"})
            )
            or "—"
        )
        lines.append("| " + " | ".join([e["event_id"], time, status, head, desc]) + " |")
    return "\n".join(lines) + "\n"
