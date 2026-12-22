"""Only synthetic media and test transport. Never fall through to an external request."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.util
import json
from pathlib import Path
import runpy
import threading

import pytest

from edc.algorithms.base import AlgorithmResult, decide, Item
from edc.algorithms.data_quality.algorithms.S10_vision.algorithm import plugin
from edc.algorithms.registry import algorithms
from edc.data.ir.dataset import open_dataset
from edc.execution.runner import Context, run
from edc.reporting.batch import summarize
from edc.workflows.gates import quality_gate

ID = "S10_vision"
LIVE = {"mode": "live", "allow_external_inference": True}


def load(path):
    return json.loads(path.read_bytes())


def test_unique_nondefault():
    registry = algorithms()
    assert registry.plugins[ID] is plugin
    assert not plugin.spec.presets
    assert plugin.spec.granularity == "episode" and plugin.spec.category == "data_quality"
    assert (
        decide([AlgorithmResult("ordinary", [Item("x", status="not_applicable", reason="absent")])]) == "keep"
    )
    assert (
        decide([AlgorithmResult("required", [Item("x", verdict="PASS")], assessment_complete=False)])
        == "unassessed"
    )


def test_missing_manifest_cannot_be_kept(tmp_path):
    data = tmp_path / "source"
    data.mkdir()
    (data / "trajectory.json").write_text(
        '{"data":[{"timestamp":0,"position":[0]},{"timestamp":1,"position":[1]}]}'
    )
    output = tmp_path / "out"
    with open_dataset(data) as ds:
        run(ds, algorithm_ids=[ID], output=output, selection_policy="runnable")
    root = next((output / "_runs").iterdir())
    row = load(root / "quality.json")[0]
    assert row["decision"] == load(root / "selection.json")[0]["decision"] == "unassessed"
    record = load(root / ID / "records.jsonl")
    assert record["status"] == "missing_input" and "s10.json" in record["reason"]
    assert row["results"][0]["level"] == "not_applicable"
    assert summarize(output)["decision"] == "unassessed"


@pytest.fixture
def sample(tmp_path, monkeypatch):
    for module in plugin.spec.dependencies:
        pytest.importorskip(module)
    from edc.algorithms.data_quality.algorithms.S10_vision import runtime

    monkeypatch.delenv("S10_API_KEY", raising=False)

    def deny(*args, **kwargs):
        pytest.fail("External transport is forbidden")

    monkeypatch.setattr(runtime.flash_stream.requests.Session, "post", deny)
    monkeypatch.setattr(runtime, "transport", deny)
    monkeypatch.setattr(runtime, "config", deny)
    generator = Path(__file__).resolve().parents[2] / "examples/quickstart/s10_synthetic.py"
    data = tmp_path / "data"
    take = runpy.run_path(str(generator))["create"](data)
    with open_dataset(data) as ds:
        ep = next(ds.iter_episodes()).open()
        yield runtime, Context(ds, ep, tmp_path / "work"), take


def test_offline_and_fail_closed(sample, monkeypatch, tmp_path):
    runtime, ctx, take = sample
    from edc.algorithms.data_quality.adapters.cpu import preflight
    from edc.algorithms.recommendations import recommend_episode
    from edc.data.ir.units import SIEpisode

    assert (
        recommend_episode(SIEpisode(ctx.episode).open(), {ID: plugin})["algorithms"][0]["availability"]
        == "partial"
    )
    for invalid in (
        {"mode": "live"},
        {"allow_external_inference": True},
        {"mode": "simulation"},
        {"allow_external_inference": "false"},
        {"model": "other"},
        {"manifest": "../take/s10.json"},
    ):
        assert preflight(plugin, ctx.episode, invalid)[0] == "missing_input"
    find = importlib.util.find_spec
    with monkeypatch.context() as m:
        m.setattr(importlib.util, "find_spec", lambda n: None if n == "av" else find(n))
        assert preflight(plugin, ctx.episode, {}) == ("missing_dependency", "av")
    reports = plugin.run(ctx, {})
    first = reports[0]
    assert first["status"] == "offline_plan" and first["requests"]["reserved"] == 0
    assert first["assessment_complete"] is False and first["timeline_complete"] is None
    assert first["assessment_scope"]["first_pts"] > 0
    assert not any(r["edc_item"]["verdict"] for r in reports)
    with pytest.raises(runtime.Stop, match="Changed"):
        plugin.run(ctx, LIVE)
    doc = load(take / "s10.json")
    seg = doc["episodes"][0]["segments"][0]
    seg["channel"] = "close"
    (take / "s10.json").write_text(json.dumps(doc))
    assert "channel source" in preflight(plugin, ctx.episode, {})[1]


class Sender:
    def __init__(self, folder, variant="edit"):
        self.folder = folder
        self.variant = variant
        self.sent = {}

    def __call__(self, body, cid, attempt, notify):
        assert attempt == 1
        (path,) = (
            p
            for p in self.folder.rglob("http/*/request.json")
            if load(p.parents[2] / "reservations.json")["value"][p.parent.name]["call_id"] == cid
        )
        meta = load(path)["value"]
        assert hashlib.sha256(body).hexdigest() == meta["body_sha256"]
        stage = meta["stage"]
        assert path.parent.name not in self.sent
        self.sent[path.parent.name] = meta["body_sha256"]
        request = json.loads(body)
        assert request["model"] == "qwen3.8-flash" and request["enable_thinking"] is False
        assert request["temperature"] == 0 and request["stream"]
        rows = []
        if stage != "video":
            assert meta["protocol"] == "s10.head-boundary.v5"
            for t in meta["tasks"]:
                word = "SAME" if stage == "identity" else ("AGREE" if self.variant == "agree" else "CONFLICT")
                rows.append(dict(id=t["id"], word=word))
        else:
            assert meta["protocol"] == "s10.fields.v4"
            if self.variant == "timeout":
                raise TimeoutError
            for i, (task, w) in enumerate(zip(meta["tasks"], meta["input"]["windows"], strict=True)):
                facts = {}
                if "tool" in w["focus"]:
                    facts["tool"] = {s: "SUPPORT" if "burin" in w["claims"][s] else "REFUTE" for s in "AB"}
                    facts["tool"]["end"] = "VISIBLE"
                if "participation" in w["focus"]:
                    facts["participation"] = "UNKNOWN"
                ids = [w["allowed"][s][j] for s in "AB" for j in (0, -1)]
                codes = dict(zip(task["check_ids"], task["codes"], strict=True))
                if self.variant == "partial" and i == 0 or self.variant == "bad_code":
                    codes[task["check_ids"][0]] = "wrong"
                if self.variant == "unclear":
                    rows.append(
                        dict(
                            id=w["id"],
                            identity="UNCLEAR",
                            basis="INSUFFICIENT",
                            target="AMBIGUOUS",
                            evidence_ids=[],
                            facts={},
                            codes=codes,
                        )
                    )
                else:
                    rows.append(
                        dict(
                            id=w["id"],
                            identity="SAME",
                            basis="CHANGE",
                            target="UNIQUE",
                            evidence_ids=ids,
                            facts=facts,
                            codes=codes,
                        )
                    )
        text = "{" if self.variant == "damaged" and stage == "video" else json.dumps(dict(rows=rows[::-1]))
        return dict(
            status="received",
            done=True,
            http=200,
            actual_model=request["model"],
            finish_reason="stop",
            content=text,
            usage={},
        )


def fake(monkeypatch, runtime, sender):
    monkeypatch.setattr(runtime, "transport", sender)
    monkeypatch.setattr(runtime, "config", lambda: None)


def test_partial_and_edc_outputs(sample, monkeypatch, tmp_path):
    runtime, ctx, take = sample
    output = tmp_path / "results"
    digest = lambda: {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in take.iterdir()}
    original = digest()
    sender = Sender(output, "partial")
    fake(monkeypatch, runtime, sender)
    run(ctx.dataset, algorithm_ids=[ID], params={ID: LIVE}, output=output)
    root = next((output / "_runs").iterdir())
    row = load(root / "quality.json")[0]
    record = load(root / ID / "records.jsonl")
    assert record["schema_version"] == "edc_record_v1" and record["status"] == "completed"
    assert not record["scope_complete"] and len(record["channel_bindings"]) == 3
    first = record["result"]["reports"][0]
    assert first["execution_complete"] and first["timeline_complete"]
    assert not first["strict_acceptance"] and not first["publication_allowed"]
    assert first["requests"]["isolated"] == 1 and first["requests"]["valid"] > 0
    items = row["results"][0]["items"]
    assert any(i["status"] == "failed" for i in items)
    assert any(i["verdict"] == "REVIEW" for i in items)
    assert not any(i["verdict"] == "PASS" for i in items)
    assert quality_gate([record], ["example"], root.name)["example"]["decision"] == "unassessed"
    assert (
        load(root / "selection.json")[0]["decision"]
        == row["decision"]
        == summarize(output)["decision"]
        == "unassessed"
    )
    assert "未评估完" in (output / "report.html").read_text(encoding="utf8")
    assert load(output / "catalog.json")["runs"]
    assert original == digest()


@pytest.mark.parametrize("variant", ["edit", "timeout", "damaged", "unclear", "bad_code"])
def test_reentry(sample, monkeypatch, variant):
    runtime, ctx, _ = sample
    sender = Sender(ctx.workdir, variant)
    fake(monkeypatch, runtime, sender)
    if variant == "timeout":
        for _ in range(2):
            with pytest.raises(runtime.Stop, match="未知"):
                plugin.run(ctx, LIVE)
        assert len(sender.sent) == 3
        return
    reports = plugin.run(ctx, LIVE)
    assert len(sender.sent) == 3
    assert reports[0]["requests"]["new_dispatches"] == 3
    if variant in ("bad_code", "damaged"):
        assert any(r["edc_item"]["status"] == "failed" for r in reports)
    if variant == "unclear":
        rows = load(ctx.workdir / "v5/result.json")["value"]["final"]["primary"]
        assert any(x["status"] == "HEAD_FALLBACK" for x in rows)
    again = plugin.run(ctx, LIVE)
    assert again[0]["requests"]["reused"] == 3 and not again[0]["requests"]["new_dispatches"]
    assert len(sender.sent) == 3
    file = ctx.workdir / "v5/http/video-1/response.json"
    file.write_text("{}")
    with pytest.raises((KeyError, ValueError)):
        plugin.run(ctx, LIVE)
    assert len(sender.sent) == 3


def test_exclusive_and_unreserved_recovery(sample, monkeypatch):
    runtime, ctx, _ = sample
    sender = Sender(ctx.workdir)
    started, release = threading.Event(), threading.Event()

    def slow(*args):
        started.set()
        assert release.wait(20)
        return sender(*args)

    fake(monkeypatch, runtime, slow)
    original = runtime.Queue.run

    def interrupt(queue, stage, packs):
        if stage == "meaning":
            raise InterruptedError
        return original(queue, stage, packs)

    monkeypatch.setattr(runtime.Queue, "run", interrupt)
    with ThreadPoolExecutor(max_workers=1) as pool:
        job = pool.submit(plugin.run, ctx, LIVE)
        try:
            assert started.wait(20)
            with pytest.raises(RuntimeError, match="busy"):
                plugin.run(ctx, LIVE)
        finally:
            release.set()
        with pytest.raises(InterruptedError):
            job.result()
    monkeypatch.setattr(runtime.Queue, "run", original)
    stats = plugin.run(ctx, LIVE)[0]["requests"]
    assert stats["reused"] == 1 and stats["new_dispatches"] == 2 and len(sender.sent) == 3


def test_workflow_holds_offline_and_resume(sample, tmp_path):
    from edc.workflows.engine import run_workflow

    _, ctx, _ = sample
    cfg = {
        "schema_version": "edc_workflow_v1",
        "id": "annotation",
        "dataset": {"path": str(ctx.dataset.path)},
        "stages": [{"id": "verify", "input": "source", "kind": "data_quality", "algorithms": [ID]}],
    }
    out = tmp_path / "flow"
    for resume in (False, True):
        result = run_workflow(cfg, out, resume=resume)
        assert result["delivery_status"] == "suspended"
        assert result["stages"][0]["gate"]["example"]["decision"] == "unassessed"
        assert not result["outputs"][0]["accepted_episodes"] and not result["outputs"][0]["published"]


@pytest.mark.parametrize(
    "invalid", ["video", "certificate", "unit", "range", "clock", "row", "selector", "duplicate"]
)
def test_reject_bad_mapping_before_dispatch(sample, invalid):
    _, ctx, root = sample
    path = root / "s10.json"
    data = load(path)
    spec = data["episodes"][0]
    seg = spec["segments"][0]
    clock = seg["time_mapping"]
    ann = seg["annotations"][0]

    def change(ref, mutate):
        file = root / ref["path"]
        obj = load(file)
        mutate(obj)
        file.write_text(json.dumps(obj))
        ref["sha256"] = hashlib.sha256(file.read_bytes()).hexdigest()

    if invalid == "video":
        seg["video_sha256"] = "0" * 64
    if invalid == "unit":
        spec["unit"] = "ms"
    if invalid == "certificate":
        change(clock, lambda x: x.update(episode_id="elsewhere"))
    if invalid == "clock":
        change(clock, lambda x: x.update(time_source="synthetic"))
    if invalid == "row":
        change(ann, lambda x: x["segments"][0].update(camera="other"))
    if invalid == "range":
        change(ann, lambda x: x["segments"][0].update(end_s=2000))
    if invalid == "selector":
        spec["selector"] = {"index": 1}
    if invalid == "duplicate":
        spec["segments"].append(seg)
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        plugin.run(ctx, LIVE)
    assert not (ctx.workdir / "v5/reservations.json").exists()


def test_missing_credential_stops_before_reserving(sample, monkeypatch):
    runtime, ctx, _ = sample
    from edc.algorithms.data_quality.algorithms.S10_vision._v5.src import flash_http

    monkeypatch.setattr(runtime, "config", flash_http.config)
    for key in ("S10_API_MODEL", "S10_BACKEND", "S10_API_BASE_URL"):
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(runtime.Stop, match="S10_API_KEY unavailable"):
        plugin.run(ctx, LIVE)
    assert not (ctx.workdir / "v5/reservations.json").exists()


def test_isolated_episodes(sample, monkeypatch, tmp_path):
    import shutil

    runtime, ctx, take = sample
    second = take.parent / "other"
    shutil.copytree(take, second)
    cfg = load(take.parent / "dataset.yaml")
    cfg["episodes"].append(dict(id="other", path="other", format="episode", selector={}))
    (take.parent / "dataset.yaml").write_text(json.dumps(cfg))
    spec = load(second / "s10.json")
    spec["episodes"][0]["id"] = "other"
    (second / "s10.json").write_text(json.dumps(spec))
    output = tmp_path / "isolated"
    sender = Sender(output)
    fake(monkeypatch, runtime, sender)
    with open_dataset(take.parent) as ds:
        run(ds, algorithm_ids=[ID], params={ID: LIVE}, output=output)
    root = next((output / "_runs").iterdir())
    rows = [
        json.loads(line) for line in (root / ID / "records.jsonl").read_text(encoding="utf8").splitlines()
    ]
    assert [r["status"] for r in rows] == ["completed", "processing_error"]
    assert len(sender.sent) == 3 and "clock certificate" in rows[1]["reason"]
    assert all(row["decision"] == "unassessed" for row in load(root / "quality.json"))


def write_reference(root, ref, data):
    import yaml

    file = root / ref["path"]
    text = yaml.safe_dump(data) if file.suffix == ".yaml" else json.dumps(data)
    file.write_text(text, encoding="utf-8")
    ref["sha256"] = hashlib.sha256(file.read_bytes()).hexdigest()


@pytest.mark.parametrize("alias", [False, True], ids=["same-channel", "same-source"])
def test_whole_video_cannot_fill_two_segments(sample, monkeypatch, alias):
    from dataclasses import replace

    _, ctx, root = sample
    manifest = root / "s10.json"
    doc = load(manifest)
    head, _, later = doc["episodes"][0]["segments"]
    later.update(camera=head["camera"], channel=head["channel"], video=head["video"],
                 video_sha256=head["video_sha256"])
    if alias:
        later["channel"] = "alternate"
        source = ctx.episode.channels[head["channel"]]
        monkeypatch.setitem(ctx.episode.channels, "alternate", replace(source, name="alternate"))
    mapping = later["time_mapping"]
    clock = load(root / mapping["path"])
    clock.update(video_sha256=head["video_sha256"], curves=[{"local": [0, 4], "top": [18, 22]}])
    write_reference(root, mapping, clock)
    manifest.write_text(json.dumps(doc), encoding="utf-8")
    assert plugin.preflight(ctx.episode, LIVE)[0] == "missing_input"
    with pytest.raises(ValueError, match="reused complete channel or video source"):
        plugin.run(ctx, LIVE)
    assert not (ctx.workdir / "v5/reservations.json").exists()


@pytest.mark.parametrize("kind,nested", [("json", False), ("yaml", True)])
@pytest.mark.parametrize("location", ["collection", "row"])
@pytest.mark.parametrize("field", ["unit", "camera", "episode_id", "segment_id"])
def test_annotation_source_conflict_precedes_dispatch(sample, kind, nested, location, field):
    _, ctx, root = sample
    manifest = root / "s10.json"
    doc = load(manifest)
    spec = doc["episodes"][0]
    segment = spec["segments"][1]
    ref = segment["annotations"][0]
    collection = load(root / ref["path"])
    row = collection["segments"][0]
    for obj in (collection, row):
        obj.update(camera=segment["camera"], episode_id=spec["id"], segment_id=segment["id"], unit="s")
    target = row if location == "row" else collection
    target[field] = "ms" if field == "unit" else "other"
    ref["path"] = "annotations." + kind
    if nested:
        ref["pointer"] = "/views/1/segments"
        collection = {"views": [{"segments": []}, collection]}
    write_reference(root, ref, collection)
    manifest.write_text(json.dumps(doc), encoding="utf-8")
    # The fixture fails immediately on credential access, transport or HTTP.
    with pytest.raises(ValueError, match=f"Annotation {field} mismatch"):
        plugin.run(ctx, LIVE)
    assert not (ctx.workdir / "v5/reservations.json").exists()


@pytest.mark.parametrize("kind", ["json", "yaml"])
def test_multiview_container_checks_only_selected_parent_and_rows(sample, kind):
    _, ctx, root = sample
    manifest = root / "s10.json"
    doc = load(manifest)
    spec = doc["episodes"][0]
    # This ancestor and unused view do not describe the selected lists.
    views = [{"camera": "unrelated", "unit": "ms", "segments": []}]
    refs = []
    for segment in spec["segments"]:
        ref = segment["annotations"][0]
        view = load(root / ref["path"])
        view.update(episode_id=spec["id"], camera=segment["camera"], segment_id=segment["id"], unit="s")
        view["segments"][0].update(camera=segment["camera"])
        ref.update(path="views." + kind, pointer=f"/views/{len(views)}/segments")
        refs.append(ref)
        views.append(view)
    write_reference(root, refs[0], {"unit": "ms", "views": views, "metadata": {"camera": "other"}})
    for ref in refs[1:]:
        ref["sha256"] = refs[0]["sha256"]
    manifest.write_text(json.dumps(doc), encoding="utf-8")
    assert plugin.run(ctx, {})[0]["status"] == "offline_plan"


def test_independent_segments_of_one_camera_through_runner(sample, tmp_path):
    _, ctx, root = sample
    manifest = root / "s10.json"
    doc = load(manifest)
    head, _, later = doc["episodes"][0]["segments"]
    later["camera"] = head["camera"]
    mapping = later["time_mapping"]
    clock = load(root / mapping["path"])
    clock["curves"] = [{"local": [0, 4], "top": [18, 22]}]
    write_reference(root, mapping, clock)
    manifest.write_text(json.dumps(doc), encoding="utf-8")
    output = tmp_path / "segments"
    run(ctx.dataset, algorithm_ids=[ID], output=output)
    run_dir = next((output / "_runs").iterdir())
    record = load(run_dir / ID / "records.jsonl")
    assert record["status"] == "completed"
    reports = record["result"]["reports"]
    assert reports[0]["head_domain"] == [[12, 16], [18, 22]]
    assert {r["assessment_scope"]["segment"] for r in reports if "assessment_scope" in r} == {
        head["id"], later["id"]
    }
    assert load(run_dir / "selection.json")[0]["decision"] == "unassessed"


def test_annotation_over_clock_gap_does_not_extend_certified_domain(sample):
    _, ctx, root = sample
    manifest = root / "s10.json"
    doc = load(manifest)
    head = doc["episodes"][0]["segments"][0]
    mapping = head["time_mapping"]
    clock = load(root / mapping["path"])
    clock["curves"] = [
        {"local": [0, 0.8], "top": [12, 12.8]},
        {"local": [1.2, 4], "top": [13.2, 16]},
    ]
    write_reference(root, mapping, clock)
    manifest.write_text(json.dumps(doc), encoding="utf-8")
    report = plugin.run(ctx, {})[0]
    assert report["head_domain"] == [[12, 12.8], [13.2, 16]]
    # The full [0.2, 2.3) annotation at 14 fps still spans the unmapped gap.
    assert report["assessment_scope"]["annotation_ranges"] == [[3, 33]]
    assert report["requests"]["reserved"] == 0
    assert not report["assessment_complete"]


@pytest.mark.parametrize("invalid,status", [("channel", "missing_input"), ("collection", "processing_error")])
def test_invalid_origin_through_runner_has_no_reservation(sample, tmp_path, invalid, status):
    _, ctx, root = sample
    manifest = root / "s10.json"
    doc = load(manifest)
    head, other, _ = doc["episodes"][0]["segments"]
    if invalid == "channel":
        other.update(channel=head["channel"], video=head["video"], video_sha256=head["video_sha256"])
    else:
        ref = other["annotations"][0]
        collection = load(root / ref["path"])
        collection["episode_id"] = "foreign"
        write_reference(root, ref, collection)
    manifest.write_text(json.dumps(doc), encoding="utf-8")
    output = tmp_path / "rejected"
    run(ctx.dataset, algorithm_ids=[ID], params={ID: LIVE}, output=output)
    run_dir = next((output / "_runs").iterdir())
    record = load(run_dir / ID / "records.jsonl")
    assert record["status"] == status
    assert ("reused complete channel" if invalid == "channel" else "episode_id mismatch") in record["reason"]
    assert not list(output.rglob("reservations.json"))
    for name in ("quality.json", "selection.json"):
        assert load(run_dir / name)[0]["decision"] == "unassessed"
