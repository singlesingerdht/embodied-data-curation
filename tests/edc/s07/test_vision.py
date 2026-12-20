"""Synthetic integration including the native CDR reader and the real EDC runner."""
import csv
from hashlib import sha256
import json
from pathlib import Path
from threading import Lock
from types import SimpleNamespace

import pytest
import yaml

from edc.algorithms.contracts import resolve_parameters
from edc.algorithms.data_quality.algorithms.S07_vision.algorithm import plugin
from edc.algorithms.registry import algorithms
from edc.data.ir.canonical import open_dataset
from edc.execution.runner import run
from edc.reporting.batch import summarize

ID = "S07_vision"
PARAMS = {"allow_external_inference": True}
ROBOT = Path(__file__).resolve().parents[3] / "configs/robots/s07_vision.yaml"


def test_optional_and_strict():
    from edc.robots.profiles import load_profile
    assert load_profile(ROBOT)["calibration"][ID]["status"] == "pending"
    registry = algorithms()
    assert registry.plugins[ID] is plugin
    assert (plugin.spec.category, plugin.spec.granularity, plugin.spec.presets) == ("data_quality", "episode", ())
    assert plugin.preflight(None, {})[0] == "missing_input"
    with pytest.raises(ValueError, match="Duplicate"):
        registry.register(plugin)
    for params in ({"allow_external_inference": 1}, {"api_key": "invalid"}, {"max_tokens": 1}):
        with pytest.raises(ValueError):
            resolve_parameters(plugin.spec, params)


def read(file):
    return json.loads(file.read_bytes())


def fingerprint(root):
    return {p.relative_to(root): sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()}


def execute(root, dest, params=PARAMS):
    with open_dataset(root, profile=root / "robot.yaml") as dataset:
        run(dataset, output=dest, algorithm_ids=[ID], params={ID: params})
    catalog = read(dest / "catalog.json")["runs"][-1]
    run_dir = (dest / catalog["run"]).parent
    record = read(dest / catalog["records"][0])
    assert record["schema_version"] == "edc_record_v1"
    assert record["algorithm"]["id"] == ID
    assert record["object"]["id"] == "episode_synthetic"
    assert all((dest / p).resolve().is_relative_to(run_dir) for p in record["artifacts"])
    assert (dest / catalog["report"]).is_file()
    assert read(run_dir / "selection.json")[0]["decision"] == "unassessed"
    quality = summarize(dest)
    assert quality["decision"] != "keep"
    assert str(root.parent) not in (dest / "report.html").read_text(encoding="utf8")
    return record, next((run_dir / ID / "artifacts").iterdir()), quality["algos"][ID]


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    import sys
    if sys.version_info < (3, 11):
        pytest.skip("The pinned S07 runtime requires Python 3.11+")
    for module in plugin.spec.dependencies:
        pytest.importorskip(module)
    from .synthetic import make_case
    from edc.algorithms.data_quality.algorithms.S07_vision import api

    monkeypatch.setenv("S07_TEXT_API_KEY", "synthetic-only-do-not-send")
    calls, lock = [], Lock()

    def create(**kwargs):
        root = tmp_path / "data"
        make_case(root, ROBOT, **kwargs)
        return root

    async def respond(folder, body, key, receipt, visible):
        with lock:
            calls.append(sha256(body).hexdigest())
        assert key == "synthetic-only-do-not-send"
        msg = json.loads(body)["messages"][1]["content"]
        assert msg[-1]["text"].startswith("低优先级参考，可能错误。")
        assert any(part["type"] == "image_url" for part in msg)
        receipt.update(attempts=1, done=True, finish_reason="stop", http_status=200)
        answer = state.reply(folder, receipt)
        visible.append(json.dumps(answer, ensure_ascii=False))

    def synchronous(coroutine):
        # This stub never yields. Do not create a Windows asyncio loopback socket.
        with pytest.raises(StopIteration):
            coroutine.send(None)

    state = SimpleNamespace(create=create, calls=calls, reply=lambda *_: normal())
    monkeypatch.setattr(api, "_post", respond)
    monkeypatch.setattr(api, "asyncio", SimpleNamespace(run=synchronous))
    return state


