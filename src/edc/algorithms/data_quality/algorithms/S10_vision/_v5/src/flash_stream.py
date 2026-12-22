"""Strict SSE framing and a bounded requests worker. No reasoning text leaves the parser."""

import codecs
import hashlib

import re
import time

import requests
from urllib3.exceptions import ReadTimeoutError

from .flash_http import BASE_URL, MODEL, Stop, config, number, retry_delay, usage
from .protocol import strict_json

CONNECT, IDLE, TOTAL = 20, 120, 600
TIMINGS = (
    "response_headers_s",
    "first_chunk_s",
    "first_reasoning_chunk_s",
    "first_content_s",
    "last_chunk_s",
)


def measured_usage(data):
    u = data.get("usage") or {}
    d = u.get("completion_tokens_details") or u.get("output_tokens_details") or {}
    result = usage(data)
    result["reasoning"] = number(d.get("reasoning_tokens", u.get("reasoning_tokens")))
    return result


def metrics():
    return dict.fromkeys(TIMINGS) | dict(
        http=None,
        actual_model=None,
        finish_reason=None,
        reasoning_chunks=0,
        chunks=0,
        done=False,
        usage=measured_usage({}),
    )


class Events:
    def __init__(self, state, key):
        self.state = state
        self.key = key
        self.decoder = codecs.getincrementaldecoder("utf-8-sig")()
        self.buf = ""
        self.data = []
        self.size = 0
        self.text = []
        self.cr = False

    def feed(self, data, elapsed):
        s = self.state
        if data:
            if s["first_chunk_s"] is None:
                s["first_chunk_s"] = elapsed
            s["last_chunk_s"] = elapsed
        for ch in self.decoder.decode(data):
            if self.cr and ch == "\n":
                self.cr = False
                continue
            self.cr = ch == "\r"
            if ch not in "\r\n":
                self.buf += ch
                if len(self.buf) > 1048576:
                    raise Stop("oversized_event")
                continue
            line, self.buf = self.buf, ""
            if not line:
                if self.data:
                    event = "\n".join(self.data)
                    self.data.clear()
                    self.size = 0
                    self.event(event, elapsed)
            elif line.startswith("data:"):
                self.size += len(line)
                if self.size > 1048576:
                    raise Stop("oversized_event")
                self.data.append(line[5:].removeprefix(" "))
            elif line.startswith("event:") and line[6:].strip() == "error":
                raise Stop("stream_error")

    def event(self, event, elapsed):
        s = self.state
        if not event.strip():
            return
        if s["done"]:
            raise Stop("data_after_done")
        if event.strip() == "[DONE]":
            s["done"] = True
            return
        doc = strict_json(event)
        if doc.get("error") or doc.get("type") == "error":
            raise Stop("stream_error")
        s["chunks"] += 1
        model = doc.get("model")
        if model:
            if model != MODEL:
                raise Stop("model_mismatch")
            s["actual_model"] = MODEL
        rid = doc.get("id")
        if isinstance(rid, str) and re.fullmatch(r"[\w./:+@-]{1,200}", rid) and self.key not in rid:
            if s.setdefault("response_id", rid) != rid:
                raise Stop("response_id_changed")
        if doc.get("usage"):
            s["usage"].update({k: v for k, v in measured_usage(doc).items() if v is not None})
        choices = doc.get("choices") or []
        if not choices:
            return
        if len(choices) != 1 or choices[0].get("index", 0) != 0:
            raise Stop("unexpected_choices")
        choice = choices[0]
        if choice.get("error"):
            raise Stop("stream_error")
        delta = choice.get("delta") or {}
        if delta.get("tool_calls") or delta.get("refusal"):
            raise Stop("unexpected_delta")
        reasoning = bool(
            delta.get("reasoning_content") or delta.get("reasoning") or delta.get("reasoning_details")
        )
        content = delta.get("content")
        finish = choice.get("finish_reason")
        if s["finish_reason"] and (content or reasoning or finish):
            raise Stop("data_after_finish")
        if reasoning:
            if not s["reasoning_chunks"]:
                s["first_reasoning_chunk_s"] = elapsed
            s["reasoning_chunks"] += 1
        if content:
            if not isinstance(content, str) or sum(map(len, self.text)) + len(content) > 20000:
                raise Stop("invalid_content")
            if content.strip() and s["first_content_s"] is None:
                s["first_content_s"] = elapsed
            self.text.append(content)
        if finish is not None:
            s["finish_reason"] = (
                finish
                if finish in ("stop", "length", "max_tokens", "content_filter", "tool_calls")
                else "other"
            )

    def finish(self):
        self.decoder.decode(b"", final=True)
        s = self.state
        if s["finish_reason"] in ("length", "max_tokens"):
            raise Stop("length")
        if not s["done"] or self.data or self.buf.strip():
            raise Stop("stream_interrupted")
        if s["finish_reason"] != "stop":
            raise Stop("missing_stop")
        if s["actual_model"] != MODEL:
            raise Stop("missing_model")
        text = "".join(self.text)
        if not text.strip() or self.key in text or re.search(r"</?think(?:ing)?>", text, re.I):
            raise Stop("unsafe_or_empty_content")
        return text


