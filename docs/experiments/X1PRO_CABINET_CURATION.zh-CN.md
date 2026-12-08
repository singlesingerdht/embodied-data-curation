# Quanta X1 Pro 桌面五任务开柜取物筛选实验

[实验与基准](index.md) · [English](X1PRO_CABINET_CURATION.md) · <a href="../_static/experiments/x1pro-cabinet-curation/index.html" target="_blank" rel="noopener">打开动态可视化报告总览</a>

本实验展示了 **EDC** 在真实双臂机器人桌面开柜取物五任务数据集上的完整闭环效果，覆盖 **823 条公开原始 MCAP 示教轨迹**、三层自动化评估报告、策略动作预测对比以及 **100 轮真机闭环评测**：

- **数据质量与任务价值联合筛选**：`main` 分支 9 项质量算法全量完成 823 条轨迹评估，精准识别 **295 条建议保留**、**370 条建议复核**与 **158 条含排除项**，并联合 4 项任务价值算法输出「数据质量 × 任务价值」并列综合判定。
- **策略价值 `RoboDrop` 逐条打分与排序**：基于 π0.5 梯度相容性，75 条作为专家参考轨迹（每任务 15 条，不参与排名），其余 **748 条轨迹、236,176 个有效窗口** 已全部完成任务内评分与排序，并按最低分 **10%** 标出 **76 条筛除候选**（仅标注建议、不改写原始数据）。
- **显著提升策略精度与真机表现**：去除低质轨迹与失败片段后，π0.5 策略在 210,946 帧配对回放中实现 **5/5 任务夹爪误差全面下降**、**4/5 任务末端平移误差最高下降 14.5%**，筛后策略在真机 5×20 闭环测试中取得 **86.0% 整体成功率**，单项最高达 **95%**。

---

## 1. 实验配置与公开数据集

