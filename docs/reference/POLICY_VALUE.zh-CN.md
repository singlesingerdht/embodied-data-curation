# Policy Value（策略价值）

[English](POLICY_VALUE.md) · [Data Quality（数据质量）](ALGORITHMS.zh-CN.md) · [Task Value（任务价值）](VALUE_ALGORITHMS.zh-CN.md)

第三层 `policy_value` 用于描述数据对特定策略模型与训练实验的价值，与数据质量检查、任务表现评估分别保存结果，不生成跨算法总分。

当前目录 `src/edc/algorithms/policy_value/algorithms/` 为 OpenPI Episode Shapley 预留，**尚无可调用的内置算法**。`edc algorithms` 不会列出 Shapley，当前也没有可运行的 Shapley 示例、模型安装步骤或结果承诺。

当前可使用的评估能力见 [Data Quality](ALGORITHMS.zh-CN.md) 与 [Task Value](VALUE_ALGORITHMS.zh-CN.md)。算法开发者可参考[算法接入与内化](../how-to/ALGORITHM_INTEGRATION.zh-CN.md)了解接口、输入输出和验证要求。