def normal():
    return dict(operations=[], events=[], changes=[], unresolved=[], conflicts=[], observed_frames=["F01", "F04"])


def anomaly():
    attempts = [dict(id=i, relation="retry" if i else "initial_attempt", result="failed",
                     frames=refs, cues=[], fact="构件仍在槽外",
                     state=dict(control="unknown", follow="unknown", release="unknown"))
                for i, refs in enumerate([["F01", "F02"], ["F05", "F09"], ["F12", "F16"], ["F18", "F19"]])]
    op = dict(id="O", action_id="A1", goal="移动构件", criterion="卡扣入槽", object="构件", arm="left",
              attempts=attempts, final="unfinished", termination="ended",
              final_frames=["F25", "F29"], final_fact="构件仍在槽外")
    events = [
        dict(op="O", labels=["state_regression", "unexpected_object_change"], frames=["F07", "F09"],
             status="confirmed", fact="构件滑落", affected="构件", effect="unexpected"),
        dict(op="O", labels=["no_progress"], frames=["F16", "F27"], status="confirmed",
             fact="无法推进", still_id="S3", pause_context="blocked", cause="卡住"),
    ]
    return dict(operations=[op], events=events, changes=[], unresolved=[], conflicts=[])


def test_five_labels_one_row_per_event(tmp_path, fixture):
    root = fixture.create()
    example = ROBOT.parents[1] / "algorithms/s07_vision_dataset.yaml"
    assert yaml.safe_load(example.read_bytes()) == yaml.safe_load((root / "dataset.yaml").read_bytes())
    before = fingerprint(root)
    fixture.reply = lambda *_: anomaly()
    record, work, result = execute(root, tmp_path / "out")
    assert fingerprint(root) == before
    assert record["status"] == "completed" and not record["scope_complete"]
    assert len(fixture.calls) == 1 and result["level"] == "REVIEW"
    report = record["result"]["reports"][0]
    assert report["metrics"]["label_counts"] == dict(retry=3, operation_failure=1, no_progress=1,
                                                    unexpected_object_change=1, state_regression=1)
    assert report["metrics"]["valid_retries"] == 3
    events = report["events"]
    assert len(events) == report["metrics"]["event_count"] == 4
    assert events[2]["retry"] == 3 and "operation_failure" in events[2]["labels"]
    assert all(e["episode"] == "episode_synthetic" and e["windows"] for e in events)
    assert [e["start_s"] for e in events][:2] == [0.9, 1.9]
    with (work / "EVENTS.csv").open(encoding="utf-8-sig", newline="") as f:
        table = list(csv.reader(f))
    assert table[0] == ["Episode", "异常时间段", "异常类别", "简要描述"] and len(table) == 5
    for path in (tmp_path / "out").rglob("*"):
        if path.is_file():
            assert path.name != "request.json"
            assert b"synthetic-only-do-not-send" not in path.read_bytes()
            assert b"data:image/" not in path.read_bytes()


