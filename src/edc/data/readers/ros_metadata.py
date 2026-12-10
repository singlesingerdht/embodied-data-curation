"""ROS 录包通用元数据辅助：Odometry 坐标系记录与按配置声明解析停顿/分段事件标记。"""
from typing import Any, List, Mapping, Optional


def parse_pause_markers(
    events: List[tuple],
    spec: Mapping[str, Any],
) -> Optional[List[dict]]:
    """按声明的 pause_markers 协议解析事件流为停顿/切换区间。

    当前支持 `format == 'suffix_01'`（末尾 `'0'` 开始 / `'1'` 结束，前一段结束到下一段开始之间为切换区间）。
    返回 None 表示未识别到任何有效标记（调用方不写入元数据，算法走通用兜底路径）；
    返回空列表 [] 表示确有有效起止标记但整条数据仅含单段、无切换区间。
    """
    if not events or not spec:
        return None
    fmt = spec.get("format")
    if fmt != "suffix_01":
        raise ValueError(f"Unsupported pause_markers format: {fmt!r}")
    separator = spec.get("separator")
    ignore = {str(item).strip().lower() for item in (spec.get("ignore") or ())}

    windows: List[dict] = []
    pending_end = None
    recognized = 0
    for ts, raw_text in sorted(events, key=lambda item: item[0]):
        text = str(raw_text).strip()
        if not text or text.lower() in ignore:
            continue
        if separator is not None and separator not in text:
            continue
        marker = text[-1]
        if marker not in {"0", "1"}:
            continue
        recognized += 1
        label = text.split(separator, 1)[0].strip() if separator else text[:-1].strip()
        if marker == "1":
            pending_end = (float(ts), label)
        elif marker == "0" and pending_end is not None and float(ts) >= pending_end[0]:
            windows.append({
                "start_time": pending_end[0],
                "end_time": float(ts),
                "from_label": pending_end[1],
                "to_label": label,
                "source": "pause_markers",
            })
            pending_end = None
    return windows if recognized > 0 else None


def record_odometry_frames(topic, message, row):
    if topic.msg_type not in {'nav_msgs/msg/Odometry', 'nav_msgs/Odometry'}:
        return
    if topic.frame_evidence is None:
        topic.frame_evidence = {
            'message_type': topic.msg_type,
            'field_references': {
                'position': 'header.frame_id', 'orientation': 'header.frame_id',
                'pose_covariance': 'header.frame_id', 'lin_vel': 'child_frame_id',
                'ang_vel': 'child_frame_id', 'twist_covariance': 'child_frame_id'},
            'segments': [], 'coordinate_transform_applied': False,
            'calibration_confirmed': False,
        }
    header = getattr(getattr(message, 'header', None), 'frame_id', None)
    child = getattr(message, 'child_frame_id', None)
    frames = {'header.frame_id': header, 'child_frame_id': child}
    segments = topic.frame_evidence['segments']
    if segments and segments[-1]['frames'] == frames and segments[-1]['stop_row'] == row:
        segments[-1]['stop_row'] = row + 1
    else:
        segments.append({'start_row': row, 'stop_row': row + 1, 'frames': frames})
