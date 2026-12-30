"""T2 local files and controlled write/publication failures."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from threading import Barrier
import os
import tempfile
import unittest
from unittest.mock import patch

from research_artifacts import ArtifactError, ArtifactRef, materialize_local

HELLO_DIGEST = "5891b5b522d5df086d0ff0b110fbd9d21bb4fc7163af34d08286a2e846f6be03"


class LocalArtifactTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cache = root / "cache"
        self.cache.mkdir()
        self.source = root / "source"
        self.source.write_bytes(b"hello\n")
        self.ref = ArtifactRef(HELLO_DIGEST, size_bytes=6)
        self.published = self.cache / HELLO_DIGEST

    def materialize(self, *, source=None, ref=None, limit=128):
        return materialize_local(source or self.source, self.cache, ref or self.ref, max_bytes=limit)

    def test_materialize_and_reuse_read_back_exact_bytes_and_receipt(self):
        result = self.materialize(limit=6)
        self.assertEqual(result, {
            "schema": "research-artifacts.local-materialization/v1",
            "outcome": "created",
            "source_path": str(self.source.absolute()),
            "artifact_path": str(self.published.absolute()),
            "expected": {"sha256": HELLO_DIGEST, "size_bytes": 6},
            "observed": {"sha256": HELLO_DIGEST, "size_bytes": 6},
        })
        self.assertEqual(self.published.read_bytes(), b"hello\n")
        self.source.unlink()
        self.assertEqual(self.materialize(limit=6), {**result, "outcome": "reused"})
        self.assertEqual(list(self.cache.iterdir()), [self.published])

    def test_same_content_at_two_locations_uses_one_object(self):
        other = self.source.with_suffix(".other")
        other.write_bytes(self.source.read_bytes())
        first = self.materialize()
        second = self.materialize(source=other)
        self.assertEqual(second["outcome"], "reused")
        self.assertNotEqual(first["source_path"], second["source_path"])
        self.assertEqual(first["artifact_path"], second["artifact_path"])

    def test_digest_length_and_limit_fail_without_published_or_staged_files(self):
        for ref, limit, message in (
            (ArtifactRef("0" * 64), 6, "SHA-256"),
            (ArtifactRef(HELLO_DIGEST, 5), 6, "length"),
            (ArtifactRef(HELLO_DIGEST, 7), 8, "length"),
            (ArtifactRef(HELLO_DIGEST), 5, "max_bytes"),
        ):
            with self.subTest(ref=ref, limit=limit), self.assertRaisesRegex(ArtifactError, message):
                self.materialize(ref=ref, limit=limit)
            self.assertEqual(list(self.cache.iterdir()), [])

    def test_missing_input_leaves_cache_empty(self):
        self.source.unlink()
        with self.assertRaises(FileNotFoundError):
            self.materialize()
        self.assertEqual(list(self.cache.iterdir()), [])

    def test_corrupt_cache_entry_is_rejected_without_replacing_existing_bytes(self):
        self.published.write_bytes(b"hell!\n")
        before = self.published.stat().st_ino
        with self.assertRaisesRegex(ArtifactError, "SHA-256"):
            self.materialize()
        self.assertEqual(self.published.read_bytes(), b"hell!\n")
        self.assertEqual(self.published.stat().st_ino, before)
        self.assertEqual(list(self.cache.iterdir()), [self.published])

    def test_reuse_enforces_expected_length_and_byte_limit(self):
        self.materialize()
        with self.assertRaisesRegex(ArtifactError, "max_bytes"):
            self.materialize(ref=ArtifactRef(HELLO_DIGEST), limit=5)
        with self.assertRaisesRegex(ArtifactError, "length"):
            self.materialize(ref=ArtifactRef(HELLO_DIGEST, 5), limit=6)
        self.assertEqual(self.published.read_bytes(), b"hello\n")

    def test_empty_artifact_and_omitted_length(self):
        self.source.write_bytes(b"")
        ref = ArtifactRef(sha256(b"").hexdigest())
        result = self.materialize(ref=ref, limit=0)
        self.assertIsNone(result["expected"]["size_bytes"])
        self.assertEqual(result["observed"]["size_bytes"], 0)
        self.assertEqual(Path(result["artifact_path"]).read_bytes(), b"")

    def test_multichunk_file_uses_one_digest(self):
        payload = bytes(range(256)) * 600
        self.source.write_bytes(payload)
        digest = sha256(payload).hexdigest()
        result = self.materialize(ref=ArtifactRef(digest), limit=len(payload))
        self.assertEqual(result["observed"], {"sha256": digest, "size_bytes": len(payload)})
        self.assertEqual(Path(result["artifact_path"]).read_bytes(), payload)

    def test_short_write_keeps_partial_stage_invisible_and_removes_it(self):
        real_fdopen = os.fdopen
        published = self.published
        test_case = self

        class ShortWriter:
            def __init__(self, handle):
                self.handle = handle

            def write(self, data):
                test_case.assertFalse(published.exists())
                return self.handle.write(data[:2])

        @contextmanager
        def short_fdopen(fd, mode):
            with real_fdopen(fd, mode) as handle:
                if mode == "wb":
                    yield ShortWriter(handle)
                else:
                    yield handle

        with patch("research_artifacts.local.os.fdopen", side_effect=short_fdopen):
            with self.assertRaisesRegex(OSError, "short write"):
                self.materialize()
        self.assertEqual(list(self.cache.iterdir()), [])
        self.assertEqual(self.materialize()["outcome"], "created")

    def test_publication_failure_leaves_no_files(self):
        with patch("research_artifacts.local.os.link", side_effect=OSError("publish failed")):
            with self.assertRaisesRegex(OSError, "publish failed"):
                self.materialize()
        self.assertEqual(list(self.cache.iterdir()), [])

    def test_concurrent_publication_creates_once_and_verifies_the_winner(self):
        barrier = Barrier(2, timeout=5)
        real_link = os.link

        def wait_at_link(*args, **kwargs):
            barrier.wait()
            return real_link(*args, **kwargs)

        with patch("research_artifacts.local.os.link", side_effect=wait_at_link):
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(self.materialize) for _ in range(2)]
                receipts = [future.result(timeout=10) for future in futures]
        self.assertCountEqual([receipt["outcome"] for receipt in receipts], ["created", "reused"])
        self.assertEqual(self.published.read_bytes(), b"hello\n")
        self.assertEqual(list(self.cache.iterdir()), [self.published])

    def test_existing_corrupt_winner_is_neither_trusted_nor_replaced(self):
        def publish_wrong_bytes(*args, **kwargs):
            self.published.write_bytes(b"hell!\n")
            raise FileExistsError

        with patch("research_artifacts.local.os.link", side_effect=publish_wrong_bytes):
            with self.assertRaisesRegex(ArtifactError, "SHA-256"):
                self.materialize()
        self.assertEqual(self.published.read_bytes(), b"hell!\n")
        self.assertEqual(list(self.cache.iterdir()), [self.published])

    def test_source_cache_root_and_published_entry_reject_symlinks(self):
        link = self.source.with_suffix(".link")
        link.symlink_to(self.source)
        with self.assertRaises(OSError):
            self.materialize(source=link)
        self.published.symlink_to(self.source)
        with self.assertRaises(OSError):
            self.materialize()
        cache_link = self.cache.with_suffix(".link")
        cache_link.symlink_to(self.cache, target_is_directory=True)
        with self.assertRaises(OSError):
            materialize_local(self.source, cache_link, self.ref, max_bytes=6)
        self.assertTrue(self.published.is_symlink())
        self.assertEqual(self.source.read_bytes(), b"hello\n")

    def test_rejects_nonregular_entries_and_nonlocal_paths(self):
        for source in (self.cache, "fixture://hello.txt"):
            with self.subTest(source=source), self.assertRaises(ArtifactError):
                self.materialize(source=source)
        pipe = self.source.with_suffix(".fifo")
        os.mkfifo(pipe)
        with self.assertRaisesRegex(ArtifactError, "regular file"):
            self.materialize(source=pipe)
        self.assertEqual(list(self.cache.iterdir()), [])

    def test_validates_reference_and_limit_values(self):
        for digest in ("f" * 63, "A" * 64, "../" + "f" * 61, None):
            with self.subTest(digest=digest), self.assertRaisesRegex(ArtifactError, "SHA-256"):
                ArtifactRef(digest)
        for value in (-1, True, 1.5):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ArtifactError, "size_bytes"):
                    ArtifactRef(HELLO_DIGEST, value)
                with self.assertRaisesRegex(ArtifactError, "max_bytes"):
                    self.materialize(limit=value)
        self.assertEqual(list(self.cache.iterdir()), [])
