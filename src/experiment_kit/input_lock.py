"""Bind exact record bytes to explicit artifact observations."""

import argparse
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

from .json_input import JSONInputError, decode_json
from .records import validate_record


SCHEMA = "experiment-kit.input-lock/v1"
MAX_JSON_BYTES = 1024 * 1024
MAX_INPUTS = 512


class InputLockError(ValueError):
    """A declaration, byte observation or lock fails the binding contract."""


def _load(raw):
    if type(raw) is not bytes or len(raw) > MAX_JSON_BYTES:
        raise InputLockError("expected at most 1 MiB of UTF-8 JSON bytes")
    try:
        return decode_json(raw.decode("utf-8"))
    except JSONInputError as exc:
        raise InputLockError(str(exc)) from exc
    except (UnicodeError, RecursionError, ValueError) as exc:
        raise InputLockError("invalid UTF-8 JSON document") from exc


def _uri(uri):
    if type(uri) is not str or not uri.strip() or any(ord(char) < 32 or ord(char) == 127 for char in uri):
        raise InputLockError("input URIs must be nonempty strings without control characters")
    try:
        size = len(uri.encode("utf-8"))
    except UnicodeError as exc:
        raise InputLockError("input URIs must use valid UTF-8") from exc
    if size > 512:
        raise InputLockError("input URI exceeds 512 UTF-8 bytes")


@dataclass(frozen=True)
class InputObservation:
    uri: str
    sha256: str
    size_bytes: int

    def __post_init__(self):
        _uri(self.uri)
        if type(self.sha256) is not str or re.fullmatch("[0-9a-f]{64}", self.sha256) is None:
            raise InputLockError("observation requires a lowercase SHA-256")
        if type(self.size_bytes) is not int or not 0 <= self.size_bytes < 2**63:
            raise InputLockError("observed byte length must be a nonnegative signed 64-bit integer")


def declared_inputs(record_bytes):
    """Validate a common record and return ordered, unique (URI, SHA-256) pairs."""
    record = _load(record_bytes)
    issues = validate_record(record)
    if issues:
        raise InputLockError(issues[0])
    inputs = record["inputs"]
    if len(inputs) > MAX_INPUTS:
        raise InputLockError("input lock supports at most 512 declarations")
    pairs = tuple((item["uri"], item["sha256"]) for item in inputs)
    for uri, _ in pairs:
        _uri(uri)
    if len({uri for uri, _ in pairs}) != len(pairs):
        raise InputLockError("input declaration URIs must be unique")
    return pairs


def build_input_lock(record_bytes, observations):
    """Return canonical lock bytes or reject absent, extra or conflicting observations."""
    declared = declared_inputs(record_bytes)
    if type(observations) not in (tuple, list) or len(observations) > MAX_INPUTS:
        raise InputLockError("observations must be a list or tuple of at most 512 entries")
    evidence = {}
    for observation in observations:
        if type(observation) is not InputObservation:
            raise InputLockError("expected InputObservation values")
        if observation.uri in evidence:
            raise InputLockError("observation URIs must be unique")
        evidence[observation.uri] = observation
    if evidence.keys() != {uri for uri, _ in declared}:
        raise InputLockError("observations must cover exactly the declared URIs")
    inputs = []
    lengths = {}
    for index, (uri, expected) in enumerate(declared):
        observation = evidence[uri]
        if observation.sha256 != expected:
            raise InputLockError(f"observed digest differs at input {index}")
        if lengths.setdefault(expected, observation.size_bytes) != observation.size_bytes:
            raise InputLockError("aliased byte identities disagree on length")
        inputs.append({"uri": uri, "sha256": expected, "size_bytes": observation.size_bytes})
    lock = {"schema": SCHEMA, "record_sha256": sha256(record_bytes).hexdigest(), "inputs": inputs}
    return (json.dumps(lock, separators=(",", ":"), sort_keys=True) + "\n").encode("utf-8")


def check_input_lock(record_bytes, lock_bytes, observations):
    """Reconstruct the lock from fresh observations and require exact byte equality."""
    if type(lock_bytes) is not bytes or len(lock_bytes) > MAX_JSON_BYTES:
        raise InputLockError("expected bounded input lock bytes")
    if build_input_lock(record_bytes, observations) != lock_bytes:
        raise InputLockError("input lock differs from the record and observations")


def read_locked_inputs(
    record_bytes, lock_bytes, *, expected_lock_sha256, reader, max_total_bytes, uris=None, observed_inputs=None,
):
    """Check the pinned lock and optional inventory, then verify requested payloads."""
    if (type(expected_lock_sha256) is not str or re.fullmatch("[0-9a-f]{64}", expected_lock_sha256) is None
            or type(lock_bytes) is not bytes or len(lock_bytes) > MAX_JSON_BYTES
            or sha256(lock_bytes).hexdigest() != expected_lock_sha256):
        raise InputLockError("input lock bytes must match an independent SHA-256 pin")
    if type(max_total_bytes) is not int or not 0 <= max_total_bytes < 2**63:
        raise InputLockError("max_total_bytes must be a nonnegative signed 64-bit integer")
    if not callable(reader):
        raise InputLockError("provide an explicit input byte reader")
    lock = _load(lock_bytes)
    entries = lock.get("inputs") if type(lock) is dict else None
    if type(entries) is not list or len(entries) > MAX_INPUTS:
        raise InputLockError("expected a bounded input lock inventory")
    observations = []
    for entry in entries:
        if type(entry) is not dict or entry.keys() != {"uri", "sha256", "size_bytes"}:
            raise InputLockError("invalid input lock entry fields")
        observations.append(InputObservation(**entry))
    check_input_lock(record_bytes, lock_bytes, observations if observed_inputs is None else observed_inputs)
    pending = list(enumerate(observations))
    if uris is not None:
        if type(uris) not in (list, tuple) or len(uris) > MAX_INPUTS:
            raise InputLockError("selected URIs must be a list or tuple of at most 512 entries")
        selected = set()
        for uri in uris:
            _uri(uri)
            if uri in selected:
                raise InputLockError("selected URIs must be unique")
            selected.add(uri)
        if not selected.issubset(item.uri for item in observations):
            raise InputLockError("selected URIs must be declared in the input lock")
        pending = [(index, item) for index, item in pending if item.uri in selected]
    if sum(item.size_bytes for _, item in pending) > max_total_bytes:
        raise InputLockError("locked inputs exceed max_total_bytes")

    result = {}
    for index, expected in pending:
        raw = reader(expected)
        if type(raw) is not bytes or len(raw) != expected.size_bytes:
            raise InputLockError(f"read bytes differ from the locked length at input {index}")
        if sha256(raw).hexdigest() != expected.sha256:
            raise InputLockError(f"read bytes differ from the locked digest at input {index}")
        result[expected.uri] = raw
    return result


def _read(path):
    with path.open("rb") as handle:
        return handle.read(MAX_JSON_BYTES + 1)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path)
    parser.add_argument("observations", type=Path)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args(argv)
    try:
        record = _read(args.record)
        evidence = _load(_read(args.observations))
        if type(evidence) is not list or len(evidence) > MAX_INPUTS:
            raise InputLockError("expected a JSON array of at most 512 observations")
        observations = [InputObservation(**item) for item in evidence]
        if args.check is None:
            sys.stdout.buffer.write(build_input_lock(record, observations))
        else:
            check_input_lock(record, _read(args.check), observations)
            print("OK")
        return 0
    except (OSError, TypeError, InputLockError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
