# Initial placement assessment (Initial_Placement_Assessment)

[简体中文](README.zh-CN.md)

One run gives two reports: whether the objects named in the SOP sit in their SOP nine-grid cells in the first frame (S08), and whether the object matching each description is unique (S19).

1. **Object names**: SOP field names map to English category names and a flat/large flag through the packaged, read-only `object_names.json`; unseen names are translated by the Qwen vision-language model and saved in the run’s `object-names.json`, without modifying the installation.
2. **Table**: SAM3 is prompted once per word (table, tablecloth, desk); all boxes are segmented by SAM3 and merged, plus six point prompts between the arms, so tables covered by several cloths are found whole. Robot masks are kept only where they touch the left, right or bottom image border.
3. **Grid**: the far edge and side edges are fitted on the table mask minus the robot; a hidden side is mirrored about the image centre. `near_y` (default 1.10) places the off-screen near edge. The rectified table is split 3×3.
4. **Objects**: SAM3 candidates (threshold 0.15) outside the table are dropped; all remaining crops go to the Qwen model in one call to pick the ones matching the SOP description.
5. **S08 verdict**: the best matched candidate's box bottom centre more than `max_off` cells (default 0.55) from the SOP cell gives SALVAGE (remedy: rewrite this episode's SOP placement record to the observed cells), otherwise PASS; no table gives NEEDS_REVIEW. Flat/large objects and duplicate names are not judged.
6. **No absence check**: objects that are not detected or not confirmed are recorded as not found and do not affect the verdict (occlusion and naming made absence calls unreliable).
7. **S19 verdict**: two or more matched candidates give FAIL.

SOP requirements come from dataset metadata `diversity`, else `sop_topic` (default `/diversity_data`) in the source MCAP. Without an SOP, or when it holds only `Change` and `Version` and no object positions, the check reports missing input and does not take part in the episode decision.

Follow the [model installation and download guide](../../../../../../docs/how-to/SCENE_MODELS.md) to prepare the `scene` environment, weights and robot configuration. Use its executable:

```bash
/path/to/envs/scene/bin/edc run /path/to/episode.mcap --robot /path/to/robot-scene.yaml --algorithm Initial_Placement_Assessment --output /path/to/results
```

Parameters under `checks.Initial_Placement_Assessment`: `channel`, `sam3` (native `sam3.pt`), `device` (default `cpu`) and `cpu_threads` (default 8), `model` (`api:<name>` for an OpenAI-compatible API reading `OPENAI_BASE_URL` and `OPENAI_API_KEY`, or a local Qwen3-VL 4B directory; shared with Hand_Intervention), `near_y`, `spread`, `max_off`, `max_candidates`, `font`.

The native `result.json` holds the S08 and S19 reports with expected and observed cells; `coverage` lists judged and unjudged objects (unjudged objects leave `assessment_complete=false` but do not change the verdict). `initial_frame.jpg` is the source image and `placement.jpg` draws the grid, SOP cells and found objects. Before model initialization, `provenance.json` records source, configuration, model fingerprints and dependencies. Written evidence survives failure. Find files through `catalog.json` and read the concise verdict in `report.html`. Check `near_y` and `spread` after changing the camera or table.

**Validation (Jiangxi Lab X1 Pro, 269 episodes, 2026-12-03):** 8 of the 9 human-labelled position errors and 16 of 247 unlabelled episodes are flagged (previous version of 2026-11-26: 12 of 22 labelled and 27 unlabelled, many of them from a misplaced grid). The other 13 labelled S08 episodes are wrong object types, distractors and one likely mislabel, which this check does not cover. The near-edge parameters were fitted on this table and camera only. On 2026-12-15, with SAM3 and the Qwen API (qwen4-35b-a3b) on CPU only, the same 269 episodes flagged 8 of the 22 S08-labelled episodes and 15 of the 247 unlabelled ones, all as position mismatches (SALVAGE), at a median of about 19 s per episode (8 threads per process, API calls included) and about CNY 0.07 in API fees; the former Grounding DINO + SAM2 was about 3 times slower on the same CPU setup.
