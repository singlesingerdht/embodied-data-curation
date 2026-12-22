"""Process-wide admission, independent logical questions and atomically sealed HTTP attempts."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from collections import Counter, defaultdict
import os
import threading
from contextvars import copy_context
import time
from uuid import uuid4

from .flash_http import Stop, now

from .store import save

DEFAULT = {"identity": 4, "meaning": 4, "video": 2, "global": 4}


class Deferred(Stop):
    pass


def settings():
    cfg = {k: int(os.getenv("S10_" + k.upper() + "_CONCURRENCY", v)) for k, v in DEFAULT.items()}
    if any(not 1 <= cfg[k] <= DEFAULT[k] for k in cfg):
        raise Stop("concurrency outside tested limits")
    return cfg


class Schedule:
    def __init__(self, root, limits=None):
        self.root = root
        self.limits = limits or settings()
        self.width = 1
        self.ack = set()
        self.keys = defaultdict(threading.Lock)
        self.media = threading.Lock()
        self.cv = threading.Condition()
        self.active = {}
        self.pause = 0.0
        self.total = Counter()
        self.stage = "starting"
        self.episode = "probe"
        self.known = self.finished = 0
        self.begin = time.monotonic()
        self.fatal = False
        self.last_video_error = None
        self.closed = threading.Event()
        self.log_path = root / "logs" / (uuid4().hex + ".log")

    def __enter__(self):
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.ticker = threading.Thread(target=copy_context().run, args=(self.tick,), daemon=True)
        self.ticker.start()
        return self

    def __exit__(self, *args):
        self.closed.set()
        self.ticker.join()

    def tick(self):
        while not self.closed.wait(15):
            with self.cv:
                self.display("heartbeat")

    def plan(self, episode, stage, n):
        with self.cv:
            self.episode, self.stage, self.known, self.finished = episode, stage, n, 0
            self.display("start")

    def display(self, event):
        t = time.monotonic()
        a = self.total
        avg = a["seconds"] / a["n"] if a["n"] else None
        remaining = max(0, self.known - self.finished)
        width = min(self.width, self.limits["global"], self.limits.get(self.stage, 1))
        eta = f"{avg * remaining / width:.1f}s" if avg is not None else "?"
        mean = f"{avg:.2f}s" if avg is not None else "?"

        def token(k):
            return str(a[k]) + ("+" if a[k + "-missing"] else "") if a[k + "-known"] else "?"

        line = (
            f"[{self.episode}] {self.stage} {self.finished}/{self.known} pending={remaining} active={len(self.active)} "
            f"elapsed={t - self.begin:.0f}s avg={mean} ETA(stage)={eta} video={'?' if self.stage != 'video' else self.known} "
            f"in={token('prompt')} out={token('completion')} errors={a['errors']} timeouts={a['timeouts']} {event}"
        )
        for cid, rec in self.active.items():
            dt = t - rec["t"]
            marks = "".join(
                "Y" if rec.get(k) is not None else "-"
                for k in ["response_headers_s", "first_chunk_s", "first_content_s"]
            )
            last = rec.get("last_chunk_s")
            gap = f"{max(0, dt - last):.1f}s" if last is not None else "?"
            line += f" | {cid[:7]} {dt:.1f}s HSC={marks} last={gap}"
        print(line, flush=True)
        with self.log_path.open("a", encoding="utf-8") as log:
            log.write(now() + " " + line + "\n")
        save(self.root / "progress.json", dict(time=now(), line=line, counters=dict(a)))

    @contextmanager
    def admission(self, cid, stage):
        with self.cv:
            while True:
                if self.fatal:
                    raise Stop(self.fatal if isinstance(self.fatal, str) else "run suspended")
                wait = self.pause - time.time()
                if wait > 120:
                    raise Deferred("long shared backoff")
                limit = min(self.limits["global"], self.width)
                if (
                    wait <= 0
                    and len(self.active) < limit
                    and sum(x["stage"] == stage for x in self.active.values()) < self.limits[stage]
                ):
                    self.active[cid] = dict(t=time.monotonic(), stage=stage)
                    break
                self.cv.wait(max(0.01, wait) if wait > 0 else None)
        try:
            yield
        finally:
            with self.cv:
                self.active.pop(cid, None)
                self.cv.notify_all()

    def notify(self, cid, s):
        with self.cv:
            self.active[cid].update(
                {
                    k: s.get(k)
                    for k in ("response_headers_s", "first_chunk_s", "first_content_s", "last_chunk_s")
                }
            )

    def done(self, row):
        with self.cv:
            a = self.total
            a["seconds"] += row["wall_s"]
            a["n"] += 1
            a["errors"] += int(row["status"] != "ok")
            a["timeouts"] += int("timeout" in row["status"] or row.get("retry_reason") == "connect_timeout")
            for k in ["prompt", "completion"]:
                v = row.get("usage", {}).get(k)
                a[k] += v or 0
                a[k + "-known"] += int(v is not None)
                a[k + "-missing"] += int(v is None)
            if row["status"] == "retryable":
                self.pause = max(self.pause, row["retry_at"])
            else:
                self.finished += int(row["status"] == "ok")
            self.display(row["call_id"][:8] + " " + row["status"])

    def ordered(self, stage, fn, items):
        items = list(items)
        errors = []
        values = []
        with ThreadPoolExecutor(
            max_workers=min(self.limits[stage], self.width, self.limits["global"])
        ) as pool:
            futures = [pool.submit(copy_context().run, fn, item) for item in items]
            for future in futures:
                try:
                    values.append(future.result())
                except Deferred as exc:
                    errors.append(exc)
        if errors:
            raise errors[0]
        return values


def effective(r):
    """Evidence against requested settings blocks admission. Missing usage stays unknown."""
    params = r["generation"]
    if r.get("completion_tokens") is not None and r["completion_tokens"] > params["max_tokens"]:
        return False
    if params.get("enable_thinking") is False or params.get("reasoning_effort") == "none":
        return not r["reasoning_chunks"] and not r.get("reasoning_tokens")
    return True
