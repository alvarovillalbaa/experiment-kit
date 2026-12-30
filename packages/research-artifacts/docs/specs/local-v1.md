# Local artifact materialization v1

Last updated: 2026-11-20

## Public interface

`materialize_local(source, cache_dir, reference, *, max_bytes)` accepts two
local paths and an `ArtifactRef(sha256, size_bytes=None)`. The expected digest
contains 64 lowercase hexadecimal digits. The optional length and required
byte limit are nonnegative integers. All counts and digests refer to raw bytes.
With an exact length, the verifier reads through at most one byte past the
smaller of `size_bytes` and `max_bytes`. This checks for trailing bytes.
If `size_bytes` is the tighter bound, an extra byte is a length mismatch.
If `max_bytes` is tighter or they are equal, it is a `max_bytes` error.
At EOF, a short file still fails the exact length check.
The CLI exposes those inputs through the source argument and
`--cache-dir`, `--sha256`, `--size-bytes` and `--max-bytes` flags.

Use an existing trusted cache directory on a POSIX filesystem that supports
hard links and file and directory `fsync`. Keep its path and ancestors
stable during operation. Source files and cache entries must be regular
files. Local v1 rejects URI schemes and
symbolic links on the final source, directory or entry name. Directory-relative
publication and a fixed digest filename keep cache writes in the opened
directory.

## Materialization and retry

1. Look for the expected digest filename. Verify its bytes and limits when it
   exists, then sync the file and the cache directory before returning
   `reused`. This can succeed when the requested source file is unavailable.
2. Otherwise stream the source into a unique hidden stage beside the final
   entry. Bound staged bytes by the caller's limit and any exact length,
   then verify the digest and flush and sync the staged file before linking it.
3. Publish with an exclusive hard link and remove the staging name. Sync the
   cache directory before returning `created`. A competing writer verifies
   and syncs the winning file and syncs the directory before returning
   `reused`. A mismatched entry raises an error and stays available for inspection.

On exceptions that unwind through the process, staging cleanup runs before
control returns. A directory sync error after linking can leave a verified
digest entry visible. A retry rechecks and syncs that entry or creates it
when absent. In the event of a process kill, leftover `.part` names are
outside the published digest namespace. Power-loss durability, eviction
and orphan-stage collection are outside v1.

## Receipt

| Field | Meaning |
| --- | --- |
| `schema` | `research-artifacts.local-materialization/v1` |
| `outcome` | `created` or `reused` |
| `source_path` | Absolute path supplied for the request. Cache reuse may occur without opening it. |
| `artifact_path` | Absolute cache path for the verified digest |
| `expected` | Caller-supplied `sha256` and optional `size_bytes` |
| `observed` | Verified `sha256` and measured `size_bytes` |

The API raises `ArtifactError` for contract and integrity failures and
`OSError` for filesystem failures. The CLI writes one JSON receipt on
success. A failed operation exits with code 1 and reports a diagnostic on
stderr. Argument syntax errors exit with code 2.

The receipt describes the bytes observed during this operation. Consumers
retain their own content and compatibility checks when opening the path.
See [byte identity and publication](../references/theory.md) for the rationale.

## Read verified bytes

`research_artifacts.readback.read_local(source, reference, max_bytes=...)`
returns bytes from an explicit source file. Its companion
`read_cached(cache_dir, reference, max_bytes=...)` reads the digest entry
directly and needs no source argument. Both use the same reference, byte
bound, regular-file requirements and raw digest checks as materialization.
An absent cache entry raises `FileNotFoundError`. A corrupt, out-of-bounds,
or wrong-length entry fails before any byte payload is returned. The
reader performs no materialization or cache repair.

Use a bound small enough to hold the result in memory. The returned
bytes come from the same file descriptor and stream as the verification.
Keep the trusted parent paths stable throughout the operation.

This example reads an existing cache entry containing the hello fixture.

```python
from research_artifacts import ArtifactRef
from research_artifacts.readback import read_cached

reference = ArtifactRef("5891b5b522d5df086d0ff0b110fbd9d21bb4fc7163af34d08286a2e846f6be03", 6)
assert read_cached(".cache/artifacts", reference, max_bytes=6) == b"hello\n"
```

An application that must verify current contents at several declared
aliases should directly read each additional source path. A valid cache
entry can satisfy a digest lookup while a named source has changed.
Lab's B03 evidence handoff (local Lab record `docs/results/2026/11-19/b03-evidence-replay.md`)
uses both modes.
