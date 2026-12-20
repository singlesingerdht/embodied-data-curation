"""Bind one EDC episode to declared raw topics and exported FLORA inputs."""
import json
import math
from pathlib import Path, PureWindowsPath
import re

import yaml

from .common import CAMERAS, read
from .sensors.bag import SIDES, inspect
from .sensors.extract import checksum


class InputError(ValueError):
    """Only fixed diagnostics and role names may reach the public report."""


class CalibrationError(InputError):
    pass


def check(condition, message):
    if not condition:
        raise InputError(message)


def safe(name):
    check(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name)
          and not name.endswith(".") and not PureWindowsPath(name).is_reserved(), "无效的分段或窗口标识")
    return name


def calibration(episode):
    config = episode.profile.get("calibration", {}).get("S07_vision", {})
    if config.get("status") != "confirmed":
        raise CalibrationError("请在机器人配置确认 S07_vision 原始尺度、方向、通道和共同 clock")
    topics = config.get("topics", {})
    check(set(topics) == {"head_front", *SIDES}, "需显式绑定 head_front、left、right")
    polarity = config.get("gripper_polarity", {})
    if not isinstance(polarity, dict) or set(polarity) != set(SIDES):
        raise CalibrationError("缺少左右臂 gripper_polarity 标定，方向未知时显式填 0")
    ordered = {"head_front": topics["head_front"]}
    for side in SIDES:
        if (not isinstance(polarity[side], dict) or set(polarity[side]) != {"command", "gripper"}
                or any(type(n) is not int or n not in (-1, 0, 1) for n in polarity[side].values())):
            raise CalibrationError(f"{side} 指令与反馈须分别标定为 -1、0 或 1")
        # Freeze the original channel iteration order independently of YAML key order.
        roles = ("command", "gripper", "joints", "pose")
        check(set(topics[side]) == set(roles), f"{side} 需声明 command、gripper、joints、pose")
        ordered[side] = {role: topics[side][role] for role in roles}
    return ordered, polarity


def channels(episode, topics):
    bindings = [("head_front", None, topics["head_front"])]
    bindings.extend((role, side, topic) for side in SIDES for role, topic in topics[side].items())
    names = [name for _, _, name in bindings]
    check(all(isinstance(name, str) and name for name in names) and len(set(names)) == len(names),
          "每个物理角色须绑定独立的原始话题")
    evidence = []
    missing = []
    for role, side, name in bindings:
        label = f"{side}.{role}" if side else role
        channel = episode.channels.get(name)
        spec = episode.profile.get("channels", {}).get(name)
        if spec is None or channel is None or channel.count < 2:
            # Sparse or absent gripper feedback is explicitly missing in the native method.
            if role == "gripper" and spec and (episode.raw(name) is None or episode.raw(name).count < 2):
                evidence.append(dict(parameter=label, channel=name, available=False))
                continue
            missing.append(label)
            continue
        raw = episode.raw(name)
        check(raw and not channel.selection and Path(channel.source).resolve() == episode.path
              and channel.count == raw.count, f"{label} 必须是当前 MCAP 中未裁剪的原始通道")
        origin = "container" if role == "command" else "acquisition"
        if role not in ("command", "head_front") and all(t == 0 for t in raw.acquisition_timestamps_ns):
            origin = "container"
        check(channel.time_source == spec.get("time_source") == origin and isinstance(channel.clock, str) and channel.clock.strip()
              and channel.clock != "unknown" and len(channel.timestamps or []) == channel.count,
              f"{label} 缺少有效 {origin} 时间轴或 clock")
        times = raw.container_timestamps_ns if origin == "container" else raw.acquisition_timestamps_ns
        check(len(times) == channel.count and all(type(t) is int for t in times)
              and all(a < b for a, b in zip(times, times[1:])), f"{label} 缺少单调原始纳秒时间")
        if side:
            field = "data" if role == "command" else "position"
            kind = "command" if role == "command" else "feedback"
            dim = {"joints": 6, "pose": 3}.get(role, 1)
            modality = "pose" if role == "pose" else "joint_space"
            check(channel.modality == modality and channel.side == side and field in channel.fields
                  and channel.field_spec(field)["source_kind"] == kind
                  and channel.field_spec(field)["dimensions"] == [dim],
                  f"{label} 方向、字段、指令/反馈或维度不符")
            original = {**spec, **spec.get("field_metadata", {}).get(field, {})}
            if role in ("pose", "joints"):
                unit = "m" if role == "pose" else "rad"
                check(original.get("unit") == unit, f"{label} 需要原始单位 {unit}")
            if role == "pose":
                check(original.get("coordinate_frame"), f"{label} 缺少坐标系")
        else:
            check(channel.modality == "rgb", "head_front 需为 RGB")
        evidence.append(dict(parameter=label, channel=name, available=True, count=channel.count,
                             time_source=origin, clock=channel.clock, raw_unit="ns"))
    check(not missing, "缺少声明或有效通道 " + ", ".join(missing))
    check(len({b["clock"] for b in evidence if b["available"]}) == 1,
          "物理信号与头部视频须显式共用同一 clock，不以图像近似匹配证明同步")
    return evidence


