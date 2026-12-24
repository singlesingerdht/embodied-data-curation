"""回归测试：按机器人配置声明的标定有效性检查（data.calibration_check -> Structure_Check）。"""
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from edc.algorithms.base import AlgorithmResult, Item, decide
from edc.algorithms.data_quality.algorithms.Structure_Check.algorithm import yaml_camera_pairs
from edc.algorithms.data_quality.algorithms.Structure_Check.method import assess as structure_assess
from edc.algorithms.data_quality.algorithms.Structure_Check.structure_check import check_calibration
from edc.algorithms.data_quality.shared.verdicts import emit
from edc.data.channel_registry import read_unique_yaml
from edc.data.ir.canonical import open_dataset
from edc.data.ir.metadata import TopicInfo
from edc.data.readers.ros_metadata import CalibrationCheckCollector
from edc.execution.runner import run as run_edc
from edc.reporting.batch import episode_issues, page
from edc.robots.card import CardError, card_digest, compile_card, normalize_calibration_check
from edc.robots.profiles import load_profile


def _write_cdr_mcap(path: Path, cal_messages=None, *, include_cal_channel=True, corrupt_cal=False):
    """写一个最小的真实 ROS2 CDR MCAP 文件，包含 1 路关节通道和可选的标定话题。"""
    from mcap.writer import Writer
    from rosbags.typesys import Stores, get_types_from_msg, get_typestore

    store = get_typestore(Stores.EMPTY)
    joint_schema = (
        "std_msgs/Header header\n"
        "string[] name\n"
        "float64[] position\n"
        "float64[] velocity\n"
        "float64[] effort\n"
        "================================================================================\n"
        "MSG: std_msgs/Header\n"
        "builtin_interfaces/Time stamp\n"
        "string frame_id\n"
        "================================================================================\n"
        "MSG: builtin_interfaces/Time\n"
        "int32 sec\n"
        "uint32 nanosec\n"
    )
    cal_schema = "bool intrinsics_valid\nbool extrinsic_valid\n"
    store.register(get_types_from_msg(joint_schema, "sensor_msgs/msg/JointState"))
    store.register(get_types_from_msg(cal_schema, "protocol/msg/CalibrationParams"))

    JointState = store.types["sensor_msgs/msg/JointState"]
    Header = store.types["std_msgs/msg/Header"]
    Time = store.types["builtin_interfaces/msg/Time"]
    CalParams = store.types["protocol/msg/CalibrationParams"]

    with open(path, "wb") as f:
        writer = Writer(f)
        writer.start(profile="ros2", library="test")
        joint_sid = writer.register_schema(
            name="sensor_msgs/msg/JointState",
            encoding="ros2msg",
            data=joint_schema.encode(),
        )
        joint_cid = writer.register_channel(
            topic="/left_arm/joint_states",
            message_encoding="cdr",
            schema_id=joint_sid,
        )
        cal_cid = None
        if include_cal_channel:
            cal_sid = writer.register_schema(
                name="protocol/msg/CalibrationParams",
                encoding="ros2msg",
                data=cal_schema.encode(),
            )
            cal_cid = writer.register_channel(
                topic="/calibration_params",
                message_encoding="cdr",
                schema_id=cal_sid,
            )

        base_ns = int(1_700_000_000 * 1e9)
        for i in range(40):
            t_ns = base_ns + i * 100_000_000  # 4 秒，超过默认 3 秒最小时长
            sec = t_ns // 1_000_000_000
            nsec = t_ns % 1_000_000_000
            msg = JointState(
                header=Header(stamp=Time(sec=sec, nanosec=nsec), frame_id=""),
                name=["j1"],
                position=np.array([0.1 * i], dtype=np.float64),
                velocity=np.array([0.0], dtype=np.float64),
                effort=np.array([0.0], dtype=np.float64),
            )
            raw = bytes(store.serialize_cdr(msg, "sensor_msgs/msg/JointState"))
            writer.add_message(channel_id=joint_cid, log_time=t_ns, publish_time=t_ns, data=raw)

        if include_cal_channel and cal_cid is not None and cal_messages:
            for idx, (iv, ev) in enumerate(cal_messages):
                t_ns = base_ns + idx * 10_000_000
                if corrupt_cal:
                    raw = b"\x00\x01"  # 损坏的 CDR 字节
                else:
                    raw = bytes(
                        store.serialize_cdr(
                            CalParams(intrinsics_valid=iv, extrinsic_valid=ev),
                            "protocol/msg/CalibrationParams",
                        )
                    )
                writer.add_message(channel_id=cal_cid, log_time=t_ns, publish_time=t_ns, data=raw)
        writer.finish()


