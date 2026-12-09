# Data Quality

[Home](../../README.md) · [简体中文](ALGORITHMS.zh-CN.md) · [Recommend, select, and run](../how-to/RUN_AND_SELECT.md)

This page describes the **inputs, parameters, outputs, and limits** of the built-in data quality algorithms (nine default CPU checks plus optional GPU `Projection_Alignment`). It is for lookup and does not cover running them.
To inspect inputs, choose algorithms, execute them, and read the report, see [Run Algorithms](../how-to/RUN_AND_SELECT.md); output fields are in the [output objects and interface reference](OUTPUTS.md).

Installed metadata and source define all parameters; example thresholds are not universal device calibration. Items are PASS, REVIEW, SALVAGE, or EXCLUDE; inapplicability and execution failure are distinct from quality judgments.

<a id="structure-check"></a>
## Structure_Check

- **Input:** Channel catalog, declared camera requirements, duration, and robot parts.
- **Parameters:** Card `data.min_duration_s` defaults to 3 seconds; configuration defines required content.
- **Output/rules:** Structure score, missing content, and duration findings. Required missing content or short episodes affect decisions; very short episodes may block subsequent checks.
- **Limits:** Checks structural conditions: channels, cameras, and duration.
- [Implementation](../../src/edc/algorithms/data_quality/algorithms/Structure_Check/)

<a id="numeric-check"></a>
## Numeric_Check

- **Input:** Declared numeric fields; physical checks additionally need confirmed semantics, SI units, calibration, and thresholds.
- **Parameters:** `freeze_min_duration_s` defaults to 5. Cards support `range`; joint limits and speed bounds come only from the URDF, and without a URDF they are not checked and the report says so; `joint_stuck` needs joint and end-effector feedback from the same arm.
- **Output/rules:** Per-field finiteness, limit, and freeze findings. Nonfinite/out-of-range values can exclude data; freezes require review. Stuck joints with moving end effectors can produce a salvage item and remedy.
- **Limits:** Physical checks use configured units, calibration, and thresholds.
- [Implementation](../../src/edc/algorithms/data_quality/algorithms/Numeric_Check/)

<a id="action-smoothness"></a>
## Action_Smoothness

- **Input:** Selected arms' end-effector XYZ feedback in metres, measured or from explicit URDF forward kinematics, with usable channel time.
- **Method:** Split by the channel's own timeline, use each segment's median interval for a uniform grid, and extract holding vibration acceleration in frequency space. The head camera is not a default reference; this is not a fixed-frame jerk method.
- **Parameters:** `band_hz: [2, 10]`, `band_rate_ratio: 0.4`, `min_rate_hz: 10`, `still_speed_m_s: 0.01`, `still_min_s: 0.3`, `still_review_m_s2: 1.0`.
- **Output/rules:** Per-arm holding RMS acceleration (m/s²), events, and frozen readings; PASS, REVIEW, or not applicable. Movement values are informational, not exclusion criteria.
- **Limits:** Vibration checks require valid time and holding periods. Sample rate limits the band; thresholds need application calibration.
- [Method and full parameters, Chinese](../../src/edc/algorithms/data_quality/algorithms/Action_Smoothness/README.md)

<a id="check-timestamp"></a>
## Check_Timestamp

- **Input:** Valid time values with known units; cross-channel pairing additionally requires comparable clocks and reference inputs.
- **Parameters:** `shared_row_max_gap_s` defaults to three times the median row interval; `pause_jump_image_frac` defaults to 0.26 and is the visual-jump threshold (fraction of pixels whose gray-level difference exceeds 25 between the two frames bordering a camera gap, at 160×120 downsample); scoring is the same for every robot: the error floor is 0.495 of the slowest color/depth camera frame interval, interval variation is penalized from 1.5 and scores 0 at 3.0, pairing coverage scores 0 at 0.85, and package results pass at 85 while 75–85 needs review.
- **Output/rules:** Reports intervals, gaps and pairing metrics. At least four channels and at least half of the active channels pausing together for 0.3–2.5 s define a pause window; its interior is excluded from cadence and pairing penalties. The reference camera contributes to the mean only when its cadence score is lower than the other channels’ mean. Overlap below 95% loses 2 points per missing percentage point; no overlap scores 0. Scores of 85 or more pass, 75–85 need review, and below 75 exclude. A camera gap exceeding `max(2 × median interval, 0.2 s)` triggers comparison of its two boundary frames. A changed-pixel fraction over `pause_jump_image_frac` excludes the episode and retains the evidence in `pause_boundary_jumps`. Missing or undecodable boundary frames are recorded as `unchecked`; timestamp scoring continues.
- **Limits:** Cross-channel checks require independent timestamps, known units, and comparable clocks.
- [Implementation](../../src/edc/algorithms/data_quality/algorithms/Check_Timestamp/)

