# S07_vision 操作异常检查

[English](README.md) · [来源和许可状态](SOURCE.json)

`data_quality` 层的逐轨迹可选检查。依据已生成的 FLORA Annotation 与 Dense 定位候选窗口，联合头部、左腕、右腕画面和双臂物理证据，识别重试、操作失败、状态回退、无进展和意外物体变化。它不调用 FLORA，不评估训练收益，不加入 `quality_cpu` 或 `quality`。

## 先在本机离线验证

在仓库根目录使用独立的 Python 3.12 环境。运行代码需要 Python ≥3.11，固定依赖需有适用的二进制包，PyAV 需能解码 H.264 并使用 libx264。基础安装仅发现算法。

```sh
python -m pip install -e ".[s07-vision,test]"
edc algorithms
python -B -m pytest tests/edc/s07 -q
```

测试在临时目录生成合成 ROS 2 MCAP、三路 MP4 和侧文件，以固定回答替换传输，不需要密钥。全量开发测试另装 `formats`，选择与 NumPy 1.26.4 兼容的 PyArrow、OpenCV 和 SciPy 版本。

## 准备输入

示例均为合成配置，不含录制数据、真实标定或授权。下列链接相对于源码仓库。

1. 复制[机器人配置](../../../../../../configs/robots/s07_vision.yaml)到本地。使用完整 EDC profile，逐项核对物理话题、左右臂、维度、原始单位、坐标系、时间来源及共同 clock。只在确认原始数值尺度与设备协议、方向和绑定适用后把 `calibration.S07_vision.status` 改为 `confirmed`。每臂的指令和夹爪反馈分别填写 `gripper_polarity`，数值增加代表张开用 1，闭合用 -1，未知用 0。禁止从话题名、符号或任务推断方向。
2. 复制[数据集模板](../../../../../../configs/algorithms/s07_vision_dataset.yaml)为数据根目录的 `dataset.yaml`。每个 `episodes[]` 显式登记稳定 `id`、`format: mcap`、相对 `path` 和 `metadata.S07_vision`。一个 episode 对应一份有索引的 ROS 2 CDR MCAP。不要为同一包重复登记。支持空 selector 或仅按 `edc_channels` 选择完整所需通道，不支持行裁剪。
3. 映射中的 `mcap` 必须解析为当前源文件，`yaml` 指向同目录 ROS bag 的 `metadata.yaml`，核对唯一包名和消息总数。所有侧文件相对于 MCAP 所在目录，禁止越界。每一段分别给出 `unit`、`offset_s`（整集播放秒数）、`first_frame`（从零开始的原始头部帧序号）及 `videos`、`annotation`、`dense` 对照表。每张表的键为 `head_front`、`camera1`（左腕）、`camera3`（右腕）。未分段时 unit 与 episode ID 相同，两项偏移填 0。分段使用独立、文件名安全的标识，按偏移排序。头部视频须按原帧顺序一一导出，不能丢帧、重采样或以 FPS 推算帧号。每段三路视频须有相同播放零点，明确登记 `playback_origin: shared_zero`。
4. 各视角 Annotation JSON 需含 `input_sha256.main`（对应视频的 SHA256）、`duration_s` 及带 `start_s/end_s/caption` 的非空 `segments`。Dense JSONL 需提供 `num_frames`、`duration_s`、有定位的有效证据（如 `invalid_clips: 0`）及带起止秒数与整数 `score` 1、2 或 3 的分段。核对各自来源，Dense 与视频的对应依赖显式映射、时长和帧数。不能仅凭相同时长证明来源。

### 合成目录和分段时间

```text
data/
  dataset.yaml
  capture.mcap
  metadata.yaml
  episode_synthetic/
    head_front.mp4              camera1.mp4              camera3.mp4
    head_front.annotation.json  camera1.annotation.json  camera3.annotation.json
    head_front.dense.jsonl      camera1.dense.jsonl      camera3.dense.jsonl
```

若原包、视频和 FLORA 导出散落在不同目录，先在独立输入目录准备获准使用的逐字节副本，不移动原件。每份 MCAP 单独建一个目录，保留对应 ROS 元数据和原包名。示例也可整体放进 `data/bag_a/`，此时仅将 `episodes[].path` 设为 `bag_a/capture.mcap`，`dataset.yaml` 仍放在 `data/`。算法映射的相对起点始终是该 MCAP 的父目录。不可使用绝对路径、`..` 或越界链接。机器人配置和输出目录单独存放。