def _minimal_robot_card(*, with_calibration=True):
    card = {
        "robot": {"name": "test_bot", "confirmed_by": "tester"},
        "data": {},
        "other": [
            {"source": "/left_arm/joint_states", "field": "position", "unit": "unknown"},
        ],
    }
    if with_calibration:
        card["data"]["calibration_check"] = {
            "source": "/calibration_params",
            "required_true": ["intrinsics_valid", "extrinsic_valid"],
        }
    return card


def test_normalize_calibration_check_and_x1pro_mcap_yaml():
    """robot yaml 的 data.calibration_check 严格校验，且 x1pro_mcap.yaml 签名有效并仅对该机型启用。"""
    norm = normalize_calibration_check({
        "source": " /calibration_params ",
        "required_true": ["intrinsics_valid", "extrinsic_valid"],
    })
    assert norm == {
        "source": "/calibration_params",
        "required_true": ["intrinsics_valid", "extrinsic_valid"],
    }

    with pytest.raises(CardError):
        normalize_calibration_check({"source": "/calibration_params"})
    with pytest.raises(CardError):
        normalize_calibration_check({"source": "/calibration_params", "required_true": []})
    with pytest.raises(CardError):
        normalize_calibration_check({"source": "/calibration_params", "required_true": ["a", "a"]})
    with pytest.raises(CardError):
        normalize_calibration_check({"source": "/calibration_params", "required_true": ["a"], "extra": 1})

    robots_dir = Path(__file__).resolve().parents[2] / "configs" / "robots"
    x1_mcap_path = robots_dir / "x1pro_mcap.yaml"
    x1_card = read_unique_yaml(x1_mcap_path.read_text(encoding="utf-8"))
    assert x1_card["robot"]["signature"] == card_digest(x1_card)
    profile = load_profile(x1_mcap_path)
    assert profile["calibration_check"] == {
        "source": "/calibration_params",
        "required_true": ["intrinsics_valid", "extrinsic_valid"],
    }

    # 其他机型配置不应受到影响（无 calibration_check）
    for other_name in ("x1pro.yaml", "leju_kuavo.yaml", "franka_panda.yaml", "luoshi.yaml"):
        other_profile = load_profile(robots_dir / other_name)
        assert "calibration_check" not in other_profile


