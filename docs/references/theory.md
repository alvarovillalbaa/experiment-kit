# Records, validation, and reproducibility

Last updated: 2026-11-19

## Why record identity before execution

A result is easier to inspect when it identifies the question, code, inputs,
resource assumptions, and randomness that produced it. The common record stores
those declarations without coupling them to a model family.
[Pineau et al.](https://www.jmlr.org/papers/v22/20-303.html) discuss reproducibility
as a means of checking research reliability; a valid record is one small input
to that process, not a completed reproduction.

An input URI says where bytes are expected; SHA-256 says which bytes are
expected. Validation checks that both fields have the required shape. It does
not resolve the URI, verify the bytes, or prove that `code_ref` is immutable.
Artifact materialization/integrity and experiment execution keep their own owners.

An execution envelope can carry its own identifier alongside the common
record. A consumer that sends both declarations should check that they name
the same execution before using either as an external key. Record shape
validation alone cannot check a second value that lives outside the record.
[Lab to Open Evals example](../../../lab/docs/references/open-evals-integration.md#bind-a-trace-to-one-record-and-interval)

## Bind declared and observed inputs

Suppose a record requests an input under `fixture:hello`. The digest
identifies the six bytes `b"hello\n"`. A lock also binds the record
itself, so reusing the same artifact for a changed experiment produces
a different lock. Here the example constructs a byte observation in
memory. A file-backed consumer obtains it from its verifier.

```python
from hashlib import sha256
import json
from experiment_kit.input_lock import InputObservation, build_input_lock, check_input_lock

payload = b"hello\n"
expected = "5891b5b522d5df086d0ff0b110fbd9d21bb4fc7163af34d08286a2e846f6be03"
raw_record = json.dumps({
    "schema_version": 1, "experiment_id": "hello", "kind": "readback",
    "objective": "check recorded input bytes", "code_ref": "local@example", "seed": 0,
    "inputs": [{"uri": "fixture:hello", "sha256": expected}],
    "resources": {"device": "cpu", "gpus": 0},
}).encode("utf-8")
observation = InputObservation("fixture:hello", sha256(payload).hexdigest(), len(payload))
lock = build_input_lock(raw_record, [observation])
check_input_lock(raw_record, lock, [observation])
```

Changing the newline from LF to CRLF changes both the digest and the
length. A source path can also change while a previously named cache
entry still verifies. The record keeps the declared locations, and the
lock records which byte identities the caller observed. A detached reader
needs a trusted expected digest for the lock and fresh observations from
the content it actually uses. Matching hashes establish byte equality
under that anchor. Trust in the producer and scientific interpretation
require their own evidence. [Input lock contract](../specs/input-lock-v1.md)

## Two profiles serve different consumers

`validate_record` accepts a small common record, including CPU work with zero
GPUs. `validate_spec` is the legacy LLM profile: provider, model, resources,
data, checkpointing, budget, and gates have model-workload requirements.
A common CPU study should not invent a model, tokenizer, or provider just to
satisfy that separate profile.

The legacy profile validates the shape of a declaration. For example,
`"gates": ["checkpoint_resumes"]` declares what a later run should show.
`"gates": [{"checkpoint_resumes": true}]` puts a claim where the profile
expects a label, so validation points to `gates[0]`. A successful validation
of the first form still requires comparing an interrupted run with an
uninterrupted one to establish resume behavior. The same distinction applies
to artifact references. A nonblank manifest path passes a field check, and
its actual bytes need a separate integrity check.
[Legacy field contract](../specs/legacy-llm-spec.md)

```python
from experiment_kit import validate_record

record = {
    "schema_version": 1, "experiment_id": "cpu-example", "kind": "numerical",
    "objective": "check an arithmetic invariant", "code_ref": "fixture@revision",
    "seed": 0, "inputs": [], "resources": {"device": "cpu", "gpus": 0},
}
assert validate_record(record) == []
assert "seed must be a non-negative integer" in validate_record({**record, "seed": True})
```

## Types and non-finite numbers matter

Python's boolean type is a subtype of integer, but `true` is not an experiment's
GPU count. Numeric validation excludes booleans explicitly. NaN also defeats a
simple lower-bound comparison because comparisons such as `NaN < 0` are false.
The legacy numeric helpers therefore reject non-finite floats before accepting
a positive or non-negative quantity. Utilization must also not exceed one.
Malformed top-level or stage values return
issues rather than crashing the validator.

[Regression tests](../../tests/regression/test_llm_validation.py) cover those
failures. [Record tests](../../tests/unit/test_record_invariants.py) cover
resource consistency, input-reference shape, and accumulated independent issues.

## A byte document must resolve to one set of declarations

An object represents a mapping from names to values. If two entries
name the same field, readers may keep the first value, keep the last
value, or reject the object. For example, `{"gpus": 2, "gpus": 4}` can
change the predicted elapsed time of the same job. A decoded Python
dictionary has already lost the duplicate, so validating that dictionary
cannot recover the original choice. [RFC 8259, Objects](https://www.rfc-editor.org/rfc/rfc8259#section-4)

Both validation CLI profiles and the input lock check names as the
decoder reads each object's member pairs. The check follows JSON
string decoding. Thus `"gpus"` and `"\u0067pus"` are the same name, and
`"name"` in two separate objects is ordinary JSON. The readers also
reject `NaN` and infinities, including a numeral such as `1e400` that
overflows Python's floating-point representation. A nonzero numeral
such as `2e-324` can also round all the way to zero. The decoder checks
the significand for a nonzero digit before accepting a zero result.
`0e-400` is an exact zero and `3e-324` rounds to the smallest positive
float. Integer tokens remain Python integers.
[RFC 8259, Numbers](https://www.rfc-editor.org/rfc/rfc8259#section-6) ·
[RFC 8259, String Comparison](https://www.rfc-editor.org/rfc/rfc8259#section-8.3)

A strict parse and an input lock answer different questions. The
parse identifies one mapping for the accepted bytes. The lock hashes
the original bytes, so reformatting a valid object can leave its
declarations intact and still change its identity. In-memory validators
check the mapping their caller supplies. The CLI reports input/read
errors as exit 2 and profile validation issues as exit 1.
[CLI tests](../../tests/integration/test_cli_contract.py)
[Worked pricing handoff](../../../lab/experiments/legacy_spec_handoff/README.md#keep-explicit-zero-distinct-from-a-rounded-zero)

## A valid archive can still carry the wrong inputs

An archive digest identifies the transport file. An input-lock digest
identifies the selected mapping from logical roles to expected bytes under
one exact experiment record. A producer can exchange the full-checkpoint
and delta-archive roles and compute a correct digest for the resulting ZIP.
An independently retained lock still binds each role to its original
length and SHA-256. The reader rejects the exchange before reconstruction.

Suppose two declared roles point to the same six bytes. Deduplication can
store the payload once, so the physical content occupies six bytes. A
consumer budgeting all declared inputs counts twelve logical bytes. Each
role receives its own check even when the archive adapter serves both from
one cache entry. A budget of eleven bytes refuses the read before it opens
either role.

If the computation needs only one of those roles, selecting its URI succeeds
with a six-byte budget and invokes the callback once. The reader still checks
both declarations, including their agreement on size, against the complete
pinned lock. It verifies the bytes returned for the selected role. In compact
B03 replay, the archive adapter separately checks all archived objects before
Experiment Kit hands the selected operands to the metric calculation.
[Compact B03 replay](../../../lab/experiments/b03_evidence/README.md#replay-with-fewer-retained-payloads)

A successful locked read supplies exact operands to a consumer. The Lab
checkpoint experiment separately verifies the declared recipe, replays the
codec and resumes the trainers from reconstructed optimizer bytes. Those
steps establish replay behavior beyond transport and identity checks.
[Worked Lab example](../../../lab/docs/results/2026/11-20/checkpoint-delta-lock.md)

### Compare the observed inventory before selecting inputs

Suppose a consumer selects only the evaluation report. A replacement
archive carries the same evaluation bytes and a changed training-input
payload. Research Artifacts can verify the replacement archive against
its own digest and report the contents it found. A selected read still
gets the correct evaluation. If the consumer supplies the archive's
complete verified inventory, Experiment Kit also compares the observed
training-input digest with the original lock. The mismatch stops the
selected read before it calls the payload reader.

The independent pin identifies the intended lock, the observations
identify the payloads seen in the archive, and selected byte checks
verify what the payload reader actually returns. The three can therefore
disagree at different points in a handoff.
[Lab regression and verification](../../../lab/docs/results/2026/11-20/locked-input-inventory-preflight.md)

## Limits and next proof

The profiles validate declarations. Split independence, data rights, hardware
determinism, dependency compatibility and meaningful gates require separate
evidence. A fixed seed alone cannot make a changed algorithm or environment
reproduce a result.

Preserve the exact environment, immutable inputs, protocol, and observed outputs
beside a study. Keep validation success, execution success, reproduction, and
scientific support as separate claims.
