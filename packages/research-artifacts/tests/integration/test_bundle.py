"""T2 deterministic publication and bounded readback of complete portable bundles."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
from struct import pack_into
from tempfile import TemporaryDirectory
import tracemalloc
import unittest
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from research_artifacts import ArtifactError, ArtifactRef
from research_artifacts import bundle
from research_artifacts.bundle import _info, pack_cached, read_bundle


def reference(raw):
    return ArtifactRef(sha256(raw).hexdigest(), len(raw))


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.cache = self.root / "cache"
        self.cache.mkdir()
        self.target = self.root / "bundle.zip"
        self.limit = 512 * 1024
        self.payload = b"evidence\n" * 10000
        self.ref = reference(self.payload)
        self.empty = reference(b"")
        for value in (self.payload, b""):
            (self.cache / reference(value).sha256).write_bytes(value)
        self.entries = {"role:évidence": self.ref, "alias": self.ref, "empty": self.empty}

    def pack(self, **kwargs):
        return pack_cached(self.cache, kwargs.get("entries", self.entries), kwargs.get("target", self.target),
                           max_bytes=kwargs.get("limit", self.limit))

    def read(self, pin, **kwargs):
        return read_bundle(kwargs.get("target", self.target), pin, max_bytes=kwargs.get("limit", self.limit))

    def test_deterministic_archive_independent_of_order_paths_and_owner_metadata(self):
        pin = self.pack()
        alternate = self.root / "renamed.zip"
        (self.cache / self.ref.sha256).chmod(0o644)
        reference_again = self.pack(entries=dict(reversed(list(self.entries.items()))), target=alternate)
        self.assertEqual(pin, reference(self.target.read_bytes()))
        self.assertEqual(pin, reference_again)
        self.assertEqual(self.target.read_bytes(), alternate.read_bytes())
        with ZipFile(self.target) as archive:
            self.assertEqual(archive.namelist(), ["manifest.json", *sorted("blobs/" + ref.sha256
                                                                          for ref in (self.ref, self.empty))])
        for path in self.cache.iterdir():
            path.unlink()
        self.cache.rmdir()
        result = self.read(pin)
        self.assertEqual(result, {"role:évidence": self.payload, "alias": self.payload, "empty": b""})
        self.assertIs(result["role:évidence"], result["alias"])

    def test_exact_archive_size_cap_covers_framing(self):
        first = self.pack()
        exact = self.root / "exact.zip"
        self.assertEqual(self.pack(target=exact, limit=first.size_bytes), first)
        short = self.root / "short.zip"
        with self.assertRaisesRegex(ArtifactError, "max_bytes"):
            self.pack(target=short, limit=first.size_bytes - 1)
        self.assertFalse(short.exists())
        with self.assertRaisesRegex(ArtifactError, "max_bytes"):
            self.read(first, limit=first.size_bytes - 1)

    def test_selected_payloads_keep_the_verified_inventory_and_shared_aliases(self):
        pin = self.pack()
        entries, selected = bundle.read_bundle_selection(self.target, pin,
            names=("role:évidence", "alias"), max_bytes=pin.size_bytes)
        self.assertEqual(entries, self.entries)
        self.assertEqual(selected, {"role:évidence": self.payload, "alias": self.payload})
        self.assertIs(selected["role:évidence"], selected["alias"])
        self.assertEqual(bundle.read_bundle_selection(self.target, pin, names=(), max_bytes=pin.size_bytes),
                         (self.entries, {}))
        for names in ("alias", ("alias", "alias"), ([],), ("unlisted",)):
            with self.subTest(names=names), self.assertRaises(ArtifactError):
                bundle.read_bundle_selection(self.target, pin, names=names, max_bytes=pin.size_bytes)

    def test_selection_streams_large_unselected_members_without_buffering_them(self):
        large = b"evidence\x00\n" * 600_000
        large_ref = reference(large)
        (self.cache / large_ref.sha256).write_bytes(large)
        pin = self.pack(entries={"needed": self.empty, "large": large_ref}, limit=len(large) + 4096)
        tracemalloc.start()
        try:
            entries, selected = bundle.read_bundle_selection(self.target, pin, names=["needed"], max_bytes=pin.size_bytes)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertEqual(entries, {"needed": self.empty, "large": large_ref})
        self.assertEqual(selected, {"needed": b""})
        self.assertLess(peak, 2 * 1024 * 1024)

    def test_selection_accepts_immutable_nested_bytes_without_a_temporary_file(self):
        pin = self.pack()
        raw = self.target.read_bytes()
        self.target.unlink()
        with patch.object(bundle.tempfile, "TemporaryFile", side_effect=AssertionError("nested bytes were restaged")):
            entries, selected = bundle.read_bundle_selection(raw, pin, names=("alias", "role:évidence"),
                                                             max_bytes=len(raw))
            self.assertEqual(entries, self.entries)
            self.assertEqual(selected, {"alias": self.payload, "role:évidence": self.payload})
            self.assertIs(selected["alias"], selected["role:évidence"])
            self.assertEqual(bundle.read_bundle_selection(raw, pin, names=(), max_bytes=len(raw)), (entries, {}))
            for ref, limit, reason in (
                (ArtifactRef("0" * 64, len(raw)), len(raw), "SHA-256 mismatch"),
                (ArtifactRef(pin.sha256, len(raw) - 1), len(raw), "byte length mismatch"),
                (ArtifactRef(pin.sha256), len(raw) - 1, "exceeds max_bytes"),
            ):
                with self.subTest(reason=reason), self.assertRaisesRegex(ArtifactError, reason):
                    bundle.read_bundle_selection(raw, ref, names=("alias",), max_bytes=limit)

    def test_invalid_declaration_fails_before_publication(self):
        for entries in ({}, {"": self.ref}, {"malformed\ud800": self.ref}, {"\nname": self.ref},
                        {"a" * 513: self.ref}, {"unknown-size": ArtifactRef(self.ref.sha256)},
                        {"alias": self.ref, "conflicting": ArtifactRef(self.ref.sha256, 1)},
                        {str(i): self.ref for i in range(513)}):
            with self.subTest(count=len(entries)), self.assertRaises(ArtifactError):
                self.pack(entries=entries)
            self.assertFalse(self.target.exists())

    def test_failed_cache_verification_leaves_no_bundle_or_stage(self):
        path = self.cache / self.ref.sha256
        path.write_bytes(b"!" * len(self.payload))
        with self.assertRaisesRegex(ArtifactError, "SHA-256"):
            self.pack()
        self.assertEqual({p.name for p in self.root.iterdir()}, {"cache"})
        self.assertEqual(path.read_bytes(), b"!" * len(self.payload))
        path.unlink()
        with self.assertRaises(FileNotFoundError):
            self.pack()
        self.assertEqual({p.name for p in self.root.iterdir()}, {"cache"})

    def test_concurrent_writers_publish_once_without_clobbering(self):
        def attempt():
            try:
                return self.pack()
            except FileExistsError:
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: attempt(), range(2)))
        self.assertEqual(results.count(None), 1)
        pin = next(item for item in results if item is not None)
        self.assertEqual(self.read(pin)["alias"], self.payload)
        self.assertFalse(list(self.root.glob(".artifact-bundle-*")))

    def rewrite(self, rows, name="modified.zip", *, compression=None):
        target = self.root / name
        with ZipFile(target, "w") as zipped:
            for member, data in rows:
                zipped.writestr(_info(member, len(data)), data, compress_type=compression)
        return target, reference(target.read_bytes())

    def rows(self):
        self.pack()
        with ZipFile(self.target) as zipped:
            return [(member.filename, zipped.read(member)) for member in zipped.infolist()]

    def test_missing_extra_or_reordered_members_are_rejected(self):
        rows = self.rows()
        cases = (rows[:-1], [*rows, ("unused", b"")], [rows[0], *reversed(rows[1:])])
        for i, changed in enumerate(cases):
            target, pin = self.rewrite(changed, f"modified-{i}.zip")
            with self.subTest(i=i), self.assertRaisesRegex(ArtifactError, "inventory|archive size"):
                self.read(pin, target=target)

    def test_pinned_stored_format_and_canonical_manifest_are_required(self):
        rows = self.rows()
        target, pin = self.rewrite(rows, compression=ZIP_DEFLATED)
        with self.assertRaisesRegex(ArtifactError, "stored ZIP profile"):
            self.read(pin, target=target)
        manifest = json.loads(rows[0][1])
        manifest["entries"].reverse()
        changed = (json.dumps(manifest, separators=(",", ":"), sort_keys=True) + "\n").encode()
        target, pin = self.rewrite([("manifest.json", changed), *rows[1:]], "reordered.zip")
        with self.assertRaisesRegex(ArtifactError, "canonical"):
            self.read(pin, target=target)

    def test_changed_blob_rejected_even_when_outer_digest_and_zip_crc_are_current(self):
        rows = self.rows()
        changed_rows = [(name, b"?" * len(data) if name == f"blobs/{self.ref.sha256}" else data)
                        for name, data in rows]
        target, pin = self.rewrite(changed_rows)
        with self.assertRaisesRegex(ArtifactError, "SHA-256"):
            self.read(pin, target=target)
        for source in (target, target.read_bytes()):
            with self.subTest(source_type=type(source)), self.assertRaisesRegex(ArtifactError, "SHA-256"):
                bundle.read_bundle_selection(source, pin, names=("empty",), max_bytes=pin.size_bytes)

    def test_all_readers_require_local_headers_to_match_the_directory(self):
        pin = self.pack()
        original = self.target.read_bytes()
        with ZipFile(self.target) as archive:
            offset = archive.getinfo(f"blobs/{self.ref.sha256}").header_offset
        reader_cache = self.root / "restored"
        reader_cache.mkdir()
        readers = {
            "full": lambda target, ref: self.read(ref, target=target),
            "selected": lambda target, ref: bundle.read_bundle_selection(
                target, ref, names=("empty",), max_bytes=self.limit),
            "restore": lambda target, ref: bundle.restore_bundle(
                target, ref, reader_cache, max_bytes=self.limit),
        }
        cases = (
            ("manifest compression", 8, "<H", ZIP_DEFLATED),
            ("unselected blob time", offset + 10, "<H", 1),
            ("unselected blob size", offset + 22, "<I", len(self.payload) + 1),
        )
        altered = self.root / "local-header.zip"
        for field, position, fmt, value in cases:
            raw = bytearray(original)
            pack_into(fmt, raw, position, value)
            altered.write_bytes(raw)
            ref = reference(raw)
            self.assertEqual(ref.size_bytes, pin.size_bytes)
            self.assertNotEqual(ref.sha256, pin.sha256)
            for mode, reader in readers.items():
                with self.subTest(field=field, mode=mode):
                    with self.assertRaisesRegex(ArtifactError, "local ZIP header"):
                        reader(altered, ref)
                    self.assertEqual(list(reader_cache.iterdir()), [])

    def test_consistent_local_headers_can_be_in_a_different_physical_order(self):
        rows = self.rows()
        target = self.root / "physical-order.zip"
        with ZipFile(target, "w") as archive:
            for name, data in reversed(rows):
                archive.writestr(_info(name, len(data)), data)
            # The central directory keeps canonical order while the local stream is reversed.
            archive.filelist.reverse()
        with ZipFile(target) as archive:
            self.assertEqual([(name, archive.read(name)) for name in archive.namelist()], rows)
        self.assertEqual(self.read(reference(target.read_bytes()), target=target),
                         {"role:évidence": self.payload, "alias": self.payload, "empty": b""})

    def test_same_size_outer_mutation_fails_the_external_pin(self):
        pin = self.pack()
        raw = bytearray(self.target.read_bytes())
        raw[70] ^= 1
        self.target.write_bytes(raw)
        with self.assertRaisesRegex(ArtifactError, "SHA-256"):
            self.read(pin)
