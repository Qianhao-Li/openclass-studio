from __future__ import annotations

import hashlib
import os

import pytest

import isolated_source_models as models


@pytest.fixture
def sample(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("OPENCLASS_TEST_EMBEDDING_CACHE", raising=False)
    source = tmp_path.resolve() / "seed"
    fixture = {"config.json": b"{}", "onnx/model.onnx": b"weights"}
    monkeypatch.setattr(models, "_DIGESTS", {
        name: hashlib.sha256(data).hexdigest() for name, data in fixture.items()
    })
    for name, data in fixture.items():
        file = source / models._MODEL / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)
    return source


@pytest.mark.skipif(os.name == "nt", reason="POSIX read-only cache")
def test_shared_weights_survive_test_cleanup(sample, monkeypatch):
    monkeypatch.setenv("OPENCLASS_TEST_EMBEDDING_CACHE", str(sample))
    first = models.TestStorage()
    monkeypatch.delenv("OPENCLASS_TEST_EMBEDDING_CACHE")
    second = models.TestStorage()
    try:
        a = first.models / models._MODEL / "onnx/model.onnx"
        b = second.models / models._MODEL / "onnx/model.onnx"
        assert a.is_symlink() and b.is_symlink() and a.samefile(b)
        assert not a.stat().st_mode & 0o222
        assert not a.samefile(sample / models._MODEL / "onnx/model.onnx")
        (first.root / "openclass.sqlite3").touch()
        assert not (second.root / "openclass.sqlite3").exists()
        first.close()
        assert b.read_bytes() == b"weights"
        assert not first.root.exists()
    finally:
        first.close()
        second.close()


def test_incomplete_or_changed_download_does_not_enter_cache(sample):
    cache = sample.parent / "pool"
    file = sample / models._MODEL / "config.json"
    file.write_bytes(b"unexpected")
    assert not models._publish(sample, cache)
    file.unlink()
    assert not models._publish(sample, cache)
    assert not cache.exists()


def test_publish_once_and_ignore_unrelated_data(sample):
    cache = sample.parent / "pool"
    (sample / "not-a-model").touch()
    assert models._publish(sample, cache)
    assert not models._publish(sample, cache)
    assert not (cache / "not-a-model").exists()
    assert models._verified(cache, readonly=True)


def test_custom_fixture_keeps_private_storage(sample, monkeypatch):
    monkeypatch.setenv("OPENCLASS_TEST_EMBEDDING_CACHE", str(sample))
    file = sample / models._MODEL / "config.json"
    file.write_bytes(b"custom")
    storage = models.TestStorage()
    try:
        (storage.models / models._MODEL / "config.json").write_bytes(b"changed")
        assert file.read_bytes() == b"custom"
    finally:
        storage.close()
    assert not storage.root.exists()
