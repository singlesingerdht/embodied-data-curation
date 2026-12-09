# 视频完整性（Video_Integrity）

检查选定 RGB 通道的画面质量和镜头污渍；对于视频输入，同时检查视频容器健康。每路相机单独保留结果与证据，不要求 GPU 或模型。

## 输入与运行

提供可解码的 RGB 帧或视频，通过 EDC 数据读取接口运行。深度图不作为 RGB 输入。

在仓库根目录运行，将示例路径替换为实际数据、机器人配置和输出位置：

```bash
edc run /path/to/dataset --robot /path/to/robot.yaml --algorithm Video_Integrity --output /path/to/results/video-integrity
```

在机器人 YAML 的 `checks.Video_Integrity` 中配置检查参数，或通过算法参数文件／Python `params` 传入：

```yaml
checks:
  Video_Integrity:
    input_mode: auto
    sample_step: 1
    freeze_min_frames: 15
    freeze_diff_max: 0.1
    downscale: 4
    lens_smudge:
      frames: 30
      min_dark: 0.2
```

| 参数 | 默认值 | 含义 |
|---|---|---|
| `channels` | 由检查范围选择 | 指定 RGB 通道或配置中的逻辑名 |
| `input_mode` | `auto` | 按读取器声明的原生存储选择；可显式指定 `frames` 或 `video` |
| `sample_step` | `1` | 默认逐帧检查；增大可加速，但可能漏掉短冻结 |
| `downscale` | `4` | 宽高各自缩小倍数；设为 `1` 保持原分辨率 |
| `freeze_min_frames` | `15` | 冻结候选最短源帧跨度，含首末帧；25 FPS 时约 0.6 秒，需按帧率调整 |
| `freeze_diff_max` | `0.1` | 缩小后灰度图的平均绝对差上限（0～255）；设为 `0` 要求精确相等 |
| `freeze_motion_review` | 空映射 | 将冻结候选关联到明确配置的运动反馈，提供复核线索 |
| `lens_smudge.frames` | `30` | 每路均匀抽取的污渍检查帧数，独立于 `sample_step`；短序列使用全部不同帧 |
| `lens_smudge.min_dark` | `0.2` | 暗斑中心相对周围亮度的暗度阈值，达到阈值判复核 |

`frames` 直接读取图像，不编码整段 MP4，也不执行视频容器检查；不能设置视频综合分权重。
`video` 使用原视频或按需物化的视频；物化需要明确帧率或有效时间轴，不能据此证明原编码完整性或采集同步。
画面检查使用 OpenCV、NumPy 和 xxhash；视频路径还需要 ffmpeg 与 ffprobe。

冻结检查先比较灰度哈希；哈希不同时，当前帧与前一帧、候选起始帧的平均绝对差均不超过 `freeze_diff_max` 才延续候选，避免缓慢漂移串成长段。累计比例使用候选首末已检查源帧之间的闭区间跨度；不外推未检查的尾帧。达到 15 帧只形成候选，累计比例达到 30% 才触发冻结排除。自然静止也可能形成候选，不能据此认定采集故障。

显式设置的 `sample_step` 仍生效；原有 `sample_step: 5` 配置需改为 `1` 才逐帧检查。

## 输出与判断

- 画面结果包含黑屏、白屏、花屏、冻结、遮挡、模糊、曝光和偏色等检测结果、数量、比例和相关帧证据。
- 画面检查的默认排除比例为 `0.3`；参与判断的最严重问题比例达到该值时排除。持续偏色按独立规则处理，完整阈值见输出中的 `frame_quality.thresholds`。
- 低比例异常可以通过并保留数量；方法返回的复核候选会作为 `method_verdict` 保留。框架适配器的最终判断以实际结果为准。
- 镜头污渍检查寻找固定位置、超过 90% 采样帧偏暗、中心浓而边缘虚、向八个方向变淡的圆形暗斑。达到 `lens_smudge.min_dark` 判复核；已有画面排除结论仍优先。原生 `lens_smudge` 保存暗度、位置、抽样帧号、完成状态和开头／中间／结尾三帧红框证据。暗度是相对亮度指标，不参与视频综合分。
- 原生图片或原视频的污渍检查与画面检查共用读取过程；若视频检查使用重新编码的预览，污渍检查另读原始帧，避免压缩影响暗度，不为污渍检查编码视频。子检查读取、计算或证据保存失败时保留已有结果，标记执行失败与 `assessment_complete=false`。输出文件通过 `catalog.json` 查找，HTML 保留简洁结论与理由。
- 图像输入的顶层综合分为 `null`，容器检查标为不适用；画面与容器的完成状态分别记录。
- 视频输入同时保留容器健康检查和画面结果。缺依赖、不可读或执行失败与数据质量结论分别记录。
- 结果保留 episode、通道、源映射、输入模式及抽样尺度。运动联合证据仅供复核，不改变本算法评分或判断。

污渍阈值仅针对一种胸部相机污渍校准；固定在画面中的柔边深色物体可能误报。本方法不判断操作是否出画或相机是否朝向任务区域。

已有配置若使用 `View_Coverage`，请显式改用 `Video_Integrity`，将 `frames`／`min_dark` 写入 `lens_smudge`，并在 `channels` 选择需要检查的相机。旧 ID 不再注册，也不提供静默别名；历史结果保持原样。

## 实现与开发入口

- `algorithm.py`：算法声明、参数与输入检查。
- `inputs.py`：选择图像／视频入口，连接 EDC 数据接口与结果。
- `method.py`：单视频检查入口。
- `frame_quality.py`：画面检查及默认阈值。
- `lens_smudge.py`：镜头污渍方法、均匀抽样与红框证据。
- `health_checker.py`、`scoring.py`：视频健康检查与方法内评分。

详细能力与限制见[算法参考](../../../../../../docs/reference/ALGORITHMS.zh-CN.md#video-integrity)，
参数传入方式见[算法运行](../../../../../../docs/how-to/RUN_AND_SELECT.zh-CN.md)，
联合复核见[范围与证据](../../../../../../docs/reference/EVIDENCE_AND_SCOPE.md)。
