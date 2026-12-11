# Embodied Data Curation Framework · 具身数据整理框架

> **分支与发布。** `main` 是正式发布所用的集成主线；[`leju-kuavo`](https://github.com/singlesingerdht/embodied-data-curation/tree/leju-kuavo) 是机器人数据适配、算法验证及性能优化的实验分支。实验功能通过验证后，经独立 PR 合入 `main`；已发布版本以对应的源码版本为准。

**EDC = Embodied Data Curation**。面向具身数据使用者与算法开发者的数据整理框架。

[English](README.md) · [EDC · 具身数据整理框架](https://singlesingerdht.github.io/embodied-data-curation/index.html) · [公开演示数据集（Hugging Face）](https://huggingface.co/datasets/denght/edc-x1pro-cabinet-quality-demo) · [五任务筛选实验与 HTML 报告](https://singlesingerdht.github.io/embodied-data-curation/experiments/X1PRO_CABINET_CURATION.zh-CN.html) · [快速开始](https://singlesingerdht.github.io/embodied-data-curation/tutorial/QUICKSTART.zh-CN.html) · [数据与机器人配置](https://singlesingerdht.github.io/embodied-data-curation/how-to/DATA_AND_ROBOT.zh-CN.html) · [Data Quality（数据质量）](https://singlesingerdht.github.io/embodied-data-curation/reference/ALGORITHMS.zh-CN.html) · [算法扩展](https://singlesingerdht.github.io/embodied-data-curation/how-to/ALGORITHM_PLUGIN.zh-CN.html)

## 框架概览

**让机器人数据，从“可用”走向“值得学”。** EDC 致力于发现具身数据的潜力，为目标任务和策略模型整理可靠、有价值的数据。

![EDC 框架愿景：让需求决定数据如何进化；跨机器人复用、自动化、有理有据](docs/assets/framework-overview.zh-CN.png)

**用户需求**包括任务与成功条件、目标策略、质量要求和数据／计算预算，适用时提供专家示教或可靠参考数据。框架提供质检报告、问题证据、筛选数据副本或软链接及来源清单。[需求与交付](https://singlesingerdht.github.io/embodied-data-curation/explanation/QUALITY_VALIDATION.zh-CN.html#quality-validation-zh-cn-needs)

- **数据质量｜多种机器人，一套质检方法。** 让不同机器人的数据可被机器正确读取与解释，让质量检查跨设备复用。
- **任务价值｜把人类理解，变成机器的学习信号。** 从专家示范和任务要求中，提炼值得学习的关键动作与纠错经验。
- **策略价值｜让人的目标，与机器的学习在反馈中对齐。** 以目标与参考经验为依据，用模型训练反馈判断哪些数据有助于学习，减少反复真机筛选评估。

在三个层次之上，框架进一步追求两项优势：

- **自动化｜让经验形成判断，让反馈改进选择。** 从专家示教中学习评估依据，用数据与训练反馈支持筛选决策，逐步减少人工评估、规则调整和方法选择。[机制与论文依据](https://singlesingerdht.github.io/embodied-data-curation/explanation/QUALITY_VALIDATION.zh-CN.html#quality-validation-zh-cn-automation)
- **有理有据｜每次取舍，都能追溯依据、检验效果。** 将选择关联到质量证据、任务进展与模型学习信号，记录处理过程，并用独立反馈验证选择。[如何核验选择](https://singlesingerdht.github.io/embodied-data-curation/explanation/QUALITY_VALIDATION.zh-CN.html#quality-validation-zh-cn-evidence)

> EDC 提供 10 项数据质量算法（9 项默认 CPU 检查 + 可选 GPU 项位姿投影对齐）、4 项任务价值算法与策略价值评估，支持报告、证据查看和数据筛选导出。GPU／价值算法的安装与权重下载见[模型准备指南](docs/reference/MODEL_ENVIRONMENTS.zh-CN.md)。

> **长期目标：你提出目标，框架持续自主探索——什么数据值得留，什么经验值得学，下一步该如何改进。**

三个层次、研究支撑与评估方法见[从质量检查到自主数据整理](https://singlesingerdht.github.io/embodied-data-curation/explanation/QUALITY_VALIDATION.zh-CN.html) · [演示文稿](docs/presentations/edc-framework.zh-CN.pptx)。读取器覆盖 LeRobot、HDF5、Parquet、ROS bag、MCAP 等，具体条件见[支持范围](https://singlesingerdht.github.io/embodied-data-curation/reference/DATA_AND_ROBOTS.zh-CN.html#data-and-robots-zh-cn-formats)。

## 最新动态

- **[2026/12]** 发布 [EDC 具身数据采集质检标准（V0.1）](EDC质检标准.md)，规定采集现场逐条质检的检查项、判定规则与处置要求。
- **[2026/12]** 新增可选 GPU 数据质量算法[位姿投影对齐 `Projection_Alignment`](docs/reference/ALGORITHMS.zh-CN.md#projection-alignment)。
- **[2026/12]** 发布 [Quanta X1 Pro 桌面五任务开柜取物筛选实验](docs/experiments/X1PRO_CABINET_CURATION.zh-CN.md)，提供[在线可视化总览与三层交互式报告](https://singlesingerdht.github.io/embodied-data-curation/experiments/X1PRO_CABINET_CURATION.zh-CN.html)，涵盖数据质量、任务价值与策略价值评估及真机验证结果。
- **[2026/12]** 在 Hugging Face 公开发布 [EDC X1 Pro 桌面开柜取物演示数据集](https://huggingface.co/datasets/denght/edc-x1pro-cabinet-quality-demo)，附带可直接运行的质检脚本与示例报告。
- **[2026/12]** 新增策略价值算法 [RoboDrop](docs/reference/POLICY_VALUE.zh-CN.md)，使用 PI05 为逐条轨迹评分，按指定比例给出筛除建议。[论文](https://arxiv.org/abs/2609.10021)。
- **[2026/11]** 新增任务价值算法[首帧摆放检查](docs/reference/VALUE_ALGORITHMS.zh-CN.md#initial-placement)，按 SOP 检查物体的初始位置。
- **[2026/11]** 新增任务价值算法[人手干预检测](docs/reference/VALUE_ALGORITHMS.zh-CN.md#hand-intervention)，定位人手进入任务区及接触、移动物体的片段。
- **[2026/11]** 新增[镜头污渍检测](docs/reference/ALGORITHMS.zh-CN.md#video-integrity)，识别镜头污渍，集成于视频完整性检查。

<details>
<summary>更多更新</summary>

- **[2026/11]** 新增任务价值算法[初始状态分布](docs/reference/VALUE_ALGORITHMS.zh-CN.md#initial-state-distribution)，评估一批轨迹的初始物体位置分布。
- **[2026/11]** 新增任务价值算法[任务进度归因](docs/reference/VALUE_ALGORITHMS.zh-CN.md#progress-attribution)，输出子任务进度曲线与回退、停滞归因。
- **[2026/11]** EDC 首个版本发布，提供 [9 项数据质量算法](docs/reference/ALGORITHMS.zh-CN.md)。

</details>

## 内置算法

算法参考：[Data Quality（数据质量）](docs/reference/ALGORITHMS.zh-CN.md) · [Task Value（任务价值）](docs/reference/VALUE_ALGORITHMS.zh-CN.md) · [Policy Value（策略价值）](docs/reference/POLICY_VALUE.zh-CN.md)。

### 第一层 · 数据质量（`data_quality`）

默认 CPU 质检包含以下 9 项；`Projection_Alignment` 为可选 GPU 质检项，通过 `--algorithm Projection_Alignment`（或 `--preset quality`）显式调用。每项分别给出检查结果和证据。

| 算法名称 | 检查内容 | 最低输入 | 详细文档 |
|---|---|---|---|
| `Structure_Check` | 通道、相机与时长 | 通道目录及结构要求 | [结构检查](https://singlesingerdht.github.io/embodied-data-curation/reference/ALGORITHMS.zh-CN.html#algorithms-zh-cn-structure-check) |
| `Numeric_Check` | 有限值及已配置的物理约束 | 数值字段；物理项另需单位及阈值 | [数值检查](https://singlesingerdht.github.io/embodied-data-curation/reference/ALGORITHMS.zh-CN.html#algorithms-zh-cn-numeric-check) |
| `Action_Smoothness` | 保持段末端振动与读数冻结 | 末端 XYZ 反馈及可用时间轴 | [动作平滑度](https://singlesingerdht.github.io/embodied-data-curation/reference/ALGORITHMS.zh-CN.html#algorithms-zh-cn-action-smoothness) |
| `Check_Timestamp` | 画面与其他数据的时间对应及各路采样节奏 | 有效且单位明确的时间轴 | [时间戳检查](https://singlesingerdht.github.io/embodied-data-curation/reference/ALGORITHMS.zh-CN.html#algorithms-zh-cn-check-timestamp) |
| `Sync_Check` | 各路起止覆盖及时钟偏差 | 独立采集时间及可比较的 clock；时间差另需录包时间 | [采集同步](https://singlesingerdht.github.io/embodied-data-curation/reference/ALGORITHMS.zh-CN.html#algorithms-zh-cn-sync-check) |
| `Root_Cause` | 单路断档、多路同时中断及周期性异常 | 可比较的多路时间及来源分组 | [时间异常归因](https://singlesingerdht.github.io/embodied-data-curation/reference/ALGORITHMS.zh-CN.html#algorithms-zh-cn-root-cause) |
| `Dedup_Check` | 时间戳或序号重复 | 原始时间值或序列信息 | [重复检查](https://singlesingerdht.github.io/embodied-data-curation/reference/ALGORITHMS.zh-CN.html#algorithms-zh-cn-dedup-check) |
| `Reset_Detection` | 开头、结尾与 Home 的距离 | 反馈位置、Home 及容差 | [复位检测](https://singlesingerdht.github.io/embodied-data-curation/reference/ALGORITHMS.zh-CN.html#algorithms-zh-cn-reset-detection) |
| `Video_Integrity` | 图像内容、镜头污渍与视频完整性 | 可解码图像帧或视频 | [图像／视频检查](https://singlesingerdht.github.io/embodied-data-curation/reference/ALGORITHMS.zh-CN.html#algorithms-zh-cn-video-integrity) |
| `Projection_Alignment`（可选 GPU） | 末端位姿投影与 SAM 3/SAM 2.1 手臂 mask 对齐 | 已标定 RGB 相机、米制末端反馈、已确认坐标变换、本地 SAM2/SAM3 与 CUDA | [位姿投影对齐](src/edc/algorithms/data_quality/algorithms/Projection_Alignment/README.zh-CN.md) |

### 第二层 · 任务价值（`task_value`）

用 `edc run --algorithm <算法名>` 选择以下四项算法。各算法说明列出所需输入、模型、配置和结果。

| 算法 | 输入与输出 | 运行要求 |
|---|---|---|
| [首帧摆放检查](src/edc/algorithms/task_value/algorithms/Initial_Placement_Assessment/README.zh-CN.md) | 首帧 RGB 与 SOP 九宫格摆放要求 → 每个物体的 SOP 格子、实际格子与是否报警 | 本地 Grounding DINO + SAM2；SOP 从 MCAP 话题或数据集 metadata 读取 |
| [初始状态分布](src/edc/algorithms/task_value/algorithms/Initial_State_Distribution/README.zh-CN.md) | 初始 RGB 帧、目标类别、SAM3 → 检测、网格分布、熵、有效比例与热力图 | 明确相机／场景分组；深度可选，不参与二维评分 |
| [任务进度归因](src/edc/algorithms/task_value/algorithms/Progress_Stagnation_Attribution/README.zh-CN.md) | 三视角图片／视频、子任务、GRM 与物理反馈 → 进度曲线、回退／停滞归因与证据 | GRM、三视角时间映射、夹爪／负载／末端反馈与标定；复核视频可选 |
| [人手干预检测](src/edc/algorithms/task_value/algorithms/Hand_Intervention/README.zh-CN.md) | 多路 RGB 与任务说明 → 人手入镜、接触或移动物体的时间段、确认／需复核结论与证据拼图 | 本地 Qwen3-VL、多视角时间映射 |

人手干预检测使用本地 Qwen3-VL。首帧摆放检查遇到词表外的物体名时，可复用同一模型翻译。按[模型准备指南](docs/how-to/SCENE_MODELS.zh-CN.md)创建 `scene` 环境，将 [x1pro_mcap.yaml](configs/robots/x1pro_mcap.yaml) 复制为适用于数据的机器人配置，在 `checks` 中替换相机和模型路径（或通过 `EDC_MODEL_DIR` 指向已下载的模型目录），再用该环境的 `edc` 调用：

```bash
/path/to/envs/scene/bin/edc run /path/to/episode.mcap \
  --robot /path/to/robot-scene.yaml \
  --algorithm Initial_Placement_Assessment --algorithm Hand_Intervention \
  --output /path/to/results
```

[安装与调用](docs/reference/VALUE_ALGORITHMS.zh-CN.md) · [独立模型环境](docs/reference/MODEL_ENVIRONMENTS.zh-CN.md) · [首帧摆放与人手干预示例](docs/how-to/SCENE_MODELS.zh-CN.md)。请按各算法说明准备输入、模型依赖和适用标定。

运行后打开 `report.html` 查看分数、判定、完成状态和理由，通过 `catalog.json` 查找详细结果与证据。

### 第三层 · 策略价值（`policy_value`）

[RoboDrop](docs/reference/POLICY_VALUE.zh-CN.md) 使用 PI05（π0.5）短期训练中的梯度相容性，为每条训练轨迹评分。显式配置训练／验证划分和筛除比例，HTML 展示模型、逐条分数、建议和按任务着色的散点图。

```bash
edc run /path/to/libero_10 --backend compat --algorithm RoboDrop \
  --episode-id libero_10:0 --episode-id libero_10:157 --episode-id libero_10:367 \
  --params /path/to/robodrop.yaml --output /path/to/results
```

[环境、模型下载和完整示例](docs/reference/POLICY_VALUE.zh-CN.md) · [参数模板](configs/algorithms/robodrop.yaml)

## 算法目录

```text
src/edc/algorithms/
├── data_quality/algorithms/      # 10 项数据质量算法（9 项 CPU + 可选 GPU 项 Projection_Alignment）
├── task_value/algorithms/
│   ├── Initial_Placement_Assessment/
│   ├── Initial_State_Distribution/
│   ├── Progress_Stagnation_Attribution/
│   └── Hand_Intervention/
├── policy_value/algorithms/
│   └── RoboDrop/                  # PI05 策略价值
├── augmentation/algorithms/      # 数据增强扩展
└── editing/algorithms/           # 数据编辑扩展
```

增强和编辑用于生成或修订数据，可通过插件接入。运行 `edc algorithms` 查看已注册的算法、类别和 ID。

## 架构与模块关系

![EDC 架构](docs/assets/architecture.svg)

- **数据使用者**：提供数据与机器人配置 → 查看推荐并选择算法 → 运行、查看报告及导出数据。
- **算法开发者**：编写算法并声明输入输出 → 注册与验证 → 接入同一套推荐和执行流程。

两类入口共用输入预检、执行与结果记录。[接口类型](https://singlesingerdht.github.io/embodied-data-curation/reference/OUTPUTS.zh-CN.html#outputs-zh-cn-interfaces)

## 安装与快速开始

需要 Python 3.10 或以上（视频检查另需可用的 `ffmpeg`／`ffprobe`）。在仓库源码目录执行，下文直接使用公开的 Hugging Face 演示数据集 **[`denght/edc-x1pro-cabinet-quality-demo`](https://huggingface.co/datasets/denght/edc-x1pro-cabinet-quality-demo)**（823 条 Quanta X1 Pro 双臂机器人原始 MCAP 轨迹，覆盖 5 项桌面开柜取物 SOP 任务，共约 39 GB，CC BY-NC 4.0）。

| 任务目录（`data/<task_id>`） | 门型 | 目标物体 | 轨迹数 |
|---|---|---|---:|
| `cabinet_tape_measure_D-A` | D-A 侧开平开门 | 红色硬壳卷尺 | 170 |
| `cabinet_screwdriver_D-B` | D-B 横向滑移门 | 黄柄螺丝刀 | 201 |
| `cabinet_bandage_D-C` | D-C 前面上翻门 | 蓝色包装绷带卷 | 152 |
| `cabinet_flashlight_D-A` | D-A 侧开平开门 | 黑色手电筒 | 165 |
| `cabinet_parts_box_D-B` | D-B 横向滑移门 | 绿色零件盒 | 135 |

**1. 安装**

```bash
cd /path/to/embodied-data-curation
python -m venv .venv
source .venv/bin/activate
pip install '.[formats]' huggingface_hub
```

**2. 从 Hugging Face 下载公开演示数据**

首次体验可先下载单条样例轨迹（约 53 MB）跑通全流程：

```bash
DEMO_DIR=./edc-x1pro-cabinet-quality-demo

hf download denght/edc-x1pro-cabinet-quality-demo \
  --repo-type dataset --local-dir "$DEMO_DIR" \
  --include 'data/cabinet_tape_measure_D-A/cabinet_tape_measure_D-A_2026_11_14_16_41_01/*' \
  --include 'examples/*' \
  --include 'manifest.jsonl' --include 'dataset_info.json' --include 'SHA256SUMS'

# 核对已下载文件的 SHA-256 校验值
(cd "$DEMO_DIR" && sha256sum --check --ignore-missing SHA256SUMS)
```

> 若需并列运行场景任务价值模型（`Initial_Placement_Assessment` / `Hand_Intervention`），按[模型准备指南](docs/how-to/SCENE_MODELS.zh-CN.md)配置好 `scene` 环境后，设置 `EDC_MODEL_DIR=/path/to/models` 再直接对 [`x1pro_mcap.yaml`](configs/robots/x1pro_mcap.yaml) 运行 `edc batch`，即可自动并列运行数据质量与场景价值算法并输出「数据质量 × 任务价值并列判定」报告。

下载单个完整任务（例如 `cabinet_tape_measure_D-A`）只需将第一条 `--include` 改为 `--include 'data/cabinet_tape_measure_D-A/*'`；去掉所有 `--include` 参数即下载全部 823 条轨迹。[数据说明与完整教程](https://singlesingerdht.github.io/embodied-data-curation/tutorial/QUICKSTART.zh-CN.html#quickstart-zh-cn-data)

**3. 运行质量检查并查看结果**

先从 [`x1pro_mcap.yaml`](configs/robots/x1pro_mcap.yaml) 生成仅含 CPU 质检项的配置，再对单条或整任务运行检查：

```bash
# 生成 configs/robots/x1pro_mcap_quality.yaml（保留原信号映射、单位、时钟与质检阈值）
python "$DEMO_DIR/examples/prepare_quality_config.py" --edc .

# 对单条下载的样例轨迹运行九项质检
edc batch "$DEMO_DIR/data/cabinet_tape_measure_D-A/cabinet_tape_measure_D-A_2026_11_14_16_41_01/cabinet_tape_measure_D-A_2026_11_14_16_41_01.mcap" \
  --robot configs/robots/x1pro_mcap_quality.yaml \
  --output ./results/x1pro-sample/report.html \
  --keep ./results/x1pro-sample/details --jobs 1

# 或对整个已下载任务批量运行（去掉 --task 可运行清单中的全部已下载轨迹）
python "$DEMO_DIR/examples/run_quality.py" --dataset "$DEMO_DIR" \
  --task cabinet_tape_measure_D-A \
  --robot configs/robots/x1pro_mcap_quality.yaml \
  --output ./results/x1pro-task/report.html \
  --keep ./results/x1pro-task/details --jobs 4
```

用浏览器打开 `./results/x1pro-sample/report.html` 查看各项检查的分数、判定、理由和证据（同目录保存 `report.json`；数据集自带的 `./edc-x1pro-cabinet-quality-demo/examples/report.html` 也提供了五类任务各一条的预生成示例报告）。上述单条样例 9 项 CPU 检查均完成，汇总判定为“建议保留”（`keep`）。[快速开始](https://singlesingerdht.github.io/embodied-data-curation/tutorial/QUICKSTART.zh-CN.html)

**4. 导出选中数据（可选）**

根据 batch 的 `report.json`，默认只导出“建议保留”（`keep`）的数据，任选一种方式：

```bash
# 复制数据
edc regenerate ./results/x1pro-sample/report.json --output ./results/x1pro-selected --mode copy

# 或创建指向原数据的软链接
edc regenerate ./results/x1pro-sample/report.json --output ./results/x1pro-selected-links --mode link
```

输出包含数据副本或链接及来源清单 `manifest.json`。原始数据不变；软链接依赖原数据持续存在。[筛选与导出](https://singlesingerdht.github.io/embodied-data-curation/how-to/SELECTION.html)

## 数据与配置

数据集说明文件位置、采集任务，以及每次操作从哪里开始和结束；机器人配置定义字段含义；算法参数定义本次检查范围和判定条件。

**机器人配置说明有哪些臂，算法配置说明本次检查哪些臂。** `arms: all` 检查全部已声明的臂，`[left]`／`[right]` 选择单侧，独立单臂可声明为 `main`。同一机器人配置可用于多个任务。

| 需要做什么 | 文档入口 |
|---|---|
| 查看数据字段、选择格式、说明每次操作的起止位置 | [准备数据](https://singlesingerdht.github.io/embodied-data-curation/how-to/DATA_AND_ROBOT.zh-CN.html#data-and-robot-zh-cn-dataset) |
| 编写机器人 YAML、映射源字段与单／双臂 | [创建机器人 YAML](https://singlesingerdht.github.io/embodied-data-curation/how-to/DATA_AND_ROBOT.zh-CN.html#data-and-robot-zh-cn-robot) |
| 确认源单位、时间来源及 clock | [单位与时间](https://singlesingerdht.github.io/embodied-data-curation/reference/DATA_AND_ROBOTS.zh-CN.html#data-and-robots-zh-cn-units-time) |
| 从 URDF 生成关节链 YAML 并核对配置 | [从 URDF 生成配置片段](https://singlesingerdht.github.io/embodied-data-curation/how-to/DATA_AND_ROBOT.zh-CN.html#data-and-robot-zh-cn-urdf) |
| 配置算法输入、范围和参数 | [查看推荐](https://singlesingerdht.github.io/embodied-data-curation/how-to/RUN_AND_SELECT.zh-CN.html#run-and-select-zh-cn-selection) |

NaN／Inf 检查可直接使用原始数值；物理计算需在机器人配置中提供相应单位。

## 算法推荐与执行

推荐说明哪些算法**完整可运行、部分可运行或不可运行**，并列出可检查范围与缺失条件；是否通过由执行结果判断。

```bash
# 查看数据相关的推荐：此脚本调用 edc.recommend()
python examples/quickstart/recommend.py /path/to/dataset/episode.mcap \
  --robot configs/robots/x1pro_mcap.yaml

# 选择算法；按给定顺序执行
edc run /path/to/dataset/episode.mcap \
  --robot configs/robots/x1pro_mcap.yaml \
  --algorithm Structure_Check --algorithm Numeric_Check \
  --output /path/to/results/selected
```

`run` 保留指定顺序；未选择算法时尝试完整及部分可运行的质量项，并记录缺失条件。`batch` 对单条、多条或目录运行质量集合；`edc algorithms` 仅列登记清单。[Python 接口](https://singlesingerdht.github.io/embodied-data-curation/how-to/RUN_AND_SELECT.zh-CN.html#run-and-select-zh-cn-python-api)

上例生成 `/path/to/results/selected/report.html`，与 batch 使用相同四栏布局；`--no-html` 可关闭单次 HTML，JSON 和证据仍保留。batch 只生成一份汇总 HTML，其 `report.json` 用于筛选导出；`--keep` 可保留各条完整结果。[报告与证据](https://singlesingerdht.github.io/embodied-data-curation/how-to/RUN_AND_SELECT.zh-CN.html#run-and-select-zh-cn-results)

每项保留自身指标与证据，不生成跨算法总分。[从质量检查到自主数据整理](https://singlesingerdht.github.io/embodied-data-curation/explanation/QUALITY_VALIDATION.zh-CN.html)

## 开发者与组织结构

新增质量算法可复用统一的数据读取、输入校验与报告展示。参照现有模板，声明输入和参数并注册后，即可接入同一套推荐与执行流程。

质量算法可继承 `QualityAlgorithm`，返回包含原因、指标和证据的 `Item` 列表；也可返回 `AlgorithmResult`，附一行简短摘要用于报告展示。通用插件使用 `AlgorithmSpec + run(context, params)`。

[算法扩展](https://singlesingerdht.github.io/embodied-data-curation/how-to/ALGORITHM_PLUGIN.zh-CN.html) · [读取器扩展](https://singlesingerdht.github.io/embodied-data-curation/how-to/READER_PLUGIN.zh-CN.html) · [算法接入与内化](docs/how-to/ALGORITHM_INTEGRATION.zh-CN.md) · [贡献指南](CONTRIBUTING.md)

```text
src/edc/
├── data/          # 数据接口、读取器与变换
├── robots/        # 配置编译、部件与通道语义
├── algorithms/    # 三层算法目录、注册、预检与输出接口
├── execution/     # CLI、单次与批量执行
├── workflows/     # 可选阶段编排与复检接口
└── reporting/     # 报告与证据展示
configs/
├── robots/        # 机器人 YAML 与配套 URDF
└── templates/     # 单臂、双臂等配置模板
examples/          # 使用与插件示例
docs/              # 专题文档
tests/             # 契约与实现测试
```
