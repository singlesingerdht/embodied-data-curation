"""Content-addressed one-shot POSTs. No API configuration or credential lookup during planning."""

import hashlib
import json

from .src.coverage import require
from .src.flash_http import MODEL, BASE_URL
from .src.flash_stream import CONNECT, IDLE, TOTAL
from .src.recovery import read, seal
from .src.store import signature


def compact(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def make(stage, system, payload, maximum, frames=()):
    parts = compact(payload)
    # One byte per token is a conservative text allowance. Image tokens are a local estimate.
    estimated = 128 + len(system.encode()) + len(parts.encode())
    if frames:
        parts = [dict(type="text", text=parts)]
        for f in frames:
            label = compact({k: f[k] for k in ("id", "role", "pts", "time_base", "local")})
            parts.extend([dict(type="text", text=label), f["part"]])
            estimated += (
                64 + len(label.encode()) + max(512, ((f["width"] + 13) // 14) * ((f["height"] + 13) // 14))
            )
    messages = [dict(role="system", content=system), dict(role="user", content=parts)]
    params = dict(
        model=MODEL,
        temperature=0,
        stream=True,
        stream_options={"include_usage": True},
        enable_thinking=False,
        max_tokens=maximum,
    )
    body = compact(dict(**params, messages=messages)).encode()
    meta = dict(
        stage=stage,
        endpoint=BASE_URL + "/chat/completions",
        timeouts=[CONNECT, IDLE, TOTAL],
        params=params,
        system=system,
        input=payload,
        images=len(frames),
        estimated_input=estimated,
        frame_ids=[f["id"] for f in frames],
        wire_png=[f["wire_png"] for f in frames],
        body_bytes=len(body),
        body_sha256=hashlib.sha256(body).hexdigest(),
    )
    return meta, body


def fits(meta, limits):
    n = meta["params"]["max_tokens"]
    return (
        meta["images"] <= limits.images
        and meta["body_bytes"] <= limits.bytes
        and n <= limits.output
        and meta["estimated_input"] + n <= limits.context
    )


def checkpoint(path, key, value):
    if path.exists():
        require(signature(read(path, key)) == signature(value), "checkpoint changed " + path.name)
    else:
        seal(path, key, value)
    return read(path, key)


def accepted(row):
    return (
        row.get("status") == "received"
        and row.get("done") is True
        and row.get("http") == 200
        and row.get("finish_reason") == "stop"
        and row.get("actual_model") == MODEL
        and isinstance(row.get("content"), str)
        and row["content"].strip() != ""
    )
