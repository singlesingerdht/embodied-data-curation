# Experiments & Benchmarks

[Home](../index.en.md) · [简体中文](index.md)

This section collects end-to-end data curation experiments built with EDC, including per-episode interactive HTML reports, paired model comparisons, and real-robot evaluation records, with explicit provenance and scope boundaries.

## Recorded experiments

| Experiment | Robot & public dataset | Key results | Details & HTML reports |
|---|---|---|---|
| [Quanta X1 Pro 5-Task Cabinet Retrieval Curation](X1PRO_CABINET_CURATION.md) | Quanta X1 Pro dual-arm · [HF public dataset](https://huggingface.co/datasets/denght/edc-x1pro-cabinet-quality-demo) (823 MCAP episodes, 5 SOP tasks, CC BY-NC 4.0) | Fresh `main` (`1f3ebc3`) 9-check re-run (295 keep / 370 review / 158 exclude, 5 new HTML reports); paired matched-noise offline replay lowers gripper MAE on 5/5 tasks; filtered policy real-robot eval 86.0% (80%–95% per task) | [Experiment report](X1PRO_CABINET_CURATION.md) · <a href="../_static/experiments/x1pro-cabinet-curation/index.html" target="_blank" rel="noopener">HTML Report Hub</a> |

## Related areas

- [Tutorial](../tutorial/QUICKSTART.md): download the public demo dataset and reproduce quality checks locally.
- [Reference](../reference/index.en.md): algorithm specifications across Data Quality, Task Value, and Policy Value.
- [Explanation](../explanation/QUALITY_VALIDATION.md): research foundations behind quality checks and autonomous data curation.

```{toctree}
:hidden:
:maxdepth: 1

X1 Pro 5-Task Cabinet Retrieval Curation <X1PRO_CABINET_CURATION>
```
