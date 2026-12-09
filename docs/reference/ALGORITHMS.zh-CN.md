# Data Quality（数据质量）

[返回主页](../../README.zh-CN.md) · [English](ALGORITHMS.md) · [算法运行](../how-to/RUN_AND_SELECT.zh-CN.md)

本页逐项说明内置数据质量算法（默认 9 项 CPU 检查及可选 GPU 项 `Projection_Alignment`）的**输入条件、参数、输出与判断、适用边界**，用于查询，不包含运行步骤。
如何确认输入、选择算法、执行并阅读报告，见[算法运行](../how-to/RUN_AND_SELECT.zh-CN.md)；输出对象的字段见[接口与输出参考](OUTPUTS.zh-CN.md)。

所有参数以安装版算法元数据及源码为准，示例参数不作为跨设备通用标定。共同结果表示为通过、复核、可救、排除；没有检查条件和执行失败与质量判断分开。

<a id="structure-check"></a>
## Structure_Check · 结构检查

- **输入：** 通道目录、已声明相机要求、时长与机器人部件。
- **参数：** 卡片 `data.min_duration_s` 默认3秒；缺失要求由配置决定。
- **输出／判断：** 结构评分、缺失项与时长问题；缺少要求内容或过短会影响结论，过短轨迹可阻止其余检查。
- **边界：** 检查通道、相机与时长等结构条件。
- [实现](../../src/edc/algorithms/data_quality/algorithms/Structure_Check/)

<a id="numeric-check"></a>
## Numeric_Check · 数值检查

- **输入：** 已登记数值；物理子项另需确认语义、SI 单位、标定和对应阈值。
- **参数：** `freeze_min_duration_s` 默认5；卡片可提供 `range`；关节限位和速度上限只读 URDF，没写 URDF 就不查并在报告中写明；`joint_stuck` 需要同臂关节和末端反馈。
- **输出／判断：** 逐字段有限值、超限与冻结事件；NaN／Inf 或明确超限可排除，冻结线索需复核；关节卡住且末端运动可给出可救项及处理建议。
- **边界：** 物理检查按已配置的单位、标定和阈值执行。
- [实现](../../src/edc/algorithms/data_quality/algorithms/Numeric_Check/)

<a id="action-smoothness"></a>
## Action_Smoothness · 动作平滑度

- **输入：** 所选臂的末端 XYZ 反馈，单位m；记录值或显式 URDF 正运动学结果，以及该通道可用时间。
- **方法：** 按通道自身时间分段，用各段中位间隔建立等间隔网格；频域提取保持段振动加速度。没有默认将头部相机作为参考，也不使用固定帧数的 jerk 方法。
- **参数：** `band_hz: [2, 10]`、`band_rate_ratio: 0.4`、`min_rate_hz: 10`；`still_speed_m_s: 0.01`、`still_min_s: 0.3`；`still_review_m_s2: 1.0`。
- **输出／判断：** 各臂保持段 RMS 加速度（m/s²）、事件和冻结线索；只有通过、复核、不适用。运动段数值供参考，不用于排除。
- **边界：** 振动检查需要有效时间和保持段；频段受采样率限制，阈值需场景标定。
- [方法与全部参数](../../src/edc/algorithms/data_quality/algorithms/Action_Smoothness/README.md)

<a id="check-timestamp"></a>
## Check_Timestamp · 时间戳检查

- **输入：** 有效且单位明确的时间；跨通道配对另需可比较时间和参考输入。
- **参数：** `shared_row_max_gap_s` 默认按中位行间隔的 3 倍；`pause_jump_image_frac` 默认 0.26，表示空档前后两帧缩小到 160×120 后，灰度差超过 25 的像素占比阈值。各机型评分标准一致：误差下限为最慢彩色／深度相机帧间隔的 0.495 倍，间隔波动系数 1.5 起扣、3.0 扣满，配对覆盖率 0.85 归零。
- **输出／判断：** 保留间隔、空档和配对指标。至少 4 路且不少于半数有效通道同时停顿 0.3–2.5 秒时，记录暂停窗口，窗口内部不参与节奏与配对扣分。参考相机只按节奏评分，低于其他路平均时才计入均分。时间段重合低于 95% 时，每少 1 个百分点扣 2 分；完全不重合记 0 分。85 分及以上通过，75–85 分复核，低于 75 分排除。相机自身空档超过 `max(2 × 中位帧间隔, 0.2 秒)` 时比较边界两帧；变化像素占比超过 `pause_jump_image_frac` 则整条排除，证据保存在 `pause_boundary_jumps`。缺帧或解码失败时该图像子项标记 `unchecked`，时间评分继续。
- **边界：** 跨通道检查需要独立时间、明确单位及可比较时钟。
- [实现](../../src/edc/algorithms/data_quality/algorithms/Check_Timestamp/)

