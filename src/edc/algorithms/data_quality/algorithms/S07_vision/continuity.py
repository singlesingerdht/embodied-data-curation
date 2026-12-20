"""Audit local changes separately from events. Only grounded restarts can affect counts."""
import re
import unicodedata
from .observation import WRIST, intersect
from .preopen import navigation, _measured


def identity(value):
    """Normalize formatting, preserving instance numbers, signs and internal separators."""
    if not isinstance(value,str):
        return ""
    text=unicodedata.normalize("NFKC",value).casefold()
    return " ".join(text.split()).strip(" .。!?,、;:，！？")


def same_target(a,b):
    if a["arm"] not in ("left","right","both") or a["arm"]!=b["arm"]:
        return False
    for key in ("object","goal","criterion"):
        x=identity(a.get(key))
        if x in ("","unknown","uncertain","未知","不明") or x!=identity(b.get(key)):
            return False
    return True


def interrupted(attempt):
    return (not attempt.get("planned_release") and
            bool(attempt.get("loss_candidate",{}).get("interrupted") or attempt.get("control_loss")))



def restart_cues(attempt, arm, changes, groups, gaps, frames):
    """A close reported as a new execution must be bracketed by the cited wrist frames.
    A calibrated opening cannot support a supposed re-closing. Direction
    alone cannot establish independent re-execution.
    """
    if arm not in WRIST or not attempt.get("fact","").strip():
        return []
    ids=attempt["frames"]
    if any(not isinstance(k,str) or k not in frames for k in ids):
        return []
    wrist=[frames[k]["time_s"] for k in ids if frames[k]["camera"]==WRIST[arm]]
    if len(wrist)<2:
        return []
    result=[]
    for cid in dict.fromkeys(attempt.get("cues",[])):
        g=groups.get(cid)
        if not g or g["arm"]!=arm or not wrist[0]<g["peak"]<wrist[-1]:
            continue
        if any(intersect(g["span"],gap) for gap in gaps):
            continue
        if "grip" in g and g["grip"]["actual"]!="closing":
            continue
        if not any(m["kind"]=="gripper" for m in g.get("members",[])):
            continue
        here=[c for c in changes if cid in c["cues"]]
        if here and all(c["meaning"]=="重新执行" and c["motion"] in ("close","cycle") for c in here):
            result.append(cid)
    return result


def can_reopen(a,b,plan,*,extension=False):
    """A same-window 'switched' can conflict with the very next grounded retry.
    Do not join by caption or local id alone. A real end, a new goal or a handover wins.
    """
    if (a["arm"] not in WRIST or not a["bound"] or not b["bound"]
            or len(a["endings"])!=1 or not a["attempts"] or not b["attempts"]):
        return False
    if extension:
        if a["arm"]!=b["arm"] or not _extended_goal(a,b):
            return False
    elif not same_target(a,b):
        return False
    prev,nxt,end=a["attempts"][-1],b["attempts"][0],a["endings"][0]
    if (end["termination"]!="switched" or end["final"]!="unfinished" or (prev["result"]!="failed" and not interrupted(prev))
            or prev["relation"] not in ("retry","repeat","initial_attempt")
            or nxt["relation"]!="retry" or not nxt.get("restart_cues") or nxt.get("weak_restart")
            or not nxt.get("fact") or not end.get("fact") or nxt.get("barrier") or prev.get("phase_conflict") or not prev.get("fact")
            or not prev["span"][1]<=end["span"][1]<=nxt["span"][0]<=end["span"][1]+5
            or not intersect(end["span"],prev["span"])):
        return False
    left,right=a["action"],b["action"]
    scope=plan.get("action_scope","")
    if not left or not right or left==right:
        return False
    names=[k.removeprefix(scope+"/") if scope else k for k in (left,right)]
    actions=plan["actions"]
    if not all(k in plan["focus"] and k in actions for k in names):
        return False
    first,last=[actions[k] for k in names]
    # The caption only documents the match. Require adjacent, ordered action
    # intervals and an independently grounded wrist restart across the boundary.
    return (first[0]<last[0] and first[1]<last[1] and abs(first[1]-last[0])<=.25
            and not any(first[0]<v[0]<last[0] for v in actions.values())
            and intersect(first,prev["span"])>0 and intersect(last,nxt["span"])>0
            and not any(intersect([prev["span"][1],nxt["span"][0]],gap) for gap in plan["gaps"]))


