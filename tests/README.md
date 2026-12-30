# Experiment record tests

Last updated: 2026-11-20

From this checkout, without installing dependencies:

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Requires Python 3.11+. `unit/` uses T1 authored values for common record identity,
resources, hash/URI shape, non-coercion, accumulated issues, and input preservation.
`regression/` uses T1 values to reproduce malformed-input crashes and acceptance
of booleans/non-finite quantities in the legacy LLM validator. `integration/`
uses T2 temporary JSON files for CLI success, validation rejection, and read/parse
error outcomes. Every temporary directory is removed when its test ends.

Existing root modules retain their T2 checked-in example fixtures. New test
modules declare tiers in docstrings; unittest's `-s` selects a lane. No database,
provider operation, input-artifact materialization, or production data is used.
Read [theory](../docs/references/theory.md) for what record validity means.

The [legacy field matrix](unit/test_legacy_spec.py) checks each recognized
reference, section, gate and optional batch field against wrong native types.
It covers all ten stage labels, optional omissions, extension metadata,
and the order and independence of reported issues. Lab runs the module and
composition CLIs over the same cost-boundary example (local Lab record `experiments/legacy_spec_handoff/README.md`).

The input-lock suite checks exact record and lock bytes, one observation
per URI, case-sensitive identity, alias lengths, malformed JSON, legacy
validator compatibility, and native CLI behavior. Lab independently
checks those observations against Research Artifacts in the
B03 evidence handoff (local Lab record `docs/results/2026/11-19/b03-evidence-replay.md`).
Locked-reader tests check preflight before callbacks, order and per-alias
verification, missing or invalid expected digests, empty input and rejection
of late content mismatches. Lab's checkpoint replay (local Lab record `docs/results/2026/11-20/checkpoint-delta-lock.md`)
exercises the reader from a restored content-addressed cache.

Immutable code resolution, rights, data leakage, reproducible environments,
and scientific validity remain outside the record validators' proof. Read
the installation receipt for the exact wheel and isolated test scope.
