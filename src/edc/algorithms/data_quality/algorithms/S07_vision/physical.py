"""Local measurements. Apply only explicitly calibrated polarity, never infer contact."""
import numpy as np


def runs(signal, segments, lo, hi):
    ns, values, gap_ns = signal
    previous = None
    times, data = [], []
    for start, end, a, b, *_ in segments:
        if a > hi or b < lo:
            continue
        start, end = int(start), int(end)
        contiguous = previous == (start,a)
        if not contiguous and times:
            yield from split(times, data, gap_ns)
            times, data = [], []
        left = ns.searchsorted(start, side="right" if contiguous else "left")
        right = ns.searchsorted(end, side="right")
        t = ns[left:right]
        pts = a+(t-start)*((b-a)/(end-start))
        use = (pts >= lo) & (pts <= hi)
        if use.any():
            times.append((t[use], pts[use]))
            data.append(values[left:right][use])
        previous = end,b
    if times:
        yield from split(times, data, gap_ns)


def split(times, data, gap_ns):
    ns, t = (np.concatenate(x) for x in zip(*times))
    values = np.concatenate(data)
    cuts = [0, *(np.flatnonzero(np.diff(ns) > gap_ns)+1), len(t)]
    for i, j in zip(cuts, cuts[1:]):
        if j-i >= 2:
            yield t[i:j], values[i:j]


def changes(t, v, threshold):
    # One signed change per contiguous same-direction burst. No joining across runs.
    q = np.unique(np.r_[np.searchsorted(t, np.arange(t[0], t[-1], 0.10)), len(t)-1])
    diff = np.diff(v[q, 0])
    active = np.where(abs(diff) > threshold/6, np.sign(diff), 0)
    cuts = [0, *(np.flatnonzero(np.diff(active))+1), len(diff)]
    for i, j in zip(cuts, cuts[1:]):
        delta = diff[i:j].sum()
        if abs(delta) >= threshold:
            peak = i+int(np.argmax(abs(diff[i:j])))
            yield t[q[i]], t[q[j]], delta, (t[q[peak]]+t[q[peak+1]])/2


def turns(t, xyz):
    q = np.unique(np.searchsorted(t, np.arange(t[0], t[-1], .08)))
    highlights = []
    for i in range(4, len(q)-4):
        a, b, c = xyz[q[[i-4, i, i+4]]]
        x, y = b-a, c-b
        nx, ny = np.linalg.norm(x), np.linalg.norm(y)
        if min(nx, ny) < .003:
            continue
        cosine = x.dot(y)/(nx*ny)
        if cosine < .20:
            highlights.append((float(cosine), t[q[i]]))
    kept = []
    for cosine, sec in sorted(highlights):
        if all(abs(sec-k) > .6 for k in kept):
            kept.append(sec)
            yield sec, ("折返" if cosine < -.55 else "转向")


def measure(d, signals, context):
    lo, hi = context
    gaps = [[round(max(a,lo),6), round(min(b,hi),6)] for a,b in d["clock"]["reference_gaps_s"]
            if a < hi and b > lo]
    facts, cues, travel = [], [], {}
    for (side, kind), signal in signals.items():
        arm = "左" if side == "left" else "右"
        dist = 0.
        for t, v in runs(signal, d["clock"]["segments"], lo, hi):
            if kind == "pose":
                q = np.unique(np.r_[np.searchsorted(t, np.arange(t[0], t[-1], .08)), len(t)-1])
                dist += np.linalg.norm(np.diff(v[q], axis=0),axis=1).sum()
                for sec, label in turns(t, v):
                    cues.append((sec, "turn", side, 3.4 if label=="折返" else 2.8))
                    facts.append([arm+"末端"+label, round(float(sec),3)])
            else:
                for a,b,delta,sec in changes(t, v, .055):
                    facts.append([arm+("指令" if kind=="command" else "反馈"),
                                  round(float(a),3),round(float(b),3),round(float(delta),3)])
                    cues.append((float(sec), kind, side, (5 if kind=="gripper" else 4)+min(abs(delta),1)))
        if kind == "pose":
            travel[arm] = round(float(dist),4)
    for side, stream in d["stillness"]["candidates"].items():
        for interval in stream["intervals"]:
            ref = interval["reference_s"]
            if not ref or ref[1]<lo or ref[0]>hi:
                continue
            a, b = ref
            secs = (int(interval["native_ns"][1])-int(interval["native_ns"][0]))/1e9
            arm = {"left":"左","right":"右","both":"双臂"}[side]
            facts.append([arm+"静止", round(a,4),round(b,4),secs])
            cues.extend((s,"still",side,3.1 if side=="both" else 1.8) for s in ref)
    facts.sort(key=lambda x:x[1])
    missing = [s+"."+k for s in ("left","right") for k in ("command","gripper","pose") if (s,k) not in signals]
    return dict(末端累计路程原值=travel, 时钟未覆盖秒=gaps, 缺失通道=missing,
                记录={f"P{i+1}": row for i,row in enumerate(facts)}), cues


def native_overlap(still, span):
    """Map a clipped reference interval back to the continuous native clock, in ns."""
    base,stop=(round(t*1e9) for t in still["span"])
    duration=round(still["duration"]*1e9)
    # Old observations retain only the two certified endpoints and native length.
    points=[(0,0),*still.get("clock_knots_ns",[]),(stop-base,duration)]
    if any(b<=a or y<=x for (a,x),(b,y) in zip(points,points[1:])):
        return 0
    def native(t):
        ref=round(t*1e9)-base
        for (a,x),(b,y) in zip(points,points[1:]):
            if a<=ref<=b:
                return x+((ref-a)*(y-x)+(b-a)//2)//(b-a)
        raise ValueError("静止片段超出认证时钟覆盖")
    return native(span[1])-native(span[0])
