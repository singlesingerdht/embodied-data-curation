# Task Value

[简体中文](VALUE_ALGORITHMS.zh-CN.md) · [Run algorithms](../how-to/RUN_AND_SELECT.md) · [Integration](../how-to/ALGORITHM_INTEGRATION.md)

The `task_value` layer contains initial placement assessment, initial state distribution, progress and stagnation attribution, and hand intervention detection. Select each method by ID to obtain its distributions, scores or events and their supporting evidence.

| Algorithm | Purpose | Main results |
|---|---|---|
| [Initial placement](#initial-placement) | Check initial object positions against the SOP nine-grid layout | Position differences, verdicts and first-frame evidence |
| [Initial-state distribution](#initial-state-distribution) | Measure initial object positions across episodes | Distribution scores, entropy, valid ratios and heatmaps |
| [Progress attribution](#progress-attribution) | Analyze regressions and stagnation using images and physical feedback | Subtask progress curves, attribution and event evidence |
| [Hand intervention](#hand-intervention) | Locate hands entering the workspace or touching and moving objects | Intervention events, verdicts and evidence sheets |

## Installation and execution

Prepare the selected algorithm’s environment and weights using [model environments](MODEL_ENVIRONMENTS.md). Distribution and progress select their model environment through `python`; placement and hand intervention use that environment’s `edc`. Install the same EDC version in each environment.

| Method | Separate requirements |
|---|---|
| Initial placement | Torch, SAM3, local SAM3 weights (CPU by default); a Qwen vision-language model confirms candidates and translates new SOP object names, through an OpenAI-compatible API by default |
| Initial distribution | SAM3, Torch, TorchVision, Pillow, local SAM3 |
| GRM | Torch, Transformers, vLLM, OpenCV, MoviePy, Matplotlib, local GRM; google-genai for automatic segmentation |
| Hand intervention | A Qwen vision-language model, through an OpenAI-compatible API by default; or local Qwen3-VL weights (shared with initial placement, loaded once per run) |

Each algorithm’s `SOURCE.json` records method origins, file hashes and license status. Model and data use follows their respective source licenses.

Paths below are **example placeholders**. Compile robot cards first; full profiles work directly. See the [Python API](../how-to/RUN_AND_SELECT.md#python-api).

~~~python
from pathlib import Path
import yaml
import edc
profile = yaml.safe_load(Path('/path/to/profile.yaml').read_text())
algorithm_id = 'Initial_State_Distribution'
parameters = yaml.safe_load(Path('/path/to/algorithm-params.yaml').read_text())
with edc.open_dataset('/path/to/dataset', profile=profile) as dataset:
    recommendation = edc.recommend(dataset, params={algorithm_id: parameters})
    result = edc.run(dataset, output='/path/to/new-results',
        algorithm_ids=[algorithm_id], params={algorithm_id: parameters})
~~~

Follow each AlgorithmSpec.parameter_schema; recommendation and execution must share effective parameters.

<a id="initial-state-distribution"></a>
## Initial-state distribution

Algorithm ID: `Initial_State_Distribution`.

### Install the worker and download SAM3

Run these commands from the framework source directory, replacing every `/path/to/...` with an absolute local path. The main environment needs Python 3.10 or later; the worker needs Linux x86_64 and Python 3.12 and runs on CPU by default. Build one EDC wheel for both environments:

```bash
python -m pip install build
python -m build --wheel --outdir /path/to/edc-dist
python -m pip install '/path/to/edc-dist/embodied_data_curation-0.3.0a2-py3-none-any.whl[formats,initial-state]'
```

Build a wheel from a pinned revision of the [official SAM3 source](https://github.com/facebookresearch/sam3). Keep this source and its weights outside the EDC repository:

```bash
git clone https://github.com/facebookresearch/sam3.git /path/to/sam3-source
git -C /path/to/sam3-source checkout 8f0b7f4d4e7eda2ed606ebde6702c93359ad01da
python -m pip wheel --no-deps /path/to/sam3-source --wheel-dir /path/to/source-wheels

edc env create vision --with initial-state \
  --python /path/to/python3.12 \
  --venv /path/to/envs/initial-state \
  --edc-wheel /path/to/edc-dist/embodied_data_curation-0.3.0a2-py3-none-any.whl \
  --source sam3=/path/to/source-wheels/sam3-0.1.0-py3-none-any.whl
edc env check --venv /path/to/envs/initial-state --imports
```

The recipe pins Torch 2.8.0, TorchVision 0.23.0, Transformers 4.57.1 and NumPy 1.26.4. A new worker can include both `--with progress --with initial-state`; point both algorithms' `python` settings at that worker. The base installation contains no model libraries or weights.

Request access and accept the applicable terms on the [facebook/sam3 model page](https://huggingface.co/facebook/sam3), then log in and download the checkpoint. This implementation uses native `sam3.pt`, not the Transformers `model.safetensors` file:

```bash
/path/to/envs/initial-state/bin/hf auth login
/path/to/envs/initial-state/bin/python - <<'PYTHON'
from huggingface_hub import hf_hub_download
hf_hub_download(
    repo_id="facebook/sam3",
    filename="sam3.pt",
    revision="3c879f39826c281e95690f02c7821c4de09afae7",
    local_dir="/path/to/models/sam3",
)
PYTHON
```

For Hugging Face Mirror, first set `export HF_ENDPOINT=https://hf-mirror.com` in the download terminal; access requirements still apply. Existing complete local weights can be reused. The selected `sam3.pt` has SHA-256 `9999e2341ceef5e136daa386eecb55cb414446a00ac2b55eb2dfd2f7c3cf8c9e`; check it with `sha256sum /path/to/models/sam3/sam3.pt`.

Use CUDA for SAM3; some upstream CPU paths still create CUDA tensors. Optional spatial geometry requires actual calibration. Depth is unnecessary for a 2D run.

### Inputs and parameters

EDC reads the selected initial RGB frame from each episode through `Episode.iter_frames()`. Images and decodable videos are supported sources. The 2D method requires no fixed FPS, three-view synchronization or physical signals. Confirm that the selected episodes share a comparable camera and scene.

Merge this `checks` section into a robot YAML suited to the dataset, retaining its data and camera mappings. All `/path/to/...` values are placeholders; replace `faceImg` with the actual channel name.

```yaml
checks:
  Initial_State_Distribution:
    channel: faceImg
    checkpoint: /path/to/sam3.pt
    comparison_space: fixed_camera_same_workspace
    objects:
      - name: cup
        prompt: cup
        confidence_threshold: 0.5
    python: /path/to/sam3-env/bin/python
    device: cpu
    frame_index: 0
    grid_size: 8
```

The model environment needs SAM3, Torch, TorchVision, Pillow and the exact same EDC method source as the calling environment. Omit `python` to use the current interpreter.

```bash
edc algorithms
edc run /path/to/dataset \
  --robot /path/to/robot-initial-state.yaml \
  --algorithm Initial_State_Distribution \
  --output /path/to/results/initial-state
```

By default, the method aggregates all selected dataset episodes. `--episode 0` selects only the first episode for a single-episode check. Use the dataset’s selected episodes to assess their distribution. Multiple object instances within one frame also contribute to the distribution.

### Complete example: initial cup positions across episodes

Copy the [initial-state configuration](../../configs/robots/initial_state_example.yaml) from the source repository and set `checkpoint`, `python` and the camera channel. Select episodes with comparable viewpoints and workspaces, explicitly listing them in `dataset.yaml` at the dataset root:

```yaml
schema_version: 1
id: initial_cup_example
episodes:
  - {id: episode_a, path: episode_a, format: episode}
  - {id: episode_b, path: episode_b, format: episode}
```

This illustrates the layout; replace `episode_a`/`episode_b` with stable episode IDs and relative paths. Each episode directory contains its original JSON recording and `faceImg.mp4`; video frame 0 is used. Users supply their data; the repository provides configuration and instructions. Retain existing supported collection metadata rather than redefining episode boundaries.

```bash
cp configs/robots/initial_state_example.yaml /path/to/robot-initial-state.yaml
# Edit model/interpreter paths and the scene group in that copy, then run:
edc robot check --robot /path/to/robot-initial-state.yaml --data /path/to/dataset
edc run /path/to/dataset \
  --robot /path/to/robot-initial-state.yaml \
  --algorithm Initial_State_Distribution \
  --output /path/to/results/initial-state
```

Open `report.html` for the native score and follow `catalog.json` to detections, heatmaps and statistics. Check source episode counts, extraction errors, per-category valid ratios and boxes. Record `status: completed` together with native `assessment_complete: true` establishes complete evaluation of the selected 2D scope. The valid ratio is zero when no targets are detected.

Scores are `100 × normalized_entropy × valid_episode_ratio`, with **no default pass threshold**. Small samples describe only their selected distribution, not overall coverage adequacy; viewpoint shifts also change image-grid positions. Instances count separately: `cup` does not identify individual cups across episodes. Inspect detections first: a broad `teapot` prompt may include both a ceramic teapot and a metal kettle. Clarify the target prompt and rerun before using mixed-category scores for collection decisions.

### Outputs and failures

Find the run through `catalog.json` in the output directory. `_runs/<run_id>/Initial_State_Distribution/records.jsonl` contains the `edc_record_v1` record; native evidence is under that algorithm's `artifacts/dataset/` directory:

| File | Contents |
|---|---|
| `initial_state_detections.json` | Per-episode boxes, confidence, centroids and frame sources |
| `distribution_summary.json` | Grid distribution, entropy, valid-episode ratio and native scores |
| `*-initial.png`, `*-probability.png` | Initial input images and category probability heatmaps |
| `input-mapping.json` | Episode, channel and frame mappings in isolated worker mode |
| `provenance.json`, `config.json` | Model/method provenance and effective configuration |
| `domain-errors.json`, `spatial-errors.json` | Extraction and spatial errors after computation begins |

Check each record's `status` and reason. Missing models/dependencies, unavailable channels and out-of-range frame requests are preflight diagnostics. Decode or detection failures retain existing evidence and record failure. No detections is distinct from unreadable input; the original episode count remains in the denominator. A preflight failure may have no model provenance file. Once execution begins, provenance is saved before model initialization.


~~~yaml
channel: head_rgb
checkpoint: /path/to/sam3.pt
comparison_space: fixed_camera_same_workspace
objects:
  - name: cup
    prompt: cup
    confidence_threshold: 0.5
frame_index: 0
grid_size: 8
device: cpu
~~~

`comparison_space` identifies comparable camera/scene groups. Each category scores `100 × normalized_entropy × valid_episode_ratio`; the total is the category mean. The valid-ratio denominator includes all selected episodes. Results retain detections, grid probabilities, entropy, heatmaps, source frames, selectors and read/processing errors.

### Optional spatial state

Explicit spatial parameters enable geometry independently of the **2D score**:

~~~yaml
spatial:
  source: sensor_depth  # or monocular_estimate, additionally requiring local model
  unit: m              # explicit m or mm
  registered_to_rgb: true
  registration_id: calibrated_camera_pair
  intrinsics: {fx: 500, fy: 500, cx: 320, cy: 240}
  episodes:
    stable_episode_id:
      path: /path/to/registered-depth.npy
      rgb_frame_index: 0
      depth_source_index: 0
      correspondence_evidence: verified_capture_mapping
~~~

Provide actual camera intrinsics, depth units and RGB/depth registration. The depth map must match RGB pixels. Outputs include camera coordinates, plane quality, object heights and depth origin; monocular estimates also record the model fingerprint. Depth or plane failures preserve 2D results and record spatial-branch errors.

<a id="progress-attribution"></a>
## Progress and stagnation

Algorithm ID: `Progress_Stagnation_Attribution`.

### Setup and execution

This example uses annotated subtasks to compute GRM progress and attribute events using physical feedback. Prepare three camera views, subtask intervals, aligned source times, and both arms’ gripper opening, load and end-effector feedback.

#### 1. Install matching framework and worker versions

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

#### 2. Download the GRM checkpoint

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

#### 3. Prepare data and the complete robot configuration

Copy the [complete dual-arm configuration example](../../configs/robots/progress_example.yaml), adapt it to your recording and save it as `/path/to/robot-progress.yaml`. Fill in channels, units and calibration for your recording. When adapting an existing robot configuration, retain its channel declarations and add the relevant algorithm settings.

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

#### 4. Check the input and run

```bash
edc robot check --robot /path/to/robot-progress.yaml --data /path/to/episode
edc run /path/to/episode \
  --robot /path/to/robot-progress.yaml \
  --algorithm Progress_Stagnation_Attribution \
  --output /path/to/new-results
```

`robot check` checks access to the configured channels. `edc run` automatically executes the algorithm in the environment selected by `python`.

#### 5. Read the results

Open `report.html` at the output root and use `catalog.json` to locate records and evidence. A complete run requires record `status: completed`, native `assessment_complete: true`, and `components.segmentation`, `visual` and `physical` all marked `completed`. For this example, `filter` is `not_requested` because v8 was not selected.

Native outputs include per-subtask progress and model responses, `progress_chart.png`, `evaluation_summary.json`, `attribution_result.json` and `attribution_report.txt`. The attribution report links each candidate event to source frames/times, physical conclusions and supporting evidence.

When inputs or calibration are insufficient, results retain completed components and list missing requirements. Set `export_video: true` to generate review videos. Normal completion clears the run’s input-image cache while retaining source mappings and evidence.


### X1 Pro pour-tea example with non-G grippers

The [complete X1 Pro configuration](../../configs/robots/x1pro_progress_example.yaml) uses `faceImg`, `leftImg`, `rightImg` and JSON fields `timestamp`, `follow_left/right_gripper`, `follow_left/right_joint_effort`, `follow_left/right_position`. Both grippers record centimetres, increasing when opening. Effort is declared as N·m under this example's capture contract, using all seven values' RMS as a proxy with fixed change thresholds of 0.3/0.2 N·m. These declarations do not apply to every X1 Pro gripper or export format.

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


### Frame inputs and parameters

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

## Evidence and failure

EDC records execution status, native results and evidence manifests in `edc_record_v1`; `catalog.json` indexes the files. Dataset results normally use `artifacts/dataset/`; episode locations are listed in the manifest. All four algorithms write parameters, source/model hashes, dependencies and origins to `provenance.json` before initialization. A provenance-write failure stops execution; other execution errors retain existing evidence and diagnostics.

## HTML result report

`edc run` writes a compact `report.html`: algorithm, object, native score, judgment, execution status, a short reason and detailed-result links. Pass/fail judgments come from the method; scores without pass thresholds have no assigned judgment, and insufficient evidence remains incomplete. Plots, heatmaps, videos and candidate details stay in the native output rather than expanding in HTML. Reports do not generate extra videos. `catalog.json` links each run's HTML; `--no-html` disables HTML while retaining JSON and evidence. Share the full output directory to preserve relative links.

<a id="initial-placement"></a>
## Initial placement assessment

Algorithm ID: `Initial_Placement_Assessment`.

Checks whether the objects named in the SOP sit in their SOP nine-grid cells in the first frame (S08) and whether the object matching each description is unique (S19). SAM3 finds and segments table, tablecloth and desk and merges them, and point prompts between the arms fill the rest; the far and side edges are fitted (a hidden side is mirrored about the image centre), near_y supplies the off-screen near edge and the rectified table is split 3×3. SAM3 candidates are confirmed by the Qwen model in one call; the matched box's bottom centre more than max_off (default 0.55) cells from the SOP cell gives SALVAGE (rewrite the SOP placement record to the observed cells), otherwise PASS; no table found gives NEEDS_REVIEW. There is no absence check: objects not found are not judged. Flat/large objects and duplicate names are not position-judged. Two or more matched candidates give an S19 FAIL.

SOP requirements come from dataset metadata `diversity`, else from `sop_topic` (default `/diversity_data`) in the source MCAP. The packaged `object_names.json` is read-only; new translations are saved in the run’s `object-names.json`. See the [algorithm README](../../src/edc/algorithms/task_value/algorithms/Initial_Placement_Assessment/README.md) for parameters, outputs and limitations.

Add these `checks` to a robot YAML already adapted to your data, replacing model paths and camera names while retaining channel and time declarations. Follow the [scene model guide](../how-to/SCENE_MODELS.md) for installation and weight downloads. This method runs in the environment executing `edc`, which needs the matching EDC version, SAM3, Torch and image-reading dependencies.

```yaml
checks:
  Initial_Placement_Assessment:
    channel: rgb/head
    sam3: /path/to/models/sam3.pt
    model: api:qwen4-35b-a3b  # Confirms candidates and translates new SOP object names; set OPENAI_BASE_URL and OPENAI_API_KEY
    sop_topic: /diversity_data
    near_y: 1.10
    spread: 1.25
```

```bash
edc run /path/to/episode.mcap \
  --robot /path/to/robot-scene.yaml \
  --algorithm Initial_Placement_Assessment \
  --output /path/to/results/initial-placement
```

Follow `catalog.json` to the episode's `result.json` and `initial_frame.jpg`. Results include `verdict`, `reason`, `assessment_complete`, `sop_diversity` and, for detected objects included in comparison, `sop_cell`, `actual_cell`, `cells_off`, `score` and `box`. The object `score` is detection confidence; `cells_off` describes positional displacement. A missing table, missing required objects, skipped objects or unsupported cells leaves assessment incomplete; confirmed placement mismatches remain SALVAGE. `coverage` lists checked and unresolved objects. Missing SOP requirements produce a missing-input diagnostic. Recheck `near_y` and `spread` when the camera or table changes, and inspect which objects were left unjudged.

<a id="hand-intervention"></a>
## Hand intervention detection

Algorithm ID: `Hand_Intervention`.

Checks whether a human hand/arm newly enters the task workspace, or touches or moves a task object, in any configured view. Twelve-second windows of per-view contact sheets go to a Qwen vision-language model (an OpenAI-compatible API by default) for candidates; merged candidates are reviewed with denser frames as confirmed, needs_review or rejected. Any confirmed event gives FAIL; only needs-review events, or a window without a valid model answer, give NEEDS_REVIEW. No depth, intrinsics or arm calibration is needed.

This method checks human hand intervention only; it does not assess collisions, spills or falling lids. See the [algorithm README](../../src/edc/algorithms/task_value/algorithms/Hand_Intervention/README.md) for parameters, outputs and limitations.

Use an EDC environment with the `scene` model dependencies installed, and configure actual camera channels and the local model in your robot YAML:

```yaml
checks:
  Hand_Intervention:
    views: {head: rgb/head, left_wrist: rgb/wrist/left, right_wrist: rgb/wrist/right}
    model: api:qwen4-35b-a3b  # Set OPENAI_BASE_URL and OPENAI_API_KEY; or a local Qwen3-VL directory
    task: Place the cup in its designated position  # Omit to read task_topic
    task_topic: /instruction_data
    window_seconds: 12
    scan_fps: 2
    review_fps: 4
```

```bash
edc run /path/to/episode.mcap \
  --robot /path/to/robot-scene.yaml \
  --algorithm Hand_Intervention \
  --output /path/to/results/hand-intervention
```

`scan_fps` and `review_fps` control model sampling density, not the required frame rate of the recording. `Episode.iter_frames()` supplies images; inputs need usable timestamps, and joint multi-view use requires a common clock or explicit mapping. Missing configured views are skipped and listed in `missing_views` and the reason; they leave the assessment incomplete, as do incomparable clocks or uncovered intervals. Scans cover the full comparable time range instead of truncating to the shortest view. `input-mapping.json` preserves source frames, timestamps and coverage.

`result.json` contains the episode's `verdict`, `reason`, `assessment_complete`, `events`, `scan_failures` and views used. Events include start/end seconds, `confirmed`/`needs_review`/`rejected`, objects and visual evidence. Contact sheets for non-rejected events are saved as `eventNN_K.jpg`. `scan-responses.json`, `scan-results.json` and `review-results.json` retain raw answers and events. An invalid scan or review answer makes `assessment_complete` false while retaining available events and evidence. Find these files through `catalog.json` and the concise conclusion in `report.html`; review background people, occlusion and uncertain contact against the contact sheets.

<a id="sobol-coverage"></a>
## Sobol coverage planning (optional local plugin)

`edc__Initial_State_Coverage` is a separately distributed `task_value` plugin. After obtaining its source, install it in the environment running EDC:

```bash
python -m pip install --no-deps /path/to/local-coverage-plugin
edc algorithms
```

Inputs include initial images, SOP-permitted placement regions, camera calibration, a reference episode and explicit object bindings. Model extraction additionally needs SAM3/depth models and their dependencies. `operation: prepare` creates a configuration page, `recommend` proposes collection layouts, and `compare` compares collected layouts with suggestions. Real-robot mode uses Sobol candidates; simulation mode uses uniform random sampling, then selects suggestions by coverage distance. Configuration, observed layouts, candidates/suggestions and preview pages are discoverable through `catalog.json`.

Select this plugin with workflow `kind: task_value`. Its outputs plan additional placements; use `Initial_State_Distribution` to assess newly recorded episodes. Consult the plugin’s documentation for provenance and licensing.
