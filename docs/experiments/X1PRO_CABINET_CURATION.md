# Quanta X1 Pro 5-Task Cabinet Retrieval Curation Experiment

[Experiments & Benchmarks](index.en.md) · [简体中文](X1PRO_CABINET_CURATION.zh-CN.md) · <a href="../_static/experiments/x1pro-cabinet-curation/index.html" target="_blank" rel="noopener">Open Interactive Visual Report Hub</a>

This experiment showcases **EDC** across five real-robot dual-arm tabletop cabinet-retrieval tasks covering **823 public raw MCAP demonstrations**, full three-layer evaluation reports, policy action fidelity comparisons, and **100 closed-loop real-robot trials**:

- **Joint Data Quality & Task Value curation**: All 9 built-in quality checks on `main` assess all 823 episodes—identifying **295 keep**, **370 review**, and **158 exclude**—paired with all 4 task-value algorithms in parallel decision reports.
- **Policy Value scoring with `RoboDrop`**: PI05 gradient-compatibility scoring uses **75 reference episodes** (15 per task, excluded from ranking) and completes scoring and per-task ranking for all **748 remaining episodes (236,176 valid windows)** across all 5 tasks, flagging **76 bottom-10% drop candidates** directly inside each task's native HTML report.
- **Stronger policy fidelity & real-robot execution**: Across 210,946 matched-noise replay frames, EDC-curated policies reduce gripper MAE on **all 5 tasks** and right-arm translation MAE by **up to 14.5%**, achieving **86.0% overall real-robot success** across 5×20 trials and up to **95%** per task.

---

## 1. Setup & Public Dataset

