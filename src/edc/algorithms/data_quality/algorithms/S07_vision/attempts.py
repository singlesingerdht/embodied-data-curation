"""Python owns evidence validation, operation linking and the retry threshold."""
from difflib import SequenceMatcher
from copy import deepcopy
import re

from .common import require
from .observation import intersect

RESULT={"success":"成功","failed":"失败","uncertain":"未确定"}
REL={"initial_attempt":"首次","retry":"重新尝试","continuation":"连续阶段",
     "adjustment":"微调","repeat":"正常重复","uncertain":"关系未定"}
OTHERS={"state_regression","unexpected_object_change","no_progress"}
TERMINAL={"abandoned","switched","ended"}


def resolve(ids,frames,wid):
    require(isinstance(ids,list) and len(ids)>=2,"缺少前后画面")
    refs=[]
    for x in ids:
        if type(x) in (int,float):
            keys=[k for k,v in frames.items() if float(f'{v["time_s"]:.3f}')==x]
            require(len(keys)==1,"秒数无法唯一定位")
            x=keys[0]
        require(isinstance(x,str) and x in frames,"图片编号不存在")
        if x not in refs:
            refs.append(x)
    rows=[frames[x] for x in refs]
    ts=[r["time_s"] for r in rows]
    require(sorted(ts)==ts and ts[-1]>ts[0],"证据倒序或无跨度")
    return dict(span=[ts[0],ts[-1]],refs=[wid+"/"+x for x in refs],
                visual=[(r["camera"],r.get("global_pts",r["pts"])) for r in rows])


def similarity(a,b):
    clean=lambda x:re.sub(r"[\W_]+","",x.casefold())
    a,b=clean(a),clean(b)
    return SequenceMatcher(None,a,b).ratio() if a and b else 0


def ratio(x,y):
    return intersect(x,y)/max(.001,min(x[1]-x[0],y[1]-y[0]))


def shared_visual(a,b):
    return len(set(map(tuple,a["visual"])) & set(map(tuple,b["visual"])))


def duplicate(a,b):
    if ratio(a["span"],b["span"])<.50:
        return False
    same_cue=any(x[0]==y[0] and abs(x[1]-y[1])<.18 for x in a["physical"] for y in b["physical"])
    near=max(abs(i-j) for i,j in zip(a["span"],b["span"]))<.38
    return shared_visual(a,b)>=2 or same_cue or near


def linked(a,b):
    # A short-lived local operation id is not global. Do not join by label text alone.
    if "criterion" in a or "criterion" in b:
        from .goal_evidence import compatible
        return compatible(a,b)
    if a["arm"]!=b["arm"] or not a["bound"] or not b["bound"]:
        return False
    common=any(duplicate(x,y) for x in a["attempts"] for y in b["attempts"])
    same_action=a["action"] and a["action"]==b["action"]
    objects=similarity(a["object"],b["object"])
    goal=similarity(a["goal"],b["goal"])
    if same_action and objects>=.5 and (goal>=.48 or common):
        return True
    return common and objects>=.75 and goal>=.6


