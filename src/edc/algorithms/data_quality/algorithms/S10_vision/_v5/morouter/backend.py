from ..src import engine
from ..batch.decisions import require
from ..wire import checkpoint
from .admission import equivalent
from .packing import register, texts


class Collect(Exception):
    """Suspend just this native evaluation pass until all independent cards are available."""


class Backend:
    deferred_errors = (Collect,)

    def __init__(self, q, ep, plan, cfg):
        self.q, self.ep, self.source, self.cfg = q, ep, plan, cfg
        self.schedule = self
        self.media = q.media
        self.cache = {}
        self.pool = {}
        self.tasks = []
        self.pending = {}
        self.packs = []
        self.held = []
        self.relations = {}

    @property
    def fatal(self):
        return self.q.fatal

    def plan(self, eid, stage, n):
        self.stage = stage
        self.specs = []
        self.index = 0

    def api_request(self, out, logical, binding, build, infer, validate, limit=2):
        expected = getattr(self, "media_binding", self.q.binding) if self.stage == "video" else self.q.binding
        require(
            out == self.q.root and binding == expected and logical[:2] == [self.ep.id, self.stage],
            "请求作用域不匹配",
        )
        spec, args = build(None)
        if self.stage == "video":
            register(self.pool, self.tasks, logical, spec, args[2])
            raise Collect()
        keys = spec["keys"]
        if not all((self.stage, k) in self.cache for k in keys):
            if getattr(self, "modern", False):
                from .packing import text_batches

                self.specs.extend(text_batches(spec, self.index, self.q.budget))
            else:
                self.specs.append(texts(spec, self.index, self.q.budget))
            self.index += len(keys)
            raise Collect()
        batch = [self.cache[self.stage, k] for k in keys]
        paths = {p for p, _ in batch}
        # A partially quarantined batch can be traversed across its old boundary on replay.
        path = next(iter(paths)) if len(paths) == 1 else out / (self.stage + "-plan.json")
        raw = dict(answers=[dict(word=v) for _, v in batch])
        return dict(ok=True, value=validate(raw, spec), folder=str(path), errors=[])

    def classify(self):
        # Stage membership, ordering, SAME gating and semantic votes all belong to engine.resolved.
        done = set()
        while True:
            migration = dict(relations={k: dict(resolved=v) for k, v in self.pending.items()})
            try:
                rel = engine.resolved(
                    self.ep,
                    self.source,
                    migration,
                    self.q.root,
                    self.q.binding,
                    self,
                    self.cfg["text_batch_size"],
                    False,
                )
                break
            except Collect:
                stage = self.stage
                require(stage not in done and self.specs, "阶段重复")
                done.add(stage)
                items = self.q.run(stage, self.specs)
                for path, row in items:
                    key = row["key"]
                    if row["accepted"]:
                        self.cache[stage, key] = (path, row["value"])
                    else:
                        self.pending[key] = dict(
                            identity=self.cache.get(("identity", key), (None, None))[1],
                            relation="PENDING",
                            basis="technical_unverified",
                            field=stage,
                            error=row["error"],
                        )
                if getattr(self, "modern", False):
                    require(len(items) == self.index, "收据不完整，停止发送")
                    if all(i.get("value") == "UNKNOWN" for _, i in items):
                        self.q.issues[stage] = "整阶段未决，暂停发图"
                else:
                    require(
                        not all(i.get("value") == "UNKNOWN" for _, i in items), "整阶段 UNKNOWN，暂停发图"
                    )
        if getattr(self, "modern", False):
            # engine.resolved uses the same spelling for identity and the combined
            # verdict. A model-backed merge must be backed by both receipts.
            for key, r in rel.items():
                if r["relation"] != "SAME" or key in self.pending:
                    continue
                require(
                    self.cache.get(("identity", key), (None, None))[1] == "SAME"
                    and self.cache.get(("meaning", key), (None, None))[1] == "AGREE",
                    "同次操作缺少独立的含义判定",
                )
        checkpoint(self.q.root / "relations.json", self.q.binding, rel)
        self.relations = rel
        if not self.q.legacy:
            self.held = [
                k
                for k, r in rel.items()
                if r["relation"] == "SAME"
                and not equivalent(*(self.source["atoms"][i] for i in self.source["edges"][k]["atoms"]))
            ]
        if self.q.parent:
            require(rel == self.q.parent.relations, "派生关系与旧文本不符")
        if getattr(self, "modern", False):
            return rel
        require(
            not rel or not all(r["relation"] == "UNRESOLVED" for r in rel.values()), "全部关系未决，暂停发图"
        )
        return rel
