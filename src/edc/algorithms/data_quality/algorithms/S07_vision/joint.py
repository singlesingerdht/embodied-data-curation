from collections import defaultdict
from time import perf_counter
from .common import read,save,sha,require,took,dump,CONFIG
from .api import build
from .coverage import sample,coverage
from .media import CFG,decode
from .observation import intersect
from .focus import evidence_index
from .preopen import navigation,GUIDE
CFG4=read(CONFIG/"vision.json")
VIEWS={"head_front":"H","camera1":"L","camera3":"R"}
PROMPT="""按时间联合判断机器人操作，只输出紧凑JSON，不写推理过程或逐图描述。
H=Head，核对空间关系、意图、分工、目标切换、终止和整体结果。L=左腕camera1，R=右腕camera3。优先引用执行臂连续腕图核对接触、控制、随动与脱离，遮挡时结合另一有效视角及物理事实。腕图粗对齐。末尾FLORA的A提示意图，D提示时间，可错，画面优先。
C表列出物理变化及对应镜头前/中/后F号，图旁如C1前。指令仅为意图，反馈开/合指正在张开/闭合，不等于到位、抓住或失控；稳仅指该段无明显响应，未知不猜正负。已标定方向直接使用，无需重判。缺口不补算，冲突核对延迟、对齐、遮挡、视角与标定，记conflicts，不覆盖反馈。
按实际对象实例、直接目标和可见达标条件分operation，三项和执行臂未变则跨标注沿用短名。区分工具和受影响对象。双臂分主辅或共同操作，扶稳与等待不套用另一臂结果。持握看对象是否受控随动、控制能否维持；推拉旋转等按接触是否实现预期作用判断，不要求夹持或全程同步。只判可见操作，不推测产品质量、材料内部变化或工艺效果。
逐段对照反向变化对、中断、折返和重新接近前后。区分未建立控制、持续调整、主动换握交接、完成后释放和意外中断。夹爪不动也可能先控制后相对滑脱，引用中断前后帧。出画、遮挡、相机运动或稀疏帧不能单独证明失控。失控后张开不抹去先前失控。
一次独立发起为一个attempt，连续阶段不拆次。前次未达已结束（可主动松开再定位），或曾有效控制后意外中断，随后同目标独立重新获取或执行才是retry。前次达标后正常多轮是repeat。保持控制微调、复位、换握与交接不计。逐次记录重启，核对changes归属，勿共用前次变化、按开合计次或合成一次成功。执行达标、整体终局与终止分开，进行中或窗口结束不等于失败，恢复不删除此前异常。边界可近似，不计总数。
独立核对机器人行为、对象变化和操作结果。主动释放可同时发生非预期变化，包括影响另一对象。同帧可支持多事实。核实受影响对象前后状态、直接预期及正常解释。正常放置、卸载、交接或移动本身不是异常。非预期改变含意外脱离列unexpected_object_change。state_regression须可见已获进展非预期丢失，排除回程、松开、调整、复位与阶段切换。
逐条核对静止表含候选外。no_progress仅限有待推进任务的执行臂连续静止严格超过3秒且受阻或无合理解释。排除开始前、完成后、等待前置、协作、扶稳与要求保持。移动中受阻只记疑问。证据不足记unresolved，不影响独立事件。
顶层operations,changes,events,unresolved,conflicts均为数组。frames类字段只引提供的F号，至少两个跨时刻，升序覆盖前后。无操作和事件时附observed_frames。
operations项 {id,arm:left/right/both,object,action_id:A编号或null,goal,criterion,attempts,final:success/unfinished/uncertain,termination:ended/abandoned/switched/ongoing/uncertain,final_frames,final_fact:终局及终止依据}。明确终止且未完成用unfinished与ended/abandoned/switched，不猜放弃。
attempts项 {id,relation:initial_attempt/retry/repeat/uncertain,result:success/failed/uncertain,frames,cues:[C编号],state:{control:yes/no/unknown,follow:yes/no/unknown,release:intentional/unexpected/none/unknown},fact:可见前后变化}。control为本次曾有效控制，follow为末段随动，release为控制结束方式。result只答本次criterion。必要时附phases:[{name,result,frames}]。后续明确推翻同次达标用refuted，失控破坏同一持续条件用lost，附correction:{attempt:本次id,criterion:原条件原文,why:refuted/lost,result:failed,frames,fact}，引跨越中断的帧。不同目标或不明不改写。
changes项 {cues:[C编号],meaning:首次/重新执行/微调/换握/主动释放/意外失控/连续/不明}，覆盖显著反馈，必要时附motion:open/close/cycle/unchanged/unknown。
events仅列上述三类独立异常，每项 {op:操作id或null,labels:数组,status:confirmed,frames,fact:前后变化及为何非预期}。同一事实多标签，独立变化分列。物体变化附affected:对象短名,effect:unexpected，二者描述对象后果而非松开意图。无进展另给still_id,pause_context:blocked/unexplained,cause。"""


