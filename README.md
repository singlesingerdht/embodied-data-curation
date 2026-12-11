# Embodied Data Curation Framework

> **Branches and releases.** `main` is the integration branch used for releases. [`leju-kuavo`](https://github.com/singlesingerdht/embodied-data-curation/tree/leju-kuavo) is an experimental branch for robot data adaptation, algorithm validation, and performance work. Experiments become release features after validation and a pull request into `main`; published versions identify their exact source revision.

**EDC = Embodied Data Curation**. A data curation framework for robot data users and algorithm developers.

[简体中文](README.zh-CN.md) · [EDC · Embodied Data Curation](https://singlesingerdht.github.io/embodied-data-curation/index.en.html) · [Demo Dataset (Hugging Face)](https://huggingface.co/datasets/denght/edc-x1pro-cabinet-quality-demo) · [5-Task Curation Experiment & HTML Reports](https://singlesingerdht.github.io/embodied-data-curation/experiments/X1PRO_CABINET_CURATION.html) · [Quick Start](https://singlesingerdht.github.io/embodied-data-curation/tutorial/QUICKSTART.html) · [Data and Robot Configuration](https://singlesingerdht.github.io/embodied-data-curation/how-to/DATA_AND_ROBOT.html) · [Data Quality](https://singlesingerdht.github.io/embodied-data-curation/reference/ALGORITHMS.html) · [Algorithm Plugins](https://singlesingerdht.github.io/embodied-data-curation/how-to/ALGORITHM_PLUGIN.html)

## Overview

**Take robot data from “usable” to “worth learning from.”** EDC aims to discover the potential of embodied data and curate reliable, valuable datasets for target tasks and policy models.

![EDC vision: let user goals drive how data evolves, through cross-robot reuse, automation, and verifiable choices](docs/assets/framework-overview.png)

**User needs** include the task and success criteria, target policy, quality requirements, and data/computing budget, with expert demonstrations or reliable references where applicable. Users receive quality reports, issue evidence, selected data copies or symlinks, and source manifests. [Needs and deliverables](https://singlesingerdht.github.io/embodied-data-curation/explanation/QUALITY_VALIDATION.html#quality-validation-needs)

- **Data quality | Different robots. One approach to quality checks.** Make data from different robots readable and interpretable by machines, with reusable quality checks.
- **Task value | Turn human understanding into machine learning signals.** Draw on expert demonstrations and task requirements to identify key actions and corrective experience worth learning.
- **Policy value | Connect human goals and machine learning through feedback.** Use goals, reference experience, and model training feedback to identify helpful data, reducing repeated real-robot evaluations during selection.

Across these three levels, the framework pursues two further advantages:

- **Automation | Learn to assess from experience; improve choices through feedback.** Learn assessment criteria from expert demonstrations and use data and training feedback to guide selection, progressively reducing manual assessment, rule adjustment, and method selection. [Mechanisms and research evidence](https://singlesingerdht.github.io/embodied-data-curation/explanation/QUALITY_VALIDATION.html#quality-validation-automation)
- **Evidence | Trace the basis of each choice and test its effects.** Connect selection to quality evidence, task progress, and model learning signals; record processing steps and validate choices with independent feedback. [Verifying choices](https://singlesingerdht.github.io/embodied-data-curation/explanation/QUALITY_VALIDATION.html#quality-validation-evidence)

> EDC provides 10 data quality algorithms (9 default CPU checks + optional GPU `Projection_Alignment`), 4 task value algorithms, and policy value scoring, with reports, evidence and selected-data export. See [model setup](docs/reference/MODEL_ENVIRONMENTS.md) for GPU/model algorithm environments and weights.

> **Long-term goal: you set the objective; the framework keeps exploring autonomously—which data to keep, which experience to learn from, and what to improve next.**

See [From Quality Checks to Autonomous Data Curation](https://singlesingerdht.github.io/embodied-data-curation/explanation/QUALITY_VALIDATION.html) for the three levels, research foundations, and evaluation methods, or the [presentation (Chinese)](docs/presentations/edc-framework.zh-CN.pptx). Readers cover LeRobot, HDF5, Parquet, ROS bags, MCAP, and more; see [supported formats](https://singlesingerdht.github.io/embodied-data-curation/reference/DATA_AND_ROBOTS.html#data-and-robots-formats) for conditions.

## What's New

- **[2026/12]** Published the [EDC Embodied Data Collection QC Standard (V0.1, Chinese)](EDC质检标准.md): per-episode checks, verdict rules and on-site actions for data collection.
- **[2026/12]** Added optional GPU data-quality check [`Projection_Alignment`](docs/reference/ALGORITHMS.md#projection-alignment).
- **[2026/12]** Published the [Quanta X1 Pro 5-Task Cabinet Retrieval Curation Experiment](docs/experiments/X1PRO_CABINET_CURATION.md) with an [online interactive report hub](https://singlesingerdht.github.io/embodied-data-curation/experiments/X1PRO_CABINET_CURATION.html), covering Data Quality, Task Value, Policy Value, and real-robot validation.
- **[2026/12]** Published the public [EDC X1 Pro Cabinet Retrieval Demo Dataset](https://huggingface.co/datasets/denght/edc-x1pro-cabinet-quality-demo) on Hugging Face with ready-to-run quality check examples.
- **[2026/12]** Added [RoboDrop](docs/reference/POLICY_VALUE.md) for PI05 policy value: per-episode gradient scores and percentage-based removal recommendations. [Paper](https://arxiv.org/abs/2609.10021).
- **[2026/11]** Added [initial placement assessment](docs/reference/VALUE_ALGORITHMS.md#initial-placement), a task value algorithm that checks initial object positions against the SOP.
- **[2026/11]** Added [hand intervention detection](docs/reference/VALUE_ALGORITHMS.md#hand-intervention), a task value algorithm that locates hands entering the task area and touching or moving objects.
- **[2026/11]** Added [lens-smudge detection](docs/reference/ALGORITHMS.md#video-integrity), integrated into Video Integrity checks.

<details>
<summary>More updates</summary>

- **[2026/11]** Added [initial-state distribution](docs/reference/VALUE_ALGORITHMS.md#initial-state-distribution), a task value algorithm that assesses initial object positions across episodes.
- **[2026/11]** Added [progress attribution](docs/reference/VALUE_ALGORITHMS.md#progress-attribution), a task value algorithm that produces subtask progress curves and attributes regressions and stagnation.
- **[2026/11]** Released the first version of EDC with [9 data quality algorithms](docs/reference/ALGORITHMS.md).

</details>

## Built-in algorithms

Algorithm reference: [Data Quality](docs/reference/ALGORITHMS.md) · [Task Value](docs/reference/VALUE_ALGORITHMS.md) · [Policy Value](docs/reference/POLICY_VALUE.md).

### Layer 1 · Data quality (`data_quality`)

The default CPU quality collection has nine checks; `Projection_Alignment` is an optional GPU check invoked explicitly via `--algorithm Projection_Alignment` (or `--preset quality`). Each reports its own findings and evidence.

| Algorithm | Checks | Minimum input | Details |
|---|---|---|---|
| `Structure_Check` | Channels, cameras, and duration | Channel list and structural requirements | [Structure](https://singlesingerdht.github.io/embodied-data-curation/reference/ALGORITHMS.html#algorithms-structure-check) |
| `Numeric_Check` | Finite values and configured physical limits | Numeric fields; physical checks also need units and limits | [Numeric validity](https://singlesingerdht.github.io/embodied-data-curation/reference/ALGORITHMS.html#algorithms-numeric-check) |
| `Action_Smoothness` | End-effector vibration while holding still and stuck readings | XYZ feedback and a usable timeline | [Smoothness](https://singlesingerdht.github.io/embodied-data-curation/reference/ALGORITHMS.html#algorithms-action-smoothness) |
| `Check_Timestamp` | Timing correspondence between images and other data, and sampling regularity per stream | Valid timestamps with known units | [Timestamps](https://singlesingerdht.github.io/embodied-data-curation/reference/ALGORITHMS.html#algorithms-check-timestamp) |
| `Sync_Check` | Recording span coverage and clock offsets across streams | Independent acquisition times and comparable clocks; differences also need record times | [Synchronization](https://singlesingerdht.github.io/embodied-data-curation/reference/ALGORITHMS.html#algorithms-sync-check) |
| `Root_Cause` | Single-stream gaps, simultaneous interruptions, and periodic anomalies | Comparable timelines and source groups | [Timing attribution](https://singlesingerdht.github.io/embodied-data-curation/reference/ALGORITHMS.html#algorithms-root-cause) |
| `Dedup_Check` | Repeated timestamps or sequence numbers | Original times or sequence information | [Duplicates](https://singlesingerdht.github.io/embodied-data-curation/reference/ALGORITHMS.html#algorithms-dedup-check) |
| `Reset_Detection` | Distance from Home at the start and end | Position feedback, Home, and tolerances | [Reset](https://singlesingerdht.github.io/embodied-data-curation/reference/ALGORITHMS.html#algorithms-reset-detection) |
| `Video_Integrity` | Image content, lens smudges and video integrity | Decodable frames or video | [Images and video](https://singlesingerdht.github.io/embodied-data-curation/reference/ALGORITHMS.html#algorithms-video-integrity) |
| `Projection_Alignment` *(optional GPU)* | Calibrated EEF projection vs SAM 3/SAM 2.1 tracked arm masks | Calibrated RGB camera, feedback EEF pose (m), confirmed transforms, local SAM2/SAM3 & CUDA | [Projection alignment](src/edc/algorithms/data_quality/algorithms/Projection_Alignment/README.md) |

### Layer 2 · Task value (`task_value`)

Select any of the four methods with `edc run --algorithm <ID>`. Each guide covers the inputs, models, configuration and outputs.

| Algorithm | Inputs and outputs | Requirements |
|---|---|---|
| [Initial placement assessment](src/edc/algorithms/task_value/algorithms/Initial_Placement_Assessment/README.md) | First RGB frame and SOP nine-grid placement → per-object SOP cell, observed cell and alarm | Local Grounding DINO + SAM2; SOP read from an MCAP topic or dataset metadata |
| [Initial-state distribution](src/edc/algorithms/task_value/algorithms/Initial_State_Distribution/README.md) | Initial RGB frames, object prompts, SAM3 → detections, grids, entropy, valid ratios and heatmaps | Explicit camera/scene grouping; optional depth does not change 2D scores |
| [Progress attribution](src/edc/algorithms/task_value/algorithms/Progress_Stagnation_Attribution/README.md) | Three image/video views, subtasks, GRM and physical feedback → progress curves, regression/stagnation attribution and evidence | GRM, three-view time mappings, calibrated gripper/load/end-effector feedback; optional review video |
| [Hand intervention detection](src/edc/algorithms/task_value/algorithms/Hand_Intervention/README.md) | Multi-view RGB and task text → intervals where a human hand enters, touches or moves objects, confirmed/needs-review verdicts and evidence sheets | Local Qwen3-VL and multi-view time mappings |

Hand intervention uses a local Qwen3-VL model. Initial placement can reuse that model to translate unfamiliar object names. Follow the [model setup guide](docs/how-to/SCENE_MODELS.md) to create a `scene` environment. Copy [x1pro_mcap.yaml](configs/robots/x1pro_mcap.yaml) to a configuration appropriate for your data, replace cameras and model paths under `checks` (or set `EDC_MODEL_DIR` to the local model directory), then invoke that environment's `edc`:

```bash
/path/to/envs/scene/bin/edc run /path/to/episode.mcap \
  --robot /path/to/robot-scene.yaml \
  --algorithm Initial_Placement_Assessment --algorithm Hand_Intervention \
  --output /path/to/results
```

[Installation and invocation](docs/reference/VALUE_ALGORITHMS.md) · [Isolated model environments](docs/reference/MODEL_ENVIRONMENTS.md) · [Placement and hand intervention example](docs/how-to/SCENE_MODELS.md). Each method requires its documented inputs, model dependencies and applicable calibration.

Open `report.html` for scores, judgments, completion status and reasons. Use `catalog.json` to locate detailed results and evidence.

### Layer 3 · Policy value (`policy_value`)

[RoboDrop](docs/reference/POLICY_VALUE.md) scores demonstrations using gradient compatibility during a short PI05 (π0.5) run. Configure a train/validation split and removal percentage; HTML shows the model, per-episode scores, recommendations and task-colored scatter.

```bash
edc run /path/to/libero_10 --backend compat --algorithm RoboDrop \
  --episode-id libero_10:0 --episode-id libero_10:157 --episode-id libero_10:367 \
  --params /path/to/robodrop.yaml --output /path/to/results
```

[Environment, model downloads and complete example](docs/reference/POLICY_VALUE.md) · [Parameter template](configs/algorithms/robodrop.yaml)

## Algorithm directories

```text
src/edc/algorithms/
├── data_quality/algorithms/      # 10 data quality checks (9 CPU + optional GPU Projection_Alignment)
├── task_value/algorithms/
│   ├── Initial_Placement_Assessment/
│   ├── Initial_State_Distribution/
│   ├── Progress_Stagnation_Attribution/
│   └── Hand_Intervention/
├── policy_value/algorithms/
│   └── RoboDrop/                  # PI05 policy value
├── augmentation/algorithms/      # augmentation extensions
└── editing/algorithms/           # editing extensions
```

Augmentation and editing plugins can generate or revise data. Run `edc algorithms` to list registered algorithms, categories and IDs.

## Architecture and Modules

![EDC architecture](docs/assets/architecture.svg)

- **Data users**: provide data and robot configuration → review recommendations and select algorithms → run, inspect reports, and export data.
- **Algorithm developers**: write algorithms and declare inputs/outputs → register and validate → join the same recommendation and execution flow.

Both paths share input checks, execution, and result recording. [Interface types](https://singlesingerdht.github.io/embodied-data-curation/reference/OUTPUTS.html#outputs-interfaces)

## Installation and Quick Start

Python 3.10 or later (plus `ffmpeg`/`ffprobe` for video checks) is required. Run from a repository checkout; below uses the public Hugging Face demo dataset **[`denght/edc-x1pro-cabinet-quality-demo`](https://huggingface.co/datasets/denght/edc-x1pro-cabinet-quality-demo)** (823 real Quanta X1 Pro dual-arm MCAP episodes across 5 SOP cabinet-retrieval tasks, ~39 GB total, CC BY-NC 4.0).

| Task ID (`data/<task_id>`) | Door type | Target object | Episodes |
|---|---|---|---:|
| `cabinet_tape_measure_D-A` | D-A side-hinged | Red hard-shell tape measure | 170 |
| `cabinet_screwdriver_D-B` | D-B sliding | Yellow-handled screwdriver | 201 |
| `cabinet_bandage_D-C` | D-C flip-up | Bandage roll in blue packaging | 152 |
| `cabinet_flashlight_D-A` | D-A side-hinged | Black flashlight | 165 |
| `cabinet_parts_box_D-B` | D-B sliding | Green parts box | 135 |

**1. Install**

```bash
cd /path/to/embodied-data-curation
python -m venv .venv
source .venv/bin/activate
pip install '.[formats]' huggingface_hub
```

**2. Download public demo data from Hugging Face**

Start with a single sample episode (~53 MB) to try the full workflow quickly:

```bash
DEMO_DIR=./edc-x1pro-cabinet-quality-demo

hf download denght/edc-x1pro-cabinet-quality-demo \
  --repo-type dataset --local-dir "$DEMO_DIR" \
  --include 'data/cabinet_tape_measure_D-A/cabinet_tape_measure_D-A_2026_11_14_16_41_01/*' \
  --include 'examples/*' \
  --include 'manifest.jsonl' --include 'dataset_info.json' --include 'SHA256SUMS'

# Verify downloaded files
(cd "$DEMO_DIR" && sha256sum --check --ignore-missing SHA256SUMS)
```

> To run scene task-value models (`Initial_Placement_Assessment` / `Hand_Intervention`) in parallel, set up the `scene` environment per the [model setup guide](docs/how-to/SCENE_MODELS.md) and export `EDC_MODEL_DIR=/path/to/models` when running `edc batch` with [`x1pro_mcap.yaml`](configs/robots/x1pro_mcap.yaml) to output the combined `Data Quality × Task Value` report.

To download one full task (e.g. `cabinet_tape_measure_D-A`) replace the first `--include` with `--include 'data/cabinet_tape_measure_D-A/*'`; omit all `--include` flags to download all 823 episodes. [Sample details and full tutorial](https://singlesingerdht.github.io/embodied-data-curation/tutorial/QUICKSTART.html#quickstart-data)

**3. Run quality checks and view results**

First derive a quality-only robot config from [`x1pro_mcap.yaml`](configs/robots/x1pro_mcap.yaml), then run EDC on the single sample episode or a whole task:

```bash
# Generate configs/robots/x1pro_mcap_quality.yaml (CPU quality checks only)
python "$DEMO_DIR/examples/prepare_quality_config.py" --edc .

# Run all 9 quality checks on the single downloaded episode
edc batch "$DEMO_DIR/data/cabinet_tape_measure_D-A/cabinet_tape_measure_D-A_2026_11_14_16_41_01/cabinet_tape_measure_D-A_2026_11_14_16_41_01.mcap" \
  --robot configs/robots/x1pro_mcap_quality.yaml \
  --output ./results/x1pro-sample/report.html \
  --keep ./results/x1pro-sample/details --jobs 1

# Or run on an entire downloaded task (or omit --task for all downloaded episodes)
python "$DEMO_DIR/examples/run_quality.py" --dataset "$DEMO_DIR" \
  --task cabinet_tape_measure_D-A \
  --robot configs/robots/x1pro_mcap_quality.yaml \
  --output ./results/x1pro-task/report.html \
  --keep ./results/x1pro-task/details --jobs 4
```

Open `./results/x1pro-sample/report.html` in a browser (`report.json` is saved alongside it; `./edc-x1pro-cabinet-quality-demo/examples/report.html` also includes a pre-generated 5-episode sample report covering all five tasks). The single sample episode above completes all 9 CPU checks with aggregate judgment `keep`. [Quick Start](https://singlesingerdht.github.io/embodied-data-curation/tutorial/QUICKSTART.html)

**4. Export selected data (optional)**

Export from the batch `report.json`; only records marked for retention (`keep`) are selected by default. Choose one mode:

```bash
# Copy data
edc regenerate ./results/x1pro-sample/report.json --output ./results/x1pro-selected --mode copy

# Or create symbolic links to the original data
edc regenerate ./results/x1pro-sample/report.json --output ./results/x1pro-selected-links --mode link
```

Output includes copies or links and a source manifest, `manifest.json`. Originals stay unchanged; links require the sources to remain available. [Selection and Export](https://singlesingerdht.github.io/embodied-data-curation/how-to/SELECTION.en.html)

## Data and Configuration

Dataset information describes file locations, tasks, and operation boundaries; robot configuration defines field meanings; algorithm parameters set the scope and criteria for this run.

**Robot configuration declares which arms exist; algorithm configuration selects which arms to inspect.** `arms: all` checks all declared arms, `[left]`/`[right]` selects one side, and `main` can represent an independent single arm. Reuse one robot configuration across tasks.

| Task | Documentation |
|---|---|
| Inspect fields, formats, and operation boundaries | [Prepare the data](https://singlesingerdht.github.io/embodied-data-curation/how-to/DATA_AND_ROBOT.html#data-and-robot-dataset) |
| Map source fields and configure one or two arms | [Create robot YAML](https://singlesingerdht.github.io/embodied-data-curation/how-to/DATA_AND_ROBOT.html#data-and-robot-robot) |
| Confirm units, time sources, and clocks | [Units and time](https://singlesingerdht.github.io/embodied-data-curation/reference/DATA_AND_ROBOTS.html#data-and-robots-units-time) |
| Generate joint-chain YAML from URDF and validate configuration | [Generate a configuration fragment from URDF](https://singlesingerdht.github.io/embodied-data-curation/how-to/DATA_AND_ROBOT.html#data-and-robot-urdf) |
| Set algorithm inputs, scope, and parameters | [Inspect recommendations](https://singlesingerdht.github.io/embodied-data-curation/how-to/RUN_AND_SELECT.html#run-and-select-selection) |

NaN/Inf checks use raw values; physical calculations require the corresponding units in the robot configuration.

## Algorithm Recommendation and Execution

Recommendations list **fully available, partly available, and unavailable** algorithms, with the scope they can check and missing requirements. Execution determines whether data passes.

```bash
# Data-specific recommendations: this script calls edc.recommend()
python examples/quickstart/recommend.py /path/to/dataset/episode.mcap \
  --robot configs/robots/x1pro_mcap.yaml

# Select algorithms and execute in the specified order
edc run /path/to/dataset/episode.mcap \
  --robot configs/robots/x1pro_mcap.yaml \
  --algorithm Structure_Check --algorithm Numeric_Check \
  --output /path/to/results/selected
```

`run` preserves the specified order; without a selection, it attempts fully and partly available quality methods and records missing requirements. `batch` runs the quality collection on one recording, several recordings, or a directory. `edc algorithms` only lists registered algorithms. [Python API](https://singlesingerdht.github.io/embodied-data-curation/how-to/RUN_AND_SELECT.html#run-and-select-python-api)

The example writes `/path/to/results/selected/report.html`, using the same four sections as batch. `--no-html` disables single-run HTML while preserving JSON and evidence. Batch produces one combined HTML report and a `report.json` for export; `--keep` retains full per-recording results. [Reports and evidence](https://singlesingerdht.github.io/embodied-data-curation/how-to/RUN_AND_SELECT.html#run-and-select-results)

Each algorithm retains its own metrics and evidence, without a combined score. [From Quality Checks to Autonomous Data Curation](https://singlesingerdht.github.io/embodied-data-curation/explanation/QUALITY_VALIDATION.html)

## Developers and Project Structure

New quality algorithms can reuse unified data reading, input validation, and report rendering. Follow the existing template, declare inputs and parameters, and register the algorithm to join the same recommendation and execution flow.

Quality algorithms can inherit `QualityAlgorithm` and return a list of `Item` objects containing reasons, metrics, and evidence. They can also return `AlgorithmResult` with an optional one-line summary for the report. General plugins use `AlgorithmSpec + run(context, params)`.

[Algorithm Plugins](https://singlesingerdht.github.io/embodied-data-curation/how-to/ALGORITHM_PLUGIN.html) · [Reader Plugins](https://singlesingerdht.github.io/embodied-data-curation/how-to/READER_PLUGIN.html) · [Algorithm integration](docs/how-to/ALGORITHM_INTEGRATION.md) · [Contributing (Chinese)](CONTRIBUTING.md)

```text
src/edc/
├── data/          # Data interfaces, readers, and transforms
├── robots/        # Configuration, parts, and channel meanings
├── algorithms/    # Algorithm layers, registration, preflight, and output interfaces
├── execution/     # CLI, single-run, and batch execution
├── workflows/     # Optional stages and quality recheck interfaces
└── reporting/     # Reports and evidence
configs/
├── robots/        # Robot YAML and associated URDF
└── templates/     # Single-arm, dual-arm, and other templates
examples/          # Usage and plugin examples
docs/              # Topic guides
tests/             # Contract and implementation tests
```