def combine(groups,log):
    linked_ops=[]
    for op in deepcopy(groups):
        existing=None
        for x in reversed(linked_ops):
            if not (x["arm"]==op["arm"] or "both" in (x["arm"],op["arm"])):
                continue
            overlap=any(duplicate(a,b) for a in x["attempts"] for b in op["attempts"])
            if linked(x,op) and (overlap or not set(x["origins"])&set(op["origins"])):
                existing=x
                break
            # Do not skip a different active goal to reach a more distant one.
            if x["attempts"] and op["attempts"] and x["attempts"][0]["span"][0]<op["attempts"][0]["span"][0]:
                break
        if existing is None:
            linked_ops.append(op)
            continue
        existing["attempts"].extend(op["attempts"])
        existing["origins"].extend(op["origins"])
        existing["ids"].extend(op["ids"])
        existing.setdefault("gaps",[]).extend(op.get("gaps",[]))
        existing["endings"].extend(op["endings"])
        log.append(["操作合并",existing["ids"][:]])
    for op in linked_ops:
        attempts=[]
        for a in sorted(op["attempts"],key=lambda x:x["span"]):
            prior=next((b for b in attempts if duplicate(a,b)),None)
            if prior is None:
                attempts.append(a)
                continue
            log.append(["同一尝试去重",prior["source"],a["source"]])
            prior["refs"]+= [r for r in a["refs"] if r not in prior["refs"]]
            prior["visual"]+=a["visual"]
            prior["physical"]+=a["physical"]
            for key in ("restart_opposed","restart_supported"):
                if a.get(key):
                    prior.setdefault(key,[]).extend(a[key])
            prior["span"][1]=max(prior["span"][1],a["span"][1])
            if a.get("planned_release"):
                prior["planned_release"]=True
            candidate=a.get("loss_candidate")
            if candidate:
                first=prior.get("loss_candidate")
                if not first or (candidate["interrupted"] and not first["interrupted"]):
                    prior["loss_candidate"]=candidate
                elif first["interrupted"] and candidate["interrupted"]:
                    first["refs"].extend(r for r in candidate["refs"] if r not in first["refs"])
                    first["visual"].extend(candidate["visual"])
                    log.append(["同次失控去重",first["source"],candidate["source"]])
            if "through" in a:
                prior["through"]=max(prior.get("through",0),a["through"])
            if prior["result"]!=a["result"]:
                if "criterion" in op and "uncertain" in (prior["result"],a["result"]):
                    log.append(["同次执行补证",prior["source"],a["source"]])
                    if prior["result"]=="uncertain":
                        prior["result"]=a["result"]
                else:
                    log.append(["结果冲突",prior["source"],a["source"]])
                    prior["result"]="uncertain"
            if prior["relation"]!=a["relation"]:
                choices={prior["relation"],a["relation"]}
                prior["relation"]="retry" if choices=={"initial_attempt","retry"} else "uncertain"
        op["attempts"]=attempts
    return linked_ops


def pause_evidence(oid,row,event,plan,operations):
    """Intersect one continuous mapped stop with a single supported execution."""
    from .physical import native_overlap
    sid=row.get("still_id")
    stop=plan.get("still",{}).get(sid)
    op=next((o for o in operations if oid in o["ids"]),None)
    arm=op and op["arm"]
    why=row.get("pause_context")
    info=dict(op=oid,still_id=sid,arm=arm,physical_arm=stop and stop["arm"],
              raw_span=stop and stop["span"],raw_duration=stop and stop["duration"],
              context=why,cause=row.get("cause") or "未知",refs=event["refs"],
              stages=[],effective_span=None,duration=0,accepted=False)
    def reject(reason):
        info["reason"]=reason
        return info
    if why not in ("blocked","unexplained"):
        return reject("合理等待、保持或缺少执行受阻说明")
    if not stop or not arm or stop["arm"] not in (arm,"both"):
        return reject("无对应执行臂静止记录")
    raw=stop["span"]
    if not intersect(raw,event["span"]) or any(intersect(raw,g) for g in plan["gaps"]):
        return reject("无对应引帧或静止跨物理缺口")
    if not op["attempts"] or not op["goal"].strip():
        return reject("无直接目标或有效执行")
    info["clock"]="分段映射" if "clock_knots_ns" in stop else "存档映射端点"
    context=plan.get("context",raw)
    action=plan["actions"].get((op["action"] or "").split("/")[-1])
    final=min((e["span"][1] for e in op["endings"] if e["final"]=="success"
               or e["termination"] in TERMINAL),default=context[1])
    # An event is evidence of an interrupted execution, not permission to use
    # the whole annotation or to fill the gap between two independent attempts.
    best=0
    attempts=op["attempts"]
    for i,a in enumerate(attempts):
        if not a["fact"].strip() or a["relation"]=="uncertain":
            continue
        early,late=a["span"]
        for phase in a.get("phases",[]):
            early=min(early,phase["span"][0])
            late=max(late,phase["span"][1])
        lo=max(context[0],early)
        hi=min(context[1],final)
        if action:
            lo=max(lo,action[0])
            hi=min(hi,action[1])
        next_attempt=next((t for t in attempts[i+1:] if t["relation"] not in ("adjustment","continuation")),None)
        if next_attempt:
            hi=min(hi,next_attempt["span"][0],late)
        # Never extend into a different assignment to this arm.
        for other in operations:
            if other is op or not (arm==other["arm"] or "both" in (arm,other["arm"])):
                continue
            for t in other["attempts"]:
                if t["span"][0]>=early:
                    hi=min(hi,t["span"][0])
                elif t["span"][1]>early:
                    lo=max(lo,t["span"][1])
        # Short attempt frames can bracket just one part of an unfinished task.
        # Extend only with same-operation pause evidence or a grounded final
        # state after the pause. A completed attempt alone cannot bridge to it.
        overlap=intersect([early,late],raw)>0
        if a["result"]=="success" and (not overlap or not op["endings"]):
            hi=min(hi,late)
        elif not overlap:
            if not (why=="blocked" and action and op["bound"] and late<=raw[0]
                    and event["span"][0]>=late and not next_attempt
                    and not any(intersect([late,raw[0]],g) for g in plan["gaps"])):
                continue
            lo=max(lo,event["span"][0])
            hi=min(hi,event["span"][1])
        elif not (action and op["bound"] and any(e["span"][1]>=raw[1] and e.get("fact")
                                                  for e in op["endings"])):
            hi=min(hi,max(late,event["span"][1]))
        if hi<=lo:
            continue
        info["stages"].append(dict(attempt=a["source"],span=[lo,hi]))
        clip=[max(raw[0],lo),min(raw[1],hi)]
        if clip[1]<=clip[0]:
            continue
        ns=native_overlap(stop,clip)
        if ns>best:
            best=ns
            info.update(effective_span=clip,duration=ns/1e9)
    if best<=3_000_000_000:
        return reject("单次执行内连续有效静止未严格超过3秒" if best else "无可归属的在执行静止段")
    info.update(accepted=True,reason="对应执行臂在未完成目标内连续有效静止严格超过3秒")
    return info