def timed_out(exc):
    while exc:
        if isinstance(exc, (requests.ReadTimeout, ReadTimeoutError, TimeoutError)):
            return True
        exc = exc.__context__
    return False


def receive(session, body, call_id, attempt, notify, clock=time.monotonic):
    """Report only timing metadata until [DONE]. The transport enforces TOTAL."""
    key = config()
    start = clock()
    s = metrics()
    wire = hashlib.sha256()
    try:
        with session.post(
            BASE_URL + "/chat/completions",
            data=body,
            headers={
                "Authorization": "Bearer " + key,
                "X-Request-ID": call_id,
                "Accept": "text/event-stream",
                "Content-Type": "application/json",
                "Accept-Encoding": "identity",
            },
            timeout=(CONNECT, IDLE),
            stream=True,
            allow_redirects=False,
            verify=True,
        ) as r:
            s.update(response_headers_s=clock() - start, http=r.status_code)
            notify(s)
            if r.status_code != 200:
                s["status"] = "http_" + str(r.status_code)
                if r.status_code == 429 or 500 <= r.status_code < 600:
                    s.update(
                        status="retryable",
                        retry_reason="HTTP " + str(r.status_code),
                        retry_at=time.time() + retry_delay(r.headers, attempt),
                    )
                if r.status_code == 413:
                    s["provider_error"] = "payload_limit"
                return s
            if r.headers.get("Content-Type", "").split(";")[0].strip().lower() != "text/event-stream":
                raise Stop("not_sse")
            parser = Events(s, key)
            sent = None
            last = -1.0
            # requests uses one byte to avoid buffering heartbeats from a non-chunked proxy.
            for block in r.iter_content(
                chunk_size=4096 if r.headers.get("Transfer-Encoding", "").lower() == "chunked" else 1
            ):
                dt = clock() - start
                if dt >= TOTAL:
                    raise Stop("total_timeout")
                if not block:
                    continue
                wire.update(block)
                parser.feed(block, dt)
                flags = (
                    s["first_chunk_s"] is not None,
                    s["first_reasoning_chunk_s"] is not None,
                    s["first_content_s"] is not None,
                )
                if flags != sent or dt - last >= 1:
                    notify(s)
                    sent, last = flags, dt
                if s["done"]:
                    break
            s.update(content=parser.finish(), response_sha256=wire.hexdigest(), status="received")
    except requests.ConnectTimeout:
        s.update(status="retryable", retry_reason="connect_timeout", retry_at=time.time() + 2**attempt)
    except requests.RequestException as exc:
        s["status"] = (
            "idle_timeout"
            if timed_out(exc)
            else ("stream_interrupted" if s["http"] == 200 else "transport_unknown")
        )
    except Stop as exc:
        s["status"] = str(exc)
    except (TypeError, ValueError, AttributeError, KeyError, OverflowError):
        s["status"] = "bad_sse"
    return s
