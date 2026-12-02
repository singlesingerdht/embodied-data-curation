# Quanta X1 Pro 桌面五任务开柜取物筛选实验

[实验与基准](index.md) · [English](X1PRO_CABINET_CURATION.md) · <a href="../_static/experiments/x1pro-cabinet-curation/index.html" target="_blank" rel="noopener">打开独立 HTML 报告总览（main 分支）</a>

本实验记录 **EDC（Embodied Data Curation）** 在 Quanta X1 Pro 双臂机器人桌面开柜取物五任务数据集（823 条公开原始 MCAP 轨迹）上的完整落地验证：
1. **当前 `main` 分支（`1f3ebc3`）全量 9 项质量算法重测**：直接运行最新 9 项内置数据质量检查（含已整合镜头污渍检测的 `Video_Integrity`），生成全部 5 项任务的全新原生交互式 HTML 报告；
2. **数据筛选与策略离线对照**：对比全量未筛选（823 条）与 EDC 筛选组（655 条）在相同 π0.5 SM2SM 配置下的配对同噪声离线开环回放误差（210,946 帧）；
3. **筛后模型实机闭环评测（5×20 = 100 轮）**：实机整体成功率 **86.0%（各任务 80%–95%）**，并附 14 条失败诊断抽检，用于定位后续 rollout 改进方向。

:::{important} 评测口径与证据边界声明
1. **全新 `main` 分支 HTML 报告**：本页挂载的 5 份任务级 HTML 报告均由当前 **`main` 分支（`1f3ebc3`）** 对全部 823 条公开 SOP 命名 MCAP 文件全量实测重新生成，未沿用旧版历史 HTML。
2. **未筛选 vs 筛后配对对照**：数据筛选（823 → 655 条轨迹、261,354 → 210,275 个窗口）与策略层**同进程配对同噪声离线开环回放**（210,946 帧目标动作）均在未筛选基线（823 条）与 EDC 筛后组（655 条）之间严格配对完成。
3. **实机评测与 14 条失败抽检说明**：2026-12-02 筛后模型 5×20 实机闭环评测整体成功率达 **86.0%（各任务 80%–95%）**。14 条失败轨迹仅代表当前筛后策略实机测试中用于定位 rollout 改进方向的局部失败样本，**绝不混标为未筛选基线模型输出**；未筛选全量基线的配对 5×20 实机对比实验目前**尚未完成（Pending）**，完成后将以独立记录追加。
:::

---

## 1. 实验概览与公开数据来源

