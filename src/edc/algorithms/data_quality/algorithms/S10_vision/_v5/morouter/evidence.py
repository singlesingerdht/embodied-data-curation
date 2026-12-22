"""Read-only receipt review. Missing visual work is not a semantic vote."""

from dataclasses import asdict
from ..src import fusion, coverage
from ..src.records import TimeMappingRecord
from ..src.snapshot import episode_path
from ..src.store import load
from ..batch.decisions import require


def preview(inputs, parent, obs, windows, final, *, votes=None, project_fields=None):
    prep, f, ep, plan, old = inputs
    pending = {w["key"] for w in windows if w["state"] != "已校验"}
    # The transport status is an overlay, never a new model answer or a synthetic observation.
    view = {k: dict(r, relation="PENDING") if k in pending else r for k, r in parent.relations.items()}
    if votes is not None:
        require(votes.keys() == view.keys(), "复核关系集不完整")
        view = votes
    timeline, _, _ = fusion.project(ep, plan, view, obs, "review_only")
    if project_fields is not None:
        project_fields(timeline)
    disp = fusion.observation_dispositions(ep, plan, view, obs, timeline)
    by_pair = {d["pair"]: d for d in disp}
    for w in windows:
        w["parts"] = by_pair[w["key"]]["parts"] if w["key"] in by_pair else []
    raw = dict(
        episode=ep.id,
        primary=ep.primary,
        annotations=[asdict(a) for a in ep.annotations.values()],
        atoms=plan["atoms"],
    )
    cert = f["seams"].get(ep.id, {"maps": {}, "proof": []})
    extra = {k: [TimeMappingRecord(**m) for m in v] for k, v in cert["maps"].items()}
    data = coverage.project(
        raw, timeline, load(prep / episode_path(ep.id) / "episode.json"), extra, cert["proof"]
    )
    if final:
        require(not pending and data["records"] == final["records"], "正式导出与回放不同")
    rows = [r for e in timeline["events"] for r in e["segments"] if r["primary"]]
    for a in data["records"]:
        if a["camera"] == ep.primary:
            rows.extend(
                dict(
                    top=p["top"],
                    caption=p["text"],
                    source_atoms=[p["atom"]],
                    annotation_id=a["id"],
                    status="SEAM",
                )
                for p in a["pieces"]
                if p["clock"] == "split_source"
            )
    return data, dict(rows=rows, dispositions=disp, observations=obs, events=timeline["events"])