def cue_table(plan,rows,cov=None):
    table=[]
    for g,c in zip(plan["groups"],coverage(plan,rows) if cov is None else cov):
        axes=defaultdict(float)
        for m in g["members"]:
            axes["反馈" if m["kind"]=="gripper" else "指令"]+=m["delta"]
        types=[f"{k}{v:+.3f}" for k,v in axes.items()]+[m[1] for m in g["motion"]]
        fact=g.get("grip")
        if fact:
            words={"opening":"开","closing":"合","stable":"稳","unknown":"方向未知"}
            other={"gap":"缺口","missing":"缺失","ambiguous":"不明"}
            types=[]
            if fact["command"]:
                types.append("令"+words[fact["command"]])
            status=other.get(fact["feedback"],words[fact["actual"]])
            if fact["feedback"]=="changed" and fact["actual"]=="unknown":
                status="已变方向未知"
            types.append("反馈"+status)
            types.extend(m[1] for m in g["motion"])
        strong=any(m["kind"]=="gripper" and abs(m["delta"])>=2*m["threshold"]
                   and m["strength"]>=.12 for m in g["members"])
        grade="强反馈" if strong else ("测得" if "反馈" in axes else "辅助")
        stages=[c[k] for k in ("before","during","after")]
        if c["missing"]:
            grade+="缺帧"
        table.append([g["id"],g["arm"],*[round(t,3) for t in g["span"]],types,grade,VIEWS[c["camera"]],*stages])
    return table


def handover(prev,plan,actions):
    a=prev["clips"]["head_front"]["last_s"]
    b=plan["clips"]["head_front"]["first_s"]
    if not 0<b-a<=CFG4["bridge_limit_s"]:
        return False
    # Only brief gaps with a segment crossing both shores and ongoing activity.
    return (any(v[0]<=b and v[1]>=b and v[0]<b-.5 and v[0]<=a+1 for v in actions.values())
            and any(g["peak"]>=a-8 for g in prev["groups"]))


