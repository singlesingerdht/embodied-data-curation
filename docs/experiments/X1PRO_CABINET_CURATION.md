# Quanta X1 Pro 5-Task Cabinet Retrieval Curation Experiment

[Experiments & Benchmarks](index.en.md) · [简体中文](X1PRO_CABINET_CURATION.zh-CN.md) · <a href="../_static/experiments/x1pro-cabinet-curation/index.html" target="_blank" rel="noopener">Open Standalone HTML Report Hub (main branch)</a>

This experiment records an end-to-end **EDC (Embodied Data Curation)** validation across five Quanta X1 Pro dual-arm tabletop cabinet-retrieval tasks (823 public raw MCAP episodes):
1. **Fresh `main`-branch (`1f3ebc3`) 9-check quality re-run**: all 823 episodes evaluated with the current 9 built-in `data_quality` checks (including lens-smudge detection consolidated into `Video_Integrity`), generating five brand-new native interactive HTML reports;
2. **Data curation & offline policy comparison**: paired matched-noise open-loop replay comparing unfiltered (823-episode) vs. EDC-filtered (655-episode) π0.5 SM2SM policies across 210,946 frames;
3. **Filtered-policy real-robot evaluation (5×20 = 100 trials)**: **86.0% overall success (80%–95% per task)** with 14 diagnostic failure samples recorded to guide rollout refinement.

:::{important} Evaluation Provenance & Scope Boundaries
1. **Fresh `main`-Branch HTML Reports**: All five per-task HTML reports linked on this page are freshly generated on the current **`main` branch (`1f3ebc3`)** across all 823 public SOP-named MCAP recordings (replacing older historical HTML outputs).
2. **Unfiltered vs. Filtered Paired Comparisons**: Data-level screening (823 → 655 episodes; 261,354 → 210,275 eligible windows) and policy-level **same-process matched-noise offline open-loop replay** (210,946 target action frames) are strictly paired between the unfiltered baseline (823) and the EDC-filtered subset (655).
3. **Real-Robot Evaluation & 14 Diagnostic Failures**: The 2026-12-02 5×20 real-robot evaluation of the EDC-filtered policies achieved **86.0% overall success (80%–95% across all five tasks)**. The 14 failed trials are partial diagnostic samples for rollout refinement and are **never misattributed** to the unfiltered baseline. Paired 5×20 closed-loop real-robot evaluation of the unfiltered baseline is currently **Pending (in progress)** and will be appended as a separate record once completed.
:::

---

## 1. Experiment Overview & Public Dataset Provenance

