import hashlib
import os

import pytest

from edc.algorithms.task_value import runtime


def resource(tmp_path, monkeypatch):
    monkeypatch.setenv('XDG_CACHE_HOME', str(tmp_path / 'cache'))
    path = tmp_path / 'weights.bin'
    path.write_bytes(b'first')
    return path


def test_reuses_unchanged_model_hash(tmp_path, monkeypatch):
    path = resource(tmp_path, monkeypatch)
    monkeypatch.setattr(runtime, '_cacheable', lambda _: True)
    expected = runtime.fingerprint(path)
    monkeypatch.setattr(runtime, 'sha256', lambda _: pytest.fail('unchanged model was rehashed'))
    assert runtime.fingerprint(path) == expected


def test_same_size_rewrite_with_restored_mtime_invalidates_hash(tmp_path, monkeypatch):
    path = resource(tmp_path, monkeypatch)
    # First emulate a stable model, then exercise the real recent-write guard.
    with monkeypatch.context() as stable:
        stable.setattr(runtime, '_cacheable', lambda _: True)
        before = runtime.cached_sha256(path)
    stat = path.stat()
    path.write_bytes(b'other')
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    after = runtime.cached_sha256(path)
    assert after != before and after == hashlib.sha256(b'other').hexdigest()


@pytest.mark.parametrize('broken', ['not-json', '[]', '{"sha256": "bad"}'])
def test_bad_cache_recomputes_hash(tmp_path, monkeypatch, broken):
    path = resource(tmp_path, monkeypatch)
    monkeypatch.setattr(runtime, '_cacheable', lambda _: True)
    expected = runtime.cached_sha256(path)
    cache = next((tmp_path / 'cache').rglob('*.json'))
    cache.write_text(broken)
    assert runtime.cached_sha256(path) == expected


def test_unwritable_cache_still_records_real_fingerprint(tmp_path, monkeypatch):
    path = resource(tmp_path, monkeypatch)
    monkeypatch.setattr(runtime, '_cacheable', lambda _: True)
    cache = tmp_path / 'cache'
    cache.write_text('a file cannot contain cache entries')
    assert runtime.cached_sha256(path) == hashlib.sha256(path.read_bytes()).hexdigest()


def test_resource_changing_during_hash_is_rejected(tmp_path, monkeypatch):
    path = resource(tmp_path, monkeypatch)
    original = runtime.sha256
    def changing(file):
        digest = original(file)
        file.write_bytes(b'replaced resource')
        return digest
    monkeypatch.setattr(runtime, 'sha256', changing)
    with pytest.raises(ValueError, match='changed while hashing'):
        runtime.cached_sha256(path)
    assert not list((tmp_path / 'cache').rglob('*.json'))