@pytest.mark.parametrize("score", [1, 3])
def test_sampled_scope_and_no_candidates(tmp_path, fixture, score):
    root = fixture.create(score=score)
    record, work, result = execute(root, tmp_path / "out")
    assert record["status"] == "completed" and not record["scope_complete"]
    report = record["result"]["reports"][0]
    assert report["screening"]["whole_episode"] and not report["events"]
    scopes = record["input_scope"]["assessment_scopes"]
    if score == 3:
        assert not fixture.calls and result["level"] == "not_applicable"
        assert not report["assessment_complete"] and not report["windows"]
        assert scopes[0]["original_frame_range"] == [0, 0]
    else:
        from edc.workflows.gates import quality_gate
        assert result["level"] == "PASS" and report["assessment_complete"]
        assert len(result["items"]) == 1 and len(scopes) > 1
        gate = quality_gate([record], [record["object"]["id"]], "run")[record["object"]["id"]]
        assert gate["decision"] == "unassessed" and len(gate["reasons"]) == 1
        assert "frame" in gate["reasons"][0]
        run_dir = work.parents[2]
        pool = read(run_dir / "recommendations.json")
        rec = next(x for x in pool["episodes"][0]["algorithms"] if x["algorithm"]["id"] == ID)
        assert rec["availability"] == "partial" and not rec["scope_complete"]
        assert "missing declared inputs" not in rec["reason"]
        for path in (run_dir / "report.html", tmp_path / "out/report.html"):
            html = path.read_text(encoding="utf8")
            assert "原始帧范围" in html and "没跑完" not in html
            for start, end in report["observed_head_ranges"]:
                assert f"[{start}, {end})" in html
        assert len(fixture.calls) == 1
        frames = read(work / "native/review_0001/frames.json")
        assert {f["camera"] for f in frames} == {"head_front", "camera1", "camera3"}
        assert [s["original_frame_range"] for s in scopes] == report["observed_head_ranges"]
        assert [i for s in scopes for i in range(*s["original_frame_range"])] == [
            round(f["time_s"] * 10) for f in frames if f["camera"] == "head_front"]
        assert all(not s["whole_episode"] and s["source_frame_count"] == 80 for s in scopes)


def test_truncated_and_successful_parts(tmp_path, fixture):
    root = fixture.create(parts=2)

    def reply(folder, receipt):
        if folder.name.startswith("segment_0"):
            receipt.update(truncated=True, finish_reason="length")
            return normal()
        return anomaly()

    fixture.reply = reply
    record, work, result = execute(root, tmp_path / "out")
    assert record["status"] == "processing_error" and result["level"] == "failed"
    assert {i["verdict"] for i in result["items"]} == {None, "REVIEW"}
    report = record["result"]["reports"][0]
    assert not report["visual"]["assessment_complete"] and len(fixture.calls) == 2
    assert set(report["windows"].values()) == {"anomaly", "technical_failure"}
    assert report["events"] and all(e["start_s"] >= 8 for e in report["events"])
    assert (work.parents[1] / "errors.jsonl").stat().st_size > 0


def test_clock_gap_is_preserved(tmp_path, fixture):
    root = fixture.create(gap=True)
    record, work, _ = execute(root, tmp_path / "out")
    report = record["result"]["reports"][0]
    assert not report["visual"]["establishes_acquisition_sync"]
    assert [3.9, 4.0] in report["clock_gaps_s"]
    mapping = read(work / "native/sources/episode_synthetic/mapping.json")
    assert mapping["clock"]["diagnostics"]["continuous_runs"] == 2
    assert {x["time_source"] for x in record["channel_bindings"]} == {"acquisition", "container"}


def test_no_authorization_no_key_and_missing_dependency(tmp_path, fixture, monkeypatch):
    root = fixture.create()
    record, _, _ = execute(root, tmp_path / "disabled", {})
    assert record["status"] == "missing_input"
    assert not fixture.calls
    monkeypatch.delenv("S07_TEXT_API_KEY")
    record, _, _ = execute(root, tmp_path / "nokey")
    assert record["status"] == "processing_error"
    assert set(record["result"]["reports"][0]["windows"].values()) == {"not_sent"}
    monkeypatch.setattr("edc.algorithms.data_quality.algorithms.S07_vision.algorithm.find_spec", lambda _: None)
    record, _, _ = execute(root, tmp_path / "nodeps")
    assert record["status"] == "missing_dependency" and not fixture.calls


