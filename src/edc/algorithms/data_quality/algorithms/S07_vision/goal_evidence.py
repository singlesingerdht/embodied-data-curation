"""Evidence checks for the goal/attempt/phase protocol. Only consumes structured observations."""
from copy import deepcopy
import re
from .attempts import duplicate,resolve,RESULT,REL
from .common import require
from .observation import WRIST,intersect


def compatible(a,b):
    from .continuity import same_target,interrupted
    if not same_target(a,b) or not a["attempts"] or not b["attempts"]:
        return False
    if any(duplicate(x,y) for x in a["attempts"] for y in b["attempts"]):
        return True
    if not a["bound"] or not b["bound"] or any(
            f["termination"] in ("ended","abandoned","switched") or f["final"]=="success"
            for f in a["endings"]):
        return False
    prev=max(a["attempts"],key=lambda t:t["span"][1])
    nxt=b["attempts"][0]
    interval=[prev["span"][1],nxt["span"][0]]
    if (not -.2<=interval[1]-interval[0]<=5 or nxt.get("barrier") or
            any(intersect(interval,g) for op in (a,b) for g in op.get("gaps",()))):
        return False
    if nxt["relation"]=="continuation":
        return bool(prev["fact"] and nxt["fact"] and a["action"] and a["action"]==b["action"])
    restart=(nxt["relation"]=="retry" and not nxt.get("weak_restart") or
             nxt["relation"]=="repeat" and nxt.get("restart_cues") and
             prev.get("state",{}).get("follow")=="no")
    return bool(restart and prev["fact"] and nxt["fact"] and (prev["result"]=="failed" or interrupted(prev)))


def schema(obj):
    """A semantic uncertainty is allowed. A missing decision structure is not."""
    require(isinstance(obj,dict) and isinstance(obj.get("operations"),list)
            and isinstance(obj.get("events",[]),list),"missing decision arrays")
    require(obj["operations"] or obj.get("events") or obj.get("observed_frames"),"no observation")
    return True


def usable(obj,rows,wid):
    """Require actual frame support, independent of whether a proposed event qualifies."""
    frames={r["id"]:r for r in rows}
    def supported(ids):
        try:
            resolve(ids,frames,wid)
            return True
        except (ValueError,KeyError,TypeError):
            return False
    def grounded(row,key=""):
        fact=row.get(key+"fact")
        return isinstance(fact,str) and fact.strip() and supported(row.get(key+"frames"))
    if supported(obj.get("observed_frames")):
        return True
    for op in obj["operations"]:
        if grounded(op,"final_"):
            return True
        if any(grounded(a) for a in op["attempts"]):
            return True
    return any(grounded(e) and e["labels"] and e.get("status") in ("confirmed","uncertain") for e in obj["events"])


def clean(obj,wid,held):
    """Isolate defective details. Keep invalid attempts in place as predecessor barriers."""
    obj=deepcopy(obj)
    obj.setdefault("events",[])
    for key in ("changes","unresolved","conflicts"):
        if not isinstance(obj.get(key),list):
            obj[key]=[]
    def strings(value):
        return [i for i in value if isinstance(i,str)] if isinstance(value,list) else []
    obj["changes"]=[dict(c,cues=strings(c.get("cues")),motion=c.get("motion","unknown"))
                    for c in obj["changes"] if isinstance(c,dict) and "meaning" in c]
    events=[]
    for item in obj["events"]:
        if not isinstance(item,dict) or not isinstance(item.get("frames"),list):
            held.append([wid,"忽略缺少引帧的事件"])
            continue
        item["labels"]=strings(item.get("labels"))
        events.append(item)
    obj["events"]=events
    operations=[]
    for o in obj["operations"]:
        if not (isinstance(o,dict) and "id" in o and isinstance(o.get("goal"),str)
                and isinstance(o.get("attempts"),list)):
            held.append([wid,"忽略缺少结构的操作"])
            continue
        if not isinstance(o.get("action_id"),str):
            o["action_id"]=None
        for field in ("criterion","object","arm","final","termination","final_fact"):
            if not isinstance(o.get(field),str):
                o[field]=""
        if o["final"]=="failed":
            o["final"]="unfinished"  # still requires independent termination evidence
            held.append([wid,"终局 failed 按未完成核对终止依据"])
        for key,allowed in (("final",("success","unfinished","uncertain")),
                            ("termination",("ended","abandoned","switched","ongoing","uncertain"))):
            if o[key] not in allowed:
                held.append([wid,"终局字段未确认 "+key])
                o[key]="uncertain"
        for i,a in enumerate(o["attempts"]):
            # Missing local outcomes do not invalidate a grounded observation of loss.
            if isinstance(a,dict):
                a.setdefault("result","uncertain")
                a.setdefault("relation","uncertain")
            if not (isinstance(a,dict) and "id" in a and isinstance(a.get("frames"),list)
                    and isinstance(a.get("relation"),str) and a["relation"] in REL
                    and isinstance(a.get("result"),str) and a["result"] in RESULT):
                o["attempts"][i]=dict(id=f"invalid-{i}",frames=[],cues=[],relation="uncertain",result="uncertain")
                held.append([wid,"损坏的尝试行中断前序关系"])
                continue
            if not isinstance(a.get("fact"),str):
                a["fact"]=""
            a["cues"]=strings(a.get("cues"))
            if not isinstance(a.get("phases"),list):
                a["phases"]=[]
            if not isinstance(a.get("state"),dict):
                a["state"]={}
            else:
                for k in ("control","follow","release"):
                    valid=("intentional","unexpected","none","unknown") if k=="release" else ("yes","no","unknown")
                    if k in a["state"] and a["state"][k] not in valid:
                        held.append([wid,"局部控制字段未确认 "+k])
                        del a["state"][k]
        operations.append(o)
    obj["operations"]=operations
    return obj


