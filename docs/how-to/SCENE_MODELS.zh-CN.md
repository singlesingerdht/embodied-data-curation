# 运行首帧摆放与人手干预检查

[English](SCENE_MODELS.md) · [任务价值算法](../reference/VALUE_ALGORITHMS.zh-CN.md)

这两项算法直接在执行 `edc` 的环境内加载模型。先准备独立的 `scene` 环境，再用它的 `bin/edc` 运行。下述路径均为**占位示例**，需要替换；真实数据由使用者提供，模型不随框架分发。

## 1. 安装环境

需要 Linux x86_64、Python 3.12、可用 NVIDIA GPU 及兼容 Torch 2.8.0 的驱动。显存需求随模型、视角数和图片尺寸变化；CPU 基础安装不能执行这里的 GPU 方法。

在干净的 EDC 源码目录构建 wheel；不要复用其他版本留下的 `build/` 目录：

```bash
python3.12 -m venv /path/to/envs/edc-tools
/path/to/envs/edc-tools/bin/python -m pip install build wheel setuptools
/path/to/envs/edc-tools/bin/python -m build --wheel --outdir /path/to/edc-dist
/path/to/envs/edc-tools/bin/python -m pip install /path/to/edc-dist/embodied_data_curation-0.3.0a2-py3-none-any.whl
```

