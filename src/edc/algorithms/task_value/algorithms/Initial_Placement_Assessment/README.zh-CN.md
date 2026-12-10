# 首帧摆放检查（Initial_Placement_Assessment）

[English](README.md)

一次运行出两份报告：首帧里 SOP 写的物体是否放在 SOP 指定的桌面九宫格（数据质检 SOW 的 S08），以及桌上符合描述的物体是否唯一（S19）。

## 方法

1. **物体名**：SOP 字段名（如「装有水的杯子在操作面位置」）翻成英文类别名，并标出扁平／大件物体。先查随包提供的只读 `object_names.json`；新字段名才问本地 Qwen3-VL，翻译保存在本次运行的 `object-names.json`，不会修改安装目录。
2. **桌面**：Grounding DINO 用 table、tablecloth、desk 各找一次桌子（几个词放进一次检测会互相抢框），框都交给 SAM2 抠出来合在一起，再在两臂之间撒 6 个点补全，这样几块布拼起来的桌面也能认全。机械臂只认从画面左、右、下边缘伸进来的部分，桌子中间被误认成机械臂的物体（炒锅、锅铲等）不算。
3. **九宫格**：桌面扣掉机械臂后拟合远边和左右侧边，交点得到远处两个角；远边被瓶子、机械臂挡住一段不影响端点。只看到一边时，另一边按画面中线对称推（相机在机器人头上，正对桌子中间）。近边在画面外，侧边延长到 `near_y`。四个角透视后均分 3×3。
4. **找物体**：Grounding DINO 按英文名找候选框（阈值 0.15，细长物体分数常偏低），框底边中点在桌面外的不要。所有候选裁下来一次问 Qwen3-VL 哪些是 SOP 描述的物体（类别对上就算，被机械臂挡住一部分也算）。
5. **S08 判定**：取模型认可且分数最高的候选，框底边中点（物体与桌面接触处）离 SOP 格子超过 `max_off` 格（默认 0.55）判可救（SALVAGE），修复方法是按首帧实际位置改写这条数据的 SOP 摆放记录，否则 PASS；首帧找不到桌子判 NEEDS_REVIEW。扁平／大件物体、SOP 里英文名重复的物体不判位置；「正左／正右」按左中／右中算。
6. **不做缺失检测**：DINO 没框到、模型都不认的物体只记「没找到」，不影响结论。被挡住、叫法对不上时模型常认不出，判缺失误报太多；和机械臂重叠的 DINO 框也不拿来凑数，这类框多半是夹爪本身。
7. **S19 判定**：模型认可的候选（重叠的框算一个）有 2 个及以上，判目标不唯一。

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
| `model` | Qwen3-VL 模型目录（用 4B；2B 误报多近一倍），翻译新物体名、复核候选；和人手干预共用，同一次运行只加载一次 |
| `near_y`、`spread` | 近边纵坐标（默认 1.10）、侧边出画时近边宽度是远边的几倍（默认 1.25） |
| `max_off` | 离 SOP 格子超过几格算位置不符，默认 0.55 |
| `max_candidates` | 每个物体最多让模型复核几个候选，默认 4 |
| `font` | 复核图用的中文字体文件，可选 |

结果在 `result.json`：两份报告（`sow` 为 S08、S19）各有 `verdict`、`reason`、`sop_diversity`，S08 的 `objects` 里有每个物体的 `sop_cell`、`actual_cell`、`cells_off`、`result`（通过／位置不符／没找到／不判）和候选。S08 报告的 `coverage` 列出判了位置和没判的物体，没判的不改变结论，但 `assessment_complete=false`。首帧存为 `initial_frame.jpg`，复核图 `placement.jpg` 画出桌面九宫格、SOP 格子和找到的物体。模型初始化前保存 `provenance.json`，记录源码、配置、模型指纹和依赖，失败时保留已生成证据。通过输出目录的 `catalog.json` 找到文件，`report.html` 展示简洁结论。

## 绛溪实验室数据验证（2026-12-03，X1 Pro 269 条）

| | 条数 | 位置不符（可救） |
|---|---|---|
| 人工标了 S08，位置问题 | 9 | 8 |
| 人工标了 S08，其它（放错物品 5、干扰物 7、疑似误标 1） | 13 | 0 |
| 人工没标 | 247 | 16 |

- 上一版（2026-11-26，只用一个桌子框、差 2 格或两个物体各差 1 格才报）：人工标了的 22 条报 12 条，人工没标的报 27 条；当时报出的位置问题里，多数是桌子认偏后几个物体都挤进同一格，碰巧报对。
- 16 条误报里约一半是 08_25 咖啡任务，和人工标了的 08_27 同一场景、同样的摆法（SOP 写「下」的放在「中」）却没被标，更像人工漏标。
- 每条约 1.2 秒（4090，不含画复核图）；同一张首帧的 DINO 图像预处理只做一次。

## 使用边界

- 近边参数是在这批数据（同一种桌子和机位）上估的，换机位或桌面后需重新核对 `near_y`、`spread`。
- 只查 SOP 写了格子的物体的位置；物体没放、放错款式（如 SOP 要纸盒、放了塑料杯）、干扰物没放或没换都不查。
- 被机械臂挡住而认不出的物体不判，它放错了也查不出来。