def parse_window(wid,obj,plan,rows,held,goal_policy=False,pauses=None):
    require(isinstance(obj.get("operations"),list) and isinstance(obj.get("events"),list),"判别结构无效")
    operations,other=[],[]
    frames={r["id"]:r for r in rows}
    cues={g["id"]:g for g in plan["groups"]}
    scope=set()
    for raw in obj["operations"]:
        oid=wid+"/"+str(raw["id"])
        action=raw.get("action_id")
        bound=action in plan["focus"] and action in plan["actions"]
        op=dict(ids=[oid],origins=[wid],action=action,goal=raw["goal"],object=raw.get("object",""),
                arm=raw.get("arm"),bound=bound,attempts=[],endings=[],gaps=list(plan["gaps"]))
        if action and plan.get("action_scope"):
            op["action"]=plan["action_scope"]+"/"+str(action)
        if goal_policy:
            op["criterion"]=raw.get("criterion") or raw["goal"]
            # A visual execution within H is eligible even when its proposed annotation is wrong.
            bound=bound or any(isinstance(k,str) and k in frames and
                               plan["H"][0]<=frames[k]["time_s"]<=plan["H"][1]
                               for row in raw["attempts"] for k in (row.get("frames") or []))
            op["bound"]=bound
        if not goal_policy and action in plan["actions"] and not bound and not intersect(plan["actions"][action],plan["H"]):
            held.append([oid,"仅属相邻任务"])
            continue
        if bound:
            scope.add(oid)
        for row in raw["attempts"]:
            source=oid+"/"+str(row["id"])
            try:
                a=resolve(row["frames"],frames,wid)
                require(bound or intersect(a["span"],plan["H"]),"无同目标归属且只在扩展段")
                require(row["relation"] in REL and row["result"] in RESULT,"尝试关系或结果无效")
                anchors=[]
                for cid in row.get("cues") or []:
                    c=cues.get(cid)
                    if (not c or c["arm"] not in (op["arm"],"both") and op["arm"]!="both"
                            or not a["span"][0]-.4<=c["peak"]<=a["span"][1]+.4):
                        held.append([source,"未采纳物理引用 "+str(cid)])
                    else:
                        anchors.append((c["arm"],c["peak"]))
                a.update(source=source,physical=anchors,fact=row.get("fact",""),relation=row["relation"],
                         result=row["result"],retry=None,index=None)
                if "state" in row:
                    a["state"]=row["state"]
                if goal_policy:
                    a.update(row.get("_evidence",{}))
                op["attempts"].append(a)
            except (ValueError,KeyError,TypeError) as exc:
                held.append([source,str(exc)])
                op["attempts"].append(dict(invalid=True))
        if raw.get("final_frames"):
            try:
                ids=raw["final_frames"]
                prior=op["attempts"][-1] if op["attempts"] else {}
                # A synchronized pair can confirm an endpoint already shown in a
                # time-spanning successful attempt. It cannot prove a termination.
                if (raw["final"]=="success" and prior.get("result")=="success"
                        and isinstance(ids,list) and len(ids)>=2
                        and all(isinstance(i,str) and i in frames for i in ids)
                        and len({frames[i]["camera"] for i in ids})>=2
                        and all(frames[i]["time_s"]==prior["span"][1] for i in ids)
                        and any(wid+"/"+i in prior["refs"] for i in ids)):
                    end=resolve([prior["refs"][0].split("/")[-1],*ids],frames,wid)
                    end["basis"]="同刻多视角仅确认终点，前态来自同次成功执行的较早引帧"
                    end["endpoint_frames"]=ids
                else:
                    end=resolve(ids,frames,wid)
                if not bound and not intersect(end["span"],plan["H"]):
                    # A partially overlapping action may fall below the focus cutoff.
                    # Require a common observation, the same action time and an in-H start.
                    require(action in plan["actions"] and intersect(plan["actions"][action],end["span"])
                            and intersect(plan["actions"][action],plan["H"])
                            and any(not a.get("invalid") and intersect(a["span"],plan["H"])
                                    and shared_visual(a,end) for a in op["attempts"]),"终局归属不明")
                    end["basis"]="执行与 H 相交，终局和执行共享引帧且均属同一动作时段"
                end.update(final=raw["final"],termination=raw["termination"],fact=raw.get("final_fact",""))
                op["endings"].append(end)
            except (ValueError,KeyError,TypeError) as exc:
                held.append([oid,str(exc)])
        # Missing rows interrupt the predecessor chain. They cannot be silently skipped.
        barrier=False
        clean=[]
        for item in op["attempts"]:
            if item.get("invalid"):
                barrier=True
                continue
            item["barrier"]=barrier
            clean.append(item)
            barrier=False
        # Link by the actual first and last executions, not JSON array order.
        op["attempts"]=sorted(clean,key=lambda item:item["span"]) if goal_policy else clean
        operations.append(op)
    for row in obj["events"]:
        try:
            event=resolve(row["frames"],frames,wid)
            oid=wid+"/"+str(row.get("op"))
            require(oid in scope or intersect(event["span"],plan["H"]),"其他事件仅属无关扩展段")
            require(row["status"]=="confirmed","未确认的事件提议不计入")
            labels=set(row["labels"])&OTHERS
            require(labels and isinstance(row.get("fact"),str) and row["fact"].strip(),"缺少独立事件类别或物体前后证据")
            if "no_progress" in labels:
                pause=pause_evidence(oid,row,event,plan,operations)
                if pauses is not None:
                    pauses.append(pause)
                if not pause["accepted"]:
                    labels.remove("no_progress")
                    held.append([oid,pause["reason"]])
            if not labels:
                continue
            event.update(labels=sorted(labels),fact=row.get("fact",""),op=oid if row.get("op") is not None else None,retry=None)
            if isinstance(row.get("affected"),str) and row["affected"].strip():
                event["affected"]=row["affected"].strip()
            if "no_progress" in labels:
                event.update(cause=pause["cause"],duration=pause["duration"],
                             still_span=pause["effective_span"],original_still_span=pause["raw_span"])
                if len(labels)==1:
                    event["span"]=pause["effective_span"]
            other.append(event)
        except (ValueError,KeyError,TypeError) as exc:
            held.append([wid,str(exc)])
    return operations,other