def same_effect(event,op):
    from .continuity import identity
    return not event.get("affected") or identity(event["affected"])==identity(op.get("object"))


def restart_facts(start,matching,groups):
    """Keep counterevidence separate from absent or unoriented feedback."""
    opposed,supported=[],[]
    for c in matching:
        if c["meaning"]!="重新执行":
            continue
        cid=c["cues"][0]
        g=groups[cid]
        arm,t=g["arm"],g["peak"]
        # Ownership already checks the arm and clock gaps. The proximity
        # allowance alone is insufficient to contradict a visual observation.
        if arm not in ("left","right") or not start["span"][0]<=t<=start["span"][1]:
            continue
        fact=g.get("grip",{})
        measured=(fact.get("feedback")=="changed" and fact.get("actual") in ("opening","closing")
                  and any(m["kind"]=="gripper" for m in g["members"]))
        if measured and c["_claimed"] in ("open","close") and c["_claimed"]!=c["motion"]:
            opposed.append(dict(cue=cid,arm=arm,peak=t,span=g["span"],claim=c["_claimed"],actual=c["motion"]))
        elif ((measured and c["_claimed"] in (c["motion"],"unknown","cycle")) or
              (g.get("motion") and c["_claimed"] in ("unknown","unchanged"))):
            supported.append((arm,t))
    return opposed,supported


