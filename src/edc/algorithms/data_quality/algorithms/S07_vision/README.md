# S07_vision

[简体中文](README.zh-CN.md) · [Provenance and licensing](SOURCE.json)

An opt-in, episode-level `data_quality` algorithm for retries, failed operations, loss of progress, stalls and unexpected object changes. It screens existing FLORA annotations and Dense segments, then assesses candidate windows using three video views and bimanual signals. Neither quality preset selects it.

## Offline check

Use a separate Python 3.12 environment at the source root. The runtime needs Python 3.11+ and compatible pinned wheels, including PyAV with H.264 decoding and libx264 encoding. Base installation supports discovery.

```sh
python -m pip install -e ".[s07-vision,test]"
edc algorithms
python -B -m pytest tests/edc/s07 -q
```

Tests generate synthetic ROS 2 MCAP, MP4 and FLORA inputs and replace network transport with deterministic replies. No credentials, weights or real recordings are required.

## Configure a recording

Copy the synthetic [robot profile](../../../../../../configs/robots/s07_vision.yaml), [dataset template](../../../../../../configs/algorithms/s07_vision_dataset.yaml) and [parameters](../../../../../../configs/algorithms/s07_vision.yaml). Save the dataset template as `data/dataset.yaml`. Templates describe a layout only. Verify every binding, scale, axis and clock before setting the calibration status to `confirmed`.

- Declare one indexed ROS 2 CDR MCAP per stable episode ID. Only a whole recording or a selector limited to `edc_channels` is supported. The dataset path is relative to its root. All files under episode metadata `S07_vision` are relative to the MCAP parent. Bind that exact file and its separate ROS bag `metadata.yaml` with the single filename and total message count.
- Bind a CompressedVideo H.264 head stream with acquisition timestamp, and each arm's Float64MultiArray scalar command (container log time), JointState gripper feedback, six JointState positions in radians and PoseStamped XYZ in metres with XYZW orientation. Feedback uses header stamps. An all-zero feedback header requires explicitly declared container time. Missing gripper feedback stays missing. Declare both arms, a confirmed common clock and separate command/feedback polarity per side (1 increasing opens, -1 decreasing opens, 0 unknown).
- Preserve the original head frame order one-to-one. Each part requires a distinct safe unit ID, playback `offset_s`, zero-based `first_frame`, and explicit `head_front`, `camera1` (left wrist) and `camera3` (right wrist) paths for each of videos, annotation and dense. For one uncut part, match the unit to the episode ID and use zero offsets. Declare a shared playback zero. Each Annotation JSON supplies the video SHA256 in `input_sha256.main`, duration and timestamped captions. Dense JSONL supplies frame count, duration, clip validity and timestamped scores 1–3. Verify their provenance before use. FLORA never runs automatically.
- EDC supplies the episode, channel metadata and raw time evidence. The method reads only mapped original topics to retain CDR semantics, integer nanoseconds, H.264 packets and native gripper scales. No second SI conversion is applied. The head luma fit preserves clock gaps. Approximate wrist playback alignment cannot establish acquisition sync.

### Synthetic layout and playback timeline

```text
data/
  dataset.yaml
  capture.mcap
  metadata.yaml
  episode_synthetic/
    head_front.mp4              camera1.mp4              camera3.mp4
    head_front.annotation.json  camera1.annotation.json  camera3.annotation.json
    head_front.dense.jsonl      camera1.dense.jsonl      camera3.dense.jsonl
```

For separate storage roots, prepare authorized byte-for-byte copies in a new input tree. Leave the originals in place. Use one directory per bag with its original MCAP filename and matching ROS metadata. To place the files under `data/bag_a/`, keep `dataset.yaml` in `data/` and set `episodes[].path` to `bag_a/capture.mcap`. The algorithm's paths remain relative to that MCAP's parent. Absolute paths, `..` and links outside that directory are rejected. Keep the robot profile and output separate.

For a single partial export use its own unit ID and declare its actual first frame and offset. Before screening, every part is checked against head frame indices and decoded PTS, even if it produces no candidates. Variable frame rates, gaps and overlapping exports are allowed. Shared frames must agree within timestamp quantization and different frames must not reverse playback order. Without shared frames or external anchors, order alone cannot verify a gap duration or an absolute partial offset. Check the export record. A contradiction rejects the episode before any request, without changing the timeline.

## Execution and privacy

```sh
edc run ./data --robot ./robot.yaml --algorithm S07_vision --params ./s07_vision.yaml --output ./results/s07
```

The default parameters disable external inference and report missing authorization. **Charges may apply.** Only after approval, set `allow_external_inference` to true and inject `S07_TEXT_API_KEY` securely in the process environment. Never put credentials in configuration. Each window uses at most one POST to `https://api.morouter.com/v1/chat/completions` for `qwen3.8-27b` (streaming, low reasoning effort, 4096 output tokens, four workers). The payload includes the fixed prompt, sampled JPEGs, frame IDs, times, physical changes, stillness, gaps and low-priority action text and Dense timing hints. The original normal/complex sampling budgets are 26/36.

## Results

Follow `catalog.json` to the record and its artifacts. The four columns in `EVENTS.csv` are episode ID, interval, category and description. A multi-label event occupies one row. Native events retain times, labels, retry index and windows. See `native/audit.json`, frames, coverage and mapping for evidence. Run metadata contains source paths. Treat images, caches, receipts and model replies as private.

A supported anomaly maps to `REVIEW`, including robot operation failure. `PASS` applies only to evaluated samples. Zero candidates means screening only, with no visual verdict. Missing input, calibration, dependency and processing failures have no quality verdict. Failed and unsent windows remain visible alongside successful findings. Check `screening`, `visual`, individual `assessment_complete` flags and `selection.json`. Each scope describes one half-open original head-frame range, with extra coverage reports for disjoint ranges and [0, 0) for empty coverage. A completed job can have incomplete episode coverage.

The same work directory is locked and bound to the episode, inputs, configuration and code. Valid receipts can be reused. Unknown submissions are never retried automatically. Check accounting and reservations before recovery. Each CLI invocation creates a new run and can incur new charges. Do not delete claims or modify past records.