def event_for(op,item,label,number=None):
    event={k:deepcopy(item[k]) for k in ["span","visual","refs","fact"]}
    event.update(op=op["ids"][0],labels=[label],retry=number)
    return event


def contradicted_restart(a,gaps):
    opposed=a.get("restart_opposed",[])
    if not opposed:
        return False
    denied={(x["arm"],x["peak"]) for x in opposed}
    if any(tuple(item) not in denied for item in a.get("restart_supported",[])):
        return False
    # A separately grounded phase can show effective contact or control
    # away from the disputed motion. A state or a repeated frame alone cannot.
    state=a.get("state",{})
    if state.get("contact")=="yes" or (state.get("control")=="yes" and state.get("follow")=="yes"):
        for p in a.get("phases",[]):
            lo,hi=p["span"]
            if (p["result"]=="success" and p.get("same_arm") and a["span"][0]<=lo<hi<=a["span"][1]
                    and not any(intersect(p["span"],x["span"]) for x in opposed)
                    and not any(intersect(p["span"],gap) for gap in gaps)):
                return False
    return True


def count(op,held,*,legacy_phase_update=False):
    """An adjustment or continuation never creates a new execution."""
    previous=None
    n=0
    times=0
    result=[]
    threshold=None
    for a in op["attempts"]:
        rel=a["relation"]
        if a.get("barrier"):
            previous=None
        if rel in ("adjustment","continuation"):
            a["exclusion"]=REL[rel]
            if previous and rel=="continuation" and a["span"][1]>previous["span"][1]:
                if not legacy_phase_update:
                    previous.setdefault("phase_refs",[]).append(a["source"])
                    if a["result"]!=previous["result"]:
                        held.append([a["source"],"阶段结果不同，无同一成功条件的有效反证，保留原执行结果"])
                        previous["phase_conflict"]=True
                    continue
                previous.setdefault("phase_result",previous["result"])
                previous.setdefault("continued_by",[]).append(a["source"])
                previous["through"]=a["span"][1]
                previous["result"]=a["result"]
            continue
        if rel=="uncertain":
            a["exclusion"]="不能确认独立执行"
            previous=None
            held.append([a["source"],a["exclusion"]])
            continue
        n+=1
        a["index"]=n
        reconsider=(rel=="repeat" and previous and previous["result"]=="failed"
                    and previous.get("state",{}).get("follow")=="no"
                    and previous.get("fact") and a.get("restart_cues") and a.get("state")
                    and not a.get("phase_conflict") and not previous.get("phase_conflict")
                    and previous["span"][1]<=a["span"][0]
                    and previous["relation"] in ("initial_attempt","retry","repeat"))
        if rel=="retry" or reconsider:
            loss=previous.get("control_loss") if previous else None
            end=max(previous["span"][1],previous.get("through",0),
                    loss["end"] if loss else 0) if previous else None
            # Releasing intentionally rules out that loss, not failure of the goal.
            failed=bool(previous and previous["result"]=="failed" and
                        ("criterion" not in op or previous.get("fact","").strip()))
            interrupted=bool(loss)  # only validated, non-planned losses reach count()

            gap=previous and any(intersect([previous["span"][1],a["span"][0]],g) for g in op.get("gaps",()))
            # A clock hole cannot link two operations. Within one already
            # identified execution sequence, a separate wrist-bracketed restart
            # with its own mapped feedback needs no measurement across the hole.
            if (gap and previous["source"].rsplit("/",1)[0]==a["source"].rsplit("/",1)[0]
                    and previous.get("fact") and a.get("restart_cues")):
                a["restart_after_gap"]=True
                gap=False
            # If broad citations overlap, only narrow the start when the
            # later execution has a separate wrist-bracketed restart after
            # the prior end. Never move a boundary based on a sign reversal.
            if (previous and end>a["span"][0]+.12 and not gap and a.get("restart_cues")
                    and previous["span"][0]<a["span"][0] and end<a["span"][1]
                    and any(end<t<a["span"][1] for t in a.get("restart_peaks",[]))
                    and not any(intersect([end,a["span"][1]],g) for g in op.get("gaps",()))):
                a["cited_span"]=a["span"][:]
                a["span"]=[end,a["span"][1]]
            ended=previous and any(f["termination"] in TERMINAL and
                                   previous["span"][1]<=f["span"][1]<=a["span"][0]
                                   for f in op["endings"])
            if contradicted_restart(a,op.get("gaps",())):
                a["exclusion"]="已标定反馈与重启动作方向相反，缺少其他独立重新执行证据"
                held.append([a["source"],a["exclusion"]])
            elif "criterion" in op and (a.get("weak_restart") or (previous and previous.get("phase_conflict"))):
                a["exclusion"]="缺少同目标重新发起证据或前次结局有冲突"
                held.append([a["source"],a["exclusion"]])
            elif not previous or ended or gap or end>a["span"][0]+.12 or not (failed or interrupted):
                a["exclusion"]=("缺少有效前次执行" if not previous else
                                "原操作已明确终止" if ended else
                                "执行之间存在物理时间缺口" if gap else
                                "前次执行尚未结束" if end>a["span"][0]+.12 else
                                "前次无明确失败或意外控制中断")
                held.append([a["source"],a["exclusion"]])
            elif (not op["goal"] or not op["object"] or op["arm"] not in ("left","right","both")
                  or op["object"].casefold() in ("unknown","uncertain","未知","不明")):
                a["exclusion"]="操作归属未确认"
                held.append([a["source"],a["exclusion"]])
            else:
                times+=1
                if reconsider:
                    a["original_relation"]=rel
                    a["relation"]="retry"
                    a["corrected_by"]="failed_then_grounded_restart"
                a["retry"]=times
                a["retry_basis"]=dict(previous=previous["source"],
                    paths=[k for k,valid in (("A",failed),("B",interrupted)) if valid],
                    reason="control_loss" if interrupted else "failed",
                    refs=loss["refs"] if interrupted else previous["refs"])
                event=event_for(op,a,"retry",times)
                if times==3:
                    threshold=event
                    event["labels"].append("operation_failure")
                result.append(event)
        previous=a
    endings=sorted(op["endings"],key=lambda x:x["span"][1])
    final=endings[-1] if endings else {}
    last=max((a["span"][1] for a in op["attempts"]),default=-1)
    terminal=False
    if final.get("termination") in TERMINAL and final.get("final")=="unfinished":
        terminal=bool(final["fact"] and final["span"][1]>=last and
                      not (previous and previous["result"]=="success" and final["span"][0]<last))
        if not terminal:
            held.append([op["ids"],"终止证据未晚于最后一次执行或存在冲突"])
    elif final.get("final")=="unfinished":
        held.append([op["ids"],"目标暂未完成，尚无明确终止证据"])
    if terminal and op.get("switch_conflict"):
        terminal=False
    if terminal and not threshold:
        result.append(event_for(op,final,"operation_failure"))
    recovered=False
    if threshold:
        third=next(a for a in op["attempts"] if a["retry"]==3)
        # Use the validated execution endpoint, including later corrections.
        # Display brackets are applied only after reconciliation.
        boundary=max(third["span"][1],third.get("through",third["span"][1]))
        def grounded(item):
            return bool(item.get("refs") and item.get("fact","").strip())
        success=next((a for a in op["attempts"] if a["result"]=="success" and grounded(a)
                      and a["index"] and (a is third or
                      (a["index"]>third["index"] and a["span"][1]>boundary))),None)
        if success:
            op["recovery"]=dict(source=success["source"],span=success["span"],
                                at_threshold=success is third)
            recovered=True
        elif final.get("final")=="success":
            if grounded(final) and final["span"][1]>boundary:
                op["recovery"]=dict(source="final",span=final["span"],at_threshold=False)
                recovered=True
            else:
                held.append([op["ids"],"终局成功证据未能证明门槛失败后恢复"])
    op.update(attempt_count=n,retries=times,threshold=bool(threshold),terminal_failure=terminal,
              recovered=recovered,final=final)
    if "criterion" in op:
        op["successful_retries"]=[a["retry"] for a in op["attempts"] if a["retry"] and a["result"]=="success"]
    return result


