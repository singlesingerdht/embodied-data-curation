---
html_theme.sidebar_secondary.remove: true
---

# EDC · Embodied Data Curation

:::{container} edc-intro
Turn usable robot data into experience worth learning from.
:::

**EDC = Embodied Data Curation.** For data users and algorithm developers,
the framework connects data readers, robot configuration, quality checks,
reports, and evidence to make data selection traceable.

## Framework overview

:::{figure} assets/framework-overview.svg
:alt: EDC overview: quality evidence, task progress, and policy feedback guide data curation
:target: _images/framework-overview.svg
:figclass: edc-overview

Click the image to view it at full size.
:::

- **Cross-robot reuse**: Robot designs differ, but motion, perception, and timing data share common meanings, allowing checks to be reused through a shared representation.
- **Automation**: Expert demonstrations provide signals for learning to judge, while task and training feedback make selection outcomes comparable, enabling assessment and selection to become progressively automated.
- **Evidence**: Expert experience provides a task reference and model feedback provides a learning reference, allowing choices to be explained in relation to user goals and their effects to be tested.

From learning progress signals through demonstrations to guiding selection with model feedback, **STEAM** and **RoboDrop** provide research foundations for this path toward automation. See [From Quality Checks to Autonomous Data Curation](explanation/QUALITY_VALIDATION.md).

Ten data quality algorithms (9 default CPU checks + optional GPU [Projection Alignment](reference/ALGORITHMS.md#projection-alignment)) and selection/export are available, alongside initial placement, initial-state distribution, progress attribution and hand intervention detection. GPU and value methods require separate model environments, weights and applicable configuration; see [Model Environments](reference/MODEL_ENVIRONMENTS.md) and the [value algorithm guide](reference/VALUE_ALGORITHMS.md).

## Three assessment layers

| Layer | Purpose | Methods |
|---|---|---|
| [Data Quality](reference/ALGORITHMS.md) | Check completeness, validity, timing, and pose-mask projection alignment | 9 default CPU checks + optional GPU `Projection_Alignment` |
| [Task Value](reference/VALUE_ALGORITHMS.md) | Assess task performance and demonstration content | Initial placement, initial-state distribution, progress attribution and hand intervention |
| [Policy Value](reference/POLICY_VALUE.md) | Assess contribution to policy training | RoboDrop · PI05 gradient compatibility scoring |

## What's New

- **[2026/12]** Added optional GPU data-quality check [`Projection_Alignment`](reference/ALGORITHMS.md#projection-alignment).
- **[2026/12]** Published the [Quanta X1 Pro 5-Task Cabinet Retrieval Curation Experiment](experiments/X1PRO_CABINET_CURATION.md), showcasing three-layer evaluation reports across Data Quality, Task Value, and Policy Value alongside real-robot results.
- **[2026/12]** Published the public [EDC X1 Pro Cabinet Retrieval Demo Dataset](https://huggingface.co/datasets/denght/edc-x1pro-cabinet-quality-demo) on Hugging Face for out-of-the-box quality checks; see [Quick Start](tutorial/QUICKSTART.md).
- **[2026/12]** Added [RoboDrop](reference/POLICY_VALUE.md) for PI05 policy value: per-episode gradient scores and percentage-based removal recommendations. [Paper](https://arxiv.org/abs/2609.10021).
- **[2026/11]** Added [initial placement assessment](reference/VALUE_ALGORITHMS.md#initial-placement), a task value algorithm that checks initial object positions against the SOP.
- **[2026/11]** Added [hand intervention detection](reference/VALUE_ALGORITHMS.md#hand-intervention), a task value algorithm that locates hands entering the task area and touching or moving objects.
- **[2026/11]** Added [lens-smudge detection](reference/ALGORITHMS.md#video-integrity), integrated into Video Integrity checks.

<details>
<summary>More updates</summary>

- **[2026/11]** Added [initial-state distribution](reference/VALUE_ALGORITHMS.md#initial-state-distribution), a task value algorithm that assesses initial object positions across episodes.
- **[2026/11]** Added [progress attribution](reference/VALUE_ALGORITHMS.md#progress-attribution), a task value algorithm that produces subtask progress curves and attributes regressions and stagnation.
- **[2026/11]** Released the first version of EDC with [9 data quality algorithms](reference/ALGORITHMS.md).

</details>

## Start here

::::{grid} 1 1 2 2
:gutter: 3

:::{grid-item-card} Data users

Check data, inspect issues and evidence, and export selected recordings.

[Quick Start](tutorial/QUICKSTART.md) · [Demo Dataset (Hugging Face)](https://huggingface.co/datasets/denght/edc-x1pro-cabinet-quality-demo)

[Data and Robot Configuration](how-to/DATA_AND_ROBOT.md) · [Run Algorithms](how-to/RUN_AND_SELECT.md) · [Selection and Export](how-to/SELECTION.en.md)
:::

:::{grid-item-card} Algorithm developers

Reuse data reading, checks, and reports to add algorithms or data formats.

[Algorithm Plugins](how-to/ALGORITHM_PLUGIN.md) · [Reader Plugins](how-to/READER_PLUGIN.md)

[Interfaces and Outputs](reference/OUTPUTS.md)
:::

::::

## Browse the documentation

::::{grid} 1 2 2 2
:gutter: 3

:::{grid-item-card} Tutorial
:link: tutorial/QUICKSTART
:link-type: doc

Install, prepare data, and generate your first report.
:::

:::{grid-item-card} How-to guides
:link: how-to/index.en
:link-type: doc

Connect data, run algorithms, export data, write plugins.
:::

:::{grid-item-card} Reference
:link: reference/index.en
:link-type: doc

Look up data formats, configuration fields, parameters, and interfaces.
:::

:::{grid-item-card} Explanation
:link: explanation/index.en
:link-type: doc

Understand framework design, data quality, research, and validation.
:::

:::{grid-item-card} Experiments
:link: experiments/index.en
:link-type: doc

Inspect 5-task screening HTML reports, paired offline replay, and real-robot evaluation.
:::

::::
