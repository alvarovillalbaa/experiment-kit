# Portable artifact bundles v1

Last updated: 2026-11-21

`research_artifacts.bundle.pack_cached(cache_dir, entries, destination,
max_bytes=...)` publishes a new ZIP archive. Supply a dictionary of 1–512
logical names mapped to `ArtifactRef` values with exact byte lengths. The
cache and the destination parent are existing trusted local directories
whose paths must stay stable during the operation. The destination
filesystem must support hard links and file and directory `fsync`.
Publication syncs a same-directory temporary file, links it exclusively
and removes its temporary name. The writer syncs the destination
directory before returning the archive reference. A competing writer
leaves the existing destination intact.

A sync error after linking can leave the archive visible without returning
its reference. An independent archive pin can verify those bytes with
`read_bundle`. A new publication attempt requires an unused destination.

`read_bundle(source, reference, max_bytes=...)` returns a dictionary of
logical names and verified bytes. Supply the expected archive SHA-256
independently of the archive. An optional archive length adds another
check. The reader takes no source directory or cache path and never
extracts archive entries onto the filesystem.

## Read selected payloads

```python
from research_artifacts.bundle import read_bundle_selection

entries, payloads = read_bundle_selection(archive_path, pinned_archive_ref,
                                          names=("record", "input-lock"),
                                          max_bytes=2 * 1024 * 1024)
```

`entries` contains every verified logical name mapped to its `ArtifactRef`.
`payloads` contains only the requested bytes. Supply a list or tuple of up
to 512 unique names. An empty selection returns the verified inventory and
an empty payload map. A missing name or a failed verification prevents any
result from being returned. Requested aliases of one digest share the same
immutable bytes.

For a filesystem path, the reader streams the pinned archive to a
temporary file in the system scratch directory. It verifies every distinct
member from that snapshot and retains the requested payloads in memory.
The snapshot is removed on exit. A caller that already holds an immutable
`bytes` value, such as a nested archive read from another bundle, can pass it
as `source`. The reader verifies its own expected archive reference and
opens those bytes in memory.

Size `max_bytes` for the complete archive, including metadata and framing.
If the archive reference includes an exact length, the shared verifier uses
it as a read and staging bound along with `max_bytes`.
Plan scratch space for a path snapshot and memory for any already-held
archive bytes, requested payloads, bounded ZIP metadata, and working buffers.
[Worked verification and retention example](../references/theory.md#verify-every-member-and-retain-selected-bytes)

## Restore to a cache

```python
from research_artifacts.bundle import restore_bundle
from research_artifacts.readback import read_cached

entries = restore_bundle(archive_path, pinned_archive_ref, existing_cache, max_bytes=2 * 1024 * 1024)
ref = entries["report"]
report_bytes = read_cached(existing_cache, ref, max_bytes=ref.size_bytes)
```

Supply the same independent archive reference and byte bound as for
`read_bundle`, plus an existing trusted local POSIX cache whose filesystem
supports hard links and file and directory `fsync`. The result maps logical
names to exact `ArtifactRef` values.
A name in the manifest is a label. Published files use digest names.

The restorer streams the verified archive into a private on-disk snapshot,
then parses and validates that snapshot. It checks the bounded classic ZIP
directory before loading ZIP metadata. It streams each member through the
hash and size checks, including members already available in the cache.
Existing cache entries are verified and synced. Missing members are
flushed and synced as staging files before any new links are published.
Scratch content uses at most the archive size plus the sum of missing member
sizes, with filesystem metadata and block allocation overhead in addition.

New objects are linked exclusively after full verification. A changed
member or preexisting corrupt entry leaves published entries as they were.
Publication is atomic for each digest. The restore cleans up its scratch
directory and syncs the cache directory before returning the named map.
If a link or directory sync fails, or a concurrent publisher supplies a
conflicting entry, verified objects may already be present. A retry checks
the archive again and reverifies and syncs existing cache objects. A process
kill can leave a private staging directory outside the digest namespace.
Host power-loss durability and automatic cleanup of abandoned directories
require their own verification.

The cache sync covers the object names inside the supplied directory.
A consumer that creates the cache and publishes its own readiness file
must also sync the directory entries it creates. If the consumer adds
a new replay directory, that includes the name of the replay directory
in its parent.
B03 publication order (local Lab record `experiments/b03_evidence/README.md`)

The B03 restore example (local Lab record `docs/results/2026/11-19/b03-cache-restore.md`)
uses a separate experiment input-lock check before publishing its replay metadata.

## Contents and limits

- `manifest.json` is canonical JSON with schema
  `research-artifacts.portable-bundle/v1` and an `entries` array sorted by
  logical name. Each entry has `name`, `sha256`, and `size_bytes`. Names
  are opaque strings up to 512 UTF-8 bytes without control characters.
- Each distinct digest appears once as `blobs/<sha256>`, with members
  sorted by digest. Aliases remain separate manifest entries and must
  agree on byte length. The returned aliases share immutable payload bytes.
- V1 stores members uncompressed with fixed ZIP metadata and no extra
  fields or comments. Each local member header must agree with its entry
  in the central directory. This check applies to every member, including
  those outside a selected read. The APIs apply `max_bytes` to the complete archive,
  including its manifest and framing, under a 1 GiB format cap. Choose a
  reader limit appropriate for the raw archive and its payloads in memory.
  [ZIP layout specification](https://pkware.cachefly.net/webdocs/casestudies/APPNOTE.TXT)

The writer computes the exact archive footprint before opening the cache
blobs, streams each distinct blob through the existing byte verifier, and
publishes only after all contents are verified. The reader hashes the
complete input, checks the manifest and member inventory, then verifies
each blob's length and digest before returning any payload.

## Worked example

Run from the Research Artifacts checkout on POSIX with the package
importable from `src`.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from research_artifacts import ArtifactRef, materialize_local
from research_artifacts.bundle import pack_cached, read_bundle

hello = ArtifactRef("5891b5b522d5df086d0ff0b110fbd9d21bb4fc7163af34d08286a2e846f6be03", 6)
with TemporaryDirectory() as task:
    root = Path(task)
    cache = root / "cache"
    cache.mkdir()
    materialize_local("examples/hello.txt", cache, hello, max_bytes=6)
    archive = root / "evidence.zip"
    pin = pack_cached(cache, {"fixture:a": hello, "fixture:b": hello}, archive, max_bytes=4096)
    assert read_bundle(archive, pin, max_bytes=4096) == {
        "fixture:a": b"hello\n", "fixture:b": b"hello\n",
    }
```

The two logical entries represent 12 bytes, while the archive has one
six-byte blob plus metadata and framing. Save the returned pin alongside
the experiment record or in a trusted handoff. The artifact owner verifies
transport and bytes. The consuming experiment checks whether the returned
inventory and semantics match its declared inputs.
