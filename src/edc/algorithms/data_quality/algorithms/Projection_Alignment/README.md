# Projection_Alignment

Checks geometric and temporal consistency between recorded end-effector (EEF) Cartesian feedback poses and a calibrated RGB camera stream.

## What it does

1. Transforms recorded feedback EEF 3D positions (in SI metres) from their declared `coordinate_frame` into the calibrated camera frame using `transforms.frames` and projects them to pixel coordinates using `transforms.cameras` (`K`, `distortion_model`, `distortion`).
2. Aligns pose timestamps to video frame timestamps via the shared `clock` or an explicit `transforms.clocks` mapping within `max_time_delta_s` (no extrapolation; never substitutes synthetic/unknown timelines).
3. Runs an isolated CUDA worker using local **SAM 3** (`"robot arm"` detection seeding & lost-frame fill) and windowed **SAM 2.1** (video mask propagation) to track each arm/gripper silhouette.
4. Scores each bound side (`L` / `R`) as the percentage of mask-visible frames where the projected EEF lands inside the mask or within `20 px` (L2 distance) of the mask boundary:
   - SAM 3 confidence `< 0.30` or lost track (`gated` / `no_track`) → `EXCLUDE`
   - Alignment score `< 60.0` → `REVIEW`
   - Alignment score `>= 60.0` → `PASS` (emits a low-coverage warning when mask visibility `< 60%`)

## Requirements & Boundaries

- **Optional GPU quality algorithm**: registered under `data_quality` with `presets=('quality',)` (excluded from the default CPU `quality_cpu` preset so base installs require no GPU libraries or weights).
- **Explicit calibration required**: requires `calibration.Projection_Alignment.status: confirmed`, a calibrated `transforms.cameras.<name>` entry, confirmed `coordinate_frame` on each bound feedback pose channel, and a static transform path into the camera frame.
- **No silent fallbacks**: `coverage_only` fallback, command/joint substitution, implicit image scaling, and automatic weight downloads (`HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`) are all forbidden.
- **Not acquisition-sync proof**: aligning timestamps via `max_time_delta_s` checks geometric projection agreement and explicitly records `proves_acquisition_sync: false`.

## Invocation

```bash
edc run /path/to/episode.mcap \
  --profile /path/to/calibrated-profile.json \
  --algorithm Projection_Alignment \
  --params /path/to/projection-params.json \
  --output /path/to/results
```

Example parameters (`projection-params.json`):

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
