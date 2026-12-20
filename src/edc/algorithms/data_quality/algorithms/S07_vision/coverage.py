"""Select PTS, protect before/during/after states, audit every candidate."""
from bisect import bisect_left,bisect_right
from collections import defaultdict
from time import perf_counter
import numpy as np

from .common import save,took
from .common import CAMERAS
from .observation import OPTIONS,WRIST
from .preopen import TURN_SPACING, wrist_chains
from .focus import reversals
from .media import decode,clip,contact


def targets(plan):
    lo,hi=plan["context"]
    groups=plan["groups"]
    contacts=[g for g in groups if g["kind"]=="contact"]
    budget=OPTIONS["complex_budget" if len(contacts)>3 else "normal_budget"]
    out=defaultdict(list)
    # Distinct transitions always keep a view on either side. Share a frame only in a common state.
    for arm,cam in WRIST.items():
        last=None
        for g in [x for x in contacts if x["arm"]==arm]:
            a,b=g["span"]
            before=a-(.36 if g["brief"] else .27)
            after=b+(.43 if g["brief"] else .22)
            if last and .04<a-last["span"][1]<1.55:
                before=out[cam][-1][0]=(a+last["span"][1])/2
            out[cam].extend([[before,g["id"]+"-before"],[g["peak"],g["id"]+"-peak"]])
            if g["brief"] and g["strength"]>=.2:
                out[cam].append([min(b+.06,g["peak"]+.115),g["id"]+"-detail"])
            out[cam].append([after,g["id"]+"-after"])
            last=g
    # Move a uniform overview slot to a nearby direction change rather than using two slots.
    motion=[g["peak"] for g in groups if g["kind"]=="motion"]
    available=budget-sum(len({round(r[0],5) for r in x}) for x in out.values())
    n=max(6,int(np.ceil((hi-lo)/3))+1,min(available,int(hi-lo)+2))
    head=np.linspace(lo,hi,n).tolist()
    for t in motion:
        idx=min(range(len(head)),key=lambda i:abs(head[i]-t))
        if idx not in (0,len(head)-1) and abs(head[idx]-t)<.85:
            head[idx]=t
        elif abs(head[idx]-t)>1.15:
            head.append(t)
        elif abs(head[idx]-t)>.85 and idx not in (0,len(head)-1):
            head[idx]=t
    for sec in sorted(head):
        out["head_front"].append([sec,"overview"])
    return out,budget


def components(plans):
    """Disjoint decode jobs. Overlapping operations share a single decoded buffer per view."""
    batches=[]
    for wid,p in sorted(plans.items(),key=lambda x:x[1]["context"][0]):
        lo,hi=p["context"]
        if batches and lo<=batches[-1][1]:
            batches[-1][1]=max(batches[-1][1],hi)
            batches[-1][2].append(wid)
        else:
            batches.append([lo,hi,[wid]])
    return batches


def nearest(ts,sec):
    j=bisect_left(ts,sec)
    return min((max(0,j-1),min(len(ts)-1,j)),key=lambda k:abs(ts[k]-sec))


def sample(cam,targets,frames,ts,meta,cache):
    positions=defaultdict(list)
    for sec,role in targets:
        positions[nearest(ts,sec)].append(role)
    selected=[]
    for i,roles in sorted(positions.items()):
        f=frames[i]
        key=(cam,f.pts)
        if key not in cache:
            edge=OPTIONS["head_edge" if cam=="head_front" else "wrist_edge"]
            ratio=min(1,edge/max(f.width,f.height))
            cache[key]=f.reformat(width=round(f.width*ratio),height=round(f.height*ratio),format="rgb24").to_image()
        im=cache[key]
        r=dict(camera=cam,pts=f.pts,origin_pts=meta["start_pts"],time_base=meta["time_base"],
               time_s=round(ts[i],6),reasons=roles,width=im.width,height=im.height,
               clock="head_pts" if cam=="head_front" else "own_pts_assumed_zero")
        selected.append((r,im))
    return selected


