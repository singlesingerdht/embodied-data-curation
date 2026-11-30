# Run initial placement and hand intervention checks

[简体中文](SCENE_MODELS.zh-CN.md) · [Task value algorithms](../reference/VALUE_ALGORITHMS.md)

Both algorithms load models in the process running `edc`. Create a separate `scene` environment and run its `bin/edc`. All paths below are **placeholders** to replace. Users supply their own recordings; model weights are distributed separately.

## 1. Install the environment

Use Linux x86_64, Python 3.12, an NVIDIA GPU and a driver compatible with Torch 2.8.0. Memory requirements depend on the model, number of views and image dimensions. The CPU-only base installation cannot run these GPU methods.

Build a wheel from a clean EDC source directory; do not reuse a `build/` directory left by another version:

```bash
python3.12 -m venv /path/to/envs/edc-tools
/path/to/envs/edc-tools/bin/python -m pip install build wheel setuptools
/path/to/envs/edc-tools/bin/python -m build --wheel --outdir /path/to/edc-dist
/path/to/envs/edc-tools/bin/python -m pip install /path/to/edc-dist/embodied_data_curation-0.3.0a2-py3-none-any.whl
```

Build a wheel from this fixed [official SAM2 source](https://github.com/facebookresearch/sam2) revision. `SAM2_BUILD_CUDA=0` skips its optional CUDA extension; inference still uses the GPU. This method does not enable that extension's hole/sprinkle postprocessing.

```bash
git clone https://github.com/facebookresearch/sam2.git /path/to/sam2-source
git -C /path/to/sam2-source checkout 2b90b9f5ceec907a1c18123530e92e794ad901a4
SAM2_BUILD_CUDA=0 /path/to/envs/edc-tools/bin/python -m pip wheel \
  --no-deps --no-build-isolation /path/to/sam2-source --wheel-dir /path/to/source-wheels

/path/to/envs/edc-tools/bin/edc env create vision --with scene \
  --python /path/to/python3.12 --venv /path/to/envs/scene \
  --edc-wheel /path/to/edc-dist/embodied_data_curation-0.3.0a2-py3-none-any.whl \
  --source sam2=/path/to/source-wheels/sam_2-1.0-py3-none-any.whl
/path/to/envs/scene/bin/edc env check --venv /path/to/envs/scene --imports
```

`sam2` is the component key; its upstream distribution is named `SAM-2`. This environment pins Torch 2.8.0 and Transformers 4.57.1 and installs MCAP, HDF5 and video readers. Other formats require their corresponding dependencies; see [supported formats](../reference/DATA_AND_ROBOTS.md). Environment checks do not load weights or establish detection accuracy.

## 2. Download the models

Sources: [Grounding DINO Tiny](https://huggingface.co/IDEA-Research/grounding-dino-tiny), [SAM2.1 Hiera Small](https://huggingface.co/facebook/sam2.1-hiera-small), and [Qwen3-VL-4B-Instruct](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct). The examples pin revisions; comply with each model's license and access terms. SAM2 requires the native `sam2.1_hiera_small.pt`, not `model.safetensors`.

```bash
# Optional mirror; omit this line to use Hugging Face directly.
export HF_ENDPOINT=https://hf-mirror.com
export HF_HOME=/path/to/cache/huggingface
/path/to/envs/scene/bin/python - <<'PYTHON'
from huggingface_hub import snapshot_download, hf_hub_download
snapshot_download(
    'IDEA-Research/grounding-dino-tiny',
    revision='a2bb814dd30d776dcf7e30523b00659f4f141c71',
    local_dir='/path/to/models/grounding-dino-tiny',
    allow_patterns=['*.json', '*.txt', '*.safetensors'],
)
hf_hub_download(
    'facebook/sam2.1-hiera-small', 'sam2.1_hiera_small.pt',
    revision='ee5bba1d82bb8749febdf90f45e84b687142ba03',
    local_dir='/path/to/models',
)
snapshot_download(
    'Qwen/Qwen3-VL-4B-Instruct',
    revision='ebb281ec70b05090aa6165b016eac8ec08e71b17',
    local_dir='/path/to/models/Qwen3-VL-4B-Instruct',
    allow_patterns=['*.json', '*.txt', '*.safetensors'],
)
PYTHON
```

Hand intervention uses Qwen3-VL only. Placement uses DINO + SAM2 and Qwen3-VL for new SOP object names. The 4B checkpoint is an explicit local example, not a remote service; larger checkpoints need appropriate resources and separate validation. Retain download errors and retry rather than proceeding with an empty model directory.

## 3. Prepare inputs and run

Copy a robot configuration appropriate for the recording, such as [X1 Pro MCAP](../../configs/robots/x1pro_mcap.yaml). Replace model paths and check channels, units and time declarations. `edc channels` lists actual inputs; camera names or equal frame counts do not establish synchronization.

```bash
/path/to/envs/scene/bin/edc channels /path/to/episode.mcap
/path/to/envs/scene/bin/edc robot check --robot /path/to/robot-scene.yaml --data /path/to/episode.mcap
/path/to/envs/scene/bin/edc run /path/to/episode.mcap \
  --robot /path/to/robot-scene.yaml --algorithm Initial_Placement_Assessment \
  --output /path/to/results/placement
/path/to/envs/scene/bin/edc run /path/to/episode.mcap \
  --robot /path/to/robot-scene.yaml --algorithm Hand_Intervention \
  --output /path/to/results/hand
```

Placement requires SOP object positions. MCAP reads `/diversity_data` by default; other formats may supply episode metadata in `dataset.yaml`:

```yaml
schema_version: 1
id: placement_example
episodes:
  - id: example_episode
    path: episode.h5
    format: hdf5
    metadata:
      diversity:
        装有水的杯子在操作面位置: 中上
```

For HDF5, declare the actual RGB dataset name in the robot configuration. For a `faceImg` image array containing only the first frame:

```yaml
data:
  time_note: First RGB frame only; acquisition time unavailable.
cameras:
  head: {source: faceImg, mount: head}
checks:
  Initial_Placement_Assessment:
    channel: faceImg
    detector: /path/to/models/grounding-dino-tiny
    segmenter: /path/to/models/sam2.1_hiera_small.pt
    model: /path/to/models/Qwen3-VL-4B-Instruct
```

This illustrates a cup in the upper middle grid cell; replace it with the actual SOP. Placement cannot run without these requirements. For hand intervention, set `checks.Hand_Intervention.task` or supply MCAP `/instruction_data`. See [placement parameters](../reference/VALUE_ALGORITHMS.md#initial-placement) and [hand intervention parameters](../reference/VALUE_ALGORITHMS.md#hand-intervention).

## 4. Read the results

Open `report.html` for concise conclusions. Use `catalog.json` to locate each episode's `result.json`, `provenance.json` and image evidence. Source, configuration, dependencies and model SHA-256 fingerprints are saved before initialization; already written evidence survives failures.

- Placement reports required/observed cells, offsets and `initial_frame.jpg`. Missing, ambiguous or unsupported SOP objects make assessment incomplete; observed violations still produce a failure judgment.
- Hand intervention reports scan/review events, time and source-frame mappings, raw scan responses and evidence contact sheets. Missing views, incomplete time coverage, incomparable clocks or invalid responses set `assessment_complete=false`, never a complete pass.

Successful execution must be distinguished from assessment completeness and data judgment. Check `assessment_complete` and evidence. A small sample run does not establish detection accuracy. Neither method produces a cross-algorithm total score or deletes source data.
