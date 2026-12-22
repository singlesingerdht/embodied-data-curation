"""Merge only corroborated identities. The audit and the live runner share transfer rules."""

from .protocol import Invalid

from .semantic import model_cards, classify, reconcile_votes
from .store import signature


def resolved(ep, plan, migration, root, binding, model, cap, preview, memo=None):
    result = {}
    waiting = []
    for key in plan["edges"]:
        old = migration.get("relations", {}).get(key, {})
        if old.get("resolved"):
            result[key] = dict(old["resolved"])
        elif preview:
            result[key] = dict(
                identity="UNKNOWN", relation="PENDING", field="identity", basis="awaiting_identity_forward"
            )
        else:
            waiting.append(key)

    def evaluate(keys, stage):
        votes = {}
        misses = []
        hashes = {}
        for k in keys:
            hashes[k] = signature(model_cards(ep, plan, k))
            previous = memo.get(stage, k, hashes[k]) if memo else None
            if previous:
                votes[k] = previous
            else:
                misses.append(k)
        keys = misses
        schedule = getattr(model, "schedule", None)
        pending = []
        if schedule:
            schedule.plan(ep.id, stage, len(keys))
        deferred = getattr(model, "deferred_errors", ())
        for i in range(0, len(keys), cap):
            subset = keys[i : i + cap]
            cards = [model_cards(ep, plan, k) for k in subset]
            spec = dict(episode=ep.id, stage=stage, keys=subset, cards=cards)
            dispatch = model.api_request
            try:
                reply = dispatch(
                    root,
                    [ep.id, stage, subset],
                    binding,
                    lambda _, s=spec: (s, (model, stage, cards)),
                    None,
                    lambda r, s: (
                        [a["word"] for a in r["answers"]]
                        if len(r["answers"]) == len(subset)
                        else (_ for _ in ()).throw(Invalid("incomplete_batch"))
                    ),
                )
            except deferred as exc:
                if not schedule or schedule.fatal:
                    raise
                pending.append(exc)
                continue
            if not reply["ok"]:
                raise RuntimeError("text execution failed " + reply["folder"])
            for j, (k, v) in enumerate(zip(subset, reply["value"], strict=True)):
                votes[k] = (v, reply["folder"])
                if memo:
                    memo.put(stage, k, hashes[k], reply, binding, [ep.id, stage, subset], j)
        if pending:
            raise pending[0]
        return votes

    identities = evaluate(waiting, "identity")
    meaning_needed = []
    for k, (ident, path) in identities.items():
        old = migration.get("relations", {}).get(k, {})
        prior = old.get("legacy", {})
        field = prior.get("field", "semantics")
        val = dict(
            identity=ident,
            relation=classify(ident),
            field=field,
            identity_receipt=path,
            basis="qwen_identity",
        )
        if ident == "SAME":
            if prior.get("relation") in ("SAME", "CONFLICT"):
                val.update(
                    relation=prior["relation"],
                    meaning_receipt=old["legacy_raw"],
                    basis="qwen_identity_and_sealed_v4_meaning",
                )
            else:
                meaning_needed.append(k)
        result[k] = val
    for k, (word, path) in evaluate(meaning_needed, "meaning").items():
        result[k].update(relation=classify("SAME", word), meaning_receipt=path)
    for k in waiting:
        result[k] = reconcile_votes(
            plan, k, result[k], migration.get("relations", {}).get(k, {}).get("legacy", {})
        )
    return result


def observation(key, window, res, source, record, registry):
    return dict(
        id="obs-" + signature([key, window, record])[:22],
        pair=key,
        window=window,
        result=res,
        origin=source,
        receipt=record,
        evidence={i: registry[i] for i in res["evidence_ids"]},
    )


def empty(reason, field):
    return dict(
        event_identity="UNCLEAR",
        decision="UNDECIDED",
        reason=reason,
        unresolved_fields=[field],
        evidence_ids=[],
        supported_atoms=[],
        contradicted_atoms=[],
        selected=[],
        rejected=[],
        manual_review=False,
        revision_suggestion=None,
    )


def best_windows(ep, plan, key, cfg):
    from math import ceil

    # Keep the original certified domain. Split long cores so a frame budget
    # cannot silently turn a long action into a few widely separated images.
    ws = []
    maximum = (cfg["max_frames_per_clip"] - 3) / cfg["frames_per_second"]
    for lo, hi in plan["edges"][key]["windows"]:
        count = max(1, ceil((hi - lo) / maximum))
        ws.extend(
            [
                [lo + (hi - lo) * i / count, hi if i + 1 == count else lo + (hi - lo) * (i + 1) / count]
                for i in range(count)
            ]
        )

    def rank(w):
        counts = []
        for a in plan["edges"][key]["atoms"]:
            r = ep.annotations[plan["atoms"][a]["parent"]]
            s = ep.segments[r.segment]
            left, right = s.bounds(*s.inverse_window(w))
            counts.append(right - left)
        return min(counts) >= 2, w[1] - w[0], min(counts)

    return sorted(ws, key=rank, reverse=True)
