"""Narrow ROS 2 CDR reader for the S07 recordings."""
from dataclasses import dataclass
from struct import unpack_from

import numpy as np
from mcap.reader import make_reader

from ..common import require

SIDES = ("left", "right")


def primary(bindings):
    return {topic: role for side in SIDES for role, topic in bindings[side].items()}


FIELDS = {
    "command": ["data[0]"],
    "gripper": ["position[0]", "velocity[0]", "effort[0]"],
    "joints": [f"position[{i}]" for i in range(6)],
    "pose": ["pose.position." + k for k in "xyz"] + ["pose.orientation." + k for k in "xyzw"],
}


@dataclass
class Stream:
    key: str
    topic: str
    spec: dict
    log: np.ndarray
    header: np.ndarray | None
    values: np.ndarray | None
    count: int = 0

    @property
    def native(self):
        return self.log if self.spec["time_basis"] == "log_time" else self.header

    def arrays(self):
        yield self.key + "_log_ns", self.log
        if self.header is not None:
            suffix = "timestamp_ns" if self.spec["time_basis"] == "timestamp" else "header_ns"
            yield self.key + "_" + suffix, self.header
        if self.values is not None:
            yield self.key + "_values", self.values


@dataclass
class Recording:
    streams: dict[str, Stream]
    packets: list[bytes]
    message_count: int
    head: str


def _string(buf, i):
    n, = unpack_from("<I", buf, i)
    end = i + 4 + n
    require(n > 0 and end <= len(buf) and buf[end - 1] == 0, "invalid CDR string")
    return buf[i+4:end-1].decode("utf8"), end


def _align(i, size):
    # CDR alignment starts after the four-byte encapsulation.
    return i + (4 - i) % size


def _layout(blob, spec):
    """Check the invariant prefix, then reuse its offsets for this recording."""
    kind = spec["type"].split("/")[-1]
    if kind == "Float64MultiArray":
        dim, offset, length = unpack_from("<III", blob, 4)
        require((dim, offset, length) == (0, 0, spec["shape_or_codec"][0]), "unexpected command layout")
        require(len(blob) == 20 + length * 8, "command size")
        return 4, blob[4:20], 20
    frame, i = _string(blob, 12)
    require(frame == spec["frame_id"], "frame_id mismatch")
    if kind == "CompressedVideo":
        start = _align(i, 4)
    elif kind == "JointState":
        i = _align(i, 4)
        n, = unpack_from("<I", blob, i)
        i += 4
        names = []
        for _ in range(n):
            name, i = _string(blob, _align(i, 4))
            names.append(name)
        require(names == spec["names"], "joint name/order mismatch")
        i = _align(i, 4)
        require(unpack_from("<I", blob, i)[0] == n, "joint position shape")
        start = _align(i+4, 8)
        require(len(blob) == start + 24*n + 16, "JointState shape")
    else:
        require(kind in ("PoseStamped", "WrenchStamped"), "unexpected ROS schema")
        start = _align(i, 8)
        require(len(blob) == start + spec["shape_or_codec"][0] * 8, "pose/wrench shape")
    return 12, blob[12:start], start


def inspect(path, bindings):
    roles = primary(bindings)
    head = bindings["head_front"]
    with path.open("rb") as f:
        s=make_reader(f).get_summary()
        require(s and s.statistics,"MCAP 缺索引")
        topics={}
        for i,ch in s.channels.items():
            if ch.topic not in roles and ch.topic!=head:
                continue
            require(ch.topic not in topics,"重复通道 "+ch.topic)
            spec=s.schemas[ch.schema_id]
            role=roles.get(ch.topic)
            typ={None:"CompressedVideo","gripper":"JointState","joints":"JointState",
                 "command":"Float64MultiArray","pose":"PoseStamped"}[role]
            require(spec.name.split("/")[-1]==typ and ch.message_encoding=="cdr" and
                    spec.encoding=="ros2msg","不支持通道格式 "+ch.topic)
            count=s.statistics.channel_message_counts.get(i,0)
            if role=="gripper" and count<2:
                continue
            require(count>=2,"通道采样不足 "+ch.topic)
            topics[ch.topic]=dict(type=spec.name,count=count,role=role)
        missing=({head}|{t for t,k in roles.items() if k!="gripper"})-topics.keys()
        require(not missing,"缺少通道 "+str(sorted(missing)))
        return topics,s.statistics.message_count


def spec_for(topic,meta,payload):
    role=meta["role"]
    spec=dict(meta,shape_or_codec=[7 if role=="pose" else 1],names=[],frame_id="",
              time_basis="log_time" if role=="command" else "timestamp" if role is None else "header.stamp")
    if role!="command":
        spec["frame_id"],i=_string(payload,12)
        if role in ("gripper","joints"):
            i=_align(i,4)
            count,=unpack_from("<I",payload,i)
            require(count==(1 if role=="gripper" else 6),"关节维数不匹配")
            i+=4
            for _ in range(count):
                name,i=_string(payload,_align(i,4))
                spec["names"].append(name)
    return spec


def decode(path, bindings):
    selected,total=inspect(path, bindings)
    streams,layouts,packets={},{},[]
    with path.open("rb") as f:
        reader=make_reader(f,validate_crcs=True)
        for _,ch,msg in reader.iter_messages(topics=selected,log_time_order=False):
            topic=ch.topic
            payload=msg.data
            role=selected[topic]["role"]
            if topic not in streams:
                spec=spec_for(topic,selected[topic],payload)
                n=spec["count"]
                header=None if role=="command" else np.empty(n,dtype=np.int64)
                values=np.empty((n,len(FIELDS[role]))) if role else None
                streams[topic]=Stream("s"+str(len(streams)),topic,spec,np.empty(n,dtype=np.int64),header,values)
                layouts[topic]=_layout(payload,spec)
            s=streams[topic]
            j=s.count
            start,fixed,i=layouts[topic]
            require(j<len(s.log) and payload[:2]==b"\x00\x01" and payload[start:i]==fixed,"CDR 布局发生变化 "+topic)
            s.log[j]=msg.log_time
            if s.header is not None:
                sec,ns=unpack_from("<iI",payload,4)
                require(ns<1_000_000_000 and sec>=0,"无效时间戳")
                s.header[j]=sec*1_000_000_000+ns
            if role is None:
                n,=unpack_from("<I",payload,i)
                codec,_=_string(payload,_align(i+4+n,4))
                require(codec=="h264" and n>0,"头部视频格式需要 H.264")
                packets.append(payload[i+4:i+4+n])
            elif role=="gripper":
                require(len(payload)==i+40 and unpack_from("<I",payload,i+8)[0]==1
                        and unpack_from("<I",payload,i+24)[0]==1,"夹爪数据形状不匹配")
                s.values[j]=unpack_from("<d8xd8xd",payload,i)
            else:
                s.values[j]=unpack_from({"command":"<d","joints":"<6d","pose":"<7d"}[role],payload,i)
            s.count+=1
    require(streams.keys()==selected.keys(),"MCAP 索引与实测通道不符")
    for s in streams.values():
        if s.header is not None and not s.header.any() and s.topic!=bindings["head_front"]:
            s.spec["time_basis"]="log_time"
        require(s.count==len(s.log) and np.all(np.diff(s.native)>0),"采样数或时序异常 "+s.topic)
        require(s.values is None or np.isfinite(s.values).all(),"物理数据含非有限数")
    return Recording(streams,packets,total,bindings["head_front"])
