# Experiment input lock v1

The `experiment_kit.input_lock` module binds a common research record
to explicit artifact observations. It uses the existing v1 record
validator. An observation supplies the requested URI identity, the
observed raw SHA-256, and the observed byte length. The caller owns
artifact selection and verification.

| API | Contract |
| --- | --- |
| `declared_inputs(record_bytes)` | Return ordered pairs of URI and expected digest from the exact record bytes. |
| `InputObservation(uri, sha256, size_bytes)` | Immutable observation with a lowercase SHA-256 and a nonnegative integer byte length below 2⁶³. |
| `build_input_lock(record_bytes, observations)` | Match every declaration exactly once and return canonical lock bytes. |
| `check_input_lock(record_bytes, lock_bytes, observations)` | Rebuild from supplied observations and require exact equality with the saved lock. |
| `read_locked_inputs(record_bytes, lock_bytes, *, expected_lock_sha256, reader, max_total_bytes, uris=None, observed_inputs=None)` | Verify the complete pinned canonical lock, optionally reconcile a complete observed inventory, and return an ordered mapping of verified selected payloads. |

The record is at most 1 MiB of UTF-8 JSON with unique object keys and
finite numbers. Nonzero floating-point literals must stay nonzero on
decode. A lock supports up to 512 declarations, with one entry
per URI and up to 512 UTF-8 bytes per URI. URI comparison uses exact
strings. Observation order may differ from record order. Several URIs
may refer to the same digest, and their observed sizes must agree.

The lock has schema `experiment-kit.input-lock/v1`, the SHA-256 of the
original record bytes, and an `inputs` array in declaration order. Each
row records `uri`, `sha256`, and `size_bytes`. JSON output sorts object
keys, uses compact separators, and ends with a newline. A change to
the original record's formatting changes its lock identity.

## Read exact locked payloads

The reader checks the independently supplied lock digest and validates the
complete lock against the exact record bytes before invoking the callback.
Omit `uris` to read every declaration. Pass a list or tuple of up to 512
unique, exactly matching declared URIs to read a subset. An empty selection
accepts a zero budget without invoking the callback.

When a transport adapter already verified the whole artifact inventory,
pass its observations as `observed_inputs`. Supply a list or tuple with
one `InputObservation` per declared URI. The reader reconstructs the
complete lock from that inventory and the exact record before it calls
`reader`. Missing, extra, or mismatched observations fail even for
unselected inputs. The reader still checks the bytes returned for every
selected role.
[Worked inventory example](../references/theory.md#compare-the-observed-inventory-before-selecting-inputs)

The API compares the sum of the selected locked lengths with
`max_total_bytes`, a nonnegative integer below 2⁶³. Each selected logical
URI, including each selected alias of the same bytes, consumes its own
length. The callback receives one `InputObservation` per selected URI in
record declaration order. It selects the artifact source and returns
immutable `bytes`. The API checks each returned length and SHA-256 and
returns the mapping once every selected input passes. Callback errors
propagate to the caller.

```python
from experiment_kit.input_lock import read_locked_inputs

verified = read_locked_inputs(record_bytes, lock_bytes,
    expected_lock_sha256=retained_lock_digest,
    reader=lambda entry: verified_archive_members[entry.uri],
    max_total_bytes=2 * 1024 * 1024,
    uris=("evidence:protocol", "evidence:evaluation"),
    observed_inputs=observations_from_verified_archive)
```

The callback owns I/O, authentication and transport limits. Subset readback
establishes the identity of the returned payloads. Verification of an entire
archive is a separate adapter operation, including when its observations
are passed for comparison. The higher-level consumer checks the
recipe, code identity and suitability of the returned inputs for its operation.
[Lab's compact B03 replay](../../../lab/experiments/b03_evidence/README.md#replay-with-fewer-retained-payloads)

## Observation CLI

Use the independent CLI with a record and a JSON array of observation
objects.

```sh
python -m experiment_kit.input_lock record.json observations.json > input-lock.json
python -m experiment_kit.input_lock record.json observations.json --check input-lock.json
```

Construction writes the lock to stdout. A successful check prints
`OK`. Invalid declarations, observations, or an unequal lock fail with
exit code 1 and a diagnostic on stderr. The check compares the saved
lock with the supplied observations. Fresh byte evidence requires a
fresh read by the artifact adapter.

An experiment may carry the record, lock and payloads in one archive.
Rebuilding the lock from returned bytes still requires one observation per
declared URI, even where several URIs share one blob. The caller separately
checks the transport digest and the expected lock digest.

[Worked example and evidence limits](../references/theory.md)
