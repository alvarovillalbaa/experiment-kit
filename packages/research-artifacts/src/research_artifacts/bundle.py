"""Publish and read a bounded, deterministic set of verified cache objects."""

from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
import json
import os
from struct import Struct
import tempfile
from zipfile import BadZipFile, ZIP_STORED, ZipFile, ZipInfo

from .local import (
    ArtifactError,
    ArtifactRef,
    _link_verified,
    _local_path,
    _open_regular,
    _require_bytes,
    _sync_stage,
    _verify,
    _verify_cache_entry,
)
from .readback import _validate, read_local

SCHEMA = "research-artifacts.portable-bundle/v1"
_MANIFEST = "manifest.json"
_MAX_ENTRIES = 512
_MAX_MANIFEST_BYTES = 1024 * 1024
_MAX_ARCHIVE_BYTES = 1024**3
_TIME = (1980, 1, 1, 0, 0, 0)
_MODE = 0o100600 << 16
_CHUNK = 64 * 1024
_ZIP_END = Struct("<4s4H2IH")
_BLOB_NAME_BYTES = len("blobs/") + 64


def _entry_name(name):
    if (type(name) is not str or not name.strip()
            or any(ord(char) < 32 or ord(char) == 127 for char in name)):
        raise ArtifactError("bundle entry names must be nonempty strings without control characters")
    try:
        size = len(name.encode("utf-8"))
    except UnicodeError as error:
        raise ArtifactError("bundle entry names must use valid UTF-8") from error
    if size > 512:
        raise ArtifactError("bundle entry name exceeds 512 UTF-8 bytes")


def _entry(name, reference):
    _entry_name(name)
    if type(reference) is not ArtifactRef or reference.size_bytes is None:
        raise ArtifactError("bundle entries require an ArtifactRef with an exact length")


def _bounded(max_bytes):
    _require_bytes(max_bytes, "max_bytes")
    return min(max_bytes, _MAX_ARCHIVE_BYTES)


def _manifest_and_members(entries, limit):
    if type(entries) is not dict or not 1 <= len(entries) <= _MAX_ENTRIES:
        raise ArtifactError("bundle requires a dict of 1–512 named entries")
    for name, reference in entries.items():
        _entry(name, reference)
    rows = []
    members = {}
    for name, reference in sorted(entries.items()):
        previous = members.setdefault(reference.sha256, reference)
        if previous != reference:
            raise ArtifactError("aliased bundle digests disagree on length")
        rows.append({"name": name, "sha256": reference.sha256, "size_bytes": reference.size_bytes})
    manifest = (json.dumps({"schema": SCHEMA, "entries": rows}, separators=(",", ":"), sort_keys=True) + "\n").encode()
    if len(manifest) > _MAX_MANIFEST_BYTES:
        raise ArtifactError("bundle manifest exceeds the byte limit")
    members = {f"blobs/{digest}": reference for digest, reference in sorted(members.items())}
    sizes = {_MANIFEST: len(manifest), **{name: ref.size_bytes for name, ref in members.items()}}
    # Classic seekable ZIP has 30-byte local and 46-byte central headers per
    # member, each followed by its ASCII name, and one 22-byte end record.
    archive_size = 22 + sum(76 + 2 * len(name) + size for name, size in sizes.items())
    if archive_size > limit:
        raise ArtifactError("bundle exceeds max_bytes or the v1 archive limit")
    return manifest, members, archive_size


def _info(name, size):
    info = ZipInfo(name, _TIME)
    info.file_size = size
    info.create_system = 3
    info.external_attr = _MODE
    return info


def pack_cached(cache_dir, entries, destination, *, max_bytes) -> ArtifactRef:
    """Verify cache bytes and atomically publish a new archive without replacing a file."""
    if os.name != "posix":
        raise NotImplementedError("portable bundle publication requires POSIX")
    manifest, members, size = _manifest_and_members(entries, _bounded(max_bytes))
    target = _local_path(destination, "destination")
    cache = _local_path(cache_dir, "cache_dir")
    directory = os.open(cache, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".artifact-bundle-") as staged:
            with ZipFile(staged, "w", allowZip64=False) as archive:
                archive.writestr(_info(_MANIFEST, len(manifest)), manifest)
                for name, reference in members.items():
                    with _open_regular(reference.sha256, dir_fd=directory) as source:
                        with archive.open(_info(name, reference.size_bytes), "w") as member:
                            _verify(source, reference, reference.size_bytes, copy_to=member)
            if staged.tell() != size:
                raise ArtifactError("archive length differs from the bounded ZIP layout")
            _sync_stage(staged)
            staged.seek(0)
            digest = sha256()
            while chunk := staged.read(_CHUNK):
                digest.update(chunk)
            os.link(staged.name, target)
        parent_fd = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(parent_fd)
        finally:
            os.close(parent_fd)
    finally:
        os.close(directory)
    return ArtifactRef(digest.hexdigest(), size)


