from ..src.media import media, needs_actor_anchor

from .protocol import manifest


def pack(ep, plan, key, window, pixels, cfg, tag):
    atoms = plan["edges"][key]["atoms"]
    members = [dict(atom=a, annotation_id=plan["atoms"][a]["parent"]) for a in atoms]
    fields = cfg.get("fields", [])
    task = dict(id=tag, members=atoms, top=window, fields=fields, reason=[], sources=[])
    for m in members:
        r = ep.annotations[m["annotation_id"]]
        task["sources"].append(dict(**m, camera_id=r.camera, segment=r.segment))
    payload, clips, refs, issues = media(ep, plan, task, pixels, cfg)
    registry, lookup = manifest(ep, plan, key, window, refs, tag)
    claims = {
        s: dict(
            clause=plan["atoms"][m["atom"]]["clause"],
            original=ep.annotations[m["annotation_id"]].caption,
            neighbors=[ep.annotations[k].caption for k in plan["context"][m["annotation_id"]]],
        )
        for s, m in zip("AB", members)
    }
    tracks = []
    for c in payload["clips"]:
        frames = []
        for f in c["frames"]:
            labels = [lookup[f["id"], a] for a in refs[f["id"]]["attached_atoms"]]
            frames.append(dict(evidence_ids=labels, phase=f["phase"], local_s=f["local_s"], top_s=f["top_s"]))
        tracks.append(
            dict(
                label=c["label"],
                camera=c["source_camera"],
                claims=["AB"[int(i[1:])] for i in c["member_ids"]],
                frames=frames,
            )
        )
    return (
        dict(
            episode=ep.id,
            certified_core_top_s=window,
            claims=claims,
            clips=tracks,
            side_required=needs_actor_anchor(plan, task),
            issues=issues,
        ),
        clips,
        registry,
        members,
    )