<a id="sync-check"></a>
## Sync_Check · 采集同步

- **输入：** 多路独立、有效的采集时间，满足共同 clock 或显式映射条件；ROS/MCAP 另用每条消息的录包时间。拆出的通道和源话题同一条时间轴，只算一次。
- **参数：** 没有可调参数（不再有 `primary`、`weights`）。
- **输出／判断：** 两项，没有分数。① 起止和交集（按录包时间，没有录包时间才按采集时间）：共同时段低于全程 80% 排除，低于 95% 或某路晚开始／早结束超过 5 秒复核，并点名差几秒。② 各路时钟（每路自己的“录包时间 − 采集时间”）：各路差出 1 秒以上为时钟没对准，固定偏差可救、偏差在变排除；同一路在数据中变化超过 100 毫秒复核（漂移或跳变）。没有录包时间时第②项没评估完。
- **边界：** 需要独立采集时间；录包延迟按 1 秒／100 毫秒门限评估。逐帧对齐见 Check_Timestamp。
- [实现](../../src/edc/algorithms/data_quality/algorithms/Sync_Check/)

<a id="root-cause"></a>
## Root_Cause · 时间异常归因

- **输入：** 可比较的多路时间及来源分组；时间条件与跨通道检查一致。
- **参数：** `families` 描述哪些通道属于同组来源。
- **输出／判断：** 三项加权，保留事件区间。跨通道长间隔符合系统暂停规则时记 85 分，其余关联长间隔记 60 分，关联短间隔记 70 分；单路独立中断至少 0.5 秒记 70 分并要求复核；周期性空档全部被暂停窗口解释时记 100 分，仍有未解释的周期性空档则记 0 分并排除。系统暂停规则为：单次事件至少 8 路参与且最大空档为 0.3–2.5 秒，或至少 10 路中超过半数出现长空档且有至少 3 次关联事件。时钟漂移与跳变由 `Sync_Check` 检查。
- **边界：** 需要可比较的多源时间；输出用于定位异常来源。
- [实现](../../src/edc/algorithms/data_quality/algorithms/Root_Cause/)

三个时间算法的可选 `record_header_deviation_threshold_ms` 与原时间差证据见[范围与证据参考](EVIDENCE_AND_SCOPE.md)。默认 `null`；补充证据不自动改分。

<a id="dedup-check"></a>
## Dedup_Check · 时间／序列重复

- **输入：** 原始时间值或支持的序列信息；共享时间仅检查一次并保留来源。
- **参数：** 按已选通道与算法声明执行，不把图像重复参数传给本方法。
- **输出／判断：** 重复计数、连续重复片段和已有重复评分。
- **边界：** 检查时间或序号重复；内容重复需另行检查。
- [实现](../../src/edc/algorithms/data_quality/algorithms/Dedup_Check/)

<a id="reset-detection"></a>
## Reset_Detection · 复位检测

- **输入：** 所选臂反馈位置及同机器人、同字段的 Home 与正容差。
- **参数：** 卡片 `home` 可使用关节rad或末端m；双臂须保持同类型和相同卡片容差。完整 profile 也支持明确的逐通道标定。`home` 只填采集团队确认过的姿态；给不出或数据是剪出来的片段时，用 `checks.skip: [Reset_Detection]` 跳过。
- **输出／判断：** 开头／结尾与参考的偏差及复位判断，超出条件需复核。
- **边界：** Home 须匹配关节数、单位、零位和坐标系，并符合任务的初末状态要求。
- [实现](../../src/edc/algorithms/data_quality/algorithms/Reset_Detection/)

<a id="video-integrity"></a>
<a id="view-coverage"></a>
## Video_Integrity · 图像／视频完整性

