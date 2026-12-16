# 人手干预检测（Hand_Intervention）

[English](README.md)

使用多路 RGB 画面检查人手或手臂何时进入操作区，并复核是否接触或移动了任务物体。输入为相机画面和任务说明，无需深度或机械臂标定。

## 方法

1. **扫描**：每 `window_seconds`（默认 12）秒一个窗口，相邻窗口重叠 2 秒。每路相机按 `scan_fps`（默认 2）抽帧拼成一张带时间的拼图，连同任务说明和上一窗口末的人手状态一起问 Qwen 视觉模型（默认走 OpenAI 兼容接口），宁多勿漏地列出候选。模型自己写明「只在背景、没有接触」的候选去掉。
2. **合并**：间隔 2 秒以内的候选并成一段，合并后最长 14 秒。
3. **复核**：每段前后各加 1 秒，按 `review_fps`（默认 4）抽更密的帧再问一次：确认／需复核／排除。确认必须写出看得见的人手接触或移动物体，只看到进入、靠近的降为需复核；没写出具体画面证据的也降为需复核。
4. **整条结论**：有确认判 FAIL；只有需复核，或某个窗口模型没答出有效结果，判 NEEDS_REVIEW；仅当所有请求视角与时段完成检查且无事件时 PASS。

缺失相机时保留可用视角结果，并在 `reason` 和 `missing_views` 里写明，整体评估未完成。由 EDC 帧服务提供时间与原始样本映射；不同采样率可以使用，多视角需共同 clock 或明确映射。检查范围覆盖可比较视角的完整时间范围，不按最短视角截断；未覆盖时段保持缺口。各路相机开始、结束录制本来就差零点几秒，首尾缺口不超过容差不算未覆盖；每路容差为 min(0.5 秒, max(1/scan_fps, 1.25 倍帧间隔))，记在 `boundary_tolerance_sec`，超出容差的缺口记在 `uncovered_intervals_sec`。

## 运行

先按[模型安装与下载指南](../../../../../../docs/how-to/SCENE_MODELS.zh-CN.md)准备 `scene` 环境、权重和机器人配置。以下命令使用该环境的 `edc`。

```bash
/path/to/envs/scene/bin/edc run /path/to/episode.mcap --robot /path/to/robot-scene.yaml --algorithm Hand_Intervention --output /path/to/results
```

机器人 yaml 的 `checks.Hand_Intervention`：

| 参数 | 说明 |
|---|---|
| `views` | `{视角名: 相机}`，视角名会告诉模型，如 `{head: rgb/head, chest: rgb/chest, left_wrist: rgb/wrist/left, right_wrist: rgb/wrist/right}` |
| `model` | `api:模型名` 走 OpenAI 兼容接口（读 `OPENAI_BASE_URL`、`OPENAI_API_KEY`），被内容审核拦下的拼图切成上下两半再问；或本地 Qwen3-VL 目录（和首帧摆放共用，同一次运行只加载一次） |
| `task` | 任务说明；不填读源 MCAP 的 `task_topic`（默认 `/instruction_data`） |
| `window_seconds`、`scan_fps`、`review_fps` | 见上 |

结果在 `result.json`：`verdict`、`reason`、`events`（每段的起止秒、确认／需复核／排除、涉及物体、证据描述、扫描候选）和 `scan_failures`。没排除的事件每路相机存一张复核拼图 `eventNN_K.jpg`，方便人看。

`assessment_complete` 与 `coverage` 表明是否完整评估。缺视角、不可比较的 clock、时间覆盖不完整或无效模型回答会标记评估未完成。`input-mapping.json` 保留时间及原始帧对应；`scan-responses.json`、`scan-results.json` 和 `review-results.json` 保留回答与事件。模型初始化前保存 `provenance.json`，记录源码、配置、模型指纹和依赖。失败保留已写出的文件；通过 `catalog.json` 找到证据，`report.html` 展示简洁结论。

## 使用边界

本方法只检查人手干预，不检查碰撞、洒漏或盖子跌落。背景行人可能引起误报。遇到“需复核”时，查看事件时间段和对应视角的证据拼图，确认人手是否实际接触了物体。
