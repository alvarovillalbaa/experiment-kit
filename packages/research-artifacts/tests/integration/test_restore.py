"""T2 restore verifies the whole archive before publishing cached objects."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import os
from pathlib import Path
from struct import pack_into
from tempfile import TemporaryDirectory
from threading import Barrier
import tracemalloc
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from research_artifacts import ArtifactError, ArtifactRef
from research_artifacts import bundle
from research_artifacts.readback import read_cached


def reference(raw):
    return ArtifactRef(sha256(raw).hexdigest(), len(raw))


class RestoreTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.producer = self.root / "producer"
        self.reader = self.root / "reader"
        self.producer.mkdir()
        self.reader.mkdir()
        self.archive = self.root / "bundle.zip"
        self.limit = 4 * 1024 * 1024
        self.blobs = [b"first\x00\xff\n" * 9001, b"second\r\n" * 20001]
        self.refs = [reference(blob) for blob in self.blobs]
        for blob, ref in zip(self.blobs, self.refs):
            (self.producer / ref.sha256).write_bytes(blob)
        self.entries = {"first": self.refs[0], "second": self.refs[1], "../logical-alias": self.refs[0]}

    def pack(self, **options):
        return bundle.pack_cached(self.producer, options.get("entries", self.entries), self.archive,
                                  max_bytes=options.get("limit", self.limit))

    def restore(self, pin, *, source=None, limit=None):
        return bundle.restore_bundle(source or self.archive, pin, self.reader,
                                     max_bytes=self.limit if limit is None else limit)

    def test_restored_objects_survive_producer_and_archive_removal(self):
        pin = self.pack()
        for path in self.producer.iterdir():
            path.unlink()
        self.producer.rmdir()
        restored = self.restore(pin, limit=pin.size_bytes)
        self.assertEqual(restored, self.entries)
        paths = {self.reader / ref.sha256 for ref in self.refs}
        initial_inodes = {path.stat().st_ino for path in paths}
        self.assertEqual(self.restore(pin), restored)
        self.assertEqual({path.stat().st_ino for path in self.reader.iterdir()}, initial_inodes)
        self.archive.unlink()
        for ref, expected in zip(self.refs, self.blobs):
            self.assertEqual(read_cached(self.reader, ref, max_bytes=len(expected)), expected)
            self.assertEqual(os.stat(self.reader / ref.sha256).st_mode & 0o777, 0o600)
        self.assertEqual(set(self.reader.iterdir()), paths)
        self.assertFalse((self.root / "logical-alias").exists())

    def test_streaming_uses_the_pinned_snapshot_after_source_path_changes(self):
        pin = self.pack()
        open_bundle = bundle._open_bundle

        def replace_source(*args):
            self.archive.write_bytes(b"changed producer bytes")
            return open_bundle(*args)

        with patch.object(bundle, "_open_bundle", side_effect=replace_source):
            self.assertEqual(self.restore(pin), self.entries)
        self.assertEqual(self.archive.read_bytes(), b"changed producer bytes")

    def test_empty_member_restores_and_the_final_source_and_cache_paths_reject_links(self):
        empty = reference(b"")
        (self.producer / empty.sha256).write_bytes(b"")
        pin = self.pack(entries={"empty": empty})
        archive_alias = self.root / "alias.zip"
        archive_alias.symlink_to(self.archive)
        with self.assertRaises(OSError):
            self.restore(pin, source=archive_alias)
        cache_alias = self.root / "cache-link"
        cache_alias.symlink_to(self.reader, target_is_directory=True)
        with self.assertRaises(OSError):
            bundle.restore_bundle(self.archive, pin, cache_alias, max_bytes=self.limit)
        self.assertEqual(list(self.reader.iterdir()), [])
        self.assertEqual(self.restore(pin), {"empty": empty})
        self.assertEqual(read_cached(self.reader, empty, max_bytes=0), b"")

    def test_bad_late_member_rejects_before_linking_earlier_verified_members(self):
        self.pack()
        damaged = self.root / "damaged.zip"
        last = max(self.refs, key=lambda ref: ref.sha256)
        good = self.reader / last.sha256
        with ZipFile(self.archive) as original, ZipFile(damaged, "w") as changed:
            for info in original.infolist():
                raw = original.read(info)
                if info.filename == f"blobs/{last.sha256}":
                    good.write_bytes(raw)
                    raw = b"?" * len(raw)
                changed.writestr(bundle._info(info.filename, len(raw)), raw)
        existing = good.read_bytes()
        with self.assertRaisesRegex(ArtifactError, "SHA-256"):
            self.restore(reference(damaged.read_bytes()), source=damaged)
        self.assertEqual(list(self.reader.iterdir()), [good])
        self.assertEqual(good.read_bytes(), existing)

    def test_outer_pin_limit_and_directory_preflight_precede_zip_parsing(self):
        pin = self.pack()
        raw = bytearray(self.archive.read_bytes())
        # Forge only the declared central directory size and pin the new outer bytes.
        pack_into("<I", raw, len(raw) - 22 + 12, len(raw) * 4)
        changed = self.root / "invalid-layout.zip"
        changed.write_bytes(raw)
        with patch.object(bundle, "ZipFile") as zip_reader:
            with self.assertRaisesRegex(ArtifactError, "max_bytes"):
                self.restore(pin, limit=pin.size_bytes - 1)
            with self.assertRaisesRegex(ArtifactError, "SHA-256"):
                self.restore(pin, source=changed)
            with self.assertRaisesRegex(ArtifactError, "directory inventory"):
                self.restore(reference(raw), source=changed)
        zip_reader.assert_not_called()
        self.assertEqual(list(self.reader.iterdir()), [])

    def test_corrupt_existing_entry_stays_in_place_without_partial_publication(self):
        pin = self.pack()
        late = max(self.refs, key=lambda ref: ref.sha256)
        existing = self.reader / late.sha256
        existing.write_bytes(b"!" * late.size_bytes)
        inode = existing.stat().st_ino
        with self.assertRaisesRegex(ArtifactError, "SHA-256"):
            self.restore(pin)
        self.assertEqual(list(self.reader.iterdir()), [existing])
        self.assertEqual(existing.stat().st_ino, inode)
        self.assertEqual(existing.read_bytes(), b"!" * late.size_bytes)

    def test_competing_restorers_share_complete_immutable_entries(self):
        pin = self.pack()
        barrier = Barrier(2, timeout=5)
        publish = bundle._link_verified

        def together(*args):
            barrier.wait()
            return publish(*args)

        with patch.object(bundle, "_link_verified", side_effect=together):
            with ThreadPoolExecutor(max_workers=2) as pool:
                copies = list(pool.map(self.restore, (pin, pin)))
        self.assertEqual(copies, [self.entries, self.entries])
        self.assertEqual({file.name for file in self.reader.iterdir()}, {ref.sha256 for ref in self.refs})
        for ref, raw in zip(self.refs, self.blobs):
            self.assertEqual(read_cached(self.reader, ref, max_bytes=len(raw)), raw)

    def test_retry_keeps_already_published_bytes_after_a_link_failure(self):
        pin = self.pack()
        first, last = sorted(self.refs, key=lambda ref: ref.sha256)
        publish = bundle._link_verified

        def fail_second(staging, stage_fd, cache_fd, ref, limit):
            if ref == last:
                raise OSError("authored link failure")
            return publish(staging, stage_fd, cache_fd, ref, limit)

        with patch.object(bundle, "_link_verified", side_effect=fail_second):
            with self.assertRaisesRegex(OSError, "authored link failure"):
                self.restore(pin)
        published, = self.reader.iterdir()
        self.assertEqual(published.name, first.sha256)
        inode = published.stat().st_ino
        self.assertEqual(self.restore(pin), self.entries)
        self.assertEqual(published.stat().st_ino, inode)
        self.assertEqual({file.name for file in self.reader.iterdir()}, {ref.sha256 for ref in self.refs})

    def test_multimegabyte_restore_does_not_buffer_the_archive_or_payload(self):
        block = b"artifact-bytes\x00\n" * 4096
        payload = block * 96
        ref = reference(payload)
        (self.producer / ref.sha256).write_bytes(payload)
        pin = self.pack(entries={"payload": ref}, limit=len(payload) + 4096)
        tracemalloc.start()
        try:
            result = self.restore(pin, limit=pin.size_bytes)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertEqual(result, {"payload": ref})
        self.assertLess(peak, 2 * 1024 * 1024)
        self.assertEqual(read_cached(self.reader, ref, max_bytes=len(payload)), payload)
