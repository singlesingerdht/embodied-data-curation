# Policy Value

[简体中文](POLICY_VALUE.zh-CN.md) · [Data Quality](ALGORITHMS.md) · [Task Value](VALUE_ALGORITHMS.md)

RoboDrop scores demonstrations by gradient compatibility with same-task validation examples during a short **PI05 (π0.5)** training run. Its EDC ID is `RoboDrop`, category `policy_value`, granularity `dataset`.

[RoboDrop: Curating VLA Post-Training Data via Local Gradient Compatibility](https://arxiv.org/abs/2609.10021) · [RoboDrop](https://github.com/shuiyigong/RoboDrop)

## Input and output

- One local LeRobot v2.0/v2.1 LIBERO-format dataset with exact EDC IDs and explicit disjoint train/validation lists partitioning all selected episodes. Every training task needs same-task validation episodes.
- Model inputs: `image` and `wrist_image` (256 × 256 RGB), `state` (8 values), `actions` (7 LIBERO action values), task text, frame and episode indices. Other robot layouts require an explicit model adapter.
- Local PI05 weights, tokenizer, normalization statistics and DINOv2 source/weights.
- Outputs: native mean gradient cosine scores per training episode, coverage, experimental ranks, percentage-based removal recommendations, task-colored scatter, mappings and provenance. Higher means better alignment within this experiment.
- The worker performs real optimizer updates for at most one warmup epoch and the explicit `max_steps` budget. Starting weights and source data remain unchanged; subsequent policy training is separate.

## 1. Environment

All paths below are examples. Use Linux x86_64 and an NVIDIA GPU with enough training memory. Build exact method sources and create a separate model environment:

```bash
python -m pip wheel --no-deps /path/to/embodied-data-curation -w /path/to/wheels
git clone https://github.com/shuiyigong/RoboDrop /path/to/RoboDrop
git -C /path/to/RoboDrop checkout 4daf4ecc6652d7270fba7ee93a23bb0c7d734460
git clone https://github.com/huggingface/lerobot /path/to/lerobot
git -C /path/to/lerobot checkout 0cf864870cf29f4738d3ade893e6fd13fbd7cdb5
python -m pip wheel --no-deps /path/to/RoboDrop/packages/openpi-client -w /path/to/wheels
python -m pip wheel --no-deps /path/to/RoboDrop -w /path/to/wheels
python -m pip wheel --no-deps /path/to/lerobot -w /path/to/wheels
python -m pip install /path/to/wheels/embodied_data_curation-0.3.0a2-py3-none-any.whl pyarrow Pillow

edc env create openpi --with shapley \
  --python /path/to/python3.12 --venv /path/to/envs/robodrop \
  --edc-wheel /path/to/wheels/embodied_data_curation-0.3.0a2-py3-none-any.whl \
  --source openpi=/path/to/wheels/openpi-0.1.0-py3-none-any.whl \
  --source openpi-client=/path/to/wheels/openpi_client-0.1.0-py3-none-any.whl \
  --source lerobot=/path/to/wheels/lerobot-0.1.0-py3-none-any.whl
edc env check --venv /path/to/envs/robodrop --imports
```

Use actual wheel filenames and install the same EDC wheel in caller and worker. The profile pins Torch 2.7.1/Transformers 4.53.2 and applies OpenPI replacements inside the new environment. Method sources are checked before model loading.

## 2. Models

Download PI05 Base and the PaliGemma tokenizer from official OpenPI resources. Use the printed checkpoint path for conversion:

```bash
export OPENPI_DATA_HOME=/path/to/models/openpi
/path/to/envs/robodrop/bin/python -c "from openpi.shared import download; print(download.maybe_download('gs://openpi-assets/checkpoints/pi05_base')); print(download.maybe_download('gs://big_vision/paligemma_tokenizer.model'))"

JAX_PLATFORMS=cpu /path/to/envs/robodrop/bin/python \
  /path/to/RoboDrop/examples/convert_jax_model_to_pytorch.py \
  --checkpoint-dir /path/to/downloaded/pi05_base \
  --config-name pi05_libero_10 --output-path /path/to/models/pi05_base_pytorch

git clone https://github.com/facebookresearch/dinov2 /path/to/models/dinov2
curl -fL https://dl.fbaipublicfiles.com/dinov2/dinov2_vits14/dinov2_vits14_pretrain.pth \
  -o /path/to/models/dinov2_vits14_pretrain.pth
```

`checkpoint` points to the directory containing `model.safetensors`; `tokenizer` points to the downloaded file. DINOv2 source/weight hashes are recorded; keep revisions fixed for comparisons. The released ModelScope RoboDrop policy was trained after filtering; this scoring example starts from PI05 Base.

## 3. Data and split

Download the upstream [LIBERO-10 dataset](https://www.modelscope.cn/datasets/xrz121/libero_corruption_robodrop), or use compatible local data. The root contains `meta/info.json`, `meta/episodes.jsonl`, `meta/tasks.jsonl` and `data/`. Inspect EDC IDs:

```python
import edc
with edc.open_dataset("/path/to/libero_10", backend="compat") as dataset:
    for episode in dataset.iter_episodes():
        print(episode.id, episode.selector)
```
Explicitly choose suitable same-task validation episodes. Directory names do not imply validation or quality labels. Generate normalization statistics:

```bash
JAX_PLATFORMS=cpu /path/to/envs/robodrop/bin/python \
  /path/to/RoboDrop/scripts/compute_norm_stats.py \
  --config-name pi05_libero_10 --dataset-root /path/to/libero_10 \
  --assets-base-dir /path/to/assets
```

Use the printed `norm_stats.json` location. Statistics cover the supplied dataset; record that scope for held-out evaluation and keep the same file for comparisons.

## 4. Configure and run

Save as `robodrop.yaml` and replace resources/IDs. The three IDs and 50% illustrate a small experiment; choose your own split and ratio.

```yaml
RoboDrop:
  python: /path/to/envs/robodrop/bin/python
  model: PI05
  checkpoint: /path/to/models/pi05_base_pytorch
  dino_source: /path/to/models/dinov2
  dino_checkpoint: /path/to/models/dinov2_vits14_pretrain.pth
  tokenizer: /path/to/downloaded/paligemma_tokenizer.model
  norm_stats: /path/to/assets/pi05_libero_10/libero_10/norm_stats.json
  train_episode_ids: [libero_10:0, libero_10:157]
  validation_episode_ids: [libero_10:367]
  drop_percent: 50
  max_steps: 220
  batch_size: 2
  validation_episodes_per_refresh: 1
  validation_frame_stride: 10
```

```bash
edc run /path/to/libero_10 --backend compat --algorithm RoboDrop \
  --episode-id libero_10:0 --episode-id libero_10:157 --episode-id libero_10:367 \
  --params /path/to/robodrop.yaml --output /path/to/new-results
```

Repeat `--episode-id` to select stable IDs; omit it to select all, assigning every episode to a split. `--params` overrides robot `checks` parameters. Policy value uses `edc run`; the staged workflow handles data quality, task value, augmentation and editing.

`drop_percent` recommends the lowest-scoring `ceil(training_episode_count × percent / 100)` episodes, breaking ties by original index. A complete epoch needs at least `ceil(training_frame_count / batch_size)` steps. Smaller budgets save partial scores with `assessment_complete=false` and withhold recommendations.

Defaults: sketch dimension 4096, refresh every 200 steps, up to 10 same-task visual neighbors, similarity temperature 0.1, score time 0.6. `validation_frame_stride: 10` samples validation frames; training scores every frame. Refresh counts must cover all validation tasks. One GPU is supported; select it with `CUDA_VISIBLE_DEVICES` and use `device: cuda:0` inside the worker.

## 5. Results

`report.html` shows **model, percentage, completion**, per-episode values/recommendations and a task-colored scatter. Scores are experimental values, not quality PASS/FAIL or a cross-model total.

`catalog.json` locates `edc_record_v1` and `_runs/<run_id>/RoboDrop/artifacts/dataset/`:

| File | Contents |
|---|---|
| `episode_scores.json`, `episode_scores.png` | Values, coverage, rank, recommendations and plot |
| `frame_scores.json` | Original episode/frame IDs and cosine scores |
| `source_mapping.json`, `frame_mapping.json` | EDC selectors, split and model sample mapping |
| `provenance.json` | Method/config/model/dependency/data fingerprints |
| `native-result.json` | Full result, steps, refresh history, experiment fingerprint |
| `partial_scores.json`, worker logs | Saved progress including interrupted runs |

Execution errors retain evidence as `processing_error`; insufficient coverage remains incomplete. The final short batch is scored. Batch size, seed, split and weights are experiment conditions; changes can affect ranking.

## AI prompt for another model

> Adapt EDC RoboDrop to [MODEL AND REVISION]. Inspect AlgorithmSpec, run(context, params), Dataset/Episode selectors and model forward/loss. Preserve stable IDs and an explicit disjoint train/validation split. Declare image/state/action/task/tokenizer/normalization semantics. Identify layers suitable for per-sample gradient sketching; compare batched sketches against individual backward passes and document gradient compatibility or visual-weighting changes. Preserve PI05 and add an explicit model adapter with separate dependency versions. Record model/source/data/config fingerprints before loading. Retain signed scores, partial coverage and errors in edc_record_v1 and catalog. Add bounded real-model validation, mapping/percentage tests, HTML and runnable download/setup/invocation instructions. Matching tensor shapes alone does not establish semantic compatibility.

## Sources and licenses

RoboDrop and its frozen OpenPI implementation use Apache-2.0; copied code's license is in `LICENSE.upstream`, revision/hashes in `SOURCE.json`. DINOv2 uses Apache-2.0. PI05/PaliGemma carries model/Gemma terms; datasets retain their own terms. Weights, datasets and external OpenPI sources are obtained separately.
