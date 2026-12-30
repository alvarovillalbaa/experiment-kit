# experiment-kit specification

Last updated: 2026-11-20

Status: implemented. The README describes the implemented primitive scope; the inherited blueprint includes future work.

## Responsibility

Common experiment metadata and the separate legacy LLM spec profile.

## First next work

- [ ] Keep common records small and versioned.
- [ ] Add family-specific profiles only when a real consumer needs them.

## Interfaces and composition

Both validation functions return issue lists for non-object inputs. The legacy
LLM profile checks the [documented field shapes](legacy-llm-spec.md), including
model architecture, artifact references, logging, gates and optional batch size.
Validation operates on declarations and leaves execution to downstream owners.

Use the public package API or CLI documented in the README. There is no import from Lab and no required evaluation service.

The separate [input lock contract](input-lock-v1.md) binds observations
to the exact record bytes. The existing record and LLM profiles retain
their validation contracts.
The locked reader checks fresh byte reads against an independently pinned
lock before returning the complete selected input set.

[Inherited blueprint](blueprint.md) preserves the relevant original design sections. Provider claims, dates, estimates, and unimplemented features there are historical requirements, not new measurements.

[Inherited backlog](backlog.md) records the original planning status; use the implementation status above for the current boundary.

## Acceptance

Source checks are available with an explicit source root; installation and wheel checks require the storage preflight and are tracked as separate proof.
