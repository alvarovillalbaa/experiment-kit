"""T1 input-lock binding, raw bytes and reject-by-default cases."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from experiment_kit import validate_record
from experiment_kit.input_lock import (
    InputLockError, InputObservation, build_input_lock, check_input_lock, declared_inputs, read_locked_inputs,
)


FIRST = "a" * 64
SECOND = "b" * 64


def fixture(inputs=None):
    if inputs is None:
        inputs = [("one:result", FIRST), ("two:receipt", SECOND)]
    return {
        "schema_version": 1, "experiment_id": "bundle", "kind": "readback",
        "objective": "verify raw input identities", "code_ref": "local@example",
        "seed": 1, "inputs": [{"uri": uri, "sha256": digest} for uri, digest in inputs],
        "resources": {"device": "cpu", "gpus": 0},
    }


def raw(value):
    return json.dumps(value, sort_keys=True).encode("utf-8")


class InputLockTests(unittest.TestCase):
    def setUp(self):
        self.record = raw(fixture())
        self.observations = [InputObservation("one:result", FIRST, 12),
                             InputObservation("two:receipt", SECOND, 0)]

    def test_independent_observation_order_uses_exact_record_order_and_digest(self):
        lock = build_input_lock(self.record, self.observations[::-1])
        self.assertEqual(json.loads(lock), {
            "schema": "experiment-kit.input-lock/v1", "record_sha256": sha256(self.record).hexdigest(),
            "inputs": [{"uri": "one:result", "sha256": FIRST, "size_bytes": 12},
                       {"uri": "two:receipt", "sha256": SECOND, "size_bytes": 0}],
        })
        self.assertEqual(declared_inputs(self.record), (("one:result", FIRST), ("two:receipt", SECOND)))
        self.assertEqual(lock, build_input_lock(self.record, self.observations))
        check_input_lock(self.record, lock, self.observations)
        for altered_record in (self.record + b"\n", raw(fixture([("two:receipt", SECOND), ("one:result", FIRST)]))):
            with self.assertRaises(InputLockError):
                check_input_lock(altered_record, lock, self.observations)

    def test_missing_extra_duplicate_wrong_uri_or_hash_reject(self):
        tests = [
            (self.observations[:1], "exactly"),
            ([*self.observations, InputObservation("three:copy", FIRST, 12)], "exactly"),
            ([*self.observations, self.observations[0]], "unique"),
            ([InputObservation("one:RESULT", FIRST, 12), self.observations[1]], "exactly"),
            ([InputObservation("one:result", SECOND, 12), self.observations[1]], "digest differs"),
            ([{"uri": "one:result", "sha256": FIRST, "size_bytes": 12}], "InputObservation"),
        ]
        for observations, message in tests:
            with self.subTest(message=message), self.assertRaisesRegex(InputLockError, message):
                build_input_lock(self.record, observations)

    def test_aliases_remain_distinct_and_sizes_must_agree(self):
        record = raw(fixture([("one:result", FIRST), ("two:alias", FIRST)]))
        good = [self.observations[0], InputObservation("two:alias", FIRST, 12)]
        lock = build_input_lock(record, good)
        self.assertEqual(len(json.loads(lock)["inputs"]), 2)
        with self.assertRaisesRegex(InputLockError, "disagree on length"):
            build_input_lock(record, [good[0], InputObservation("two:alias", FIRST, 13)])
        with self.assertRaisesRegex(InputLockError, "differs"):
            check_input_lock(self.record, build_input_lock(self.record, self.observations),
                             [InputObservation("one:result", FIRST, 13), self.observations[1]])

    def test_legacy_v1_validator_keeps_its_duplicate_uri_behavior(self):
        repeat = fixture([("one:result", FIRST), ("one:result", FIRST)])
        self.assertEqual(validate_record(repeat), [])
        with self.assertRaisesRegex(InputLockError, "unique"):
            build_input_lock(raw(repeat), self.observations)

    def test_input_empty_and_raw_document_constraints(self):
        lock = build_input_lock(raw(fixture([])), [])
        self.assertEqual(json.loads(lock)["inputs"], [])
        for malformed in (
            self.record.replace(b'"seed": 1', b'"seed": 1, "seed": 1'), b'{"scalar": 1e500}',
            self.record.replace(b'"seed": 1', rb'"seed": 1, "\u0073eed": 1'),
            b'{"scalar": NaN}', self.record.decode(), b"\xff", b" " * (1024**2 + 1),
            raw(fixture([(f"one:{i}", FIRST) for i in range(513)])),
        ):
            with self.subTest(value=repr(malformed)[:72]), self.assertRaises(InputLockError):
                declared_inputs(malformed)

    def test_observation_domain_and_modified_lock_reject(self):
        for uri, sha, length in (("one:a\0", FIRST, 1), ("a:\ud800", FIRST, 1), ("é" * 257, FIRST, 1),
                                 ("one:a", FIRST.upper(), 1), ("one:a", FIRST, True),
                                 ("one:a", FIRST, -1), ("one:a", FIRST, 2**63)):
            with self.subTest(uri=repr(uri)[:32], length=length), self.assertRaises(InputLockError):
                InputObservation(uri, sha, length)
        lock = build_input_lock(self.record, self.observations)
        for changed in (lock + b" ", lock.replace(b'"size_bytes":12', b'"size_bytes":13'),
                        lock.replace(b"input-lock/v1", b"input-lock/v2")):
            with self.assertRaisesRegex(InputLockError, "differs"):
                check_input_lock(self.record, changed, self.observations)

    def test_input_lock_rejects_a_nonzero_literal_that_would_decode_as_zero(self):
        prefix = self.record[:-1] + b', "extension": {"rate": '
        for literal in (b"2e-324", b"-1E-400"):
            record = prefix + literal + b"}}"
            with self.subTest(literal=literal), self.assertRaisesRegex(InputLockError, "underflows to zero"):
                build_input_lock(record, self.observations)
        for literal in (b"0e-400", b"3e-324"):
            record = prefix + literal + b"}}"
            lock = build_input_lock(record, self.observations)
            self.assertEqual(json.loads(lock)["record_sha256"], sha256(record).hexdigest())
            check_input_lock(record, lock, self.observations)

    def test_actual_cli_emits_lock_checks_it_and_exits_nonzero_for_bad_bytes(self):
        with TemporaryDirectory() as folder:
            paths = [Path(folder) / name for name in ("record.json", "observations.json", "lock.json")]
            record, evidence, lock = paths
            record.write_bytes(self.record)
            evidence.write_bytes(raw([value.__dict__ for value in self.observations]))
            args = [sys.executable, "-B", "-m", "experiment_kit.input_lock", str(record), str(evidence)]
            result = subprocess.run(args, capture_output=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, build_input_lock(self.record, self.observations))
            lock.write_bytes(result.stdout)
            completed = subprocess.run([*args, "--check", str(lock)], capture_output=True, timeout=15)
            self.assertEqual((completed.returncode, completed.stdout), (0, b"OK\n"))
            original_evidence = evidence.read_bytes()
            self.assertEqual(original_evidence.count(b'"size_bytes": 12'), 1)
            evidence.write_bytes(original_evidence.replace(b'"size_bytes": 12', b'"size_bytes": 12, "size_bytes": 12'))
            ambiguous = subprocess.run(args, capture_output=True, timeout=15)
            self.assertEqual((ambiguous.returncode, ambiguous.stdout), (1, b""))
            self.assertIn(b"JSON object keys must be unique", ambiguous.stderr)
            evidence.write_bytes(original_evidence)
            lock.write_bytes(result.stdout + b" ")
            failed = subprocess.run([*args, "--check", str(lock)], capture_output=True, timeout=15)
            self.assertEqual((failed.returncode, failed.stdout), (1, b""))
            self.assertIn(b"differs", failed.stderr)


class LockedReadTests(unittest.TestCase):
    def setUp(self):
        self.payloads = {"evidence:z": b"one", "evidence:a": b"", "evidence:alias": b"one"}
        observations = [InputObservation(uri, sha256(data).hexdigest(), len(data))
                        for uri, data in self.payloads.items()]
        self.record = raw(fixture([(row.uri, row.sha256) for row in observations]))
        self.lock = build_input_lock(self.record, observations[::-1])
        self.calls = []

    def reader(self, expected):
        self.calls.append(expected)
        return self.payloads[expected.uri]

    def read(self, lock=None, **kwargs):
        lock = self.lock if lock is None else lock
        defaults = {"expected_lock_sha256": sha256(lock).hexdigest(), "reader": self.reader, "max_total_bytes": 6}
        return read_locked_inputs(self.record, lock, **{**defaults, **kwargs})

    def test_uses_declaration_order_and_reads_each_alias_with_exact_length(self):
        result = self.read()
        self.assertEqual(list(result.items()), list(self.payloads.items()))
        self.assertEqual([(ref.uri, ref.size_bytes) for ref in self.calls],
                         [(uri, len(value)) for uri, value in self.payloads.items()])
        self.assertEqual(self.calls[0].sha256, self.calls[2].sha256)

    def test_rejects_preflight_errors_before_reading_any_payload(self):
        for kwargs, error in (({"max_total_bytes": 5}, "exceed max_total_bytes"),
                              ({"max_total_bytes": True}, "nonnegative signed"),
                              ({"expected_lock_sha256": "0" * 64}, "independent SHA-256"),
                              ({"reader": None}, "explicit input byte reader")):
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(InputLockError, error):
                self.read(**kwargs)
        for changed in (self.lock + b" ", self.lock.replace(b"input-lock/v1", b"input-lock/v2"),
                        self.lock.replace(b'"size_bytes":3', b'"size_bytes":true'),
                        self.lock.replace(b'"size_bytes":3', b'"size_bytes":3,"size_bytes":3')):
            with self.subTest(lock=changed), self.assertRaises(InputLockError):
                self.read(changed)
        self.record += b"\n"
        with self.assertRaisesRegex(InputLockError, "differs from the record"):
            self.read()
        self.assertEqual(self.calls, [])

    def test_verifies_even_a_late_alias_and_never_returns_partial_results(self):
        for altered, error in ((b"two", "locked digest"), (b"too long", "locked length"),
                               (bytearray(b"one"), "locked length")):
            self.calls.clear()
            self.payloads["evidence:alias"] = altered
            with self.subTest(altered=altered), self.assertRaisesRegex(InputLockError, f"{error} at input 2"):
                self.read()
            self.assertEqual(len(self.calls), 3)

    def test_empty_lock_is_valid_with_zero_budget(self):
        self.record = raw(fixture([]))
        lock = build_input_lock(self.record, [])
        self.assertEqual(self.read(lock, max_total_bytes=0), {})
        self.assertEqual(self.calls, [])

    def test_subset_counts_only_selected_logical_bytes_in_declaration_order(self):
        self.assertEqual(self.read(uris=[], max_total_bytes=0), {})
        with self.assertRaisesRegex(InputLockError, "exceed max_total_bytes"):
            self.read(uris=("evidence:alias", "evidence:z"), max_total_bytes=5)
        self.assertEqual(self.calls, [])

        result = self.read(uris=["evidence:alias", "evidence:a"], max_total_bytes=3)
        self.assertEqual(list(result.items()), [("evidence:a", b""), ("evidence:alias", b"one")])
        self.assertEqual([item.uri for item in self.calls], list(result))

    def test_subset_still_validates_the_entire_lock_before_calling_reader(self):
        for uris, message in (("evidence:z", "list or tuple"), (["evidence:alias"] * 513, "at most 512"),
                              (["evidence:z", "evidence:z"], "must be unique"),
                              (["evidence:missing"], "must be declared"), (["\n"], "nonempty strings")):
            with self.subTest(uris=uris[:3]), self.assertRaisesRegex(InputLockError, message):
                self.read(uris=uris)

        inconsistent_alias = self.lock.replace(b'"size_bytes":3', b'"size_bytes":4', 1)
        with self.assertRaisesRegex(InputLockError, "disagree on length"):
            self.read(inconsistent_alias, uris=("evidence:a",), max_total_bytes=0)
        self.assertEqual(self.calls, [])

    def test_selected_aliases_are_verified_independently(self):
        self.payloads["evidence:alias"] = b"two"
        with self.assertRaisesRegex(InputLockError, "locked digest at input 2"):
            self.read(uris=("evidence:alias", "evidence:z"))
        self.assertEqual([item.uri for item in self.calls], ["evidence:z", "evidence:alias"])

    def test_subset_preflight_binds_the_complete_external_inventory(self):
        observed = [InputObservation(uri, sha256(data).hexdigest(), len(data))
                    for uri, data in self.payloads.items()]
        original, empty, alias = observed
        longer_alias = InputObservation(alias.uri, alias.sha256, 4)
        longer_original = InputObservation(original.uri, original.sha256, 4)
        selected = {"uris": ("evidence:a",), "max_total_bytes": 0}
        for inventory, error in (
                (observed[:-1], "cover exactly"),
                ([*observed, InputObservation("evidence:extra", original.sha256, 3)], "cover exactly"),
                ([*observed[:-1], InputObservation(alias.uri, sha256(b"two").hexdigest(), 3)], "observed digest"),
                ([original, empty, longer_alias], "disagree on length"),
                ([longer_original, empty, longer_alias], "lock differs from the record and observations")):
            with self.subTest(inventory=inventory), self.assertRaisesRegex(InputLockError, error):
                self.read(observed_inputs=inventory, **selected)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.read(observed_inputs=observed[::-1], **selected), {"evidence:a": b""})
        self.assertEqual([ref.uri for ref in self.calls], ["evidence:a"])

        self.payloads["evidence:z"] = b"two"
        with self.assertRaisesRegex(InputLockError, "locked digest at input 0"):
            self.read(observed_inputs=observed, uris=("evidence:z",), max_total_bytes=3)