def local_file(root, name, label, missing):
    check(isinstance(name, str) and name and not Path(name).anchor and ":" not in name
          and ".." not in Path(name).parts, f"{label} 需为 MCAP 同目录下的相对路径")
    path = (root / name).resolve()
    check(path.is_relative_to(root), f"{label} 不能超出 MCAP 所在目录")
    if not path.is_file():
        missing.append(label)
    return path


def bind(episode):
    check(episode.format == "mcap" and episode.path.is_file(), "仅支持单文件 ROS 2 MCAP")
    check(not set(episode.selector) - {"edc_channels"}, "不支持裁剪或未知 selector")
    mapping = episode.metadata.get("S07_vision")
    check(isinstance(mapping, dict), "缺少 dataset.yaml 的 episode.metadata.S07_vision 映射")
    check(mapping.get("playback_origin") == "shared_zero", "需确认三路导出视频共用分段播放零点")
    root = episode.path.parent
    missing = []
    bag = local_file(root, mapping.get("mcap"), "mcap", missing)
    check(bag == episode.path, "映射的 MCAP 与当前 episode.source 不符")
    meta = local_file(root, mapping.get("yaml"), "metadata.yaml", missing)
    check(meta.name == "metadata.yaml", "需提供 ROS bag 的 metadata.yaml")
    topics, polarity = calibration(episode)
    evidence = channels(episode, topics)
    parts = mapping.get("parts")
    check(isinstance(parts, list) and parts, "缺少显式 parts、分段偏移和原始帧起点")
    units = []
    used = set()
    for part in parts:
        name = safe(part.get("unit"))
        offset, first = part.get("offset_s"), part.get("first_frame")
        check(type(offset) in (float, int) and math.isfinite(offset) and offset >= 0
              and type(first) is int and first >= 0, "分段 offset_s 或 first_frame 无效")
        unit = dict(name=name, episode=episode.id, offset=float(offset), first_frame=first,
                    bindings=topics, bag=bag, metadata=meta, hash={}, media={})
        for field in ("videos", "annotation", "dense"):
            unit[field] = {}
            for cam in CAMERAS:
                label = f"{name}.{field}.{cam}"
                filename = part.get(field, {}).get(cam)
                if not filename:
                    missing.append(label)
                    continue
                path = local_file(root, filename, label, missing)
                check(path not in used and path not in (bag, meta), f"{label} 侧文件重复绑定")
                used.add(path)
                unit[field][cam] = path
        units.append(unit)
    check(not missing, "缺少文件 " + ", ".join(missing))
    check(len({u["name"].casefold() for u in units}) == len(units) == len({u["offset"] for u in units}),
          "分段名称或偏移重复")
    info = yaml.safe_load(meta.read_bytes())["rosbag2_bagfile_information"]
    check(info["relative_file_paths"] == [bag.name] and meta.parent == root, "metadata.yaml 未唯一指向当前单包")
    selected, total = inspect(bag, topics)
    check(info["message_count"] == total, "metadata.yaml 消息数与 MCAP 不符")
    check(all(row["available"] == (row["channel"] in selected) for row in evidence),
          "EDC 声明与 MCAP 索引不一致")
    return sorted(units, key=lambda u: u["offset"]), evidence, polarity


