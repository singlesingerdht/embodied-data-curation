"""文件与通道结构完整性检查 (DF 方案)

检查项:
  - 文件完整性: 存在/可读/格式识别
  - 通道完整性: 必需通道存在 + 消息数非零
  - 相机配对: 每个 image topic 有对应 camera_info
  - 相机配置: 显式 sensor_id 对应的必需模态存在且非空
  - 标定有效性 (按机器人配置可选): 声明的标定话题存在、可解码且所有消息中要求字段均为 true
"""
import os
from pathlib import Path
from typing import Dict, List, Optional
from edc.data.ir.metadata import TopicInfo, MODALITY_IMAGE


def check_file_integrity(path: str) -> dict:
    """文件完整性: 存在/可读/大小"""
    p = Path(path)
    if not p.exists():
        return {"exists": False, "readable": False, "format": "unknown", "size_bytes": 0,
                "severity": "error", "reason": "file_not_found"}
    if not os.access(path, os.R_OK):
        return {"exists": True, "readable": False, "format": "unknown", "size_bytes": p.stat().st_size if p.is_file() else 0,
                "severity": "error", "reason": "not_readable"}
    fmt = _detect_format(p)
    return {
        "exists": True, "readable": True,
        "format": fmt,
        "size_bytes": p.stat().st_size if p.is_file() else 0,
        "is_dir": p.is_dir(),
        "severity": "pass" if fmt != "unknown" else "warning",
        "reason": "ok" if fmt != "unknown" else "unrecognized_format",
    }


def _detect_format(p: Path) -> str:
    """统一走 IR 层格式探测 (data.ir.detect_format)。

    与旧本地实现的差异: 能识别 lerobot/episode/dataset/json 及
    .avi/.mov/.mkv 等视频扩展; 目录探测基于顶层结构而非递归扩展名集合。
    仅用于报告展示与 unknown 判定, 不影响其他检查逻辑。
    """
    try:
        from edc.data.ir.metadata import detect_format
        return detect_format(str(p))
    except ImportError:
        # 独立导入 (无 QA 根路径) 时退回本地最简扩展名映射
        ext = p.suffix.lower()
        return {
            ".bag": "ros1_bag", ".db3": "ros2_bag", ".mcap": "mcap",
            ".parquet": "parquet", ".pq": "parquet", ".h5": "hdf5",
            ".hdf5": "hdf5", ".mp4": "mp4", ".bvh": "bvh",
        }.get(ext, "unknown" if p.is_file() else "dataset")


def check_topics(topics: Dict[str, TopicInfo],
                 required_topics: Optional[List[str]] = None) -> dict:
    """通道完整性: 必需通道存在 + 消息数非零"""
    result = {
        "total_topics": len(topics),
        "topic_names": list(topics.keys()),
        "missing_required": [],
        "empty_topics": [],
        "severity": "pass",
    }
    if required_topics:
        for req in required_topics:
            if req not in topics:
                result["missing_required"].append(req)
            elif topics[req].count == 0:
                result["empty_topics"].append(req)
    for name, ti in topics.items():
        if ti.count == 0:
            result["empty_topics"].append(name)
    if result["missing_required"]:
        result["severity"] = "error"
    elif result["empty_topics"]:
        result["severity"] = "warning"
    return result


def check_camera_pairs(topics: Dict[str, TopicInfo]) -> dict:
    """相机配对: 每个 image topic 有对应 camera_info"""
    image_topics = [n for n, ti in topics.items() if ti.modality == MODALITY_IMAGE]
    pairs = []
    orphans = []
    for img in image_topics:
        info = _infer_camera_info(img, topics)
        pairs.append({"image": img, "camera_info": info, "paired": info is not None})
        if info is None:
            orphans.append(img)
    return {
        "image_count": len(image_topics),
        "paired_count": len(image_topics) - len(orphans),
        "orphan_images": orphans,
        "pairs": pairs,
        "severity": "warning" if orphans else "pass",
    }


def _infer_camera_info(img_topic: str, topics: Dict[str, TopicInfo]) -> Optional[str]:
    parts = img_topic.split("/")
    if len(parts) >= 2:
        cam_prefix = "/".join(parts[:-1])
        info_topic = cam_prefix + "/camera_info"
        if info_topic in topics:
            return info_topic
    return None