def reconcile(inputs,*,goal_policy=None):
    inputs=list(inputs)
    if goal_policy is None:
        goal_policy=any("changes" in obj or any("criterion" in op for op in obj.get("operations",[]))
                        for _,obj,_,_ in inputs)
    operations,extras,log,held,raw_status=[],[],[],[],{}
    invalid=[]
    checks=[]
    pauses=[]
    for wid,obj,plan,rows in inputs:
        if goal_policy:
            from .goal_evidence import validate
            obj=validate(wid,obj,plan,rows,log,held)
            if not obj["_usable"]:
                invalid.append(wid)
                held.append([wid,"无可定位的视觉分析记录"])
                continue
        ops,other=parse_window(wid,obj,plan,rows,held,goal_policy,pauses)
        if goal_policy:
            from .continuity import join_local,audit_window
            checks.extend(audit_window(wid,obj,plan,rows,ops,other))
            ops=join_local(ops,plan,log)
        raw_status[wid]=obj.get("window_status")
        if not ops and not other and not obj.get("observed_frames"):
            held.append([wid,"缺少有效观察依据"])
        if obj.get("unresolved"):
            held.append([wid,str(obj["unresolved"])])
        operations.extend(ops)
        extras.extend(other)
    if goal_policy:
        # Overlapping windows can start at the same H. Window IDs do not encode
        # whether they observed the original execution or a later restart.
        operations.sort(key=lambda o:o["attempts"][0]["span"] if o["attempts"] else [float("inf")])
    ops=combine(operations,log)
    if goal_policy:
        from .goal_evidence import reconcile_losses
        reconcile_losses(ops,extras,log,held)
        from .continuity import review_switches
        review_switches(ops,{wid:(plan,rows) for wid,_,plan,rows in inputs},log)
    events=[]
    for op in ops:
        for end in op["endings"]:
            if "basis" in end:
                log.append([op["ids"],end["basis"],end["refs"]])
        events.extend(count(op,held,legacy_phase_update=not goal_policy))
        for a in op["attempts"]:
            if a.get("corrected_by"):
                log.append([a["source"],"前次未达且无随动，腕图和反馈支持同目标独立重启",a["restart_cues"]])
            if a.get("continued_by"):
                log.append([a["source"],"连续阶段更新本次结果",a["phase_result"],a["result"],a["continued_by"]])
        if any(a["result"]=="uncertain" and a["index"] for a in op["attempts"]):
            held.append([op["ids"],"独立执行结果未确定"])
        if not op["final"] or op["final"]["final"] not in ("success","unfinished"):
            held.append([op["ids"],"操作结果缺少确认"])
    for e in extras:
        op=next((o for o in ops if e["op"] in o["ids"]),None)
        if op:
            e["op"]=op["ids"][0]
        from .continuity import identity
        def affected(item):
            return identity(item.get("affected") or (op or {}).get("object"))
        match=next((x for x in events if x["op"]==e["op"] and affected(x)==affected(e) and ratio(x["span"],e["span"])>.7
                    and (shared_visual(x,e)>=2 or max(abs(a-b) for a,b in zip(x["span"],e["span"]))<.22)),None)
        if match:
            match["labels"]=sorted(set(e["labels"]+match["labels"]))
            match["refs"]+= [f for f in e["refs"] if f not in match["refs"]]
            if e["fact"]!=match["fact"]:
                match.setdefault("also",[]).append(e["fact"])
            for key in ("cause","duration","still_span","original_still_span","recovered_from","affected"):
                if key in e:
                    match[key]=e[key]
            log.append(["合并相同事件的标签",match["refs"]])
        else:
            events.append(e)
    for wid,status in raw_status.items():
        if status=="normal" and any(any(r.startswith(wid+"/") for r in x["refs"]) for x in events):
            log.append([wid,"模型总判正常，与已核对的尝试或终局矛盾，按细项计次"])
    critical=[x for x in held if not x[1].startswith(("未采纳物理引用 ","排除合理停留 ","仅属相邻任务","无同目标归属且只在扩展段","其他事件仅属无关扩展段"))]
    # Local exclusions only affect the evidence they refer to. The business decision
    # follows surviving events, never the presence or wording of audit notes.
    status="anomaly" if events else ("technical_failure" if invalid else "normal")
    return dict(status=status,model_status=raw_status,operations=ops,events=sorted(events,key=lambda x:x["span"]),
                log=log,held=held,critical=critical,checks=checks,pauses=pauses)


