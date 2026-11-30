# 首帧摆放检查（Initial_Placement_Assessment）

[English](README.md)

检查轨迹的第一帧，将物体在桌面九宫格里的实际位置与采集要求（SOP）指定的位置逐一对照。

## 方法

1. **物体名**：SOP 字段名（如「装有水的杯子在操作面位置」）翻成英文类别名，并标出扁平／大件物体。先查随包提供的只读 `object_names.json`；新字段名才问本地 Qwen3-VL，翻译保存在本次运行的 `object-names.json`，不会修改安装目录。
2. **九宫格**：Grounding DINO 框出桌子，SAM2 抠出桌面，拟合桌子远边得到两个角；近边在画面外，用 `near_y`（近边纵坐标，默认 1.10）和 `spread`（近边宽度是远边的几倍，默认 1.25）描述。四个角透视后均分 3×3。
3. **物体位置**：Grounding DINO 找物体，框底边中点（物体与桌面接触处）落在哪一格就是实际位置。
4. **判定**：任一物体差 2 格及以上，或 2 个及以上物体各差 1 格，判 FAIL；首帧找不到桌子判 NEEDS_REVIEW。扁平／大件物体、同一条数据里英文名重复的物体不判；「正左／正右」按左中／右中算。

SOP 要求优先取数据集 metadata 的 `diversity`，否则读源 MCAP 的 `sop_topic`（默认 `/diversity_data`）。

## 运行

先按[模型安装与下载指南](../../../../../../docs/how-to/SCENE_MODELS.zh-CN.md)准备 `scene` 环境、权重和机器人配置。以下命令使用该环境的 `edc`。

```bash
/path/to/envs/scene/bin/edc run /path/to/episode.mcap --robot /path/to/robot-scene.yaml --algorithm Initial_Placement_Assessment --output /path/to/results
```

机器人 yaml 的 `checks.Initial_Placement_Assessment`：

| 参数 | 说明 |
|---|---|
| `channel` | 看桌面的相机，如 `rgb/head` |
| `detector` | Grounding DINO 模型目录（grounding-dino-tiny） |
| `segmenter` | SAM2 权重（sam2.1_hiera_small.pt）；`segmenter_config` 默认 `configs/sam2.1/sam2.1_hiera_s.yaml` |
| `model` | Qwen3-VL 模型目录，可选，只翻译新物体名；和人手干预共用，同一次运行只加载一次 |
| `near_y`、`spread` | 近边参数，见上 |

结果在 `result.json`：`verdict`、`reason`、`sop_diversity`，以及每个物体的 `sop_cell`、`actual_cell`、`cells_off`、`score`、`box`；首帧存为 `initial_frame.jpg`。`coverage` 列出已检查与未完成的物体。模型初始化前保存 `provenance.json`，记录源码、配置、模型指纹和依赖，失败时保留已生成证据。通过输出目录的 `catalog.json` 找到文件，`report.html` 展示简洁结论。

## 使用边界

换机位或桌面后需重新核对 `near_y`、`spread`。检查范围限于采集要求明确指定格子的物体；未指定位置的干扰物不参与判定。要求检查的物体未检出、被跳过或位置规则不支持时，`assessment_complete=false`，不能显示完整通过；已确认的位置违规仍保留 FAIL。
