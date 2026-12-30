# Local artifact tests

Last updated: 2026-11-20

Run the T2 file and CLI cases from the checkout on Python 3.11+.

```sh
PYTHONPATH=src python3 -B -m unittest discover -s tests/integration -v
```

Tests use temporary authored files. They verify hash and length, byte bounds,
empty and multichunk inputs, corrupt entries, rejected path types, staging
cleanup after write and publication failures, and colliding concurrent
writers. The CLI cases check output and exit status through the module and
an archive run by isolated Python with site initialization disabled.

The readback checks cover returned bytes across multiple chunks,
source removal, a missing cache entry, same-size corruption, zero-byte
contents, size limits, and rejected symbolic links. The
Lab evidence replay (local Lab record `docs/results/2026/11-19/b03-evidence-replay.md`)
also exercises these readers through the packaged archive.

The length-bound regression measures how far materialization, local
readback and cache readback advance the stream. It covers zero-length
pins, a pin crossing the 64 KiB chunk boundary, and a caller limit
that is lower than, equal to, or used without a pinned length.
Worked checkpoint transfer (local Lab record `docs/results/2026/11-25/artifact-pinned-length.md`)

Bundle tests check binary determinism across source order and metadata,
alias deduplication, exact whole-file byte limits, competing publication,
failure cleanup, and rejection of changed or unexpected members. The
Lab B03 portable replay verifies the original record and lock from one ZIP
after removing the copied producer workspace and its staging cache.
Selected readback checks every member even when the caller retains none of
its payloads. Tests cover unique name selection, aliases, missing names, a
corrupt unselected object and the Python allocation bound for a large member.

Restore tests check an empty object, a multimegabyte input, source replacement
after the verified copy, invalid directory bounds, a corrupt late member
despite a valid cache hit, concurrent restoration and retry after a
publication failure. They also check that logical names never become file
paths and that a second restore preserves the existing file identities.

Publication tests trace real file and directory sync calls around the hard
link for materialization, bundle creation and restore. Injected file sync
errors prevent links. Injected directory sync errors propagate after links.
Cache retries verify the same inode and repeat both sync calls. A linked
archive can still be verified with an independent pin and a second pack
cannot overwrite it.

The delta suite checks empty and changed payloads, complete base identity
outside the dictionary window, invalid pins, bounded inflation, truncated
or concatenated streams, and reconstruction of the wrong target. It also
swaps valid compressed streams with opposite dictionary flags and checks
empty targets and one-byte bases. The Lab
study exercises standalone cold recovery and real optimizer continuation.
Lab resume evidence (local Lab record `docs/results/2026/11-20/checkpoint-deltas.md`)
