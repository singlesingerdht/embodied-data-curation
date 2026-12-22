"""Durable one-shot batch reservations, inside one experiment-wide exclusive lock."""

from collections import Counter
from time import monotonic, time
from uuid import uuid4

from ..src.flash_queue import Schedule, effective
from ..src.flash_http import Stop, MODEL, now
from ..src.recovery import seal, read
from ..src.store import save, signature
from ..batch.decisions import require
from ..wire import accepted, checkpoint
from .codec import parse


def check(reply, meta, ep, plan, *, recover=False):
    settings = dict(
        reply,
        generation=meta["params"],
        completion_tokens=(reply.get("usage") or {}).get("completion"),
        reasoning_tokens=(reply.get("usage") or {}).get("reasoning"),
    )
    settings.setdefault("reasoning_chunks", 0)
    if accepted(reply) and effective(settings):
        return parse(meta["stage"], reply["content"], meta["tasks"], ep, plan, recover=recover)
    status = reply.get("status", "incomplete_stream")
    if reply.get("http") == 200 and reply.get("actual_model") not in (None, MODEL):
        status = "model_mismatch"
    elif accepted(reply):
        status = "unexpected_generation"
    elif status == "received":
        status = "incomplete_" + str(reply.get("finish_reason"))
    return dict(
        envelope=status,
        changes=[],
        extra=[],
        items=[dict(key=t["key"], id=t["id"], accepted=False, error=status) for t in meta["tasks"]],
    )


RECOVERY = "s10.isolated-response.v1"


def reconcile(reply, meta, ep, plan):
    """Retain strict decoder diagnostics. Only complete, signed-off responses
    are eligible for lossless parsing. A length stop has no usable rows."""
    original = check(reply, meta, ep, plan)
    out = original
    if accepted(reply) and (
        original["envelope"] == "malformed_or_truncated"
        or any(i["error"] == "foreign_or_wrong_side" for i in original["items"])
    ):
        out = check(reply, meta, ep, plan, recover=True)
        require(
            all(not a["accepted"] or a == b for a, b in zip(original["items"], out["items"], strict=True)),
            "兼容处理改动了合法回答",
        )
    err = out["envelope"]
    if err and (
        reply.get("http") == 200 and reply.get("done") is True and reply.get("actual_model") == MODEL
    ):
        status = reply.get("status")
        finish = reply.get("finish_reason")
        if (
            finish == "stop"
            and status in ("received", "unsafe_or_empty_content")
            and err != "unexpected_generation"
        ) or (finish in ("length", "max_tokens") and status in ("received", "length")):
            require(not any(i["accepted"] for i in out["items"]), "异常批次含已采纳项")
            out = dict(out, envelope=None, batch_error=err)
    if out != original:
        out = dict(out, decoder=RECOVERY, original=original)
    return out


def unusable(result):
    return bool(
        result.get("batch_error")
        or all(
            x["error"] in ("missing_id", "unexpected_fields", "invalid_choice", "invalid_identity_or_basis")
            for x in result["items"]
        )
    )


