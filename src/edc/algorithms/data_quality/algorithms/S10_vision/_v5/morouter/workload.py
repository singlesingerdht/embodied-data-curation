"""Native text scheduling, sampling, and projection for a registered episode."""

from collections import Counter, defaultdict
from time import monotonic

from ..src import screening
from ..src.coverage import require
from ..src.semantic import model_cards
from ..src.locations import workdir
from ..src.visual import Pixels
from ..wire import checkpoint
from .backend import Backend, Collect
from .fields import candidates, route, seeds
from .packing import partition_oversize, field_packs, text_batches, prompt
from .projection import project


class ScopedPixels(Pixels):
    def store(self, *args):
        if self.readonly:
            raise ValueError("复验缺失原帧")
        return super().store(*args)

    def paths(self, s, i):
        base = self.folder / s.sha256 / ("rgb-lanczos-" + str(self.edge)) / str(s.pts[i])
        return base.with_suffix(".png"), base.with_suffix(".json")


def describe(packs):
    return [
        dict(
            tasks=[t["key"] for t in m["tasks"]],
            images=m["images"],
            body_bytes=len(b),
            windows=[
                dict(id=t["id"], key=t["key"], core=t["window"], instances=len(t["fids"]))
                for t in m["tasks"]
                if "window" in t
            ],
            input_allowance=m["estimated_input"],
            output_limit=m["params"]["max_tokens"],
            sha256=m["body_sha256"],
        )
        for m, b in packs
    ]


def text_plan(ep, plan, keys, cap, limits, stage):
    out = []
    for i in range(0, len(keys), cap):
        subset = keys[i : i + cap]
        spec = dict(stage=stage, episode=ep.id, keys=subset, cards=[model_cards(ep, plan, k) for k in subset])
        out.extend(text_batches(spec, i, limits))
    return out


def sampling(backend, routes, jobs, stats):
    """Use the exact frozen verify path up to the deferred dispatch hook."""
    ep, plan, cfg, q = backend.ep, backend.source, backend.cfg, backend.q
    t = monotonic()
    original = q.prior if q.prior and (q.prior.root / "video_codes.json").is_file() else None
    media = original or q
    backend.media_binding = media.binding
    px = ScopedPixels(cfg["image_edge"], workdir.get() / "cache" / media.binding)
    px.readonly = media.readonly
    backend.plan(ep.id, "video", len(jobs))
    q.plan(ep.id, "prepare", len(jobs))
    blocked = {}
    for k in jobs:
        c = routes[k]
        require(not c["no_video"] and c["window"], "不可核验的核心区间")
        try:
            o = screening.verify(
                ep, plan, k, c["window"], px, cfg, dict(field="semantics"), q.root, media.binding, backend
            )
            require(o["origin"] == "media", "意外推理")
            blocked[k] = "insufficient_frames"
        except Collect:
            task = backend.tasks[-1]
            require(task["key"] == k, "窗口顺序错误")
            task["focus"] = c["pair"]["fields"]
        q.finished += 1
    stats["sampling_s"] = monotonic() - t
    stats.update(px.stats())
    t = monotonic()
    before = len(backend.tasks)
    backend.tasks = partition_oversize(backend.tasks, backend.pool, q.budget.images)
    stats["subdivisions"] = len(backend.tasks) - before
    packs, overflow = field_packs(media.root, media.binding, backend.tasks, backend.pool, q.budget, stats)
    stats["pack_video_s"] = monotonic() - t
    blocked.update({k: "capacity_review" for k in overflow})
    require(set(jobs) == {t["key"] for m, b in packs for t in m["tasks"]} | set(blocked), "丢失争议")
    return packs, blocked


def scenario(ep, plan, routes):
    """Offline sensitivity scenario only. One earliest eligible dispute per independent camera pair."""
    by_view = {}
    for k, c in sorted(routes.items(), key=lambda kv: (kv[1]["domain"][0], kv[0])):
        if c["no_video"] or c["local"]:
            continue
        views = tuple(
            sorted(ep.annotations[plan["atoms"][a]["parent"]].camera for a in plan["edges"][k]["atoms"])
        )
        by_view.setdefault(views, k)
    return list(by_view.values())


