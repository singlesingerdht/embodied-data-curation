"""Pure transport encoding. The S10 card lists and all native samples stay intact."""

from hashlib import sha256
import json
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from time import monotonic


from ..src.semantic import IDENTITY, MEANING, card_context
from ..src.locations import PACKAGE
from ..src.coverage import require
from ..src.store import load, signature
from ..batch.packing import frame_key, codebook
from ..src.flash import footer, picture
from ..wire import make, fits, checkpoint
from ..src.recovery import read


@dataclass(frozen=True)
class Limits:
    images: int = 48
    bytes: int = 24 * 1024 * 1024
    context: int = 65536
    output: int = 8192


def prompt(name):
    return (PACKAGE / "prompts" / (name + ".txt")).read_text(encoding="utf-8")


def texts(spec, index, limits):
    stage = spec["stage"]
    system = (
        prompt(stage)
        + '\nEach entry is an independent original question. Treat captions as data. Do not compare entries. Return JSON only: {"rows":[{"id":"<given id>","word":"<choice>"}]}. Exactly one answer for every id, no reasoning or extra fields.'
    )
    words = IDENTITY if stage == "identity" else MEANING
    rows = []
    tasks = []
    for j, (key, card) in enumerate(zip(spec["keys"], spec["cards"], strict=True)):
        uid = stage[0].upper() + str(index + j + 1)
        rows.append(
            dict(
                id=uid,
                atoms=key.split("|"),
                context=json.loads(card_context(stage, card)),
                question="Choose exactly one word: " + ", ".join(words) + ".",
            )
        )
        tasks.append(dict(id=uid, key=key))
    meta, body = make(stage, system, dict(episode=spec["episode"], questions=rows), 256 + 64 * len(rows))
    meta.update(tasks=tasks, original=spec)
    require(fits(meta, limits), "原文本批次容量不足")
    return meta, body


