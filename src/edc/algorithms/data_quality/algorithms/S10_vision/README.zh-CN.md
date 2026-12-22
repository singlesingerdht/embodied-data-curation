# S10_vision · 动作标注与视频一致性

[English](README.md)

用多视角视频核对已有 FLORA 动作标注。S10 按原句拆分原子动作，比较认证时间内的不同来源，并按争议生成字段证据与 Head 时间轴建议。算法不改写源标注、视频或轨迹。适用对象为英文动作描述，语法线索和手别提示不能替代视频证据。仅按 ID 选择，两个质量预设均不包含此项。

## 离线试用

使用 Python 3.10+，在源码根目录执行。示例使用 EDC 的 JSON 轨迹及 MP4 读取器，需让该读取器能找到 ffprobe。生成器只创建新的合成数据目录。

```sh
python -m pip install ".[s10-vision]"
python examples/quickstart/s10_synthetic.py demo-s10
edc run demo-s10 --algorithm S10_vision --params configs/algorithms/s10_vision.yaml --output out-s10
```

基础安装可列出算法。额外依赖为 PyAV、Pillow、Requests 与 urllib3，无本地权重。默认参数是 `manifest: s10.json`、`mode: offline`、`allow_external_inference: false`。离线只执行来源校验、原始投影、候选计划和取帧演算。计划的请求数并非实际调用量。输出 `unassessed` 是预期行为。

## 数据布局与映射

以生成的 `dataset.yaml` 和 `take/s10.json` 为可运行模板。示例中的 `trajectory.json` 是 EDC 载体要求。算法需要显式映射到整段本地视频文件的 RGB Channel，不能直接读取包内相机话题、切片共用的视频或历史快照。禁止远程路径、绝对路径及上跳。清单相对 episode 目录，单文件输入相对其父目录。引用文件相对清单目录。

- `episodes` 按唯一 `id` 和完全相同的 `selector` 匹配。声明 `unit: s`、`primary_camera` 和 `cameras`，每个相机有 id、role。主相机用 head 或 top，左右腕可用 left_wrist 和 right_wrist。手的归属不能由机位推测。
- `segments` 每项写 id、camera、channel、video、video_sha256。视频必须与 Channel.source 一致。每个 annotations 引用含 path、sha256，默认 pointer 为 /segments。可用 fields 把 id、start、end、caption、status 映射到实际字段。未映射 ID 时由集、段、相对标注路径和行指针派生。默认行含 start_s、end_s、caption，status 默认 complete。原行及路径、摘要、指针保留。可用 companions 登记附加文件。
- `time_mapping` 用 path 和 sha256 绑定证书。仅 verified 且匹配 episode_id、segment_id、primary_camera、video_sha256 的 curves 用于对齐。local 与 top 各为至少两项、等长、有限、严格递增的秒值列表。段内时间为 (PTS − 首帧 PTS) × time_base，区间左闭右开。多条曲线不能交叠，同一相机的分段重叠处按原方法双侧剪除并记入 ambiguous。无证书保留本机时间。播放时间、同帧率、合成索引及容器时间本身均不能证明采集同步。合成证书仅演示映射。缺少有效 Head 时不外发。
- 同一相机可以有多段视频。每段必须使用独立通道和解析后不同的视频路径。同一文件的两个通道别名不能用作前后两段。不同路径下内容相同的文件仍按原有同源证据规则处理。
- JSON 或 YAML 标注中，直接持有所选列表的对象和列表内每一行都可声明 `episode_id`、`camera`、`segment_id`、`unit`。已声明的值须分别与清单中的集 ID、相机 ID、分段 ID 和秒单位 `s` 一致，未声明时沿用清单。若指针为 `/views/0/segments`，检查的是 `views[0]` 及其标注行。无关的兄弟节点与更上层元数据不声明该列表的来源。

### 如何区分覆盖范围

`annotation_ranges` 记录有映射的标注行在本段的完整帧区间，`original_frame_range` 是这些区间的外包范围。一条部分映射的标注可以跨过未认证的空档。`head_domain` 记录 Head 时钟的认证区间，此时可能分成两段。实际核验范围应按候选窗口、所选帧 ID、有效收据和字段证据追溯。离线规划没有核验任何标注结论。

## 外部推理与费用

仅限已获得数据外发和费用授权的环境。显式选中本算法并同时设 `mode: live` 与 `allow_external_inference: true`。通过进程环境提供 `S10_API_KEY`，不要写进参数、清单或日志。按需向 https://api.morouter.com/v1/chat/completions 发送 qwen3.8-flash 流式请求，包含集与原子标识、原句子句、视角、认证时间、问题、所选 PNG 帧及校验码。按服务条款可能计费。默认并发 identity/meaning/video/global 为 4/4/2/4，可用 S10_IDENTITY_CONCURRENCY、S10_MEANING_CONCURRENCY、S10_VIDEO_CONCURRENCY、S10_GLOBAL_CONCURRENCY 下调至至少 1。

## 如何读结果与恢复

从 catalog.json 定位运行与记录。按记录的 artifacts 找到 v5 目录。owner.json 绑定源、参数、代码、模型和协议。prepared 保留原始行、PTS 和映射。plan.json、routing.json、relations.json、http 和 result.json 的 value 可按行、原子、配对、题号、证据和事件双向追踪。result.json 中 raw 是原始投影，final 为处理后建议，coverage.records[].pieces 记录本地时间、Head 时间及去向。保管好包含原句、像素、回答与路径的输出。

- execution_complete 表示完成派发流程，timeline_complete 比较 Head 原覆盖与展示区间。original_gaps 与 new_gaps 区分已有和新增空档。strict_acceptance 还受未决、技术问题、本地片段、无效来源和最终空档限制。publication_allowed 恒为 false。
- PASS 仅限有收据支持的局部文本一致。字段支持、夹爪参与、工具替换或 Head 回退均不能证明整句和边界正确。有业务争议建议 REVIEW。技术隔离记 failed，缺输入或未检查记不适用。S10 按候选核验，整集 assessment_complete 为 false。工作流保持未完成，不能据此放行。
- 同一 context.workdir 重入需完整保留 owner、计划、帧缓存、reservations.json 和 http 收据。并发写入会被拒绝。运行时仅续做尚未预留的批次，结果未知立即停下，先按 call_id 向服务方核对。不要删除账本重发。新的 edc run 会创建新目录，无法自动继承收据，可能再次计费。跨版本与历史账本不兼容。

方法、代码、提示和授权范围见 [SOURCE.json](SOURCE.json)。公开再分发授权尚未确认。