def join_local(ops,plan,log):
    ordered=sorted((op for op in ops if op["attempts"]),key=lambda x:x["attempts"][0]["span"])
    removed=set()
    for b in ordered:
        # Only the closest previous operation on this arm is eligible.
        earlier=[a for a in ordered if a["arm"] in (b["arm"],"both") and id(a) not in removed
                 and a["attempts"][0]["span"][0]<b["attempts"][0]["span"][0]]
        if not earlier:
            continue
        a=earlier[-1]
        if not can_reopen(a,b,plan):
            continue
        scope=plan.get("action_scope","")
        captions=[plan["actions"][op["action"].removeprefix(scope+"/") if scope else op["action"]][2:] for op in (a,b)]
        same=all(captions) and identity(captions[0][0])==identity(captions[1][0])
        log.append([a["ids"][0],"相邻标注下同一目标独立重启，撤销临时切换",b["ids"][0],
                    a["endings"][0],b["attempts"][0]["restart_cues"],dict(caption_match=same)])
        a["ids"].extend(b["ids"])
        a["attempts"].extend(b["attempts"])
        a["endings"]=b["endings"]
        a["action"]=b["action"]
        removed.add(id(b))
    return [a for a in ops if id(a) not in removed]


_UNKNOWN = {"", "unknown", "uncertain", "未知", "不明"}


def _support_peer(op, end, peers, plan, endpoint):
    """A concurrent, separately observed task cannot by itself end a held support."""
    last = op["attempts"][-1]
    state = last.get("state", {})
    lo, hi = last["span"][1], end["span"][1]
    if (state.get("control") != "yes" or state.get("follow") != "yes"
            or state.get("release") != "none" or not last["fact"].strip()
            or last.get("planned_release") or interrupted(last) or last.get("barrier")
            or not end["span"][0] <= lo < hi
            or not set(last["refs"]).intersection(end["refs"])):
        return None
    # Do not infer continuity from missing telemetry. Require common observations
    # at the end. A new assignment, handover or a measured opening takes precedence.
    if any(g["arm"] in (op["arm"], "both") and lo <= g["peak"] <= hi
           and (g.get("grip") or {}).get("actual") == "opening" for g in plan["groups"]):
        return None
    for x in peers:
        if x["arm"] in (op["arm"], "both") or identity(x["object"]) == identity(op["object"]):
            if any(t["span"][0] <= hi and t["span"][1] >= lo for t in x["attempts"]):
                return None
    for x in peers:
        if (x["arm"] not in WRIST or x["arm"] == op["arm"] or not x["bound"] or len(x["ids"]) != 1
                or identity(x["object"]) in _UNKNOWN):
            continue
        for t in x["attempts"]:
            if (not t["fact"].strip() or t.get("barrier") or t["relation"] == "uncertain"
                    or not last["span"][0] <= t["span"][0] < hi
                    or not set(end["refs"]).intersection(t["refs"])):
                continue
            if hi <= t["span"][1]:
                return t["source"]
            # An ongoing peer may cite the shared final view in its own endpoint
            # instead of its attempt. Require both observations to be anchored.
            st = t.get("state", {})
            if (t is not x["attempts"][-1] or len(x["endings"]) != 1
                    or t["result"] != "success" or st.get("control") != "yes"
                    or st.get("follow") != "yes" or st.get("release") != "none"
                    or t.get("planned_release") or interrupted(t)):
                continue
            other = x["endings"][0]
            if (other["termination"] == "ongoing" and other["final"] == "success"
                    and other["fact"].strip() and other["span"][1] == hi
                    and set(other["refs"]).intersection(t["refs"])
                    and endpoint.intersection(other["refs"], end["refs"])
                    and not any(g["arm"] in (x["arm"], "both") and t["span"][1] <= g["peak"] <= hi
                                and (g.get("grip") or {}).get("actual") == "opening" for g in plan["groups"])):
                return t["source"]
    return None


