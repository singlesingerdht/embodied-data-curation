"""Plan observation from frozen times and cached native signals. No object or outcome priors."""
from collections import defaultdict
from functools import lru_cache
import numpy as np

from .common import ROOT, read
from .physical import changes, runs, turns
from .focus import extend_still

OPTIONS = read(ROOT / "config/prod/observation.json")
WRIST = {"left":"camera1", "right":"camera3"}


def intersect(a,b):
    return max(0, min(a[1],b[1])-max(a[0],b[0]))


def group_changes(rows, gaps, join):
    """Coalesce channels, never infer a contact outcome or fuse across a clock hole."""
    groups=[]
    for row in sorted(rows,key=lambda x:x["span"][0]):
        a,b=row["span"]
        match=None
        for g in reversed(groups):
            if row["arm"]!=g["arm"] or a>g["span"][1]+join:
                continue
            if any(intersect([g["span"][0],b],gap)>0 for gap in gaps):
                continue
            if any(m["kind"]==row["kind"] and
                   (m["run"]!=row["run"] or m["delta"]*row["delta"]<0) for m in g["members"]):
                continue
            if g["members"][-1]["delta"]*row["delta"]<0 and a>=g["span"][1]:
                continue
            match=g
            break
        if match is None:
            match=dict(arm=row["arm"],span=[a,b],members=[],motion=[])
            groups.append(match)
        match["span"][1]=max(match["span"][1],b)
        match["members"].append(row)
    for g in groups:
        main=max(g["members"],key=lambda x:(x["kind"]=="gripper",x["strength"]))
        g.update(kind="contact",peak=main["peak"],strength=main["strength"],
                 brief=main["span"][1]-main["span"][0]<.36)
    return groups


def channel_events(parts, arm, kind, native_range=0.0):
    if not parts:
        return [],{}
    vals=np.concatenate([v[:,0] for t,v in parts])
    steps=np.concatenate([np.diff(v[:,0]) for t,v in parts])
    noise=float(np.median(abs(steps-np.median(steps))))*1.4826
    extent=float(np.ptp(vals))
    scale=max(float(np.quantile(vals,.99)-np.quantile(vals,.01)),extent*.35)
    if scale<=max(1,abs(vals).max())*np.finfo(float).eps:
        return [],dict(constant=True)
    stats=dict(scale=scale,noise=noise)
    if native_range:
        stats["channel_floor"]=native_range*.01
    rows=[]
    for n,(t,v) in enumerate(parts):
        threshold=max(.035*scale,6*noise,.055*float(np.ptp(v)),.01*native_range)
        for a,b,delta,peak in changes(t,v,threshold):
            rows.append(dict(kind=kind,arm=arm,span=[float(a),float(b)],peak=float(peak),
                             run=n,delta=float(delta),strength=float(abs(delta)/scale),threshold=threshold))
    return rows,stats


def gripper_fact(group,parts,stats,polarity,gaps):
    """Describe signed bursts or measured quiet in this group only, never grasp success."""
    arm=group["arm"]
    a,b=group["span"]
    def direction(kind,delta):
        sign=polarity.get(arm,{}).get(kind,0)
        if not sign or not delta:
            return "unknown"
        return "opening" if delta*sign>0 else "closing"
    members=group["members"]
    commands=[m for m in members if m["kind"]=="command"]
    feedback=[m for m in members if m["kind"]=="gripper"]
    cmd=direction("command",sum(m["delta"] for m in commands)) if commands else None
    result=dict(command=cmd,actual="unknown",feedback="missing")
    if any(intersect([a,b],g) for g in gaps):
        return dict(result,feedback="gap")
    if feedback:
        actual=direction("gripper",sum(m["delta"] for m in feedback))
        result.update(actual=actual,feedback="changed")
        if commands:
            # These are neighbouring peaks, not an estimate of command causality.
            result["peak_offset_s"]=round(min(m["peak"] for m in feedback)-min(m["peak"] for m in commands),6)
            if cmd!="unknown" and actual!="unknown":
                result["agreement"]=cmd==actual
        return result
    # No feedback burst is not itself evidence of a stable position. Require
    # samples bracketing both endpoints on a single continuous native run.
    for t,v in parts:
        if t[0]<=a<b<=t[-1]:
            x=v[max(0,t.searchsorted(a,side="right")-1):t.searchsorted(b)+1,0]
            floor=max(.035*stats.get("scale",0),6*stats.get("noise",0),stats.get("channel_floor",0))
            if np.ptp(x)==0 or np.ptp(x)<floor:
                return dict(result,actual="stable",feedback="stable")
            return dict(result,feedback="ambiguous")
    if parts:
        result["feedback"]="gap"
    return result


