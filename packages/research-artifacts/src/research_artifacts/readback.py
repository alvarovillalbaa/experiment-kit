"""Read bounded local artifact bytes without reopening the verified file."""

from io import BytesIO
import os

from .local import ArtifactError, ArtifactRef, _local_path, _open_regular, _require_bytes, _verify


def _validate(reference, max_bytes):
    if os.name != "posix":
        raise NotImplementedError("local artifact readback requires POSIX")
    if type(reference) is not ArtifactRef:
        raise ArtifactError("reference must be an ArtifactRef")
    _require_bytes(max_bytes, "max_bytes")


def _read(path, reference, max_bytes, *, dir_fd=None):
    with _open_regular(path, dir_fd=dir_fd) as stream, BytesIO() as payload:
        _verify(stream, reference, max_bytes, copy_to=payload)
        return payload.getvalue()


def read_local(source, reference: ArtifactRef, *, max_bytes: int) -> bytes:
    """Verify an explicitly selected source file and return its exact bytes."""
    _validate(reference, max_bytes)
    return _read(_local_path(source, "source"), reference, max_bytes)


def read_cached(cache_dir, reference: ArtifactRef, *, max_bytes: int) -> bytes:
    """Return exactly the verified bytes from one cache read, without a source path."""
    _validate(reference, max_bytes)
    cache_path = _local_path(cache_dir, "cache_dir")
    cache_fd = os.open(cache_path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        return _read(reference.sha256, reference, max_bytes, dir_fd=cache_fd)
    finally:
        os.close(cache_fd)
