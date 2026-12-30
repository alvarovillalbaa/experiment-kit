"""Bounded local-file materialization into a content-addressed cache."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import os
import re
import stat
from uuid import uuid4

_CHUNK_BYTES = 64 * 1024
_RECEIPT_VERSION = "research-artifacts.local-materialization/v1"
_URI_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")


class ArtifactError(ValueError):
    """The reference, local path or observed artifact violates the contract."""


def _require_bytes(value, name):
    if type(value) is not int or value < 0:
        raise ArtifactError(f"{name} must be a nonnegative integer")


@dataclass(frozen=True)
class ArtifactRef:
    """Expected raw-byte identity for the local materialization v1 contract."""

    sha256: str
    size_bytes: int | None = None

    def __post_init__(self):
        if type(self.sha256) is not str or re.fullmatch("[0-9a-f]{64}", self.sha256) is None:
            raise ArtifactError("expected a lowercase SHA-256 digest")
        if self.size_bytes is not None:
            _require_bytes(self.size_bytes, "size_bytes")


def _local_path(value, label):
    path = os.fspath(value)
    if not isinstance(path, str) or not path or "\x00" in path or _URI_SCHEME.match(path):
        raise ArtifactError(f"{label} must be a nonempty local filesystem path")
    return Path(path).absolute()


def _open_regular(path, *, dir_fd=None):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ArtifactError("artifact entries must be regular files")
        return os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise


def _verify(stream, reference, max_bytes, *, copy_to=None):
    digest = sha256()
    length = 0
    expected_size = reference.size_bytes
    bound = max_bytes if expected_size is None else min(max_bytes, expected_size)
    while chunk := stream.read(min(_CHUNK_BYTES, bound - length + 1)):
        length += len(chunk)
        if length > bound:
            if bound == max_bytes:
                raise ArtifactError("artifact exceeds max_bytes")
            raise ArtifactError("artifact byte length mismatch")
        if copy_to is not None and copy_to.write(chunk) != len(chunk):
            raise OSError("short write while staging artifact")
        digest.update(chunk)
    if expected_size is not None and length != expected_size:
        raise ArtifactError("artifact byte length mismatch")
    observed = digest.hexdigest()
    if observed != reference.sha256:
        raise ArtifactError("artifact SHA-256 mismatch")
    return {"sha256": observed, "size_bytes": length}


def _sync_stage(stream):
    stream.flush()
    os.fsync(stream.fileno())


def _verify_cache_entry(stream, reference, max_bytes):
    observed = _verify(stream, reference, max_bytes)
    os.fsync(stream.fileno())
    return observed


def _link_verified(staging, stage_fd, cache_fd, reference, max_bytes):
    """Install a verified stage exclusively, or verify the publisher that won."""
    try:
        os.link(staging, reference.sha256, src_dir_fd=stage_fd, dst_dir_fd=cache_fd, follow_symlinks=False)
    except FileExistsError:
        with _open_regular(reference.sha256, dir_fd=cache_fd) as winner:
            return _verify_cache_entry(winner, reference, max_bytes)
    return None


def _publish(open_source, cache_fd, reference, max_bytes):
    name = reference.sha256
    staging = f".{name}.{uuid4().hex}.part"
    with open_source() as source:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        fd = os.open(staging, flags, 0o600, dir_fd=cache_fd)
        try:
            with os.fdopen(fd, "wb") as stage:
                observed = _verify(source, reference, max_bytes, copy_to=stage)
                _sync_stage(stage)
            winner = _link_verified(staging, cache_fd, cache_fd, reference, max_bytes)
            return ("created", observed) if winner is None else ("reused", winner)
        finally:
            os.unlink(staging, dir_fd=cache_fd)


def materialize_local(source, cache_dir, reference: ArtifactRef, *, max_bytes: int) -> dict:
    """Resolve an exact byte identity from a verified cache hit or a local file."""
    source_path = _local_path(source, "source")
    receipt = _materialize(lambda: _open_regular(source_path), cache_dir, reference, max_bytes)
    return {"schema": _RECEIPT_VERSION, "source_path": str(source_path), **receipt}


def _materialize(open_source, cache_dir, reference, max_bytes):
    """Open the source only on a miss. All backends share one publication path."""
    if os.name != "posix":
        raise NotImplementedError("local artifact materialization requires POSIX")
    if type(reference) is not ArtifactRef:
        raise ArtifactError("reference must be an ArtifactRef")
    _require_bytes(max_bytes, "max_bytes")
    cache_path = _local_path(cache_dir, "cache_dir")
    name = reference.sha256
    cache_fd = os.open(cache_path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            cached = _open_regular(name, dir_fd=cache_fd)
        except FileNotFoundError:
            outcome, observed = _publish(open_source, cache_fd, reference, max_bytes)
        else:
            with cached:
                outcome, observed = "reused", _verify_cache_entry(cached, reference, max_bytes)
        os.fsync(cache_fd)
    finally:
        os.close(cache_fd)
    return {
        "outcome": outcome,
        "artifact_path": str(cache_path / name),
        "expected": {"sha256": name, "size_bytes": reference.size_bytes},
        "observed": observed,
    }
