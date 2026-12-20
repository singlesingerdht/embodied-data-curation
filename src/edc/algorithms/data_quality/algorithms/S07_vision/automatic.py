"""Single publication record for automatic event text, times and confidence. No manual inputs."""
from time import perf_counter
import re

from .common import read,save,require,sha,took
from .attempts import reconcile,localize,resolve,RESULT
from .api import complete

CATEGORIES={"retry":"重试","operation_failure":"操作失败","state_regression":"状态回退",
            "no_progress":"无进展","unexpected_object_change":"意外物体变化"}
STATUS={"anomaly":"检出异常","normal":"未检出异常",
        "technical_failure":"技术失败","not_sent":"未提交"}


def interval(span):
    return f"约 {span[0]:.3f}～{span[1]:.3f} 秒"


def load_validated(folder):
    receipt=read(folder/"receipt.json")
    if (folder/"prepared.json").exists():
        expected=read(folder/"prepared.json")["request_sha256"]
        require(receipt.get("request_sha256")==expected,"收据与请求不符")
        for file in ("submission.json","claim.json"):
            if (folder/file).exists():
                marker=read(folder/file)
                require(marker.get("request_sha256",marker.get("sha256"))==expected,"提交与请求不符")
    require(receipt.get("status")=="complete","接口未返回完整结果")
    reply=complete(receipt,(folder/"visible.txt").read_text(encoding="utf8"))
    require(reply==read(folder/"response.json"),"可见正文与响应不一致")
    require(isinstance(reply.get("operations"),list) and isinstance(reply.get("events",[]),list),"缺少结果数组")
    require(reply["operations"] or reply.get("events") or reply.get("observed_frames"),
            "无有效分析记录")
    plan=read(folder/"observation.json")
    frames=read(folder/"frames.json")
    require(all(sha((folder/r["file"]).read_bytes())==r["sha256"] for r in frames),"图片校验失败")
    if not reply["operations"] and not reply.get("events"):
        resolve(reply["observed_frames"],{r["id"]:r for r in frames},folder.name)
    return folder.name,reply,plan,frames


def public_text(value, fallback="—"):
    """Model wording belongs in the audit when it would imply a pending decision."""
    if not isinstance(value,str) or re.search(
            r"unknown|uncertain|待核实|无法判断|证据不足|必须人工复核|未决|待复核",value,re.I):
        return fallback
    return value


def canonical(ep,result):
    """Publish conservative outcome-level descriptions, keeping quotes in audit only."""
    events=[]
    for e in result["events"]:
        op=next((o for o in result["operations"] if e["op"] in o["ids"]),{})
        who={"left":"左臂","right":"右臂","both":"双臂"}.get(op.get("arm"),"机械臂")
        obj=public_text(op.get("object"),"")
        # A short object noun is optional. Never concatenate raw model narratives into a report.
        if not isinstance(obj,str) or not re.fullmatch(r"[\u4e00-\u9fff]{1,22}",obj) or obj in ("未知","不明"):
            obj="目标物体"
        num=e.get("retry")
        parts=[]
        if "retry" in e["labels"]:
            a=next(a for a in op["attempts"] if a["retry"]==num)
            outcome={"success":"，本次达成目标","failed":"，本次仍未达成目标","uncertain":""}[a["result"]]
            if "criterion" in op:
                from .goal_evidence import describe
                parts.append(describe(dict(op,object=obj),e))
            else:
                parts.append(f"{who}再次操作{obj}"+("，结合后续连续动作" if a.get("continued_by") else "")+outcome)
        if "operation_failure" in e["labels"]:
            if op["threshold"]:
                later=op["recovered"] and not op.get("recovery",{}).get("at_threshold")
                parts.append("同一操作已累计三次有效重试"+("，后续已恢复" if later else ""))
            if op["terminal_failure"]:
                parts.append(f"{who}对{obj}的操作已明确终止，目标未完成")
        affected=public_text(e.get("affected"),"") if e.get("affected") else obj
        if not re.fullmatch(r"[\u4e00-\u9fff]{1,22}",affected) or affected in ("未知","不明"):
            affected="受影响物体"
        if "state_regression" in e["labels"]:
            parts.append(f"{affected}先前已取得的操作进展丢失")
        if "unexpected_object_change" in e["labels"]:
            parts.append(f"{affected}发生非预期变化")
        if "no_progress" in e["labels"]:
            cause=public_text(e.get("cause"),"")
            suffix="，停滞原因为"+cause if cause and cause!="未知" and len(cause)<=32 else ""
            parts.append(f"{who}执行中连续静止 {e['duration']:.3f} 秒"+suffix)
        span=e.get("bracket",e)["span"]
        if e["labels"]==["no_progress"]:
            span=e["still_span"]
        span=[round(t,3) for t in span]
        category="、".join(v+(f"（第{num}次）" if k=="retry" else "") for k,v in CATEGORIES.items() if k in e["labels"])
        events.append(dict(episode=ep.removeprefix("episode_"),start_s=span[0],end_s=span[1],interval=interval(span),
                           category=category,description="。".join(parts)+"。",labels=e["labels"],retry=num,
                           windows=sorted({f.split("/")[0] for f in e["refs"]})))
    return sorted(events,key=lambda x:x["start_s"])


