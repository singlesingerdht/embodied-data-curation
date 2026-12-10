# EDC 命令行参考

[返回主页](../../README.zh-CN.md) · [English](CLI.en.md) · [操作指南](../how-to/index.md)

本页列出 `edc` 命令与选项。命令行为以安装版 `edc <命令> --help` 和源码为准；操作步骤见对应的操作指南页。

## 命令一览

| 命令 | 用途 | 操作指南 |
|---|---|---|
| `edc channels <数据>` | 列出读取器在数据中找到的通道 | [数据与机器人配置](../how-to/DATA_AND_ROBOT.zh-CN.md) |
| `edc robot check --robot <yaml> --data <数据>` | 核对机器人 YAML 声明的字段能否读出 | [数据与机器人配置](../how-to/DATA_AND_ROBOT.zh-CN.md) |
| `edc robot urdf --urdf <文件>` | 列出 URDF 的链与关节 | [数据与机器人配置](../how-to/DATA_AND_ROBOT.zh-CN.md#urdf) |
| `edc robot urdf --robot <yaml> --data <数据1> [数据2]` | 核对 YAML 中 URDF 段的关节方向与坐标系 | [数据与机器人配置](../how-to/DATA_AND_ROBOT.zh-CN.md#urdf) |
| `edc batch <输入...> --robot <yaml>` | 对每条轨迹运行已登记质量集合，生成一份 HTML | [算法运行](../how-to/RUN_AND_SELECT.zh-CN.md) |
| `edc run <数据> --output <目录>` | 单份数据、完整输出目录；可指定算法 | [算法运行](../how-to/RUN_AND_SELECT.zh-CN.md) |
| `edc algorithms` | 列出已注册算法及类别（内置与已安装） | [算法运行](../how-to/RUN_AND_SELECT.zh-CN.md) |
| `edc regenerate <report.json> --output <目录>` | 按 batch 报告复制或链接选中数据 | [筛选与导出](../how-to/SELECTION.md) |
| `edc workflow check <配置>` | 校验阶段顺序、方法与强制复检 | — |
| `edc workflow run <配置> --output <目录>` | 执行配置的阶段并保存放行决定 | — |

## 常用选项

### `edc batch`

```bash
edc batch <输入...> (--robot <yaml> | --profile <yaml>) \
  [--jobs <N> | --gpus <0,1,...> [--per-gpu <N>]] [--algorithm <算法ID> ...] [--output <报告.html>] [--keep <目录>] [--tmp <目录>]
```

| 选项 | 说明 |
|---|---|
| `--robot` / `--profile` | 机器人配置；二选一，必填 |
| `--jobs` | 同时运行的轨迹数；CPU 检查默认 16，启用配置中的 GPU 检查时默认 1；与 `--gpus` 互斥 |
| `--gpus` | 逗号分隔的 CUDA 设备标识，默认每卡一个常驻进程，跨轨迹复用进程内模型缓存 |
| `--per-gpu` | 每卡常驻进程数，默认 1；修改此值需同时指定 `--gpus`，每个进程独立加载模型 |
| `--algorithm` | 只运行指定算法，可重复；CPU 和 GPU 批处理均支持 |
| `--output` | 报告文件；省略时按机器人名与时间生成 |
| `--keep` | 保存每条轨迹的完整输出与证据；目录须新建 |
| `--tmp` | 临时目录，默认使用系统临时目录 |

未指定 `--algorithm` 时，批处理运行默认 CPU 质检，以及配置中模型路径已填写、不是占位符的轨迹级任务价值检查。可通过 `EDC_MODEL_DIR` 解析机器人配置中的模型路径。`--gpus` 只改变调度方式，保留算法选择与报告判定规则。常驻进程每处理 200 条轨迹回收重建；进程崩溃时当前轨迹记失败，下一条由新进程处理。日志保存在 `--keep`、`--tmp` 或系统临时目录下。

```bash
edc batch <输入...> --robot <yaml> --algorithm Hand_Intervention --gpus 0,1 --keep <新的输出目录>
```

模型复用限于常驻进程内的缓存；配置独立模型解释器的算法仍按其自身流程启动模型进程。

### `edc run`

```bash
edc run <数据> [--robot <yaml> | --profile <yaml>] --output <目录> \
  [--algorithm <算法ID> ...] [--episode <K>] [--backend auto|official|compat] [--no-html]
```

| 选项 | 说明 |
|---|---|
| `--algorithm` | 只运行指定算法，可重复；顺序按命令行保留 |
| `--episode` | 只运行输入中的第 K 条轨迹（从 0 开始） |
| `--backend` | 选择读取后端，默认 `auto` |
| `--no-html` | 不生成单次 HTML；JSON 与证据仍保留 |

省略 `--algorithm` 时，尝试完整与部分可运行的质量项，并记录不可运行原因。

### `edc regenerate`

完整参数、选择条件与退出码见[筛选与导出](../how-to/SELECTION.md)。

### `edc workflow`

```bash
edc workflow check <工作流.yaml>
edc workflow run <工作流.yaml> --output <目录> [--resume]
```

`check` 只校验配置；`run` 执行阶段。`--resume` 从已保存的状态恢复执行。

## 环境变量

| 变量 | 作用 |
|---|---|
| `EDC_MODEL_DIR` | 解析机器人算法配置中模型路径占位符的根目录 |
| `XDG_CACHE_HOME` | 可选缓存根目录；模型指纹记录位于其下的 `edc/model-hashes-v1`，默认根目录为 `~/.cache` |
| `EDC_PLUGINS` | 直接运行的插件文件夹列表，多个用平台路径分隔符（Linux／macOS 为 `:`）隔开；只影响当前命令 |

示例：

```bash
EDC_PLUGINS=examples/plugins/algorithm/joint_jump edc algorithms
```

## 退出码

| 情况 | 退出码 |
|---|---|
| 命令完成；`run` 没有处理错误；`workflow run` 的 `delivery_status` 为 `ready` | 0 |
| `batch` 有轨迹失败；`run` 存在 `processing_error`；`workflow run` 未 `ready`；`robot` 核对不一致或失败 | 1 |
| 未捕获异常、参数错误；`regenerate` 的输出目录或报告不合法 | 2（`regenerate` 的完整规则见[筛选与导出](../how-to/SELECTION.md)） |

退出码 0 表示命令完成，不表示数据质量通过。质量判断以报告的单项结论为准。

## 已知限制

- 没有独立的推荐 CLI，也没有 `edc config export` 命令。

## edc env

`edc env list`, `edc env plan`, `edc env create`, `edc env check`: [模型环境与依赖](MODEL_ENVIRONMENTS.zh-CN.md).

## 精确选择和算法参数

`edc run` 支持重复的 `--episode-id ID`，按稳定轨迹 ID 选择，不能和按序号的 `--episode` 混用。`--params FILE` 读取 JSON/YAML 的算法 ID → 参数映射，覆盖机器人 checks 的同名参数；其他参数保留。配置中不得包含未被 `--algorithm` 选择的算法。参数随运行配置保存。

[PI05 RoboDrop 示例](POLICY_VALUE.zh-CN.md)
