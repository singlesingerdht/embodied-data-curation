# 实验与基准

[返回主页](../index.md) · [English](index.en.md)

本栏目收录基于 EDC 框架完成的端到端数据筛选实验、逐条交互式 HTML 报告、配对模型对照结果与实机评测记录，并明确标注数据来源、评测口径与未完成项。

## 已收录实验

| 实验名称 | 机器人与公开数据集 | 核心结果 | 详细页面与在线报告 |
|---|---|---|---|
| [Quanta X1 Pro 桌面五任务开柜取物筛选实验](X1PRO_CABINET_CURATION.zh-CN.md) | Quanta X1 Pro 双臂 · [HF 公开数据集](https://huggingface.co/datasets/denght/edc-x1pro-cabinet-quality-demo)（823 条 MCAP，5 项 SOP 任务，CC BY-NC 4.0） | `main`（`1f3ebc3`）9 项质检全量重测（295 保留 / 370 复核 / 158 排除，5 份全新 HTML）；离线同噪声回放 5/5 夹爪误差下降；筛后模型实机 86.0%（各任务 80%–95%） | [实验详情](X1PRO_CABINET_CURATION.zh-CN.md) · <a href="../_static/experiments/x1pro-cabinet-curation/index.html" target="_blank" rel="noopener">HTML 报告总览</a> |

## 相关区域

- [教程](../tutorial/QUICKSTART.zh-CN.md)：下载公开演示数据集并本地复现质量检查。
- [参考](../reference/index.md)：查阅数据质量、任务价值与策略价值算法参考。
- [说明](../explanation/QUALITY_VALIDATION.zh-CN.md)：理解质量证据、任务价值与策略反馈的研究基础。

```{toctree}
:hidden:
:maxdepth: 1

X1 Pro 桌面五任务开柜取物筛选实验 <X1PRO_CABINET_CURATION.zh-CN>
```
