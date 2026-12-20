"""Single POST per directory. Persist visible deltas and measurements, never reasoning text or auth."""
import asyncio
import base64
import json
import os
import re
import ssl
from datetime import datetime, timezone
from time import perf_counter

from .common import dump, require, save, sha, took

URL = "https://api.morouter.com/v1/chat/completions"
MODEL = "qwen3.8-27b"


def build(folder, prompt, parts, low=True):
    full = []
    for part in parts:
        if isinstance(part, str):
            item = {"type": "text", "text": part}
            full.append(item)
        else:
            file, expected = part
            data = file.read_bytes()
            digest = sha(data)
            require(digest == expected, "image changed")
            url = "data:image/" + ("png" if file.suffix == ".png" else "jpeg") + ";base64,"
            full.append(dict(type="image_url", image_url=dict(url=url + base64.b64encode(data).decode("ascii"))))
    msg = [{"role": "system", "content": prompt}, {"role": "user", "content": full}]
    req = dict(model=MODEL, stream=True, max_tokens=4096, messages=msg)
    if low:
        req["reasoning_effort"] = "low"
    return dump(req).encode("utf8")


def parse_json(content):
    body = content.strip()
    if body.startswith("```") and body.endswith("```"):
        body = re.sub(r"^```(?:json)?\s*", "", body[:-3], flags=re.I)
    def unique(pairs):
        require(len(dict(pairs)) == len(pairs), "duplicate JSON key")
        return dict(pairs)
    obj = json.loads(body, object_pairs_hook=unique)
    require(isinstance(obj, dict), "expected object")
    dump(obj)
    return obj


def consume(data, r, elapsed, visible):
    if data.strip() == "[DONE]":
        r["done"] = True
        return
    chunk = json.loads(data)
    require(isinstance(chunk, dict) and not chunk.get("error"), "stream error")
    r["chunks"] += 1
    if chunk.get("model"):
        r["returned_model"] = chunk["model"]
    usage = chunk.get("usage")
    if usage:
        r["usage"] = usage
        r["input_tokens"] = usage.get("prompt_tokens")
        r["output_tokens"] = usage.get("completion_tokens")
        r["reasoning_tokens"] = (usage.get("completion_tokens_details") or {}).get(
            "reasoning_tokens", usage.get("reasoning_tokens"))
        for key in ["cost", "total_cost"]:
            if usage.get(key) is not None:
                r["cost"] = usage[key]
    for choice in chunk.get("choices") or []:
        require(choice.get("index", 0) == 0, "multiple choices")
        delta = choice.get("delta") or {}
        if delta.get("reasoning_content") or delta.get("reasoning"):
            r.setdefault("first_reasoning_s", elapsed)
            r["reasoning_chunks"] += 1
        if delta.get("content"):
            visible.append(delta["content"])
            if delta["content"].strip():
                r.setdefault("first_visible_s", elapsed)
        if choice.get("finish_reason"):
            r["finish_reason"] = choice["finish_reason"]
            r["truncated"] |= r["finish_reason"] in ("length", "max_tokens")


def complete(r, text):
    require(r["done"] and r["finish_reason"] == "stop" and not r["truncated"], "incomplete stream")
    require(r.get("returned_model", MODEL) == MODEL, "unexpected routed model")
    return parse_json(text)


async def _post(folder, body, key, r, visible):
    start = perf_counter()
    import aiohttp
    trace = aiohttp.TraceConfig()
    async def connected(*_):
        r["connect_s"] = took(start)
    async def sending(*_):
        with (folder / "submission.json").open("x", encoding="utf8") as lock:
            lock.write(dump(dict(utc=r["utc"], sha256=r["request_sha256"])))
        r.update(attempts=1, send_start_s=took(start))
    async def sent(*_):
        r["body_dispatched_s"] = took(start)
    trace.on_connection_create_end.append(connected)
    trace.on_request_headers_sent.append(sending)
    trace.on_request_chunk_sent.append(sent)
    timeout = aiohttp.ClientTimeout(total=r["total_limit_s"], sock_connect=r["connect_limit_s"], connect=r["connect_limit_s"], sock_read=r["idle_limit_s"])
    headers = {"Authorization": "Bearer " + key, "Accept": "text/event-stream",
               "Accept-Encoding": "identity", "Content-Type": "application/json"}
    async with asyncio.timeout(r["total_limit_s"]), aiohttp.ClientSession(timeout=timeout, trace_configs=[trace],
                connector=aiohttp.TCPConnector(ssl=ssl.create_default_context()), trust_env=False) as session:
        async with session.post(URL, data=body, headers=headers, allow_redirects=False) as resp:
            r.update(http_status=resp.status, headers_s=took(start), content_type=resp.content_type,
                     request_id=resp.headers.get("x-morouter-request-id") or resp.headers.get("x-request-id"))
            if resp.status != 200 or resp.content_type != "text/event-stream":
                raise ValueError("HTTP or MIME error")
            lines = []
            async for line in resp.content:
                r.setdefault("first_chunk_s", took(start))
                s = line.decode("utf-8-sig").rstrip("\r\n")
                if s.startswith("data:"):
                    lines.append(s[5:].lstrip(" "))
                elif not s and lines:
                    consume("\n".join(lines), r, took(start), visible)
                    lines.clear()
                    if r["done"]:
                        break
            if lines and not r["done"]:
                consume("\n".join(lines), r, took(start), visible)
            r["done_s"] = took(start)


def call(folder, body, low, options=None):
    key = os.environ.get("S07_TEXT_API_KEY", "").strip()
    require(key and key.encode() not in body, "missing or unsafe credential")
    require(not (folder / "submission.json").exists(), "already submitted")
    r = dict(utc=datetime.now(timezone.utc).isoformat(), endpoint=URL, model=MODEL, attempts=0,
             reasoning_effort="low" if low else "omitted", stream=True, retries=0, max_tokens=4096,
             connect_limit_s=20, idle_limit_s=120, total_limit_s=600, request_bytes=len(body),
             request_sha256=sha(body), input_tokens=None, output_tokens=None, reasoning_tokens=None,
             cost="unknown", done=False, truncated=False, chunks=0, reasoning_chunks=0, finish_reason=None,
             status="technical_failure")
    if options:
        for k in ("connect","idle","total"):
            r[k+"_limit_s"]=options[k+"_s"]
    visible = []
    start = perf_counter()
    try:
        asyncio.run(_post(folder, body, key, r, visible))
        r["api_total_s"] = took(start)
        require(key not in "".join(visible) and key not in dump(r), "unsafe echo")
        obj = complete(r, "".join(visible))
        require(key not in dump(obj), "unsafe echo")
        save(folder / "response.json", obj)
        r["status"] = "complete"
    except Exception as exc:
        r["error"] = type(exc).__name__
    r.setdefault("api_total_s", took(start))
    if key in dump(r) or key in "".join(visible):
        r = dict(status="technical_failure", error="unsafe echo", attempts=r["attempts"])
        visible.clear()
    (folder / "visible.txt").write_text("".join(visible), encoding="utf8")
    save(folder / "receipt.json", r)
    return r
