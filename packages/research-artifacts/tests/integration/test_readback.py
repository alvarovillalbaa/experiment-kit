"""T2 exact raw-byte readback with no source fallback."""

from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from research_artifacts import ArtifactError, ArtifactRef, local, materialize_local, readback
from research_artifacts.readback import read_cached, read_local


class ReadbackTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.cache = self.root / "cache"
        self.cache.mkdir()
        self.source = self.root / "source.bin"
        self.content = b"\x00\xff\r\n" * 32771
        self.source.write_bytes(self.content)
        self.reference = ArtifactRef(sha256(self.content).hexdigest(), len(self.content))
        self.entry = self.cache / self.reference.sha256

    def test_multichunk_exact_bytes_survive_source_removal(self):
        receipt = materialize_local(self.source, self.cache, self.reference, max_bytes=len(self.content))
        self.assertEqual(read_local(self.source, self.reference, max_bytes=len(self.content)), self.content)
        self.source.unlink()
        fetched = read_cached(self.cache, self.reference, max_bytes=len(self.content))
        self.assertEqual(fetched, self.content)
        self.assertEqual(receipt["observed"], {"sha256": sha256(fetched).hexdigest(), "size_bytes": len(fetched)})
        self.assertEqual(list(self.cache.iterdir()), [self.entry])

    def test_readback_never_materializes_a_missing_entry(self):
        with self.assertRaises(FileNotFoundError):
            read_cached(self.cache, self.reference, max_bytes=len(self.content))
        self.assertEqual(list(self.cache.iterdir()), [])
        self.assertTrue(self.source.exists())

    def test_same_size_corruption_is_rejected_without_repair(self):
        corrupted = b"x" + self.content[1:]
        self.entry.write_bytes(corrupted)
        with self.assertRaisesRegex(ArtifactError, "SHA-256"):
            read_cached(self.cache, self.reference, max_bytes=len(self.content))
        self.assertEqual(self.entry.read_bytes(), corrupted)

    def test_size_limits_lengths_and_zero_byte_contents(self):
        self.entry.write_bytes(self.content)
        for reader, path in ((read_local, self.source), (read_cached, self.cache)):
            with self.assertRaisesRegex(ArtifactError, "max_bytes"):
                reader(path, self.reference, max_bytes=len(self.content) - 1)
            with self.assertRaisesRegex(ArtifactError, "length mismatch"):
                reader(path, ArtifactRef(self.reference.sha256, 3), max_bytes=len(self.content))
            with self.assertRaisesRegex(ArtifactError, "max_bytes"):
                reader(path, self.reference, max_bytes=True)
        empty = ArtifactRef(sha256(b"").hexdigest(), 0)
        (self.cache / empty.sha256).write_bytes(b"")
        self.assertEqual(read_cached(self.cache, empty, max_bytes=0), b"")

    def test_exact_length_and_caller_limit_each_bound_the_verification_stream(self):
        opened = local._open_regular
        consumed = []

        @contextmanager
        def track_position(stream):
            with stream:
                try:
                    yield stream
                finally:
                    consumed.append(stream.tell())

        def observe(*args, **kwargs):
            return track_position(opened(*args, **kwargs))

        for expected_length, limit, consumed_bytes, reason in (
            (0, len(self.content), 1, "length mismatch"),
            (65_537, len(self.content), 65_538, "length mismatch"),
            (65_537, 7, 8, "exceeds max_bytes"),
            (7, 7, 8, "exceeds max_bytes"),
            (None, 7, 8, "exceeds max_bytes"),
        ):
            with self.subTest(expected_length=expected_length, limit=limit):
                ref = ArtifactRef(self.reference.sha256, expected_length)
                consumed.clear()
                with patch.object(local, "_open_regular", side_effect=observe):
                    with self.assertRaisesRegex(ArtifactError, reason):
                        materialize_local(self.source, self.cache, ref, max_bytes=limit)
                self.assertEqual(list(self.cache.iterdir()), [])
                self.entry.write_bytes(self.content)
                try:
                    with patch.object(readback, "_open_regular", side_effect=observe):
                        for reader, path in ((read_local, self.source), (read_cached, self.cache)):
                            with self.assertRaisesRegex(ArtifactError, reason):
                                reader(path, ref, max_bytes=limit)
                    self.assertEqual(consumed, [consumed_bytes] * 3)
                    self.assertEqual(self.entry.read_bytes(), self.content)
                finally:
                    self.entry.unlink()

    def test_source_entry_and_cache_links_and_directory_entries_are_rejected(self):
        self.entry.symlink_to(self.source)
        with self.assertRaises(OSError):
            read_cached(self.cache, self.reference, max_bytes=len(self.content))
        with self.assertRaises(OSError):
            read_local(self.entry, self.reference, max_bytes=len(self.content))
        self.entry.unlink()
        self.entry.mkdir()
        with self.assertRaises(ArtifactError):
            read_cached(self.cache, self.reference, max_bytes=len(self.content))
        alias = self.root / "alias"
        alias.symlink_to(self.cache)
        with self.assertRaises(OSError):
            read_cached(alias, self.reference, max_bytes=len(self.content))
