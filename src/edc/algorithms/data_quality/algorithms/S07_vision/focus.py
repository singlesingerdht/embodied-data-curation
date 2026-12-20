"""Use a small part of the same request for uncertain transitions and pauses."""
from collections import defaultdict

WRISTS={"left":"camera1","right":"camera3"}
HEAD="head_front"


def reversals(plan):
    """Neighbouring opposite changes on one gripper. No open/close convention assumed."""
    by_arm=defaultdict(list)
    for g in plan["groups"]:
        if g.get("kind")=="contact" and g["arm"] in WRISTS:
            by_arm[g["arm"]].append(g)
    result=[]
    for arm,rows in by_arm.items():
        # A lone cycle has existing coverage. Prioritize repeated changes.
        if len(rows)<3:
            continue
        for one,two in zip(rows,rows[1:]):
            def feedback(c):
                return sum(m["delta"] for m in c.get("members",[]) if m["kind"]=="gripper")
            if feedback(one)*feedback(two)>=0 or two["peak"]-one["peak"]>5:
                continue
            if any(a<two["span"][1] and b>one["span"][0] for a,b in plan["gaps"]):
                continue
            start,end=one["span"][1],two["span"][0]
            if end<start:
                continue
            result.append((arm,one["id"],two["id"],(start+end)/2))
    return sorted(result,key=lambda x:x[-1])


def extend_still(lo,hi,lower,upper,still,gaps):
    """Cover nearby long stops without chaining across gaps or extending the H core."""
    left,right=lo,hi
    for s in still:
        a,b=s["span"]
        if (s["duration"]<=3 or b<lo-1 or a>hi+1 or a<lower or b>upper
                or any(x<max(b,lo) and y>min(a,hi) for x,y in gaps)):
            continue
        left=min(left,max(lower,a-.35))
        right=max(right,min(upper,b+.35))
    return left,right


def focus_picks(plan,picks,limit=4):
    """Preserve all standard frames. Add at most limit target times per window."""
    lo,hi=plan["context"]
    added=0
    def distance(cam,t):
        return min((abs(t-u) for u,_ in picks[cam]),default=float("inf"))
    def put(cam,t,why,tol):
        nonlocal added
        if added<limit and lo<=t<=hi and distance(cam,t)>tol:
            picks[cam].append([t,why])
            added+=1
    for sid,s in sorted(plan.get("still",{}).items(),key=lambda x:-x[1]["duration"]):
        a,b=s["span"]
        if s["duration"]<=3 or a<lo or b>hi or any(x<b and y>a for x,y in plan["gaps"]):
            continue
        # Position the start and end of the pause in the overall task before deciding fault.
        for t in (max(lo,a-.22),min(hi,b+.22),(a+b)/2):
            put(HEAD,t,sid+"-context",.3)
        if s["arm"] in WRISTS:
            put(WRISTS[s["arm"]],(a+b)/2,sid+"-local",.4)
    # Prioritize the largest holes between existing observations. The sign is not a verdict.
    candidates=[]
    for arm,k,j,t in reversals(plan):
        for cam,tol in [(WRISTS[arm],.35),(HEAD,.65)]:
            candidates.append((distance(cam,t)/tol,cam,t,k+"~"+j,tol))
    for _,cam,t,why,tol in sorted(candidates,reverse=True):
        put(cam,t,why,tol)
    return added


def evidence_index(plan,rows):
    """Index actual decoded frame ids after deduplication, alignment and any bridge."""
    def near(cam,t,limit):
        r=min((r for r in rows if r["camera"]==cam),
              key=lambda row:abs(row["time_s"]-t),default=None)
        return r["id"] if r and abs(r["time_s"]-t)<=limit else None
    pairs=[]
    for arm,k,j,t in reversals(plan):
        pairs.append([k,j,near(WRISTS[arm],t,.6),near(HEAD,t,1.)])
    pauses={}
    for sid,s in plan.get("still",{}).items():
        if s["duration"]<=3:
            continue
        a,b=s["span"]
        pauses[sid]=[near(HEAD,t,.65) for t in (a,(a+b)/2,b)]
        if s["arm"] in WRISTS:
            pauses[sid].append(near(WRISTS[s["arm"]],(a+b)/2,.7))
    return pairs,pauses