def check_camera_configuration(topics, requirements=None, channel_config=None):
    """Validate explicit sensor/modalities, never infer cross-camera symmetry."""
    import fnmatch
    from edc.data.ir.modalities import normalize_modality
    if not requirements and not any(t.modality in {"image", "rgb", "depth"} for t in topics.values()):
        return {"evaluated": True, "severity": "pass", "checks": [],
                "reason": "数据里没有相机，机器人 yaml 也没写 cameras：没有相机要查"}
    if not requirements:
        return {"evaluated": False, "severity": "not_evaluated", "checks": [],
                "reason": "未配置 camera_requirements；不推断各相机应具有相同通道"}
    checks = []
    for sensor, modalities in requirements.items():
        for modality in modalities:
            declarations = [(p, c) for p, c in (channel_config or {}).items()
                            if c.get("sensor_id") == sensor
                            and normalize_modality(c.get("modality", "other")) == modality]
            matches = []
            for name, topic in topics.items():
                config = next((c for p, c in (channel_config or {}).items()
                               if fnmatch.fnmatchcase(name, p)), {})
                if (config.get("sensor_id") == sensor
                        and normalize_modality(config.get("modality", "other")) == modality):
                    matches.append((name, topic))
            status = ("unmapped" if not declarations else "missing" if not matches else
                      "modality_mismatch" if any(normalize_modality(t.modality) != modality for _, t in matches) else
                      "empty" if any(t.count == 0 for _, t in matches) else "present")
            checks.append({"sensor_id": sensor, "modality": modality, "status": status,
                           "configured_patterns": [p for p, _ in declarations],
                           "channels": [n for n, _ in matches],
                           "counts": {n: t.count for n, t in matches}})
    complete = not any(c['status'] == 'unmapped' for c in checks)
    failed = any(c['status'] in {'missing', 'empty', 'modality_mismatch'} for c in checks)
    return {"evaluated": complete, "camera_count": len(requirements), "checks": checks,
            "reason": None if complete else "所需相机模态尚未完成通道映射；请确认配置",
            "severity": "error" if failed else "pass" if complete else "not_evaluated",
            "scope": "explicit required modalities per sensor; no symmetry inference"}


def _calibration_field_label(field: str) -> str:
    """将常见标定布尔字段名映射为通俗中文名称，未知字段保持原名。"""
    low = str(field).lower()
    if "intrinsic" in low:
        return "内参"
    if "extrinsic" in low:
        return "外参"
    return str(field)


def _format_calibration_false(field: str, false_count: int, msg_count: int) -> str:
    label = _calibration_field_label(field)
    count_part = "" if msg_count == 1 else f"，{false_count}/{msg_count} 条"
    return f"{label}未标定（{field}=false{count_part}）"