@pytest.mark.parametrize("problem", ["file", "hash", "clock", "selector", "source", "metadata", "role", "polarity"])
def test_reject_unbound_input(tmp_path, fixture, problem):
    root = fixture.create()
    robot = yaml.safe_load((root / "robot.yaml").read_bytes())
    dataset = yaml.safe_load((root / "dataset.yaml").read_bytes())
    ep = dataset["episodes"][0]
    spec = ep["metadata"][ID]
    if problem == "file":
        spec["parts"][0]["dense"].pop("camera3")
    if problem == "hash":
        spec["parts"][0]["annotation"].update(camera1="mismatch.json")
        (root / "mismatch.json").write_bytes((root / "episode_synthetic/camera3.annotation.json").read_bytes())
    if problem == "clock":
        robot["channels"]["/left_arm/end_pose"]["clock"] = "other"
    if problem == "selector":
        ep["selector"] = {"rows": [1, 5]}
    if problem == "source":
        spec["mcap"] = "../foreign.mcap"
    if problem == "metadata":
        (root / "metadata.yaml").write_text("rosbag2_bagfile_information: {relative_file_paths: [other.mcap]}")
    if problem == "role":
        robot["channels"]["/left_arm/end_pose"]["source_kind"] = "command"
    if problem == "polarity":
        robot["calibration"][ID]["gripper_polarity"]["left"]["command"] = True
    (root / "robot.yaml").write_text(yaml.safe_dump(robot))
    (root / "dataset.yaml").write_text(yaml.safe_dump(dataset))
    record, _, result = execute(root, tmp_path / "out")
    assert not fixture.calls and result["items"][0]["verdict"] is None
    assert record["status"] in ("missing_input", "needs_calibration")
    assert not record["scope_complete"]


def test_wrong_frame_origin_blocks_dispatch(tmp_path, fixture):
    # Still inside the recording and well ordered, but shifted by one source frame.
    root = fixture.create(parts=2)
    dataset = yaml.safe_load((root / "dataset.yaml").read_bytes())
    dataset["episodes"][0]["metadata"][ID]["parts"][0]["first_frame"] = 1
    (root / "dataset.yaml").write_text(yaml.safe_dump(dataset))
    record, _, result = execute(root, tmp_path / "out")
    assert record["status"] == "missing_input" and not fixture.calls
    assert not record["scope_complete"]
    assert "first_frame" in record["result"]["reports"][0]["ir_unavailable"]["need"]
    assert result["level"] == "not_applicable"


@pytest.mark.parametrize("parts,overlap,score", [(1, 0, 1), (2, 0, 1), (2, 17, 3), (2, 17, 1)])
def test_contradictory_playback_never_dispatches(tmp_path, fixture, parts, overlap, score):
    root = fixture.create(parts=parts, overlap=overlap, score=score)
    manifest = yaml.safe_load((root / "dataset.yaml").read_bytes())
    units = manifest["episodes"][0]["metadata"][ID]["parts"]
    units[-1]["offset_s"] = units[-1]["offset_s"] + .2 if overlap or parts == 1 else .25
    (root / "dataset.yaml").write_text(yaml.safe_dump(manifest))
    record, _, result = execute(root, tmp_path / "out")
    assert record["status"] == "missing_input" and "offset_s" in record["reason"]
    assert not fixture.calls and not record["scope_complete"]
    assert not record["input_scope"]["assessment_scopes"]
    assert result["level"] == "not_applicable"


@pytest.mark.parametrize("variable", [False, True])
def test_shared_original_frames_are_valid(tmp_path, fixture, variable):
    root = fixture.create(parts=2, overlap=17, variable=variable)
    record, _, _ = execute(root, tmp_path / "out")
    assert record["status"] == "completed" and len(fixture.calls) == 2
    windows = [r["candidate_s"] for r in record["result"]["reports"] if "candidate_s" in r]
    assert windows[0][1] > windows[1][0]
    assert windows[1][0] == pytest.approx(6.31 if variable else 6.3)


@pytest.mark.parametrize("partial", [False, True])
def test_playback_gaps_and_single_partial_export(tmp_path, fixture, partial):
    root = fixture.create(parts=2)
    manifest = yaml.safe_load((root / "dataset.yaml").read_bytes())
    units = manifest["episodes"][0]["metadata"][ID]["parts"]
    units[-1]["offset_s"] += 2.5
    if partial:
        units.pop(0)
    (root / "dataset.yaml").write_text(yaml.safe_dump(manifest))
    record, _, _ = execute(root, tmp_path / "out")
    assert record["status"] == "completed" and len(fixture.calls) == len(units)
    times = [r["candidate_s"] for r in record["result"]["reports"] if "candidate_s" in r]
    assert times[-1][0] == units[-1]["offset_s"]


