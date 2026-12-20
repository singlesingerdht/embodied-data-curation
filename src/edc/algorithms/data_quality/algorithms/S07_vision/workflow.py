"""Run one immutable input snapshot in a single EDC artifact directory."""
from contextlib import contextmanager
import os

from .common import dump, read, save, sha
from .dataset import bind, check, InputError, validate_media
from .dispatch import dispatch
from .prepare import prepare_episode, revision
from .report import summarize


@contextmanager
def locked(root):
    # The OS releases the reservation even on interruption. Claims remain durable.
    with (root / ".lock").open("a+b") as f:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def execute(context):
    episode = context.episode
    root = context.workdir.resolve()
    check(not any(path.is_symlink() or not path.resolve().is_relative_to(root)
                  for path in root.rglob("*")), "证据目录包含外部链接")
    with locked(root):
        units, bindings, polarity = bind(episode)
        count = bindings[0]["count"]
        if context.dataset is not None:
            check(not any(other.id != episode.id and other.path == episode.path
                          for other in context.dataset.iter_episodes()), "多个 episode 指向同一 MCAP")
        try:
            validate_media(units, count)
        except InputError:
            raise
        except (KeyError, TypeError, ValueError, OSError, IndexError) as exc:
            raise InputError("三路视频、Annotation 或 Dense 内容无效") from exc
        snapshot = dict(episode_id=episode.id, source=episode.path.name, selector=episode.selector,
                        source_identity=sha(str(episode.path).encode()),
                        bindings=bindings, gripper_polarity=polarity, revision=revision(),
                        parts=[dict(unit=u["name"], first_frame=u["first_frame"], offset_s=u["offset"],
                                    hash=u["hash"], frame_count=len(u["indices"])) for u in units])
        snapshot["fingerprint"] = sha(dump(snapshot).encode())
        identity = root / "mapping.json"
        if identity.exists():
            check(read(identity) == snapshot, "工作目录的来源、参数或版本不符，禁止复用")
        else:
            check(not (root / "native").exists() and not (root / "cache").exists(),
                  "缺失原始来源摘要，禁止恢复")
            save(identity, snapshot)
        cfg = dict(cache=root / "cache", gripper_polarity=polarity,
                   api=dict(workers=4, connect_s=20, idle_s=120, total_s=600))
        try:
            batch = prepare_episode(cfg, units, root / "native")
        except ValueError as exc:
            if str(exc) == "主画面与 MCAP 无有效时钟映射":
                raise InputError(str(exc)) from exc
            raise
        # Validate the declared 1:1 export against endpoints used by the native
        # clock fit. Never infer source indices from FPS or bridge clock holes.
        stamps = episode.raw(bindings[0]["channel"]).acquisition_timestamps_ns
        for unit in units:
            mapping = root / "native" / "sources" / unit["name"] / "mapping.json"
            if not mapping.exists():  # No candidate in this part.
                continue
            for start, end, lo, hi, *_ in read(mapping)["clock"]["segments"]:
                for native, second in ((start, lo), (end, hi)):
                    index = unit["reference_ns"].get(round(second * 10**9))
                    check(index is not None and stamps[index] == int(native),
                          "分段 first_frame 与原始头部帧映射冲突")
        # Keep the original reservation, receipt and stop policies. Never dispatch
        # until all parts are prepared and their frame identities are known.
        reason = ""
        try:
            dispatch(root, {"native": batch}, cfg, lambda *_: None)
        except Exception as exc:
            reason = ("未配置 S07_TEXT_API_KEY，未发送新请求" if str(exc).startswith("未设置 S07_TEXT_API_KEY")
                      else f"提交中断（{type(exc).__name__}）")
        return summarize(root, episode.id, batch, units, count, reason)