def validate(wid,obj,plan,rows,log,held):
    from .continuity import restart_cues
    obj=clean(obj,wid,held)
    obj["_usable"]=usable(obj,rows,wid)
    frames={r["id"]:r for r in rows}
    def proof(ids):
        try:
            return resolve(ids,frames,wid)
        except (TypeError,ValueError,KeyError):
            return None
    for conflict in obj.get("conflicts",[]):
        log.append([wid,"视觉与参考冲突",conflict])
    groups={g["id"]:g for g in plan["groups"]}
    strong={g["id"]:g for g in plan["groups"] if any(m["kind"]=="gripper" and
            abs(m["delta"])>=2*m["threshold"] and m["strength"]>=.12 for m in g["members"])}
    # Split multi-cue explanations before resolving polarity so a conflict on
    # one arm never rewrites a different cue or the observed object effect.
    named=set()
    local=[]
    for c in obj["changes"]:
        for cid in dict.fromkeys(c["cues"]):
            named.add(cid)
            fact=groups.get(cid,{}).get("grip",{})
            known={"opening":"open","closing":"close","stable":"unchanged"}.get(fact.get("actual"))
            motion=c["motion"]
            if known and motion not in ("unknown",known):
                log.append([wid,"开合冲突，保留反馈，核对延迟、时钟、遮挡、视角和标定",cid,motion,fact])
            if cid in strong and motion=="unchanged":
                held.append([wid,"物理与视觉冲突，强反馈未获解释 "+cid])
            if fact and fact.get("feedback")!="changed" and not known:
                motion="unknown"
            local.append(dict(c,cues=[cid],motion=known or motion,_claimed=c["motion"]))
    obj["changes"]=local
    if "changes" in obj:
        for cid in sorted(set(strong)-named):
            log.append([wid,"显著反馈未逐项解释",cid])
    for op in obj["operations"]:
        operation=wid+"/"+str(op["id"])
        ids=[str(a["id"]) for a in op["attempts"]]
        # One change can illustrate several facts, but only one execution
        # owns its timing. Prefer the interior of the nearest cited interval.
        owners={}
        for a in op["attempts"]:
            p=proof(a["frames"])
            if not p:
                continue
            lo,hi=p["span"]
            for cid in a["cues"]:
                g=groups.get(cid)
                if not g or g["arm"] not in (op["arm"],"both") and op["arm"]!="both":
                    continue
                t=g["peak"]
                if lo-.4<=t<=hi+.4 and not any(intersect(g["span"],gap) for gap in plan["gaps"]):
                    rank=(not lo<t<hi,not lo<=t<=hi,abs(t-(lo+hi)/2),lo)
                    if cid not in owners or rank<owners[cid][0]:
                        owners[cid]=rank,a
        for a in op["attempts"]:
            source=operation+"/"+str(a["id"])
            state=a.get("state") or {}
            if not isinstance(state,dict):
                state={}
            ev=a["_evidence"]={"original_result":a["result"],"phases":[]}
            start=proof(a["frames"])
            relevant={cid for cid in a["cues"] if cid in owners and owners[cid][1] is a}
            if set(a["cues"])-relevant:
                held.append([source,"未采纳物理引用 "+",".join(sorted(set(a["cues"])-relevant))])
            a["cues"]=sorted(relevant)
            matching=[c for c in obj["changes"] if relevant.intersection(c["cues"])]
            meanings=[c["meaning"] for c in matching]
            ev["restart_cues"]=restart_cues(a,op["arm"],matching,groups,plan["gaps"],frames) if start else []
            if start and a["relation"] in ("retry","repeat"):
                opposed,supported=restart_facts(start,matching,groups)
                if opposed:
                    ev["restart_opposed"]=opposed
                    blocked={(x["arm"],x["peak"]) for x in opposed}
                    ev["restart_cues"]=[k for k in ev["restart_cues"]
                                        if (groups[k]["arm"],groups[k]["peak"]) not in blocked]
                if supported:
                    ev["restart_supported"]=supported
            if ev["restart_cues"]:
                ev["restart_peaks"]=[groups[k]["peak"] for k in ev["restart_cues"]]
            planned=state.get("release")=="intentional" or a.get("planned") is True or any(
                m in ("主动释放","换握") for m in meanings)
            # A subsequent intentional opening after a separately observed
            # interruption does not describe the earlier loss of control.
            if planned and state.get("release")=="unexpected" and start and not a.get("planned"):
                def peaks(meaning):
                    return [groups[c["cues"][0]]["peak"] for c in matching if c["meaning"]==meaning
                            and start["span"][0]<groups[c["cues"][0]]["peak"]<start["span"][1]]
                released=peaks("主动释放")
                losses=peaks("意外失控")
                if losses and released and max(losses)<min(released) and "换握" not in meanings:
                    planned=False
                    log.append([source,"控制中断早于独立主动松开",losses,released])
            if start:
                # A legacy planned *effect* only rebuts that object's coincident
                # loss. An unbound or collateral event cannot veto this attempt.
                planned=planned or any(
                    (e.get("planned") or e.get("intentional") or e.get("effect")=="expected")
                    and e.get("effect")!="unexpected" and same_effect(e,op)
                    and str(e.get("op"))==str(op["id"]) and "unexpected_object_change" in e["labels"]
                    and (p:=proof(e["frames"])) and intersect(p["span"],start["span"])
                    and len(set(p["refs"]).intersection(start["refs"]))>=2 for e in obj["events"])
            if planned:
                ev["planned_release"]=True
            for phase in a.get("phases") or []:
                if not isinstance(phase,dict):
                    continue
                p=proof(phase.get("frames"))
                if p and isinstance(phase.get("result"),str) and phase["result"] in RESULT:
                    phase_ev=dict(name=phase.get("name"),result=phase["result"],refs=p["refs"],span=p["span"])
                    if ev.get("restart_opposed"):
                        phase_ev["same_arm"]=all(op["arm"]=="both" or cam in ("head_front",WRIST.get(op["arm"]))
                                                 for cam,_ in p["visual"])
                    ev["phases"].append(phase_ev)
                else:
                    log.append([source,"阶段缺引帧，不能修正目标结果",phase.get("name")])
            correction=a.get("correction")
            if correction and isinstance(correction,dict):
                end=proof(correction.get("frames"))
                independent_effect=end and any(
                    e.get("status")=="confirmed" and e.get("effect")=="unexpected"
                    and "unexpected_object_change" in e["labels"] and same_effect(e,op)
                    and str(e.get("op"))==str(op["id"]) and isinstance(e.get("fact"),str)
                    and e["fact"].strip() and (p:=proof(e["frames"]))
                    and len(set(p["refs"]).intersection(end["refs"]))>=2 for e in obj["events"])
                valid=(start and end and a["result"]=="success" and ids.count(str(a["id"]))==1
                       and str(correction.get("attempt"))==str(a["id"])
                       and correction.get("criterion")==op.get("criterion") and op.get("criterion")
                       and correction.get("why") in ("refuted","lost") and correction.get("result")=="failed"
                       and not (planned and correction.get("why")=="lost" and not independent_effect)
                       and isinstance(correction.get("fact"),str) and correction["fact"].strip() and end["span"][1]>start["span"][1]
                       and end["span"][0]<=start["span"][1]+.12
                       and not any((q:=proof(x.get("frames"))) and start["span"][1]<q["span"][0]<end["span"][1]
                                   for x in op["attempts"] if x is not a))
                if valid:
                    a["result"]="failed"
                    ev.update(correction=correction,through=end["span"][1])
                    log.append([source,"同一条件被反证","success","failed",end["refs"]])
                else:
                    held.append([source,"反证不满足同次执行、同条件与后续可见结果，未改写"])
            loss_cue="意外失控" in meanings
            unexpected=state.get("release")=="unexpected"
            lost=ev.get("correction",{}).get("why")=="lost"
            if unexpected or loss_cue or lost:
                # A lost criterion by itself need not be loss of physical control.
                established=state.get("control")=="yes" or (
                    state.get("follow")=="yes" and state.get("control")!="no")
                if (start and established and not planned and (unexpected or loss_cue)
                        and (a.get("fact","").strip() or lost)):
                    evidence=proof(ev["correction"]["frames"]) if lost else start
                    # Older follow=yes may describe an earlier phase. Require a loss
                    # tied to this object's cited before/after frames, never a vote
                    # count over repeated fields. Keep the reported follow intact.
                    anchors={cid for c in matching if c["meaning"]=="意外失控"
                             and c["motion"] in ("open","close","cycle")
                             for cid in relevant.intersection(c["cues"])
                             if start["span"][0]<groups[cid]["peak"]<start["span"][1]}
                    anchored=bool(anchors and unexpected and state.get("control")=="yes"
                                  and op["arm"] in ("left","right","both")
                                  and op["goal"].strip() and op["object"].strip()
                                  and op["object"].casefold() not in ("unknown","uncertain","未知","不明"))
                    ev["loss_candidate"]=dict(evidence,source=source,
                        fact=ev["correction"]["fact"] if lost else a["fact"],
                        state=state,changes=meanings,cues=sorted(relevant),lost=lost,
                        bracketed_cues=sorted(anchors),
                        interrupted=lost or state.get("follow")=="no" or anchored or
                            (unexpected and loss_cue and state.get("follow")!="yes"))
                    if lost:
                        obj["_usable"]=True
                else:
                    held.append([source,"失控线索排除，主动释放、未建立控制、缺少有效帧或无意外变化依据"])
                    log.append([source,"失控校验",dict(planned=planned,control=established,
                                 frames=bool(start),unexpected=unexpected,changes=meanings,lost=lost)])
            if a["relation"]=="retry":
                ev["weak_restart"]=not bool(a.get("fact","").strip() and op.get("criterion",op["goal"])
                    and any(k in state for k in ("control","follow","release","contact")))
                if start and any(c["motion"]=="close" and any(
                        cid in strong and strong[cid]["arm"]==op.get("arm") and
                        strong[cid].get("grip",{}).get("actual","closing")=="closing" and
                        intersect(strong[cid]["span"],start["span"]) for cid in c["cues"])
                        for c in matching):
                    ev["motion"]="close"
                if matching and all(c["meaning"] in ("换握","微调","连续") for c in matching):
                    ev["weak_restart"]=True
            if a["relation"]=="repeat" and not ev["restart_cues"]:
                log.append([source,"正常重复不计入重试"])
    for e in obj["events"]:
        # An explicit effect describes the affected object. Old event-level
        # planned flags describe an expected effect only when it is unspecified.
        if (e.get("effect")!="unexpected" and
                ("effect" in e or e.get("intentional") or e.get("planned"))):
            e["labels"]=[k for k in e["labels"] if k not in ("unexpected_object_change","state_regression")]
            log.append([wid,"对象变化属于预期或未确认",e.get("affected"),e.get("frames")])
    return obj


