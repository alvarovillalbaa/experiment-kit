"""T2 publication and retry with real local files and injected sync failures."""

from contextlib import contextmanager
from hashlib import sha256
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from research_artifacts import ArtifactRef, materialize_local
from research_artifacts.bundle import pack_cached, read_bundle, restore_bundle


class PublicationSyncTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.content = b"checkpoint fixture\n"
        self.source = self.root / "source"
        self.source.write_bytes(self.content)
        self.ref = ArtifactRef(sha256(self.content).hexdigest(), len(self.content))
        self.entries = {"checkpoint": self.ref}
        self.producer = self.root / "producer"
        self.materialized = self.root / "materialized"
        self.restored = self.root / "restored"
        for directory in (self.producer, self.materialized, self.restored):
            directory.mkdir()
        (self.producer / self.ref.sha256).write_bytes(self.content)
        self.original = self.root / "original.zip"
        self.pin = pack_cached(self.producer, self.entries, self.original, max_bytes=4096)
        self.output = self.root / "output.zip"

    @contextmanager
    def observe(self, fail_at=None):
        events = []
        fsync, link = os.fsync, os.link

        def sync(fd):
            kind = "directory" if stat.S_ISDIR(os.fstat(fd).st_mode) else "file"
            events.append(kind)
            if kind == fail_at:
                raise OSError(f"authored {kind} sync failure")
            return fsync(fd)

        def publish(*args, **kwargs):
            events.append("link")
            return link(*args, **kwargs)

        with patch.object(os, "fsync", side_effect=sync), patch.object(os, "link", side_effect=publish):
            yield events

    def materialize(self):
        return materialize_local(self.source, self.materialized, self.ref, max_bytes=len(self.content))

    def pack(self):
        return pack_cached(self.producer, self.entries, self.output, max_bytes=4096)

    def restore(self):
        return restore_bundle(self.original, self.pin, self.restored, max_bytes=4096)

    def operations(self):
        return (("materialize", self.materialize, self.materialized / self.ref.sha256),
                ("pack", self.pack, self.output),
                ("restore", self.restore, self.restored / self.ref.sha256))

    def test_new_publications_sync_data_before_link_and_directory_afterward(self):
        for label, publish, target in self.operations():
            with self.subTest(operation=label):
                with self.observe() as events:
                    publish()
                self.assertEqual(events, ["file", "link", "directory"])
                self.assertTrue(target.is_file())

    def test_file_sync_failure_stops_before_any_link(self):
        for label, publish, target in self.operations():
            with self.subTest(operation=label):
                with self.observe("file") as events, self.assertRaisesRegex(OSError, "file sync failure"):
                    publish()
                self.assertEqual(events, ["file"])
                self.assertFalse(target.exists())
        self.assertFalse(list(self.root.rglob(".artifact-*")))
        self.assertFalse(list(self.root.rglob("*.part")))

    def test_directory_sync_failure_leaves_verified_cache_bytes_for_retry(self):
        for label, publish, target in self.operations():
            if label == "pack":
                continue
            with self.subTest(operation=label):
                with self.observe("directory") as events, self.assertRaisesRegex(OSError, "directory sync failure"):
                    publish()
                self.assertEqual(events, ["file", "link", "directory"])
                inode = target.stat().st_ino
                self.assertEqual(target.read_bytes(), self.content)
                with self.observe() as retry:
                    publish()
                self.assertEqual(retry, ["file", "directory"])
                self.assertEqual(target.stat().st_ino, inode)

    def test_failed_archive_directory_sync_never_reports_success_or_overwrites(self):
        with self.observe("directory") as events, self.assertRaisesRegex(OSError, "directory sync failure"):
            self.pack()
        self.assertEqual(events, ["file", "link", "directory"])
        self.assertEqual(read_bundle(self.output, self.pin, max_bytes=4096), {"checkpoint": self.content})
        with self.assertRaises(FileExistsError):
            self.pack()
        self.assertEqual(self.output.read_bytes(), self.original.read_bytes())
