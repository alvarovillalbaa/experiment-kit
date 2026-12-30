# Lossless artifact deltas v1

Last updated: 2026-11-20

`research_artifacts.delta.encode_delta` takes immutable `base` and `target`
bytes, their expected `ArtifactRef` values and a required `max_bytes`.
`restore_delta` takes the base bytes, pinned delta bytes, and independent
references for the base, delta and target. Both operations validate SHA-256
and any length supplied in the references. A caller can use an empty base
to produce a self-contained compressed full artifact in the same envelope.

```python
from hashlib import sha256
from research_artifacts import ArtifactRef
from research_artifacts.delta import encode_delta, restore_delta

def reference(data):
    return ArtifactRef(sha256(data).hexdigest(), len(data))

base, target = b"update=1\nparams=abc\n", b"update=2\nparams=abc\n"
base_ref, target_ref = reference(base), reference(target)
delta = encode_delta(base, target, base_ref=base_ref, target_ref=target_ref, max_bytes=4096)
delta_ref = reference(delta)  # Retain this pin independently for the reader.
assert restore_delta(base, delta, base_ref=base_ref, target_ref=target_ref,
                     delta_ref=delta_ref, max_bytes=4096) == target
```

## Format and bounds

The binary header contains the eight bytes `RADLT1\0\0`, unsigned 32-bit
big-endian lengths for base and target, then the base and target SHA-256
digests as two 32-byte values. Its 80 bytes are followed by one complete
zlib stream with compression level 6 and a preset dictionary consisting
of the last 32,768 bytes of the base. Producer zlib versions can produce
different encoded bytes. Pin the actual stored delta.
[Python zlib reference](https://docs.python.org/3/library/zlib.html)

The zlib header's `FDICT` flag must be set for a nonempty base and clear
for an empty base. The reader checks this before inflation. The zlib
decoder checks the indicated dictionary identifier when it opens the
stream. The outer delta header separately binds the complete base by
SHA-256.
[Zlib header specification](https://www.rfc-editor.org/rfc/rfc1950.html#section-2.2)

The byte cap is 1 through 16 MiB and applies separately to each complete
base, target and encoded delta. The decoder sets its output limit from the
verified target length in the header, with one additional byte to detect an
overlong stream. It rejects incomplete streams, extra trailing bytes, and
any reconstructed target that disagrees with the expected pin. The format
works on in-memory bytes and does not require a filesystem or network API.

## Store and recover

A storage owner supplies the schedule and keeps each required base for as
long as its deltas are retained. A consumer can reconstruct a delta relative
to one periodically saved full base by reading only the two encoded payloads
and their trusted references. Keep optimizer checkpoints and portable weights
as distinct streams when consumers need different artifacts. The byte layer
does not interpret weights, sampler state, model compatibility or permissions.
[Worked theory example](../references/theory.md#store-full-anchors-and-lossless-deltas) ·
Lab replay (local Lab record `docs/results/2026/11-20/checkpoint-deltas.md`)
