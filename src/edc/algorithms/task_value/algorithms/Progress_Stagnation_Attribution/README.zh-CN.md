# Progress_Stagnation_Attribution

[English](README.md)

通过 EDC 计算子任务进度，并结合夹爪、负载和末端运动分析回退与停滞。调用 ID：`Progress_Stagnation_Attribution`。方法来源与许可状态见 [SOURCE.json](SOURCE.json)。

## 从准备模型到完整归因

本例使用已有子任务标注，计算 GRM 进度并结合物理反馈归因。请准备三视角画面、子任务区间、可对齐的源时间，以及左右臂的夹爪开合、负载和末端运动反馈。

### 1. 安装同一版本的框架与模型环境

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

### 2. 下载指定 GRM 权重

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

### 3. 准备数据和完整机器人配置

复制[完整双臂配置示例](../../../../../../configs/robots/progress_example.yaml)，按实际数据填写后保存为 `/path/to/robot-progress.yaml`。请填写对应设备和采集批次的通道、单位与标定。已有机器人配置应保留原通道声明，补充相应算法参数。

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

### 4. 检查输入并执行

```bash
edc robot check --robot /path/to/robot-progress.yaml --data /path/to/episode
edc run /path/to/episode \
  --robot /path/to/robot-progress.yaml \
  --algorithm Progress_Stagnation_Attribution \
  --output /path/to/new-results
```

`robot check` 检查配置中的通道读取；`edc run` 自动使用 `python` 指定的模型环境执行算法。

### 5. 确认得到的是完整结果

先打开输出根目录的 `report.html`，通过 `catalog.json` 找到对应记录与证据。完整运行应同时满足：记录 `status: completed`，原生结果 `assessment_complete: true`，`components.segmentation`、`visual`、`physical` 均为 `completed`。本示例的 `filter` 应为 `not_requested`，因为没有选择 v8。

原生输出包含各子任务的进度与模型响应、汇总曲线 `progress_chart.png`、`evaluation_summary.json`、`attribution_result.json` 和 `attribution_report.txt`。归因报告按候选事件列出原始帧／时间、物理结论和判断依据。

输入或标定不足时，结果保留已完成部分并列出缺失项。视频默认关闭，设置 `export_video: true` 可生成复核视频。正常结束后清理本次输入图片缓存，保留源映射和结果证据。


### X1 Pro 非 G 夹爪倒茶示例

[完整 X1 Pro 示例配置](../../../../../../configs/robots/x1pro_progress_example.yaml)使用 `faceImg`、`leftImg`、`rightImg` 三视角和 JSON 中的 `timestamp`、`follow_left/right_gripper`、`follow_left/right_joint_effort`、`follow_left/right_position`。夹爪为 cm、数值越大越张开；effort 按本例采集约定声明为 N·m，使用全部七维的 RMS 作为代理，固定变化阈值分别为 0.3／0.2 N·m。这些声明适用于本例，不能推广到所有 X1 Pro 夹爪或导出格式。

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


## 任务进度与停滞归因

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

## HTML 结果报告

`edc run` 默认生成简洁的 `report.html`：算法、对象、原生分数、判定、执行状态、简短理由和详细结果链接。通过／未通过沿用算法已有判定；未配置通过阈值时显示“未设判定”，缺信息则显示“未完成”。曲线、热力图、视频和候选明细保留在原始输出中，不在 HTML 展开，也不为报告额外生成视频。`catalog.json` 指向各次运行的 HTML；`--no-html` 可关闭 HTML，JSON 与证据仍保留。分享报告时保留整个输出目录，以保持相对链接有效。