| Item | Details |
|---|---|
| Robot platform | Quanta X1 Pro dual-arm robot (head + left/right wrist cameras, dual-arm joint & end-effector feedback, 15 Hz aligned training stream) |
| Public raw dataset | [`denght/edc-x1pro-cabinet-quality-demo`](https://huggingface.co/datasets/denght/edc-x1pro-cabinet-quality-demo) (revision `cb0a906f90e0f69221bb06f083972059b308e54a`, CC BY-NC 4.0, 823 raw MCAP episodes) |
| Task suite | 5 tabletop cabinet-retrieval SOP tasks across 3 door mechanisms: `D-A` side-hinged, `D-B` horizontal sliding, `D-C` top-hinged upward |
| Fresh `main` quality re-run | `main` commit `1f3ebc34140c0801f09f34ec06b4d01ebe2c2d12` (9 built-in `data_quality` algorithms, config derived from `configs/robots/x1pro_mcap.yaml`) |
| Policy training parity | Screening baseline `c93d1dc` (823 → 655 episodes); π0.5 SM2SM (OpenPI `6c555fb`, 30,000 steps / checkpoint `29999`, `batch_size=32`, `action_horizon=30`, `dim=28`, `seed=42`, 15 Hz, per-task full-range min-max zero-clip normalization, `gap_threshold=150 ms`) |
| Real-robot protocol | 2026-12-02 closed-loop real-robot testing of EDC-filtered checkpoints, 5 tasks × 20 trials = 100 trials, logging door-open and pick-and-place outcomes separately |

---

## 2. Fresh `main`-Branch (`1f3ebc3`) 9-Check Re-Run & New HTML Reports

All five native EDC batch HTML reports below were freshly produced on `main` (`1f3ebc3`) across all 823 MCAP recordings (**823/823 fully assessed, 0 failed, 0 unassessed**):

- Overview hub: <a href="../_static/experiments/x1pro-cabinet-curation/index.html" target="_blank" rel="noopener">Five-Task Experiment HTML Report Hub (main branch)</a>

| Task ID (SOP naming) | Door type | Target object | Raw episodes | `keep` | `review` | `exclude` | Runtime (40 jobs) | Fresh `main` HTML report |
|---|---|---|---:|---:|---:|---:|---:|---|
| `cabinet_tape_measure_D-A` | D-A side-hinged | Red tape measure | 170 | **65** | 55 | 50 | 150 s | <a href="../_static/experiments/x1pro-cabinet-curation/cabinet_tape_measure_D-A.report.html" target="_blank" rel="noopener">View report (170 eps)</a> |
| `cabinet_screwdriver_D-B` | D-B sliding | Yellow-handle screwdriver | 201 | **33** | 132 | 36 | 173 s | <a href="../_static/experiments/x1pro-cabinet-curation/cabinet_screwdriver_D-B.report.html" target="_blank" rel="noopener">View report (201 eps)</a> |
| `cabinet_bandage_D-C` | D-C top-hinged | Bandage roll | 152 | **29** | 70 | 53 | 127 s | <a href="../_static/experiments/x1pro-cabinet-curation/cabinet_bandage_D-C.report.html" target="_blank" rel="noopener">View report (152 eps)</a> |
| `cabinet_flashlight_D-A` | D-A side-hinged | Black flashlight | 165 | **91** | 66 | 8 | 115 s | <a href="../_static/experiments/x1pro-cabinet-curation/cabinet_flashlight_D-A.report.html" target="_blank" rel="noopener">View report (165 eps)</a> |
| `cabinet_parts_box_D-B` | D-B sliding | Green parts box | 135 | **77** | 47 | 11 | 103 s | <a href="../_static/experiments/x1pro-cabinet-curation/cabinet_parts_box_D-B.report.html" target="_blank" rel="noopener">View report (135 eps)</a> |
| **Total** | **3 door types** | **5 objects** | **823** | **295 (35.8%)** | **370 (45.0%)** | **158 (19.2%)** | **668 s** | <a href="../_static/experiments/x1pro-cabinet-curation/index.html" target="_blank" rel="noopener">Report Hub</a> |

### Per-Algorithm Verdict Breakdown (`main` · 823 Episodes)

| Algorithm ID | `PASS` | `REVIEW` | `EXCLUDE` | Notes |
|---|---:|---:|---:|---|
| `Structure_Check` | 823 | 0 | 0 | All channel structures and durations valid |
| `Numeric_Check` | 802 | 21 | 0 | 21 episodes flagged for numeric/physical review |
| `Action_Smoothness` | 823 | 0 | 0 | Hold-segment vibration and freeze checks passed |
| `Check_Timestamp` | 339 | 328 | 156 | Primary quality discriminator: stream cadence & image-action alignment |
| `Sync_Check` | 823 | 0 | 0 | Acquisition span coverage and clock sync passed |
| `Root_Cause` | 684 | 37 | 102 | Identifies single-/multi-stream dropouts and periodic stalls |
| `Dedup_Check` | 823 | 0 | 0 | Zero duplicate timestamps or sequence numbers |
| `Reset_Detection` | 691 | 132 | 0 | 132 episodes flagged for start/end Home-pose review |
| `Video_Integrity` | 820 | 1 | 2 | Includes consolidated [lens-smudge detection](../reference/ALGORITHMS.md#video-integrity) (2 exclude, 1 review) |

:::{note} Comparison vs. Historical Screening Baseline `c93d1dc`
- **Actionable `keep` decisions**: Under historical commit `c93d1dc`, all non-excluded episodes landed in `review` (`0 keep`); on current `main` (`1f3ebc3`), **295 clean episodes are cleanly judged `keep`** and ready for automatic export via `edc regenerate`.
- **High exclusion agreement**: **142 exclusions overlap** with the historical 145 quality exclusions; `main` detects 16 additional exclusions and moves 3 historical exclusions to `review` (158 total exclusions).
- Sections 3 and 4 below preserve the exact provenance of the trained policy checkpoints (screened at `c93d1dc` + task-value / original-video verification: 823 → 655 episodes, 261,354 → 210,275 windows, 26 masked failure intervals = 1,550 windows) without rewriting historical training records.
:::

### Layer 2 · Four Task Value Algorithms (`task_value`) & Layer 3 · Policy Value (`policy_value`)

All five native EDC HTML reports above are rendered via `edc.reporting.run.write_run_report` and include the full per-episode **Task Value** section (scroll to "任务价值算法结果" inside each HTML report):

| Algorithm | Full 823-episode summary |
|---|---|
| `Initial_State_Distribution` | All 5 tasks `completed`: target objects start inside closed cabinets, so 4 tasks faithfully report 0 initial-frame detections with reliability warnings; `cabinet_screwdriver_D-B` detects 41/201 (score 3.2) |
| `Hand_Intervention` | All 823 episodes `completed`: flags 1 confirmed `FAIL` episode on `cabinet_flashlight_D-A`; remaining 822 marked `NEEDS_REVIEW` due to multi-view coverage limits |
| `Progress_Stagnation_Attribution` | Native attribution on all 823 episodes (141 full-axis visual completed, 682 shared-interval): identifies **275 episodes with regression candidates** and **35 with stagnation candidates** |
| `Initial_Placement_Assessment` | All 823 episodes faithfully report `missing_input` (recordings lack `/diversity_data` or SOP nine-grid metadata) |
| `RoboDrop` (Layer 3 · PI05 Policy Value) | Full 5-task run (748 scored + 75 reference episodes) is currently in progress; native EDC policy-value HTML reports with scatter plots will be appended upon completion |

---

## 3. Unfiltered vs. EDC-Filtered: Paired Matched-Noise Offline Replay

To compare policies trained on **unfiltered raw data (823 episodes)** versus **EDC-filtered data (655 episodes; 168 excluded, 26 failure intervals = 1,550 windows masked)** without sampling-noise variance, both `step 29999` checkpoints were loaded into the same GPU process and evaluated on shared valid trajectories using **identical recorded observations, prediction start frames, and matched random initial noise** (**210,946 target action frames** total; 805 value-masked frames and 67 invalid-quality frames excluded):

| Task ID | Train episodes (Raw → Filtered) | Compared frames | Right-arm trans. MAE (mm)<br>Raw → Filtered (Δ) | Right-arm rot. MAE (°)<br>Raw → Filtered (Δ) | Right-arm gripper MAE (rad)<br>Raw → Filtered (Δ) |
|---|---:|---:|---:|---:|---:|
| `cabinet_tape_measure_D-A` | 170 → 113 | 41,339 | 2.77 → **2.42** (**-12.54%**) | 1.04 → **0.94** (**-9.78%**) | 0.01051 → **0.00904** (**-13.94%**) |
| `cabinet_screwdriver_D-B` | 201 → 168 | 48,137 | 2.68 → **2.47** (**-7.69%**) | 0.95 → **0.90** (**-5.34%**) | 0.00803 → **0.00708** (**-11.81%**) |
| `cabinet_bandage_D-C` | 152 → 101 | 36,621 | 2.57 → **2.19** (**-14.51%**) | 0.64 → **0.56** (**-12.47%**) | 0.00342 → **0.00298** (**-12.71%**) |
| `cabinet_flashlight_D-A` | 165 → 153 | 48,441 | 2.58 → 2.58 (+0.14%) | 1.05 → 1.05 (+0.64%) | 0.00964 → **0.00919** (**-4.72%**) |
| `cabinet_parts_box_D-B` | 135 → 120 | 36,408 | 2.10 → **2.00** (**-4.90%**) | 0.70 → **0.67** (**-4.28%**) | 0.00939 → **0.00898** (**-4.43%**) |

### Key Takeaways

1. **Error reduction tracks raw defect density**: The two tasks with the highest removal rates—`cabinet_bandage_D-C` (-33.55%) and `cabinet_tape_measure_D-A` (-33.53%)—achieve the largest action prediction gains (translation MAE down **14.51%** and **12.54%**, rotation MAE down **12.47%** and **9.78%**).
2. **Consistent gripper precision improvement**: Gripper MAE drops across all 5 tasks (-4.43% to -13.94%), consistent with masking failed grasp intervals inside retained episodes.
3. **Scope note**: Offline open-loop MAE measures action fidelity on valid demonstration distributions and **does not replace paired closed-loop real-robot success-rate evaluation**.

---

## 4. Filtered-Policy Real-Robot Evaluation (86.0%, 80%–95% Per Task) & Failure Diagnostics

On 2026-12-02, each of the five EDC-filtered policies was evaluated over 20 consecutive closed-loop real-robot trials (100 trials total) on Quanta X1 Pro. All five tasks achieved **80%–95%** success, averaging **86.0% (86/100)**:

| Task ID | Filtered-policy trials | Door-open success | Pick & place success | Overall success | Diagnostic failures | Unfiltered baseline real eval |
|---|---:|---:|---:|---:|---:|---|
| `cabinet_tape_measure_D-A` | 20 | 100% (20/20) | 90% (18/20) | **90% (18/20)** | 2 | In progress (Pending) |
| `cabinet_screwdriver_D-B` | 20 | 100% (20/20) | 85% (17/20) | **85% (17/20)** | 3 | In progress (Pending) |
| `cabinet_bandage_D-C` | 20 | 95% (19/20) | 80% (16/20) | **80% (16/20)** | 4 | In progress (Pending) |
| `cabinet_flashlight_D-A` | 20 | 80% (16/20) | 85% (17/20) | **80% (16/20)** | 4 | In progress (Pending) |
| `cabinet_parts_box_D-B` | 20 | 100% (20/20) | 95% (19/20) | **95% (19/20)** | 1 | In progress (Pending) |
| **Total** | **100** | **95.0% (95/100)** | **87.0% (87/100)** | **86.0% (86/100)** | **14** | **In progress (Pending)** |

:::{note}
In trial #14 of `cabinet_flashlight_D-A`, the cabinet shifted during door opening while the subsequent pick-and-place still succeeded; under strict end-to-end scoring this counts as door-open failed, pick-and-place succeeded, and overall failed (hence 85% pick-and-place vs. 80% overall).
:::

### Diagnostic Keyframe Collage (14/100, for Rollout Refinement)

Alongside the 86.0% (80%–95% per task) real-robot success rate, the remaining 14 failed trials are preserved as partial diagnostic samples for targeted rollout improvement (head-camera keyframes sampled at 15% / 50% / 85% along `container/playback` time strictly for visual inspection, never used to assert acquisition sync):

<figure>
  <a href="../_static/experiments/x1pro-cabinet-curation/failed_rollouts_collage.jpg" target="_blank" rel="noopener">
    <img src="../_static/experiments/x1pro-cabinet-curation/failed_rollouts_collage.jpg" alt="14 diagnostic failure rollout keyframes collage (2x7 grid, 15%/50%/85% progress frames)" style="width:100%; border-radius:8px; border:1px solid #d9e2ec;">
  </a>
  <figcaption>Click to view full resolution (1920×1442). All 14 samples are partial failure cases from the 2026-12-02 filtered-policy evaluation (86.0% overall success).</figcaption>
</figure>

| # | Task ID | Trial | Desensitized rollout ID | Door-open stage | Pick & place stage | Attribution note |
|---:|---|---:|---|---|---|---|
| 01 | `cabinet_tape_measure_D-A` | #4 | `cabinet_tape_measure_D-A_eval_2026_12_02_09_47_30` | Success | Failed | `pick_place:失败` |
| 02 | `cabinet_tape_measure_D-A` | #19 | `cabinet_tape_measure_D-A_eval_2026_12_02_10_02_20` | Success | Failed | `pick_place:失败` |
| 03 | `cabinet_screwdriver_D-B` | #4 | `cabinet_screwdriver_D-B_eval_2026_12_02_10_42_15` | Success | Failed | `pick_place:失败` |
| 04 | `cabinet_screwdriver_D-B` | #8 | `cabinet_screwdriver_D-B_eval_2026_12_02_10_44_49` | Success | Failed | `pick_place:失败` |
| 05 | `cabinet_screwdriver_D-B` | #12 | `cabinet_screwdriver_D-B_eval_2026_12_02_10_46_56` | Success | Failed | `pick_place:失败` |
| 06 | `cabinet_bandage_D-C` | #3 | `cabinet_bandage_D-C_eval_2026_12_02_11_35_51` | Failed | Failed | `door:失败; pick_place:失败` |
| 07 | `cabinet_bandage_D-C` | #4 | `cabinet_bandage_D-C_eval_2026_12_02_11_36_41` | Success | Failed | `pick_place:失败` |
| 08 | `cabinet_bandage_D-C` | #7 | `cabinet_bandage_D-C_eval_2026_12_02_11_38_38` | Success | Failed | `pick_place:失败` |
| 09 | `cabinet_bandage_D-C` | #18 | `cabinet_bandage_D-C_eval_2026_12_02_11_45_16` | Success | Failed | `pick_place:失败` |
| 10 | `cabinet_flashlight_D-A` | #2 | `cabinet_flashlight_D-A_eval_2026_12_02_10_10_41` | Failed | Failed | `door:失败; pick_place:失败` |
| 11 | `cabinet_flashlight_D-A` | #12 | `cabinet_flashlight_D-A_eval_2026_12_02_10_19_11` | Failed (cabinet shifted) | Failed | `door:柜子碰歪; pick_place:失败` |
| 12 | `cabinet_flashlight_D-A` | #14 | `cabinet_flashlight_D-A_eval_2026_12_02_10_20_34` | Failed (cabinet shifted) | Success | `door:柜子碰歪` |
| 13 | `cabinet_flashlight_D-A` | #20 | `cabinet_flashlight_D-A_eval_2026_12_02_10_23_25` | Failed (door jammed) | Failed | `door:柜门卡住; pick_place:失败` |
| 14 | `cabinet_parts_box_D-B` | #15 | `cabinet_parts_box_D-B_eval_2026_12_02_11_07_19` | Success | Failed | `pick_place:失败` |

Diagnostic summary:
- **9 of 14 failures occur during fine-grained pick-and-place** after successful door opening;
- **Physical cabinet/door disturbances concentrate in `cabinet_flashlight_D-A`** (2 cabinet shifts, 1 door jam, 1 door-open miss), pointing directly to targeted data augmentation for `D-A` door-contact recovery and initial cabinet pose variation.

---

## 5. Structured Artifacts & Downloads

All structured experiment records use strict SOP naming and are SHA-256 verified in `catalog.json`. Static HTML reports and the keyframe collage are hosted on the documentation site under `_static/experiments/x1pro-cabinet-curation/` and excluded from the lightweight PyPI base package:

| File | Description | Download |
|---|---|---|
| `catalog.json` | Experiment manifest with SHA-256 checksums for all artifacts | {download}`catalog.json <x1pro-cabinet-curation/catalog.json>` |
| `main_branch_quality_summary.json` | Fresh `main` (`1f3ebc3`) 9-check quality re-run across all 823 episodes | {download}`main_branch_quality_summary.json <x1pro-cabinet-curation/data/main_branch_quality_summary.json>` |
| `task_value_summary.json` | Four built-in task-value algorithms (initial state, hand intervention, progress attribution, placement) across 823 episodes | {download}`task_value_summary.json <x1pro-cabinet-curation/data/task_value_summary.json>` |
| `screening_summary.json` | Training screening counts (823 → 655), exclusion reasons, and masked windows | {download}`screening_summary.json <x1pro-cabinet-curation/data/screening_summary.json>` |
| `episode_decisions.csv` | Per-episode `main` re-run decisions alongside historical training screening (823 rows) | {download}`episode_decisions.csv <x1pro-cabinet-curation/data/episode_decisions.csv>` |
| `offline_replay_comparison.json` | Paired matched-noise offline replay metrics (unfiltered 823 vs. filtered 655) | {download}`offline_replay_comparison.json <x1pro-cabinet-curation/data/offline_replay_comparison.json>` |
| `real_robot_eval_filtered.json` | Filtered-policy 5×20 real-robot summary (86.0%), 14 diagnostics, and baseline `pending` status | {download}`real_robot_eval_filtered.json <x1pro-cabinet-curation/data/real_robot_eval_filtered.json>` |
| `real_robot_eval_filtered.csv` | Trial-by-trial real-robot evaluation table (100 rows) | {download}`real_robot_eval_filtered.csv <x1pro-cabinet-curation/data/real_robot_eval_filtered.csv>` |