def _read_manifest(raw, limit):
    try:
        document = json.loads(raw)
    except (ValueError, RecursionError) as error:
        raise ArtifactError("invalid bundle manifest") from error
    if (type(document) is not dict or document.keys() != {"schema", "entries"} or document["schema"] != SCHEMA
            or type(document["entries"]) is not list or not 1 <= len(document["entries"]) <= _MAX_ENTRIES):
        raise ArtifactError("unexpected bundle manifest schema or entry count")
    entries = {}
    for row in document["entries"]:
        if type(row) is not dict or row.keys() != {"name", "sha256", "size_bytes"}:
            raise ArtifactError("invalid bundle entry fields")
        reference = ArtifactRef(row["sha256"], row["size_bytes"])
        name = row["name"]
        _entry(name, reference)
        if name in entries:
            raise ArtifactError("bundle entry names must be unique")
        entries[name] = reference
    manifest, members, size = _manifest_and_members(entries, limit)
    if manifest != raw:
        raise ArtifactError("bundle manifest must use canonical bytes")
    return entries, members, size


def _check_directory_bound(stream, archive_size):
    # zipfile reads the entire central directory when it opens the archive.
    # Check its allocation against the fixed classic ZIP layout first.
    if archive_size < 20 + _ZIP_END.size:
        raise ArtifactError("unexpected bundle ZIP inventory")
    stream.seek(-20 - _ZIP_END.size, os.SEEK_END)
    locator = stream.read(20)
    signature, disk, first_disk, here, count, size, offset, comment = _ZIP_END.unpack(stream.read(_ZIP_END.size))
    expected_size = 46 + len(_MANIFEST) + (count - 1) * (46 + _BLOB_NAME_BYTES)
    if (signature != b"PK\x05\x06" or locator[:4] == b"PK\x06\x07" or disk or first_disk or comment
            or here != count or not 2 <= count <= _MAX_ENTRIES + 1
            or size != expected_size or offset + size + _ZIP_END.size != archive_size):
        raise ArtifactError("unexpected bundle ZIP directory inventory")


@contextmanager
def _open_bundle(stream, archive_size, limit):
    _check_directory_bound(stream, archive_size)
    try:
        with ZipFile(stream) as archive:
            infos = archive.infolist()
            if (archive.comment or not 2 <= len(infos) <= _MAX_ENTRIES + 1
                    or infos[0].filename != _MANIFEST or infos[0].file_size > _MAX_MANIFEST_BYTES):
                raise ArtifactError("unexpected bundle ZIP inventory")
            for info in infos:
                if (info.compress_type != ZIP_STORED or info.flag_bits != 0 or info.comment or info.extra
                        or info.file_size != info.compress_size or info.date_time != _TIME
                        or info.create_system != 3 or info.external_attr != _MODE):
                    raise ArtifactError("bundle members must use the v1 stored ZIP profile")
                # zipfile decodes member data using the central directory's metadata.
                header = info.FileHeader(zip64=False)
                stream.seek(info.header_offset)
                if stream.read(len(header)) != header:
                    raise ArtifactError("bundle local ZIP header differs from the central directory")
            entries, members, size = _read_manifest(archive.read(infos[0]), limit)
            if archive_size != size or [info.filename for info in infos[1:]] != list(members):
                raise ArtifactError("bundle member inventory or archive size differs from the manifest")
            pairs = tuple(zip(infos[1:], members.values(), strict=True))
            if any(info.file_size != ref.size_bytes for info, ref in pairs):
                raise ArtifactError("bundle member length differs from the manifest")
            yield archive, entries, pairs
    except (BadZipFile, EOFError, UnicodeError, NotImplementedError) as error:
        raise ArtifactError("invalid portable bundle ZIP") from error


