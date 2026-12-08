# Task Value（任务价值）

[English](VALUE_ALGORITHMS.md) · [算法运行](../how-to/RUN_AND_SELECT.zh-CN.md) · [算法接入与内化](../how-to/ALGORITHM_INTEGRATION.zh-CN.md)

`task_value` 包含首帧摆放检查、初始状态分布、任务进度归因和人手干预检测。按 ID 选择算法，每项分别保存分布、评分或事件以及对应证据。

| 算法 | 用途 | 主要结果 |
|---|---|---|
| [首帧摆放检查](#initial-placement) | 检查物体初始位置是否符合 SOP 九宫格要求 | 位置偏差、判定、首帧证据 |
| [初始状态分布](#initial-state-distribution) | 统计一批轨迹的初始物体位置分布 | 分布评分、熵、有效比例、热力图 |
| [任务进度归因](#progress-attribution) | 结合画面和物理反馈分析任务回退与停滞 | 子任务进度曲线、归因结论、事件证据 |
| [人手干预检测](#hand-intervention) | 定位人手进入任务区及接触、移动物体的片段 | 干预事件、判定、证据拼图 |

## 安装与调用

先按[模型环境与依赖](MODEL_ENVIRONMENTS.zh-CN.md)准备所选算法的环境和权重。初始状态分布、任务进度归因通过 `python` 参数选择模型环境；首帧摆放、人手干预使用模型环境中的 `edc` 运行。各环境安装相同版本的 EDC。

| 方法 | 另行准备的依赖 |
|---|---|
| 首帧摆放检查 | Torch、Transformers、SAM2，本地 Grounding DINO 和 SAM2 权重；遇到新的 SOP 物体名时用 Qwen3-VL 翻译 |
| 初始分布 | SAM3、Torch、TorchVision、Pillow，本地 SAM3 权重 |
| GRM | Torch、Transformers、vLLM、OpenCV、MoviePy、Matplotlib、本地 GRM；自动分段另需 google-genai |
| 人手干预 | Torch、Transformers，本地 Qwen3-VL 权重（和首帧摆放共用，同一次运行只加载一次） |

各算法的 `SOURCE.json` 记录方法来源、文件校验值及许可状态；模型和数据按各自来源的许可使用。

以下路径均为**示例占位路径**。机器人卡片需先编译，完整 profile 可直接使用；见[Python 接口](../how-to/RUN_AND_SELECT.zh-CN.md#python-api)。

~~~python
from pathlib import Path
import yaml
import edc
profile = yaml.safe_load(Path('/path/to/profile.yaml').read_text())
algorithm_id = 'Initial_State_Distribution'
parameters = yaml.safe_load(Path('/path/to/algorithm-params.yaml').read_text())
with edc.open_dataset('/path/to/dataset', profile=profile) as dataset:
    recommendation = edc.recommend(dataset, params={algorithm_id: parameters})
    result = edc.run(dataset, output='/path/to/new-results',
        algorithm_ids=[algorithm_id], params={algorithm_id: parameters})
~~~

参数遵守各 AlgorithmSpec.parameter_schema，推荐和执行使用同一套参数。

<a id="initial-state-distribution"></a>
## 初始状态分布

调用 ID：`Initial_State_Distribution`。

### 安装环境和下载 SAM3

以下命令在框架源码目录执行，所有 `/path/to/...` 都需要替换为自己的绝对路径。主环境需要 Python 3.10 或以上，模型环境需要 Linux x86_64、Python 3.12 和可用的 NVIDIA GPU。先构建同一个 EDC wheel，供主环境与模型进程安装：

```bash
python -m pip install build
python -m build --wheel --outdir /path/to/edc-dist
python -m pip install '/path/to/edc-dist/embodied_data_curation-0.3.0a2-py3-none-any.whl[formats,initial-state]'
```

从 [SAM3 官方源码](https://github.com/facebookresearch/sam3) 构建固定修订的源码包。只构建 SAM3 wheel，不将源码或权重复制到 EDC 仓库：

```bash
git clone https://github.com/facebookresearch/sam3.git /path/to/sam3-source
git -C /path/to/sam3-source checkout 8f0b7f4d4e7eda2ed606ebde6702c93359ad01da
python -m pip wheel --no-deps /path/to/sam3-source --wheel-dir /path/to/source-wheels

edc env create vision --with initial-state \
  --python /path/to/python3.12 \
  --venv /path/to/envs/initial-state \
  --edc-wheel /path/to/edc-dist/embodied_data_curation-0.3.0a2-py3-none-any.whl \
  --source sam3=/path/to/source-wheels/sam3-0.1.0-py3-none-any.whl
edc env check --venv /path/to/envs/initial-state --imports
```

环境配置固定 Torch 2.8.0、TorchVision 0.23.0、Transformers 4.57.1 和 NumPy 1.26.4。创建新环境时可同时指定 `--with progress --with initial-state`，让两个算法共用该模型环境；各自配置中的 `python` 应指向它。基础安装不引入模型库或权重。

先在 [facebook/sam3 模型页](https://huggingface.co/facebook/sam3) 获得访问权限并接受适用条款，再登录下载。此实现使用原生 `sam3.pt`，不能用 Transformers 的 `model.safetensors` 替代：

```bash
/path/to/envs/initial-state/bin/hf auth login
/path/to/envs/initial-state/bin/python - <<'PYTHON'
from huggingface_hub import hf_hub_download
hf_hub_download(
    repo_id="facebook/sam3",
    filename="sam3.pt",
    revision="3c879f39826c281e95690f02c7821c4de09afae7",
    local_dir="/path/to/models/sam3",
)
PYTHON
```

需要 Hugging Face Mirror 时，在下载终端先设置 `export HF_ENDPOINT=https://hf-mirror.com`；模型权限要求仍然适用。已有完整本地权重可直接复用。所选 `sam3.pt` 的 SHA-256 为 `9999e2341ceef5e136daa386eecb55cb414446a00ac2b55eb2dfd2f7c3cf8c9e`，可以用 `sha256sum /path/to/models/sam3/sam3.pt` 核对。

使用 CUDA 执行 SAM3；上游部分版本的 CPU 路径仍会创建 CUDA 张量。可选空间几何另外需要真实标定；二维运行不需要深度。

### 输入与参数

EDC 通过 `Episode.iter_frames()` 读取每条轨迹指定的初始 RGB 帧，图片和可解码视频均可作为来源；二维分布不要求固定 FPS、三视角同步或物理信号。输入应属于用户确认的同一相机／场景分组。

将以下 `checks` 合并到适用于这批数据的机器人 YAML，保留已有数据和相机映射。所有 `/path/to/...` 均为示例路径，`faceImg` 须替换为实际通道名。

```yaml
checks:
  Initial_State_Distribution:
    channel: faceImg
    checkpoint: /path/to/sam3.pt
    comparison_space: fixed_camera_same_workspace
    objects:
      - name: cup
        prompt: cup
        confidence_threshold: 0.5
    python: /path/to/sam3-env/bin/python
    device: cuda
    frame_index: 0
    grid_size: 8
```

模型环境需要 SAM3、Torch、TorchVision、Pillow 以及与调用环境完全相同的 EDC 方法源码。省略 `python` 时使用当前 Python 环境。

```bash
edc algorithms
edc run /path/to/dataset \
  --robot /path/to/robot-initial-state.yaml \
  --algorithm Initial_State_Distribution \
  --output /path/to/results/initial-state
```

默认统计输入数据集的全部轨迹；`--episode 0` 仅选第一条，用于单条验证。单条轨迹可以验证检测和输出流程，不能据此判断整批数据的覆盖充分性。同一帧内的多个目标实例也参与分布统计。

### 完整示例：一组轨迹的杯子初始分布

从源码仓库复制[初始状态配置](../../configs/robots/initial_state_example.yaml)，填写 `checkpoint`、`python` 和相机通道。选取具有可比较机位和工作区域的轨迹，在数据集根目录用 `dataset.yaml` 明确列出它们：

```yaml
schema_version: 1
id: initial_cup_example
episodes:
  - {id: episode_a, path: episode_a, format: episode}
  - {id: episode_b, path: episode_b, format: episode}
```

这是目录结构范例，`episode_a`／`episode_b` 替换为数据的稳定 ID 和相对路径。每个轨迹目录内保存原 JSON 记录与 `faceImg.mp4`；视频第 0 帧作为输入。原始数据由使用者提供，仓库只提供配置和步骤。若已有框架支持的集合元数据，直接沿用，不重写轨迹边界。

```bash
cp configs/robots/initial_state_example.yaml /path/to/robot-initial-state.yaml
# 编辑上面的配置，填写模型路径、Python 路径和场景分组，然后执行：
edc robot check --robot /path/to/robot-initial-state.yaml --data /path/to/dataset
edc run /path/to/dataset \
  --robot /path/to/robot-initial-state.yaml \
  --algorithm Initial_State_Distribution \
  --output /path/to/results/initial-state
```

打开 `report.html` 查看原生分数，通过 `catalog.json` 找到检测、热力图及统计。核对原始轨迹数、读取错误数、每类有效比例和检测框；记录 `status: completed` 且原生 `assessment_complete: true` 才表示所选二维评估完整。模型无检测时有效比例可为 0，结果会列出无检测轨迹。

分数为 `100 × normalized_entropy × valid_episode_ratio`，**分数范围为 0–100，默认显示分数**。分布统计针对所选样本，同组轨迹应保持可比较的机位和场景。多个实例分别计数，`cup` 不会自动区分第一、第二只杯子。先检查检测框：例如宽泛的 `teapot` 可能同时选中茶壶和烧水壶，应明确目标提示词后重新评估。

### 输出与失败说明

从输出目录的 `catalog.json` 查找本次运行。`_runs/<run_id>/Initial_State_Distribution/records.jsonl` 保存 `edc_record_v1`；原生证据在该算法的 `artifacts/dataset/` 中：

| 文件 | 内容 |
|---|---|
| `initial_state_detections.json` | 逐轨迹目标框、置信度、中心位置和帧来源 |
| `distribution_summary.json` | 网格分布、熵、有效轨迹比例与原生评分 |
| `*-initial.png`、`*-probability.png` | 输入初始帧与各类别概率热力图 |
| `input-mapping.json` | 独立进程模式下的轨迹、通道与帧映射 |
| `provenance.json`、`config.json` | 模型／方法来源和生效参数 |
| `domain-errors.json`、`spatial-errors.json` | 已进入计算阶段的提取与空间计算错误 |

先查看记录中的 `status` 和错误原因：缺模型／依赖、缺通道或帧号越界属于预检诊断；解码或检测过程异常会保留已有证据并记录失败。无检测的轨迹仍计入有效比例的分母。进入执行后，在模型初始化前写入来源文件。


最小参数：

~~~yaml
channel: head_rgb
checkpoint: /path/to/sam3.pt
comparison_space: fixed_camera_same_workspace
objects:
  - name: cup
    prompt: cup
    confidence_threshold: 0.5
frame_index: 0
grid_size: 8
device: cuda
~~~

`comparison_space` 指定可比较的相机／场景分组。每类评分为 `100 × normalized_entropy × valid_episode_ratio`，总分为类别平均；有效比例的分母包含全部所选轨迹。结果保存检测、网格概率、熵、热力图、源帧、selector 和读取／处理错误。

### 可选空间状态

显式 spatial 才计算几何，**不参与二维分数**：

~~~yaml
spatial:
  source: sensor_depth  # 或 monocular_estimate，后者另需 model 本地路径
  unit: m              # 明确 m 或 mm
  registered_to_rgb: true
  registration_id: calibrated_camera_pair
  intrinsics: {fx: 500, fy: 500, cx: 320, cy: 240}
  episodes:
    stable_episode_id:
      path: /path/to/registered-depth.npy
      rgb_frame_index: 0
      depth_source_index: 0
      correspondence_evidence: verified_capture_mapping
~~~

请填写实际相机内参、深度单位和 RGB／深度配准关系，深度图需与 RGB 逐像素对应。输出包括相机坐标、支撑面质量、物体高度和深度来源，单目估计另存模型指纹。深度或平面计算失败时保留二维结果，并记录空间分支的错误。

<a id="progress-attribution"></a>
## 任务进度与停滞归因

调用 ID：`Progress_Stagnation_Attribution`。

### 准备与运行

本例使用已有子任务标注，计算 GRM 进度并结合物理反馈归因。请准备三视角画面、子任务区间、可对齐的源时间，以及左右臂的夹爪开合、负载和末端运动反馈。

#### 1. 安装同一版本的框架与模型环境

在 EDC 源码目录执行以下命令，将 `/path/to/...` 替换为本机路径。主环境使用 Python 3.10 或以上；模型环境需要 Linux x86_64、Python 3.12 和可供 Torch/vLLM 使用的 NVIDIA GPU。显存占用随图片尺寸和运行参数变化。

```bash
python -m pip install build
python -m build --wheel --outdir /path/to/edc-dist
python -m pip install '/path/to/edc-dist/embodied_data_curation-0.3.0a2-py3-none-any.whl[formats,value-inputs]'

edc env create vision --with progress \
  --python /path/to/python3.12 \
  --venv /path/to/envs/progress \
  --edc-wheel /path/to/edc-dist/embodied_data_curation-0.3.0a2-py3-none-any.whl
edc env check --venv /path/to/envs/progress --imports
edc algorithms
```

列表应包含 `Progress_Stagnation_Attribution`。模型环境固定 Torch 2.8.0、Transformers 4.57.1、vLLM 0.11.0；使用下方指定的 GRM 检查点与这组依赖版本。

#### 2. 下载指定 GRM 权重

使用 [Robo-Dopamine-GRM-2.0-8B-Preview](https://huggingface.co/tanhuajie2001/Robo-Dopamine-GRM-2.0-8B-Preview)，下面固定模型修订，下载整个模型目录，包含分片权重、配置、分词器和图片处理资源。下载方式见 [Hugging Face 文档](https://huggingface.co/docs/huggingface_hub/guides/download)。

```bash
/path/to/envs/progress/bin/python - <<'PY'
from huggingface_hub import snapshot_download
snapshot_download(
    repo_id="tanhuajie2001/Robo-Dopamine-GRM-2.0-8B-Preview",
    revision="6521e2661c265b4c5561fd21fa326a975b323718",
    local_dir="/path/to/models/grm",
)
PY
```

需要使用 Hugging Face Mirror 时，在同一个下载终端先设置 `export HF_ENDPOINT=https://hf-mirror.com`，模型 ID 和修订保持一致。示例使用独立模型目录；已有完整本地权重可以直接复用。模型来源和许可按模型卡核对，框架不会将权重打入安装包。

#### 3. 准备数据和完整机器人配置

复制[完整双臂配置示例](../../configs/robots/progress_example.yaml)，按实际数据填写后保存为 `/path/to/robot-progress.yaml`。请填写对应设备和采集批次的通道、单位与标定。已有机器人配置应保留原通道声明，补充相应算法参数。

示例使用一个轨迹目录，包含 `trajectory.json`、`head_rgb.mp4`、`left_rgb.mp4`、`right_rgb.mp4`。JSON 为 `{"data": [...]}`；每行具有以下字段：

| 字段 | 含义与形状 |
|---|---|
| `timestamp` | 记录的采集时间，秒；与声明的视频逐帧映射对应 |
| `left_gripper` / `right_gripper` | 标量开口距离，cm，数值越大越张开 |
| `left_effort` / `right_effort` | 已确认的关节电流数组，A；示例取整个数组的 RMS 作为显式负载代理 |
| `left_xyz` / `right_xyz` | 各自固定坐标系中的末端反馈位置 `[x, y, z]`，m |

仅当采集协议确实声明每帧对应一行时使用示例的 `video_frame_time: rows`。使用其他格式或不同采样率时，沿用对应数据格式与机器人配置的源时间/时钟映射。原始图片序列同样可用，无需先编码视频。

配置已经写全左右臂的 `physical_signals`，包含夹爪、臂负载、显式手部负载代理和末端位置。按实际记录替换字段、单位、开合方向及确认依据；`joint_effort` 的单位以采集协议为准。若实际是力矩，应将负载声明改为 `unit: N*m`、`quantity: torque`，并显式提供适用的两个力矩阈值，不能直接继承 A 阈值。

示例的两个子任务是 `[0, 100)` 和 `[100, 200)`，仅说明区间格式。替换为本条轨迹真实的任务描述与标注；视角覆盖和物理信号必须覆盖需要评估的范围。完整归因需要左右两侧的真实反馈。

示例使用用户自备的轨迹。仓库提供配置模板和运行步骤，数据需包含上述画面、信号和标定。

#### 4. 检查输入并执行

```bash
edc robot check --robot /path/to/robot-progress.yaml --data /path/to/episode
edc run /path/to/episode \
  --robot /path/to/robot-progress.yaml \
  --algorithm Progress_Stagnation_Attribution \
  --output /path/to/new-results
```

`robot check` 检查配置中的通道读取；`edc run` 自动使用 `python` 指定的模型环境执行算法。

#### 5. 查看结果

先打开输出根目录的 `report.html`，通过 `catalog.json` 找到对应记录与证据。完整运行应同时满足：记录 `status: completed`，原生结果 `assessment_complete: true`，`components.segmentation`、`visual`、`physical` 均为 `completed`。本示例的 `filter` 应为 `not_requested`，因为没有选择 v8。

原生输出包含各子任务的进度与模型响应、汇总曲线 `progress_chart.png`、`evaluation_summary.json`、`attribution_result.json` 和 `attribution_report.txt`。归因报告按候选事件列出原始帧／时间、物理结论和判断依据。

输入或标定不足时，结果保留已完成部分并列出缺失项。视频默认关闭，设置 `export_video: true` 可生成复核视频。正常结束后清理本次输入图片缓存，保留源映射和结果证据。


### X1 Pro 非 G 夹爪倒茶示例

[完整 X1 Pro 示例配置](../../configs/robots/x1pro_progress_example.yaml)使用 `faceImg`、`leftImg`、`rightImg` 三视角和 JSON 中的 `timestamp`、`follow_left/right_gripper`、`follow_left/right_joint_effort`、`follow_left/right_position`。夹爪为 cm、数值越大越张开；effort 按本例采集约定声明为 N·m，使用全部七维的 RMS 作为代理，固定变化阈值分别为 0.3／0.2 N·m。这些声明适用于本例，不能推广到所有 X1 Pro 夹爪或导出格式。

子任务取自 `pourtea_lzy_0720@MASTER_SLAVE_MODE@2026_07_20_10_55_07` 的人工标注：原 step 1 为 `[332, 908)` 抓烧水壶，原 step 5 为 `[2808, 4337)` 抓茶壶并向第一只杯子倒茶。评估范围为这两个子任务区间。原生 `subtask_0`／`subtask_1` 按本次选中顺序编号；原标注的 step 与区间保存在 `components.segmentation.intervals`。对应的原 JSON 与三个同名 MP4 应位于轨迹目录；`video_frame_time: rows` 表示采集协议明确的一行对应一帧关系。使用其他轨迹时必须替换真实标注及适用的信号说明。

```bash
cp configs/robots/x1pro_progress_example.yaml /path/to/robot-progress.yaml
# 编辑 model 和 python 的本地路径；其他数据还需更新信号声明及子任务。
edc robot check --robot /path/to/robot-progress.yaml --data /path/to/pourtea-episode
edc run /path/to/pourtea-episode \
  --robot /path/to/robot-progress.yaml \
  --algorithm Progress_Stagnation_Attribution \
  --output /path/to/results/progress
```

请在本机准备示例轨迹。运行后打开 `attribution_report.txt`，按原始帧／源时间查看对应画面，并结合夹爪开合和负载变化复核归因。七维 RMS 同时反映机械臂运动与抓取负载。


### 帧输入与参数

EDC 提供三路原始 RGB 图片，`views` 将 `cam_high`、`cam_left_wrist`、`cam_right_wrist` 绑定到实际通道。`Episode.iter_frames()` 直接读取图片或解码视频；两种存储都向 GRM 提供相同的参考图与前后图像组，仅按需缓存原始图片为 PNG。`frame_interval: 10` 始终表示每隔十个参考帧取样，与播放帧率无关。

以 `cam_high` 为参考，优先按明确的逐行映射配对；否则在共同 clock 或显式时钟映射下选择最近画面，距离相同时选较早帧。支持不同采样率、帧数和可变播放帧率，超出视角覆盖范围的位置记为缺失。`input-mapping.json` 保存轨迹 ID、selector、通道、原始帧号、源／容器／播放时间、配对依据、偏差与覆盖信息。工作流调用还保存上游质量放行记录及数据指纹。

原生结果保留 `subtask_<序号>_<时间戳>/pred_vllm.json` 和原始模型响应，以及汇总 `pred_vllm.json`、`evaluation_summary.json`、`progress_chart.png`、`assessment_report.txt`。`attribution_result.json` 和 `attribution_report.txt`，逐项关联视觉候选、子任务、原始帧、源秒数、物理结论和缺失依据。归因分别使用各子任务曲线，不把新子任务的进度重置用作上一任务的回退证据。

`export_video` 默认 `false`；设为 `true` 才生成各子任务及汇总的 `reward_vis.mp4`，保留左腕／头部／右腕画面和进度变化、累计进度图。视频以 4 FPS 展示采样点；调整 `frame_interval` 会改变所选画面和视频长度，不改变这一展示帧率。画面对应 `input_after_frame_index`，`visualization.json` 记录导出状态；导出异常保留中间结果和图片。

`keep_frame_cache` 默认 `false`。正常处理结束后（包括物理评估未完成），EDC 仅清理本次运行缓存的输入 PNG，保留原始数据、曲线图及已导出视频。`input-mapping.json` 保留源帧号、selector、RGB 校验值和 `edc-frame:` 引用，仍可定位原画面。设为 `true` 可保留缓存；推理、归因或导出发生异常时也保留缓存供排查。秒级停滞评估需要可靠源时间。

参数包含 `model`、`task`、`physical_signals`，以及互斥的 `subtasks` 或 `segmentation`。每个显式子任务填写 `step`、`query`，并选择一种区间：

- `clip_start_sec`／`clip_end_sec`：兼容原秒区间；可选 `subtask_time_basis: playback|source`。未填时，有原始视频播放轴则用播放秒，否则用相对首帧的源时间秒数，并保存实际选择。
- `clip_start_frame`／`clip_end_frame`：原始参考帧的半开区间 `[start, end)`。只有图片顺序、没有可靠时间时使用；与秒区间二选一。

以下配置评估前 100 个参考帧的视觉进度。完整物理归因使用上面的双臂配置示例：

~~~yaml
views: {cam_high: head_rgb, cam_left_wrist: left_rgb, cam_right_wrist: right_rgb}
model: /path/to/local-grm
python: /path/to/model-environment/bin/python
task: pick and place
physical_signals: {}
frame_interval: 10
subtasks:
  - {step: 0, query: pick and place, clip_start_frame: 0, clip_end_frame: 100}
filter_policy: none
~~~

上述路径和通道名均为示例。通过 `edc run` 调用时，将参数放在机器人 YAML 的 `checks.Progress_Stagnation_Attribution` 下；工作流则放在阶段的 `params` 中。命令示例：

~~~bash
edc run /path/to/data --robot /path/to/robot-with-progress.yaml --algorithm Progress_Stagnation_Attribution --output /path/to/new-results
~~~

停滞时长、速度和物理事件窗口使用源时间；只有顺序的图片可计算视觉进度。`max_frame_gap_sec` 已废弃，读取时提示并忽略。采样质量由质量阶段检查。

物理绑定为 left/right → role → 配置，提供 channel、field、反馈语义、可选单位转换、max_gap_sec 和 indices。角色支持 hand_position、hand_load、arm_load、ee_position、arm_velocity、joint_position。机器人辅助信号可显式登记 quantity、source_kind、calibration_status: confirmed 和 calibration_reference；未知单位保持未知。某角色读取失败时保留其他可用信号，末端位置通过 EDC 转为米；插值范围不作为相机帧率质检门槛。

夹爪开合使用以下两种模式，均需在机器人配置中确认语义、单位和标定：

- `grip_mode: references`（默认）：提供 `open_reference` 和 `closed_reference`。
- `grip_mode: native_relative`：提供 `opening_direction` 和 `direction_reference`，使用原始标量的分位数／迟滞规则，保留输入尺度及 0.01 下限。

使用机械臂负载代理夹爪负载时，配置 `hand_load: {proxy_of: arm_load, reference: <适用依据>}`。结果保留代理身份和信号来源。`joint_effort` 的单位按采集协议填写。

电流输入按 RMS 计算，默认规则为 `load_rules: {unit: A, close_delta: 0.3, stagnation_empty_delta: 0.2}`，分别用于闭合前后变化和停滞空抓变化。夹爪分位数、负载基线、标准差和尖峰门限由算法计算。旧 `delta_threshold` 与 `load_rules` 二选一，结果保存实际尺度、有效规则及闭合前后负载。

`evidence_policy` 默认 `confirmed_only`。选择 `allow_provisional` 可使用标记为 `pending` 的夹爪／负载信号作条件归因，仍需填写单位、物理含义、反馈身份、clock 和 `calibration_reference`，并提供明确子任务区间。此模式保存原始声明及逐候选 `provisional` 标记，`assessment_complete: false`；可运行范围为回退／停滞归因。

负载规则也支持已声明的关节力矩 `N*m`，此时必须显式给出 `load_rules.unit: N*m`、`close_delta` 和 `stagnation_empty_delta`，且信号声明 `quantity: torque`。阈值由适用方法／使用者提供，不继承电流默认值；RMS 保留力矩数值，不通过电机常数换算成电流。历史结果字段 `cur_*` 为兼容保留，实际量纲以 `load_rules` 和 `load_sources` 为准。力矩分支只执行回退／停滞归因，未标定的主动抓取扫描和 `training_filter_v8` 电流规则不会据此启用。

`filter_policy` 默认 `none`；显式选择 `training_filter_v8` 才产生建议，不删除、裁剪或启动训练。主动扫描另需手部位置及负载的 `v8_native_scale`：scale、offset、reference、verified: true，表示已验证的原规则量纲映射。时长窗口按源时间计算，恢复规则中的样本计数及数值阈值保持原义。保留失败尝试、后续恢复、版本、区间和原始响应；恢复不撤销失败，失败区间不吞掉下一次夹爪动作。

Gemini 自动分段需显式配置 method: gemini、model、api_key_env、allow_remote_upload: true、description、任务 subtasks。EDC 按源时间生成专用 30 FPS 展示视频，在编码分辨率内保持观测时长，保存 `segmentation-video/video-mapping.json`。特征图、事件日志使用同一源相对展示时间轴，模型区间映射回原始参考帧和源秒数。展示视频采用 30 FPS 编码。双臂需标定开合、米制末端、安培臂负载、弧度关节位置和明确分段量纲；上传由 `allow_remote_upload` 授权，分段状态记录缺失的输入。

结果分别记录分段、视觉评估、物理归因和筛选分支的状态。所选分支全部完成时，`assessment_complete: true`；缺少时间、信号、标定或覆盖时保存已完成部分与缺失原因。工作流依据该字段判断估值是否完成。模型初始化前保存源码、配置和模型指纹；执行异常后，已有图片和中间结果可通过 `catalog.json` 查找。`source_time_sec` 及 hop 时间相对首帧，保留原始帧映射。

## 证据与失败

EDC 用 `edc_record_v1` 保存运行状态、原生结果和证据清单，`catalog.json` 提供文件入口。数据集结果通常在 `artifacts/dataset/`，轨迹结果的位置见清单。四项算法在模型初始化前写入 `provenance.json`，记录参数、源码／模型指纹、依赖及来源。来源保存失败时停止执行；其他执行异常保留已写入的证据和错误信息。

## HTML 结果报告

`edc run` 默认生成简洁的 `report.html`：算法、对象、原生分数、判定、执行状态、简短理由和详细结果链接。通过／未通过沿用算法已有判定；未配置通过阈值时显示“未设判定”，缺信息则显示“未完成”。曲线、热力图、视频和候选明细保留在原始输出中，不在 HTML 展开，也不为报告额外生成视频。`catalog.json` 指向各次运行的 HTML；`--no-html` 可关闭 HTML，JSON 与证据仍保留。分享报告时保留整个输出目录，以保持相对链接有效。

<a id="initial-placement"></a>
## 首帧摆放检查

调用 ID：`Initial_Placement_Assessment`。

检查首帧里 SOP 写的物体是否放在 SOP 指定的桌面九宫格（S08），以及符合描述的物体是否唯一（S19）。Grounding DINO 用 table、tablecloth、desk 分别找桌子，SAM2 抠出后合并，再在两臂之间撒点补全；拟合远边和侧边（一边被挡住时按画面中线对称），用 near_y 补上画面外的近边，透视后均分 3×3。DINO 找候选物体，Qwen3-VL 一次复核所有候选；认可的候选框底边中点离 SOP 格子超过 max_off（默认 0.55）格判可救（SALVAGE），按首帧实际位置改写 SOP 摆放记录即可使用，否则通过；首帧里找不到桌子判需复核。不做缺失检测，没找到的物体不判；扁平／大件物体和同名物体不判位置。符合描述的候选有 2 个及以上时 S19 判未通过。

SOP 要求优先取数据集 metadata 的 `diversity`，否则读源 MCAP 里的 `sop_topic`（默认 `/diversity_data`）。随包词表 `object_names.json` 只读；新物体名翻译保存在本次运行的 `object-names.json`。参数、输出和使用边界见[算法说明](../../src/edc/algorithms/task_value/algorithms/Initial_Placement_Assessment/README.zh-CN.md)。

在已适配数据的机器人 YAML 中加入以下 `checks`，替换模型路径和相机名，保留原通道与时间声明。安装与权重下载见[场景模型运行指南](../how-to/SCENE_MODELS.zh-CN.md)；本算法在执行 `edc` 的环境中运行，需在该环境安装相同版本的 EDC、SAM2、Torch、Transformers 和图片读取依赖。

```yaml
checks:
  Initial_Placement_Assessment:
    channel: rgb/head
    detector: /path/to/models/grounding-dino-tiny
    segmenter: /path/to/models/sam2.1_hiera_small.pt
    segmenter_config: configs/sam2.1/sam2.1_hiera_s.yaml
    model: /path/to/models/Qwen3-VL  # 翻译新的 SOP 物体名时使用
    sop_topic: /diversity_data
    near_y: 1.10
    spread: 1.25
```

```bash
edc run /path/to/episode.mcap \
  --robot /path/to/robot-scene.yaml \
  --algorithm Initial_Placement_Assessment \
  --output /path/to/results/initial-placement
```

通过 `catalog.json` 查找该轨迹的 `result.json` 和 `initial_frame.jpg`。结果包含 `verdict`、`reason`、`assessment_complete`、`sop_diversity`，以及已检测并参与比较的物体的 `sop_cell`、`actual_cell`、`cells_off`、`score`、`box`。`score` 是目标检测置信度，位置偏差用 `cells_off` 表示。未找到桌面、要求检查的物体未检出、被跳过或位置规则不支持时，评估未完成；已确认的位置不符仍判可救。`coverage` 列出已检查与未完成的物体。缺少 SOP 时报告缺输入。换机位或桌面后应核对 `near_y`、`spread`，并查看哪些物体未参与判定。

<a id="hand-intervention"></a>
## 人手干预检测

调用 ID：`Hand_Intervention`。

检查多路相机里有没有人的手／手臂新进入任务区，或碰到、移动任务物体。12 秒一个窗口把每路相机抽帧拼图，交给本地 Qwen3-VL 列候选；相近候选合并后再用更密的帧复核为确认／需复核／排除。有确认判未通过（FAIL），只有需复核或某窗口模型没答出有效结果判需复核。不需要深度、内参和手臂标定。

本方法只检查人手干预，不检查碰撞、洒漏或盖子跌落。参数、输出和使用边界见[算法说明](../../src/edc/algorithms/task_value/algorithms/Hand_Intervention/README.zh-CN.md)。

使用已安装 `scene` 模型依赖的 EDC 环境，在机器人 YAML 中配置实际可用的相机和本地模型：

```yaml
checks:
  Hand_Intervention:
    views: {head: rgb/head, left_wrist: rgb/wrist/left, right_wrist: rgb/wrist/right}
    model: /path/to/models/Qwen3-VL
    task: 将杯子放到指定位置  # 不填时读取 task_topic
    task_topic: /instruction_data
    window_seconds: 12
    scan_fps: 2
    review_fps: 4
```

```bash
edc run /path/to/episode.mcap \
  --robot /path/to/robot-scene.yaml \
  --algorithm Hand_Intervention \
  --output /path/to/results/hand-intervention
```

`scan_fps`、`review_fps` 控制模型抽帧密度，不要求原始视频采用该帧率。画面由 `Episode.iter_frames()` 提供；输入需有可用时间，多视角联合使用须有共同 clock 或明确映射。缺少配置的某个视角时使用其余视角，并在 `missing_views` 与理由中注明；缺失视角、不可比较的 clock 或时间覆盖不完整都会令整体评估未完成。扫描覆盖可比较视角的完整时间范围，不按最短视角截断。`input-mapping.json` 保留原始帧、时间和覆盖信息。

`result.json` 包含整条轨迹的 `verdict`、`reason`、`assessment_complete`、`events`、`scan_failures` 和实际使用视角。事件包含起止秒、`confirmed`／`needs_review`／`rejected`、相关物体及画面依据；未排除事件的拼图保存为 `eventNN_K.jpg`。`scan-responses.json`、`scan-results.json`、`review-results.json` 保留原始回答与事件。扫描或复核没有有效模型回答时，`assessment_complete` 为 `false`，已有事件与证据仍保留。通过 `catalog.json` 查找这些文件，在 `report.html` 查看简洁结论；背景行人、遮挡和疑似接触需要结合拼图复核。

<a id="sobol-coverage"></a>
## Sobol 补覆盖（本地可选插件）

`edc__Initial_State_Coverage` 是单独分发的 `task_value` 插件。取得插件源码后，在运行 EDC 的环境中安装：

```bash
python -m pip install --no-deps /path/to/local-coverage-plugin
edc algorithms
```

输入为初始画面、SOP 允许摆放区域、相机标定、参考轨迹及明确的物体绑定；模型提取另需 SAM3／深度模型与对应依赖。`operation: prepare` 生成配置页面，`recommend` 生成补采建议，`compare` 比较已采摆放与建议。真机模式用 Sobol 生成候选，仿真模式用均匀随机采样，再按覆盖距离选择建议。输出配置、已观察摆放、候选／建议及预览页面，均由 `catalog.json` 发现。

工作流使用 `kind: task_value` 选择此插件。输出用于规划补采摆放；采集后的轨迹可再用 `Initial_State_Distribution` 评估分布。插件来源与许可见其随附说明。