def exchange(plan, cam, rows, ts):
    """Return at most one same-wrist substitution. Never remove a C or pause anchor."""
    arm = next((arm for arm,c in WRIST.items() if c == cam), None)
    if not arm or len(ts)==0 or not any("~" in s for r in rows for s in r.get("reasons", ())):
        return
    chains = list(wrist_chains(plan,rows,arm))
    if not chains:
        return
    # Change only a redundant optional midpoint. Protect current cue references,
    # other chains and the existing interval and pause lookup tolerances.
    numbered = [dict(r,id=i) for i,r in enumerate(rows)]
    protected = {i for c in coverage(plan,numbered) for k in ("before","during","after") for i in c[k]}
    paired = {k+"~"+j:(k,j,t) for side,k,j,t in reversals(plan) if side == arm}
    groups = {g["id"]:g for g in plan["groups"]}
    donors = []
    checks = [(t,.6) for _,_,t in paired.values()]
    checks += [(sum(s["span"])/2,.7) for s in plan.get("still",{}).values()
               if s["arm"] == arm and s["duration"] > 3]
    for i,r in enumerate(rows):
        roles = r.get("reasons", ())
        if i in protected or len(roles)!=1 or roles[0] not in paired or i in (0,len(rows)-1):
            continue
        if any(r in seq for *_,seq in chains):
            continue
        k,j,_ = paired[roles[0]]
        x,y = groups[k]["span"][1],groups[j]["span"][0]
        left,right = rows[i-1]["time_s"],rows[i+1]["time_s"]
        if left < x or right > y or right-left > TURN_SPACING or any(a<right and b>left for a,b in plan["gaps"]):
            continue
        others = [v["time_s"] for n,v in enumerate(rows) if n != i]
        if any(abs(r["time_s"]-t)<=tol and min(abs(u-t) for u in others)>tol for t,tol in checks):
            continue
        donors.append((right-left,i))
    if not donors:
        return
    # A distant PTS, duplicate frame or skipped turn must not cost an existing view.
    options = []
    for opening,_,lo,hi,turns,_ in chains:
        for t in turns:
            at = ts[nearest(ts,t)]
            gain = min(at-lo,hi-at)
            if gain > .35 and abs(at-t) <= .35:
                options.append((gain,hi-lo,-at,opening))
    if options:
        _,_,negative,opening = max(options)
        return min(donors)[1],-negative,opening+"-preopen"


def sample_window(plan,cam,targets,frames,ts,meta,cache):
    selected=sample(cam,targets,frames,ts,meta,cache)
    swap=exchange(plan,cam,[r for r,_ in selected],ts)
    if swap:
        i,sec,role=swap
        selected[i],=sample(cam,[(sec,role)],frames,ts,meta,cache)
        selected.sort(key=lambda x:x[0]["time_s"])
    return selected


def coverage(plan,rows):
    reports=[]
    for g in plan["groups"]:
        a,b=g["span"]
        cam=WRIST[g["arm"]] if g["kind"]=="contact" else "head_front"
        pics=[r for r in rows if r["camera"]==cam]
        before=[r for r in pics if r["time_s"]<a]
        during=[r for r in pics if a<=r["time_s"]<=b]
        after=[r for r in pics if r["time_s"]>b]
        notes=[]
        if before and a-before[-1]["time_s"]>3.6:
            before=[]
        if after and after[0]["time_s"]-b>3.6:
            after=[]
        for stage,vals in [("变化前",before),("变化中",during),("变化后",after)]:
            if not vals:
                notes.append(stage+("超出观察边界" if a==plan["context"][0] or b==plan["context"][1]
                                    else "未直接采到，主视角稀疏覆盖" if cam=="head_front" else "无对应时间帧"))
        def ids(values):
            return [v["id"] for v in values]
        reports.append(dict(id=g["id"],span=g["span"],peak=g["peak"],camera=cam,
                            before=ids(before[-1:]),during=ids(during),after=ids(after[:1]),
                            selected=ids([r for r in pics if any(s.startswith(g["id"]+"-") for s in r["reasons"])]),
                            missing=notes))
    return reports



def schedule(plan):
    picks,budget=targets(plan)
    # Add detail views at motion reversals where no gripper transition supplied a local view.
    for g in plan["groups"]:
        if g["kind"]!="motion" or g["arm"] not in WRIST:
            continue
        cam=WRIST[g["arm"]]
        t=g["peak"]
        if min((abs(t-a) for a,_ in picks[cam]),default=100)>TURN_SPACING:
            picks[cam].append([t,g["id"]+"-turn"])
    for a,b in plan["gaps"]:
        if b-a>=1.5:
            for t in (a-.1,b+.1):
                if plan["context"][0]<=t<=plan["context"][1] and min(abs(t-x) for x,_ in picks["head_front"])>.38:
                    picks["head_front"].append([t,"gap-edge"])
    from .focus import focus_picks
    focus_picks(plan,picks)
    return picks,budget