def _read_members(archive, pairs, selected):
    blobs = {}
    for info, ref in pairs:
        with archive.open(info) as member:
            if ref.sha256 not in selected:
                _verify(member, ref, ref.size_bytes)
                continue
            with BytesIO() as payload:
                _verify(member, ref, ref.size_bytes, copy_to=payload)
                blobs[ref.sha256] = payload.getvalue()
    return blobs


def read_bundle(source, reference: ArtifactRef, *, max_bytes) -> dict[str, bytes]:
    """Verify the pinned archive and all its members before returning named payloads."""
    limit = _bounded(max_bytes)
    raw = read_local(source, reference, max_bytes=limit)
    with BytesIO(raw) as stream, _open_bundle(stream, len(raw), limit) as (archive, entries, pairs):
        blobs = _read_members(archive, pairs, {ref.sha256 for ref in entries.values()})
    return {name: blobs[ref.sha256] for name, ref in entries.items()}


@contextmanager
def _snapshot(source_path, reference, limit, *, directory=None):
    with tempfile.TemporaryFile(dir=directory) as snapshot, _open_regular(source_path) as source:
        size = _verify(source, reference, limit, copy_to=snapshot)["size_bytes"]
        snapshot.flush()
        yield snapshot, size


@contextmanager
def _selection_snapshot(source, reference, limit):
    if type(source) is bytes:
        # Immutable caller bytes already provide a stable input for verification.
        with BytesIO(source) as stream:
            size = _verify(stream, reference, limit)["size_bytes"]
            yield stream, size
    else:
        with _snapshot(_local_path(source, "source"), reference, limit) as snapshot:
            yield snapshot


def read_bundle_selection(
    source, reference: ArtifactRef, *, names, max_bytes,
) -> tuple[dict[str, ArtifactRef], dict[str, bytes]]:
    """Verify a path or immutable archive bytes and return only the requested payloads."""
    limit = _bounded(max_bytes)
    _validate(reference, limit)
    if type(names) not in (list, tuple) or len(names) > _MAX_ENTRIES:
        raise ArtifactError("bundle selection requires a list or tuple of at most 512 names")
    for name in names:
        _entry_name(name)
    selected = set(names)
    if len(selected) != len(names):
        raise ArtifactError("bundle selection names must be unique")
    with _selection_snapshot(source, reference, limit) as (stream, size):
        with _open_bundle(stream, size, limit) as (archive, entries, pairs):
            if not selected <= entries.keys():
                raise ArtifactError("requested names are absent from the bundle inventory")
            blobs = _read_members(archive, pairs, {entries[name].sha256 for name in selected})
    return entries, {name: blobs[ref.sha256] for name, ref in entries.items() if name in selected}


def restore_bundle(source, reference: ArtifactRef, cache_dir, *, max_bytes) -> dict[str, ArtifactRef]:
    """Verify a pinned archive and restore its objects into an existing local cache."""
    limit = _bounded(max_bytes)
    _validate(reference, limit)
    source_path = _local_path(source, "source")
    cache_path = _local_path(cache_dir, "cache_dir")
    cache_fd = os.open(cache_path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        with tempfile.TemporaryDirectory(dir=cache_path, prefix=".artifact-restore-") as stage:
            stage_fd = os.open(stage, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                with _snapshot(source_path, reference, limit, directory=stage) as (snapshot, size):
                    with _open_bundle(snapshot, size, limit) as (archive, entries, pairs):
                        needed = _stage_members(archive, pairs, cache_fd, stage_fd)
                for ref in needed:
                    _link_verified(ref.sha256, stage_fd, cache_fd, ref, ref.size_bytes)
            finally:
                os.close(stage_fd)
        os.fsync(cache_fd)
    finally:
        os.close(cache_fd)
    return entries


def _stage_members(archive, pairs, cache_fd, stage_fd):
    needed = []
    for info, ref in pairs:
        with archive.open(info) as member:
            try:
                cached = _open_regular(ref.sha256, dir_fd=cache_fd)
            except FileNotFoundError:
                fd = os.open(ref.sha256, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=stage_fd)
                with os.fdopen(fd, "wb") as staged:
                    _verify(member, ref, ref.size_bytes, copy_to=staged)
                    _sync_stage(staged)
                needed.append(ref)
            else:
                with cached:
                    _verify_cache_entry(cached, ref, ref.size_bytes)
                # Cache hits still require checking the archive's member.
                _verify(member, ref, ref.size_bytes)
    return needed