def check_calibration(calibration_spec=None, calibration_data=None) -> dict:
    """按机器人配置检查标定消息中的必需布尔字段是否全部为 true。"""
    if not calibration_spec:
        return {
            "configured": False,
            "evaluated": False,
            "severity": "not_applicable",
            "status": "not_configured",
            "reason": "未配置标定检查",
        }
    source = str(calibration_spec["source"])
    required_true = [str(f) for f in calibration_spec["required_true"]]
    base = {
        "configured": True,
        "evaluated": True,
        "source": source,
        "required_true": required_true,
        "topic_present": False,
        "message_count": 0,
        "valid_message_count": 0,
        "invalid_message_count": 0,
        "decode_error_count": 0,
        "failed_fields": [],
        "missing_fields": [],
        "invalid_type_fields": [],
        "field_stats": {},
        "invalid_samples": [],
        "decode_errors": [],
    }
    if not isinstance(calibration_data, dict) or not calibration_data.get("topic_present"):
        return {**base, "status": "missing_topic", "severity": "error", "passed": False,
                "reason": f"缺少标定话题：{source}"}

    msg_count = int(calibration_data.get("message_count", 0) or 0)
    valid_count = int(calibration_data.get("valid_message_count", 0) or 0)
    invalid_count = int(calibration_data.get("invalid_message_count", 0) or 0)
    decode_err_count = int(calibration_data.get("decode_error_count", 0) or 0)
    field_stats = calibration_data.get("field_stats") or {}
    invalid_samples = list(calibration_data.get("invalid_samples") or [])
    decode_errors = list(calibration_data.get("decode_errors") or [])

    failed_fields = [f for f in required_true if int((field_stats.get(f) or {}).get("false_count", 0) or 0) > 0]
    missing_fields = [f for f in required_true if int((field_stats.get(f) or {}).get("missing_count", 0) or 0) > 0]
    invalid_type_fields = [
        f for f in required_true if int((field_stats.get(f) or {}).get("invalid_type_count", 0) or 0) > 0
    ]
    base.update(
        topic_present=True,
        message_count=msg_count,
        valid_message_count=valid_count,
        invalid_message_count=invalid_count,
        decode_error_count=decode_err_count,
        failed_fields=failed_fields,
        missing_fields=missing_fields,
        invalid_type_fields=invalid_type_fields,
        field_stats=field_stats,
        invalid_samples=invalid_samples,
        decode_errors=decode_errors,
    )
    if msg_count == 0:
        return {**base, "status": "empty", "severity": "error", "passed": False,
                "reason": f"标定话题无消息：{source}"}

    parts = []
    for f in required_true:
        st = field_stats.get(f) or {}
        fc = int(st.get("false_count", 0) or 0)
        mc = int(st.get("missing_count", 0) or 0)
        tc = int(st.get("invalid_type_count", 0) or 0)
        if fc > 0:
            parts.append(_format_calibration_false(f, fc, msg_count))
        if mc > 0:
            parts.append(f"缺少字段 {f}" if msg_count == 1 else f"缺少字段 {f}（{mc}/{msg_count} 条）")
        if tc > 0:
            parts.append(f"{f} 类型非布尔值" if msg_count == 1 else f"{f} 类型非布尔值（{tc}/{msg_count} 条）")
    detail = "、".join(parts)

    if decode_err_count > 0:
        reason = f"标定消息解码失败（{source}）：{decode_err_count}/{msg_count} 条解码失败"
        if detail:
            reason += f"；另含 {detail}"
        return {**base, "status": "decode_error", "severity": "error", "passed": False, "reason": reason}

    if invalid_count > 0 or detail:
        reason = f"标定无效（{source}）：{detail or f'{invalid_count}/{msg_count} 条不满足要求'}"
        return {**base, "status": "invalid", "severity": "error", "passed": False, "reason": reason}

    flags = "、".join(f"{f}=true" for f in required_true)
    return {**base, "status": "valid", "severity": "pass", "passed": True,
            "reason": f"{source} 标定有效（{flags}，共 {msg_count} 条）"}


def check_structure(path: str,
                    topics: Optional[Dict[str, TopicInfo]] = None,
                    required_topics: Optional[List[str]] = None,
                    camera_requirements=None, channel_config=None,
                    calibration_spec=None, calibration_data=None) -> dict:
    """一站式结构检查"""
    fi = check_file_integrity(path)
    if fi["severity"] == "error":
        return {"file_integrity": fi, "severity": "error", "passed": False}
    topics = topics or {}
    tp = check_topics(topics, required_topics) if topics else {"severity": "pass"}
    cp = check_camera_pairs(topics) if topics else {"severity": "pass"}
    cs = check_camera_configuration(topics, camera_requirements, channel_config)
    cal = check_calibration(calibration_spec, calibration_data)
    rank = {"pass": 0, "warning": 1, "error": 2}
    sev = max(fi["severity"], tp.get("severity", "pass"),
              cp.get("severity", "pass"), cs.get("severity", "pass"),
              cal.get("severity", "pass") if cal.get("configured") else "pass",
              key=lambda s: rank.get(s, 0))
    res = {
        "file_integrity": fi,
        "topics": tp,
        "camera_pairs": cp,
        "camera_configuration": cs,
        "camera_symmetry": {"evaluated": False, "severity": "not_evaluated",
                            "reason": "Legacy inference disabled; see camera_configuration"},
        "severity": sev,
        "passed": sev == "pass",
    }
    if cal.get("configured"):
        res["calibration"] = cal
    return res
