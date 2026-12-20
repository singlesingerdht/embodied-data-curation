"""Prepare local evidence, then convert segment-relative seconds into episode time."""
from pathlib import Path
from time import perf_counter
import shutil
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import tempfile

from .common import CAMERAS, dump, read, save, sha, took, require
from .front_end import load_front
from .sensors.extract import extract, checksum
from .observation import Observation, intersect
from .coverage import schedule, sample_window, coverage
from .media import slices, clip, save_images, contact
from .joint import bridge, cue_table, request


def revision():
    package=Path(__file__).parent
    paths=sorted([*package.rglob("*.py"),*(package/"config").rglob("*.json")],key=lambda p:p.as_posix())
    return sha(dump([checksum(p) for p in paths]).encode())


def align(plan, rows, unit):
    """Do not use part-local action ids or integer PTS as episode-level identifiers."""
    dt=unit["offset"]
    plan["unit"]=unit["name"]
    plan["offset_s"]=dt
    if unit["name"]!=unit["episode"] or dt:
        plan["action_scope"]=unit["name"]
        for row in rows:
            row["global_pts"]=round((row["time_s"]+dt)*1e6)
    if not dt:
        return
    def shift(span):
        return [round(s+dt,9) for s in span]
    for key in ("context","H","search"):
        plan[key]=shift(plan[key])
    for key in ("gaps","dense_times"):
        plan[key]=[shift(span) for span in plan[key]]
    for v in plan["actions"].values():
        v[:2]=shift(v[:2])
    for v in plan["still"].values():
        v["span"]=shift(v["span"])
    for g in plan["groups"]:
        for item in [g,*g["members"]]:
            item["span"]=shift(item["span"])
            item["peak"]+=dt
        for m in g["motion"]:
            m[0]+=dt
    for meta in plan["clips"].values():
        meta["first_s"]+=dt
        meta["last_s"]+=dt
    if "bridge" in plan:
        for k in ("interval","original_context","replaced"):
            plan["bridge"][k]=shift(plan["bridge"][k])
    for row in rows:
        row["time_s"]=round(row["time_s"]+dt,6)


def decode_groups(plans):
    # Preserve V1 H order for bridge decisions. Bound only buffer sharing, never a context.
    group=[]
    for name,plan in plans.items():
        a,b=plan["context"]
        if group and (a>hi or b<lo or max(hi,b)-min(lo,a)>45):
            yield group
            group=[]
        lo,hi=(min(lo,a),max(hi,b)) if group else (a,b)
        group.append(name)
    if group:
        yield group


def encode_group(jobs):
    # clip temporarily rebases PTS. A shared camera buffer belongs to one encoder
    # only, after every sample from it has been taken.
    durations={}
    for path,frames,meta in jobs:
        start=perf_counter()
        clip(path,frames,meta)
        durations[path.parent.name]=took(start)
    return durations


