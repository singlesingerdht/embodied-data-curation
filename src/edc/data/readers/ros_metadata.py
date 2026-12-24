"""ROS 录包通用元数据辅助：Odometry 坐标系记录、停顿/分段事件标记解析与标定有效性字段采集。"""
import copy
import dataclasses
from typing import Any, Dict, List, Mapping, Optional

_MISSING = object()
_MAX_CALIBRATION_SAMPLES = 10
_MAX_SERIALIZE_DEPTH = 12


def _ros_message_to_plain(obj: Any, _depth: int = 0) -> Any:
    """将反序列化后的 ROS/Protobuf 消息递归转为可 JSON 序列化的基础 Python 对象。"""
    if _depth > _MAX_SERIALIZE_DEPTH:
        return repr(obj)
    if obj is None or isinstance(obj, (bool, int, float, str)):
        return obj
    if isinstance(obj, (bytes, bytearray, memoryview)):
        return {"bytes_len": len(obj)}
    tname = type(obj).__name__
    tmod = type(obj).__module__
    if tmod.startswith("numpy"):
        if hasattr(obj, "tolist"):
            return _ros_message_to_plain(obj.tolist(), _depth + 1)
        if hasattr(obj, "item"):
            return _ros_message_to_plain(obj.item(), _depth + 1)
    if isinstance(obj, Mapping):
        return {str(k): _ros_message_to_plain(v, _depth + 1) for k, v in obj.items() if not str(k).startswith("_")}
    if isinstance(obj, (list, tuple)):
        return [_ros_message_to_plain(v, _depth + 1) for v in obj]
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {
            f.name: _ros_message_to_plain(getattr(obj, f.name), _depth + 1)
            for f in dataclasses.fields(obj)
            if not f.name.startswith("_")
        }
    if hasattr(obj, "DESCRIPTOR") and hasattr(obj.DESCRIPTOR, "fields"):
        return {
            f.name: _ros_message_to_plain(getattr(obj, f.name), _depth + 1)
            for f in obj.DESCRIPTOR.fields
        }
    if hasattr(obj, "__dict__"):
        return {
            k: _ros_message_to_plain(v, _depth + 1)
            for k, v in vars(obj).items()
            if not k.startswith("_")
        }
    return str(obj)


def _resolve_field(obj: Any, field_path: str) -> Any:
    """Resolve a top-level or dot-separated attribute/key path on a decoded message."""
    current = obj
    for part in field_path.split("."):
        if isinstance(current, Mapping):
            if part not in current:
                return _MISSING
            current = current[part]
        else:
            if not hasattr(current, part):
                return _MISSING
            current = getattr(current, part)
    return current


def _strict_bool(value: Any) -> Optional[bool]:
    """Return Python bool for strict boolean values (bool / numpy.bool_), else None."""
    if isinstance(value, bool):
        return value
    if type(value).__name__ in {"bool", "bool_"} and type(value).__module__.startswith("numpy"):
        return bool(value)
    return None


class CalibrationCheckCollector:
    """按配置声明采集指定标定话题中各布尔有效性字段的统计与异常样例。"""

    def __init__(self, spec: Mapping[str, Any]):
        self.source = str(spec["source"])
        self.required_true = [str(f) for f in spec["required_true"]]
        self.topic_present = False
        self.message_count = 0
        self.valid_message_count = 0
        self.invalid_message_count = 0
        self.decode_error_count = 0
        self.field_stats: Dict[str, Dict[str, int]] = {
            field: {"true_count": 0, "false_count": 0, "missing_count": 0, "invalid_type_count": 0}
            for field in self.required_true
        }
        self.invalid_samples: List[dict] = []
        self.decode_errors: List[dict] = []
        self._latest_params: Optional[Any] = None
        self._latest_timestamp: Optional[float] = None

    def mark_topic_present(self) -> None:
        self.topic_present = True

    def record_message(self, decoded: Any, *, timestamp: Optional[float] = None) -> None:
        self.topic_present = True
        idx = self.message_count
        self.message_count += 1
        self._latest_params = _ros_message_to_plain(decoded)
        self._latest_timestamp = float(timestamp) if timestamp is not None else None
        issues = []
        for field in self.required_true:
            stats = self.field_stats[field]
            val = _resolve_field(decoded, field)
            if val is _MISSING:
                stats["missing_count"] += 1
                issues.append({"field": field, "status": "missing"})
                continue
            parsed = _strict_bool(val)
            if parsed is None:
                stats["invalid_type_count"] += 1
                issues.append({"field": field, "status": "invalid_type", "value": repr(val)})
            elif parsed:
                stats["true_count"] += 1
            else:
                stats["false_count"] += 1
                issues.append({"field": field, "status": "false", "value": False})
        if not issues:
            self.valid_message_count += 1
        else:
            self.invalid_message_count += 1
            if len(self.invalid_samples) < _MAX_CALIBRATION_SAMPLES:
                self.invalid_samples.append({
                    "index": idx,
                    "timestamp": float(timestamp) if timestamp is not None else None,
                    "issues": issues,
                })

    def record_decode_error(self, error: Any, *, timestamp: Optional[float] = None) -> None:
        self.topic_present = True
        idx = self.message_count
        self.message_count += 1
        self.decode_error_count += 1
        if len(self.decode_errors) < _MAX_CALIBRATION_SAMPLES:
            self.decode_errors.append({
                "index": idx,
                "timestamp": float(timestamp) if timestamp is not None else None,
                "error": str(error),
            })

    def finalize(self) -> dict:
        return {
            "source": self.source,
            "required_true": list(self.required_true),
            "topic_present": self.topic_present,
            "message_count": self.message_count,
            "valid_message_count": self.valid_message_count,
            "invalid_message_count": self.invalid_message_count,
            "decode_error_count": self.decode_error_count,
            "field_stats": {k: dict(v) for k, v in self.field_stats.items()},
            "invalid_samples": list(self.invalid_samples),
            "decode_errors": list(self.decode_errors),
        }

    def finalize_params(self) -> Optional[dict]:
        """返回最新一条已解析的标定参数本体（供下游算法从 episode.metadata['calibration'] 直接读取）。"""
        if self._latest_params is None:
            return None
        return {
            "source": self.source,
            "valid": (
                self.topic_present
                and self.message_count > 0
                and self.decode_error_count == 0
                and self.invalid_message_count == 0
            ),
            "message_count": self.message_count,
            "timestamp": self._latest_timestamp,
            "params": copy.deepcopy(self._latest_params),
        }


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
