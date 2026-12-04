# From Quality Checks to Autonomous Data Curation

[Home](../../README.md) · [简体中文](QUALITY_VALIDATION.zh-CN.md) · [Selection and export](../how-to/SELECTION.en.md)

<a id="needs"></a>
## Start from the task

EDC helps users curate robot demonstrations. Supply the task, data and robot configuration to run assessments, inspect evidence, and export selected data with source manifests.

Data requirements follow the task. Grasping training may need hand-camera images, joint actions and their temporal correspondence. Quality checks turn those requirements into executable checks for missing images, invalid values and timing mismatches.

<a id="layers"></a>
## Three assessment layers

| Layer | Question | Methods |
|---|---|---|
| [Data Quality](../reference/ALGORITHMS.md) | Are records complete and valid, with correctly paired observations and actions? | 9 checks covering structure, values, motion, timing and images/video |
| [Task Value](../reference/VALUE_ALGORITHMS.md) | What task performance and experience does a recording contain? | Initial placement, initial-state distribution, progress attribution and hand intervention |
| [Policy Value](../reference/POLICY_VALUE.md) | How does the data contribute to training a particular policy? | RoboDrop (PI05 gradient-compatibility scoring) available; OpenPI Episode Shapley is coming soon |

Robot configurations map device parts, fields, units and timing to shared interfaces so algorithms can be reused. See [data and robot reference](../reference/DATA_AND_ROBOTS.md) for format and configuration requirements.

The layers provide evidence about recording quality, task performance and model learning. Each method retains its own scores, events or distributions to support data selection for a specific goal.

<a id="automation"></a>
## Foundations for automation

EDC provides reading, input checks, algorithm execution, reporting and selected-data export. Algorithms reuse this flow by declaring their inputs and parameters. Workflows run configured stages and retain each stage’s results.

Further automation can use demonstrations to learn task assessment signals and training feedback to compare data selections. Related research includes:

- [STEAM](https://arxiv.org/html/2606.29834v2): learning local progress signals from demonstration frame pairs.
- [RoboDrop](https://arxiv.org/html/2609.10021v1): selecting training data through gradient compatibility with reference data.
- [FLORA](https://arxiv.org/abs/2610.31779): automatic robot demonstration annotation.

<a id="evidence"></a>
## Inspect the basis for a selection

Each run saves configuration, versions, data origins, native results and evidence. Read the HTML summary, then use `catalog.json` to find source frames, curves, events and detailed metrics. Exported `manifest.json` links selected outputs to source episodes.

For example, after progress attribution locates a “grasp—adjust—grasp again” segment, inspect the corresponding images and load changes using the report’s timestamps to distinguish a failed attempt, recovery or normal task transition.

<a id="autonomous"></a>
## Organize curation into stages

**Read data → check quality → assess tasks → select data → export and review.**

[Workflows](../how-to/RUN_AND_SELECT.md) execute explicitly configured stages. Data produced by editing or augmentation plugins passes provenance and consistency checks, then quality rechecks, before proceeding.

The long-term goal is for users to set tasks, quality requirements and budgets while EDC uses feedback to compare curation plans and improve data selection.

## Evaluate curation outcomes

| Question | Evaluation |
|---|---|
| Are judgments accurate? | Review sampled detections, progress curves and events against independent annotations |
| Are records more reliable? | Blindly review original, retained and rejected samples; compare defects and mistaken exclusions |
| What does curation cost? | Record human review time, intervention counts and computing cost |
| Does selection help training? | Compare the full dataset, an equally sized random subset and the selected subset |

Use the same policy, preprocessing and test conditions across training comparisons. Run multiple random seeds and report episode counts, duration, task success and variation. Keep reference data, rule-adjustment data and final test data separate to measure performance on new data.
