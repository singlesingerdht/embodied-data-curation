# EDC 具身数据采集质检标准

| 项目 | 内容 |
|---|---|
| 文档版本 | V0.1 |
| 发布日期 | 2026 年 12 月 |
| 代码仓库 | [github.com/singlesingerdht/embodied-data-curation](https://github.com/singlesingerdht/embodied-data-curation/tree/data-platform)（data-platform 分支） |
| 演示数据集 | [huggingface.co/datasets/denght/edc-x1pro-cabinet-quality-demo](https://huggingface.co/datasets/denght/edc-x1pro-cabinet-quality-demo) |
| 适用对象 | 采集员、采集组长、设备维护人员、数据使用方 |
| 许可协议 | [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/deed.zh-hans)（署名—非商业性使用 4.0 国际） |
| 联系方式 |   |

# 前言

本标准规定具身数据采集现场逐条质检的输入、检查项、判定指标、结论与处置要求，以及人工抽检的统计口径。

本标准的检查项与 EDC 框架的算法分类一一对应，分为数据质量、任务价值和策略价值三类。本版规定数据质量与任务价值两类；策略价值用于训练数据筛选，不属于采集现场质检，本版不作规定。

本标准只规定各检查项的判定条件，不规定具体阈值。阈值写在机器人配置中；未写明时采用 EDC 代码的默认值，默认值列于第 2 章所列 EDC 数据质量算法参考与 EDC 任务价值算法参考。更换机型或场地时，必须先按附录 B 完成配置并确认阈值。

本标准的结构和起草规则参照 GB/T 1.1—2020，内容组织参考了生数科技《世界模型高质量具身数据规范》，见参考文献 [1]、[2]。

附录 A、附录 B 为规范性附录，附录 C、附录 D 为资料性附录。

本标准按 CC BY-NC 4.0 许可公开：可复制、转载和修改，须注明出处，不得用于商业目的。

# 1  范围

本标准适用于遥操作或手持设备采集的真机数据在采集现场的逐条质检。数据必须采用 5.1 规定的标准格式：MCAP、ROS1／ROS2 bag、LeRobot v2.1／v3.0、HDF5 或 Parquet。

本标准不规定数据来源授权与隐私脱敏、语言标注文本的质量，以及模型训练效果的验收。

# 2  规范性引用文件

下列文件中的内容通过文中的引用构成本标准必不可少的条款。凡未注明版本的引用文件，其最新版本适用于本标准。

**数据格式与约定**

- MCAP 文件格式规范（[mcap.dev/spec](https://mcap.dev/spec)）

- ROS1 bag 2.0 文件格式（[wiki.ros.org/Bags/Format/2.0](http://wiki.ros.org/Bags/Format/2.0)）

- ROS 2 rosbag2 存储格式（[github.com/ros2/rosbag2](https://github.com/ros2/rosbag2)）

- ROS 标准消息定义 sensor_msgs、geometry_msgs（[wiki.ros.org/common_msgs](http://wiki.ros.org/common_msgs)）

- REP 103 计量单位与坐标约定（[ros.org/reps/rep-0103.html](https://www.ros.org/reps/rep-0103.html)）

- LeRobot 数据集格式 v2.1／v3.0（[github.com/huggingface/lerobot](https://github.com/huggingface/lerobot)）

- HDF5 文件格式规范（[support.hdfgroup.org](https://support.hdfgroup.org/documentation/hdf5/latest/_f_m_t3.html)）

- Apache Parquet 文件格式（[parquet.apache.org/docs/file-format](https://parquet.apache.org/docs/file-format/)）

- URDF 统一机器人描述格式（[wiki.ros.org/urdf](http://wiki.ros.org/urdf)）

**EDC 文档**（代码仓库 data-platform 分支，下同）

- EDC 格式与配置参考（[docs/reference/DATA_AND_ROBOTS.zh-CN.md](https://github.com/singlesingerdht/embodied-data-curation/blob/data-platform/docs/reference/DATA_AND_ROBOTS.zh-CN.md)）：支持的格式、机器人配置字段、单位与时间

- EDC 数据与机器人配置说明（[docs/how-to/DATA_AND_ROBOT.zh-CN.md](https://github.com/singlesingerdht/embodied-data-curation/blob/data-platform/docs/how-to/DATA_AND_ROBOT.zh-CN.md)）：编写机器人配置的步骤

- EDC 数据质量算法参考（[docs/reference/ALGORITHMS.zh-CN.md](https://github.com/singlesingerdht/embodied-data-curation/blob/data-platform/docs/reference/ALGORITHMS.zh-CN.md)）：附录 A.1 各检查项的参数与默认阈值

- EDC 任务价值算法参考（[docs/reference/VALUE_ALGORITHMS.zh-CN.md](https://github.com/singlesingerdht/embodied-data-curation/blob/data-platform/docs/reference/VALUE_ALGORITHMS.zh-CN.md)）：附录 A.2 各检查项的参数与默认阈值

# 3  术语和定义

| 术语 | 定义 |
|---|---|
| 条 | 一次从开始录制到结束录制的完整采集记录，通常对应一个 MCAP 或 bag 文件 |
| 落盘 | 一条数据写入存储并可被质检程序读取的时刻 |
| 闭环时延 | 从一条数据落盘，到采集员收到该条数据结论及处置要求所经过的时间 |
| 机器人配置 | 描述一种机型的通道、相机、单位、URDF、Home 姿态与阈值的配置文件，要求见附录 B |
| 数据集元数据 | 随数据一起保存、说明数据本身而非记录传感器读数的信息，如任务说明、SOP 摆放要求、机型和采集时间。存放位置因格式而异：LeRobot 在 meta 目录下的 info.json、episodes、tasks 等文件中；MCAP 和 bag 在文件内的 Metadata 记录或专门话题中（如 SOP 话题 /diversity_data、任务说明话题 /instruction_data）；HDF5 在组或数组的属性中 |
| 必需通道 | 机器人配置中声明、每条数据都必须录到的话题或相机 |
| 检查项 | EDC 中的一个算法，对一条数据或一个数据集给出一个结论 |
| 证据 | 支撑结论的信息，包括通道、起止时间、实测值、阈值和截图 |
| Home 姿态 | 经采集团队确认的机械臂起止参考姿态 |
| 班次 | 同一采集员在同一机位连续采集的时段 |

# 4  结论

## 4.1  单项结论

每个检查项对每条数据必须给出以下四种结论之一，并附证据。复核、可救、排除三种结论必须推送给采集员，由采集员按要求处理。

结论按两个问题划分：第一，能否确认存在缺陷。不能确认、需结合现场判断的，判复核；未发现问题的，判通过。第二，已确认的缺陷能否修复。有确定的修复方法、修复后数据可用的，判可救；没有确定的修复方法，或修复后仍不可信的，判排除。

| 结论 | 判定原则 | 典型情形 | 处置要求 |
|---|---|---|---|
| 通过 | 已检查的指标均满足要求 | — | 可继续采集 |
| 复核 | 发现可疑现象，但仅凭数据不能确认是缺陷 | 画面固定位置偏暗，疑似镜头污渍；结束时未回到 Home 姿态；单路设备短暂中断 | 采集员必须按提示核对现场情况，可继续采集。该条确认前不得交付 |
| 可救 | 确认存在缺陷，且有确定的修复方法，数据不必重采 | 两台设备时钟差一个固定值，按偏差平移时间；关节话题停更而末端位姿正常，由末端位姿反算关节角；物体摆错格子，按实际位置改写 SOP 记录 | 采集员必须按提示消除现场原因，可继续采集。该条必须按报告给出的方法修复，修复后必须重新运行全部检查项 |
| 排除 | 确认存在缺陷，且没有确定的修复方法 | 缺少必需通道；数值出现 NaN；暂停录制期间机械臂移动导致画面跳变；确认有人手干预 | 采集员必须立即停止采集并排查原因，排除后方可继续采集 |

## 4.2  不给结论的情况

两种状态按“该不该查”区分：不该查的记不适用，该查而没查成的记未完成。

| 状态 | 含义 | 处置要求 |
|---|---|---|
| 不适用 | 检查对象在该机型、该任务或该条数据中本来就不存在，不需要检查。例如：任务本身没有摆放要求时不做首帧摆放检查；数据为剪辑片段时不做复位检测；机器人配置声明数据本身没有采集时间时（如仿真数据）不做时间类检查 | 报告必须写明原因 |
| 未完成 | 应当检查，但没有得出结论。原因有两类：一是缺少输入，即附录 B 中的必填配置未填，或数据中读不出所需内容，例如未声明 Home 姿态、任务有摆放要求但 SOP 未随数据录入；二是程序异常 | 不计为数据缺陷，但该条在补齐输入并重新检查前不得交付。缺少输入的，由配置负责人补齐；程序异常的，由质检系统维护人员处理 |

## 4.3  整条结论

整条结论按下表自上而下判定，取第一条满足的情况。不适用的项不参与判定，既不计为通过，也不影响整条结论；全部检查项均为不适用时，整条记为未完成。

| 顺序 | 各单项结论 | 整条结论 |
|---|---|---|
| 1 | 任一项为排除 | 排除 |
| 2 | 没有排除，任一项为可救 | 可救 |
| 3 | 没有排除和可救，任一项为未完成 | 未完成 |
| 4 | 没有以上三种，任一项为复核 | 复核 |
| 5 | 参与判定的各项均为通过 | 通过 |

同时必须满足以下要求：

- 报告必须列出全部单项结论，包括不适用的项及其原因，不得只给整条结论。

- 整条结论为可救时，修复后必须重新运行全部检查项，以重新运行的结果为准。修复前该条不得交付。

- 任一单项为未完成或复核时，即使整条结论为可救，这些项也必须在交付前处理完毕。

# 5  总体要求

## 5.1  输入要求

### 5.1.1  数据格式

数据必须采用下表所列标准格式之一，并符合第 2 章所列对应格式规范。

| 格式 | 必须满足的要求 |
|---|---|
| MCAP | 消息编码为 ROS1、ROS 2 CDR 或 Protobuf；文件内必须带消息定义，Protobuf 必须内嵌描述文件 |
| ROS1／ROS2 bag | 文件内的消息定义必须可读取 |
| LeRobot v2.1／v3.0 | 必须保留 meta 目录中的分条元数据和索引，以及每条在视频中的对应范围 |
| HDF5 | 必须在机器人配置中指明每条数据所在的组（如 data/demo_0）、数组名称、分量顺序和时间来源 |
| Parquet | 必须用 episode_index 列（或配置指定的列）划分各条；没有该列时整个文件视为一条 |

- MCAP 与 bag 中的数据宜使用 ROS 标准消息：关节用 sensor_msgs/JointState，图像用 sensor_msgs/Image 或 CompressedImage，相机内参用 sensor_msgs/CameraInfo，位姿用 geometry_msgs/PoseStamped。使用自定义消息时，必须保证所需字段能被读取。

- 非标准格式（如自定义 JSON 加视频目录、自定义二进制文件）必须先转换为标准格式，或提供经验证的读取插件；否则该条全部检查项记为未完成。

- 只有视频、没有数值通道的数据（如单独的 MP4），只能执行画面类检查，不能证明各路采集同步。

### 5.1.2  单位

上述格式规范只规定数据怎样存储，不规定数值的单位。例如 MCAP 规范只定义文件结构和消息编码，单位由消息定义自身约定；LeRobot、HDF5 和 Parquet 的数组本身不带单位。因此：

- 数值通道的单位必须在机器人配置中声明：关节为 rad 或 deg，末端位置为 m、cm 或 mm。单位未确认的通道只检查 NaN 和无穷大。

- 使用 ROS 标准消息时，声明的单位宜与 REP 103 一致：长度 m，角度 rad，时间 s。

- 夹爪、灵巧手等没有统一单位的数值，必须注明是物理单位、原始读数（同时给出取值范围）还是未知，不得猜测。

### 5.1.3  时间与元数据

- 每种机型必须提供机器人配置，内容见附录 B。必填项缺失时，依赖它的检查项记为未完成，不得记为通过。

- 每条数据必须保留原始采集时间戳，不得用帧序号生成的时间代替；ROS 或 MCAP 数据宜同时保留录包时间。

- 任务有摆放或进度要求时，SOP 要求必须作为数据集元数据随数据一起录入，存放位置见第 3 章“数据集元数据”。

## 5.2  时效要求

- 对象为逐条的检查项（第 6 章表中除 A.2.3 外的各项），其结论必须在每条数据落盘后 10 分钟内送达采集员。

- 初始状态分布（A.2.3）以整个数据集为对象，统计其中全部各条的初始状态，宜在数据集采集完成后运行，不受上述时限约束。

## 5.3  结论输出要求

每条非通过结论必须在 5.2 规定的时限内推送给采集员，并包含以下五项内容，示例见附录 C。

- 涉及的通道或相机；

- 问题所在的起止时间（秒）；不针对某一时段的问题写明“全程”；

- 问题描述；

- 实测值，以及超出的是哪一项阈值；

- 采集员应执行的处置动作。

## 5.4  采集现场要求

- 开工前，采集员必须按机器人配置和需求方要求逐路核对相机，包括相机数量、安装位置、高度和仰角，并检查镜头是否清洁。

- 必须在全部设备就绪后开始录制。

- 每条开始录制前和结束录制后，机械臂必须处于 Home 姿态。

- 物体必须按 SOP 摆放。

- 录制过程中不得用手进入任务区。需要调整时，必须先结束本条，调整后重新开始。

- 收到排除结论后，必须按 4.1 停止采集并排查。

- 同一类问题在多个班次重复出现时，宜修订 SOP 或设备配置。

## 5.5  判定阈值

- 各检查项的阈值必须写在机器人配置中，并经采集团队确认。未写明时采用 EDC 代码的默认值，默认值列于第 2 章所列 EDC 数据质量算法参考与 EDC 任务价值算法参考。

- 按评分判定的检查项设通过线和复核线：评分不低于通过线判通过，介于复核线和通过线之间判复核，低于复核线判排除。任一必需子项不合格时直接判排除。

- 更换机型或场地时，宜先用一批真实数据查看各指标的分布，再确认阈值。

# 6  检查项

检查项分为数据质量、任务价值、策略价值三类，与 EDC 代码仓库 [src/edc/algorithms](https://github.com/singlesingerdht/embodied-data-curation/blob/data-platform/src/edc/algorithms) 下的三个目录一一对应。本版规定的检查项如下表，每项的输入、输出、判定、不适用与未完成条件以及现场处置，必须符合附录 A 的规定。

EDC 的检查项和算法仍在持续更新，新增或调整的检查项将在后续版本中发布，最新实现以代码仓库为准。

| 条款 | 检查项 | 算法 ID | 对象 | 可能的结论 |
|---|---|---|---|---|
| A.1.1 | 结构检查 | Structure_Check | 逐条 | 通过、复核、排除 |
| A.1.2 | 数值检查 | Numeric_Check | 逐条 | 通过、复核、可救、排除 |
| A.1.3 | 时间戳检查 | Check_Timestamp | 逐条 | 通过、复核、排除 |
| A.1.4 | 采集同步 | Sync_Check | 逐条 | 通过、复核、可救、排除 |
| A.1.5 | 时间异常归因 | Root_Cause | 逐条 | 通过、复核、排除 |
| A.1.6 | 重复检查 | Dedup_Check | 逐条 | 通过、复核、排除 |
| A.1.7 | 复位检测 | Reset_Detection | 逐条 | 通过、复核 |
| A.1.8 | 动作平滑度 | Action_Smoothness | 逐条 | 通过、复核 |
| A.1.9 | 图像与视频完整性 | Video_Integrity | 逐条 | 通过、复核、排除 |
| A.2.1 | 首帧摆放 | Initial_Placement_Assessment | 逐条 | 通过、复核、可救、排除 |
| A.2.2 | 人手干预 | Hand_Intervention | 逐条 | 通过、复核、排除 |
| A.2.3 | 初始状态分布 | Initial_State_Distribution | 数据集 | 本版不设通过阈值 |
| A.2.4 | 任务进度归因 | Progress_Stagnation_Attribution | 逐条 | 本版不设通过阈值 |

- 数据质量检查项（A.1）判断一条数据能否被正确读取和使用，9 项均为默认检查项，必须执行。

- 任务价值检查项（A.2）判断一条数据是否符合任务要求。A.2.1、A.2.2 逐条给出结论；A.2.3、A.2.4 输出分布与归因结果，本版不设通过阈值。

- 策略价值检查项以数据集为对象，评估每条数据对策略训练的贡献，用于训练数据筛选，不属于采集现场质检，本版不作规定。

# 7  人工抽检与缺陷统计

## 7.1  抽检要求

- 人工抽检以条为单位，每条必须标出合格或不合格，不合格时必须标出全部缺陷的类别、起止时间和通道。

- 任务失败与数据损坏必须分开标注。真实发生的失败和重试不属于数据缺陷。

- 无法判断的不得猜测，必须标为待定。

- 每条由一名质检员标注。宜抽取部分样本由第二名质检员独立复标，并报告两人的一致率。

## 7.2  缺陷分类

| 类别 | 典型缺陷 | 对应检查项 |
|---|---|---|
| 设备与系统 | 相机掉线或黑屏、丢帧、时钟未对准、整机卡顿、数值异常 | A.1.1 至 A.1.6、A.1.9 |
| 采集操作 | 未回 Home、人手进入任务区、保持时抖动、误触录制 | A.1.1、A.1.7、A.1.8、A.2.2 |
| 场景布置 | 物体未按 SOP 摆放、镜头污渍、光照异常 | A.1.9、A.2.1 |
| 任务执行 | 任务失败、停滞、回退、反复重试 | A.2.4 |

## 7.3  统计口径

- **缺陷比例** = 人工判为不合格的条数 ÷ 人工抽检的总条数。

- 按类别统计时，一条数据有多种缺陷的，分别计入各类别；计算总比例时，同一条只计一次。

- 自动质检的误报率和漏报率必须单独报告，不得与缺陷比例合并。

## 7.4  首批公开结果

**采集场人工抽检结果（截至 2026 年 12 月 7 日）**

| 指标 | 数值 | 说明 |
|---|---|---|
| 累计采集 | 1078091 条，约 23580 小时 | 6 个采集场，127 台生产设备，机型以自变量量子 1 号 Pro 为主，见附录 B.2 |
| 人工抽检 | 847881 条 |   |
| 合格 | 747994 条 | 合格率 88.22% |
| 不合格 | 99887 条 | 缺陷比例 11.78% |

以上为采集场内部抽检口径，不是数据需求方的验收口径。按缺陷类别的拆分将在后续版本公开。

# 8  版本记录

| 版本 | 日期 | 说明 |
|---|---|---|
| V0.1 | 2026-12 | 首批开放版，规定 9 项数据质量检查项和 4 项任务价值检查项 |

# 附录 A（规范性）  检查项要求

本附录规定第 6 章所列各检查项的要求。各项的参数与默认阈值见第 2 章所列 EDC 算法参考，实现见代码仓库对应目录。

## A.1  数据质量检查项

### A.1.1  结构检查（Structure_Check）

| 项目 | 内容 |
|---|---|
| 检查内容 | 文件能否读取，必需通道与相机是否齐全，相机是否有内参，时长是否满足要求 |
| 输入 | 数据文件；机器人配置中的必需通道清单、相机清单和最短时长 |
| 输出 | 缺失通道清单、空通道清单、缺少内参的相机清单、时长、评分 |
| 判定 | 文件不可读、缺少必需通道，或时长短于最短时长，判排除；时长不足时其余检查项不再执行。<br>必需通道没有数据、相机缺少内参时扣分，按评分判定 |
| 不适用与未完成 | 未完成：机器人配置未声明必需通道和相机清单 |
| 现场处置 | 必须按缺失清单检查相机连线和录制话题；误触录制产生的短数据必须删除 |
| 实现 | [Structure_Check](https://github.com/singlesingerdht/embodied-data-curation/blob/data-platform/src/edc/algorithms/data_quality/algorithms/Structure_Check) |

### A.1.2  数值检查（Numeric_Check）

| 项目 | 内容 |
|---|---|
| 检查内容 | 关节、末端等数值是否有 NaN 或无穷大，是否超出关节限位和速度上限，读数是否冻结 |
| 输入 | 数值通道及其单位；关节限位和速度上限取自 URDF；冻结时长阈值取自机器人配置 |
| 输出 | 异常通道、起止时间、实测值 |
| 判定 | 出现 NaN、无穷大或超出限位，判排除。<br>读数冻结超过冻结时长阈值，判复核。<br>整条手臂关节读数冻结而末端位姿正常变化，判可救，修复方法为由末端位姿按 URDF 反算关节角 |
| 不适用与未完成 | 不适用：未提供 URDF 时，不检查限位和速度上限，其余子项照常检查；单位未确认的通道只检查 NaN 和无穷大 |
| 现场处置 | 判排除时必须检查驱动和通信；判复核时必须确认机器人当时是否确实静止 |
| 实现 | [Numeric_Check](https://github.com/singlesingerdht/embodied-data-curation/blob/data-platform/src/edc/algorithms/data_quality/algorithms/Numeric_Check) |

### A.1.3  时间戳检查（Check_Timestamp）

| 项目 | 内容 |
|---|---|
| 检查内容 | 各路采样节奏是否稳定；各路与参考相机（头部相机）的录制时段是否重合；录制暂停前后画面是否跳变 |
| 输入 | 各通道时间戳，单位明确；相机画面 |
| 输出 | 各路帧间隔波动、与参考相机的时段重合率、暂停时段、跳变的时间与相机、评分 |
| 判定 | 按采样节奏和时段重合率评分，按评分判定。多路同时暂停（如子任务切换）的时段不计入评分。<br>某一路相机录制中断，且中断前后两帧画面变化明显（暂停期间机械臂移动），判排除。<br>参考相机时间戳倒退、重复或无法计算采样周期，判排除 |
| 不适用与未完成 | 不适用：机器人配置声明数据本身没有采集时间。未完成：数据有时间戳，但来源或单位未声明 |
| 现场处置 | 必须检查相机连接和录制机负载；暂停录制期间不得移动机械臂 |
| 实现 | [Check_Timestamp](https://github.com/singlesingerdht/embodied-data-curation/blob/data-platform/src/edc/algorithms/data_quality/algorithms/Check_Timestamp) |

### A.1.4  采集同步（Sync_Check）

| 项目 | 内容 |
|---|---|
| 检查内容 | 各路数据的起止是否覆盖全程；各路时钟是否对准 |
| 输入 | 各通道采集时间；录包时间 |
| 输出 | 共同时段占全程比例、各路晚开始和早结束的秒数、各路“录包时间减采集时间”的偏差及其在数据内的变化量 |
| 判定 | 起止覆盖：共同时段占全程比例低于排除线，判排除；低于复核线，或任一路晚开始、早结束超过容许时长，判复核。<br>时钟：按表 A.1 判定。“偏差”指与最快一路的差值，“变化”指同一路偏差在数据内的最大变化 |
| 不适用与未完成 | 不适用：数据只有一路，或机器人配置声明数据本身没有采集时间。未完成：没有录包时间时，时钟一项记为未完成，起止覆盖照常检查 |
| 现场处置 | 必须在全部设备就绪后开始录制；判排除时必须检查时间同步服务 |
| 实现 | [Sync_Check](https://github.com/singlesingerdht/embodied-data-curation/blob/data-platform/src/edc/algorithms/data_quality/algorithms/Sync_Check) |

**表 A.1  时钟判定**

| 偏差 | 变化 | 结论 |
|---|---|---|
| 超出对准阈值 | 在稳定范围内 | 可救，按偏差平移时间 |
| 超出对准阈值 | 超出稳定范围 | 排除 |
| 在对准阈值内 | 超出稳定范围 | 复核 |
| 在对准阈值内 | 在稳定范围内 | 通过 |

### A.1.5  时间异常归因（Root_Cause）

| 项目 | 内容 |
|---|---|
| 检查内容 | 数据中断由哪一路设备造成，以及中断的起止时间 |
| 输入 | 各通道时间戳；机器人配置中的同源话题分组（未声明时按话题名第一段自动分组） |
| 输出 | 中断片段、涉及的来源、起止时间、中断时长、能否由同步暂停解释 |
| 判定 | 多个来源同时中断且超过中断时长阈值：能由子任务切换等同步暂停解释的，不判为缺陷；不能解释的，判排除。<br>仅一路中断超过阈值而其他来源正常，判复核。<br>出现不能解释的周期性丢帧，判排除 |
| 不适用与未完成 | 不适用：数据只有一个时间来源，或机器人配置声明数据本身没有采集时间。未完成：各路时间不可比较（既没有共同时钟，也没有时钟映射） |
| 现场处置 | 多路同时中断时必须检查录制机负载和磁盘；单路中断时必须检查对应设备；周期性丢帧必须由设备维护人员检查带宽和驱动配置 |
| 实现 | [Root_Cause](https://github.com/singlesingerdht/embodied-data-curation/blob/data-platform/src/edc/algorithms/data_quality/algorithms/Root_Cause) |

### A.1.6  重复检查（Dedup_Check）

| 项目 | 内容 |
|---|---|
| 检查内容 | 时间戳或序号是否重复 |
| 输入 | 各通道原始时间戳；可用时包括序号 |
| 输出 | 重复次数、重复占比、连续重复片段、评分 |
| 判定 | 重复占比达到排除线，判排除；超过复核线时扣分，按评分判定 |
| 不适用与未完成 | 不适用：机器人配置声明数据本身没有采集时间，且没有序号。未完成：时间戳来源或单位未声明，且没有序号 |
| 现场处置 | 必须由设备维护人员检查驱动和录制配置 |
| 实现 | [Dedup_Check](https://github.com/singlesingerdht/embodied-data-curation/blob/data-platform/src/edc/algorithms/data_quality/algorithms/Dedup_Check) |

### A.1.7  复位检测（Reset_Detection）

| 项目 | 内容 |
|---|---|
| 检查内容 | 每条开头和结尾，机械臂是否处于 Home 姿态 |
| 输入 | 关节角或末端位置；机器人配置中的 Home 姿态与容差 |
| 输出 | 开头与结尾的偏差 |
| 判定 | 开头或结尾与 Home 姿态的偏差超出容差，判复核 |
| 不适用与未完成 | 不适用：数据为剪辑片段。未完成：机器人配置未声明 Home 姿态 |
| 现场处置 | 每条开始前和结束后，机械臂必须回到 Home 姿态 |
| 实现 | [Reset_Detection](https://github.com/singlesingerdht/embodied-data-curation/blob/data-platform/src/edc/algorithms/data_quality/algorithms/Reset_Detection) |

### A.1.8  动作平滑度（Action_Smoothness）

| 项目 | 内容 |
|---|---|
| 检查内容 | 机械臂保持不动时，末端是否抖动 |
| 输入 | 末端位置（直接记录或由 URDF 正运动学算出），采样率满足算法要求 |
| 输出 | 保持段起止时间、保持段内的振动加速度 |
| 判定 | 保持段指末端基本静止并持续一段时间的片段。保持段内振动加速度超过阈值，判复核。本项不判排除 |
| 不适用与未完成 | 不适用：末端位置的采样率低于算法要求。未完成：既没有记录末端位置，也无法由关节角和 URDF 算出 |
| 现场处置 | 采集员在保持阶段必须稳住操作手柄；同一台设备重复出现时，必须由设备维护人员检查 |
| 实现 | [Action_Smoothness](https://github.com/singlesingerdht/embodied-data-curation/blob/data-platform/src/edc/algorithms/data_quality/algorithms/Action_Smoothness) |

### A.1.9  图像与视频完整性（Video_Integrity）

| 项目 | 内容 |
|---|---|
| 检查内容 | 黑屏、白屏、模糊、曝光异常、画面冻结；镜头污渍 |
| 输入 | 各路相机视频 |
| 输出 | 各类问题的帧数与占比；污渍位置、暗度和截图 |
| 判定 | 画面问题：任一类问题占抽检帧的比例达到阈值，判排除。<br>镜头污渍：从全程均匀抽帧，同一位置在抽检帧中持续偏暗，且呈中心浓、边缘虚的圆形，暗度超过阈值，判复核 |
| 不适用与未完成 | 不适用：机型没有相机。未完成：污渍子项未能得出结果时，本项整体记为未完成，不得判通过 |
| 现场处置 | 必须擦拭镜头，检查曝光设置和相机连接 |
| 实现 | [Video_Integrity](https://github.com/singlesingerdht/embodied-data-curation/blob/data-platform/src/edc/algorithms/data_quality/algorithms/Video_Integrity) |

## A.2  任务价值检查项

### A.2.1  首帧摆放（Initial_Placement_Assessment）

| 项目 | 内容 |
|---|---|
| 检查内容 | 第一帧中 SOP 要求的物体是否位于指定的桌面九宫格；符合描述的物体是否唯一 |
| 输入 | 俯视桌面的相机画面；数据集元数据中的 SOP 摆放要求 |
| 输出 | 每个物体的 SOP 格子、实际格子、偏差格数；首帧截图 |
| 判定 | 任一物体偏离 SOP 格子超过容许格数，判可救，修复方法为按首帧实际位置改写该条的 SOP 摆放记录。<br>符合描述的物体不唯一，判排除。<br>首帧中找不到桌面，判复核。要求的物体未检出时，该物体记为未完成，不影响其他物体的判定 |
| 不适用与未完成 | 不适用：任务本身没有摆放要求。未完成：任务有摆放要求，但 SOP 未随数据录入 |
| 现场处置 | 判可救时，后续各条必须按 SOP 摆放；判排除时，必须移走与任务物体相似的干扰物 |
| 实现 | [Initial_Placement_Assessment](https://github.com/singlesingerdht/embodied-data-curation/blob/data-platform/src/edc/algorithms/task_value/algorithms/Initial_Placement_Assessment)；所用模型见参考文献 [3]、[4]、[6] |

### A.2.2  人手干预（Hand_Intervention）

| 项目 | 内容 |
|---|---|
| 检查内容 | 人的手或手臂是否进入任务区，是否接触或移动任务物体 |
| 输入 | 多路相机画面；任务说明（取自机器人配置或数据集元数据，都没有时按未知任务检查） |
| 输出 | 干预事件的起止时间、涉及物体、证据拼图 |
| 判定 | 有确认的接触或移动物体事件，判排除；仅有进入或靠近任务区的事件，或部分时段未能得出结果，判复核 |
| 不适用与未完成 | 未完成：配置的相机视角缺失，或各视角时间无法对齐 |
| 现场处置 | 录制过程中不得用手进入任务区；需要调整时必须先结束本条 |
| 实现 | [Hand_Intervention](https://github.com/singlesingerdht/embodied-data-curation/blob/data-platform/src/edc/algorithms/task_value/algorithms/Hand_Intervention)；所用模型见参考文献 [6] |

### A.2.3  初始状态分布（Initial_State_Distribution）

| 项目 | 内容 |
|---|---|
| 检查内容 | 一个数据集中物体初始位置的覆盖情况 |
| 输入 | 数据集内各条的初始画面；可选的相机标定与深度 |
| 输出 | 各类物体的网格分布、熵、有效比例、分布评分和热力图 |
| 判定 | 本版不设通过阈值 |
| 不适用与未完成 | 未完成：数据集内没有可用的初始画面，或未指定可比较的相机与场景分组 |
| 现场处置 | 宜按热力图把后续摆放安排到覆盖不足的区域 |
| 实现 | [Initial_State_Distribution](https://github.com/singlesingerdht/embodied-data-curation/blob/data-platform/src/edc/algorithms/task_value/algorithms/Initial_State_Distribution)；所用模型见参考文献 [5] |

### A.2.4  任务进度归因（Progress_Stagnation_Attribution）

| 项目 | 内容 |
|---|---|
| 检查内容 | 子任务进度曲线，以及进度回退、停滞的位置和原因 |
| 输入 | 多视角画面；子任务区间；夹爪开合、负载和末端运动反馈 |
| 输出 | 子任务进度曲线、回退与停滞事件及其归因 |
| 判定 | 本版不设通过阈值 |
| 不适用与未完成 | 未完成：缺少子任务区间；物理信号未标定时，归因部分记为未完成，视觉进度照常输出 |
| 现场处置 | 同一步骤反复出现回退或停滞时，宜修订 SOP |
| 实现 | [Progress_Stagnation_Attribution](https://github.com/singlesingerdht/embodied-data-curation/blob/data-platform/src/edc/algorithms/task_value/algorithms/Progress_Stagnation_Attribution)；所用模型见参考文献 [7] |

# 附录 B（规范性）  机器人配置要求与适用机型

## B.1  配置项

每种机型必须在机器人配置中提供下表信息。必填项缺失时，依赖它的检查项记为未完成；可选项缺失时按“缺失时”一列处理。字段写法见第 2 章所列 EDC 格式与配置参考，模板见 [configs/templates](https://github.com/singlesingerdht/embodied-data-curation/blob/data-platform/configs/templates)。

| 信息 | 要求 | 用于 | 缺失时 |
|---|---|---|---|
| 确认人 | 必填 | 全部 | 配置不得使用 |
| 必需通道与相机清单 | 必填 | A.1.1、A.1.9 | A.1.1 未完成 |
| 各通道含义与单位 | 必填 | A.1.2、A.1.7、A.1.8 | 单位未确认的通道只检查 NaN 和无穷大 |
| 时间来源与单位 | 必填。数据本身没有采集时间的，必须声明这一点 | A.1.3 至 A.1.6 | 未声明：相关检查项未完成；声明没有采集时间：不适用 |
| Home 姿态与容差 | 必填 | A.1.7 | A.1.7 未完成 |
| SOP 摆放要求的存放位置 | 任务有摆放要求时必填 | A.2.1 | A.2.1 未完成 |
| 任务说明 | 可选 | A.2.2 | A.2.2 按未知任务检查 |
| 相机内参话题 | 可选 | A.1.1 | A.1.1 按缺少内参扣分 |
| 关节顺序与 URDF | 可选 | A.1.2、A.1.8 | 不检查限位和速度上限；没有记录末端位置时 A.1.8 未完成 |
| 最短时长 | 可选 | A.1.1 | 采用默认值 |
| 同源话题分组 | 可选 | A.1.5 | 按话题名第一段自动分组，如 /camera_head_front/ 下的彩色与深度视为同一来源 |
| 各检查项阈值与模型路径 | 可选 | 附录 A | 采用默认值；未配置模型时 A.2 各项不运行 |

## B.2  适用机型

本版各检查项的判定条件与默认阈值，已在自变量量子 1 号 Pro（X1 Pro，MCAP 格式）的批量真实采集数据上验证，第 7.4 条的统计数据也以该机型为主。其机器人配置见 [x1pro_mcap.yaml](https://github.com/singlesingerdht/embodied-data-curation/blob/data-platform/configs/robots/x1pro_mcap.yaml)，可作为编写新机型配置的示例。

代码仓库 [configs/robots](https://github.com/singlesingerdht/embodied-data-curation/blob/data-platform/configs/robots) 中另有乐聚 KUAVO 4pro、珞石双臂等机型的配置，只在少量样例数据上核对过字段与单位，未经批量数据验证，仅作为接入新机型的参考，不在本版验证范围内。接入其他机型时，必须按 B.1 完成配置，并按 5.5 用一批真实数据确认阈值。

# 附录 C（资料性）  结论输出示例

下表示例按 5.3 的五项内容书写，数值仅作示意。

| 检查项 | 示例 |
|---|---|
| Video_Integrity：复核 | 胸前相机，全程。画面左上固定位置持续偏暗，疑似镜头污渍，暗度超过阈值，见截图红框。擦拭镜头后继续采集 |
| Sync_Check：排除 | 左腕相机，全程。与最快一路时钟偏差 1.3 秒，超过对准阈值，且在数据内变化 240 毫秒，超出稳定范围。停止采集，检查左腕相机时间同步后再继续 |
| Reset_Detection：复核 | 右臂，第 38.2 秒（结束时刻）。末端与 Home 姿态偏差 0.05 m，超过容差。每条结束前先回到 Home 姿态，再结束录制 |
| Initial_Placement_Assessment：可救 | 头部相机，首帧。杯子 SOP 要求在中上，实际在中下，偏差超过容许格数。这条按实际位置改写 SOP 记录；后续各条按 SOP 摆放 |

# 附录 D（资料性）  采集场案例

以下案例来自采集场过去的人工质检，说明第 5.4 条和对应检查项的必要性。EDC 能检出的，给出按附录 C 格式书写的推送示例，数值仅作示意。

| 案例 | 后果 | 对应条款 | EDC 推送示例 |
|---|---|---|---|
| 成都：相机镜头上有污渍，画面固定位置偏暗 | 作废 200 多条 | 5.4；A.1.9 | Video_Integrity：复核。对应相机，全程。画面固定位置持续偏暗，呈中心浓、边缘虚的圆形，疑似镜头污渍，见截图红框。擦拭镜头后继续采集 |
| 宁波：一台设备胸前相机数据丢失。回放平台只显示录到的三路画面且无报错，人工质检未发现 | 作废 100 多条 | 5.4；A.1.1 | Structure_Check：排除。胸前相机，全程。机器人配置要求的胸前相机话题没有录到。检查胸前相机连线和录制话题后再继续采集 |
| 宁波：子任务切换时暂停录制，期间机械臂移动，恢复录制后画面跳变。回放时跳变一闪而过，人工质检未发现 | 人工未检出 | A.1.3 | Check_Timestamp：排除。头部相机，第 41.6 至 43.0 秒。录制中断前后两帧画面变化明显，暂停期间机械臂移动过，见前后两帧截图。暂停录制期间不得移动机械臂 |
| 成都：需求方对头部和腰部相机的高度、仰角有特殊要求，开工前未核对 | 当天作废 100 多条 | 5.4 | 本版检查项不检查相机安装位置和朝向，须按 5.4 在开工前逐路核对 |

# 参考文献

[1] GB/T 1.1—2020 标准化工作导则 第 1 部分：标准化文件的结构和起草规则

[2] 生数科技 Motubrain Team. 世界模型高质量具身数据规范[EB/OL]. 2026. [shengshu-ai.github.io/Motubrain-2-data](https://shengshu-ai.github.io/Motubrain-2-data/)

[3] Liu S, Zeng Z, Ren T, et al. Grounding DINO: Marrying DINO with Grounded Pre-Training for Open-Set Object Detection[C]//ECCV. 2024. [arXiv:2303.05499](https://arxiv.org/abs/2303.05499)

[4] Ravi N, Gabeur V, Hu Y T, et al. SAM 2: Segment Anything in Images and Videos[C]//ICLR. 2025. [arXiv:2408.00714](https://arxiv.org/abs/2408.00714)

[5] Carion N, Gustafson L, Hu Y T, et al. SAM 3: Segment Anything with Concepts[EB/OL]. 2025. [arXiv:2511.16719](https://arxiv.org/abs/2511.16719)

[6] Qwen Team. Qwen3-VL[EB/OL]. 2025. [github.com/QwenLM/Qwen3-VL](https://github.com/QwenLM/Qwen3-VL)

[7] Robo-Dopamine-GRM-2.0-8B-Preview[EB/OL]. 2025. [huggingface.co/tanhuajie2001/Robo-Dopamine-GRM-2.0-8B-Preview](https://huggingface.co/tanhuajie2001/Robo-Dopamine-GRM-2.0-8B-Preview)
