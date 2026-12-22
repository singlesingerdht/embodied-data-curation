import secrets
from ..src.store import signature
from .decisions import require


def frame_key(f, rgb):
    return signature(
        [
            f["episode_id"],
            f["original_video_id"],
            f["video_sha256"],
            f["camera_id"],
            f["pts"],
            f["time_base"],
            rgb,
            f["image_hash"],
        ]
    )


def codebook(pool):
    keys = [k for k, v in pool.items() if v["footer"]]
    require(len(keys) <= 10000, "visual code pool exhausted")
    return dict(zip(keys, secrets.SystemRandom().sample([f"{i:04}" for i in range(10000)], len(keys))))