def evaluate(ep,folder,windows,write=False,*,goal_policy=False):
    """Evaluate independently so malformed results do not poison other windows."""
    good,states,errors=[],{},{}
    for wid in windows:
        sub=folder/wid
        if not (sub/"receipt.json").exists():
            states[wid]="technical_failure" if any((sub/n).exists() for n in ("submission.json","claim.json","failure.json")) else "not_sent"
            continue
        try:
            item=load_validated(sub)
            if goal_policy:
                from .goal_evidence import schema
                schema(item[1])
            local=reconcile([item],goal_policy=goal_policy)
            require(local["status"]!="technical_failure","无可定位的视觉分析记录")
            # Derive window ownership only after cross-window deduplication.
            states[wid]="normal"
            good.append(item)
        except (ValueError,KeyError,TypeError,AttributeError,IndexError,ArithmeticError,OSError) as exc:
            errors[wid]=type(exc).__name__
            if type(exc) is ValueError and str(exc) in {
                "收据与请求不符", "提交与请求不符", "接口未返回完整结果", "无可定位的视觉分析记录",
                "可见正文与响应不一致", "缺少结果数组", "无有效分析记录", "图片校验失败",
                "incomplete stream", "unexpected routed model", "no observation", "missing decision arrays",
            }:
                errors[wid] += " " + str(exc)
            states[wid]="technical_failure"
    if goal_policy:
        good.sort(key=lambda x:(x[2]["H"][0],x[0]))
    result=reconcile(good,goal_policy=goal_policy)
    for wid,reply,plan,frames in good:
        localize(result,wid,plan,frames)
    events=canonical(ep,result)
    for e in events:
        for wid in e["windows"]:
            states[wid]="anomaly"
    if events:
        status="anomaly"
    elif any(s in ("technical_failure","not_sent") for s in states.values()):
        status="technical_failure"
    else:
        status="normal"
    result.update(status=status,windows=states,errors=errors)
    attempts=[]
    for op in result["operations"]:
        for a in op["attempts"]:
            b=a.get("bracket",a)
            attempts.append(dict(source=a["source"],object=op["object"],goal=op["goal"],index=a["index"],
                                 relation=a["relation"],result=a["result"],retry=a["retry"],interval=interval(b["span"]),
                                 span=b["span"],refs=([a["source"].split("/")[0]+"/"+f for f in b["frames"]]
                                                     if "frames" in b else a["refs"]),state=a.get("state"),
                                 exclusion=a.get("exclusion"),phase_result=a.get("phase_result"),
                                 continued_by=a.get("continued_by",[]),through=a.get("through")))
    if write:
        save(folder/"events.json",events)
        save(folder/"attempts.json",attempts)
        save(folder/"audit.json",result)
    return result,events
