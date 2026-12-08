# Projection_Alignment（位姿投影对齐）

检查录制的末端（EEF）笛卡尔反馈位姿与已标定 RGB 相机画面之间的几何与时间一致性。

## 算法原理

1. 使用机器人配置中的 `transforms.frames` 将末端三维反馈位置（SI 米制）从已确认的 `coordinate_frame` 变换到相机坐标系，再按 `transforms.cameras` 中的内参 `K` 与畸变参数投影到图像像素平面。
2. 仅基于有效原始时间轴与共同 `clock`（或 `transforms.clocks` 显式仿射映射），在 `max_time_delta_s` 容差内做最近邻匹配（禁止外推，禁止使用合成／未知时间）。
3. 在独立 CUDA worker 子进程中加载本地 **SAM 3**（`"robot arm"` 检测播种与丢跟帧补齐）与分窗 **SAM 2.1**（视频 mask 记忆传播），逐帧分割追踪机械臂／夹爪剪影。
4. 按手（`L` / `R`）分别计算对齐得分：`100 × 计入覆盖帧数 / mask 可见帧数`（投影点落在 mask 内或距边缘 `≤ 20 px` 计入覆盖；末端投到画面外计为未命中）：
   - SAM 3 置信度 `< 0.30` 或未追踪到（`gated` / `no_track`）→ `EXCLUDE`（排除）
   - 对齐得分 `< 60.0` → `REVIEW`（复核）
   - 对齐得分 `≥ 60.0` → `PASS`（通过；mask 可见率 `< 60%` 时保留低覆盖告警）

## 输入要求与使用边界

- **可选 GPU 质检项**：归属 `data_quality`，预设为 `('quality',)`，不加入默认 CPU `quality_cpu` 预设；基础安装不包含 GPU 库和模型权重。
- **强制显式标定**：要求 `calibration.Projection_Alignment.status: confirmed`、已标定的 `transforms.cameras.<name>`、每个绑定末端反馈通道具备已确认的 `coordinate_frame` 与静态坐标变换路径。
- **禁止静默降级**：禁止 `coverage_only` 回退、禁止用指令或关节值替代反馈末端位姿、禁止隐式缩放图像尺寸、禁止运行时联网下载权重（强制离线模式）。
- **不证明硬件采集同步**：时间匹配仅用于投影对齐计算，`source-mapping.json` 中明确记录 `proves_acquisition_sync: false`。

## 调用示例

```bash
edc run /path/to/episode.mcap \
  --profile /path/to/calibrated-profile.json \
  --algorithm Projection_Alignment \
  --params /path/to/projection-params.json \
  --output /path/to/results
```

参数示例（`projection-params.json`）：

```json
{
  "Projection_Alignment": {
    "camera": "head",
    "poses": {
      "L": {"channel": "pose/arm/left/feedback", "field": "position"},
      "R": {"channel": "pose/arm/right/feedback", "field": "position"}
    },
    "max_time_delta_s": 0.05,
    "sam2_dir": "/path/to/models/sam2",
    "sam3_dir": "/path/to/models/sam3",
    "model": "large",
    "python": "/path/to/envs/projection/bin/python",
    "render_vis": false
  }
}
```
