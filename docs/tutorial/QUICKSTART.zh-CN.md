# 快速开始

[返回主页](../../README.zh-CN.md) · [English](QUICKSTART.md)

这是一篇教程：按顺序完成即可得到第一份报告。字段、参数与判断规则的完整说明在[参考](../reference/index.md)，按任务操作在[操作指南](../how-to/index.md)。

本例直接使用公开的 Hugging Face 演示数据集 **[`denght/edc-x1pro-cabinet-quality-demo`](https://huggingface.co/datasets/denght/edc-x1pro-cabinet-quality-demo)**（823 条 Quanta X1 Pro 双臂机器人真实 MCAP 轨迹，覆盖 5 项桌面开柜取物 SOP 任务，CC BY-NC 4.0），完成“下载数据 → 推荐与选择 → 运行质检 → 查看报告 → 导出数据”。配置与原始数据分开，按需替换本机路径。

## 1. 安装环境

```bash
cd /path/to/embodied-data-curation
python -m venv .venv
source .venv/bin/activate
pip install '.[formats]' huggingface_hub
```

Python ≥3.10。基础安装 `pip install .` 仅提供轻量核心，`formats` 提供格式读取器与 CPU 质检依赖，`huggingface_hub` 提供下载公开数据集所需的 `hf` 命令行工具。官方 LeRobot 后端另需 Python ≥3.12 和 `pip install '.[lerobot]'`。视频容器检查还需环境中可用的 `ffmpeg`／`ffprobe`。

<a id="data"></a>
## 2. 准备数据

从 Hugging Face 下载一条样例轨迹（约 53.1 MB）及配套脚本与校验清单：

```bash
DEMO_DIR=./edc-x1pro-cabinet-quality-demo

hf download denght/edc-x1pro-cabinet-quality-demo \
  --repo-type dataset --local-dir "$DEMO_DIR" \
  --include 'data/cabinet_tape_measure_D-A/cabinet_tape_measure_D-A_2026_11_14_16_41_01/*' \
  --include 'examples/*' \
  --include 'manifest.jsonl' --include 'dataset_info.json' --include 'SHA256SUMS'

# 核对已下载文件的完整性
(cd "$DEMO_DIR" && sha256sum --check --ignore-missing SHA256SUMS)

# 查看 MCAP 中的原始通道列表
python examples/quickstart/list_inputs.py \
  "$DEMO_DIR/data/cabinet_tape_measure_D-A/cabinet_tape_measure_D-A_2026_11_14_16_41_01/cabinet_tape_measure_D-A_2026_11_14_16_41_01.mcap"
```

如需下载某个完整任务（例如卷尺任务 `cabinet_tape_measure_D-A`，共 170 条），将第一条 `--include` 改为 `--include 'data/cabinet_tape_measure_D-A/*'`；去掉所有 `--include` 即下载全部 823 条轨迹（共约 39 GB，涵盖 `cabinet_tape_measure_D-A`、`cabinet_screwdriver_D-B`、`cabinet_bandage_D-C`、`cabinet_flashlight_D-A`、`cabinet_parts_box_D-B`）。

| 内容 | 本例样例 |
|---|---|
| 公开数据集 | [`denght/edc-x1pro-cabinet-quality-demo`](https://huggingface.co/datasets/denght/edc-x1pro-cabinet-quality-demo)（CC BY-NC 4.0） |
| 轨迹编号 | `cabinet_tape_measure_D-A_2026_11_14_16_41_01`（SOP01，侧开平开门 `D-A`，红色硬壳卷尺） |
| 机器人／输入 | Quanta X1 Pro，双臂各 6 个关节；单条 ROS 2 MCAP 录制 + `metadata.yaml` |
| 大小／轨迹时长 | 53,109,970 字节（约 53.1 MB）；约 25.09 秒（125,357 条消息） |
| 相机 | 头部、胸前、左右腕部四路 RGB；另有头部深度 |
| 数值 | 双臂关节与末端反馈、主端指令、夹爪、头部及升降状态 |
| 基础配置 | [`configs/robots/x1pro_mcap.yaml`](../../configs/robots/x1pro_mcap.yaml) |
| 源文件 SHA-256 | `621e52ec12b094741682add25edf1400ca688f1ab3a4299c30f3568f94468bc8` |

关节位置单位为 `rad`、角速度单位为 `rad/s`、末端位置三轴坐标单位为 `m`，沿用已确认信息；未确认单位的物理量（如夹爪与力矩）继续显式保留 `unknown`。

## 3. 推荐与运行

先基于 `configs/robots/x1pro_mcap.yaml` 生成仅包含 CPU 质量检查参数的配置（保留原信号映射、单位、时钟与质检阈值，不含需要额外模型权重的任务价值占位项）：

```bash
python "$DEMO_DIR/examples/prepare_quality_config.py" --edc .
```

查看每项算法是否具备输入条件：

```bash
EP="$DEMO_DIR/data/cabinet_tape_measure_D-A/cabinet_tape_measure_D-A_2026_11_14_16_41_01/cabinet_tape_measure_D-A_2026_11_14_16_41_01.mcap"

python examples/quickstart/recommend.py "$EP" \
  --robot configs/robots/x1pro_mcap_quality.yaml
```

运行完整九项 CPU 质量集合并生成 HTML 报告：

```bash
edc batch "$EP" \
  --robot configs/robots/x1pro_mcap_quality.yaml \
  --output ./results/x1pro-sample/report.html \
  --keep ./results/x1pro-sample/details --jobs 1
```

如果下载了单个完整任务或全部 823 条轨迹，可直接用数据集自带的清单脚本批量运行：

```bash
python "$DEMO_DIR/examples/run_quality.py" --dataset "$DEMO_DIR" \
  --task cabinet_tape_measure_D-A \
  --robot configs/robots/x1pro_mcap_quality.yaml \
  --output ./results/x1pro-task/report.html \
  --keep ./results/x1pro-task/details --jobs 4
```

`--keep` 可省略；保留时使用尚不存在的目录。只选部分算法改用 `edc run --algorithm ...`，见[算法运行](../how-to/RUN_AND_SELECT.zh-CN.md#selection)。

<a id="results"></a>
## 4. 查看结果与导出

用浏览器打开 `./results/x1pro-sample/report.html`。`report.json` 是汇总结论，`details` 保存各算法完整输出；`catalog.json` 定位运行记录与证据。也可以直接打开 `$DEMO_DIR/examples/report.html`，查看五类任务各一条轨迹的预生成示例报告（1 条建议保留、4 条建议复核）。

单条样例 `cabinet_tape_measure_D-A_2026_11_14_16_41_01.mcap` 的汇总判定为**建议保留（`keep`）**，九项质量算法均完成检查：

| 算法 | 结果 | 简要说明 |
|---|---|---|
| Structure_Check | 通过 | 结构可读取；记录 5 路相机缺少配对 `camera_info` 与未归属部件通道提示 |
| Numeric_Check | 通过 | 18 项数值检查全部通过（未知单位字段按配置仅查有限值） |
| Action_Smoothness | 通过 | 左右臂保持段抖动均通过（0.09 与 0.17 m/s²，低于复核线 1.0） |
| Check_Timestamp | 通过 | 16 路相对头部相机参考平均 91.3 分（高于 90 通过线） |
| Sync_Check | 通过 | 按录包时间共同时段 25.0 秒 / 全程 25.1 秒（100%） |
| Root_Cause | 通过 | 未检出多路同时中断或周期性时间异常 |
| Dedup_Check | 通过 | 15 项通道均无重复时间戳（0 条） |
| Reset_Detection | 通过 | 起止末端位置均在已标定 Home 容差范围内 |
| Video_Integrity | 通过 | H.264 视频流逐帧解码抽检通过（同时保留腕部个别遮挡／模糊帧记录） |

按质检结果导出“建议保留”（`keep`）的轨迹，原始下载数据保持只读不变：

```bash
edc regenerate ./results/x1pro-sample/report.json \
  --output ./results/x1pro-selected --mode copy
```

推荐、执行成功与质量通过是三个不同概念。本文档只展示必要摘要，完整记录见本地生成的报告。[算法运行](../how-to/RUN_AND_SELECT.zh-CN.md#results)

## 下一步

- 换成自己的数据：先按[数据与机器人配置](../how-to/DATA_AND_ROBOT.zh-CN.md)核对字段与配置。
- 只运行部分检查或调整范围：[算法运行](../how-to/RUN_AND_SELECT.zh-CN.md)。
- 查某项算法的参数、判断与边界：[Data Quality（数据质量）](../reference/ALGORITHMS.zh-CN.md)。