def run_episode(inputs, q, offline=False, *, on_verified=None):
    prep, f, ep, plan, _ = inputs
    stats = defaultdict(float)
    t = monotonic()
    cfg = dict(f["config"], visual_question=prompt("video_question"))
    # This projection runs before any vote or candidate disposition is supplied.
    raw = project(inputs)
    routes = candidates(ep, plan, cfg)
    backend = Backend(q, ep, plan, cfg)
    backend.modern = True
    backend.pending = seeds(routes)
    keys = [k for k in routes if k not in backend.pending]
    cap = cfg["text_batch_size"]
    stats["prepare_s"] = monotonic() - t
    t = monotonic()
    original = text_plan(ep, plan, list(routes), cap, q.budget, "identity")
    plan_meta = dict(reference=describe(original))
    technical = {}
    if offline:
        for stage in ("identity", "meaning"):
            plan_meta[stage] = describe(text_plan(ep, plan, keys, cap, q.budget, stage))
        stats["pack_text_s"] = monotonic() - t
        jobs = scenario(ep, plan, routes)
        rel = None
    else:
        rel = backend.classify()
        stats["pack_text_s"] = max(0.0, monotonic() - t - q.wait_s - q.request_s)
        jobs = [k for k, c in routes.items() if route(c, rel[k]) in ("dispute", "field_review")]
        if q.prior and (q.prior.root / "relations.json").exists():
            from ..src.recovery import read

            require(read(q.prior.root / "relations.json", q.prior.binding) == rel, "继承文本关系变化")
        if q.issues and (not q.resilient or any(k in q.issues for k in ("identity", "meaning"))):
            technical.update({k: "systematic_text_review" for k in jobs})
            jobs = []
        for stage in ("identity", "meaning"):
            plan_meta[stage] = [
                dict(tasks=[a["key"] for a in v["tasks"]], images=v["images"], body_bytes=v["bytes"])
                for k, v in q.batch_plans.items()
                if k.startswith(stage + "-")
            ]
    routing = dict(routes=routes, jobs=jobs, offline=offline)
    if q.prior and (q.prior.root / "routing.json").exists():
        from ..src.recovery import read

        require(read(q.prior.root / "routing.json", q.prior.binding) == routing, "继承路由与已登记输入不一致")
    checkpoint(q.root / "routing.json", q.binding, routing)
    packs, blocked = sampling(backend, routes, jobs, stats)
    technical.update(blocked)
    plan_meta["video"] = describe(packs)
    checked = {}
    if not offline:
        table = {t["id"]: t for m, b in packs for t in m["tasks"]}
        for path, item in q.run("video", packs):
            t = table[item["id"]]
            checked.setdefault(item["key"], []).append(dict(item, window=t["window"], receipt=str(path)))
        require(
            set(checked) | set(blocked) == set(jobs) and q.checked.keys() == q.batches.keys(), "账本不完整"
        )
    t = monotonic()
    q.plan(ep.id, "fusion", 1)
    final = project(inputs, rel, routes, checked, technical) if not offline else None
    stats["fusion_s"] = monotonic() - t
    q.finished = 1
    primary = raw["coverage"]["head_domain"]
    duration = sum(b - a for a, b in primary)
    counts = dict(
        annotations=len(ep.annotations),
        atoms=len(plan["atoms"]),
        head_atoms=sum(ep.annotations[a["parent"]].camera == ep.primary for a in plan["atoms"].values()),
        seconds=duration,
        reference=len(routes),
        optimized=len(keys),
        eligible=sum(not c["no_video"] and not c["local"] for c in routes.values()),
        reasons=Counter(c["local"] or c["no_video"] or "eligible" for c in routes.values()),
        slots=len(jobs),
        subdivisions=stats.get("subdivisions", 0),
        overflow=technical,
        posts={k: len(v) for k, v in plan_meta.items()},
        bytes={k: sum(r["body_bytes"] for r in v) for k, v in plan_meta.items()},
        images=sum(r["images"] for r in plan_meta["video"]),
        uses=stats.get("before", 0),
        gaps=raw["gaps"],
        native_only=sum(p["top"] is None for r in raw["coverage"]["records"] for p in r["pieces"]),
    )
    stats.update(credential_s=q.wait_s, request_s=q.request_s)
    # A read-only projection is never sufficient to create a GPU-style publication marker.
    audit = final["decisions"] if final else {}
    review = [k for k, d in audit.items() if d["review"]]
    strict = bool(
        final
        and not (
            review
            or q.failures
            or q.issues
            or counts["native_only"]
            or not counts["head_atoms"]
            or final["invalid_sources"]
            or final["gaps"]
        )
    )
    result = dict(
        episode=ep.id,
        dataset=f["dataset_id"],
        binding=q.binding,
        counts=counts,
        status="offline_plan" if offline else "accepted" if strict else "completed_with_review",
        execution_complete=not offline,
        review_export_complete=True,
        strict_acceptance=strict,
        publication_allowed=False,
        review=review,
        atoms=plan["atoms"],
        raw=raw,
        reference=dict(pairs=plan["edges"], source_rows=plan["byrow"]),
        plans=plan_meta,
        routes=routes,
        relations=rel,
        final=final,
        ambiguous=ep.ambiguous,
    )
    q.plan(ep.id, "export", 1)
    t = monotonic()
    checkpoint(q.root / "result.json", q.binding, result)
    if on_verified is not None:
        require(q.readonly and not offline and not q.sent, "只允许从已验证的只读回放提取对照")
        on_verified(inputs, q, packs, backend.pool, result)
    q.finished = 1
    stats["export_s"] = monotonic() - t
    return result, dict(stats)
