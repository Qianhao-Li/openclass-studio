"""Temporary, generation-bound reuse during one local document save."""
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy

from openclass_core.services.ridoc_v3 import read_ridoc_v3

_current = ContextVar("studio_save_read", default=None)


def generation(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


@contextmanager
def document_save_reads():
    reads = {}
    token = _current.set(reads)
    try:
        yield
    finally:
        reads.clear()
        _current.reset(token)


def read_for_save(path, owner, package, revision):
    """Caller holds the course lock and checks recovery and identity on every read."""
    reads = _current.get()
    if reads is None:
        return read_ridoc_v3(path)
    state = generation(path)
    if state[2] >= 128 * 1024:
        return read_ridoc_v3(path)
    key = (owner, package, path, revision, state)
    if key in reads:
        return deepcopy(reads[key])
    archive = read_ridoc_v3(path)
    if (archive.package.id == package and archive.revision and archive.revision.value == revision
            and generation(path) == state):
        reads.clear()
        reads[key] = deepcopy(archive)
    return archive
