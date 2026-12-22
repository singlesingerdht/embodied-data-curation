import re, math
from .planning import card


def needs_actor_anchor(plan, task):
    actors = {
        m.lower()
        for a in task["members"]
        for m in re.findall(
            r"\b(?:left|right|both)\s+(?:hands?|arms?|grippers?)", plan["atoms"][a]["clause"], re.I
        )
    }
    return "actor_side" in task["fields"] or len(actors) > 1


def media(ep, plan, task, pixels, cfg):
    aliases = {a: "M" + str(i) for i, a in enumerate(task["members"])}
    bysegment = {}
    for s in task["sources"]:
        bysegment.setdefault(s["segment"], []).append(s)
    claims = {aliases[a]: card(ep, plan, a) for a in task["members"]}
    for claim in claims.values():
        del claim["atom"], claim["top_intervals"]
    payload = dict(
        episode=ep.id,
        event_id=task["id"],
        top=task["top"],
        claims=claims,
        disputed_fields=task["fields"],
        require_actor_anchor=needs_actor_anchor(plan, task),
        disputes=[
            dict(
                pair=[aliases[a] for a in plan["edges"][r["pair"]]["atoms"]],
                relation=r["relation"],
                field=r["field"],
            )
            for r in task["reason"]
        ],
        clips=[],
    )
    clips = []
    refs = {}
    issues = []
    for idx, (sid, sources) in enumerate(sorted(bysegment.items())):
        seg = ep.segments[sid]
        row = ep.annotations[sources[0]["annotation_id"]]
        left, right = task["top"]
        lo, hi = seg.inverse_window([left, right])
        wl, wh = max(0, lo - cfg["padding_s"]), min(seg.duration, hi + cfg["padding_s"])
        # Native handles may be outside this certificate. They are explicitly
        # local-only context, never synchronized evidence for the peer view.
        a, b = seg.bounds(lo, hi)
        pre, post = seg.bounds(wl, wh)
        if b - a < 2:
            issues.append(dict(segment=sid, reason="fewer_than_two_in_event_native_frames", available=b - a))
            continue
        handles = ({pre} if pre < a else set()) | ({post - 1} if post > b else set())
        budget = min(
            cfg["max_frames_per_clip"] - len(handles),
            max(cfg["min_frames"], math.ceil((hi - lo) * cfg["frames_per_second"])),
        )
        indices = {a, b - 1}
        mid = seg.bounds((lo + hi) / 2, (lo + hi) / 2)[0]
        for j in (mid, mid - 1, mid + 1):
            if a <= j < b and len(indices) < budget:
                indices.add(j)
        options = set()
        for i in range(budget):
            t = lo + (hi - lo) * i / max(1, budget - 1)
            j = seg.bounds(t, t)[0]
            options.add(min(b - 1, max(a, j)))
        options -= indices
        while options and len(indices) < budget:
            j = max(options, key=lambda i: (min(abs(seg.local(i) - seg.local(k)) for k in indices), -i))
            indices.add(j)
            options.remove(j)
        indices.update(handles)
        rec, images = pixels.read_indices(row, seg, sorted(indices))
        # Archived frames may have a different saved resolution from freshly decoded frames.
        # Use a common size within this view only; log the actual RGB sent to Qwen.
        from PIL import Image
        import hashlib

        size = min((im.size for im in images), key=lambda size: size[0] * size[1])
        images = [im if im.size == size else im.resize(size, Image.Resampling.LANCZOS) for im in images]
        label = "V" + str(idx)
        tags = []
        for i, (r, im) in enumerate(zip(rec, images, strict=True)):
            phase = "before" if r["frame_index"] < a else "after" if r["frame_index"] >= b else "during"
            key = f"{label}F{i}"
            if phase == "during" and (r["top_s"] is None or not left - 1e-6 <= r["top_s"] <= right + 1e-6):
                raise ValueError("frame outside certified core")
            refs[key] = dict(
                **r,
                phase=phase,
                attached_atoms=[s["atom"] for s in sources],
                input_rgb_sha256=hashlib.sha256(im.tobytes()).hexdigest(),
                input_size=size,
            )
            tags.append(
                dict(
                    id=key, phase=phase, local_s=r["local_s"], top_s=r["top_s"] if phase == "during" else None
                )
            )
        payload["clips"].append(
            dict(
                label=label,
                source_camera=row.camera,
                member_ids=[aliases[s["atom"]] for s in sources],
                core_local=[lo, hi],
                frames=tags,
                available_phases=sorted({r["phase"] for r in tags}),
            )
        )
        clips.append(images)
    return payload, clips, refs, issues
