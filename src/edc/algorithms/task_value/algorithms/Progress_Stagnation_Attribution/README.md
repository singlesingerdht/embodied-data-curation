# Progress_Stagnation_Attribution

[简体中文](README.zh-CN.md)

Compute subtask progress through EDC and attribute regression and stagnation using gripper, load and end-effector feedback. Algorithm ID: `Progress_Stagnation_Attribution`. See [SOURCE.json](SOURCE.json) for method provenance and license status.

## From model preparation to complete attribution

This example uses annotated subtasks to compute GRM progress and attribute events using physical feedback. Prepare three camera views, subtask intervals, aligned source times, and both arms’ gripper opening, load and end-effector feedback.

### 1. Install matching framework and worker versions

Run these commands from the EDC source directory and replace `/path/to/...` with local paths. The main environment requires Python 3.10 or later; the model environment requires Linux x86_64, Python 3.12 and an NVIDIA GPU usable by Torch/vLLM. Memory use varies with image size and execution settings.

```bash
python -m pip install build
python -m build --wheel --outdir /path/to/edc-dist
python -m pip install '/path/to/edc-dist/embodied_data_curation-0.3.0a2-py3-none-any.whl[formats,value-inputs]'

edc env create vision --with progress \
  --python /path/to/python3.12 \
  --venv /path/to/envs/progress \
  --edc-wheel /path/to/edc-dist/embodied_data_curation-0.3.0a2-py3-none-any.whl
edc env check --venv /path/to/envs/progress --imports
edc algorithms
```

The list must include `Progress_Stagnation_Attribution`. The worker pins Torch 2.8.0, Transformers 4.57.1 and vLLM 0.11.0. Use the GRM checkpoint below with this dependency combination.

### 2. Download the GRM checkpoint

