# Policy Value（策略价值）

[English](POLICY_VALUE.md) · [数据质量](ALGORITHMS.zh-CN.md) · [任务价值](VALUE_ALGORITHMS.zh-CN.md)

RoboDrop 使用 **PI05（π0.5）** 的短期训练反馈，比较示范梯度与同任务验证样本梯度的相容性。算法 ID 为 `RoboDrop`，类别为第三层 `policy_value`，执行粒度为数据集。

[RoboDrop: Curating VLA Post-Training Data via Local Gradient Compatibility](https://arxiv.org/abs/2609.10021) · [RoboDrop](https://github.com/shuiyigong/RoboDrop)

## 输入输出

- 输入：一个本地 LeRobot v2.0/v2.1 LIBERO 格式数据集、准确的 EDC ID、明确且互不重叠的训练／验证划分。两份列表恰好覆盖本次所选轨迹，每个训练任务都有同任务验证轨迹。
- 模型输入：`image` 和 `wrist_image`（256 × 256 RGB）、8 维 `state`、7 维 LIBERO `actions`、任务文本、帧和轨迹编号。其他机器人布局需提供相应模型适配。
- 资源：本地 PI05 权重、分词器、归一化统计、DINOv2 源码和权重。
- 输出：逐训练轨迹原生平均梯度余弦分数、覆盖、实验内排名、按比例筛除建议、按任务着色的散点图、输入映射和来源指纹。越高表示本实验中与验证数据越相容。
- 独立进程执行真实优化器更新，最多一个预热轮次，并遵守 `max_steps` 预算。初始权重和原始数据保持不变，后续策略训练单独进行。

## 1. 环境

以下路径均为示例。使用 Linux x86_64 和具有足够训练显存的 NVIDIA GPU。从固定源码构建 wheel，再创建独立模型环境：

```bash
python -m pip wheel --no-deps /path/to/embodied-data-curation -w /path/to/wheels
git clone https://github.com/shuiyigong/RoboDrop /path/to/RoboDrop
git -C /path/to/RoboDrop checkout 4daf4ecc6652d7270fba7ee93a23bb0c7d734460
git clone https://github.com/huggingface/lerobot /path/to/lerobot
git -C /path/to/lerobot checkout 0cf864870cf29f4738d3ade893e6fd13fbd7cdb5
python -m pip wheel --no-deps /path/to/RoboDrop/packages/openpi-client -w /path/to/wheels
python -m pip wheel --no-deps /path/to/RoboDrop -w /path/to/wheels
python -m pip wheel --no-deps /path/to/lerobot -w /path/to/wheels
python -m pip install /path/to/wheels/embodied_data_curation-0.3.0a2-py3-none-any.whl pyarrow Pillow

edc env create openpi --with shapley \
  --python /path/to/python3.12 --venv /path/to/envs/robodrop \
  --edc-wheel /path/to/wheels/embodied_data_curation-0.3.0a2-py3-none-any.whl \
  --source openpi=/path/to/wheels/openpi-0.1.0-py3-none-any.whl \
  --source openpi-client=/path/to/wheels/openpi_client-0.1.0-py3-none-any.whl \
  --source lerobot=/path/to/wheels/lerobot-0.1.0-py3-none-any.whl
edc env check --venv /path/to/envs/robodrop --imports
```

使用实际生成的完整 wheel 文件名；调用端与工作进程安装同一份 EDC wheel。配方固定 Torch 2.7.1、Transformers 4.53.2，固定 LeRobot 数据接口和视频解码依赖，仅在新环境应用 OpenPI 替换文件。加载模型前核对方法源码。

## 2. 模型

从官方 OpenPI 资源下载 PI05 Base 和 PaliGemma 分词器。将打印的权重路径填入转换命令：

```bash
export OPENPI_DATA_HOME=/path/to/models/openpi
/path/to/envs/robodrop/bin/python -c "from openpi.shared import download; print(download.maybe_download('gs://openpi-assets/checkpoints/pi05_base')); print(download.maybe_download('gs://big_vision/paligemma_tokenizer.model'))"

JAX_PLATFORMS=cpu /path/to/envs/robodrop/bin/python \
  /path/to/RoboDrop/examples/convert_jax_model_to_pytorch.py \
  --checkpoint-dir /path/to/downloaded/pi05_base \
  --config-name pi05_libero_10 --output-path /path/to/models/pi05_base_pytorch

git clone https://github.com/facebookresearch/dinov2 /path/to/models/dinov2
curl -fL https://dl.fbaipublicfiles.com/dinov2/dinov2_vits14/dinov2_vits14_pretrain.pth \
  -o /path/to/models/dinov2_vits14_pretrain.pth
```

`checkpoint` 指向含 `model.safetensors` 的目录，`tokenizer` 指向下载的分词器文件。每次记录 DINOv2 源码／权重指纹，比较实验时保持版本一致。RoboDrop 魔搭已训练模型是筛选后训练的策略，本评分示例从 PI05 Base 开始。

## 3. 数据与划分

可下载上游 [LIBERO-10 数据集](https://www.modelscope.cn/datasets/xrz121/libero_corruption_robodrop)，或使用兼容本地数据。根目录包含 `meta/info.json`、`meta/episodes.jsonl`、`meta/tasks.jsonl` 和 `data/`。先查看 EDC ID：

```python
import edc
with edc.open_dataset("/path/to/libero_10", backend="compat") as dataset:
    for episode in dataset.iter_episodes():
        print(episode.id, episode.selector)
```
明确选择适合目标任务的验证轨迹。目录名不用于猜测验证集或质量标签。为本实验生成归一化统计：

```bash
JAX_PLATFORMS=cpu /path/to/envs/robodrop/bin/python \
  /path/to/RoboDrop/scripts/compute_norm_stats.py \
  --config-name pi05_libero_10 --dataset-root /path/to/libero_10 \
  --assets-base-dir /path/to/assets
```

使用命令打印的 `norm_stats.json` 路径。统计覆盖所提供的数据集；设计独立留出评估时记录这个范围，比较实验时使用同一统计文件。

## 4. 配置与运行

保存为 `robodrop.yaml` 并替换资源及 ID。三个 ID 和 50% 为小规模实验示例，实际划分和筛除比例由用户确定。

```yaml
RoboDrop:
  python: /path/to/envs/robodrop/bin/python
  model: PI05
  checkpoint: /path/to/models/pi05_base_pytorch
  dino_source: /path/to/models/dinov2
  dino_checkpoint: /path/to/models/dinov2_vits14_pretrain.pth
  tokenizer: /path/to/downloaded/paligemma_tokenizer.model
  norm_stats: /path/to/assets/pi05_libero_10/libero_10/norm_stats.json
  train_episode_ids: [libero_10:0, libero_10:157]
  validation_episode_ids: [libero_10:367]
  drop_percent: 50
  max_steps: 220
  batch_size: 2
  validation_episodes_per_refresh: 1
  validation_frame_stride: 10
```

```bash
edc run /path/to/libero_10 --backend compat --algorithm RoboDrop \
  --episode-id libero_10:0 --episode-id libero_10:157 --episode-id libero_10:367 \
  --params /path/to/robodrop.yaml --output /path/to/new-results
```

`--episode-id` 可重复，按稳定 ID 选择；省略时使用全部轨迹，均需归入一个划分。`--params` 覆盖机器人 `checks` 同名参数。策略价值使用 `edc run`，当前分阶段工作流支持数据质量、任务价值、增强和编辑。

`drop_percent` 建议筛除最低分的 `ceil(训练轨迹数 × 百分比 / 100)` 条，同分按原始轨迹编号排序。完整一轮需至少 `ceil(训练总帧数 / batch_size)` 步。预算不足时保留部分分数，`assessment_complete=false`，不给筛除建议。

默认 4096 维草图、每 200 步刷新、最多 10 个同任务视觉邻近样本、相似度温度 0.1、评分时间 0.6。`validation_frame_stride: 10` 仅采样验证帧，训练逐帧评分。每次刷新数量需覆盖所有验证任务。当前为单 GPU 适配，用 `CUDA_VISIBLE_DEVICES` 选择设备，进程内 `device: cuda:0`。

## 5. 结果

`report.html` 展示**模型、比例、完成状态**、逐条分数和建议、任务着色散点图。分数用于实验内比较，不转为质量通过／未通过或跨模型总分。

`catalog.json` 指向 `edc_record_v1` 和 `_runs/<run_id>/RoboDrop/artifacts/dataset/`：

| 文件 | 内容 |
|---|---|
| `episode_scores.json`、`episode_scores.png` | 逐条分数、覆盖、排名、建议及图表 |
| `frame_scores.json` | 原始轨迹／帧编号与余弦分数 |
| `source_mapping.json`、`frame_mapping.json` | EDC selector、划分、模型样本映射 |
| `provenance.json` | 方法、配置、模型、依赖、数据指纹 |
| `native-result.json` | 完整结果、步数、刷新记录、实验指纹 |
| `partial_scores.json`、进程日志 | 已保存进度及中断时的证据 |

执行异常保留证据，记录为 `processing_error`；覆盖不足保持未完成。末尾不足一个 batch 的帧也评分。批量大小、种子、划分和权重均为实验条件，改变后排名可能变化。

## 使用 AI 适配其他模型

> 将 EDC RoboDrop 适配到【模型及版本】。检查 AlgorithmSpec、run(context, params)、Dataset/Episode selector 和模型 forward/loss。保留稳定 ID 和显式互斥训练／验证划分。声明图像、状态、动作、任务、分词器、归一化语义。选择适合逐样本梯度草图的层，比较批量草图与逐样本反向传播，说明梯度相容性或视觉加权变化。保留 PI05，新增显式模型适配和独立依赖版本。加载前记录模型、源码、数据、配置指纹。通过 edc_record_v1 和 catalog 保留带符号分数、部分覆盖和失败证据。补充限预算真实运行、映射／比例测试、HTML 和可运行下载／安装／调用说明。不能仅凭张量形状一致就认为语义适配。

## 来源与许可

RoboDrop 及固定 OpenPI 实现采用 Apache-2.0，复制代码许可见 `LICENSE.upstream`，版本和源码校验值见 `SOURCE.json`。DINOv2 采用 Apache-2.0；PI05/PaliGemma 遵循模型及 Gemma 条款；数据保留自身许可。权重、数据和外部 OpenPI 仓库单独获取。
