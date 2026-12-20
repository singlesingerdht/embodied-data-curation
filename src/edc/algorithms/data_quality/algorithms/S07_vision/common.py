import hashlib
import json
from uuid import uuid4
from pathlib import Path
from time import perf_counter

ROOT=Path(__file__).resolve().parent
CAMERAS=("head_front","camera1","camera3")
CONFIG=ROOT/"config/prod"
def dump(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def read(path):
    return json.loads(path.read_bytes())


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + "." + uuid4().hex + ".tmp")
    temp.write_text(json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf8")
    temp.replace(path)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def took(start):
    return round(perf_counter() - start, 6)


def require(condition, message):
    if not condition:
        raise ValueError(message)
