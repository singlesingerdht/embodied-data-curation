"""Map native findings to EDC at their proven scope only."""

from edc.algorithms.base import Item, package
from ._v5.src.coverage import windows, subtract


def timeline(doc):
    raw = doc["raw"]["coverage"]
    source = windows(
        p["top"] for r in raw["records"] if r["camera"] == raw["primary"] for p in r["pieces"] if p["top"]
    )
    final = doc["final"]
    displayed = windows(r["top"] for r in (final or doc["raw"])["primary"])
    missing = [w for r in source for w in subtract(r, displayed)]
    extra = [w for r in displayed for w in subtract(r, source)]
    if extra or any(not r["caption"] for r in (final or doc["raw"])["primary"]):
        raise ValueError("Invalid primary projection")
    return dict(
        timeline_complete=not (missing or extra or final["invalid_sources"]) if final else None,
        original_gaps=doc["raw"]["gaps"],
        new_gaps=missing,
        head_domain=raw["head_domain"],
    )


def reports(ep, doc, q, head):
    stats = q.counts()
    flags = {k: doc[k] for k in ("execution_complete", "strict_acceptance", "publication_allowed", "status")}
    flags.update(timeline(doc))
    # Routing is selective. Even a strictly accepted run never verifies the whole video.
    reason = (
        "Head 缺少已认证且有效的标注时段"
        if not head
        else "离线计划，未发送核验请求"
        if not doc["execution_complete"]
        else "缺少有认证时段的侧视角标注"
        if not any(
            r.camera != ep.primary and r.spans and r.status == "complete" and r.caption.strip()
            for r in ep.annotations.values()
        )
        else "无配对候选"
        if not doc["routes"]
        else "仅本地处理，未发送核验请求"
        if not stats["receipts"]
        else "仅检查候选窗口，未核验整集视频"
    )
    summary = dict(
        **flags,
        assessment_complete=False,
        counts=doc["counts"],
        requests=stats,
        issues=q.issues,
        review=doc["review"],
        ambiguous=doc["ambiguous"],
        binding=doc["binding"],
        native="v5/result.json",
        provenance="v5/prepared",
        requests_index="v5/usage.json",
    )
    items = [Item("整集", status="not_applicable", reason=reason)]
    native = [summary]
    final = doc["final"]
    for key, d in (final or {}).get("decisions", {}).items():
        rel = doc["relations"][key]
        for part in d.get("subwindows", [d]):
            state = part["state"]
            checked = part.get("checked", {})
            evidence = dict(
                pair=key,
                atoms=d["atoms"],
                state=state,
                domain=d["domain"],
                window=part.get("window"),
                unobserved=d.get("unobserved", []),
                fields=part["field_support"],
                unverified=part["unverified"],
                evidence_ids=checked.get("value", {}).get("evidence_ids", []),
            )
            error = checked.get("error") or rel.get("error")
            if error or state in ("technical", "TECHNICAL_ISOLATION", "systematic_text_review"):
                item = Item(key, status="failed", reason="技术隔离，未核验 " + str(error or state))
            elif state in ("capacity_review", "insufficient_frames", "uncertified", "same_source"):
                item = Item(key, status="not_applicable", reason="缺少可核验证据 " + state)
            elif part["review"] or rel["relation"] == "CONFLICT":
                item = Item(key, verdict="REVIEW", reason="标注存在争议或证据不足，保留原文供复核 " + state)
            elif rel.get("meaning_receipt") and rel["relation"] == "SAME" and d["vote"] == "SAME":
                item = Item(key + " / 文本", verdict="PASS", reason="仅文本身份与含义一致，未证明视频语义")
            else:
                item = Item(key, status="not_applicable", reason="保留独立来源或阶段，未确认整句 " + state)
            item.evidence = [evidence]
            items.append(item)
            native.append(dict(assessment_complete=False, relation=rel, decision=part))
    # The range describes a source segment, never a fictitious global frame index.
    for sid, seg in ep.segments.items():
        if seg.camera != ep.primary:
            continue
        intervals = [seg.bounds(*r.local) for r in ep.annotations.values() if r.segment == sid and r.spans]
        bounds = [min(i for i, j in intervals), max(j for i, j in intervals)] if intervals else [0, 0]
        scope = dict(
            whole_episode=False,
            segment=sid,
            source_frame_count=len(seg.pts),
            original_frame_range=bounds,
            annotation_ranges=intervals,
            time_base=seg.time_base,
            first_pts=seg.pts[0],
        )
        if "assessment_scope" not in summary:
            summary["assessment_scope"] = scope
        else:
            native.append(dict(assessment_scope=scope, assessment_complete=False))
            items.append(Item(sid, status="not_applicable", reason=reason))
    return package(items, reason, native)