def test_collector_and_check_calibration_cover_all_edge_cases():
    spec = {"source": "/calibration_params", "required_true": ["intrinsics_valid", "extrinsic_valid"]}

    # 未配置时返回 not_configured
    unconfigured = check_calibration(None, None)
    assert unconfigured["configured"] is False
    assert unconfigured["severity"] == "not_applicable"

    # 话题缺失
    missing = check_calibration(spec, None)
    assert missing["status"] == "missing_topic" and missing["severity"] == "error"

    # 话题存在但 0 条消息
    c_empty = CalibrationCheckCollector(spec)
    c_empty.mark_topic_present()
    empty = check_calibration(spec, c_empty.finalize())
    assert empty["status"] == "empty" and empty["severity"] == "error"

    # 字段缺失 + 非布尔值（包括 int 1 不得误算为 bool True）
    c_bad_type = CalibrationCheckCollector(spec)
    c_bad_type.record_message(SimpleNamespace(intrinsics_valid=1), timestamp=1.0)
    bad_type = check_calibration(spec, c_bad_type.finalize())
    assert bad_type["status"] == "invalid" and bad_type["severity"] == "error"
    assert bad_type["invalid_type_fields"] == ["intrinsics_valid"]
    assert bad_type["missing_fields"] == ["extrinsic_valid"]

    # 支持 numpy.bool_
    c_np = CalibrationCheckCollector(spec)
    c_np.record_message(SimpleNamespace(intrinsics_valid=np.bool_(True), extrinsic_valid=np.bool_(True)), timestamp=1.0)
    ok_np = check_calibration(spec, c_np.finalize())
    assert ok_np["status"] == "valid" and ok_np["severity"] == "pass"

    # 多条消息：只要有 1 条为 false 即整体不通过
    c_multi = CalibrationCheckCollector(spec)
    c_multi.record_message(SimpleNamespace(intrinsics_valid=True, extrinsic_valid=True), timestamp=1.0)
    c_multi.record_message(SimpleNamespace(intrinsics_valid=True, extrinsic_valid=False), timestamp=2.0)
    multi = check_calibration(spec, c_multi.finalize())
    assert multi["status"] == "invalid" and multi["severity"] == "error"
    assert multi["valid_message_count"] == 1 and multi["invalid_message_count"] == 1
    assert multi["failed_fields"] == ["extrinsic_valid"]
    assert "外参未标定（extrinsic_valid=false，1/2 条）" in multi["reason"]


def test_rosbag_reader_respects_hints_without_hardcoding(tmp_path, monkeypatch):
    """RosBagReader 不写死 /calibration_params；仅在 hints 声明 calibration_check 时采集。"""
    from edc.data.readers import rosbag as rosbag_mod

    conn_joint = SimpleNamespace(topic="/left_arm/joint_states", msgtype="sensor_msgs/msg/JointState")
    conn_cal = SimpleNamespace(topic="/custom/cal", msgtype="protocol/msg/CalibrationParams")
    fake_rows = [
        (conn_joint, int(1.0e9), b"j0"),
        (conn_cal, int(1.0e9), b"ok"),
        (conn_cal, int(2.0e9), b"bad"),
    ]

    class _FakeAnyReader:
        connections = [conn_joint, conn_cal]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def messages(self):
            return iter(fake_rows)

        def deserialize(self, raw, msgtype):
            if msgtype == "protocol/msg/CalibrationParams":
                if raw == b"ok":
                    return SimpleNamespace(intrinsics_valid=True, extrinsic_valid=True)
                return SimpleNamespace(intrinsics_valid=False, extrinsic_valid=True)
            return SimpleNamespace(
                header=SimpleNamespace(stamp=SimpleNamespace(sec=1, nanosec=0), seq=0),
                position=[0.0],
                velocity=[0.0],
                effort=[0.0],
            )

    monkeypatch.setattr(rosbag_mod, "_reader", lambda path: _FakeAnyReader())
    bag_dir = tmp_path / "ros2_bag"
    bag_dir.mkdir()

    # 未声明 hints -> 不产出 calibration_check
    info_plain = rosbag_mod.RosBagReader().open(str(bag_dir))
    assert "calibration_check" not in info_plain.extra

    # 声明自定义 topic -> 精准采集全部消息
    hints = {"calibration_check": {"source": "/custom/cal", "required_true": ["intrinsics_valid", "extrinsic_valid"]}}
    info_cal = rosbag_mod.RosBagReader(hints=hints).open(str(bag_dir))
    cal = info_cal.extra["calibration_check"]
    assert cal["topic_present"] is True
    assert cal["message_count"] == 2
    assert cal["valid_message_count"] == 1
    assert cal["invalid_message_count"] == 1
    assert cal["field_stats"]["intrinsics_valid"]["false_count"] == 1
    assert cal["field_stats"]["extrinsic_valid"]["true_count"] == 2


