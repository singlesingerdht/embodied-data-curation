"""One episode, one non-blocking lock, one persistent V5 reservation ledger."""

from contextlib import contextmanager
from dataclasses import asdict
import os
from pathlib import Path
import threading

from .inputs import manifest
from ._v5.morouter.fields import BOUNDARY_VERSION
from ._v5.morouter.packing import Limits
from ._v5.morouter.protocol4 import VERSION
from ._v5.morouter.queue import Queue
from ._v5.morouter.workload import run_episode
from ._v5.src import flash_stream
from ._v5.src.adapters import manifest_adapter
from ._v5.src.flash_http import BASE_URL, MODEL, Stop, config
from ._v5.src.locations import PACKAGE, workdir
from ._v5.src.planning import make_plan
from ._v5.src.snapshot import episode_path
from ._v5.src.store import digest, load, save, signature
from ._v5.wire import checkpoint
from .results import reports


@contextmanager
def exclusive(folder):
    folder.mkdir(parents=True, exist_ok=True)
    if folder.is_symlink() or folder.resolve().parent != folder.parent.resolve():
        raise ValueError("Invalid S10 work directory")
    if any(p.is_symlink() or not p.resolve().is_relative_to(folder.resolve()) for p in folder.rglob("*")):
        raise ValueError("Linked ledger paths are not supported")
    with (folder / ".lock").open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise RuntimeError("S10 work directory is busy") from None
        token = workdir.set(folder)
        try:
            yield
        finally:
            workdir.reset(token)


def transport(body, call_id, attempt, notify):
    """Use the native SSE parser and timeouts without starting an interpreter."""
    state = flash_stream.metrics()
    done = threading.Event()
    mutex = threading.Lock()
    session = flash_stream.requests.Session()
    session.trust_env = False

    def update(row):
        with mutex:
            if not done.is_set():
                state.update(row)
                notify(row)

    def receive():
        with session:
            try:
                reply = flash_stream.receive(session, body, call_id, attempt, update)
            except Exception:
                reply = {"status": "transport_unknown"}
            with mutex:
                if not done.is_set():
                    state.update(reply)
                    done.set()

    threading.Thread(target=receive, daemon=True).start()
    if not done.wait(flash_stream.TOTAL):
        with mutex:
            done.set()
            state.update(status="total_timeout")
        session.close()
    return state


def binding(context, params, ep, spec, bindings, plan, cfg, budget):
    base = PACKAGE.parent
    code = {
        p.relative_to(base).as_posix(): digest(p)
        for p in sorted(base.rglob("*"))
        if p.is_file() and p.suffix in (".py", ".txt", ".json") and "__pycache__" not in p.parts
    }
    owner = dict(
        namespace="edc.s10.v5.adapter1",
        code=code,
        dataset=context.dataset.id,
        version=context.dataset.version,
        episode=ep.id,
        source=str(context.episode.path),
        selector=context.episode.selector,
        channels=bindings,
        inputs=ep.inputs,
        spec=spec,
        plan=signature(plan),
        params=params,
        config=cfg,
        limits=asdict(budget),
        model=MODEL,
        endpoint=BASE_URL + "/chat/completions",
        protocol=BOUNDARY_VERSION,
        visual_protocol=VERSION,
        allow_local=False,
    )
    return dict(owner, binding=signature(owner))


def execute(context, params):
    path, spec, bindings = manifest(context.episode, params)
    ep = manifest_adapter(spec, path)
    for b in bindings:
        if b["count"] and b["count"] != len(ep.segments[b["segment"]].pts):
            raise ValueError(f"Channel count differs from the complete video: {b['channel']}")
    cfg = dict(load(PACKAGE / "runtime.json"), model="")
    budget = Limits()
    plan = make_plan(ep, cfg["group_size"])
    owner = binding(context, params, ep, spec, bindings, plan, cfg, budget)
    key = owner["binding"]
    # Unknown Head time can never be supplied by an agreeing pair of wrists.
    head = any(
        r.camera == ep.primary and r.spans and r.status == "complete" and r.caption.strip()
        for r in ep.annotations.values()
    )
    offline = params["mode"] == "offline" or not head
    root = Path(context.workdir).resolve() / "v5"
    with exclusive(root):
        if digest(path) != ep.inputs[str(path)]:
            raise Stop("Manifest changed while preparing the episode")
        source = root / "owner.json"
        if source.exists():
            if signature(load(source)) != signature(owner):
                raise Stop("Changed input, code, protocol or mode. Refusing ledger reuse and redispatch.")
        elif any(p.name != ".lock" for p in root.iterdir()):
            raise Stop("Missing ledger owner. Refusing redispatch.")
        else:
            save(source, owner)
        prep = root / "prepared"
        target = prep / episode_path(ep.id) / "episode.json"
        if target.exists():
            if signature(load(target)) != signature(asdict(ep)):
                raise Stop("Prepared episode changed")
        else:
            save(target, asdict(ep))
        checkpoint(root / "plan.json", key, plan)
        f = dict(dataset_id=context.dataset.id, config=cfg, seams={})

        # Re-hash before admitting new requests. A stored owner cannot bless changed files.
        def unlock():
            for file, expected in ep.inputs.items():
                if digest(file) != expected:
                    raise Stop("Source changed during preparation")
            config()

        with Queue(
            root,
            key,
            budget,
            ep,
            plan,
            None if offline else transport,
            unlock=None if offline else unlock,
            quarantine_video_ids=True,
            resilient=not offline,
        ) as q:
            q.legacy = False
            q.legacy_fields = True
            if q.fatal:
                raise Stop(q.fatal)
            doc, _ = run_episode((prep, f, ep, plan, None), q, offline)
        return reports(ep, doc, q, head)