def localize(result,wid,plan,frames):
    """Add optional image brackets around already counted executions. Never change labels or counts.

    For repetitive contacts, find a rapid change in cited feedback then a substantial
    counter-change between contacts. These are pointers into images, not calibrated polarity.
    Only use the brackets where the model separates executions, and only for one camera.
    """
    from .observation import WRIST
    for op in result["operations"]:
        arm=op["arm"]
        if set(op["origins"])!={wid} or arm not in WRIST or not op["retries"]:
            continue
        pics=[r for r in frames if r["camera"]==WRIST[arm]]
        if not pics:
            continue
        candidates=[(g["id"],m) for g in plan["groups"] if g["arm"]==arm
                    for m in g["members"] if m["kind"]=="gripper"]
        previous=None
        for a in op["attempts"]:
            if not a["index"]:
                continue
            options=[(cid,m) for cid,m in candidates if a["span"][0]<=m["peak"]<=a["span"][1]
                     and any(abs(m["peak"]-p[1])<.12 for p in a["physical"])]
            if not options:
                previous=None
                continue
            cid,mark=max(options,key=lambda pair:pair[1]["strength"]/max(.05,pair[1]["span"][1]-pair[1]["span"][0]))
            lower=max(a["span"][0],previous["span"][1]) if previous else a["span"][0]
            reset=[(k,m) for k,m in candidates if lower<=m["peak"]<mark["span"][0] and
                   m["delta"]*mark["delta"]<0 and m["strength"]>=.4*mark["strength"]]
            if (reset and (not previous or previous["delta"]*mark["delta"]>0)
                    and mark["strength"]>.15 and mark["span"][1]-mark["span"][0]<.4):
                rid,start=reset[0]
                first=min(pics,key=lambda r:abs(r["time_s"]-start["peak"]))
                after=next((r for r in pics if r["time_s"]>mark["span"][1]),None)
                between=[r for r in pics if mark["span"][0]<=r["time_s"]<=mark["span"][1]]
                if (after and between and first["time_s"]>=lower and after["time_s"]-mark["span"][1]<.75 and
                        abs(first["time_s"]-start["peak"])<.2 and first["time_s"]<between[0]["time_s"]):
                    a["bracket"]=dict(span=[first["time_s"],after["time_s"]],cues=[rid,cid],
                                      frames=[r["id"] for r in [first,*between,after]])
                    for e in result["events"]:
                        if e["op"] in op["ids"] and a["retry"] and e["retry"]==a["retry"]:
                            e["bracket"]=a["bracket"]
            previous=mark
        if "criterion" in op:
            # A wide initial citation may also show the next reset. Keep the raw
            # range and display only its own cited frames before the next attempt.
            sequence=[a for a in op["attempts"] if a["index"]]
            for prior,nxt in zip(sequence,sequence[1:]):
                if prior["retry"] or "bracket" in prior or "bracket" not in nxt:
                    continue
                cut=nxt["bracket"]["span"][0]
                refs=[f for f in frames if wid+"/"+f["id"] in prior["refs"] and f["time_s"]<cut]
                if prior["span"][1]>cut and len(refs)>=2 and refs[0]["time_s"]<refs[-1]["time_s"]:
                    prior["bracket"]=dict(span=[refs[0]["time_s"],refs[-1]["time_s"]],
                                          frames=[f["id"] for f in refs],cues=[])
                    result["log"].append([prior["source"],"宽引帧包含下次准备，首次定位仅取此前原引帧"])
    result["events"].sort(key=lambda e:e.get("bracket",e)["span"][0])
    return result
