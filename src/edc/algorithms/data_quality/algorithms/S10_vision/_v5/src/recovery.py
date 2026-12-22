"""Sealed JSON checkpoints."""

from .store import load, save, signature


def seal(path, key, value):
    save(path, dict(key=key, digest=signature(value), value=value))


def read(path, key):
    obj = load(path)
    if obj["key"] != key or obj["digest"] != signature(obj["value"]):
        raise ValueError("changed receipt " + str(path))
    return obj["value"]
