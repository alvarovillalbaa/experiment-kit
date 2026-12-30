# experiment-kit

<!-- project-family:start -->
> **Project family:** [AI Research Lab](https://github.com/alvarovillalbaa#ai-research-lab) · **Area:** Experiment records
<!-- project-family:end -->

Last updated: 2026-11-10

Validate reproducible research records independently of training frameworks.

**Status: implemented.** A standard-library Python 3.11+ library and CLI are present. Wheel construction and independent installation passed on Python 3.14.7; see the [installed acceptance receipt](docs/results/2026/11-10/installed-package.json).

## Records and artifact integrity

[research-artifacts](packages/research-artifacts/README.md) is the specification for an optional resolver. Record validation remains a standalone standard-library distribution. It never follows a URI. The resolver still needs implementation. The fixture in its examples directory exercises the proposed byte contract.

[2027 implementation plan](docs/roadmap/2027.md) · [Import revisions and original pull requests](docs/roadmap/imports.json)

The import records preserve the main tree and the later documentation review tree. The latter is the proposed package snapshot. Compare its Git tree ID with `git rev-parse HEAD:packages/NAME` at the migration revision. History and old revision links remain in the original repository. Review any later changes there before retiring its write path.

## Independent use

From this repository:

```sh
python3 -m pip install .
python3 -m experiment_kit.cli examples/cpu.json --profile record
python3 examples/quickstart.py
```

No sibling checkout, GPU, account, database, or network service is needed for these examples.

## Ownership

Common experiment metadata and the separate legacy LLM spec profile.

Outside this component: Dataset processing, model execution, scheduling, or scoring.

## Compose

Use independently, or register a pinned version in [Lab](https://github.com/alvarovillalbaa/ai-lab). A dependency on Lab is never required. Libraries connect through declared dependencies or explicit artifact/job interfaces.

[Specification and next work](docs/specs/README.md) · [Extraction provenance](docs/provenance/lab-provenance.json)

MIT applies to the code and authored documentation in this repository. External datasets, model weights, provider services, and third-party projects retain their own terms.

`validate_record` checks common record v1; `validate_spec` retains the legacy LLM profile. Common records require schema_version, experiment_id, kind, objective, code_ref, seed, inputs (URI/SHA-256 pairs), and resources (device/GPU count). They do not execute code or verify remote input bytes. LLM example configs are frozen test fixtures; integrated experiment configurations are maintained in Lab.

[References](REFERENCES.md) · [Sources](SOURCES.md) · [Evidence limits](GAPS.md)