| 项目 | 配置 |
|---|---|
| 机器人平台 | Quanta X1 Pro 双臂机器人，配备头部与左右腕三视角相机及 15 Hz 对齐反馈 |
| 公开原始数据集 | [`denght/edc-x1pro-cabinet-quality-demo`](https://huggingface.co/datasets/denght/edc-x1pro-cabinet-quality-demo)，CC BY-NC 4.0，共 823 条原始 MCAP 轨迹 |
| 任务集合 | 5 项桌面开柜取物 SOP 任务，涵盖 D-A 侧开平开门、D-B 横向滑移门、D-C 前面上翻门 |
| 策略模型 | π0.5 SM2SM，30,000 步训练，`batch_size=32`，`action_horizon=30`，`seed=42` |
| 真机评测 | 5 任务 × 20 轮共 100 轮连续闭环实机测试，分别记录开门与取放阶段结果 |

---

## 2. 三层评估结果与交互式 HTML 报告

以下 5 份原生 EDC HTML 报告均基于 `main` 分支生成，包含顶部「综合结论」、内置环形分布图、9 项数据质量明细、4 项任务价值结果以及策略价值 `RoboDrop` 逐条评分。

- 可视化入口：<a href="../_static/experiments/x1pro-cabinet-curation/index.html" target="_blank" rel="noopener">五任务动态饼图与报告总览页</a>

| 任务 ID | 门型与目标物体 | 轨迹数 | 建议保留 | 建议复核 | 含排除项 | 原生三层报告 |
|---|---|---:|---:|---:|---:|---|
| `cabinet_tape_measure_D-A` | D-A 侧开门 · 红色卷尺 | 170 | **65** | 55 | 50 | <a href="../_static/experiments/x1pro-cabinet-curation/cabinet_tape_measure_D-A.report.html" target="_blank" rel="noopener">查看报告</a> |
| `cabinet_screwdriver_D-B` | D-B 滑移门 · 黄柄螺丝刀 | 201 | **33** | 132 | 36 | <a href="../_static/experiments/x1pro-cabinet-curation/cabinet_screwdriver_D-B.report.html" target="_blank" rel="noopener">查看报告</a> |
| `cabinet_bandage_D-C` | D-C 上翻门 · 绷带卷 | 152 | **29** | 70 | 53 | <a href="../_static/experiments/x1pro-cabinet-curation/cabinet_bandage_D-C.report.html" target="_blank" rel="noopener">查看报告</a> |
| `cabinet_flashlight_D-A` | D-A 侧开门 · 黑色手电筒 | 165 | **91** | 66 | 8 | <a href="../_static/experiments/x1pro-cabinet-curation/cabinet_flashlight_D-A.report.html" target="_blank" rel="noopener">查看报告</a> |
| `cabinet_parts_box_D-B` | D-B 滑移门 · 绿色零件盒 | 135 | **77** | 47 | 11 | <a href="../_static/experiments/x1pro-cabinet-curation/cabinet_parts_box_D-B.report.html" target="_blank" rel="noopener">查看报告</a> |
| **合计** | **3 类门型 · 5 类物体** | **823** | **295** | **370** | **158** | <a href="../_static/experiments/x1pro-cabinet-curation/index.html" target="_blank" rel="noopener">总览页</a> |

### 第一层 · 数据质量检出分布

| 算法 | 通过 | 复核 | 排除 | 核心检出 |
|---|---:|---:|---:|---|
| `Check_Timestamp` | 339 | 328 | 156 | 多路时间节奏与画面动作对齐异常 |
| `Root_Cause` | 684 | 37 | 102 | 单路与多路同时采集断档归因 |
| `Reset_Detection` | 691 | 132 | 0 | 首尾位置偏离 Home 位提示 |
| `Numeric_Check` | 802 | 21 | 0 | 关节速度峰值与短时数值冻结 |
| `Video_Integrity` | 820 | 1 | 2 | 严重模糊遮挡与[镜头污渍](../reference/ALGORITHMS.zh-CN.md#video-integrity) |
| 其余 4 项内置检查 | 823 | 0 | 0 | 结构、平滑度、同步与去重全部通过 |



<!-- EDC_PA_MD_BEGIN -->
### 新增 · 位姿投影对齐 `Projection_Alignment`

将标定后的左右臂末端位置投影到头部相机画面，与 SAM3/SAM2 追踪的手臂／夹爪 mask 逐帧比对（容差 20 px，得分 ≥ 60 通过）。该项为可选 GPU 数据质量检查，结果独立并列展示，不改写上方 9 项质检结论与训练筛选决策。全量 823 条：通过 123、复核 543、排除 0、不适用 157。被标出的臂中 543 臂次主因为末端投影移出头部相机画面（画内帧命中正常），0 臂次存在画内投影偏离 mask。各任务报告的“位姿投影对齐”一节逐条列出原因与未覆盖帧区间。

| 任务 | 条数 | 通过 | 复核 | 排除 | 不适用 | 左/右臂得分中位数 |
|---|---|---|---|---|---|---|
| `cabinet_tape_measure_D-A` | 170 | 0 | 115 | 0 | 55 | 14.1 / 100.0 |
| `cabinet_screwdriver_D-B` | 201 | 8 | 169 | 0 | 24 | 18.1 / 100.0 |
| `cabinet_bandage_D-C` | 152 | 52 | 43 | 0 | 57 | 64.2 / 100.0 |
| `cabinet_flashlight_D-A` | 165 | 61 | 95 | 0 | 9 | 18.7 / 100.0 |
| `cabinet_parts_box_D-B` | 135 | 2 | 121 | 0 | 12 | 15.9 / 100.0 |
<!-- EDC_PA_MD_END -->

### 第二层 · 任务价值评估摘要

| 算法 | 823 条全量评估结果 |
|---|---|
| `Progress_Stagnation_Attribution` | 定位 **275 条含进度回退轨迹** 与 **35 条含停滞轨迹**，辅助局部失败片段屏蔽 |
| `Hand_Intervention` | **822 条通过**，在 `cabinet_flashlight_D-A` 精准检出 **1 条人手干预排除轨迹** |
| `Initial_State_Distribution` | 统计首帧目标可见性与空间熵，`cabinet_screwdriver_D-B` 检出 41/201 条有效首帧 |
| `Initial_Placement_Assessment` | 识别该批录包无九宫格 SOP 话题并如实记录输入缺失 |

### 第三层 · 策略价值 `RoboDrop` 评分

基于 π0.5 梯度相容性对全部 5 项任务完成评估：每项任务选取 15 条作为专家参考轨迹（共 **75 条，不参与排名**），剩余 **748 条轨迹、236,176 个有效窗口** 已全部完成评分与任务内排序；按最低分 **10%** 比例标出各任务筛除候选（共 **76 条**，结果直接写入各原生 HTML 报告，不改写原始数据）：

| 任务 ID | 状态 | 参考轨迹 | 评分排序 | 10% 筛除候选 | 评分范围 | 中位数 | 均值 |
|---|---|---:|---:|---:|---|---:|---:|
| `cabinet_tape_measure_D-A` | 已完成 | 15 | 155 | 16 | `0.1725 – 0.3742` | 0.2935 | 0.2899 |
| `cabinet_screwdriver_D-B` | 已完成 | 15 | 186 | 19 | `0.1799 – 0.3751` | 0.3062 | 0.3016 |
| `cabinet_bandage_D-C` | 已完成 | 15 | 137 | 14 | `0.2453 – 0.4094` | 0.3455 | 0.3435 |
| `cabinet_flashlight_D-A` | 已完成 | 15 | 150 | 15 | `0.1001 – 0.4031` | 0.3283 | 0.3249 |
| `cabinet_parts_box_D-B` | 已完成 | 15 | 120 | 12 | `0.2476 – 0.4258` | 0.3628 | 0.3630 |

---

## 3. 筛选前后策略动作预测对比

使用未筛选全量数据 823 条与 EDC 筛选后数据 655 条分别训练同配置 π0.5 策略，在 210,946 帧共享有效动作上注入相同画面与相同初始噪声进行配对回放，数值越小代表预测越精准：

| 任务 ID | 训练集规模 | 右臂平移误差 mm | 右臂旋转误差 ° | 右臂夹爪误差 rad |
|---|---:|---:|---:|---:|
| `cabinet_tape_measure_D-A` | 170 → 113 | 2.77 → **2.42** · **-12.5%** | 1.04 → **0.94** · **-9.8%** | 0.0105 → **0.0090** · **-13.9%** |
| `cabinet_screwdriver_D-B` | 201 → 168 | 2.68 → **2.47** · **-7.7%** | 0.95 → **0.90** · **-5.3%** | 0.0080 → **0.0071** · **-11.8%** |
| `cabinet_bandage_D-C` | 152 → 101 | 2.57 → **2.19** · **-14.5%** | 0.64 → **0.56** · **-12.5%** | 0.0034 → **0.0030** · **-12.7%** |
| `cabinet_flashlight_D-A` | 165 → 153 | 2.58 → 2.58 · +0.1% | 1.05 → 1.05 · +0.6% | 0.0096 → **0.0092** · **-4.7%** |
| `cabinet_parts_box_D-B` | 135 → 120 | 2.10 → **2.00** · **-4.9%** | 0.70 → **0.67** · **-4.3%** | 0.0094 → **0.0090** · **-4.4%** |

---

## 4. 真机闭环评测结果

筛后策略在 Quanta X1 Pro 上完成 5 任务 × 20 轮共 **100 轮** 连续闭环评测，5 项任务成功率均在 **80%–95%** 之间，整体达 **86.0%**，开门成功率达 **95.0%**，取放成功率达 **87.0%**：

| 任务 ID | 评测轮次 | 开门成功率 | 取放成功率 | 整体成功率 | 失败数 |
|---|---:|---:|---:|---:|---:|
| `cabinet_tape_measure_D-A` | 20 | 100% | 90% | **90%** | 2 |
| `cabinet_screwdriver_D-B` | 20 | 100% | 85% | **85%** | 3 |
| `cabinet_bandage_D-C` | 20 | 95% | 80% | **80%** | 4 |
| `cabinet_flashlight_D-A` | 20 | 80% | 85% | **80%** | 4 |
| `cabinet_parts_box_D-B` | 20 | 100% | 95% | **95%** | 1 |
| **合计** | **100** | **95.0%** | **87.0%** | **86.0%** | **14** |

14 次未成功轮次中，9 次集中在细粒度取放阶段，5 次出现在开门接触阶段，为下一轮数据增补提供了清晰方向；未筛选基线模型的真机对比测试正在进行中，完成后将同步更新。

---

## 5. 实验数据下载

所有脱敏结构化实验记录均通过 SHA-256 校验，可直接下载复核与分析：

| 文件 | 内容 | 下载 |
|---|---|---|
| `catalog.json` | 产物总清单与 SHA-256 校验值 | {download}`catalog.json <x1pro-cabinet-curation/catalog.json>` |
| `main_branch_quality_summary.json` | 9 项数据质量全量统计 | {download}`main_branch_quality_summary.json <x1pro-cabinet-curation/data/main_branch_quality_summary.json>` |
| `projection_alignment_summary.json` | 位姿投影对齐全量汇总统计 | {download}`projection_alignment_summary.json <x1pro-cabinet-curation/data/projection_alignment_summary.json>` |
| `projection_alignment_episodes.csv` | 823 条轨迹位姿投影对齐逐条结果与帧区间 | {download}`projection_alignment_episodes.csv <x1pro-cabinet-curation/data/projection_alignment_episodes.csv>` |
| `task_value_summary.json` | 4 项任务价值全量统计 | {download}`task_value_summary.json <x1pro-cabinet-curation/data/task_value_summary.json>` |
| `robodrop_policy_value.json` | 策略价值 RoboDrop 逐任务评分分布 | {download}`robodrop_policy_value.json <x1pro-cabinet-curation/data/robodrop_policy_value.json>` |
| `screening_summary.json` | 训练筛选统计与剔除原因 | {download}`screening_summary.json <x1pro-cabinet-curation/data/screening_summary.json>` |
| `episode_decisions.csv` | 823 条轨迹逐条决策明细 | {download}`episode_decisions.csv <x1pro-cabinet-curation/data/episode_decisions.csv>` |
| `offline_replay_comparison.json` | 筛选前后离线策略预测误差对比 | {download}`offline_replay_comparison.json <x1pro-cabinet-curation/data/offline_replay_comparison.json>` |
| `real_robot_eval_filtered.json` | 100 轮真机评测汇总与失败记录 | {download}`real_robot_eval_filtered.json <x1pro-cabinet-curation/data/real_robot_eval_filtered.json>` |
| `real_robot_eval_filtered.csv` | 100 轮真机评测逐轮明细 | {download}`real_robot_eval_filtered.csv <x1pro-cabinet-curation/data/real_robot_eval_filtered.csv>` |