def test_resume_lock_receipts_and_episode_isolation(tmp_path, fixture):
    from edc.algorithms.data_quality.algorithms.S07_vision.workflow import locked
    from edc.data.ir.units import SIDataset
    from edc.execution.runner import Context

    root = fixture.create()
    work = tmp_path / "work"
    work.mkdir()
    with open_dataset(root, profile=root / "robot.yaml") as ds:
        view = SIDataset(ds, "auto")
        ep = next(iter(view.iter_episodes()))
        ep.open()
        context = Context(view, ep, work)
        with locked(work):
            blocked = plugin.run(context, PARAMS)
            assert blocked[0]["edc_item"]["status"] == "failed"
        assert not fixture.calls
        first = plugin.run(context, PARAMS)
        assert first[0]["window_status"] == "normal"
        assert len(fixture.calls) == 1
        assert plugin.run(context, PARAMS)[0]["window_status"] == "normal"
        # A valid ledger entry is reused even if the final window copy was lost.
        folder = work / "native/review_0001"
        for name in ("receipt.json", "response.json", "visible.txt", "claim.json"):
            (folder / name).unlink()
        assert plugin.run(context, PARAMS)[0]["window_status"] == "normal"
        assert (folder / "reuse.json").is_file() and len(fixture.calls) == 1
        receipt = read(folder / "receipt.json")
        receipt["request_sha256"] = "mismatch"
        (folder / "receipt.json").write_text(json.dumps(receipt))
        assert plugin.run(context, PARAMS)[0]["window_status"] == "technical_failure"
        assert len(fixture.calls) == 1
        ep.close()
    data = yaml.safe_load((root / "dataset.yaml").read_bytes())
    data["episodes"][0]["id"] = "another_id"
    (root / "dataset.yaml").write_text(yaml.safe_dump(data))
    with open_dataset(root, profile=root / "robot.yaml") as ds:
        view = SIDataset(ds, "auto")
        ep = next(iter(view.iter_episodes()))
        ep.open()
        other = Context(view, ep, work)
        assert plugin.run(other, PARAMS)[0]["edc_item"]["status"] == "not_applicable"
        assert len(fixture.calls) == 1
        other.workdir = tmp_path / "other"
        other.workdir.mkdir()
        assert plugin.run(other, PARAMS)[0]["window_status"] == "normal"
        assert len(fixture.calls) == 2
        ep.close()


def test_unknown_submission_is_never_retried(tmp_path, fixture):
    from edc.data.ir.units import SIDataset
    from edc.execution.runner import Context

    root = fixture.create()
    work = tmp_path / "interrupted"
    work.mkdir()

    def interrupt(*_):
        raise KeyboardInterrupt

    fixture.reply = interrupt
    with open_dataset(root, profile=root / "robot.yaml") as ds:
        view = SIDataset(ds, "auto")
        ep = next(iter(view.iter_episodes()))
        ep.open()
        context = Context(view, ep, work)
        with pytest.raises(KeyboardInterrupt):
            plugin.run(context, PARAMS)
        report = plugin.run(context, PARAMS)[0]
        assert report["window_status"] == "technical_failure"
        assert not report["assessment_complete"] and len(fixture.calls) == 1
        assert (work / "native/review_0001/claim.json").is_file()
        ep.close()


def test_no_double_count_across_windows(fixture):
    from copy import deepcopy
    from edc.algorithms.data_quality.algorithms.S07_vision.attempts import reconcile

    frames = [dict(id=f"F{i:02d}", camera="camera1", time_s=i * .25, pts=i) for i in range(1, 30)]
    plan = dict(H=[0, 8], focus=["A1"], actions={"A1": [0, 8, "移动构件"]}, groups=[], gaps=[], still={})
    source = ["first", anomaly(), plan, frames]
    duplicate = deepcopy(source)
    duplicate[0] = "second"
    single = reconcile([deepcopy(source)], goal_policy=True)
    both = reconcile([source, duplicate], goal_policy=True)
    assert sum(o["retries"] for o in both["operations"]) == 3
    assert [e["labels"] for e in both["events"]] == [e["labels"] for e in single["events"]]