class Observation:
    """One cache per source episode, shared by overlapping windows."""
    def __init__(self,source,channel_floor=False,polarity=None):
        self.polarity=polarity or {}
        self.front,self.phys,self.signals,self.windows=source
        self.duration=self.front["reference_duration_s"]
        self.ranges={k:float(np.ptp(v[:,0])) for k,(_,v,_) in self.signals.items()
                     if channel_floor and k[1]!="pose"}
        self.segments=self.phys["clock"]["segments"]
        self.gaps=self.phys["clock"]["reference_gaps_s"]
        self.actions={f"A{i+1}":[s["start_s"],s["end_s"],s["caption"]] for i,s in enumerate(
            self.front["views"]["head_front"]["annotation"]["segments"])}

        blocks=[]
        for i,r in enumerate(self.segments):
            if i and (r[0],r[2])==(self.segments[i-1][1],self.segments[i-1][3]):
                blocks[-1][1]=i+1
            else:
                blocks.append([i,i+1])
        self.blocks=blocks
        self.section=lru_cache(maxsize=128)(self.section)

    def section(self,key,first,last):
        return list(runs(self.signals[key], self.segments[first:last], -np.inf,np.inf))

    def parts(self,key,lo,hi):
        # Each contiguous clock block is converted once, then only local slices are measured.
        for i,j in self.blocks:
            if self.segments[i][2]>hi or self.segments[j-1][3]<lo:
                continue
            for t,v in self.section(key,i,j):
                a,b=np.searchsorted(t,[lo,hi])
                if b-a>=2:
                    yield t[a:b],v[a:b]

    def locate(self,lo,hi):
        readings,markers,calibration,travel=[],[],{},defaultdict(float)
        feedback={}
        for (arm,kind) in self.signals:
            data=list(self.parts((arm,kind),lo,hi))
            if kind!="pose":
                events,stats=channel_events(data,arm,kind,self.ranges.get((arm,kind),0.))
                if kind=="gripper":
                    feedback[arm]=data
                readings.extend(events)
                calibration[arm+"."+kind]=stats
                continue
            for t,v in data:
                for sec,label in turns(t,v):
                    markers.append([float(sec),arm,label])
                bins=np.arange(t[0],t[-1],.32)
                idx=np.unique(np.r_[t.searchsorted(bins),len(t)-1])
                for i,j in zip(idx,idx[1:]):
                    dist=float(np.linalg.norm(v[j]-v[i]))
                    travel[arm]+=dist
                    if dist>0:
                        markers.append([float(t[j]),arm,"位移",dist])
        groups=group_changes(readings,self.gaps,OPTIONS["join_s"])
        still=[]
        for arm,record in self.phys["stillness"]["candidates"].items():
            for x in record["intervals"]:
                span=x["reference_s"]
                if not span or not intersect(span,[lo,hi]) or any(intersect(span,g) for g in self.gaps):
                    continue
                duration=(int(x["native_ns"][1])-int(x["native_ns"][0]))/1e9
                item=dict(arm=arm,span=span,duration=duration)
                # Preserve clock slope changes inside a pause, in offsets so that
                # episode alignment shifts only the existing reference span.
                if duration>3:
                    origin,stop=map(int,x["native_ns"])
                    item["clock_knots_ns"]=[[round(b*1e9)-round(span[0]*1e9),int(end)-origin]
                            for _,end,_,b,*_ in self.segments if origin<int(end)<stop]
                still.append(item)
                if duration>=.6 and (arm=="both" or any(g["arm"]==arm for g in groups)):
                    markers.append([span[1],arm,"静止结束"])
        return groups,markers,calibration,still,dict(travel),feedback

    def plan(self,wid):
        w=self.windows[wid]
        h=[w["start_s"],w["end_s"]]
        lower=max(0,h[0]-OPTIONS["look_back_s"])
        upper=min(self.duration,h[1]+OPTIONS["look_ahead_s"])
        hits={k:v for k,v in self.actions.items() if intersect(h,v)>0}
        focus=[k for k,v in hits.items() if intersect(h,v)>=.15*min(h[1]-h[0],v[1]-v[0])] or list(hits)
        anchors=[hits[k] for k in focus] or [h]
        first=min(v[0] for v in anchors)
        last=max(v[1] for v in anchors)
        groups,markers,calibration,still,travel,feedback=self.locate(lower,upper)
        lo=max(lower,min(h[0]-1,first-.45))
        hi=min(upper,max(h[1]+1,last+OPTIONS["result_s"]))
        # Follow a connected movement chain past the indicative annotation boundary.
        for t in sorted([x["span"][0] for x in groups]+[m[0] for m in markers if m[2]=="折返"],reverse=True):
            if lo-1.25<=t<lo:
                lo=max(lower,t-.5)
        displacements=[m[3] for m in markers if m[2]=="位移"]
        floor=np.quantile(displacements,.80) if displacements else 0
        for t in sorted([x["span"][1] for x in groups]+
                        [m[0] for m in markers if m[2]=="位移" and m[3]>floor]):
            if hi-.8<=t<=hi+1:
                hi=min(upper,t+1.25)
        if 0<=self.duration-hi<(2 if self.ranges else .8) and self.duration<=upper:
            hi=self.duration
        lo,hi=extend_still(lo,hi,lower,upper,still,self.gaps)
        bounds=[lo,hi]
        groups=[g for g in groups if intersect(bounds,g["span"])]
        motion=[m for m in markers if lo<m[0]<hi and m[2]!="位移"]
        for t,arm,label in motion:
            near=[g for g in groups if g["arm"]==arm and g["span"][0]-.9<=t<=g["span"][1]+.9]
            if near:
                min(near,key=lambda g:abs(t-g["peak"]))["motion"].append([t,label])
            else:
                groups.append(dict(arm=arm,span=[max(lo,t-.2),min(hi,t+.2)],members=[],
                                   kind="motion",motion=[[t,label]],peak=t,brief=False,strength=0.))
        for g in groups:
            g["span"]=[max(lo,g["span"][0]),min(hi,g["span"][1])]
            g["peak"]=min(hi,max(lo,g["peak"]))
        groups.sort(key=lambda x:x["peak"])
        for i,g in enumerate(groups,1):
            g["id"]=f"C{i}"
            arm=g["arm"]
            if arm in WRIST:
                g["grip"]=gripper_fact(g,feedback.get(arm,[]),calibration.get(arm+".gripper",{}),
                                        self.polarity,self.gaps)
        idx=[i for i,k in enumerate(self.actions) if k in hits]
        actions=dict(list(self.actions.items())[max(0,min(idx)-1):max(idx)+2]) if idx else {}
        return dict(H=h,context=bounds,focus=focus,actions=actions,groups=groups,
                    gaps=[[max(a,lo),min(b,hi)] for a,b in self.gaps if a<hi and b>lo],
                    still={f"S{i+1}":s for i,s in enumerate(still) if intersect(s["span"],bounds)},
                    gripper_polarity=self.polarity,calibration=calibration,travel_search=travel,search=[lower,upper],
                    alignment=self.front["alignment"],duration=self.duration)
