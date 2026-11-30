# Initial placement assessment (Initial_Placement_Assessment)

[简体中文](README.zh-CN.md)

Checks whether the objects named in the SOP sit in their SOP nine-grid cells in the first frame.

1. **Object names**: SOP field names map to English category names and a flat/large flag through the packaged, read-only `object_names.json`; unseen names are translated by a local Qwen3-VL and saved in the run’s `object-names.json`, without modifying the installation.
2. **Grid**: Grounding DINO finds the table, SAM2 segments it and the far edge is fitted; `near_y` (default 1.10) and `spread` (default 1.25) describe the off-screen near edge. The rectified table is split 3×3.
3. **Position**: the bottom centre of each Grounding DINO box gives the observed cell.
4. **Verdict**: one object two cells off, or two objects one cell off each, gives FAIL; no table gives NEEDS_REVIEW. Flat/large objects and duplicate names are not judged.

SOP requirements come from dataset metadata `diversity`, else `sop_topic` (default `/diversity_data`) in the source MCAP.

Follow the [model installation and download guide](../../../../../../docs/how-to/SCENE_MODELS.md) to prepare the `scene` environment, weights and robot configuration. Use its executable:

```bash
/path/to/envs/scene/bin/edc run /path/to/episode.mcap --robot /path/to/robot-scene.yaml --algorithm Initial_Placement_Assessment --output /path/to/results
```

Parameters under `checks.Initial_Placement_Assessment`: `channel`, `detector` (Grounding DINO directory), `segmenter` (SAM2 checkpoint), optional `segmenter_config`, `model` (Qwen3-VL, shared with Hand_Intervention), `near_y`, `spread`.

The native `result.json` lists the verdict, reason and each object’s expected and observed cells. Inspect `initial_frame.jpg` for the source image. Check `near_y` and `spread` after changing the camera or table. Objects without assigned SOP cells are outside the assessment. Missing detections, skipped required objects and unsupported cells leave `assessment_complete=false`; confirmed placement violations still retain FAIL. `coverage` lists checked and unresolved objects. Before model initialization, `provenance.json` records source, configuration, model fingerprints and dependencies. Written evidence survives failure. Find files through `catalog.json` and read the concise verdict in `report.html`.
