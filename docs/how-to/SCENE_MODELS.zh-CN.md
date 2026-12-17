# 运行首帧摆放与人手干预检查

[English](SCENE_MODELS.md) · [任务价值算法](../reference/VALUE_ALGORITHMS.zh-CN.md)

这两项算法直接在执行 `edc` 的环境内运行。先准备独立的 `scene` 环境，再用它的 `bin/edc` 运行。下述路径均为**占位示例**，需要替换；真实数据由使用者提供，模型不随框架分发。

## 默认不用 GPU

两项检查默认都只用 CPU：

- **Qwen 视觉模型走 OpenAI 兼容接口**：配置里写 `model: api:模型名`，如 `api:qwen4-35b-a3b`。人手干预用它看拼图，首帧摆放用它复核候选物体、翻译新的 SOP 物体名。图片会发给接口服务方；人手干预的拼图被内容审核拦下时，按时间切成上下两半各问一次。想改用本地模型时，把 `model` 写成 Qwen3-VL 模型目录，这时需要 GPU。
- **首帧摆放用 SAM3 找物体、抠图**：配置项 `sam3` 填 `sam3.pt` 路径。SAM3 按文字找桌面、机械臂和物体，也按点和框抠图，默认在 CPU 上跑（`device: cpu`，每个进程 `cpu_threads: 8` 个线程）。

运行前设置接口地址和密钥：

```bash
export OPENAI_BASE_URL=https://你的服务地址/compatible-mode/v1
export OPENAI_API_KEY=你的密钥   # 不要写进配置文件或仓库
```

## 1. 安装环境

需要 Linux x86_64 和 Python 3.12。在干净的 EDC 源码目录构建 wheel；不要复用其他版本留下的 `build/` 目录：

```bash
python3.12 -m venv /path/to/envs/edc-tools
/path/to/envs/edc-tools/bin/python -m pip install build wheel setuptools
/path/to/envs/edc-tools/bin/python -m build --wheel --outdir /path/to/edc-dist
/path/to/envs/edc-tools/bin/python -m pip install /path/to/edc-dist/embodied_data_curation-0.3.0a2-py3-none-any.whl
```

从 [SAM3 官方源码](https://github.com/facebookresearch/sam3)构建固定修订的 wheel，再创建 `scene` 环境。初始状态分布用的是同一份 SAM3 wheel，`--with scene --with initial-state` 可以共用一个环境：

```bash
git clone https://github.com/facebookresearch/sam3.git /path/to/sam3-source
git -C /path/to/sam3-source checkout 8f0b7f4d4e7eda2ed606ebde6702c93359ad01da
/path/to/envs/edc-tools/bin/python -m pip wheel --no-deps /path/to/sam3-source --wheel-dir /path/to/source-wheels

/path/to/envs/edc-tools/bin/edc env create vision --with scene \
  --python /path/to/python3.12 --venv /path/to/envs/scene \
  --edc-wheel /path/to/edc-dist/embodied_data_curation-0.3.0a2-py3-none-any.whl \
  --source sam3=/path/to/source-wheels/sam3-0.1.0-py3-none-any.whl
/path/to/envs/scene/bin/edc env check --venv /path/to/envs/scene --imports
```

环境固定 Torch 2.8.0、Transformers 4.57.1，并安装 MCAP、HDF5、视频读取和画面质检依赖（含 `xxhash`，可直接用于 `edc batch` 全量检查）。其他输入格式需准备相应依赖，见[格式支持范围](../reference/DATA_AND_ROBOTS.zh-CN.md)。环境检查核对依赖版本和导入状态。

## 2. 下载 SAM3 权重

先在 [facebook/sam3 模型页](https://huggingface.co/facebook/sam3)获得访问权限并接受适用条款，再登录下载。此实现使用原生 `sam3.pt`，不能用 Transformers 的 `model.safetensors` 替代：

```bash
# 可选镜像；不使用镜像时省略下一行。
export HF_ENDPOINT=https://hf-mirror.com
/path/to/envs/scene/bin/hf auth login
/path/to/envs/scene/bin/python - <<'PYTHON'
from huggingface_hub import hf_hub_download
hf_hub_download('facebook/sam3', 'sam3.pt', revision='3c879f39826c281e95690f02c7821c4de09afae7',
                local_dir='/path/to/models')
PYTHON
```

`sam3.pt` 的 SHA-256 为 `9999e2341ceef5e136daa386eecb55cb414446a00ac2b55eb2dfd2f7c3cf8c9e`。Qwen 走接口时不用下载 Qwen 权重；改用本地模型时，另外下载 [Qwen3-VL-4B-Instruct](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct)（修订 `ebb281ec70b05090aa6165b016eac8ec08e71b17`），把目录填到 `model`。

## 3. 准备输入与调用

复制适用于数据的机器人配置，例如 [X1 Pro MCAP 配置](../../configs/robots/x1pro_mcap.yaml)，替换 SAM3 权重路径（或设置 `EDC_MODEL_DIR`），并核对相机通道、单位和时间声明。`edc channels` 可列出实际输入；多视角使用共同 clock 或明确时间映射。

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
    sam3: /path/to/models/sam3.pt
    model: api:qwen4-35b-a3b
```

此为结构示例，物体和格子需填写真实 SOP。没有 SOP，或 SOP 里一个物体位置都没写时，首帧摆放报缺少输入、不参与整条数据的判定。人手干预需在 `checks.Hand_Intervention.task` 写任务说明，或由 MCAP 的 `/instruction_data` 提供。实际参数见[首帧摆放](../reference/VALUE_ALGORITHMS.zh-CN.md#initial-placement)与[人手干预](../reference/VALUE_ALGORITHMS.zh-CN.md#hand-intervention)。

## 4. 查看结果

打开输出目录的 `report.html` 看简洁结论，再按 `catalog.json` 找到每条轨迹的 `result.json`、`provenance.json` 和图片证据。模型初始化前记录源码、配置、依赖和模型文件 SHA-256；失败时保留已写入的文件。

- 首帧摆放：要求格子、检测格子、偏差和 `initial_frame.jpg`。S08 只判位置：未找到或规则不支持的 SOP 物体列在 `coverage`，记为未完成（`assessment_complete=false`），但不改变结论；位置不符判可救（按实际位置改写 SOP 记录）。同一次运行还输出目标唯一性（S19）报告。
- 人手干预：候选与复核事件、时间／源帧映射、扫描原始回答和证据拼图。缺视角、时间覆盖不完整、不可比较的 clock 或无效回答会令 `assessment_complete=false`。

在报告中查看 `assessment_complete`、判定及理由，点击证据链接复核对应画面。