def validate_playback(units, source_count):
    """Test declared offsets against actual exported head PTS, including unscreened parts."""
    if len(units) == 1:
        unit = units[0]
        if unit["name"] == unit["episode"] or len(unit["indices"]) == source_count:
            check(unit["first_frame"] == 0 and unit["offset"] == 0,
                  f'{unit["name"]} 整集导出要求 first_frame 和 offset_s 均为 0')
        return

    # Each local time is a difference of two quantized PTS. Allow one stream
    # tick in total (two half ticks), plus ns rounding. Never alter the offset.
    bounds = {}
    for unit in units:
        origin = round(unit["offset"] * 10**9)
        for delta, index in unit["reference_ns"].items():
            error = unit["tick_ns"] + 1 if delta else 1
            lo, hi = origin + delta - error, origin + delta + error
            if index in bounds:
                left, right, other = bounds[index]
                lo, hi = max(left, lo), min(right, hi)
                check(lo <= hi, f'{unit["name"]} 与 {other} 的原始头部帧 {index} 播放时间冲突，请核对 first_frame 和 offset_s')
            bounds[index] = lo, hi, unit["name"]

    # A monotone assignment must exist across all units, even nested overlaps.
    # Gaps are unconstrained. Acquisition times are not playback timestamps.
    floor = None
    for index in sorted(bounds):
        lo, hi, name = bounds[index]
        check(floor is None or hi > floor, f'{name} 原始头部帧 {index} 播放时间逆序，请核对 first_frame 和 offset_s')
        floor = lo if floor is None else max(lo, floor)


def validate_media(units, source_count):
    """Preserve native FLORA checks. Record decoded PTS for exact original head frame indices."""
    import av

    bag_hash = checksum(units[0]["bag"])
    metadata_hash = checksum(units[0]["metadata"])
    for u in units:
        u["hash"].update(bag=bag_hash, metadata=metadata_hash)
        for cam in CAMERAS:
            video = u["videos"][cam]
            for field, key in (("videos", "video"), ("annotation", "annotation"), ("dense", "dense")):
                u["hash"][cam + "." + key] = checksum(u[field][cam])
            ann = read(u["annotation"][cam])
            check(isinstance(ann.get("segments"), list) and ann["segments"] and ann["duration_s"] > 0,
                  cam + " Annotation 缺动作或时长")
            check(ann["input_sha256"]["main"] == u["hash"][cam + ".video"], cam + " Annotation 视频摘要不符")
            rows = [json.loads(line) for line in u["dense"][cam].read_bytes().splitlines() if line.strip()]
            check(rows and all(isinstance(row.get("segments"), list) for row in rows)
                  and rows[0]["num_frames"] > 0 and rows[0]["duration_s"] > 0
                  and any(row["segments"] for row in rows), cam + " Dense 缺少有效记录")
            with av.open(str(video)) as container:
                stream = container.streams.video[0]
                check(stream.average_rate and stream.time_base and stream.start_time is not None,
                      cam + " 视频缺时间基")
                if stream.duration:
                    seconds = float(stream.duration * stream.time_base)
                    tolerance = max(.25, 2 / float(stream.average_rate))
                    check(all(abs(seconds - doc["duration_s"]) <= tolerance for doc in (ann, rows[0])),
                          cam + " 视频与 FLORA 时长不符")
                if stream.frames:
                    check(stream.frames == rows[0]["num_frames"], cam + " Dense 帧数不符")
                if cam == "head_front":
                    pts = [frame.pts for frame in container.decode(stream)]
                    check(len(pts) == rows[0]["num_frames"] and None not in pts
                          and all(a < b for a, b in zip(pts, pts[1:])), "头部视频帧数或 PTS 不符")
                    check(u["first_frame"] + len(pts) <= source_count, "分段超出原始头部帧范围")
                    u["tick_ns"] = math.ceil(stream.time_base * 10**9)
                    u["indices"] = {p: u["first_frame"] + i for i, p in enumerate(pts)}
                    u["reference_ns"] = {round((p - pts[0]) * stream.time_base * 10**9): index
                                         for p, index in u["indices"].items()}
                    check(len(u["reference_ns"]) == len(pts), "头部 PTS 不能区分到纳秒")
    check(len({u["hash"]["head_front.video"] for u in units}) == len(units), "分段重复使用主视角视频")
    check(all(a["first_frame"] < b["first_frame"] for a, b in zip(units, units[1:])), "原始帧起点与 offset_s 顺序不符")
    validate_playback(units, source_count)