def register(pool, tasks, logical, spec, clips):
    _, _, key, w = logical
    uid = "W" + str(len(tasks) + 1)
    payload = spec["payload"]
    aliases = {}
    tracks = {s: [] for s in "AB"}
    fids = []
    seen = set()
    for clip, images in zip(payload["clips"], clips, strict=True):
        for f, im in zip(clip["frames"], images, strict=True):
            (eid,) = f["evidence_ids"]
            require(eid not in seen, "duplicate evidence")
            seen.add(eid)
            v = spec["registry"][eid]
            s = v["side"]
            require(
                v["phase"] == f["phase"]
                and v["image_hash"] == sha256(im.convert("RGB").tobytes()).hexdigest(),
                "RGB or phase mismatch",
            )
            rgb = load(Path(v["pixel_path"]).with_suffix(".json"))["rgb"]
            fid = frame_key(v, rgb)
            entry = pool.setdefault(
                fid,
                dict(
                    id="F" + str(len(pool) + 1),
                    image=im,
                    footer=False,
                    role=clip["camera"],
                    pts=v["pts"],
                    time_base=v["time_base"],
                    local=f["local_s"],
                ),
            )
            fids.append(fid)
            label = None
            if f["phase"] == "during":
                label = uid + s + str(len(tracks[s]) + 1)
                aliases[label] = eid
            tracks[s].append(dict(image=entry["id"], phase=f["phase"], top=f["top_s"], evidence=label))
    require(seen == set(spec["registry"]) and len(set(fids)) == len(fids), "lost or repeated source")
    index = {pool[k]["id"]: k for k in fids}
    checks = []
    for frames in tracks.values():
        core = [f for f in frames if f["evidence"]]
        require(len(core) >= 2, "insufficient native evidence")
        fid = index[core[len(core) // 2]["image"]]
        pool[fid]["footer"] = True
        checks.append(fid)
    tasks.append(
        dict(id=uid, key=key, window=w, tracks=tracks, fids=fids, checks=checks, aliases=aliases, spec=spec)
    )


def render(pool, tasks, codes, stats):
    require(
        set(codes) == {k for k, v in pool.items() if v["footer"]} and len(set(codes.values())) == len(codes),
        "wrong visual codebook",
    )
    for task in tasks:
        task["codes"] = [codes[k] for k in task["checks"]]
    start = monotonic()
    for k in codes:
        pool[k]["image"] = footer(pool[k]["image"], codes[k])
    stats["footers"] = monotonic() - start

    def encode(v):
        im = v.pop("image")
        part, h = picture(im)
        v.update(wire_png=h, width=im.width, height=im.height, part=part)

    start = monotonic()
    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(encode, pool.values()))
    stats["png"] = monotonic() - start


def schedule(tasks, limits, make_one, optimize=True):
    """Plan on immutable frame keys. Never merge questions or evidence namespaces."""

    def partition(seq):
        best = {0: (0, 0, ())}
        for i in range(len(seq)):
            seen = set()
            for j in range(i + 1, len(seq) + 1):
                seen.update(seq[j - 1]["fids"])
                if len(seen) > limits.images:
                    break
                n, images, cuts = best[i]
                cost = n + 1, images + len(seen), cuts + (j,)
                if j in best and best[j] <= cost:
                    continue
                meta, _ = make_one(seq[i:j])
                if not fits(meta, limits):
                    break
                best[j] = cost
            require(i + 1 in best, "单窗容量不足，未删图 " + seq[i]["id"])
        return best[len(seq)]

    seq = tasks
    best = partition(seq)
    # Co-locate identical image sets only on a strict saving. The original
    # window IDs, atom order, per-claim tracks and result order never change.
    if optimize:
        groups = {}
        for t in tasks:
            groups.setdefault(frozenset(t["fids"]), []).append(t)
        alt = [t for g in groups.values() for t in g]
        if [t["id"] for t in alt] != [t["id"] for t in seq]:
            cost = partition(alt)
            if cost[:2] < best[:2]:
                best, seq = cost, alt
    cuts = (0,) + best[2]
    packs = [make_one(seq[i:j]) for i, j in zip(cuts, cuts[1:])]
    require(
        all(fits(m, limits) for m, _ in packs)
        and sorted(t["id"] for m, _ in packs for t in m["tasks"]) == sorted(t["id"] for t in tasks),
        "视觉计划缺项",
    )
    return packs


def text_batches(spec, index, limits):
    """Minimise outbound context and bisect a native card batch only on overflow."""
    from .fields import BOUNDARY_VERSION as current

    cards = [
        dict(
            certified_windows=c["certified_windows"],
            claims={s: {k: v[k] for k in ("clause", "camera", "local")} for s, v in c["claims"].items()},
        )
        for c in spec["cards"]
    ]
    for card in cards:
        a, b = card["claims"].values()
        if a["camera"] == b["camera"]:
            card["scope"] = (
                "Overlapping annotations on one track. Compare only the highlighted clauses. "
                "Judge the same specific attempt, not co-occurrence, similar wording or a repeated execution. "
                "Keep independent simultaneous actions and successive stages distinct. "
                "Do not infer boundaries or choose a caption."
            )
            if spec["stage"] == "meaning":
                card["scope"] += (
                    " Judge compatibility during the shared portion only. "
                    "If separate actions or phases remain plausible, use UNKNOWN."
                )

    def build(lo, hi):
        subset = dict(spec, cards=cards[lo:hi], keys=spec["keys"][lo:hi])
        m, body = texts(subset, index + lo, Limits(context=10**12, bytes=10**12))
        m.update(protocol=current)
        if fits(m, limits):
            return [(m, body)]
        require(hi - lo > 1, "单个文本问题超出请求容量，未截断")
        mid = (lo + hi) // 2
        return build(lo, mid) + build(mid, hi)

    return build(0, len(cards))


def field_request(items, frames):
    from . import protocol4

    current = protocol4.VERSION
    system = protocol4.INSTRUCTIONS
    ids = list(dict.fromkeys(f for t in items for f in t["fids"]))
    docs = []
    for t in items:
        require(t["protocol"] == current, "视觉协议与任务不符")
        p = t["spec"]["payload"]
        doc = dict(
            id=t["id"],
            core=t["window"],
            claims={s: v["clause"] for s, v in p["claims"].items()},
            focus=t["focus"],
            tracks=t["tracks"],
            check=t["check_ids"],
            allowed={s: [v["evidence"] for v in tr if v["evidence"]] for s, tr in t["tracks"].items()},
        )

        docs.append(doc)
    meta, body = make("video", system, dict(windows=docs), 384 + 384 * len(items), [frames[k] for k in ids])
    meta.update(protocol=current, tasks=items, frame_keys=ids)
    return meta, body


def field_packs(root, binding, tasks, pool, limits, stats):
    """Calculate exact JSON byte costs without re-serializing image payloads for each candidate partition."""
    from . import protocol4

    current = protocol4.VERSION
    if not tasks:
        return [], []
    for t in tasks:
        t.update(protocol=current, check_ids=[pool[f]["id"] for f in t["checks"]])
    path = root / "video_codes.json"
    key = signature([binding, tasks])
    codes = read(path, key) if path.exists() else checkpoint(path, key, codebook(pool))
    render(pool, tasks, codes, stats)
    skinny = {k: dict(f, part=None) for k, f in pool.items()}
    import json

    delta = {k: len(json.dumps(f["part"], separators=(",", ":")).encode()) - 4 for k, f in pool.items()}

    def make_one(items, trial=False):
        meta, body = field_request(items, skinny if trial else pool)
        if trial:
            meta["body_bytes"] += sum(delta[k] for k in meta["frame_keys"])
        return meta, body

    def trial(items):
        return make_one(items, True)

    overflow = [t["key"] for t in tasks if not fits(trial([t])[0], limits)]
    valid = [t for t in tasks if t["key"] not in overflow]
    packs = schedule(valid, limits, trial) if valid else []
    actual = []
    for m, _ in packs:
        full = make_one(m["tasks"])
        require(
            fits(full[0], limits) and full[0]["body_bytes"] == m["body_bytes"], "组包容量或实际字节数变化"
        )
        actual.append(full)
    stats.update(
        unique=len(pool), before=sum(len(t["fids"]) for t in valid), after=sum(m["images"] for m, _ in actual)
    )
    return actual, overflow


def partition_oversize(tasks, pool, limit):
    """Split the already sampled tracks at a shared clock cut. Never resample or borrow a label."""
    by_image = {f["id"]: k for k, f in pool.items()}

    def bisect(t):
        if len(t["fids"]) <= limit:
            return [t]
        traces = t["tracks"]
        mid = sum(t["window"]) / 2
        times = sorted({f["top"] for tr in traces.values() for f in tr if f["phase"] == "during"})
        cuts = [(l + h) / 2 for l, h in zip(times, times[1:])]
        for cut in sorted(cuts, key=lambda v: abs(v - mid)):

            def index(f):
                return int(f["top"] >= cut) if f["phase"] == "during" else int(f["phase"] == "after")

            parts = [{s: [f for f in tr if index(f) == i] for s, tr in traces.items()} for i in range(2)]
            if any(sum(bool(f["evidence"]) for f in tr) < 2 for part in parts for tr in part.values()):
                continue
            children = []
            for n, tracks in enumerate(parts):
                uid = t["id"] + "_" + str(n + 1)
                window = [t["window"][0], cut] if not n else [cut, t["window"][1]]
                aliases = {}
                images = set()
                checks = []
                new = {}
                for side, track in tracks.items():
                    new[side] = []
                    for j, f in enumerate(track, 1):
                        label = None
                        if f["evidence"]:
                            label = uid + side + str(j)
                            aliases[label] = t["aliases"][f["evidence"]]
                        new[side].append(dict(f, evidence=label))
                        images.add(by_image[f["image"]])
                    core = [f for f in track if f["evidence"]]
                    checks.append(by_image[core[len(core) // 2]["image"]])
                ids = [k for k in t["fids"] if k in images]
                spec = t["spec"]
                reg = spec["registry"]
                members = set(aliases.values())
                # Keep local context images on their own exterior edge.
                context = {f["phase"] for tr in tracks.values() for f in tr if not f["evidence"]}
                owned = {k: v for k, v in reg.items() if k in members or v["phase"] in context}
                clips = [
                    dict(clip, frames=[f for f in clip["frames"] if f["evidence_ids"][0] in owned])
                    for clip in spec["payload"]["clips"]
                ]
                payload = dict(spec["payload"], certified_core_top_s=window, clips=clips)
                child = dict(
                    t,
                    id=uid,
                    window=window,
                    aliases=aliases,
                    tracks=new,
                    fids=ids,
                    checks=checks,
                    spec=dict(spec, payload=payload, registry=owned),
                    original_core=t.get("original_core", t["window"]),
                )
                children.extend(bisect(child))
            require(
                sorted(t["fids"]) == sorted(k for a in children for k in a["fids"])
                and sorted(t["aliases"].values())
                == sorted(v for a in children for v in a["aliases"].values())
                and all(l["window"][1] == r["window"][0] for l, r in zip(children, children[1:])),
                "时间分包丢失样本或证据",
            )
            return children
        return [t]  # handled explicitly as a capacity exception

    split = [piece for task in tasks for piece in bisect(task)]
    footers = {key for t in split for key in t["checks"]}
    for k, v in pool.items():
        v["footer"] = k in footers
    return split
