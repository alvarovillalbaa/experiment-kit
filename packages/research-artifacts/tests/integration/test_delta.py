"""Lossless byte identities, bounded inflation and independent restore checks."""

from hashlib import sha256
from random import Random
import unittest
import zlib

from research_artifacts import ArtifactError, ArtifactRef
from research_artifacts.delta import encode_delta, restore_delta


def ref(raw):
    return ArtifactRef(sha256(raw).hexdigest(), len(raw))


class DeltaTests(unittest.TestCase):
    def setUp(self):
        self.base = Random(8).randbytes(4096)
        self.target = self.base[:3000] + b"insert" + self.base[3004:] + b"tail"
        self.limit = 16_384

    def encode(self, base=None, target=None, **overrides):
        base = self.base if base is None else base
        target = self.target if target is None else target
        defaults = {"base_ref": ref(base), "target_ref": ref(target), "max_bytes": self.limit}
        return encode_delta(base, target, **{**defaults, **overrides})

    def restore(self, raw, base=None, target=None, **overrides):
        base = self.base if base is None else base
        target = self.target if target is None else target
        defaults = {"base_ref": ref(base), "delta_ref": ref(raw), "target_ref": ref(target), "max_bytes": self.limit}
        return restore_delta(base, raw, **{**defaults, **overrides})

    def test_matches_bytes_after_insertion_and_deletion_and_reuses_base(self):
        delta = self.encode()
        self.assertEqual(delta, self.encode())
        self.assertEqual(self.restore(delta), self.target)
        self.assertLess(len(delta), len(self.encode(base=b"")))
        self.assertEqual(self.restore(self.encode(b"", b""), b"", b""), b"")
        self.assertEqual(self.restore(self.encode(b"", self.target), b"", self.target), self.target)

    def test_header_binds_the_entire_base_even_outside_the_dictionary_window(self):
        tail = Random(14).randbytes(32_768)
        original, replacement = b"A" + tail, b"B" + tail
        delta = self.encode(original, target=tail[-12:], max_bytes=65_536)
        self.assertEqual(self.restore(delta, original, target=tail[-12:], max_bytes=65_536), tail[-12:])
        with self.assertRaisesRegex(ArtifactError, "header.*base or target"):
            self.restore(delta, replacement, target=tail[-12:], max_bytes=65_536)

    def test_rejects_wrong_bytes_or_reference_before_inflation(self):
        delta = self.encode()
        with self.assertRaisesRegex(ArtifactError, "target SHA-256"):
            self.encode(target_ref=ArtifactRef("0" * 64, len(self.target)))
        with self.assertRaisesRegex(ArtifactError, "base byte length"):
            self.restore(delta, base_ref=ArtifactRef(ref(self.base).sha256, 2))
        with self.assertRaisesRegex(ArtifactError, "delta SHA-256"):
            self.restore(delta[:-1] + bytes((delta[-1] ^ 1,)), delta_ref=ref(delta))
        with self.assertRaisesRegex(ArtifactError, "header.*base or target"):
            self.restore(delta, target=self.target + b"changed")

    def test_rejects_truncated_concatenated_and_overlong_streams(self):
        raw = self.encode(b"", b"ok")
        for value in (raw[:-1], raw + b"junk", raw + zlib.compress(b"other")):
            with self.subTest(value=value), self.assertRaisesRegex(ArtifactError, "stream"):
                self.restore(value, b"", b"ok")
        header = raw[:80]
        with self.assertRaisesRegex(ArtifactError, "overlong"):
            self.restore(header + zlib.compress(b"x" * 4096), b"", b"ok")
        with self.assertRaisesRegex(ArtifactError, "target SHA-256"):
            self.restore(header + zlib.compress(b"no"), b"", b"ok")

    def test_preset_dictionary_flag_must_match_the_pinned_base(self):
        full = self.encode(base=b"")
        periodic = self.encode()
        header_size = 80
        # Both wrappers name the correct target. Swap only the compressed streams.
        for base, header, stream in ((self.base, periodic, full), (b"", full, periodic)):
            with self.subTest(base_size=len(base)):
                modified = header[:header_size] + stream[header_size:]
                with self.assertRaisesRegex(ArtifactError, "preset dictionary.*base"):
                    self.restore(modified, base=base)

        for base, target in ((b"", b""), (b"A", b""), (b"AB", b"new data"), (self.base, self.target)):
            with self.subTest(base_size=len(base), target_size=len(target)):
                original = self.encode(base, target)
                self.assertEqual(self.restore(original, base, target), target)

    def test_caps_every_buffer_and_rejects_noninteger_bounds(self):
        with self.assertRaisesRegex(ArtifactError, "base exceeds"):
            self.encode(max_bytes=len(self.base) - 1)
        with self.assertRaisesRegex(ArtifactError, "target exceeds"):
            self.encode(base=b"", max_bytes=len(self.target) - 1)
        with self.assertRaisesRegex(ArtifactError, "encoded delta exceeds"):
            self.encode(b"", b"", max_bytes=66)
        raw = self.encode(b"", b"a" * 1000)
        with self.assertRaisesRegex(ArtifactError, "target length"):
            self.restore(raw, b"", b"a" * 1000, max_bytes=100)
        with self.assertRaisesRegex(ArtifactError, "nonnegative integer"):
            self.restore(raw, b"", b"a" * 1000, max_bytes=True)
