# Research artifacts agent instructions

- Read README.md and docs/specs/README.md before changing contracts.
- Own generic artifact resolution/transfer/cache/integrity and byte-level provenance.
- Use existing storage backends. Do not build a new object store or force a universal domain schema.
- Domain manifests, trainer resume compatibility and promotion policy retain their owners.
- Local materialization uses the v1 content-addressed cache contract. External storage adapters remain planned.
- Credentials remain out of references and Git. No implicit downloads or provider operations.
- Preserve exact historical fragments/hashes and run navigation/whitespace checks.