单独提供一个局部片段时使用独立 unit，填写实际起点和偏移。所有分段在筛选前都按头部原帧号及真实 PTS 检查，含零候选段。允许可变帧率、时间空档和共帧重叠。共帧播放时间须在时间基量化误差内相容，不同原帧不应出现可证明的逆序。缺少共帧或外部锚点时只能验证已知次序，无法确认空档长度或局部片段的绝对偏移，须与导出记录核对。发现冲突会整集拒绝，不修正偏移或发送请求。

### 通道与时间边界

| 角色 | 原始消息和用途 | 使用的时间 |
|---|---|---|
| 头部 | CompressedVideo，H.264 原包和帧序 | timestamp，采集纳秒 |
| 每臂 command | Float64MultiArray，data[0]，仅指令 | log_time，容器纳秒 |
| 每臂 gripper | JointState，单关节 position 反馈 | header.stamp |
| 每臂 joints | JointState，6 关节位置，rad | header.stamp |
| 每臂 pose | PoseStamped，XYZ 米及 XYZW 四元数，固定坐标系 | header.stamp |

只有反馈头时间全零且配置确认容器时间时沿用原方法的 log_time 回退。夹爪反馈缺失或少于两个样本时保留缺失，不能用指令代替。仍须明确声明该角色。设备反馈和容器时钟须经采集协议确认同域。未支持跨域换算、其他格式或其他 CDR 布局。

EDC 负责轨迹、通道和原始时间证据。为保留包顺序、H.264 负载、原始整数纳秒及夹爪原始尺度，算法按显式绑定只读同一 MCAP，避免重复换算。头部帧亮度互近邻与分段留出验证把原生时间映射到 MP4 播放时间，按原方法保留缺口。核对映射锚点与声明的原始帧序。腕相机沿用近似零偏移，不能用作采集同步证明。

## 运行和外发授权

复制[参数模板](../../../../../../configs/algorithms/s07_vision.yaml)。默认关闭外发，按以下命令运行可核对注册与禁用状态，记录为缺少授权。请替换示例路径。

```sh
edc run ./data --robot ./robot.yaml --algorithm S07_vision --params ./s07_vision.yaml --output ./results/s07
```

**外部推理可能产生费用。** 仅经授权方可把参数文件中的 `allow_external_inference` 改为 `true`，在运行环境安全注入 `S07_TEXT_API_KEY`，使用新输出目录执行。禁止把密钥放进任何配置或命令行参数。推荐阶段不读取凭据。每个窗口最多发一次 POST 到 `https://api.morouter.com/v1/chat/completions`，模型 `qwen3.8-27b`，流式、low、4096 输出 token 上限，最多 4 并发。请求包含固定指令、三路采样 JPEG、帧号和时间、物理变化与静止、时钟缺口、对照线索，以及低优先级的动作文本和 Dense 时间提示。正常和复杂窗口的原始预算参数分别为 26 和 36，实际数量见 prepared.json。外发前确认数据、服务条款和费用授权。

## 结果和恢复

由 `catalog.json` 定位运行记录及 `S07_vision/artifacts/<key>/`。本地 `mapping.json`、`native/sources`、逐窗 frames、observation、coverage、收据、原始回答和 audit 是受控证据。运行元数据含原始来源路径，缓存含图像。不要直接公开运行目录。

- `EVENTS.csv` 以 Episode、异常时间段、异常类别、简要描述展示。原生事件保留稳定 ID、起止秒数、标签、重试序号和来源窗口。多标签只占一行，分别看 `event_count`、`label_counts` 和 `valid_retries`。按目标条件合并跨窗证据，后续恢复不取消已成立的失败。
- `checked/REVIEW` 是有证据的业务异常的呈现策略，机器人操作失败也属于此类。无异常的有效窗口为局部 `checked/PASS`。不自动剔除、挽救或生成综合分。零候选仅完成筛选，视觉项为 `not_applicable`。缺输入、缺标定、缺依赖或执行失败都没有质量结论。
- `screening` 保存分段筛选范围，`visual` 表示候选判别是否全部完成。窗口的 `assessment_complete` 只对应本窗。每个 `assessment_scope` 为一个原始头部帧半开区间，分离的采样区间另列证据报告，空范围用 [0, 0)。腕图保留各自 PTS。局部检查不会让整集通过，查看 `scope_complete` 和 `selection.json`。不要仅据 `completed` 判断整集完成。
- `technical_failure`、`not_sent` 分窗保留为 `failed`，记录为 `processing_error`，其他成功窗口和事件仍保留。核对 `accounting`、claim、submission 和 receipt。相同工作目录内的重新进入要求身份、版本、输入摘要与标定一致，互斥锁防止并发操作，按请求摘要复用有效收据，提交未知不自动重发。只有未提交窗口可继续。EDC CLI 每次建立新 run，不跨 run、跨 episode 复用，重新运行可能再次计费。中断后先核账，禁止删除占位或改写历史记录。
