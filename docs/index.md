---
html_theme.sidebar_secondary.remove: true
---

# EDC · 具身数据整理框架

:::{container} edc-intro
让机器人数据，从“可用”走向“值得学”。
:::

**EDC = Embodied Data Curation**。面向具身数据使用者与算法开发者，
通过数据读取、机器人配置、质量检查、报告与证据，为数据选择提供可追溯的依据。

## 框架概览

:::{figure} assets/framework-overview.zh-CN.svg
:alt: EDC 总览：以质量证据、任务进展和策略反馈支持数据整理
:target: _images/framework-overview.zh-CN.svg
:figclass: edc-overview

点击图片查看大图。
:::

- **跨机器人复用**：机器人构型不同，但运动、感知和时间等数据具有共通含义，因此可在统一表示上复用检查方法。
- **自动化**：专家示教提供可学习的判断信号，任务与训练反馈提供可比较的选择结果，因此评估与筛选具备逐步自动化的条件。
- **有理有据**：专家经验提供任务参照，模型反馈提供学习参照，因此可以依据数据与用户目标的关系解释取舍，并检验选择效果。

从示教中学习判断，到用模型反馈指导选择，**STEAM** 与 **RoboDrop** 为这条自动化路径提供了研究基础，详见[从质量检查到自主数据整理](explanation/QUALITY_VALIDATION.zh-CN.md)。

当前支持 10 项数据质量算法（9 项默认 CPU 检查 + 可选 GPU 项[位姿投影对齐](reference/ALGORITHMS.zh-CN.md#projection-alignment)）与筛选导出，以及首帧摆放检查、初始状态分布、任务进度归因和人手干预检测。GPU 与价值算法需另行准备模型环境、权重与适用配置；详见[模型环境与依赖](reference/MODEL_ENVIRONMENTS.zh-CN.md)和[价值算法使用指南](reference/VALUE_ALGORITHMS.zh-CN.md)。

## 三层评估

| 层次 | 用途 | 方法 |
|---|---|---|
| [Data Quality · 数据质量](reference/ALGORITHMS.zh-CN.md) | 检查记录是否完整、有效、同步与投影对齐 | 9 项默认 CPU 质量算法 + 可选 GPU 项 `Projection_Alignment` |
| [Task Value · 任务价值](reference/VALUE_ALGORITHMS.zh-CN.md) | 评估任务表现与示教内容 | 首帧摆放、初始状态分布、任务进度归因、人手干预 |
| [Policy Value · 策略价值](reference/POLICY_VALUE.zh-CN.md) | 评估数据对策略训练的贡献 | RoboDrop · PI05 梯度相容性评分 |

## 最新动态

- **[2026/12]** 新增可选 GPU 数据质量算法[位姿投影对齐 `Projection_Alignment`](reference/ALGORITHMS.zh-CN.md#projection-alignment)。
- **[2026/12]** 发布 [Quanta X1 Pro 桌面五任务开柜取物筛选实验](experiments/X1PRO_CABINET_CURATION.zh-CN.md)，展示数据质量、任务价值与策略价值三层评估报告及真机闭环验证效果。
- **[2026/12]** 在 Hugging Face 公开发布 [EDC X1 Pro 桌面开柜取物演示数据集](https://huggingface.co/datasets/denght/edc-x1pro-cabinet-quality-demo)，开箱体验完整具身数据质检流程，详见[快速开始](tutorial/QUICKSTART.zh-CN.md)。
- **[2026/12]** 新增策略价值算法 [RoboDrop](reference/POLICY_VALUE.zh-CN.md)，使用 PI05 为逐条轨迹评分，按指定比例给出筛除建议。[论文](https://arxiv.org/abs/2609.10021)。
- **[2026/11]** 新增任务价值算法[首帧摆放检查](reference/VALUE_ALGORITHMS.zh-CN.md#initial-placement)，按 SOP 检查物体的初始位置。
- **[2026/11]** 新增任务价值算法[人手干预检测](reference/VALUE_ALGORITHMS.zh-CN.md#hand-intervention)，定位人手进入任务区及接触、移动物体的片段。
- **[2026/11]** 新增[镜头污渍检测](reference/ALGORITHMS.zh-CN.md#video-integrity)，识别镜头污渍，集成于视频完整性检查。

<details>
<summary>更多更新</summary>

- **[2026/11]** 新增任务价值算法[初始状态分布](reference/VALUE_ALGORITHMS.zh-CN.md#initial-state-distribution)，评估一批轨迹的初始物体位置分布。
- **[2026/11]** 新增任务价值算法[任务进度归因](reference/VALUE_ALGORITHMS.zh-CN.md#progress-attribution)，输出子任务进度曲线与回退、停滞归因。
- **[2026/11]** EDC 首个版本发布，提供 [9 项数据质量算法](reference/ALGORITHMS.zh-CN.md)。

</details>

## 从这里开始

::::{grid} 1 1 2 2
:gutter: 3

:::{grid-item-card} 数据使用者

检查数据、查看问题与证据，并导出选中的记录。

[快速开始](tutorial/QUICKSTART.zh-CN.md) · [公开演示数据集（HF）](https://huggingface.co/datasets/denght/edc-x1pro-cabinet-quality-demo)

[数据与机器人配置](how-to/DATA_AND_ROBOT.zh-CN.md) · [算法运行](how-to/RUN_AND_SELECT.zh-CN.md) · [筛选与导出](how-to/SELECTION.md)
:::

:::{grid-item-card} 算法开发者

复用数据读取、检查与报告能力，接入算法或数据格式。

[算法扩展](how-to/ALGORITHM_PLUGIN.zh-CN.md) · [读取器扩展](how-to/READER_PLUGIN.zh-CN.md)

[接口与输出参考](reference/OUTPUTS.zh-CN.md)
:::

::::

## 文档导航

::::{grid} 1 2 2 2
:gutter: 3

:::{grid-item-card} 教程
:link: tutorial/QUICKSTART.zh-CN
:link-type: doc

安装、准备数据并生成首份报告。
:::

:::{grid-item-card} 操作指南
:link: how-to/index
:link-type: doc

接入数据、运行算法、导出数据、开发插件。
:::

:::{grid-item-card} 参考
:link: reference/index
:link-type: doc

查阅数据格式、配置字段、算法参数与接口。
:::

:::{grid-item-card} 说明
:link: explanation/index
:link-type: doc

了解框架设计、质量含义、研究依据与验证。
:::

:::{grid-item-card} 实验与基准
:link: experiments/index
:link-type: doc

查看五任务筛选 HTML 报告、离线配对回放对照与实机评测归因。
:::

::::

```{toctree}
:hidden:
:maxdepth: 1

教程 <tutorial/QUICKSTART.zh-CN>
操作指南 <how-to/index>
参考 <reference/index>
说明 <explanation/index>
实验与基准 <experiments/index>
项目与维护 <project/DOCUMENTATION>
```

```{toctree}
:hidden:
:maxdepth: 1

English overview <index.en>
Tutorial <tutorial/QUICKSTART>
How-to guides <how-to/index.en>
Reference <reference/index.en>
Explanation <explanation/index.en>
Experiments <experiments/index.en>
```