def bridge(folder,plan,rows,previous,obs,stats,videos,video):
    prevdir,prev,prior_rows=previous
    if not handover(prev,plan,obs.actions):
        return rows
    last=next(f for f in reversed(prior_rows) if f["camera"]=="head_front")
    a,b=last["time_s"],plan["clips"]["head_front"]["first_s"]
    count=CFG4["bridge_slots"]
    protected={i for x in coverage(plan,rows) for k in ("before","during","after") for i in x[k]}
    head=[f for f in rows if f["camera"]=="head_front"]
    drop=[]
    for _ in range(count):
        candidates=[(head[i+1]["time_s"]-head[i-1]["time_s"],i) for i in range(1,len(head)-1)
                    if head[i]["id"] not in protected and head[i]["reasons"]==["overview"]]
        if not candidates or min(candidates)[0]>3.0:
            return rows
        drop.append(head.pop(min(candidates)[1]))
    t=perf_counter()
    # Only decode the missing prefix. Verify the common boundary by its original PTS.
    frames,ts,meta=decode("head_front",(a,b),videos)
    tail,original=video
    if frames[-1].pts==tail[0].pts:
        frames.extend(tail[1:])
        ts.extend(float((f.pts-meta["start_pts"])*f.time_base) for f in tail[1:])
        meta.update(last_s=original["last_s"],frames=len(frames))
    else:
        frames,ts,meta=decode("head_front",(a,plan["context"][1]),videos)
    stats["video_read_s"]+=took(t)
    t=perf_counter()
    picks=[[a+(b-a)*i/count,"bridge"] for i in range(1,count)]
    added=sample("head_front",picks,frames,ts,meta,{})
    stats["extract_s"]+=took(t)
    t=perf_counter()
    incoming=[(dict(last,reasons=["adjacent"]), (prevdir/last["file"]).read_bytes())]
    from io import BytesIO
    for f,img in added:
        buf=BytesIO()
        img.save(buf,format="JPEG",quality=CFG["jpeg_quality"],subsampling=2)
        incoming.append((f,buf.getvalue()))
    incoming.extend((f,(folder/f["file"]).read_bytes()) for f in rows if f not in drop)
    require(len(incoming)==len(rows),"bridge budget")
    output=[]
    for i,(f,raw) in enumerate(sorted(incoming,key=lambda v:(v[0]["time_s"],v[0]["camera"])),1):
        fid=f"F{i:02d}"
        entry=dict(f,id=fid,uid=folder.name+"/"+fid,file=fid+".jpg",sha256=sha(raw),bytes=len(raw))
        (folder/entry["file"]).write_bytes(raw)
        output.append(entry)
    plan["bridge"]=dict(source=prevdir.name+"/"+last["id"],interval=[a,b],replaced=[d["time_s"] for d in drop],
                        visual_only=True,original_context=plan["context"][:])
    plan["context"][0]=a
    plan["clips"]["head_front"]=meta
    plan["gaps"]=[[max(x,a),min(y,plan["context"][1])] for x,y in obs.gaps if intersect([x,y],plan["context"])]
    stats["extract_s"]+=took(t)
    video[:]=[frames,meta]
    return output


def request(folder,plan=None,rows=None,links=None):
    if plan is None:
        plan=read(folder/"observation.json")
        rows=read(folder/"frames.json")
        links=cue_table(plan,rows)
    role=defaultdict(list)
    for item in links:
        for tag,ids in zip(("前","中","后"),item[-3:]):
            for i in ids:
                role[i].append(item[0]+tag)
    context=dict(观察秒=plan["context"],候选秒=plan["H"],物理缺口=[[round(x,3),round(y,3)] for x,y in plan["gaps"]],
                 静止={k:{n:v[n] for n in ("arm","span","duration")} for k,v in plan["still"].items() if v["duration"]>3},
                 C列="编号 臂 起 止 变化 信度 镜头 前帧 中帧 后帧",C=links)
    pairs,pauses=evidence_index(plan,rows)
    if pairs:
        context["反向变化对_两C及间隔腕帧和主帧"]=pairs
    if pauses:
        context["静止引帧_主视角起中末及对应腕部中段"]=pauses
    if "bridge" in plan:
        context["仅视频衔接"]=plan["bridge"]["interval"]
    chains=navigation(plan,rows)
    if chains:
        context["开合前后_臂及两C及有序腕帧"]=[[arm,k,j,[r["id"] for r in seq]] for arm,k,j,seq in chains]
        context["局部核对"]=GUIDE
    parts=[dump(context)]
    for f in rows:
        parts.extend([f'{f["id"]} {VIEWS[f["camera"]]} {f["time_s"]:.3f}s '+",".join(role[f["id"]]),
                      (folder/f["file"],f["sha256"])])
    parts.append("低优先级参考，可能错误。"+dump(dict(A=plan["actions"],D=plan["dense_times"])))
    return build(folder,PROMPT,parts,True)