def reconcile_losses(ops,extras,log,held):
    """Reconcile validated event rows with deduplicated attempts before counting retries."""
    from .attempts import ratio,shared_visual
    label="unexpected_object_change"
    for op in ops:
        for a in op["attempts"]:
            candidate=a.get("loss_candidate")
            if not candidate and not a.get("planned_release"):
                continue
            anchor=candidate or a
            related=[e for e in extras if label in e["labels"] and same_effect(e,op) and
                     (e["op"] in op["ids"] or (e["op"] is None and shared_visual(e,anchor)>=2))
                     and ((ratio(e["span"],anchor["span"])>.7 and
                           (shared_visual(e,anchor) or max(abs(x-y) for x,y in zip(e["span"],anchor["span"]))<.22))
                          or (candidate and candidate["lost"] and shared_visual(e,a)>=2
                              and ratio(e["span"],a["span"])>.7))]
            if a.get("planned_release"):
                if related:
                    log.append([a["source"],"主动释放与已确认对象变化独立，保留事件，不据此推断失控"])
                continue
            if not related and not candidate["interrupted"]:
                held.append([a["source"],"缺少同次控制中断的前后证据或独立物体变化，未补发"])
                continue
            if related:
                event=related[0]
                event["refs"].extend(r for r in candidate["refs"] if r not in event["refs"])
                log.append([candidate["source"],"复用已有意外物体变化",event["refs"]])
            else:
                event={k:deepcopy(candidate[k]) for k in ("span","refs","visual","fact")}
                event.update(op=op["ids"][0],labels=[label],retry=None,
                             recovered_from=candidate["source"])
                extras.append(event)
                log.append([candidate["source"],"结构化恢复意外物体变化",event["refs"]])
            # No extra attempt is created. A subsequent independent restart must
            # still pass the original identity, time, evidence and barrier checks.
            a["control_loss"]=dict(refs=event["refs"][:],end=event["span"][1],
                                   source=candidate["source"])
    extras[:]=[e for e in extras if e["labels"]]