<a id="sync-check"></a>
## Sync_Check

- **Input:** Independent valid acquisition timestamps with common clocks or explicit mappings; ROS/MCAP also use each message's record time. A derived view shares its source timeline and is counted once.
- **Parameters:** None (no `primary` or `weights`).
- **Output/rules:** Two items, no score. (1) Start/end overlap, by record time (acquisition time only when record time is missing): overlap below 80% of the span excludes; below 95%, or a channel starting late / ending early by more than 5 s, needs review and names the seconds. (2) Per-channel clock (its own record − header lag): groups over 1 s apart mean unsynchronised clocks, salvageable if fixed, excluded if moving; one channel's lag changing over 100 ms needs review (drift or jump). Without record time, item (2) is not assessed.
- **Limits:** Requires independent acquisition times; record delays use the 1 s / 100 ms thresholds. See Check_Timestamp for frame alignment.
- [Implementation](../../src/edc/algorithms/data_quality/algorithms/Sync_Check/)

<a id="root-cause"></a>
## Root_Cause

- **Input:** Comparable multi-channel timelines and source groups.
- **Parameters:** `families` declares groups of related sources.
- **Output/rules:** Three weighted items retain event intervals. Cross-channel gaps meeting the system-pause rules score 85, other correlated long gaps score 60, and short correlated gaps score 70. A single-channel gap of at least 0.5 s scores 70 and triggers review. Periodic gaps wholly explained by system-pause windows score 100; unexplained periodic gaps score 0 and exclude. System-pause evidence is either an event involving at least eight channels with a maximum gap of 0.3–2.5 s, or at least three correlated events with long gaps affecting more than half of at least ten channels. Clock drift and jumps are checked by `Sync_Check`.
- **Limits:** Requires comparable timelines from multiple sources; results help locate anomalies.
- [Implementation](../../src/edc/algorithms/data_quality/algorithms/Root_Cause/)

The three timing methods share optional `record_header_deviation_threshold_ms` evidence. It defaults to `null` and does not automatically change scores. [Detailed evidence configuration, Chinese](EVIDENCE_AND_SCOPE.en.md)

<a id="dedup-check"></a>
## Dedup_Check

- **Input:** Recorded time values or supported sequence information; shared time is checked once with source references retained.
- **Parameters:** Declared channel selection; image-duplication parameters do not belong here.
- **Output/rules:** Repetition counts, consecutive runs, and existing duplicate scores.
- **Limits:** Checks repeated timestamps or sequence numbers; content duplication requires a separate check.
- [Implementation](../../src/edc/algorithms/data_quality/algorithms/Dedup_Check/)

<a id="reset-detection"></a>
## Reset_Detection

- **Input:** Selected feedback positions, matching Home references, and positive tolerances.
- **Parameters:** Card `home` uses joint radians or end-effector metres; both arms use the same card reference type and tolerance. Complete profiles also support explicit per-channel calibration. Fill `home` only with a pose the collection team has confirmed; otherwise, or for clips cut from longer recordings, use `checks.skip: [Reset_Detection]`.
- **Output/rules:** Start/end deviations from references and reset decisions; out-of-tolerance conditions require review.
- **Limits:** Home must match joint count, units, zero positions, and frames, and suit the task’s initial and final states.
- [Implementation](../../src/edc/algorithms/data_quality/algorithms/Reset_Detection/)

<a id="video-integrity"></a>
<a id="view-coverage"></a>
## Video_Integrity

