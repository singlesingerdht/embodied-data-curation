# Run initial placement and hand intervention checks

[简体中文](SCENE_MODELS.zh-CN.md) · [Task value algorithms](../reference/VALUE_ALGORITHMS.md)

Both algorithms run in the process running `edc`. Create a separate `scene` environment and run its `bin/edc`. All paths below are **placeholders** to replace. Users supply their own recordings; model weights are distributed separately.

## GPU is not required by default

Both checks run on CPU only by default:

- **Qwen is called through an OpenAI-compatible API**: set `model: api:<model name>`, e.g. `api:qwen4-35b-a3b`. Hand intervention uses it to read contact sheets; initial placement uses it to confirm candidate objects and translate new SOP object names. Images are sent to the API provider; a hand-intervention contact sheet rejected by content moderation is split into an earlier and a later half and asked again. To use a local model instead, set `model` to a Qwen3-VL directory; that requires a GPU.
- **Initial placement uses SAM3 to find and segment objects**: set `sam3` to the `sam3.pt` path. SAM3 finds the table, arms and objects from text and segments from points and boxes, on CPU by default (`device: cpu`, `cpu_threads: 8` per process).

Set the endpoint and key before running:

```bash
export OPENAI_BASE_URL=https://your-endpoint/compatible-mode/v1
export OPENAI_API_KEY=your-key   # never put it in a config file or the repository
```

## 1. Install the environment

Use Linux x86_64 and Python 3.12. Build a wheel from a clean EDC source directory; do not reuse a `build/` directory left by another version:

```bash
python3.12 -m venv /path/to/envs/edc-tools
/path/to/envs/edc-tools/bin/python -m pip install build wheel setuptools
/path/to/envs/edc-tools/bin/python -m build --wheel --outdir /path/to/edc-dist
/path/to/envs/edc-tools/bin/python -m pip install /path/to/edc-dist/embodied_data_curation-0.3.0a2-py3-none-any.whl
```

Build a wheel from this fixed [official SAM3 source](https://github.com/facebookresearch/sam3) revision, then create the `scene` environment. Initial state distribution uses the same SAM3 wheel, so `--with scene --with initial-state` can share one environment:

```bash
git clone https://github.com/facebookresearch/sam3.git /path/to/sam3-source
git -C /path/to/sam3-source checkout 8f0b7f4d4e7eda2ed606ebde6702c93359ad01da
/path/to/envs/edc-tools/bin/python -m pip wheel --no-deps /path/to/sam3-source --wheel-dir /path/to/source-wheels

/path/to/envs/edc-tools/bin/edc env create vision --with scene \
  --python /path/to/python3.12 --venv /path/to/envs/scene \
  --edc-wheel /path/to/edc-dist/embodied_data_curation-0.3.0a2-py3-none-any.whl \
  --source sam3=/path/to/source-wheels/sam3-0.1.0-py3-none-any.whl
/path/to/envs/scene/bin/edc env check --venv /path/to/envs/scene --imports
```

This environment pins Torch 2.8.0 and Transformers 4.57.1 and installs MCAP, HDF5, video readers and frame-check dependencies (including `xxhash`, so the same environment can run `edc batch`). Other formats require their corresponding dependencies; see [supported formats](../reference/DATA_AND_ROBOTS.md). Environment checks verify dependency versions and imports.

## 2. Download the SAM3 weights

Request access and accept the terms on the [facebook/sam3 model page](https://huggingface.co/facebook/sam3), then log in and download. This implementation uses the native `sam3.pt`, not the Transformers `model.safetensors`:

```bash
# Optional mirror; omit this line to use Hugging Face directly.
export HF_ENDPOINT=https://hf-mirror.com
/path/to/envs/scene/bin/hf auth login
/path/to/envs/scene/bin/python - <<'PYTHON'
from huggingface_hub import hf_hub_download
hf_hub_download('facebook/sam3', 'sam3.pt', revision='3c879f39826c281e95690f02c7821c4de09afae7',
                local_dir='/path/to/models')
PYTHON
```

The SHA-256 of `sam3.pt` is `9999e2341ceef5e136daa386eecb55cb414446a00ac2b55eb2dfd2f7c3cf8c9e`. No Qwen weights are needed when Qwen is called through the API; to use a local model, also download [Qwen3-VL-4B-Instruct](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct) (revision `ebb281ec70b05090aa6165b016eac8ec08e71b17`) and set its directory as `model`.

## 3. Prepare inputs and run

Copy a robot configuration appropriate for the recording, such as [X1 Pro MCAP](../../configs/robots/x1pro_mcap.yaml). Replace the SAM3 weight path (or set `EDC_MODEL_DIR`) and check channels, units and time declarations. `edc channels` lists actual inputs; multi-view use requires a shared clock or explicit time mappings.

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
    sam3: /path/to/models/sam3.pt
    model: api:qwen4-35b-a3b
```

This illustrates a cup in the upper middle grid cell; replace it with the actual SOP. Without an SOP, or when the SOP lists no object positions, placement reports missing input and does not take part in the episode decision. For hand intervention, set `checks.Hand_Intervention.task` or supply MCAP `/instruction_data`. See [placement parameters](../reference/VALUE_ALGORITHMS.md#initial-placement) and [hand intervention parameters](../reference/VALUE_ALGORITHMS.md#hand-intervention).

## 4. Read the results

Open `report.html` for concise conclusions. Use `catalog.json` to locate each episode's `result.json`, `provenance.json` and image evidence. Source, configuration, dependencies and model SHA-256 fingerprints are saved before initialization; already written evidence survives failures.

- Placement reports required/observed cells, offsets and `initial_frame.jpg`. S08 judges position only: missing or unsupported SOP objects are listed in `coverage` and leave `assessment_complete=false` without changing the verdict; placement mismatches give SALVAGE (rewrite the SOP record to the observed cells). The same run also reports target uniqueness (S19).
- Hand intervention reports scan/review events, time and source-frame mappings, raw scan responses and evidence contact sheets. Missing views, incomplete time coverage, incomparable clocks or invalid responses set `assessment_complete=false`, never a complete pass.

Check `assessment_complete`, the verdict and reasons in the report, then follow evidence links to review the corresponding images.