| Item | Configuration |
|---|---|
| Robot platform | Quanta X1 Pro dual-arm robot with head and dual-wrist cameras at 15 Hz |
| Public dataset | [`denght/edc-x1pro-cabinet-quality-demo`](https://huggingface.co/datasets/denght/edc-x1pro-cabinet-quality-demo), CC BY-NC 4.0, 823 raw MCAP episodes |
| Task suite | 5 cabinet-retrieval SOP tasks spanning D-A side-hinged, D-B sliding, and D-C flip-up doors |
| Policy model | π0.5 SM2SM, 30,000 steps, `batch_size=32`, `action_horizon=30`, `seed=42` |
| Real-robot eval | 5 tasks × 20 consecutive closed-loop trials logging door-open and pick-and-place outcomes |

---

## 2. Three-Layer Evaluation & Native HTML Reports

Each native EDC HTML report below is generated on `main` and includes the top parallel decision summary, built-in SVG distribution donuts, all 9 Data Quality checks, all 4 Task Value algorithms, and Policy Value `RoboDrop` rankings.

- Visual entry: <a href="../_static/experiments/x1pro-cabinet-curation/index.html" target="_blank" rel="noopener">Five-Task Interactive Chart & Report Hub</a>

| Task ID | Door & object | Episodes | Keep | Review | Exclude | Native 3-layer report |
|---|---|---:|---:|---:|---:|---|
| `cabinet_tape_measure_D-A` | D-A · Red tape measure | 170 | **65** | 55 | 50 | <a href="../_static/experiments/x1pro-cabinet-curation/cabinet_tape_measure_D-A.report.html" target="_blank" rel="noopener">View report</a> |
| `cabinet_screwdriver_D-B` | D-B · Screwdriver | 201 | **33** | 132 | 36 | <a href="../_static/experiments/x1pro-cabinet-curation/cabinet_screwdriver_D-B.report.html" target="_blank" rel="noopener">View report</a> |
| `cabinet_bandage_D-C` | D-C · Bandage roll | 152 | **29** | 70 | 53 | <a href="../_static/experiments/x1pro-cabinet-curation/cabinet_bandage_D-C.report.html" target="_blank" rel="noopener">View report</a> |
| `cabinet_flashlight_D-A` | D-A · Flashlight | 165 | **91** | 66 | 8 | <a href="../_static/experiments/x1pro-cabinet-curation/cabinet_flashlight_D-A.report.html" target="_blank" rel="noopener">View report</a> |
| `cabinet_parts_box_D-B` | D-B · Parts box | 135 | **77** | 47 | 11 | <a href="../_static/experiments/x1pro-cabinet-curation/cabinet_parts_box_D-B.report.html" target="_blank" rel="noopener">View report</a> |
| **Total** | **3 door types · 5 objects** | **823** | **295** | **370** | **158** | <a href="../_static/experiments/x1pro-cabinet-curation/index.html" target="_blank" rel="noopener">Report Hub</a> |

### Layer 1 · Data Quality Breakdown

| Algorithm | Pass | Review | Exclude | Key detections |
|---|---:|---:|---:|---|
| `Check_Timestamp` | 339 | 328 | 156 | Multi-stream cadence and image-action alignment anomalies |
| `Root_Cause` | 684 | 37 | 102 | Single- and multi-stream acquisition dropouts |
| `Reset_Detection` | 691 | 132 | 0 | Start/end Home-pose deviation prompts |
| `Numeric_Check` | 802 | 21 | 0 | Velocity spikes and short numeric freezes |
| `Video_Integrity` | 820 | 1 | 2 | Severe blur/occlusion and [lens smudges](../reference/ALGORITHMS.md#video-integrity) |
| Remaining 4 checks | 823 | 0 | 0 | Structure, smoothness, sync, and dedup all passed |



<!-- EDC_PA_MD_BEGIN -->
### New · Projection Alignment `Projection_Alignment`

Calibrated left/right end-effector positions are projected into the head camera and compared frame by frame with SAM3/SAM2 arm/gripper masks (20 px tolerance, score ≥ 60 passes). This optional GPU data-quality check is shown alongside, without changing the published nine-check verdicts or training screening decisions. Across 823 episodes: 123 pass, 543 review, 0 exclude, 157 not applicable. 543 flagged arm instances are mainly caused by the end effector leaving the head-camera view (in-frame hits remain correct); 0 show in-frame offset from the mask. Each task report lists per-episode reasons and uncovered frame ranges.

| Task | Episodes | Pass | Review | Exclude | N/A | Left/Right median score |
|---|---|---|---|---|---|---|
| `cabinet_tape_measure_D-A` | 170 | 0 | 115 | 0 | 55 | 14.1 / 100.0 |
| `cabinet_screwdriver_D-B` | 201 | 8 | 169 | 0 | 24 | 18.1 / 100.0 |
| `cabinet_bandage_D-C` | 152 | 52 | 43 | 0 | 57 | 64.2 / 100.0 |
| `cabinet_flashlight_D-A` | 165 | 61 | 95 | 0 | 9 | 18.7 / 100.0 |
| `cabinet_parts_box_D-B` | 135 | 2 | 121 | 0 | 12 | 15.9 / 100.0 |
<!-- EDC_PA_MD_END -->

### Layer 2 · Task Value Summary

| Algorithm | 823-episode summary |
|---|---|
| `Progress_Stagnation_Attribution` | Identifies **275 episodes with regression** and **35 with stagnation** to guide local interval masking |
| `Hand_Intervention` | **822 passed**, detecting **1 confirmed hand-intervention exclusion** on `cabinet_flashlight_D-A` |
| `Initial_State_Distribution` | Quantifies initial-frame visibility and spatial entropy with 41/201 visible starts on `cabinet_screwdriver_D-B` |
| `Initial_Placement_Assessment` | Reports missing SOP nine-grid metadata cleanly without fabricating verdicts |

### Layer 3 · Policy Value with `RoboDrop`

PI05 gradient-compatibility scoring holds out 15 expert reference episodes per task (**75 reference episodes total, excluded from ranking**) and completes scoring and within-task ranking for all **748 remaining episodes (236,176 valid windows)** across all 5 tasks, marking the lowest **10%** (**76 candidates total**) as drop recommendations without modifying source data:

| Task ID | Status | Reference | Ranked | 10% drop candidates | Score range | Median | Mean |
|---|---|---:|---:|---:|---|---:|---:|
| `cabinet_tape_measure_D-A` | Completed | 15 | 155 | 16 | `0.1725 – 0.3742` | 0.2935 | 0.2899 |
| `cabinet_screwdriver_D-B` | Completed | 15 | 186 | 19 | `0.1799 – 0.3751` | 0.3062 | 0.3016 |
| `cabinet_bandage_D-C` | Completed | 15 | 137 | 14 | `0.2453 – 0.4094` | 0.3455 | 0.3435 |
| `cabinet_flashlight_D-A` | Completed | 15 | 150 | 15 | `0.1001 – 0.4031` | 0.3283 | 0.3249 |
| `cabinet_parts_box_D-B` | Completed | 15 | 120 | 12 | `0.2476 – 0.4258` | 0.3628 | 0.3630 |

---

## 3. Policy Action Fidelity: Unfiltered vs. Curated

Policies trained on all 823 raw episodes versus 655 curated episodes were compared on 210,946 shared valid frames with identical observations and matched random noise—lower MAE indicates tighter action fidelity:

| Task ID | Train set | Right-arm trans. mm | Right-arm rot. ° | Right-arm gripper rad |
|---|---:|---:|---:|---:|
| `cabinet_tape_measure_D-A` | 170 → 113 | 2.77 → **2.42** · **-12.5%** | 1.04 → **0.94** · **-9.8%** | 0.0105 → **0.0090** · **-13.9%** |
| `cabinet_screwdriver_D-B` | 201 → 168 | 2.68 → **2.47** · **-7.7%** | 0.95 → **0.90** · **-5.3%** | 0.0080 → **0.0071** · **-11.8%** |
| `cabinet_bandage_D-C` | 152 → 101 | 2.57 → **2.19** · **-14.5%** | 0.64 → **0.56** · **-12.5%** | 0.0034 → **0.0030** · **-12.7%** |
| `cabinet_flashlight_D-A` | 165 → 153 | 2.58 → 2.58 · +0.1% | 1.05 → 1.05 · +0.6% | 0.0096 → **0.0092** · **-4.7%** |
| `cabinet_parts_box_D-B` | 135 → 120 | 2.10 → **2.00** · **-4.9%** | 0.70 → **0.67** · **-4.3%** | 0.0094 → **0.0090** · **-4.4%** |

---

## 4. Real-Robot Closed-Loop Evaluation

Curated policies completed 5 × 20 = **100 consecutive closed-loop real-robot trials** on Quanta X1 Pro, reaching **80%–95%** per task and **86.0% overall**—with **95.0%** door-open success and **87.0%** pick-and-place success:

| Task ID | Trials | Door-open | Pick & place | Overall | Failures |
|---|---:|---:|---:|---:|---:|
| `cabinet_tape_measure_D-A` | 20 | 100% | 90% | **90%** | 2 |
| `cabinet_screwdriver_D-B` | 20 | 100% | 85% | **85%** | 3 |
| `cabinet_bandage_D-C` | 20 | 95% | 80% | **80%** | 4 |
| `cabinet_flashlight_D-A` | 20 | 80% | 85% | **80%** | 4 |
| `cabinet_parts_box_D-B` | 20 | 100% | 95% | **95%** | 1 |
| **Total** | **100** | **95.0%** | **87.0%** | **86.0%** | **14** |

Across the 14 failed trials, 9 occurred during fine-grained pick-and-place and 5 during door opening, pointing directly to targeted data augmentation; paired real-robot evaluation of the unfiltered baseline is in progress and will be added upon completion.

---

## 5. Structured Data Downloads

All desensitized experiment records are SHA-256 verified and ready for download:

| File | Description | Download |
|---|---|---|
| `catalog.json` | Artifact manifest and SHA-256 checksums | {download}`catalog.json <x1pro-cabinet-curation/catalog.json>` |
| `main_branch_quality_summary.json` | 9-check Data Quality summary | {download}`main_branch_quality_summary.json <x1pro-cabinet-curation/data/main_branch_quality_summary.json>` |
| `projection_alignment_summary.json` | Full 823-episode `Projection_Alignment` summary | {download}`projection_alignment_summary.json <x1pro-cabinet-curation/data/projection_alignment_summary.json>` |
| `projection_alignment_episodes.csv` | Per-episode `Projection_Alignment` scores, reasons, and frame ranges | {download}`projection_alignment_episodes.csv <x1pro-cabinet-curation/data/projection_alignment_episodes.csv>` |
| `task_value_summary.json` | 4-algorithm Task Value summary | {download}`task_value_summary.json <x1pro-cabinet-curation/data/task_value_summary.json>` |
| `robodrop_policy_value.json` | Policy Value RoboDrop score distributions | {download}`robodrop_policy_value.json <x1pro-cabinet-curation/data/robodrop_policy_value.json>` |
| `screening_summary.json` | Training curation summary and exclusion reasons | {download}`screening_summary.json <x1pro-cabinet-curation/data/screening_summary.json>` |
| `episode_decisions.csv` | Per-episode decisions for all 823 episodes | {download}`episode_decisions.csv <x1pro-cabinet-curation/data/episode_decisions.csv>` |
| `offline_replay_comparison.json` | Unfiltered vs. curated offline action MAE | {download}`offline_replay_comparison.json <x1pro-cabinet-curation/data/offline_replay_comparison.json>` |
| `real_robot_eval_filtered.json` | 100-trial real-robot summary and failure log | {download}`real_robot_eval_filtered.json <x1pro-cabinet-curation/data/real_robot_eval_filtered.json>` |
| `real_robot_eval_filtered.csv` | Trial-by-trial real-robot results | {download}`real_robot_eval_filtered.csv <x1pro-cabinet-curation/data/real_robot_eval_filtered.csv>` |