从 [SAM2 官方源码](https://github.com/facebookresearch/sam2)构建固定修订的 wheel。`SAM2_BUILD_CUDA=0` 跳过可选 CUDA 扩展编译，模型仍使用 GPU；此方法不启用该扩展的孔洞／碎片后处理。

```bash
git clone https://github.com/facebookresearch/sam2.git /path/to/sam2-source
git -C /path/to/sam2-source checkout 2b90b9f5ceec907a1c18123530e92e794ad901a4
SAM2_BUILD_CUDA=0 /path/to/envs/edc-tools/bin/python -m pip wheel \
  --no-deps --no-build-isolation /path/to/sam2-source --wheel-dir /path/to/source-wheels

/path/to/envs/edc-tools/bin/edc env create vision --with scene \
  --python /path/to/python3.12 --venv /path/to/envs/scene \
  --edc-wheel /path/to/edc-dist/embodied_data_curation-0.3.0a2-py3-none-any.whl \
  --source sam2=/path/to/source-wheels/sam_2-1.0-py3-none-any.whl
/path/to/envs/scene/bin/edc env check --venv /path/to/envs/scene --imports
```

`sam2` 是组件名，上游发行包名为 `SAM-2`。环境固定 Torch 2.8.0、Transformers 4.57.1，并安装 MCAP、HDF5 和视频读取依赖。其他输入格式需准备相应依赖，见[格式支持范围](../reference/DATA_AND_ROBOTS.zh-CN.md)。环境检查不加载模型，也不代表检测准确率验收。

## 2. 下载模型

来源分别为 [Grounding DINO Tiny](https://huggingface.co/IDEA-Research/grounding-dino-tiny)、[SAM2.1 Hiera Small](https://huggingface.co/facebook/sam2.1-hiera-small)和 [Qwen3-VL-4B-Instruct](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct)。示例固定修订，按各模型的许可和访问条款获取。SAM2 使用原生 `sam2.1_hiera_small.pt`，不能用 `model.safetensors` 替代。

```bash
# 可选镜像；不使用镜像时省略下一行。
export HF_ENDPOINT=https://hf-mirror.com
export HF_HOME=/path/to/cache/huggingface
/path/to/envs/scene/bin/python - <<'PYTHON'
from huggingface_hub import snapshot_download, hf_hub_download
snapshot_download(
    'IDEA-Research/grounding-dino-tiny',
    revision='a2bb814dd30d776dcf7e30523b00659f4f141c71',
    local_dir='/path/to/models/grounding-dino-tiny',
    allow_patterns=['*.json', '*.txt', '*.safetensors'],
)
hf_hub_download(
    'facebook/sam2.1-hiera-small', 'sam2.1_hiera_small.pt',
    revision='ee5bba1d82bb8749febdf90f45e84b687142ba03',
    local_dir='/path/to/models',
)
snapshot_download(
    'Qwen/Qwen3-VL-4B-Instruct',
    revision='ebb281ec70b05090aa6165b016eac8ec08e71b17',
    local_dir='/path/to/models/Qwen3-VL-4B-Instruct',
    allow_patterns=['*.json', '*.txt', '*.safetensors'],
)
PYTHON
```

人手干预只使用 Qwen3-VL。首帧摆放使用 DINO + SAM2；新的 SOP 物体名另需 Qwen3-VL 翻译。此处 4B 是明确选择的本地示例模型，不是远程服务；更大检查点需要匹配的资源与单独验证。若下载失败，应保留错误并重试，不能用空目录继续执行。

## 3. 准备输入与调用

复制适用于数据的机器人配置，例如 [X1 Pro MCAP 配置](../../configs/robots/x1pro_mcap.yaml)，替换模型路径，并核对相机通道、单位和时间声明。`edc channels` 可列出实际输入；不能仅凭相机名或相同帧数认定同步。

```bash
/path/to/envs/scene/bin/edc channels /path/to/episode.mcap
/path/to/envs/scene/bin/edc robot check --robot /path/to/robot-scene.yaml --data /path/to/episode.mcap
/path/to/envs/scene/bin/edc run /path/to/episode.mcap \
  --robot /path/to/robot-scene.yaml --algorithm Initial_Placement_Assessment \
  --output /path/to/results/placement
/path/to/envs/scene/bin/edc run /path/to/episode.mcap \
  --robot /path/to/robot-scene.yaml --algorithm Hand_Intervention \
  --output /path/to/results/hand
```

首帧摆放需要 SOP 的物体位置要求。MCAP 默认读取 `/diversity_data`，其他输入可在 `dataset.yaml` 的轨迹 metadata 中提供：

```yaml
schema_version: 1
id: placement_example
episodes:
  - id: example_episode
    path: episode.h5
    format: hdf5
    metadata:
      diversity:
        装有水的杯子在操作面位置: 中上
```

HDF5 示例需在机器人配置中声明实际 RGB 数据集名。若文件中图片数组为 `faceImg` 且只提供首帧，可写：

```yaml
data:
  time_note: First RGB frame only; acquisition time unavailable.
cameras:
  head: {source: faceImg, mount: head}
checks:
  Initial_Placement_Assessment:
    channel: faceImg
    detector: /path/to/models/grounding-dino-tiny
    segmenter: /path/to/models/sam2.1_hiera_small.pt
    model: /path/to/models/Qwen3-VL-4B-Instruct
```

此为结构示例，物体和格子需填写真实 SOP；没有 SOP 不能执行摆放检查。人手干预需在 `checks.Hand_Intervention.task` 写任务说明，或由 MCAP 的 `/instruction_data` 提供。实际参数见[首帧摆放](../reference/VALUE_ALGORITHMS.zh-CN.md#initial-placement)与[人手干预](../reference/VALUE_ALGORITHMS.zh-CN.md#hand-intervention)。

## 4. 查看结果

打开输出目录的 `report.html` 看简洁结论，再按 `catalog.json` 找到每条轨迹的 `result.json`、`provenance.json` 和图片证据。模型初始化前记录源码、配置、依赖和模型文件 SHA-256；失败时保留已写入的文件。

- 首帧摆放：要求格子、检测格子、偏差和 `initial_frame.jpg`。未找到、无法区分或规则不支持的 SOP 物体记录为未完成；已确认的位置违规仍报告未通过。
- 人手干预：候选与复核事件、时间／源帧映射、扫描原始回答和证据拼图。缺视角、时间覆盖不完整、不可比较的 clock 或无效回答会令 `assessment_complete=false`，不能显示完整通过。

运行成功表示程序完成执行；还应核对 `assessment_complete`、判定和证据。少量样例运行不能代替检测准确率评估。两项算法不生成跨算法总分，也不删除原始数据。