class Queue(Schedule):
    """A reservation is permanent. Inherited receipts stay in their original namespace."""

    def __init__(
        self,
        root,
        binding,
        budget,
        ep,
        plan,
        send=None,
        *,
        parent=None,
        unlock=None,
        readonly=False,
        quarantine_video_ids=False,
        resilient=False,
        prior=None,
        monitor=None,
    ):
        require(
            not prior
            or (resilient and not parent and prior.readonly and prior.rows.keys() == prior.checked.keys()),
            "旧账本不完整或仍有未返回请求",
        )
        self.resilient, self.prior, self.monitor = resilient, prior, monitor
        self.receipt_paths = {}
        self.saved_stages = {}
        self.quarantine_video_ids = quarantine_video_ids
        self.readonly = readonly
        super().__init__(root)
        self.width = self.limits["global"]
        self.binding, self.budget, self.send = binding, budget, send
        self.ep, self.source, self.parent = ep, plan, parent
        self.unlock = unlock
        self.begin = None
        self.wait_s = 0.0
        self.export_s = 0.0
        self.started = False
        self.state = "预检"
        self.book = root / "reservations.json"
        self.local = read(self.book, binding) if self.book.exists() else {}
        self.inherited = parent.rows if parent else prior.rows if prior else {}
        require(not self.inherited.keys() & self.local.keys(), "重复账本")
        self.rows = {**self.inherited, **self.local}
        require(len({r["call_id"] for r in self.rows.values()}) == len(self.rows), "调用 ID 重复")
        require({p.name for p in (root / "http").glob("*")} <= self.local.keys(), "孤立收据，停止新增请求")
        self.failures = {}
        self.issues = {}
        self.checked = {}
        self.batches = {}
        self.replies = {}
        self.sent = 0
        self.request_s = 0.0
        self.stage_s = Counter()
        self.batch_plans = {}
        if parent:
            parent.bind(root, binding)
        if prior:
            self.batches.update(prior.batches)
            self.batch_plans.update(prior.batch_plans)
            for stage in ("identity", "meaning", "video"):
                path = prior.root / (stage + "-plan.json")
                if path.exists():
                    self.saved_stages[stage] = read(path, prior.binding)
        for p in root.glob("*-plan.json"):
            for batch in read(p, binding):
                self.batches[batch["slot"]] = batch["tasks"]
                self.batch_plans[batch["slot"]] = batch
        require(self.rows.keys() <= self.batches.keys(), "账本缺对应批次计划")
        for slot, rec in self.rows.items():
            if prior and slot in self.inherited:
                m = read(prior.root / "http" / slot / "request.json", rec["key"])
                self.validate(slot, rec, m, prior.replies[slot])
                continue
            if slot in self.inherited:
                self.receipt_paths[slot] = parent.root / "http" / slot / "checked.json"
                self.record(slot, parent.replies[slot], parent.checked[slot])
                continue
            d = root / "http" / slot
            key = rec["key"]
            if not (d / "response.json").is_file():
                self.fatal = "已登记但结果未知，禁止重发 " + slot
                continue
            meta = read(d / "request.json", key)
            require(
                key == signature([binding, slot, meta])
                and signature(meta) == self.batch_plans[slot]["sha256"]
                and rec["stage"] == meta["stage"]
                and rec["questions"] == len(meta["tasks"])
                and rec["bytes"] == meta["body_bytes"]
                and rec["images"] == meta["images"],
                "请求摘要不符 " + slot,
            )
            r = read(d / "response.json", key)
            self.verify(r, rec, meta)
            self.validate(slot, rec, meta, r)
        self.reused = len(self.replies)
        self.progress()

    def __enter__(self):
        return self

    def start(self):
        if self.started:
            return
        self.started = True
        if self.unlock:
            t = monotonic()
            try:
                self.unlock()
            finally:
                self.wait_s = monotonic() - t
        self.begin = monotonic()
        self.state = "执行"
        super().__enter__()

    def __exit__(self, *args):
        if hasattr(self, "ticker"):
            super().__exit__(*args)
        self.state = (
            "停止"
            if self.fatal or args[0]
            else "待复核"
            if self.failures or self.issues or self.batches.keys() - self.checked.keys()
            else "结束"
        )
        self.progress()
        self.display("最终快照")

    def display(self, event):
        if self.begin is None and event != "最终快照":
            return
        now_s = monotonic()
        stage = {
            "identity": "身份",
            "meaning": "含义",
            "video": "发送视频",
            "prepare": "准备视频",
            "fusion": "融合",
            "export": "导出",
            "starting": "预检",
        }.get(self.stage, self.stage)
        done = sum(len(x["items"]) for k, x in self.checked.items() if self.rows[k]["stage"] == self.stage)
        valid = sum(
            i["accepted"]
            for k, x in self.checked.items()
            if self.rows[k]["stage"] == self.stage
            for i in x["items"]
        )
        n = self.known
        if self.stage not in ("video", "identity", "meaning"):
            done = valid = self.finished
        elapsed = now_s - self.begin if self.begin else 0
        counts = self.counts()
        line = (
            f"[{self.ep.id}] {stage} {done}/{n} 有效={valid} active={len(self.active)} "
            f"已返回={len(self.replies)} 通过={counts['valid']} 隔离={counts['isolated']} "
            f"未发批次={counts['unsent_batches']} 新增POST={self.sent} 运行={elapsed:.1f}s {event}"
        )
        if self.monitor:
            batches = [s for s, v in self.batch_plans.items() if s.startswith(self.stage + "-")]
            ns = sum(s in self.checked for s in batches)
            if batches:
                line += f" 批次={ns}/{len(batches)}"
            line += " | " + self.monitor.status(self, counts)
        if self.readonly:
            return
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as log:
            log.write(now() + " " + line + "\n")
        save(
            self.root / "progress.json",
            dict(
                time=now(), state=self.state, stage=self.stage, line=line, active=len(self.active), **counts
            ),
        )

    def counts(self):
        unsent = self.batches.keys() - self.rows.keys()
        unknown = {
            k
            for k in self.rows
            if k not in self.replies
            or self.replies[k].get("status")
            in ("idle_timeout", "total_timeout", "stream_interrupted", "transport_unknown")
        }
        return dict(
            reserved=len(self.rows),
            receipts=len(self.replies),
            reused=self.reused,
            inherited=len(self.inherited),
            new_dispatches=self.sent,
            unknown=sorted(unknown),
            unsent_batches=len(unsent),
            unsent=sum(len(self.batches[s]) for s in unsent),
            isolated=sum(not t["accepted"] for r in self.checked.values() for t in r["items"]),
            valid=sum(t["accepted"] for r in self.checked.values() for t in r["items"]),
        )

    def verify(self, r, rec, meta):
        require(
            r.get("call_id") == rec["call_id"] and r.get("request_sha256") == meta["body_sha256"],
            "收据请求绑定不匹配",
        )

    def progress(self):
        if self.readonly:
            return
        slots = []
        waiting = []
        success = Counter()
        for slot, ids in self.batches.items():
            if slot not in self.checked:
                waiting.extend(
                    dict(slot=slot, **t, error="结果未知" if slot in self.rows else "未发送") for t in ids
                )
        for slot, rec in self.rows.items():
            r = self.replies.get(slot, {})
            slots.append(
                dict(
                    slot=slot,
                    **{k: rec[k] for k in ("call_id", "stage", "questions", "images", "bytes", "started_at")},
                    **{
                        k: r.get(k)
                        for k in (
                            "wall_s",
                            "status",
                            "http",
                            "usage",
                            "actual_model",
                            "finished_at",
                            "finish_reason",
                        )
                    },
                )
            )
            for item in self.checked.get(slot, {}).get("items", []):
                if not item["accepted"]:
                    waiting.append(dict(slot=slot, **item))
                else:
                    success[rec["stage"]] += 1
        totals = {}
        for field in ("prompt", "completion", "total", "cached", "reasoning", "cost", "currency"):
            vs = [(v["usage"] or {}).get(field) for v in slots]
            totals[field] = (
                None
                if not vs or None in vs
                else (vs[0] if len(set(vs)) == 1 else None)
                if field == "currency"
                else sum(vs)
            )
        if not totals["currency"]:
            totals["cost"] = None
        save(
            self.root / "usage.json",
            dict(
                **self.counts(),
                slots=slots,
                totals=totals,
                validated=success,
                pending=waiting,
                rejected_extras=self.issues,
                stop=self.fatal,
                state=self.state,
                active=len(self.active),
            ),
        )

    def record(self, slot, r, result):
        self.replies[slot] = r
        self.checked[slot] = result
        if result["extra"]:
            self.issues[slot] = result["extra"]
        for item in result["items"]:
            if not item["accepted"]:
                self.failures[self.rows[slot]["stage"], item["key"]] = item["error"]
        # A named malformed row, even if alone, is local. An unusable envelope or
        # zero identifiable rows cannot be bound to the requested protocol at all.
        # The visual comparison can retain every requested ID as an isolated
        # missing row when the response envelope itself is complete. No guessing.
        local_ids = self.quarantine_video_ids and self.rows[slot]["stage"] == "video"
        if result["envelope"] or (
            not self.resilient and not local_ids and all(x["error"] == "missing_id" for x in result["items"])
        ):
            self.fatal = self.fatal or (
                "传输或批次协议不可用，禁止重发 "
                + slot
                + " "
                + str(result["envelope"] or "无可绑定 ID")
                + " HTTP "
                + str(r.get("http"))
            )
        if self.resilient:
            # Do not let arrival order turn local failures into a service error.
            # Only a run of wholly unusable envelopes/contracts trips the circuit.
            stage = self.rows[slot]["stage"]
            votes = {k: unusable(v) for k, v in self.checked.items() if self.rows[k]["stage"] == stage}
            if self.monitor:
                failed = self.monitor.protocol_fault(self.ep.id, stage, votes)
            else:
                nums = {int(k.rsplit("-", 1)[1]) for k, v in votes.items() if v}
                failed = any({n + 1, n + 2} <= nums for n in nums)
            if failed:
                self.fatal = self.fatal or "连续三个批次无法解析或绑定，停止新增请求 " + stage
        if r.get("http") == 429:
            self.width = max(1, self.width // 2)
            self.pause = max(self.pause, r.get("retry_at", time() + 10))

    def validate(self, slot, rec, meta, r):
        result = (reconcile if self.resilient else check)(r, meta, self.ep, self.source)
        path = self.root / "http" / slot / "checked.json"
        key = signature([rec["key"], signature(r)])
        if self.prior and slot in self.inherited:
            original = self.prior.checked[slot]
            key = signature([self.binding, RECOVERY, key, signature(original)])
            path = self.root / "rechecks" / (slot + ".json")
            require(original == result.get("original", result), "历史判定链不一致 " + slot)
        if self.readonly:
            require(path.exists(), "回放缺校验记录 " + slot)
        checkpoint(path, key, result)
        if self.prior and slot in self.inherited and result == original:
            path = self.prior.root / "http" / slot / "checked.json"
        self.receipt_paths[slot] = path
        self.record(slot, r, result)
        return result

    def one(self, job):
        slot, meta, body = job
        stage = meta["stage"]
        key = signature([self.binding, slot, meta])
        cid = uuid4().hex
        with self.admission(cid, stage):
            with self.cv:
                require(
                    self.started and self.begin and self.send and not self.fatal and slot not in self.rows,
                    "未启动、暂停或重复登记 " + slot,
                )
                rec = dict(
                    call_id=cid,
                    key=key,
                    stage=stage,
                    started_at=now(),
                    questions=len(meta["tasks"]),
                    images=meta["images"],
                    bytes=len(body),
                )
                self.rows[slot] = self.local[slot] = rec
                d = self.root / "http" / slot
                try:
                    seal(self.book, self.binding, self.local)
                    checkpoint(d / "request.json", key, meta)
                    self.progress()
                except Exception:
                    self.fatal = "登记或清单写入失败，停止新增请求"
                    raise
                self.sent += 1
                self.display("发送 " + slot + " " + cid)
            start = monotonic()
            try:
                r = self.send(body, cid, 1, lambda stats: self.notify(cid, stats))
            except Exception:
                with self.cv:
                    self.fatal = "发送结果未知，禁止重发 " + slot
                raise Stop(self.fatal) from None
            r.update(
                call_id=cid,
                request_sha256=meta["body_sha256"],
                finished_at=now(),
                wall_s=round(monotonic() - start, 6),
                retries=0,
                thinking_accepted="unknown",
            )
            with self.cv:
                try:
                    checkpoint(d / "response.json", key, r)
                    self.verify(r, rec, meta)
                    rec["finished_at"] = r["finished_at"]
                    seal(self.book, self.binding, self.local)
                    self.validate(slot, rec, meta, r)
                    self.progress()
                    self.display("收齐 " + slot)
                except Exception:
                    self.fatal = "收据写入或校验异常 " + slot
                    raise

    def run(self, stage, packs):
        from .resume import plan_row, verify_pack

        todo = []
        names = []
        rows = []
        for i, (meta, body) in enumerate(packs, 1):
            slot = stage + "-" + str(i)
            names.append(slot)
            row = plan_row(slot, meta)
            verify_pack(row, meta, body, self.budget)
            require(meta["stage"] == stage, "阶段错绑")
            rows.append(row)
            self.batches[slot] = row["tasks"]
            self.batch_plans[slot] = row
            if slot in self.rows:
                namespace = (self.parent or self.prior).binding if slot in self.inherited else self.binding
                require(
                    self.rows[slot]["key"] == signature([namespace, slot, meta]),
                    "恢复时输入或图片绑定变化 " + slot,
                )
            else:
                todo.append((slot, meta, body))
        require({k for k, v in self.rows.items() if v["stage"] == stage} <= set(names), "阶段请求丢失")
        if self.readonly:
            require(not todo and (self.root / (stage + "-plan.json")).is_file(), "未发批次不能只读复验")
        if stage in self.saved_stages:
            require(rows == self.saved_stages[stage], "原始批次计划、帧或顺序改变 " + stage)
        checkpoint(self.root / (stage + "-plan.json"), self.binding, rows)
        n = sum(len(self.batches[s]) for s in names)
        self.plan(self.ep.id, stage, n)
        self.progress()
        if self.fatal:
            raise Stop(self.fatal)
        if todo and self.send is not None:
            require(self.send is not None, "离线，禁止发送")
            self.start()
            t = monotonic()
            try:
                self.ordered(stage, self.one, todo)
            finally:
                elapsed = monotonic() - t
                self.request_s += elapsed
                self.stage_s[stage] += elapsed
                self.progress()
        if self.fatal:
            raise Stop(self.fatal)
        return [
            (self.receipt_paths[slot], item)
            for slot in names
            if slot in self.checked
            for item in self.checked[slot]["items"]
        ]
