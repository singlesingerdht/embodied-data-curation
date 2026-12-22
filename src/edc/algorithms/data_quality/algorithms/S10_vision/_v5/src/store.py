"""Private artifacts, deterministic bindings and atomic checkpoints."""

import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4

from .locations import workdir, locate


def load(path):
    return json.loads(locate(path).read_bytes())


def digest(path):
    with locate(path).open("rb") as f:
        h = hashlib.sha256()
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
        return h.hexdigest()


def signature(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    ).hexdigest()


def write(path, data):
    path = Path(path)
    path.resolve().relative_to(workdir.get())
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name("." + uuid4().hex)
    with temp.open("xb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    # Windows may deny a replace while another reader briefly holds the file.
    import time

    for delay in (0.01, 0.03, 0.1, None):
        try:
            os.replace(temp, path)
            break
        except PermissionError:
            if os.name != "nt" or delay is None:
                raise
            time.sleep(delay)


def save(path, value):
    write(
        path, (json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n").encode()
    )


def unique_map(items, key):
    out = {}
    for item in items:
        k = key(item)
        if not isinstance(k, str) or not k.strip() or k in out:
            raise ValueError("empty or duplicate identifier " + repr(k))
        out[k] = item
    return out