@pytest.mark.parametrize(
    ("case", "cal_messages", "include_cal", "corrupt", "expected_verdict", "expected_substr"),
    [
        ("all_true_single", [(True, True)], True, False, "PASS", None),
        ("all_true_multi", [(True, True), (True, True)], True, False, "PASS", None),
        ("both_false", [(False, False)], True, False, "EXCLUDE", "内参未标定（intrinsics_valid=false）、外参未标定（extrinsic_valid=false）"),
        ("intrinsics_false", [(False, True)], True, False, "EXCLUDE", "内参未标定（intrinsics_valid=false）"),
        ("extrinsic_false", [(True, False)], True, False, "EXCLUDE", "外参未标定（extrinsic_valid=false）"),
        ("one_bad_in_multi", [(True, True), (True, False)], True, False, "EXCLUDE", "外参未标定（extrinsic_valid=false，1/2 条）"),
        ("missing_topic", None, False, False, "EXCLUDE", "缺少标定话题：/calibration_params"),
        ("empty_topic", [], True, False, "EXCLUDE", "标定话题无消息：/calibration_params"),
        ("corrupt_payload", [(True, True)], True, True, "EXCLUDE", "标定消息解码失败（/calibration_params）"),
    ],
)
def test_mcap_end_to_end_structure_check_and_reporting(
    tmp_path, case, cal_messages, include_cal, corrupt, expected_verdict, expected_substr
):
    mcap_path = tmp_path / f"{case}.mcap"
    _write_cdr_mcap(mcap_path, cal_messages=cal_messages, include_cal_channel=include_cal, corrupt_cal=corrupt)

    profile, _, _ = compile_card(_minimal_robot_card(with_calibration=True), tmp_path)
    out_dir = tmp_path / f"out_{case}"
    with open_dataset(mcap_path, profile=profile) as ds:
        run_edc(ds, algorithm_ids=["Structure_Check"], output=out_dir)

    runs = sorted((out_dir / "_runs").iterdir())
    quality = json.loads((runs[-1] / "quality.json").read_text(encoding="utf-8"))
    res = quality[0]["results"][0]
    assert res["algorithm"] == "Structure_Check"
    assert res["level"] == expected_verdict
    if expected_verdict == "PASS":
        assert quality[0]["decision"] == "keep"
    else:
        assert quality[0]["decision"] == "exclude"
        assert expected_substr in res["items"][0]["reason"]
        decisions = json.loads((runs[-1] / "decisions.json").read_text(encoding="utf-8"))
        issues = decisions[0]["issues"]
        assert len(issues) == 1
        assert issues[0]["algorithm"] == "Structure_Check"
        assert issues[0]["topic"] == "/calibration_params"
        assert issues[0]["level_code"] == "EXCLUDE"


def test_unconfigured_robot_ignores_invalid_calibration_topic(tmp_path):
    """未配置 data.calibration_check 的机型不会因录包里有无效 /calibration_params 而被误排除。"""
    mcap_path = tmp_path / "other_robot.mcap"
    _write_cdr_mcap(mcap_path, cal_messages=[(False, False)], include_cal_channel=True)

    profile, _, _ = compile_card(_minimal_robot_card(with_calibration=False), tmp_path)
    out_dir = tmp_path / "out_other"
    with open_dataset(mcap_path, profile=profile) as ds:
        run_edc(ds, algorithm_ids=["Structure_Check"], output=out_dir)

    runs = sorted((out_dir / "_runs").iterdir())
    quality = json.loads((runs[-1] / "quality.json").read_text(encoding="utf-8"))
    assert quality[0]["decision"] == "keep"
    assert quality[0]["results"][0]["level"] == "PASS"