def _extended_goal(a, b):
    """Allow an intact direct goal followed by a separate additional clause only."""
    x, y = identity(a["goal"]), identity(b["goal"])
    u, v = identity(a["criterion"]), identity(b["criterion"])
    if (identity(a["object"]) in _UNKNOWN or identity(a["object"]) != identity(b["object"])
            or x in _UNKNOWN or u in _UNKNOWN or v in _UNKNOWN or not y.startswith(x)
            or not re.fullmatch(r"(?:,? (?:and|then) |,? *(?:并且|并|随后|然后)).+", y[len(x):])):
        return False
    # No synonym/fuzzy matching. Preserve qualifiers and require independent
    # shared criterion wording, not just the name or the common goal.
    if any(re.search(r"\b(?:not|no|without|never)\b|[不未无]|(?<!\w)\d+(?!\w)", s)
           for s in (x, y, u, v)):
        return False
    if u == v:
        return True
    def words(s):
        return re.findall(r"[\w-]+", s)
    # A different condition needs a shared subject as well as a distinct result term.
    obj = identity(a["object"])
    if not all(c.startswith(obj + " ") for c in (u, v)):
        return False
    skip = set(words(obj + " " + x + " a an the and then or in at on by to with from of is has was"))
    outcome = next((w for w in words(u) if w not in skip), None)
    return outcome is not None and outcome in words(v)


def _orphan(a, peers, plan):
    """No ordinary link exists. Admit only a unique, independently grounded restart."""
    prev = a["attempts"][-1]
    if (prev["result"] != "failed"
            or prev.get("state", {}).get("follow") != "no"
            or any(p["result"] == "success" for p in prev.get("phases", []))):
        return None
    later = [x for x in peers if x["arm"] in (a["arm"], "both") and x["attempts"]
             and x["attempts"][0]["span"][0] >= prev["span"][1]]
    if not later:
        return None
    b = min(later, key=lambda x: x["attempts"][0]["span"][0])
    t = b["attempts"][0]
    if (b["arm"] != a["arm"] or identity(a["object"]) != identity(b["object"])
            or len(b["ids"]) != 1 or a["ids"] == b["ids"] or t["relation"] != "retry"
            or any(t0.get("barrier") for t0 in a["attempts"])
            or t.get("state", {}).get("control") not in ("yes", "no")
            or any(other["span"][1] > prev["span"][1] for other in a["attempts"][:-1])
            or t.get("restart_opposed") or same_target(a, b)
            or not can_reopen(a, b, plan, extension=True)):
        return None
    start, stop = prev["span"][0], min(t["restart_peaks"])
    if any(x is not b and (x["arm"] in (a["arm"], "both") or identity(x["object"]) == identity(a["object"]))
           and any(r["span"][0] <= stop and start <= r["span"][1] for r in x["attempts"]) for x in peers):
        return None
    groups = [g for g in plan["groups"] if g["arm"] == a["arm"]]
    # The previous release and the new wrist-bracketed close must be different
    # measured events. Do not bridge a missing segment or reuse the same peak.
    releases = [g for g in groups if _measured(g, "opening")
                and (a["arm"], g["peak"]) in prev["physical"] and start <= g["peak"] <= prev["span"][1]]
    closes = [g for g in groups if g["id"] in t["restart_cues"] and _measured(g, "closing")]
    if not releases or len(closes) != 1:
        return None
    release = max(releases, key=lambda g: g["peak"])
    close = closes[0]
    if (release["span"][1] > close["span"][0] or close["peak"] <= prev["span"][1]
            or prev["span"][1] > close["span"][0] or close["span"][1] > t["span"][1]
            or any(intersect([release["span"][0],close["span"][1]], gap) for gap in plan["gaps"])
            or any(release["peak"] < g["peak"] < close["peak"] and _measured(g, "closing") for g in groups)):
        return None
    return b