| 项目 | 说明 |
|---|---|
| 机器人平台 | Quanta X1 Pro 双臂机器人（头部 + 左右腕三视角相机，双臂关节/末端反馈，15 Hz 训练对齐） |
| 公开原始数据集 | [`denght/edc-x1pro-cabinet-quality-demo`](https://huggingface.co/datasets/denght/edc-x1pro-cabinet-quality-demo)（revision `cb0a906f90e0f69221bb06f083972059b308e54a`，CC BY-NC 4.0，823 条原始 MCAP 轨迹） |
| 任务集合 | 5 项桌面开柜取物 SOP 任务，涵盖 3 种柜门机构：`D-A` 侧开平开门、`D-B` 横向滑移门、`D-C` 前面上翻门 |
| 最新 `main` 质检重测 | `main` commit `1f3ebc34140c0801f09f34ec06b4d01ebe2c2d12`（9 项内置 `data_quality` 算法，配置由 `configs/robots/x1pro_mcap.yaml` 派生） |
| 策略训练与筛选对照口径 | 筛选基线 `c93d1dc`（823 → 655 条）；策略 π0.5 SM2SM（OpenPI `6c555fb`，30,000 步 / checkpoint `29999`，`batch_size=32`，`action_horizon=30`，`dim=28`，`seed=42`，15 Hz，每任务独立全范围 min-max 零截断归一化，`gap_threshold=150 ms`） |
| 实机评测口径 | 2026-12-02 筛后模型闭环实机测试，5 任务 × 20 轮 = 100 轮，分阶段记录「开门」与「取放」结果 |

---

## 2. 当前 `main` 分支（`1f3ebc3`）全量 9 项质检重测与全新 HTML 报告

以下 5 份原生 EDC 批量交互式 HTML 报告均由当前 `main` 分支（`1f3ebc3`）运行全部 9 项内置质量算法实时生成（823/823 全部评估完成，**0 运行失败、0 未评估完**）：

- 总览入口：<a href="../_static/experiments/x1pro-cabinet-curation/index.html" target="_blank" rel="noopener">五任务实验 HTML 报告总览页（main 分支）</a>

| 任务 ID（SOP 命名） | 柜门类型 | 目标物体 | 原始轨迹 | `keep`（建议保留） | `review`（建议复核） | `exclude`（含排除项） | 重测耗时（40 并发） | 全新 `main` HTML 报告 |
|---|---|---|---:|---:|---:|---:|---:|---|
| `cabinet_tape_measure_D-A` | D-A 侧开平开门 | 红色硬壳卷尺 | 170 | **65** | 55 | 50 | 150 s | <a href="../_static/experiments/x1pro-cabinet-curation/cabinet_tape_measure_D-A.report.html" target="_blank" rel="noopener">查看报告（170 条）</a> |
| `cabinet_screwdriver_D-B` | D-B 横向滑移门 | 黄柄螺丝刀 | 201 | **33** | 132 | 36 | 173 s | <a href="../_static/experiments/x1pro-cabinet-curation/cabinet_screwdriver_D-B.report.html" target="_blank" rel="noopener">查看报告（201 条）</a> |
| `cabinet_bandage_D-C` | D-C 前面上翻门 | 绷带卷包装 | 152 | **29** | 70 | 53 | 127 s | <a href="../_static/experiments/x1pro-cabinet-curation/cabinet_bandage_D-C.report.html" target="_blank" rel="noopener">查看报告（152 条）</a> |
| `cabinet_flashlight_D-A` | D-A 侧开平开门 | 黑色手电筒 | 165 | **91** | 66 | 8 | 115 s | <a href="../_static/experiments/x1pro-cabinet-curation/cabinet_flashlight_D-A.report.html" target="_blank" rel="noopener">查看报告（165 条）</a> |
| `cabinet_parts_box_D-B` | D-B 横向滑移门 | 绿色零件盒 | 135 | **77** | 47 | 11 | 103 s | <a href="../_static/experiments/x1pro-cabinet-curation/cabinet_parts_box_D-B.report.html" target="_blank" rel="noopener">查看报告（135 条）</a> |
| **合计** | **3 类门型** | **5 类物体** | **823** | **295（35.8%）** | **370（45.0%）** | **158（19.2%）** | **668 s** | <a href="../_static/experiments/x1pro-cabinet-curation/index.html" target="_blank" rel="noopener">总览页</a> |

### 9 项内置算法逐项判定分布（`main` · 823 条）

| 算法 ID | 通过（`PASS`） | 复核（`REVIEW`） | 排除（`EXCLUDE`） | 主要检出说明 |
|---|---:|---:|---:|---|
| `Structure_Check` | 823 | 0 | 0 | 通道结构与时长全部满足 |
| `Numeric_Check` | 802 | 21 | 0 | 21 条存在待复核物理/数值边界提示 |
| `Action_Smoothness` | 823 | 0 | 0 | 保持段抖动与冻结检查全部通过 |
| `Check_Timestamp` | 339 | 328 | 156 | 主要质量区分项：多路时间节奏与画面-动作对齐 |
| `Sync_Check` | 823 | 0 | 0 | 采集覆盖与时钟同步全部通过 |
| `Root_Cause` | 684 | 37 | 102 | 定位单路/多路同时断档与周期异常 |
| `Dedup_Check` | 823 | 0 | 0 | 时间戳与序列号无重复 |
| `Reset_Detection` | 691 | 132 | 0 | 132 条开头/结尾与 Home 位存在偏差提示复核 |
| `Video_Integrity` | 820 | 1 | 2 | 已整合[镜头污渍检测](../reference/ALGORITHMS.zh-CN.md#video-integrity)，检出 2 条排除、1 条复核 |

:::{note} 与历史筛选基线 `c93d1dc` 的口径演进对照
- **自动保留率显著提升**：在历史基线 `c93d1dc` 中，全部未排除轨迹均落入 `review`（0 条 `keep`）；升级到 `main`（`1f3ebc3`）后，**295 条干净轨迹被准确识别为 `keep`（建议保留）**，可直接通过 `edc regenerate` 自动导出。
- **排除判定高度一致**：与 `c93d1dc` 质量排除（145 条）共有 **142 条重合**；`main` 分支新增检出 16 条排除项、3 条由排除降级为复核，总排除 158 条。
- 下方第 3 节与第 4 节的 π0.5 训练与实机评测忠实保留当时用于训练的筛选口径（`c93d1dc` 质检 + 任务价值/原视频复核：823 → 655 条、261,354 → 210,275 个窗口、20 条轨迹 26 段失败动作屏蔽 1,550 窗口），不改写历史训练 provenance。
:::

### 第二层 · 4 项任务价值算法（`task_value`）与第三层 · 策略价值（`policy_value`）

上述 5 份原生 `edc` HTML 报告同时由 `edc.reporting.run.write_run_report` 渲染了全部 4 项内置任务价值算法的完整逐条结果（在打开报告后向下滚动至「任务价值算法结果」即可查看）：

| 任务价值算法 | 823 条全量实测汇总 |
|---|---|
| `Initial_State_Distribution`（初始状态分布） | 5 任务全部 `completed`：因首帧目标物体位于闭合柜门内，4 项闭合门任务按实返回有效检测 0（附不可靠预警），`cabinet_screwdriver_D-B` 检出 41/201 条（score 3.2） |
| `Hand_Intervention`（人手干预检测） | 823 条 `completed`：在 `cabinet_flashlight_D-A` 检出 1 条 `FAIL`（确认人手干预事件），其余 822 条因视角覆盖边界标注 `NEEDS_REVIEW` |
| `Progress_Stagnation_Attribution`（任务进度归因） | 823 条产出原生归因：141 条视觉全轴完成、682 条共享区间完成；共定位 **275 条含回退候选轨迹** 与 **35 条含停滞候选轨迹** |
| `Initial_Placement_Assessment`（首帧摆放检查） | 823 条均如实返回 `missing_input`（该批 MCAP 录包不含 `/diversity_data` 或 SOP 九宫格 metadata，不伪造通过） |
| `RoboDrop`（第三层 · PI05 策略价值） | 全 5 任务（748 条打分轨迹 + 75 条参考轨迹）当前正在运行中，跑完后将直接附入原生 `edc` 策略价值 HTML 报告与散点图 |

---

## 3. 未筛选 vs EDC 筛后：配对同噪声离线回放对照

为在不引入随机采样方差的前提下比较**未筛选全量数据（823 条）**与 **EDC 筛后数据（655 条，剔除 168 条、屏蔽 26 段失败动作 1,550 窗口）**训练得到的策略差异，我们在同一 GPU 进程中加载两套 `step 29999` 权重，对共享有效轨迹注入**完全相同的观测帧、预测起点与随机初始噪声**进行配对开环动作回放（总计 **210,946 帧**目标动作，已剔除 805 帧价值屏蔽片段与 67 帧无效质量帧）：

| 任务 ID | 训练轨迹（未筛 → 筛后） | 对比帧数 | 右臂平移 MAE（mm）<br>未筛 → 筛后（变化） | 右臂旋转 MAE（°）<br>未筛 → 筛后（变化） | 右臂夹爪 MAE（rad）<br>未筛 → 筛后（变化） |
|---|---:|---:|---:|---:|---:|
| `cabinet_tape_measure_D-A` | 170 → 113 | 41,339 | 2.77 → **2.42**（**-12.54%**） | 1.04 → **0.94**（**-9.78%**） | 0.01051 → **0.00904**（**-13.94%**） |
| `cabinet_screwdriver_D-B` | 201 → 168 | 48,137 | 2.68 → **2.47**（**-7.69%**） | 0.95 → **0.90**（**-5.34%**） | 0.00803 → **0.00708**（**-11.81%**） |
| `cabinet_bandage_D-C` | 152 → 101 | 36,621 | 2.57 → **2.19**（**-14.51%**） | 0.64 → **0.56**（**-12.47%**） | 0.00342 → **0.00298**（**-12.71%**） |
| `cabinet_flashlight_D-A` | 165 → 153 | 48,441 | 2.58 → 2.58（+0.14%） | 1.05 → 1.05（+0.64%） | 0.00964 → **0.00919**（**-4.72%**） |
| `cabinet_parts_box_D-B` | 135 → 120 | 36,408 | 2.10 → **2.00**（**-4.90%**） | 0.70 → **0.67**（**-4.28%**） | 0.00939 → **0.00898**（**-4.43%**） |

### 关键观察

1. **筛除收益与原始脏数据占比正相关**：剔除比例最高的两项任务 `cabinet_bandage_D-C`（-33.55%）与 `cabinet_tape_measure_D-A`（-33.53%）获得了最大的动作预测误差降幅（平移误差分别下降 **14.51%** 与 **12.54%**，旋转误差分别下降 **12.47%** 与 **9.78%**）。
2. **夹爪动作全面受益**：5 项任务的夹爪误差全部下降（-4.43% 至 -13.94%），与价值阶段对抓空/失败片段的局部窗口屏蔽一致。
3. **边界说明**：离线开环 MAE 反映策略在共享有效示教分布上的动作拟合精度，**不能直接替代配对真机闭环成功率对照**。

---

## 4. 筛后模型实机闭环评测（86.0%，各任务 80%–95%）与局部失败诊断

2026-12-02 在真实 Quanta X1 Pro 平台上对 EDC 筛后组训练的 5 个任务策略分别进行了连续 20 轮闭环评测（共 100 轮）。所有 5 项任务实机成功率均达到 **80%–95%**，整体成功率 **86.0%（86/100）**：

| 任务 ID | 筛后模型评测轮次 | 开门阶段成功率 | 取放阶段成功率 | 整体任务成功率 | 失败诊断样本数 | 未筛选基线实机评测 |
|---|---:|---:|---:|---:|---:|---|
| `cabinet_tape_measure_D-A` | 20 | 100%（20/20） | 90%（18/20） | **90%（18/20）** | 2 | 实验进行中（Pending） |
| `cabinet_screwdriver_D-B` | 20 | 100%（20/20） | 85%（17/20） | **85%（17/20）** | 3 | 实验进行中（Pending） |
| `cabinet_bandage_D-C` | 20 | 95%（19/20） | 80%（16/20） | **80%（16/20）** | 4 | 实验进行中（Pending） |
| `cabinet_flashlight_D-A` | 20 | 80%（16/20） | 85%（17/20） | **80%（16/20）** | 4 | 实验进行中（Pending） |
| `cabinet_parts_box_D-B` | 20 | 100%（20/20） | 95%（19/20） | **95%（19/20）** | 1 | 实验进行中（Pending） |
| **合计** | **100** | **95.0%（95/100）** | **87.0%（87/100）** | **86.0%（86/100）** | **14** | **实验进行中（Pending）** |

:::{note}
`cabinet_flashlight_D-A` 第 14 轮出现「柜子碰歪」但后续仍完成了目标取放，按严格端到端口径计为「开门失败、取放成功、整体失败」，因此该任务取放成功率为 85%（17/20）、整体成功率为 80%（16/20）。
:::

### 局部失败样本关键帧抽检（14/100，用于 rollout 改进定位）

在 86.0%（各任务 80%–95%）整体成功率下，其余 14 条失败轨迹作为局部诊断样本保留，用于针对性指导下一轮 rollout 优化与数据增补（关键帧按容器播放时间 `container/playback` 抽取 15% / 50% / 85% 进度帧，仅作视觉归因，不用于采集同步结论）：

<figure>
  <a href="../_static/experiments/x1pro-cabinet-curation/failed_rollouts_collage.jpg" target="_blank" rel="noopener">
    <img src="../_static/experiments/x1pro-cabinet-curation/failed_rollouts_collage.jpg" alt="筛后模型实机评测 14 条局部失败诊断样本关键帧拼图（2×7 网格，每条含 15%/50%/85% 时刻）" style="width:100%; border-radius:8px; border:1px solid #d9e2ec;">
  </a>
  <figcaption>点击图片查看原图（1920×1442）。14 条样本均来自 2026-12-02 筛后模型 5×20 实机测试（86% 整体成功率下的局部失败案例）。</figcaption>
</figure>

| # | 任务 ID | 轮次 | 脱敏评测编号 | 开门阶段 | 取放阶段 | 归因备注 |
|---:|---|---:|---|---|---|---|
| 01 | `cabinet_tape_measure_D-A` | #4 | `cabinet_tape_measure_D-A_eval_2026_12_02_09_47_30` | 成功 | 失败 | `pick_place:失败` |
| 02 | `cabinet_tape_measure_D-A` | #19 | `cabinet_tape_measure_D-A_eval_2026_12_02_10_02_20` | 成功 | 失败 | `pick_place:失败` |
| 03 | `cabinet_screwdriver_D-B` | #4 | `cabinet_screwdriver_D-B_eval_2026_12_02_10_42_15` | 成功 | 失败 | `pick_place:失败` |
| 04 | `cabinet_screwdriver_D-B` | #8 | `cabinet_screwdriver_D-B_eval_2026_12_02_10_44_49` | 成功 | 失败 | `pick_place:失败` |
| 05 | `cabinet_screwdriver_D-B` | #12 | `cabinet_screwdriver_D-B_eval_2026_12_02_10_46_56` | 成功 | 失败 | `pick_place:失败` |
| 06 | `cabinet_bandage_D-C` | #3 | `cabinet_bandage_D-C_eval_2026_12_02_11_35_51` | 失败 | 失败 | `door:失败; pick_place:失败` |
| 07 | `cabinet_bandage_D-C` | #4 | `cabinet_bandage_D-C_eval_2026_12_02_11_36_41` | 成功 | 失败 | `pick_place:失败` |
| 08 | `cabinet_bandage_D-C` | #7 | `cabinet_bandage_D-C_eval_2026_12_02_11_38_38` | 成功 | 失败 | `pick_place:失败` |
| 09 | `cabinet_bandage_D-C` | #18 | `cabinet_bandage_D-C_eval_2026_12_02_11_45_16` | 成功 | 失败 | `pick_place:失败` |
| 10 | `cabinet_flashlight_D-A` | #2 | `cabinet_flashlight_D-A_eval_2026_12_02_10_10_41` | 失败 | 失败 | `door:失败; pick_place:失败` |
| 11 | `cabinet_flashlight_D-A` | #12 | `cabinet_flashlight_D-A_eval_2026_12_02_10_19_11` | 失败（柜子碰歪） | 失败 | `door:柜子碰歪; pick_place:失败` |
| 12 | `cabinet_flashlight_D-A` | #14 | `cabinet_flashlight_D-A_eval_2026_12_02_10_20_34` | 失败（柜子碰歪） | 成功 | `door:柜子碰歪` |
| 13 | `cabinet_flashlight_D-A` | #20 | `cabinet_flashlight_D-A_eval_2026_12_02_10_23_25` | 失败（柜门卡住） | 失败 | `door:柜门卡住; pick_place:失败` |
| 14 | `cabinet_parts_box_D-B` | #15 | `cabinet_parts_box_D-B_eval_2026_12_02_11_07_19` | 成功 | 失败 | `pick_place:失败` |

诊断小结：
- **9/14 例发生在开门成功后的细粒度取放阶段**（抓取偏位或放置未落稳）；
- **柜体/门机构扰动主要集中在 `cabinet_flashlight_D-A`**（2 例柜子碰歪、1 例柜门卡住、1 例开门失败），提示后续数据增补与 rollout 优化可重点覆盖 `D-A` 开门接触恢复与初始柜体位姿扰动。

---

## 5. 结构化实验产物与可复现下载

所有结构化数据均已完成严格 SOP 脱敏并通过 SHA-256 清单校验（完整静态 HTML 报告与失败关键帧拼图托管于文档站 `_static/experiments/x1pro-cabinet-curation/`，不打入 PyPI 基础安装包）：

| 文件 | 用途 | 下载 |
|---|---|---|
| `catalog.json` | 实验产物总清单与全部文件 SHA-256 校验值 | {download}`catalog.json <x1pro-cabinet-curation/catalog.json>` |
| `main_branch_quality_summary.json` | 当前 `main`（`1f3ebc3`）9 项质检全量 823 条重测汇总与逐算法统计 | {download}`main_branch_quality_summary.json <x1pro-cabinet-curation/data/main_branch_quality_summary.json>` |
| `task_value_summary.json` | 4 项内置任务价值算法（初始分布/人手干预/进度归因/首帧摆放）823 条全量汇总 | {download}`task_value_summary.json <x1pro-cabinet-curation/data/task_value_summary.json>` |
| `screening_summary.json` | 策略训练筛选汇总（823 → 655 轨迹、窗口数、剔除原因与价值屏蔽） | {download}`screening_summary.json <x1pro-cabinet-curation/data/screening_summary.json>` |
| `episode_decisions.csv` | 全部 823 条轨迹的 `main` 重测判定与历史训练筛选决策对照表 | {download}`episode_decisions.csv <x1pro-cabinet-curation/data/episode_decisions.csv>` |
| `offline_replay_comparison.json` | 未筛选（823）vs 筛后（655）配对同噪声离线回放指标 | {download}`offline_replay_comparison.json <x1pro-cabinet-curation/data/offline_replay_comparison.json>` |
| `real_robot_eval_filtered.json` | 筛后模型 5×20 实机评测汇总（86.0%）、14 条失败诊断与基线 `pending` 状态 | {download}`real_robot_eval_filtered.json <x1pro-cabinet-curation/data/real_robot_eval_filtered.json>` |
| `real_robot_eval_filtered.csv` | 筛后模型 100 轮实机评测逐轮明细表 | {download}`real_robot_eval_filtered.csv <x1pro-cabinet-curation/data/real_robot_eval_filtered.csv>` |