def test_structure_check_calibration_failure_hides_nonfatal_camera_pairing_under_exclude(tmp_path):
    """标定无效触发 EXCLUDE 时，HTML/单元格仅展示致命标定原因，不混入非致命的相机配对扣分提示。"""
    source = tmp_path / "bad_cal.mcap"
    source.touch()
    channels = {
        "/cam_h/color/image_raw/compressed": {"sensor_id": "head", "modality": "rgb"},
    }
    requirements = {"head": ["rgb"]}
    profile = {
        "channels": channels,
        "camera_requirements": requirements,
        "camera_info": {},
        "declared_only": True,
    }
    topics = {n: TopicInfo(n, count=10, modality=c["modality"]) for n, c in channels.items()}
    cal_spec = {"source": "/calibration_params", "required_true": ["intrinsics_valid", "extrinsic_valid"]}
    collector = CalibrationCheckCollector(cal_spec)
    collector.record_message(SimpleNamespace(intrinsics_valid=False, extrinsic_valid=False), timestamp=1.0)

    raw = structure_assess(
        str(source),
        topics,
        camera_requirements=requirements,
        channel_config=channels,
        calibration_spec=cal_spec,
        calibration_data=collector.finalize(),
    )
    raw["structure"]["camera_pairs"] = yaml_camera_pairs(profile, topics)
    emitted = emit("Structure_Check", raw, {})

    item = emitted["edc_item"]
    note = emitted["edc_note"]
    assert item["verdict"] == "EXCLUDE"
    assert "标定无效（/calibration_params）：内参未标定（intrinsics_valid=false）、外参未标定（extrinsic_valid=false）" in item["reason"]
    assert "内参、外参未标定" in note
    assert "相机配对" not in note
    assert "没写 info" not in note

    algo_res = AlgorithmResult("Structure_Check", [Item(**item)], note)
    bag = {
        "name": "bad_cal.mcap",
        "source": str(source),
        "seconds": 1.0,
        "decision": decide([algo_res]),
        "algos": {"Structure_Check": algo_res.to_dict()},
    }
    issues = episode_issues(bag)
    assert issues == [{
        "level": "排除",
        "level_code": "EXCLUDE",
        "algorithm": "Structure_Check",
        "category": "标定无效",
        "topic": "/calibration_params",
        "time_position": "",
        "details": "内参未标定（intrinsics_valid=false）、外参未标定（extrinsic_valid=false）",
        "summary": "【标定无效】 /calibration_params：内参未标定（intrinsics_valid=false）、外参未标定（extrinsic_valid=false）",
    }]

    html = page(
        [bag],
        {"robot": "x1pro_mcap", "inputs": str(tmp_path), "finished": "2026-12-24 14:30",
         "seconds": 1.0, "jobs": 1, "profile": "x1pro_mcap.yaml"},
        algorithm_ids=["Structure_Check"],
        title="质检报告",
    )
    assert "标定无效" in html
    assert "/calibration_params" in html
    assert "内参未标定（intrinsics_valid=false）、外参未标定（extrinsic_valid=false）" in html