def generate(cfg,unit,dest,chooser=schedule,channel_floor=True,*,shared=None):
    front,windows,audit=load_front(unit,dest/"front"/unit["name"])
    if not windows:
        return {}
    doc,signals=extract(unit,front,Path(cfg["cache"]),shared)
    require(doc["clock"]["segments"],"主画面与 MCAP 无有效时钟映射")
    save(dest/"mapping.json",doc)
    obs=Observation((front,doc,signals,windows),channel_floor=channel_floor,polarity=cfg.get("gripper_polarity"))
    plans={}
    for wid in sorted(windows,key=lambda k:windows[k]["start_s"]):
        name=wid if unit["episode"]==unit["name"] else unit["name"]+"__"+wid
        plans[name]=obs.plan(wid)
        plans[name]["clips"]={}
        (dest/name).mkdir()
    obs.section.cache_clear()
    result={}
    previous=None
    pending=None

    def finish():
        if pending is not None:
            for name,duration in pending.result().items():
                result[name]["review_s"]+=duration

    with ThreadPoolExecutor(max_workers=1) as encoder:
        for names in decode_groups(plans):
            start=perf_counter()
            picks,selected,encoded,heads,contacts={},{},{},{},{}
            for name in names:
                picks[name],budget=chooser(plans[name])
                result[name]=dict(video_read_s=0.,extract_s=0.,review_s=0.,budget=budget)
                selected[name]=[]
            contexts=[plans[n]["context"] for n in names]
            for cam in (*CAMERAS[1:],CAMERAS[0]):
                jobs=[]
                cache={}
                t=perf_counter()
                for name,(frames,ts,meta) in zip(names,slices(cam,contexts,unit["videos"]),strict=True):
                    stats=result[name]
                    stats["video_read_s"]+=took(t)
                    t=perf_counter()
                    selected[name].extend(sample_window(plans[name],cam,picks[name][cam],frames,ts,meta,cache))
                    stats["extract_s"]+=took(t)
                    plans[name]["clips"][cam]=meta
                    if cam=="head_front":
                        heads[name]=[frames,meta]
                    else:
                        jobs.append((dest/name/(cam+".mp4"),frames,meta))
                    t=perf_counter()
                del frames
                if jobs:
                    finish()
                    pending=encoder.submit(encode_group,jobs)

            # Keep the previous window segment-relative until its successor is sampled.
            for name in names:
                folder=dest/name
                plan=plans[name]
                stats=result[name]
                rows=save_images(folder,name,selected.pop(name),encoded)
                if previous:
                    rows=bridge(folder,plan,rows,previous,obs,stats,unit["videos"],heads[name])
                previous=folder,plan,rows
                plan["dense_times"]=[[v["start_s"],v["end_s"]] for r in front["views"]["head_front"]["dense_records"]
                    for v in r["segments"] if v.get("score",3)<3 and intersect([v["start_s"],v["end_s"]],plan["context"])]
                plan,rows=deepcopy((plan,rows))
                align(plan,rows,unit)
                save(folder/"observation.json",plan)
                save(folder/"frames.json",rows)
                contacts[name]=rows
                cov=coverage(plan,rows)
                links=cue_table(plan,rows,cov)
                save(folder/"coverage.json",cov)
                save(folder/"cue_index.json",links)
                body=request(folder,plan,rows,links)
                stats.update(request_sha256=sha(body),request_bytes=len(body),images=len(rows),
                             H=plan["H"],context=plan["context"],missing=[c["id"] for c in cov if c["missing"]],
                             cameras={c:sum(r["camera"]==c for r in rows) for c in CAMERAS},
                             prepare_s=took(start))
            finish()
            pending=encoder.submit(encode_group,[(dest/n/"head_front.mp4",*heads[n]) for n in names])
            heads.clear()
            for name in names:
                contact(dest/name,contacts[name])
        finish()
    for name,stats in result.items():
        save(dest/name/"prepared.json",stats)
    return result


def inventory(root):
    return {p.relative_to(root).as_posix():checksum(p) for p in sorted(root.rglob("*"))
            if p.is_file() and p!=root/"index.json"}


def prepare_episode(cfg,units,out):
    start=perf_counter()
    windows={}
    sources=[]
    shared={} if len(units)>1 else None
    release=revision()
    for u in units:
        key=sha(dump([release,u["bindings"],cfg.get("gripper_polarity"),u["episode"],u["name"],u["offset"],u["hash"]]).encode())
        base=Path(cfg["cache"])/"p"
        base.mkdir(exist_ok=True,parents=True)
        folder=base/key[:20]
        index=folder/"index.json"
        hit=index.is_file()
        if hit:
            info=read(index)
            require(info["key"]==key and inventory(folder)==info["files"],"关键帧缓存校验失败")
        else:
            with tempfile.TemporaryDirectory(dir=base) as temp:
                work=Path(temp)/"p"
                result=generate(cfg,u,work,shared=shared)
                info=dict(key=key,files=inventory(work),windows=result)
                save(work/"index.json",info)
                try:
                    work.rename(folder)
                except OSError:
                    if not index.exists():
                        raise
                    info=read(index)
                    require(info["key"]==key and inventory(folder)==info["files"],"并发缓存校验失败")
        for wid,data in info["windows"].items():
            require(wid not in windows,"重复窗口标识")
            shutil.copytree(folder/wid,out/wid,dirs_exist_ok=True)
            windows[wid]=data
        unit_dir=out/"sources"/u["name"]
        unit_dir.mkdir(exist_ok=True,parents=True)
        for path in (folder/"front"/u["name"]).glob("*.json"):
            if not path.name.endswith(".annotation.json"):
                shutil.copyfile(path,unit_dir/path.name)
        if (folder/"mapping.json").exists():
            shutil.copyfile(folder/"mapping.json",unit_dir/"mapping.json")
        sources.append(dict(unit=u["name"],offset_s=u["offset"],key=key,cache_hit=hit,hash=u["hash"]))
    ordered=sorted(windows,key=lambda w:windows[w]["H"][0])
    batch=dict(windows=ordered,details=windows,sources=sources,prepare_s=took(start))
    save(out/"batch.json",batch)
    return batch