def describe(op,event):
    arm={"left":"左夹爪","right":"右夹爪","both":"双臂"}.get(op.get("arm"),"机械臂")
    noun=op.get("object") or ""
    if not isinstance(noun,str) or not re.fullmatch(r"[\u4e00-\u9fff]{1,18}",noun):
        noun="目标物体"
    if not event.get("retry"):
        return ""
    a=next(at for at in op["attempts"] if at["retry"]==event["retry"])
    state=a.get("state") or {}
    text=f"{arm}再次尝试操作{noun}"
    if state.get("contact")=="yes":
        text=f"{arm}再次接触{noun}并重新尝试"
    elif state.get("control")=="no":
        text=f"{arm}重新尝试控制{noun}"
    if a.get("motion")=="close" and op.get("arm") in ("left","right"):
        text=f"{arm}再次朝{noun}合拢"
    if a.get("control_loss"):
        return text+"，曾建立控制，随后意外失控"
    if a["result"]=="failed" and state.get("follow")=="no":
        return text+"，未见物体随动，本次未达标"
    if a["result"]=="success" and state.get("follow")=="yes" and state.get("control")=="yes":
        return text+"，可见物体随动，本次达到目标"
    return text+{"failed":"，本次未达到目标","success":"，本次达到目标","uncertain":""}[a["result"]]
