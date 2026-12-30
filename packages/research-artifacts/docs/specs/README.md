# Artifact operations contract

Last updated: 2026-12-26

The [local v1 contract](local-v1.md) implements byte-verified materialization
and cache reuse. [Portable bundle v1](portable-bundle-v1.md) carries a verified
set of cache objects as one pinned archive and can restore them into an
existing local cache. This page describes the broader component targets.
The [delta v1 contract](delta-v1.md) adds byte-exact compression against a
pinned base, with separate base, delta and target verification.

## Inputs and outputs

An operation supplies an explicit immutable URI/revision or backend object identity,
expected content hash, optional length, destination, backend adapter and limits.
Authentication is configured separately and never embedded in public references.

Planned operations are resolve/materialize, verify, publish/transfer and cache
inspection. Each returns the requested source identity, observed hash/length,
destination or immutable published reference, outcome and measurement coverage.
Unknown source version, duration or cost remains unknown.

## Integrity and lifecycle requirements

- Fail on hash/length mismatch, incomplete writes, unsafe destinations or
  unsupported schemes. Do not return a partially materialized artifact as valid.
- Verify existing cached bytes, preserve immutable identities and isolate
  task-owned staging before promoting a verified result.
- Keep data and logs free of embedded credentials. Define overwrite/collision
  policy explicitly; never silently replace a different immutable object.
- Use existing local/object-store backends. Keep optional adapters independent.
- A verified byte hash does not establish data rights, model compatibility,
  trustworthy execution, evaluation quality or scientific correctness.

## First implementation and acceptance

- [x] Select one local-file backend and explicit reference/receipt version.
- [x] Verify a tiny known fixture, corrupt bytes, wrong length and missing input.
- [x] Prove cache hit validation and partial-write/collision failure behavior.
- [x] Demonstrate standalone materialization and consumption by another process.
- [x] Add an explicitly selected [S3 version reader](s3-v1.md) using the local publication path.

Local v1 uses a standalone standard-library archive. Wheel installation and
external backends have their own acceptance scope.
