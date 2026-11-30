# Policy Value

[简体中文](POLICY_VALUE.zh-CN.md) · [Data Quality](ALGORITHMS.md) · [Task Value](VALUE_ALGORITHMS.md)

The third layer, `policy_value`, describes data value for a particular policy model and training experiment. Its results are separate from data quality checks and task performance assessments; there is no cross-algorithm aggregate score.

The directory `src/edc/algorithms/policy_value/algorithms/` is reserved for OpenPI Episode Shapley. **No built-in algorithm is currently callable in this layer.** `edc algorithms` does not list Shapley, and no runnable Shapley example, model installation procedure or result is currently provided.

See [Data Quality](ALGORITHMS.md) and [Task Value](VALUE_ALGORITHMS.md) for available methods. Developers can use the [algorithm integration guide](../how-to/ALGORITHM_INTEGRATION.md) for interfaces, input/output contracts and validation requirements.
