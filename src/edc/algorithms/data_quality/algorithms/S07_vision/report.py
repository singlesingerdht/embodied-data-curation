"""Turn one native episode into EDC items without treating a window as a whole trajectory."""
from collections import Counter
import csv

from edc.algorithms.base import FAILED, NOT_APPLICABLE, PASS, REVIEW, Item, package

from .automatic import CATEGORIES, evaluate
from .common import read, save


def ranges(indices):
    """Half-open runs of consecutive original frames. Never span a sampling gap."""
    output = []
    for index in sorted(set(indices)):
        if output and output[-1][1] == index:
            output[-1][1] += 1
        else:
            output.append([index, index + 1])
    return output


def scope(bounds, count):
    return dict(whole_episode=bounds == [0, count], source_frame_count=count, original_frame_range=bounds)


def accounting(native, windows):
    totals = dict.fromkeys(("input_tokens", "output_tokens", "reasoning_tokens", "cost"), 0)
    requests = reused = unknown = 0
    for wid in windows:
        folder = native / wid
        if (folder / "reuse.json").exists():
            reused += 1
            continue
        receipt = folder / "receipt.json"
        try:
            data = read(receipt) if receipt.exists() else {}
        except (ValueError, OSError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        if (folder / "claim.json").exists() and not data:
            unknown += 1
        if not data.get("attempts") and not (folder / "submission.json").exists():
            continue
        requests += 1
        for key, value in totals.items():
            totals[key] = (value + data[key] if value is not None and type(data.get(key)) in (int, float)
                           else None)
    if unknown:
        totals = dict.fromkeys(totals)
    return dict(requests=requests, reused=reused, unknown_submissions=unknown, **totals)


def summarize(root, ident, batch, units, count, reason):
    native = root / "native"
    audit, events = evaluate(ident, native, batch["windows"], write=True, goal_policy=True)
    for event in events:
        # The standalone display strips "episode_". EDC IDs must round-trip.
        event["episode"] = ident
    save(native / "events.json", events)
    with (root / "EVENTS.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["Episode", "异常时间段", "异常类别", "简要描述"])
        for event in events:
            writer.writerow([ident, event["interval"], event["category"], event["description"]])

    states = audit["windows"]
    labels = Counter(label for event in events for label in event["labels"])
    metrics = dict(event_count=len(events), label_counts={key: labels[key] for key in CATEGORIES},
                   valid_retries=sum(o["retries"] for o in audit["operations"]),
                   window_counts=dict(Counter(states.values())))
    note = (f"候选 {len(states)} 窗，异常 {len(events)} 条，仅判别已抽样画面"
            if states else "筛选未产生候选，未作视觉判别")
    screened = ranges(i for u in units for i in u["indices"].values())
    items, reports = [], []
    by_name = {u["name"]: u for u in units}
    for wid, state in states.items():
        folder = native / wid
        plan = read(folder / "observation.json")
        frames = read(folder / "frames.json")
        unit = by_name[plan["unit"]]
        valid = state in ("normal", "anomaly")
        selected = [unit["indices"][f["pts"]] for f in frames if f["camera"] == "head_front"]
        observed = ranges(selected) if valid else []
        evidence = [{"frames": f"native/{wid}/frames.json", "coverage": f"native/{wid}/coverage.json",
                     "observation": f"native/{wid}/observation.json", "audit": "native/audit.json"}]
        report = dict(window=wid, window_status=state, assessment_complete=valid,
                      candidate_s=plan["H"], context_s=plan["context"], clock_gaps_s=plan["gaps"],
                      sampled_head_ranges=ranges(selected), observed_head_ranges=observed,
                      request_sha256=batch["details"][wid]["request_sha256"])
        if valid:
            anomaly = state == "anomaly"
            item = Item(wid, verdict=REVIEW if anomaly else PASS, evidence=evidence,
                        reason="抽样画面发现操作异常，见 EVENTS.csv" if anomaly else "该窗口抽样未检出异常")
        else:
            failure = reason or ("技术失败，检查收据或提交占位" if state == "technical_failure" else "停止提交，窗口未发送")
            item = Item(wid, FAILED, reason=failure, evidence=evidence)
            report.update(ir_unavailable={"error": failure}, reasons=[failure],
                          error=audit["errors"].get(wid))
        # The framework accepts one range per report. Additional runs are
        # native coverage evidence only, without duplicate event judgments.
        report["assessment_scope"] = scope(observed[0] if observed else [0, 0], count)
        items.append(item)
        reports.append(report)
    if not states:
        items.append(Item("视觉判别", NOT_APPLICABLE, reason=note))
        reports.append(dict(assessment_complete=False, assessment_scope=scope([0, 0], count)))
    complete = bool(states) and all(r["assessment_complete"] for r in reports)
    reports[0].update(episode_id=ident, events=events, windows=states, metrics=metrics,
                      native_status=audit["status"] if states else None, errors=audit["errors"],
                      accounting=accounting(native, states),
                      screening=dict(original_frame_ranges=screened, whole_episode=screened == [[0, count]],
                                     assessment_complete=True, candidates=len(states)),
                      visual=dict(assessment_complete=complete, reference="head_front",
                                  alignment="assume-zero", establishes_acquisition_sync=False))
    items[0].metrics.update(metrics)
    results = package(items, note, reports)
    return results + [
        dict(window=r["window"], assessment_scope=scope(interval, count), assessment_complete=True)
        for r in reports for interval in r.get("observed_head_ranges", [])[1:]
    ]
