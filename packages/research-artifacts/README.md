# research-artifacts

<!-- project-family:start -->
> **Project family:** [AI Research Lab](https://github.com/alvarovillalbaa#ai-research-lab) · **Area:** Research artifacts
<!-- project-family:end -->

Last updated: 2026-12-30

Resolve, transfer, cache and verify research artifacts through existing storage backends.

**Status:** Local materialization is available from source, a local wheel and
a standalone Python archive. The [versioned S3 reader](docs/specs/s3-v1.md)
uses the same cache and an explicitly supplied client. Its source checks
use offline responses only.

## Verify the hello fixture

On a POSIX filesystem with hard links, run from this checkout with
Python 3.11 or later:

```sh
mkdir -p .cache/artifacts
PYTHONPATH=src python3 -B -m research_artifacts examples/hello.txt \
  --cache-dir .cache/artifacts --size-bytes 6 --max-bytes 6 \
  --sha256 5891b5b522d5df086d0ff0b110fbd9d21bb4fc7163af34d08286a2e846f6be03
```

Read the receipt's `artifact_path` to get the six verified bytes. The first
run reports `created`. Repeating the command rechecks the cache entry and
reports `reused`. See the [local v1 contract](docs/specs/local-v1.md),
[worked explanation](docs/references/theory.md) and [tests](tests/README.md).

For standalone local use, build an archive with
`python3 -B -m zipapp src -o .cache/research-artifacts.pyz`. Run it with
`python3 -I -S -B .cache/research-artifacts.pyz` and the same arguments.

For consumers that need the verified bytes directly,
`research_artifacts.readback.read_local` reads an explicit source and
`read_cached` reads a digest entry without a source path. Both enforce
a caller-supplied byte limit and return bytes from the verified stream.
[Readback contract](docs/specs/local-v1.md#read-verified-bytes)

Use [portable bundles](docs/specs/portable-bundle-v1.md) to carry a verified
set of cache objects and their logical names in one independently pinned
file. A new reader can consume the verified bytes without a producer cache.
Use [selected readback](docs/specs/portable-bundle-v1.md#read-selected-payloads)
to verify the full inventory and keep only a few payloads in memory.
Use [bundle restoration](docs/specs/portable-bundle-v1.md#restore-to-a-cache)
to seed a local cache for consumers that only know individual digests.
For checkpoint history, [lossless deltas](docs/specs/delta-v1.md) store one
target relative to a pinned base and return its byte-exact contents to a
consumer after verification.

## Local wheel

Use the installed `research-artifacts` command with the same arguments as
the hello fixture above. Python callers can import `research_artifacts`.
The standalone archive continues to use the checkout's `src/__main__.py` shim.
Build and verify a local wheel (local Lab record `docs/references/local-wheel-verification.md`)

## Independent use and target contract

A caller supplies a source path, an expected SHA-256 and optional byte length,
an existing cache directory and a required byte limit. Local verification
returns a versioned receipt. Future backends will need their own explicit
source identities and policies.

[Specification and acceptance](docs/specs/README.md) ·
[Reference example](examples/artifact-ref.json) ·
[Source lineage](docs/provenance/lineage.json)

This product can serve an external trainer or application without Lab. It uses
existing local/object-storage implementations. Model-data retains dataset/split
semantics; model-architectures and trainers retain weight/state compatibility;
model-serving retains runtime loading; research-controller retains promotion.
Experiment-kit validates research records and references rather than remote bytes.

Generic provenance records bytes, source/backend identity, hashes and optional
parent references. Domain-specific lineage and release decisions stay with their
producers. This is not a mandatory shared schema or centralized registry service.

MIT covers authored code, documentation and examples. External artifacts
retain their own rights. The historical `fixture://` reference illustrates a
source identity. Local v1 accepts filesystem paths. Keep credentials,
datasets and model weights outside Git.

[References](REFERENCES.md) · [Sources](SOURCES.md) · [Evidence limits](GAPS.md)
