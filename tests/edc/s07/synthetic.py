"""Deterministic ROS 2 / FLORA fixtures. No camera files, model or credentials needed."""
from fractions import Fraction
from hashlib import sha256
import json

import av
import numpy as np
from mcap.writer import Writer
from rosbags.typesys import Stores, get_types_from_msg, get_typestore
import yaml


CAMERAS = ("head_front", "camera1", "camera3")
FPS = 10
COUNT = 80


def encode(path, seed, *, start=0, variable=False):
    rng = np.random.default_rng(seed)
    packets = []
    with av.open(str(path), "w") as container:
        stream = container.add_stream("libx264", rate=FPS)
        stream.width, stream.height = 96, 64
        stream.pix_fmt = "yuv420p"
        stream.options = {"preset": "ultrafast", "tune": "zerolatency",
                          "x264-params": "repeat-headers=1:keyint=1:threads=1"}
        # Overlapping exports use identical pixels for the same source frame.
        for _ in range(start):
            rng.integers(0, 256, size=(64, 96, 3), dtype=np.uint8)
        if variable:
            stream.codec_context.time_base = Fraction(1, 10 * FPS)
        for index in range(COUNT):
            pixels = rng.integers(0, 256, size=(64, 96, 3), dtype=np.uint8)
            frame = av.VideoFrame.from_ndarray(pixels, format="rgb24")
            frame.pts, frame.time_base = index, Fraction(1, FPS)
            if variable:
                frame.pts = 10 * index + (index + start) % 2 - start % 2
                frame.time_base = stream.codec_context.time_base
            packet, = stream.encode(frame)
            packets.append(bytes(packet))
            container.mux(packet)
        container.mux(stream.encode())
    return packets


def recording(path, packets, channels, gap):
    store = get_typestore(Stores.ROS2_HUMBLE)
    video = "foxglove_msgs/msg/CompressedVideo"
    store.register(get_types_from_msg(
        "builtin_interfaces/Time timestamp\nstring frame_id\nuint8[] data\nstring format\n", video))
    types = store.types
    joint = types["sensor_msgs/msg/JointState"]
    command = types["std_msgs/msg/Float64MultiArray"]
    pose = types["geometry_msgs/msg/PoseStamped"]
    layout = types["std_msgs/msg/MultiArrayLayout"]([], 0)
    arm_pose = types["geometry_msgs/msg/Pose"](
        types["geometry_msgs/msg/Point"](0.1, 0.2, 0.3),
        types["geometry_msgs/msg/Quaternion"](0., 0., 0., 1.))
    with path.open("wb") as stream:
        writer = Writer(stream)
        writer.start(profile="ros2")
        ids = {}
        total = 0

        def add(name, message):
            nonlocal total
            kind = message.__msgtype__
            if name not in ids:
                schema = writer.register_schema(kind, "ros2msg", store.generate_msgdef(kind, ros_version=2)[0].encode())
                ids[name] = writer.register_channel(name, "cdr", schema)
            writer.add_message(ids[name], t, bytes(store.serialize_cdr(message, kind)), t)
            total += 1

        for index, packet in enumerate(packets):
            t = 10**9 + index * 10**8 + int(gap and index >= 40) * 500_000_000
            stamp = types["builtin_interfaces/msg/Time"](*divmod(t, 10**9))
            header = types["std_msgs/msg/Header"](stamp, "base")
            add(channels["head_front"], types[video](stamp, "head", np.frombuffer(packet, np.uint8), "h264"))
            for side in ("left", "right"):
                names = channels[side]
                value = np.array([float(index % COUNT in range(9, 20))])
                add(names["command"], command(layout, value))
                add(names["pose"], pose(header, arm_pose))
                for role, data in (("gripper", value), ("joints", np.zeros(6))):
                    zeros = np.zeros_like(data)
                    add(names[role], joint(header, [f"j{i}" for i in range(len(data))], data, zeros, zeros))
        writer.finish()
    info = {"relative_file_paths": [path.name], "message_count": total}
    path.with_name("metadata.yaml").write_text(yaml.safe_dump({"rosbag2_bagfile_information": info}))


def make_case(root, robot, *, parts=1, score=1, gap=False, overlap=0, variable=False):
    root.mkdir(exist_ok=True)
    profile = yaml.safe_load(robot.read_text(encoding="utf8"))
    profile["calibration"]["S07_vision"]["status"] = "confirmed"
    (root / "robot.yaml").write_text(yaml.safe_dump(profile), encoding="utf8")
    channels = profile["calibration"]["S07_vision"]["topics"]
    ident = "episode_synthetic"
    segments, packets = [], []
    for index in range(parts):
        unit = ident if parts == 1 else f"segment_{index}"
        folder = root / unit
        folder.mkdir()
        seconds = COUNT / FPS
        first = index * (COUNT - overlap)
        offset = first / FPS + (first % 2 / (10 * FPS) if variable else 0)
        spec = dict(unit=unit, offset_s=offset, first_frame=first,
                    videos={}, annotation={}, dense={})
        for view, cam in enumerate(CAMERAS):
            video = folder / f"{cam}.mp4"
            encoded = encode(video, view if overlap else 100 * index + view,
                             start=first if overlap else 0, variable=variable)
            if not view:
                packets.extend(encoded[overlap:] if index else encoded)
            digest = sha256(video.read_bytes()).hexdigest()
            ann = dict(duration_s=seconds, input_sha256={"main": digest},
                       segments=[dict(start_s=0, end_s=seconds, caption="移动构件")])
            dense = dict(duration_s=seconds, num_frames=COUNT, invalid_clips=0,
                         segments=[dict(start_s=0, end_s=seconds, score=score)])
            for key, suffix, data in (("annotation", "annotation.json", ann), ("dense", "dense.jsonl", dense)):
                file = folder / f"{cam}.{suffix}"
                file.write_text(json.dumps(data) + "\n", encoding="utf8")
                spec[key][cam] = file.relative_to(root).as_posix()
            spec["videos"][cam] = video.relative_to(root).as_posix()
        segments.append(spec)
    bag = root / "capture.mcap"
    recording(bag, packets, channels, gap)
    mapping = dict(mcap=bag.name, yaml="metadata.yaml", parts=segments, playback_origin="shared_zero")
    entry = dict(id=ident, path=bag.name, format="mcap", metadata={"S07_vision": mapping})
    (root / "dataset.yaml").write_text(yaml.safe_dump(dict(schema_version=1, episodes=[entry])))
    return entry