def review_switches(ops, plans, log):
    """Run after ordinary merging, without feeding new matches back into it."""
    for a in ops[:]:
        if (len(a["ids"]) != 1 or len(a["origins"]) != 1 or len(a["endings"]) != 1
                or not a["attempts"] or not a["bound"] or a["arm"] not in WRIST
                or identity(a["object"]) in _UNKNOWN or a not in ops):
            continue
        end = a["endings"][0]
        if end["termination"] != "switched" or end["final"] != "unfinished" or not end["fact"].strip():
            continue
        wid = a["origins"][0]
        plan, rows = plans[wid]
        endpoint = {wid + "/" + f["id"] for f in rows if f["time_s"] == end["span"][1]}
        peers = [x for x in ops if x is not a and wid in x["origins"]]
        peer = _support_peer(a, end, peers, plan, endpoint)
        if peer:
            a["switch_conflict"] = dict(peer=peer, refs=end["refs"])
            log.append([a["ids"][0], "末次仍受控且另一臂并行工作，切换不足以证实终止", peer])
            continue
        b = _orphan(a, peers, plan)
        if b is not None:
            a["retry_link"] = dict(source=b["ids"][0], goal=b["goal"], criterion=b["criterion"],
                                   action=b["action"], prior_end=end, cues=b["attempts"][0]["restart_cues"])
            log.append([a["ids"][0], "相邻操作首项为独立重试，原目标保留且有重新接触证据", a["retry_link"]])
            a["ids"].extend(b["ids"])
            a["attempts"].extend(b["attempts"])
            a["endings"] = b["endings"]
            ops.remove(b)


def audit_window(wid,obj,plan,rows,ops,extras):
    """Evidence gaps are inspection notes, never extra events or forced retries."""
    issues=[]
    def mark(kind,arm,span,fact,refs):
        issues.append(dict(window=wid,kind=kind,arm=arm,span=span,note=fact,refs=refs))
    for o in ops:
        for a in o["attempts"]:
            cues=a.get("restart_cues",[])
            if len(cues)>=2 and a["result"]=="success" and len(o["attempts"])==1:
                groups=[g for g in plan["groups"] if g["id"] in cues]
                start=min(g["span"][0] for g in groups)
                refs=list(cues)
                for arm,k,j,seq in navigation(plan,rows):
                    if arm==o["arm"] and j in cues:
                        start=min(start,seq[0]["time_s"])
                        refs.extend([k,seq[0]["id"]])
                mark("control",o["arm"],[start,max(g["span"][1] for g in groups)],
                     "多处重新执行仅归入一次成功，核对失控和换握",refs)
    for sid,s in plan.get("still",{}).items():
        if s["duration"]<=3 or any(e.get("original_still_span")==s["span"] for e in extras):
            continue
        reason=next((e.get("pause_context") for e in obj.get("events",[]) if e.get("still_id")==sid),None)
        if reason in ("waiting","holding","reasonable","finished","ended","required","cooperation"):
            continue
        a,b=s["span"]
        heads=[r["time_s"] for r in rows if r["camera"]=="head_front"]
        short=not heads or min(heads)>a+.15 or max(heads)<b-.15
        mark("stillness",s["arm"],s["span"],"静止未覆盖完整画面" if short else "静止未确认为执行受阻，核对分工与等待",[sid])
    return issues
