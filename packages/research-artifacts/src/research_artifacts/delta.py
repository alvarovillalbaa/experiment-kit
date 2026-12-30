"""Bounded byte-exact artifact deltas using a pinned base dictionary."""

from hashlib import sha256
from struct import Struct
import zlib

from .local import ArtifactError, ArtifactRef, _require_bytes


MAX_DELTA_BYTES = 16 * 1024 * 1024
_WINDOW = 32_768
_MAGIC = b"RADLT1\x00\x00"
_HEADER = Struct(">8sII32s32s")
_ZLIB_FDICT = 0x20


def _limit(max_bytes):
    _require_bytes(max_bytes, "max_bytes")
    if not 1 <= max_bytes <= MAX_DELTA_BYTES:
        raise ArtifactError("max_bytes must be between 1 and 16 MiB")


def _check(raw, ref, max_bytes, role):
    if type(ref) is not ArtifactRef or type(raw) is not bytes:
        raise ArtifactError(f"{role} requires immutable bytes and an ArtifactRef")
    if len(raw) > max_bytes:
        raise ArtifactError(f"{role} exceeds max_bytes")
    if ref.size_bytes is not None and len(raw) != ref.size_bytes:
        raise ArtifactError(f"{role} byte length mismatch")
    if sha256(raw).hexdigest() != ref.sha256:
        raise ArtifactError(f"{role} SHA-256 mismatch")


def encode_delta(base, target, *, base_ref, target_ref, max_bytes):
    """Encode the exact target using the last 32 KiB of the verified base."""
    _limit(max_bytes)
    _check(base, base_ref, max_bytes, "base")
    _check(target, target_ref, max_bytes, "target")
    compressor = zlib.compressobj(level=6, wbits=zlib.MAX_WBITS, zdict=base[-_WINDOW:])
    payload = compressor.compress(target) + compressor.flush()
    if _HEADER.size + len(payload) > max_bytes:
        raise ArtifactError("encoded delta exceeds max_bytes")
    return _HEADER.pack(_MAGIC, len(base), len(target), bytes.fromhex(base_ref.sha256),
                        bytes.fromhex(target_ref.sha256)) + payload


def restore_delta(base, delta, *, base_ref, delta_ref, target_ref, max_bytes):
    """Verify the base, encoded delta and reconstructed target before returning bytes."""
    _limit(max_bytes)
    _check(base, base_ref, max_bytes, "base")
    _check(delta, delta_ref, max_bytes, "delta")
    if type(target_ref) is not ArtifactRef or len(delta) < _HEADER.size + 2:
        raise ArtifactError("expected a target ArtifactRef and complete delta header and payload")
    magic, base_size, target_size, base_sha, target_sha = _HEADER.unpack_from(delta)
    if magic != _MAGIC:
        raise ArtifactError("unsupported delta format")
    if base_size != len(base) or base_sha.hex() != base_ref.sha256 or target_sha.hex() != target_ref.sha256:
        raise ArtifactError("delta header differs from the supplied base or target identity")
    if target_size > max_bytes or (target_ref.size_bytes is not None and target_ref.size_bytes != target_size):
        raise ArtifactError("delta target length disagrees with the bound or target reference")
    compressed = memoryview(delta)[_HEADER.size:]
    if bool(compressed[1] & _ZLIB_FDICT) != bool(base):
        raise ArtifactError("delta stream preset dictionary disagrees with the pinned base")
    try:
        decoder = zlib.decompressobj(wbits=zlib.MAX_WBITS, zdict=base[-_WINDOW:])
        target = decoder.decompress(compressed, max_length=target_size + 1)
    except zlib.error as error:
        raise ArtifactError("invalid delta compressed stream") from error
    if len(target) != target_size or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
        raise ArtifactError("delta stream is incomplete, overlong or has trailing bytes")
    _check(target, target_ref, max_bytes, "target")
    return target
