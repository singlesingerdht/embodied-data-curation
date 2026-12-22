"""One certified question per disputed pair. Reuse is decided before opening media."""

from math import isclose
from pathlib import Path
from .locations import locate

from ..src.engine import empty, observation
from ..src.protocol import Invalid, _pixels
from ..src.store import signature
from ..src.vision import pack
from .recovery import read


def validate_observation(ep, plan, obs):
    edge = plan["edges"][obs["pair"]]
    lo, hi = obs["window"]
    if not any(a <= lo < hi <= b for a, b in edge["windows"]):
        raise Invalid("uncertified_window")
    r = obs["result"]
    if set(r["evidence_ids"]) != set(obs["evidence"]):
        raise Invalid("foreign_evidence_id")
    by_atom = {a: set() for a in edge["atoms"]}
    for eid, f in obs["evidence"].items():
        a = f["atom"]
        if f["episode_id"] != ep.id or f["evidence_id"] != eid or a not in by_atom:
            raise Invalid("foreign_claim")
        row = ep.annotations[plan["atoms"][a]["parent"]]
        seg = ep.segments[row.segment]
        ix = f["frame_index"]
        if (row.id, row.camera, seg.id, seg.path, seg.sha256, seg.time_base) != (
            f["annotation_id"],
            f["camera_id"],
            f["original_video_id"],
            f["original_video"],
            f["video_sha256"],
            f["time_base"],
        ):
            raise Invalid("foreign_track")
        if (
            not 0 <= ix < len(seg.pts)
            or seg.pts[ix] != f["pts"]
            or not isclose(seg.local(ix), f["native_timestamp"])
        ):
            raise Invalid("foreign_time")
        if f["phase"] == "during":
            top = seg.mapped(seg.local(ix))
            if (
                top is None
                or not isclose(top, f["top_timestamp"], abs_tol=1e-7)
                or not lo - 1e-7 <= top <= hi + 1e-7
            ):
                raise Invalid("foreign_time")
            by_atom[a].add(f["pts"])
        p = locate(f["pixel_path"])
        if (
            _pixels(
                str(p),
                tuple(f["input_size"]),
                p.stat().st_mtime_ns,
                p.with_suffix(".json").stat().st_mtime_ns,
            )[1]
            != f["image_hash"]
        ):
            raise Invalid("image_hash")
    if obs["origin"] == "schema_error":
        # This is a technical disposition, not an answer from the model.
        path = Path(obs["receipt"])
        row = read(path, path.parent.name)
        if (
            row["logical"] != [ep.id, "video", obs["pair"], obs["window"]]
            or row["status"] != "schema_error"
            or r != schema_failure(row["call_id"], row["validation"])
        ):
            raise Invalid("invalid_technical_disposition")
        return
    if r["event_identity"] != "UNCLEAR" and any(len(x) < 2 for x in by_atom.values()):
        raise Invalid("insufficient_owned_core")
    if r["event_identity"] != "SAME" and r["decision"] != "UNDECIDED":
        raise Invalid("cross_event_selection")


def schema_failure(call_id, code):
    result = empty("technical video schema_error " + code, "video_schema_error")
    result.update(
        event_identity=None,
        model_decision=None,
        call_id=call_id,
        execution_errors=[dict(code=code, retryable=False)],
    )
    return result


def verify(ep, plan, key, window, pixels, cfg, rel, out, binding, model):
    logical = [ep.id, "video", key, window]
    from contextlib import nullcontext

    schedule = getattr(model, "schedule", None)
    with schedule.media if schedule else nullcontext():
        payload, clips, registry, members = pack(
            ep, plan, key, window, pixels, dict(cfg, fields=[rel["field"]]), signature([binding, logical])
        )
    payload.update(identity_only=False, primary_camera=ep.primary, review_instructions=cfg["visual_question"])
    if any(
        len({f["pts"] for f in registry.values() if f["side"] == s and f["phase"] == "during"}) < 2
        for s in "AB"
    ):
        return observation(
            key,
            window,
            empty("insufficient certified core frames", "key_transition_unsampled"),
            "media",
            "no_forward",
            {},
        )

    def build(error):
        data, images, reg = payload, clips, registry

        return dict(payload=data, registry=reg, members=members), (model, data, images, reg)

    # V5 defers every dispatch to the batch queue, via Backend.Collect.
    model.api_request(out, logical, binding, build, None, None, limit=2)
    raise RuntimeError("Expected deferred visual dispatch")