- **Input:** Decodable frames/videos from selected wrist and explicitly shared cameras.
- **Parameters:** `input_mode`: `auto`/`frames`/`video`; `sample_step` defaults to 1 (every frame); `downscale` controls scale; `freeze_min_frames` defaults to 15 source frames (about 0.6 s at 25 FPS), and `freeze_diff_max` to 0.1 on the 0–255 grayscale scale; `freeze_motion_review` defaults to an empty mapping; `lens_smudge.frames` defaults to 30 and `lens_smudge.min_dark` to 0.2.
- **Output/rules:** Black/white, blurred, abnormal, or frozen-frame candidates and counts. Current content rules can exclude when a category affects at least 30% of sampled frames; lower proportions can pass with counts. Lens-smudge detection samples uniformly: a persistent soft-edged round dark spot reaching the darkness threshold triggers review, retaining its position, darkness and boxed evidence. Darkness does not enter the video score; existing exclusion takes precedence.
- **Limits:** Evaluates sampled frames; container checks apply to video only. A failed smudge subcheck leaves the assessment incomplete. The smudge threshold was calibrated for one chest-camera smudge type; static soft-edged dark objects may cause false positives. This does not assess camera direction or whether actions leave the view. Joint motion evidence supports manual review. [Joint evidence parameters](EVIDENCE_AND_SCOPE.en.md)
- [Implementation](../../src/edc/algorithms/data_quality/algorithms/Video_Integrity/)

Use `Video_Integrity` to invoke the smudge check. Existing `View_Coverage` configurations must explicitly move `frames` and `min_dark` into `Video_Integrity.lens_smudge` and select cameras with `channels`. The former ID is not registered or silently aliased; historical results remain unchanged.

<a id="projection-alignment"></a>
## Projection_Alignment (optional GPU check)

- **Input:** A calibrated RGB camera (`transforms.cameras.<name>`), explicit `L`/`R` Cartesian feedback pose channels (`field: position`, SI metres, confirmed `coordinate_frame` with a static path to the camera frame), confirmed `calibration.Projection_Alignment.status: confirmed`, and recorded timelines with a common clock or explicit `transforms.clocks` mapping within `max_time_delta_s`.
- **Parameters:** `camera`, optional `camera_channel`, `poses` (`L`/`R` -> `{channel, field}`), `max_time_delta_s`, `sam2_dir`, `sam3_dir`, `model` (`large`/`base_plus`/`small`, default `large`), optional `channels` (must exactly match the calibrated camera and bound poses), optional `python` (isolated CUDA worker interpreter), `gpu`, and `render_vis` (default `false`).
- **Output/rules:** Projects EEF positions onto the image plane and tracks arm/gripper silhouettes via SAM 3 (`"robot arm"` seeding & lost-frame recovery) + windowed SAM 2.1 propagation. Per-side score is the percentage of mask-visible frames where the projected EEF falls inside the mask or within 20 px of the mask boundary (out-of-frame projections remain misses). SAM 3 confidence `< 0.30` or lost tracking yields `EXCLUDE`; score `< 60.0` yields `REVIEW`; score `>= 60.0` yields `PASS` (with a low-coverage warning when mask visibility `< 60%`).
- **Limits:** Excluded from the default CPU `quality_cpu` preset; invoke explicitly with `--algorithm Projection_Alignment` or `--preset quality`. Requires CUDA, local offline SAM 2.1/SAM 3 weights, and confirmed calibration. `coverage_only` fallback, command/joint pose substitution, and implicit image scaling are forbidden; timestamp pairing does not prove acquisition synchronization.
- [Method and invocation](../../src/edc/algorithms/data_quality/algorithms/Projection_Alignment/README.md)


## Related pages

- [Run Algorithms](../how-to/RUN_AND_SELECT.md): preflight, execution, and reading the report.
- [Output objects and interface reference](OUTPUTS.md): `Item`, `AlgorithmResult`, and run records.
- [Data formats and robot configuration reference](DATA_AND_ROBOTS.md): fields, units, and time declarations these algorithms rely on.
- [Scope and evidence reference](EVIDENCE_AND_SCOPE.en.md): arm scope, record-header evidence, and joint freeze evidence.
