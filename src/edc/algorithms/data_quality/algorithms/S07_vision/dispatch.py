"""One durable reservation per exact request, within this episode and run."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from queue import Queue, Empty
from pathlib import Path
import os
import shutil
from time import monotonic

from . import api
from .automatic import load_validated
from .common import dump,read,save,require,sha
from .joint import request
from .goal_evidence import schema

FILES=("response.json","visible.txt","receipt.json")


def exclusive(path,data):
    with path.open("x",encoding="utf8") as stream:
        stream.write(dump(data))
        stream.flush()
        os.fsync(stream.fileno())


def perform(folder,expected,cache,options):
    body=request(folder)
    require(sha(body)==expected,"输入已变化，禁止提交")
    ledger=Path(cache)/"ledger"/expected
    ledger.mkdir(parents=True,exist_ok=True)
    claim=dict(request_sha256=expected,run=folder.parents[1].name,
               episode=folder.parent.name,window=folder.name)
    if (folder/"receipt.json").exists():
        return "已有收据",None
    if (folder/"claim.json").exists() or (folder/"submission.json").exists():
        return "中断待核对",None
    if (ledger/"receipt.json").exists():
        receipt=read(ledger/"receipt.json")
        require(receipt.get("request_sha256")==expected and receipt.get("status")=="complete",
                "旧请求技术失败，未重发")
        save(folder/"reuse.json",read(ledger/"claim.json"))
        for name in FILES:
            shutil.copyfile(ledger/name,folder/name)
        save(folder/"claim.json",claim)
        load_validated(folder)
        return "已复用",None
    if (ledger/"claim.json").exists():
        raise ValueError("已占位但结果未知，未重发")
    require(os.getenv("S07_TEXT_API_KEY","").strip(),"未设置 S07_TEXT_API_KEY")
    exclusive(ledger/"claim.json",claim)
    exclusive(folder/"claim.json",claim)
    receipt=api.call(folder,body,True,options)
    # Only publish the receipt after every available response file has been copied.
    for name in FILES[:-1]:
        if (folder/name).exists():
            shutil.copyfile(folder/name,ledger/name)
    save(ledger/"receipt.json",receipt)
    if receipt.get("returned_model") and receipt["returned_model"]!=api.MODEL:
        return "模型路由异常","stop"
    if receipt.get("status")=="complete":
        try:
            schema(read(folder/"response.json"))
        except (TypeError,KeyError,ValueError,OSError):
            return "响应结构错误","stop"
    elif receipt.get("http_status")==200 and receipt.get("done") and receipt.get("finish_reason")=="stop":
        return "响应无法解析","stop"
    return ("已返回" if receipt["status"]=="complete" else "技术失败"),receipt.get("http_status")


def dispatch(root,batches,cfg,progress,preparing=None,updates=None):
    """One coordinator owns the job queue and the V1 rate/stop policy for the entire run."""
    preparing=preparing or {}
    updates=updates or Queue()
    jobs=deque()
    seen=set()
    def enqueue(ep,w):
        if (ep,w) not in seen and not (root/ep/w/"receipt.json").exists():
            jobs.append((ep,w))
        seen.add((ep,w))

    for ep,b in batches.items():
        for w in b["windows"]:
            enqueue(ep,w)
    for f in preparing:
        f.add_done_callback(updates.put)

    cap=cfg["api"]["workers"]
    active={}
    stopped=False
    limit_count=0
    until=0
    progress("判别准备",[],batches)
    with ThreadPoolExecutor(max_workers=cap) as pool:
        while preparing or active or (jobs and not stopped):
            while jobs and not stopped and len(active)<cap and monotonic()>=until:
                ep,w=jobs.popleft()
                folder=root/ep/w
                expected=batches[ep]["details"][w]["request_sha256"]
                if not os.getenv("S07_TEXT_API_KEY","").strip():
                    if not (Path(cfg["cache"])/"ledger"/expected/"claim.json").exists() and not any(
                            (folder/n).exists() for n in ("claim.json","submission.json")):
                        raise ValueError("未设置 S07_TEXT_API_KEY，未发起新请求。配置后可恢复本次运行")
                f=pool.submit(perform,folder,expected,cfg["cache"],cfg["api"])
                active[f]=(ep,w)
                f.add_done_callback(updates.put)
                progress("窗口处理中",list(active.values()),batches)
            delay=until-monotonic() if jobs and not stopped else 0
            if not preparing and not active and delay<=0:
                continue
            try:
                f=updates.get(timeout=min(3,delay) if delay>0 else 8)
            except Empty:
                phase="限流等待" if delay>0 else "准备证据" if preparing else "等待响应"
                progress(phase,list(active.values()),batches)
                continue
            if isinstance(f,tuple):
                # Immutable inference inputs were copied before the encoder finished.
                ep,w,details=f
                partial=batches.setdefault(ep,dict(windows=[],details={},preparing=True))
                partial["windows"].append(w)
                partial["details"][w]=details
                enqueue(ep,w)
                continue
            if f in preparing:
                ep=preparing.pop(f)
                batch=batches[ep]=f.result()
                for w in batch["windows"]:
                    enqueue(ep,w)
                progress("证据已备",list(active.values()),batches)
                continue
            ep,w=active.pop(f)
            try:
                state,http=f.result()
            except Exception as error:
                state="技术失败"
                http=None
                save(root/ep/w/"failure.json",dict(error=type(error).__name__,
                     detail="请核对提交记录"))
            if http==429:
                limit_count+=1
                cap=1
                until=monotonic()+30
                stopped=stopped or limit_count>=2
                state="限流，降至单并发并暂停新请求" if not stopped else "重复限流，停止提交"
            elif http=="stop":
                stopped=True
                state+="，停止提交"
            elif http in (400,401,402,403,404,413,422,502,503,504):
                stopped=True
                state=f"HTTP {http}，停止提交"
            progress(ep+"/"+w+" "+state,list(active.values()),batches)
    return stopped