def test_calibration_payload_exposed_in_episode_metadata_for_downstream_algorithms(tmp_path):
    """解析后的标定参数本体（含嵌套相机内参/外参矩阵）挂在 episode.metadata['calibration']，可供其他算法读取且可 JSON 序列化。"""
    from mcap.writer import Writer
    from rosbags.typesys import Stores, get_types_from_msg, get_typestore

    store = get_typestore(Stores.EMPTY)
    joint_schema = (
        "std_msgs/Header header\n"
        "string[] name\n"
        "float64[] position\n"
        "float64[] velocity\n"
        "float64[] effort\n"
        "================================================================================\n"
        "MSG: std_msgs/Header\n"
        "builtin_interfaces/Time stamp\n"
        "string frame_id\n"
        "================================================================================\n"
        "MSG: builtin_interfaces/Time\n"
        "int32 sec\n"
        "uint32 nanosec\n"
    )
    cal_schema = (
        "bool intrinsics_valid\n"
        "bool extrinsic_valid\n"
        "uint32 width\n"
        "float64[4] k\n"
        "float64[] left_to_head\n"
    )
    store.register(get_types_from_msg(joint_schema, "sensor_msgs/msg/JointState"))
    store.register(get_types_from_msg(cal_schema, "protocol/msg/RichCalibration"))
    JointState = store.types["sensor_msgs/msg/JointState"]
    Header = store.types["std_msgs/msg/Header"]
    Time = store.types["builtin_interfaces/msg/Time"]
    RichCal = store.types["protocol/msg/RichCalibration"]

    mcap_path = tmp_path / "rich_cal.mcap"
    with open(mcap_path, "wb") as f:
        writer = Writer(f)
        writer.start(profile="ros2", library="test")
        j_sid = writer.register_schema("sensor_msgs/msg/JointState", "ros2msg", joint_schema.encode())
        j_cid = writer.register_channel("/left_arm/joint_states", "cdr", j_sid)
        c_sid = writer.register_schema("protocol/msg/RichCalibration", "ros2msg", cal_schema.encode())
        c_cid = writer.register_channel("/calibration_params", "cdr", c_sid)
        base_ns = int(1_700_000_000 * 1e9)
        for i in range(40):
            t_ns = base_ns + i * 100_000_000
            msg = JointState(
                header=Header(stamp=Time(sec=t_ns // 10**9, nanosec=t_ns % 10**9), frame_id=""),
                name=["j1"],
                position=np.array([0.0], dtype=np.float64),
                velocity=np.array([0.0], dtype=np.float64),
                effort=np.array([0.0], dtype=np.float64),
            )
            writer.add_message(j_cid, t_ns, bytes(store.serialize_cdr(msg, "sensor_msgs/msg/JointState")), t_ns)
        cal_msg = RichCal(
            intrinsics_valid=True,
            extrinsic_valid=True,
            width=1600,
            k=np.array([696.5, 0.0, 800.0, 1.0], dtype=np.float64),
            left_to_head=np.array([1.0, 0.0, 0.0, 0.25], dtype=np.float64),
        )
        writer.add_message(c_cid, base_ns, bytes(store.serialize_cdr(cal_msg, "protocol/msg/RichCalibration")), base_ns)
        writer.finish()

    # 配置 calibration_check 时：episode.metadata['calibration'] 暴露完整参数，且可 JSON 序列化
    profile, _, _ = compile_card(_minimal_robot_card(with_calibration=True), tmp_path)
    with open_dataset(mcap_path, profile=profile) as ds:
        ep = next(ds.iter_episodes())
        with ep.opened():
            cal = ep.metadata.get("calibration")
            assert cal is not None
            assert cal["source"] == "/calibration_params"
            assert cal["valid"] is True
            assert cal["message_count"] == 1
            assert cal["params"]["width"] == 1600
            assert cal["params"]["k"] == [696.5, 0.0, 800.0, 1.0]
            assert cal["params"]["left_to_head"] == [1.0, 0.0, 0.0, 0.25]
            # 确认纯基础类型可安全 JSON 序列化，且不包含私有 __msgtype__ 字段
            encoded = json.dumps(cal, ensure_ascii=False)
            assert "__msgtype__" not in encoded
            # calibration_check 保持轻量，不冗余塞入大参数矩阵
            assert "params" not in ep.metadata["calibration_check"]

    # 未配置 calibration_check 时：两者均不写入 metadata
    profile_plain, _, _ = compile_card(_minimal_robot_card(with_calibration=False), tmp_path)
    with open_dataset(mcap_path, profile=profile_plain) as ds:
        ep = next(ds.iter_episodes())
        with ep.opened():
            assert "calibration" not in ep.metadata
            assert "calibration_check" not in ep.metadata

