# S10_vision · Annotation and video consistency

[中文](README.zh-CN.md)

Check existing FLORA action descriptions against explicitly mapped video segments. S10 splits clauses into traceable atoms, relates overlapping observations and produces field evidence and suggested Head timeline slices. English grammar and actor hints are used. Camera placement alone cannot establish physical handedness. Source annotations, recordings and trajectories stay read-only. Select this episode check explicitly. Neither quality preset includes it.

## Offline example

Use Python 3.10+ from the repository root. The EDC trajectory JSON and MP4 reader needs ffprobe on PATH. The generator creates a new synthetic directory.

```sh
python -m pip install ".[s10-vision]"
python examples/quickstart/s10_synthetic.py demo-s10
edc run demo-s10 --algorithm S10_vision --params configs/algorithms/s10_vision.yaml --output out-s10
```

Discovery works with a base installation. The extra provides PyAV, Pillow, Requests and urllib3. No local weights are required. Defaults are `manifest: s10.json`, `mode: offline` and `allow_external_inference: false`. The offline plan checks provenance and projects the original annotations, estimates candidate routing and exercises sampling. Estimated posts are hypothetical. Expect an unassessed episode.

## Data contract

Use the generated dataset.yaml and take/s10.json as templates. The trajectory.json file is required by this EDC reader. Each RGB channel must identify a complete local video file. Embedded topics, shared video slices and sealed historical snapshots are unsupported. The manifest is relative to the episode directory or the parent of a file episode. References must stay within the manifest directory. Absolute paths, parent traversal and remote URLs are rejected.

- Match one entry in episodes by id and exact selector. Set unit to s and primary_camera to an explicit camera id. Each cameras entry has an id and role. Use head or top for Head and left_wrist or right_wrist for the wrists.
- Each segments entry supplies id, camera, channel, video and video_sha256. The file must match Channel.source. Each annotations entry supplies path and sha256. Its pointer defaults to /segments. Use fields to map id, start, end, caption and status. Default row keys are start_s, end_s and caption. Status defaults to complete. Without an explicit id mapping, the episode, segment, annotation reference and row pointer determine identity. Raw rows and pointers remain available. Optional companions bind additional files.
- time_mapping references a file by path and sha256. A verified certificate must match episode_id, segment_id, primary_camera and video_sha256. Each curve in curves gives equal-length strictly increasing finite local and top arrays of seconds with at least two points. The local half-open interval uses (PTS − first PTS) × time_base. Curves must stay separated. Same-camera overlapping segments lose the ambiguous intersection on both sides. Unmapped intervals retain local time only. Equal FPS, playback, container time and synthetic indices cannot establish acquisition sync. Synthetic certificates only illustrate the mapping. No usable Head evidence means no dispatch.
- A camera may have several segments. Each must use a distinct channel and a distinct resolved video path. Two aliases of the same file cannot represent successive segments. Separate files with identical bytes still undergo the existing same-source evidence checks.
- In JSON or YAML annotations, the object that directly owns the selected list and each row may declare `episode_id`, `camera`, `segment_id` and `unit`. Each declared value must match the episode ID, camera ID, segment ID and seconds (`s`) in the manifest. Omitted values inherit that context. For `/views/0/segments`, these rules apply to `views[0]` and its rows. Unrelated siblings and higher-level metadata do not declare the origin of that list.

### Coverage

`annotation_ranges` records the full local frame spans of mapped annotations, including any gap within a partially mapped row. `original_frame_range` encloses those spans. `head_domain` describes the intervals certified on the Head clock. For example, one annotation may span a gap between two certified intervals. Neither range shows which frames were checked. Trace actual checks through the selected windows, frame IDs, validated receipts and field evidence. An offline plan verifies no claim.

## Optional external inference

Obtain approval for data transfer and possible charges first. Explicitly select this algorithm with both `mode: live` and `allow_external_inference: true`. Supply S10_API_KEY through the process environment only. Keep credentials out of parameters, manifests and logs. Streaming qwen3.8-flash requests to https://api.morouter.com/v1/chat/completions include episode and atom IDs, clauses, camera labels, time intervals, questions, selected PNG frames and visual check codes. Service usage may incur fees. Identity, meaning, video and global concurrency default to 4, 4, 2 and 4. Lower them to at least one with S10_IDENTITY_CONCURRENCY, S10_MEANING_CONCURRENCY, S10_VIDEO_CONCURRENCY and S10_GLOBAL_CONCURRENCY.

## Results and recovery

Follow catalog.json to the run records and their v5 artifacts. owner.json binds source files, configuration, code, model and protocol. prepared retains input rows, PTS and maps. Follow plan.json, routing.json, relations.json, http and result.json through row, atom, pair, question, evidence and event IDs. Inspect the sealed value for raw and final projections. coverage.records[].pieces links local and Head times to the retained or revised events. Protect outputs containing text, pixels, responses and paths.

Execution completion, Head timeline coverage, strict acceptance and publication permission are independent. original_gaps and new_gaps separate source gaps from missing output coverage. Unresolved claims, technical failures, unmapped pieces, invalid sources or remaining gaps can prevent strict acceptance. Publication is always disabled.

PASS covers only supported text agreement. Field support, tool substitutions, participation or Head fallback cannot verify a sentence or its timing. Disputes receive REVIEW. Technical failures and unevaluated items have no verdict. Candidate-based assessment leaves whole-episode assessment_complete false and suspends workflow delivery.

Re-entry requires the same context.workdir and intact owner, plans, frame cache, reservations.json and http receipts. Concurrent writers are rejected. Only unreserved batches may start. Stop and reconcile unknown outcomes by call_id with the provider. Never clear the ledger to retry. A fresh edc run creates another directory and may incur duplicate charges. Historical or differently bound ledgers cannot be imported.

See [SOURCE.json](SOURCE.json) for method, prompts and licensing. Public redistribution remains unconfirmed.
