# Hand intervention detection (Hand_Intervention)

[简体中文](README.zh-CN.md)

Checks whether a human hand/arm newly enters the task workspace, or touches or moves a task object, in any configured view. It uses RGB images and a task description. The check requires no depth, intrinsics or arm calibration.

1. **Scan**: 12-second windows (2-second overlap) of per-view timestamped contact sheets at `scan_fps` go to a Qwen vision-language model (an OpenAI-compatible API by default) with the task text and previous hand state; it lists high-recall candidates.
2. **Merge**: candidates within 2 s are merged, up to 14 s.
3. **Review**: each merged interval ±1 s is re-checked at `review_fps` as confirmed, needs_review or rejected. Confirmation needs a visible contact or object movement in the evidence chain.
4. **Verdict**: any confirmed event gives FAIL; needs-review events or failed windows give NEEDS_REVIEW; PASS requires complete coverage of all requested views and times with no event.

Missing views are reported in `missing_views` and leave the assessment incomplete. EDC supplies timestamps and source-frame mappings. Different sampling rates are supported; joint views need a common clock or an explicit mapping. Scans cover the full comparable time range, preserving gaps instead of truncating to the shortest view. Start/end gaps of at most 0.5 s count as covered, because cameras start and stop recording a few tenths of a second apart; the per-view tolerance is min(0.5 s, max(1/scan_fps, 1.25 × frame interval)) and is recorded as `boundary_tolerance_sec`; longer gaps are listed in `uncovered_intervals_sec`.

Follow the [model installation and download guide](../../../../../../docs/how-to/SCENE_MODELS.md) to prepare the `scene` environment, weights and robot configuration. Use its executable:

```bash
/path/to/envs/scene/bin/edc run /path/to/episode.mcap --robot /path/to/robot-scene.yaml --algorithm Hand_Intervention --output /path/to/results
```

Parameters under `checks.Hand_Intervention`: `views` (`{label: camera}`), `model` (`api:<name>` for an OpenAI-compatible API reading `OPENAI_BASE_URL` and `OPENAI_API_KEY`, where a contact sheet rejected by content moderation is split into halves and asked again; or a local Qwen3-VL directory shared with Initial_Placement_Assessment), optional `task` / `task_topic`, `window_seconds`, `scan_fps`, `review_fps`. Non-rejected events keep one review contact sheet per view.

The native `result.json` lists the verdict, reason, event intervals, missing views and failed scan windows. `assessment_complete` and `coverage` distinguish complete checks from missing views, incomparable clocks, uncovered intervals and invalid answers. `input-mapping.json` preserves source frames and times; `scan-responses.json`, `scan-results.json` and `review-results.json` retain answers and events. `provenance.json` records source, configuration, model fingerprints and dependencies before initialization. Written evidence survives failure and is listed by `catalog.json`; `report.html` shows a concise verdict.

This method checks hand intervention only, not collision, spillage or lid drops. People in the background can trigger a false alarm. For a needs-review event, inspect the contact sheets to determine whether the hand actually touched an object.