Use [Robo-Dopamine-GRM-2.0-8B-Preview](https://huggingface.co/tanhuajie2001/Robo-Dopamine-GRM-2.0-8B-Preview). The command pins a revision and downloads the complete directory, including weight shards, configuration, tokenizer and image processor resources. See the [Hugging Face download guide](https://huggingface.co/docs/huggingface_hub/guides/download).

```bash
/path/to/envs/progress/bin/python - <<'PY'
from huggingface_hub import snapshot_download
snapshot_download(
    repo_id="tanhuajie2001/Robo-Dopamine-GRM-2.0-8B-Preview",
    revision="6521e2661c265b4c5561fd21fa326a975b323718",
    local_dir="/path/to/models/grm",
)
PY
```

To use Hugging Face Mirror, first set `export HF_ENDPOINT=https://hf-mirror.com` in the same terminal, keeping the model ID and revision unchanged. This example uses a standalone model directory; an existing complete checkpoint can also be used. Check model provenance and licensing against its model card. Framework packages do not contain weights.

### 3. Prepare data and the complete robot configuration

Copy the [complete dual-arm configuration example](../../../../../../configs/robots/progress_example.yaml), adapt it to your recording and save it as `/path/to/robot-progress.yaml`. Fill in channels, units and calibration for your recording. When adapting an existing robot configuration, retain its channel declarations and add the relevant algorithm settings.

The example expects one episode directory containing `trajectory.json`, `head_rgb.mp4`, `left_rgb.mp4` and `right_rgb.mp4`. JSON has the shape `{"data": [...]}` with these fields in each row:

| Field | Meaning and shape |
|---|---|
| `timestamp` | Recorded acquisition seconds, paired through the declared video-frame mapping |
| `left_gripper` / `right_gripper` | Scalar opening distance in cm, increasing as the gripper opens |
| `left_effort` / `right_effort` | Confirmed joint-current arrays in A; the example explicitly uses whole-array RMS as a load proxy |
| `left_xyz` / `right_xyz` | End-effector feedback `[x, y, z]` in m, each in its own fixed coordinate frame |

Use `video_frame_time: rows` only when the recording protocol explicitly pairs every video frame with a row. For other formats or sampling rates, retain the relevant reader/robot source-time and clock mappings. Original image sequences are also supported without video encoding.

The configuration provides both arms' complete `physical_signals`: gripper position, arm load, an explicit hand-load proxy and end-effector position. Replace fields, units, opening direction and confirmation references with actual recording information. Declare `joint_effort` units according to the recording protocol. For torque, declare `unit: N*m` and `quantity: torque`, and explicitly supply both applicable torque thresholds; ampere thresholds do not transfer automatically.

The two example intervals `[0, 100)` and `[100, 200)` illustrate the format only. Replace them and the task descriptions with the episode's actual annotations. Views and physical evidence must cover the evaluation range. Complete attribution requires recorded feedback from both arms.

Use your own episode for this example. The repository provides configuration templates and commands; supply the images, signals and calibration described above.

### 4. Check the input and run

```bash
edc robot check --robot /path/to/robot-progress.yaml --data /path/to/episode
edc run /path/to/episode \
  --robot /path/to/robot-progress.yaml \
  --algorithm Progress_Stagnation_Attribution \
  --output /path/to/new-results
```

`robot check` checks access to the configured channels. `edc run` automatically executes the algorithm in the environment selected by `python`.

### 5. Verify the complete result

Open `report.html` at the output root and use `catalog.json` to locate records and evidence. A complete run requires record `status: completed`, native `assessment_complete: true`, and `components.segmentation`, `visual` and `physical` all marked `completed`. For this example, `filter` is `not_requested` because v8 was not selected.

Native outputs include per-subtask progress and model responses, `progress_chart.png`, `evaluation_summary.json`, `attribution_result.json` and `attribution_report.txt`. The attribution report links each candidate event to source frames/times, physical conclusions and supporting evidence.

When inputs or calibration are insufficient, results retain completed components and list missing requirements. Set `export_video: true` to generate review videos. Normal completion clears the run’s input-image cache while retaining source mappings and evidence.


### X1 Pro pour-tea example with non-G grippers

The [complete X1 Pro configuration](../../../../../../configs/robots/x1pro_progress_example.yaml) uses `faceImg`, `leftImg`, `rightImg` and JSON fields `timestamp`, `follow_left/right_gripper`, `follow_left/right_joint_effort`, `follow_left/right_position`. Both grippers record centimetres, increasing when opening. Effort is declared as N·m under this example's capture contract, using all seven values' RMS as a proxy with fixed change thresholds of 0.3/0.2 N·m. These declarations do not apply to every X1 Pro gripper or export format.

Intervals come from human annotations for `pourtea_lzy_0720@MASTER_SLAVE_MODE@2026_07_20_10_55_07`: original step 1 is `[332, 908)` for grasping the kettle; original step 5 is `[2808, 4337)` for grasping the teapot and pouring into the first cup. The assessment covers these two subtask intervals. Native `subtask_0`/`subtask_1` names follow the selected order; original step IDs and intervals remain in `components.segmentation.intervals`. Keep the original JSON and three named MP4s in the episode directory. `video_frame_time: rows` declares the recording protocol's explicit row/frame correspondence. For another episode, replace annotations and signal declarations with applicable information.

```bash
cp configs/robots/x1pro_progress_example.yaml /path/to/robot-progress.yaml
# Edit local model and python paths; other recordings also need their own metadata/subtasks.
edc robot check --robot /path/to/robot-progress.yaml --data /path/to/pourtea-episode
edc run /path/to/pourtea-episode \
  --robot /path/to/robot-progress.yaml \
  --algorithm Progress_Stagnation_Attribution \
  --output /path/to/results/progress
```

Supply the example episode locally. Open `attribution_report.txt`, inspect images at the listed source frames/times, and review attribution alongside gripper opening and load changes. Seven-value RMS reflects both arm motion and grasp load.


## Progress and stagnation

EDC supplies original RGB images from three channels: `views` binds `cam_high`, `cam_left_wrist` and `cam_right_wrist`. `Episode.iter_frames()` reads stored images or decodes video. GRM consumes the same reference and before/after image sets for either storage type; only requested original images are cached as PNG. `frame_interval: 10` samples every ten reference frames, independently of playback rate.

`cam_high` is the reference sequence. Explicit row mappings take priority; otherwise images are paired by nearest time on a shared or explicitly mapped clock, preferring the earlier frame on ties. Different rates, frame counts and variable playback rates are supported. Out-of-coverage positions are recorded as missing. `input-mapping.json` stores episode IDs, selectors, channels, source indices, source/container/playback times, pairing basis, offsets and coverage. Workflow runs also retain upstream quality-release records and data fingerprints.

Native outputs retain the `subtask_<index>_<timestamp>/pred_vllm.json` layout and raw model responses, combined `pred_vllm.json`, `evaluation_summary.json`, `progress_chart.png` and `assessment_report.txt`. `attribution_result.json` and `attribution_report.txt` link each visual candidate to its subtask, original frames, source seconds, physical conclusion and missing evidence. Task progress curves are evaluated separately so a new task's reset is not used as evidence of an earlier task's regression.

`export_video` defaults to `false`. Set it to `true` to generate per-subtask and overall `reward_vis.mp4`, with left-wrist/head/right-wrist images and hop/progress plots. Playback shows sampled observations at 4 FPS; changing `frame_interval` changes the selected images and video length, not this display rate. Images correspond to `input_after_frame_index`. `visualization.json` records export status. Export failure preserves intermediate results and images.

`keep_frame_cache` defaults to `false`. After normal processing, including an incomplete physical assessment, EDC removes only this run's cached input PNGs; original data, plots and exported videos remain. `input-mapping.json` keeps source indices, selectors, RGB hashes and `edc-frame:` references so the images can be located again. Set it to `true` to retain cached images. Inference, attribution or export exceptions retain the cache for investigation. Stagnation durations require reliable source time.

Required parameters are `model`, `task`, `physical_signals`, and exactly one of `subtasks` or `segmentation`. Each explicit subtask has `step`, `query`, and either:

- `clip_start_sec` / `clip_end_sec`: legacy clip seconds. Optional `subtask_time_basis: playback|source` selects the axis. Without it, native video playback seconds are used when available, otherwise recorded source seconds, relative to the first frame. The actual choice is saved.
- `clip_start_frame` / `clip_end_frame`: a half-open original reference interval `[start, end)`. Use this when images have order but no reliable seconds. Choose either frame or second bounds.

This configuration evaluates visual progress over the first 100 reference frames. Use the dual-arm example above for physical attribution:

~~~yaml
views: {cam_high: head_rgb, cam_left_wrist: left_rgb, cam_right_wrist: right_rgb}
model: /path/to/local-grm
python: /path/to/model-environment/bin/python
task: pick and place
physical_signals: {}
frame_interval: 10
subtasks:
  - {step: 0, query: pick and place, clip_start_frame: 0, clip_end_frame: 100}
filter_policy: none
~~~

Paths and channel names above are placeholders. For `edc run`, place algorithm parameters under `checks.Progress_Stagnation_Attribution` in a robot YAML, or use the workflow stage's `params` mapping. Example command:

~~~bash
edc run /path/to/data --robot /path/to/robot-with-progress.yaml --algorithm Progress_Stagnation_Attribution --output /path/to/new-results
~~~

Source time drives stagnation duration, velocity and physical event windows. Ordered images also support visual progress. The deprecated `max_frame_gap_sec` parameter is ignored with a warning. Sampling quality is checked in the quality stage.

Physical bindings use left/right → role → configuration: channel, field, feedback semantics, optional unit conversion, max_gap_sec and indices. Roles are hand_position, hand_load, arm_load, ee_position, arm_velocity and joint_position. Robot declarations for auxiliary signals accept explicit quantity, source_kind, calibration_status: confirmed and calibration_reference; unknown units remain unknown. Available signals survive another role's failure. End-effector positions are converted to metres through EDC; interpolation limits are not camera frame-rate quality gates.

Choose one gripper mode and confirm its semantics, units and calibration in the robot configuration:

- `grip_mode: references` (default): supply `open_reference` and `closed_reference`.
- `grip_mode: native_relative`: supply `opening_direction` and `direction_reference`; use the original scalar percentile/hysteresis rule with the declared scale and 0.01 floor.

To use arm load as a hand-load proxy, set `hand_load: {proxy_of: arm_load, reference: <applicability-evidence>}`. Results retain the proxy identity and signal sources. Declare `joint_effort` units according to the recording protocol.

Current inputs use RMS with default `load_rules: {unit: A, close_delta: 0.3, stagnation_empty_delta: 0.2}` for before/after-close and stagnation empty-grasp changes. The algorithm computes gripper percentiles, load baseline, standard deviation and spike thresholds. Choose either legacy `delta_threshold` or `load_rules`; results retain the scale, effective rules and before/after-close load.

`evidence_policy` defaults to `confirmed_only`. Choose `allow_provisional` for conditional attribution using `pending` gripper/load signals. Units, quantity, feedback identity, clock, `calibration_reference` and explicit subtask intervals are still required. This mode retains original metadata and per-candidate `provisional` markers with `assessment_complete: false`; it supports regression/stagnation attribution.

Declared joint torque in `N*m` is also supported with explicit `load_rules.unit: N*m`, `close_delta` and `stagnation_empty_delta`, plus signal `quantity: torque`. Applicable methods/operators must supply both thresholds; current defaults never transfer to torque. RMS retains torque values without a motor-constant conversion to current. Historical `cur_*` fields remain for compatibility; `load_rules` and `load_sources` specify their actual quantity and units. The torque branch runs regression/stagnation attribution only; it does not enable uncalibrated proactive scans or the current-based `training_filter_v8` rules.

`filter_policy` defaults to `none`. Explicit `training_filter_v8` produces suggestions without deletion, trimming or training. Proactive scanning requires verified native-rule mappings in hand position/load `v8_native_scale`: scale, offset, reference, verified: true. Time windows use source seconds; sample-count recovery rules and numerical thresholds retain their meanings. Failed attempts, later recovery, versions, intervals and raw responses are preserved. Recovery does not erase failure; a failed interval stops before the next gripper action.

Gemini segmentation requires method: gemini, model, api_key_env, allow_remote_upload: true, description, task subtasks. EDC creates dedicated 30 FPS presentation videos using source time, preserving observed duration to encoding resolution and saving `segmentation-video/video-mapping.json`. Feature plots and event logs use the same source-relative display axis. Returned intervals map back to original reference frames and source seconds. Presentation videos are encoded at 30 FPS. Both arms need calibrated openness, metre positions, ampere loads, radian joints and explicit segmentation scales. `allow_remote_upload` controls upload authorization; segmentation status records missing inputs.

Results record segmentation, visual assessment, physical attribution and filtering status separately. `assessment_complete: true` means all selected branches completed; missing time, signals, calibration or coverage are listed alongside available results. Workflows use this field to determine completion. Source, configuration and model fingerprints are saved before initialization. After an exception, existing images and intermediate results remain accessible through `catalog.json`. Source and hop times are relative to the first frame, with original frame mappings retained.

## HTML result report

`edc run` writes a compact `report.html`: algorithm, object, native score, judgment, execution status, a short reason and detailed-result links. Pass/fail judgments come from the method; scores without pass thresholds have no assigned judgment, and insufficient evidence remains incomplete. Plots, heatmaps, videos and candidate details stay in the native output rather than expanding in HTML. Reports do not generate extra videos. `catalog.json` links each run's HTML; `--no-html` disables HTML while retaining JSON and evidence. Share the full output directory to preserve relative links.
