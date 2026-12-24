"""模块: 结构完整性，框架通过 assess 调用（algorithm.py）。"""
from edc.algorithms.data_quality.shared.attribution import format_report
from edc.algorithms.data_quality.shared.quality_reporter import to_grade, normalize_weights
from edc.algorithms.data_quality.algorithms.Structure_Check.structure_check import check_structure

S_DEFAULTS = {"文件存在": 0.20, "文件可读": 0.20, "格式支持": 0.15,
              "通道完整性": 0.20, "相机配对": 0.15, "相机对称": 0.10}
_CALIBRATION_WEIGHT = 0.15

_CAMERA_STATUS_LABELS = {
    "missing": "缺少",
    "empty": "无数据",
    "modality_mismatch": "模态不匹配",
    "unmapped": "未映射",
}


def _camera_config_summary(cs: dict) -> str:
    if not cs.get("evaluated"):
        return cs.get("reason") or "未配置相机要求"
    checks = cs.get("checks") or []
    if not checks:
        return cs.get("reason") or "无必需相机要求"
    bad = [c for c in checks if c.get("status") != "present"]
    if not bad:
        return f"已检查 {len(checks)} 项相机配置，全部正常"
    parts = []
    for status, label in _CAMERA_STATUS_LABELS.items():
        names = [
            f"{c['sensor_id']}({c['modality']})" if c.get("modality") and c.get("modality") != "rgb" else c["sensor_id"]
            for c in bad if c.get("status") == status
        ]
        if names:
            parts.append(f"{label}：{'、'.join(names)}")
    return "；".join(parts) if parts else f"异常 {len(bad)} 项"


def _severity_to_score(sev: str) -> float:
    return {"pass": 100.0, "warning": 70.0, "error": 0.0}.get(sev, 0.0)


def _sev_to_passed(sev: str) -> bool:
    return sev != "error"


def assess(path: str, topics: dict = None, required_topics: list = None,
           weights: dict = None, camera_requirements=None, channel_config=None,
           calibration_spec=None, calibration_data=None) -> dict:
    # 直接调用一站式检查
    result = check_structure(
        path, topics, required_topics, camera_requirements, channel_config,
        calibration_spec=calibration_spec, calibration_data=calibration_data,
    )
    cal = result.get("calibration")
    defaults = {**S_DEFAULTS, "标定有效性": _CALIBRATION_WEIGHT} if (cal and cal.get("configured")) else S_DEFAULTS
    s_weights, s_warns = normalize_weights(defaults, weights, "结构完整性")
    fi = result["file_integrity"]

    subs = []
    atoms = [
        ("文件存在", fi["severity"] if not fi.get("exists", True) else "pass",
         "文件存在" if fi.get("exists", True) else "文件不存在"),
        ("文件可读", fi["severity"] if not fi.get("readable", True) else "pass",
         "可读" if fi.get("readable", True) else "不可读"),
        ("格式支持", "warning" if fi.get("format") == "unknown" else "pass",
         f"格式={fi.get('format', '?')}"),
    ]

    ti = result.get("topics", {})
    if ti and "total_topics" in ti:
        atoms.append(
            ("通道完整性", ti["severity"],
             f"total={ti['total_topics']} missing={ti.get('missing_required',[])} empty={ti.get('empty_topics',[])}")
        )
    else:
        atoms.append(("通道完整性", "pass", "无 topic 数据, 跳过"))

    cp = result.get("camera_pairs", {})
    if cp and "image_count" in cp:
        atoms.append(
            ("相机配对", cp["severity"],
             f"paired={cp['paired_count']}/{cp['image_count']} orphan={len(cp.get('orphan_images',[]))}")
        )
    else:
        atoms.append(("相机配对", "pass", "无图像 topic, 跳过"))

    cs = result.get("camera_configuration", {})
    atoms.append(("相机对称", cs.get("severity", "not_evaluated"), _camera_config_summary(cs)))

    if cal and cal.get("configured"):
        atoms.append(("标定有效性", cal.get("severity", "error"), cal.get("reason") or ""))

    s_any_zero = False
    for name, sev, raw_val in atoms:
        if sev == "not_evaluated":
            subs.append({"name": "相机通道配置一致性", "legacy_weight_key": name,
                         "weight": 0., "passed": None, "score": None, "grade": "N/A",
                         "gap": 0., "weighted_gap": 0., "raw_value": raw_val, "details": []})
            continue
        score = _severity_to_score(sev)
        if score == 0:
            s_any_zero = True
        subs.append({
            "name": "相机通道配置一致性" if name == "相机对称" else name, "weight": s_weights[name],
            "passed": _sev_to_passed(sev), "score": score, "gap": round(100 - score, 1),
            "weighted_gap": round((100 - score) * s_weights[name], 1),
            "raw_value": raw_val, "direction": "binary",
            "t_min": 1.0, "t_max": 0.0, "current_value": score,
            "details": [], "grade": to_grade(score),
        })

    measured = [s for s in subs if s["score"] is not None]
    denominator = sum(s["weight"] for s in measured)
    for sub in measured:
        sub["weight"] /= denominator
        sub["weighted_gap"] = round((100 - sub["score"]) * sub["weight"], 1)
    total = 0 if s_any_zero else round(sum(s["score"] * s["weight"] for s in measured), 1)
    passed = not s_any_zero

    module = {
        "name": "结构完整性", "module_key": "structure_check", "max_score": 100,
        "total_score": total, "passed": passed, "sub_indicators": subs,
        "warnings": s_warns, "grade": to_grade(total),
        "threshold_profile": {"thresholds": dict(defaults)},
    }
    report = format_report(module, threshold=85.0)
    report["structure"] = result
    report["assessment_complete"] = bool(cs.get("evaluated"))
    report["method_version"] = "structure_camera_configuration_v2"
    if not report["assessment_complete"]:
        report.setdefault("warnings", []).append(cs.get("reason", "相机配置尚未检查"))
        if report.get("verdict") != "DO_NOT_USE":
            report.update(verdict="OBSERVATION", passed=None)
    return report