- **输入：** 所选腕部及明确共享相机的可解码帧／视频。
- **参数：** `input_mode` 为 `auto`／`frames`／`video`；`sample_step` 默认1（逐帧），`downscale` 控制检查尺度；`freeze_min_frames` 默认15源帧（25 FPS 约0.6秒），`freeze_diff_max` 默认0.1（0～255灰度范围）；`freeze_motion_review` 默认空映射；`lens_smudge.frames` 默认 30，`lens_smudge.min_dark` 默认 0.2。
- **输出／判断：** 黑白屏、模糊、异常画面、冻结等候选与计数；当前画面规则中某类问题占抽检帧30%及以上可排除，低比例仍可通过并附数量。镜头污渍采用独立的均匀抽帧：固定位置的柔边圆形暗斑达到暗度阈值时判复核，保留位置、暗度和红框证据；暗度不计入综合分。已有排除结论优先。
- **边界：** 按抽样帧评估画面；容器检查仅适用于视频。污渍子项失败时整体未完成，不判通过；污渍阈值仅针对一种胸部相机污渍校准，固定柔边深色物体可能误报。本方法不检查操作出画或相机朝向。运动联合证据供人工复核。[联合复核参数](EVIDENCE_AND_SCOPE.md)
- [实现](../../src/edc/algorithms/data_quality/algorithms/Video_Integrity/)

镜头污渍通过 `Video_Integrity` 调用。已有 `View_Coverage` 配置须显式将 `frames`、`min_dark` 移入 `Video_Integrity.lens_smudge`，并用 `channels` 选择相机。旧 ID 不再注册，不提供静默别名；历史结果保持原样。

<a id="projection-alignment"></a>
## Projection_Alignment · 位姿投影对齐（可选 GPU 项）

- **输入：** 已标定 RGB 相机（`transforms.cameras.<name>`）、显式 `L`/`R` 末端笛卡尔反馈位置通道（`field: position`、可转 SI 米制、具备已确认 `coordinate_frame` 及到相机坐标系的静态变换路径）、`calibration.Projection_Alignment.status: confirmed`，以及具备共同 clock 或 `transforms.clocks` 显式映射的有效原始时间轴。
- **参数：** `camera`、可选 `camera_channel`、`poses`（`L`/`R` → `{channel, field}`）、`max_time_delta_s`、`sam2_dir`、`sam3_dir`、`model`（`large`/`base_plus`/`small`，默认 `large`）、可选 `channels`（须恰好包含标定相机与全部绑定 pose）、可选 `python`（独立 GPU worker 解释器）、`gpu`、`render_vis`（默认 `false`）。
- **输出／判断：** 将末端位置投影到图像平面，并通过 SAM 3（`"robot arm"` 检测播种与丢跟帧补齐）+ 分窗 SAM 2.1 追踪手臂／夹爪 mask。逐手得分为 mask 可见帧中投影点落在 mask 内或距边缘 ≤ 20 px 的帧占比（末端投出画面计为未命中）。SAM 3 置信度 `< 0.30` 或未追踪到判 `EXCLUDE`（排除）；得分 `< 60.0` 判 `REVIEW`（复核）；`≥ 60.0` 判 `PASS`（通过，mask 可见率 `< 60%` 时保留低覆盖告警）。
- **边界：** 不加入默认 CPU `quality_cpu` 预设，需通过 `--algorithm Projection_Alignment` 或 `--preset quality` 显式调用。依赖 CUDA、本地离线 SAM 2.1/SAM 3 权重与已确认标定；禁止 `coverage_only` 降级、禁止用指令或关节值替代反馈位姿、禁止隐式缩放图像；时间匹配不证明硬件采集同步。
- [方法与调用说明](../../src/edc/algorithms/data_quality/algorithms/Projection_Alignment/README.zh-CN.md)


## 相关页面

- [算法运行](../how-to/RUN_AND_SELECT.zh-CN.md)：预检、执行与报告阅读。
- [接口与输出参考](OUTPUTS.zh-CN.md)：`Item`、`AlgorithmResult` 与结果记录。
- [格式与配置参考](DATA_AND_ROBOTS.zh-CN.md)：各算法依赖的字段、单位与时间声明。
- [范围与证据参考](EVIDENCE_AND_SCOPE.md)：机械臂范围、时间差证据、画面联合复核。
