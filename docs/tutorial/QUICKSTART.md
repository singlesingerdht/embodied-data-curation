# Quick Start

[Home](../../README.md) · [简体中文](QUICKSTART.zh-CN.md)

This is a tutorial: follow the steps in order to produce the first report. Complete descriptions of fields, parameters, and decision rules are in the [reference](../reference/index.en.md); task-oriented procedures are in the [how-to guides](../how-to/index.en.md).

Use the public Hugging Face demo dataset **[`denght/edc-x1pro-cabinet-quality-demo`](https://huggingface.co/datasets/denght/edc-x1pro-cabinet-quality-demo)** (823 real Quanta X1 Pro dual-arm MCAP episodes across five tabletop cabinet-retrieval SOP tasks, CC BY-NC 4.0) to prepare data, inspect recommendations, execute checks, view results, and export selected recordings. Replace local paths as needed; keep configuration separate from raw data.

## 1. Install

```bash
cd /path/to/embodied-data-curation
python -m venv .venv
source .venv/bin/activate
pip install '.[formats]' huggingface_hub
```

Python ≥3.10 is required. `pip install .` installs the lightweight core; `formats` supplies format readers and CPU dependencies; `huggingface_hub` provides the `hf` CLI for downloading the public demo dataset. The official LeRobot backend additionally needs Python ≥3.12 and `pip install '.[lerobot]'`. Video-container checks require available `ffmpeg`/`ffprobe` executables.

<a id="data"></a>
## 2. Prepare data

Download a single sample episode (~53.1 MB) plus the dataset scripts and checksums from Hugging Face:

```bash
DEMO_DIR=./edc-x1pro-cabinet-quality-demo

hf download denght/edc-x1pro-cabinet-quality-demo \
  --repo-type dataset --local-dir "$DEMO_DIR" \
  --include 'data/cabinet_tape_measure_D-A/cabinet_tape_measure_D-A_2026_11_14_16_41_01/*' \
  --include 'examples/*' \
  --include 'manifest.jsonl' --include 'dataset_info.json' --include 'SHA256SUMS'

# Verify integrity of downloaded files
(cd "$DEMO_DIR" && sha256sum --check --ignore-missing SHA256SUMS)

# Inspect raw channels inside the MCAP recording
python examples/quickstart/list_inputs.py \
  "$DEMO_DIR/data/cabinet_tape_measure_D-A/cabinet_tape_measure_D-A_2026_11_14_16_41_01/cabinet_tape_measure_D-A_2026_11_14_16_41_01.mcap"
```

To download one full task (e.g. `cabinet_tape_measure_D-A`, 170 episodes) replace the first `--include` with `--include 'data/cabinet_tape_measure_D-A/*'`; omit all `--include` flags to download all 823 episodes (~39 GB across `cabinet_tape_measure_D-A`, `cabinet_screwdriver_D-B`, `cabinet_bandage_D-C`, `cabinet_flashlight_D-A`, and `cabinet_parts_box_D-B`).

| Item | Sample episode |
|---|---|
| Public dataset | [`denght/edc-x1pro-cabinet-quality-demo`](https://huggingface.co/datasets/denght/edc-x1pro-cabinet-quality-demo) (CC BY-NC 4.0) |
| Episode ID | `cabinet_tape_measure_D-A_2026_11_14_16_41_01` (SOP01, side-hinged door `D-A`, red hard-shell tape measure) |
| Robot / input | Quanta X1 Pro, six joints per arm; one ROS 2 MCAP recording + `metadata.yaml` |
| Size / duration | 53,109,970 bytes (~53.1 MB); approximately 25.09 seconds (125,357 messages) |
| Cameras | Head, chest, left/right wrist RGB, plus head depth |
| Numeric data | Arm joint/end-effector feedback, master commands, gripper, head, and lift states |
| Base configuration | [`configs/robots/x1pro_mcap.yaml`](../../configs/robots/x1pro_mcap.yaml) |
| Source SHA-256 | `621e52ec12b094741682add25edf1400ca688f1ab3a4299c30f3568f94468bc8` |

Confirmed joint positions in `rad`, velocities in `rad/s`, and end-effector XYZ in `m` are retained. Unknown physical quantities (such as gripper and effort units) remain explicitly marked `unknown`.

## 3. Recommend and execute

Derive a quality-only robot configuration beside `configs/robots/x1pro_mcap.yaml` (retaining all channel mappings, units, clocks, and quality thresholds while omitting task-value model placeholders):

```bash
python "$DEMO_DIR/examples/prepare_quality_config.py" --edc .
```

Inspect algorithm input eligibility:

```bash
EP="$DEMO_DIR/data/cabinet_tape_measure_D-A/cabinet_tape_measure_D-A_2026_11_14_16_41_01/cabinet_tape_measure_D-A_2026_11_14_16_41_01.mcap"

python examples/quickstart/recommend.py "$EP" \
  --robot configs/robots/x1pro_mcap_quality.yaml
```

Run the nine-method CPU quality collection and generate HTML:

```bash
edc batch "$EP" \
  --robot configs/robots/x1pro_mcap_quality.yaml \
  --output ./results/x1pro-sample/report.html \
  --keep ./results/x1pro-sample/details --jobs 1
```

If you downloaded a full task or the entire dataset, use the bundled manifest runner:

```bash
python "$DEMO_DIR/examples/run_quality.py" --dataset "$DEMO_DIR" \
  --task cabinet_tape_measure_D-A \
  --robot configs/robots/x1pro_mcap_quality.yaml \
  --output ./results/x1pro-task/report.html \
  --keep ./results/x1pro-task/details --jobs 4
```

`--keep` is optional and requires a new directory. Select individual methods with `edc run --algorithm ...`; see [Run Algorithms](../how-to/RUN_AND_SELECT.md#selection).

<a id="results"></a>
## 4. View results and export

Open `./results/x1pro-sample/report.html` in a browser. `report.json` contains summary decisions; `details` retains complete outputs, with `catalog.json` locating run records and evidence. You can also open `$DEMO_DIR/examples/report.html` for a pre-generated five-episode sample report covering one episode from each of the five SOP tasks (1 `keep`, 4 `review`).

For the single sample episode `cabinet_tape_measure_D-A_2026_11_14_16_41_01.mcap`, the aggregate judgment is **keep** (`建议保留`), with all 9 quality algorithms completing:

| Algorithm | Result | Summary |
|---|---|---|
| Structure_Check | PASS | Readable structure; notes missing paired `camera_info` for 5 camera streams and unowned `/head/joint_states`, `/lift/joint_states` |
| Numeric_Check | PASS | All 18 checked numeric views pass (unknown-unit fields checked for finiteness only) |
| Action_Smoothness | PASS | Left and right arm holding-period vibration pass (0.09 and 0.17 m/s² vs 1.0 review threshold) |
| Check_Timestamp | PASS | 16 streams average 91.3 against the head camera reference (> 90 pass threshold) |
| Sync_Check | PASS | Common recording-time overlap 25.0 s / 25.1 s (100%) |
| Root_Cause | PASS | No multi-stream interruption or periodic timing anomaly flagged |
| Dedup_Check | PASS | All 15 checked streams report 0 duplicate timestamps |
| Reset_Detection | PASS | Start and end end-effector positions within configured Home tolerance |
| Video_Integrity | PASS | H.264 streams decoded and frame-sampled (notes isolated occluded/blurred frames in wrist views while passing thresholds) |

Export episodes judged `keep` without modifying the original recordings:

```bash
edc regenerate ./results/x1pro-sample/report.json \
  --output ./results/x1pro-selected --mode copy
```

Recommendation, successful execution, and quality passing are distinct. This guide presents a summary; complete records are available in the locally generated report. [Run Algorithms](../how-to/RUN_AND_SELECT.md#results)

## Next steps

- Switch to another dataset: first check fields and configuration with [Data and Robot Configuration](../how-to/DATA_AND_ROBOT.md).
- Run only some checks or change the scope: [Run Algorithms](../how-to/RUN_AND_SELECT.md).
- Look up an algorithm's parameters, rules, and limits: [built-in quality algorithm reference](../reference/ALGORITHMS.md).
