"""Native signal cache keyed by source bytes, mapping algorithm and reference stream."""
from types import SimpleNamespace
from uuid import uuid4
import numpy as np
from .bag import decode,SIDES
from .clock import build_clock,parameters
from .features import runs,stillness
from ..common import read,save,sha,dump,require
from hashlib import file_digest


def checksum(path):
    with path.open('rb') as f:
        return file_digest(f,'sha256').hexdigest()


def extract(unit,front,cache,shared=None):
    bindings = unit["bindings"]
    key=sha(dump([unit["hash"]["bag"],unit["hash"]["head_front.video"],parameters(bindings["head_front"]),bindings,
                  front["reference_duration_s"],"physical-v1"]).encode())
    folder=cache/"signals"/key
    meta=folder/"mapping.json"
    arr=folder/"samples.npz"
    proof=folder/"mapping.sha256"
    arrays=None
    if not (meta.is_file() and arr.is_file() and proof.is_file() and proof.read_text()==checksum(meta)
            and read(meta).get("digest")==checksum(arr)):
        raw=shared.get("raw") if shared is not None else None
        if raw is None:
            raw=decode(unit["bag"],bindings)
            if shared is not None:
                shared["raw"]=raw
        ep=SimpleNamespace(context=front,reference=unit["videos"]["head_front"])
        clock=build_clock(ep,raw,shared)
        if shared is not None and "summary" in shared:
            summary,spans=shared["summary"]
        else:
            spans={}
            summary={}
            for topic,s in raw.streams.items():
                limit,spans[topic]=runs(s.native)
                summary[topic]=dict(limit=limit,count=s.count,time_basis=s.spec["time_basis"])
            if shared is not None:
                shared["summary"]=summary,spans
        arrays={}
        for arm in SIDES:
            for role,topic in bindings[arm].items():
                if role=="joints" or topic not in raw.streams:
                    continue
                s=raw.streams[topic]
                arrays[arm+role+"_ns"]=s.native
                arrays[arm+role+"_v"]=np.ascontiguousarray(s.values[:,:3 if role=="pose" else 1])
        folder.mkdir(parents=True,exist_ok=True)
        tmp=arr.with_suffix("."+uuid4().hex+".npz")
        np.savez(tmp,**arrays)
        tmp.replace(arr)
        save(meta,dict(clock=clock.report,stillness=stillness(raw.streams,spans,clock,bindings),topics=summary,
                       digest=checksum(arr),source=key))
        proof.write_text(checksum(meta))
    doc=read(meta)
    require(doc["source"]==key,"物理缓存不匹配")
    signals={}
    if arrays is None:
        with np.load(arr,allow_pickle=False) as data:
            arrays=dict(data)
    for arm in SIDES:
        for role,topic in bindings[arm].items():
            if role!="joints" and topic in doc["topics"]:
                signals[arm,role]=arrays[arm+role+"_ns"],arrays[arm+role+"_v"],doc["topics"][topic]["limit"]
    return doc,signals
