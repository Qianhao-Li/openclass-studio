"""Share only pinned public model assets. Database, uploads and indexes stay private."""
from __future__ import annotations

import atexit
import hashlib
import os
import shutil
import tempfile
from pathlib import Path

_MODEL = Path("MintplexLabs/multilingual-e5-small")
_DIGESTS = {
    "config.json": "69137736cab8b8903a07fe8afaafdda25aac55415a12a55d1bffa9f581abf959",
    "tokenizer.json": "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
    "tokenizer_config.json": "a1d6bc8734a6f635dc158508bef000f8e2e5a759c7d92f984b2c86e5ff53425b",
    "onnx/model_quantized.onnx": "ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665",
}


def _verified(models: Path, *, readonly: bool) -> bool:
    for relative, expected in _DIGESTS.items():
        file = models / _MODEL / relative
        if not file.is_file() or file.resolve() != file:
            return False
        if readonly and file.stat().st_mode & 0o222:
            return False
        with file.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                return False
    return True


def _publish(source: Path, cache: Path) -> bool:
    """An incomplete download or a second writer must never replace a valid cache."""
    if cache.exists() or not all((source / _MODEL / f).is_file() for f in _DIGESTS):
        return False
    cache.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache.parent) as tmp:
        staging = Path(tmp).resolve() / "models"
        for relative in _DIGESTS:
            src = source / _MODEL / relative
            if src.resolve() != src or not src.is_file():
                return False
            dest = staging / _MODEL / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
            dest.chmod(0o444)
        if not _verified(staging, readonly=True):
            return False
        try:
            staging.rename(cache)
        except OSError:
            if cache.is_dir():
                return False
            raise
    return True


def _link(cache: Path, models: Path) -> bool:
    if not _verified(cache, readonly=True):
        return False
    # Keep directories writable only in this test. Removing the test root unlinks
    # references, never traverses shared directories. Only the four files are shared.
    for relative in _DIGESTS:
        local = models / _MODEL / relative
        local.parent.mkdir(parents=True, exist_ok=True)
        local.symlink_to(cache / _MODEL / relative)
    return True


class TestStorage:
    """One owner per pytest worker, including collection-only and failed imports."""

    def __init__(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="openclass-pytest-"))
        self.owner = os.getpid()
        atexit.register(self.close)
        (self.root / ".openclass-owner").write_text(str(self.owner), encoding="ascii")
        self.models = self.root / "anythingllm" / "models"
        self.cache = Path.home() / ".cache/openclass/pytest-models-v1"
        self.warm = False
        explicit = os.environ.get("OPENCLASS_TEST_EMBEDDING_CACHE")
        if explicit:
            source = Path(explicit).expanduser().resolve()
            if not source.is_dir():
                raise RuntimeError("OPENCLASS_TEST_EMBEDDING_CACHE must name an existing models directory")
            # Preserve custom or partial fixtures instead of overlaying another model.
            if os.name == "nt" or not _verified(source, readonly=False):
                shutil.copytree(source, self.models)
                return
            _publish(source, self.cache)
        if os.name != "nt":
            try:
                self.warm = _link(self.cache, self.models)
            except OSError:
                shutil.rmtree(self.models, ignore_errors=True)
        if explicit and not self.warm:
            shutil.copytree(source, self.models)

    def close(self) -> None:
        if self.owner != os.getpid() or not self.root.exists():
            return
        try:
            if not getattr(self, "warm", True) and os.name != "nt":
                _publish(self.models.resolve(), self.cache)
        except OSError:
            # A missing cache must not prevent test cleanup.
            pass
        finally:
            shutil.rmtree(self.root, ignore_errors=True)
