# Byte integrity, caches, and materialization

Last updated: 2026-11-21

The [local v1 contract](../specs/local-v1.md) applies these rules to a
filesystem cache. The same ideas inform the broader
[artifact operations spec](../specs/README.md).

## Location and identity are different properties

A URI or backend key tells a consumer where it may find bytes. An immutable
backend revision identifies a particular source object. An expected content
digest identifies bytes the consumer intends to accept. These complement one
another: a mutable location alone does not prevent a later read from changing.

For a byte sequence `b`, an integrity check compares `SHA256(b)` with the expected
digest and, when supplied, checks `len(b)` against the expected length. Python's
[`hashlib` reference](https://docs.python.org/3.11/library/hashlib.html) documents
byte input and incremental hashing. Hashing chunks in order computes the digest
of their concatenation; chunk boundaries do not create separate artifact identity.

This pure example matches the six bytes in the repository's
[hello fixture](../../examples/hello.txt):

```python
from hashlib import sha256

payload = b"hello\n"
expected = "5891b5b522d5df086d0ff0b110fbd9d21bb4fc7163af34d08286a2e846f6be03"
assert len(payload) == 6
assert sha256(payload).hexdigest() == expected
assert sha256(payload.rstrip()).hexdigest() != expected
```

The final assertion explains why text newline conversion can invalidate byte
identity even when a file looks unchanged in an editor. A digest match is useful
only against a trusted expected reference. It is not a signature, rights grant,
model-compatibility check, or proof of scientific correctness.

### Use the expected length as a read bound

The caller's byte limit protects its resource budget. An exact length adds
a bound from the identity being checked. If a reference expects six bytes
and the caller permits 1 MiB, the verifier needs at most seven bytes from
the stream. EOF after six allows the digest check to decide. A seventh
byte proves that the file cannot be the expected six-byte artifact. EOF
before six proves truncation even if the prefix was valid.

The bound on requested bytes is `min(expected length, caller limit) + 1`
when the expected length is known. The extra byte distinguishes exact fit
from overflow and is never written to a staged copy. This measures bytes
delivered by the verifier's stream. The filesystem and its buffers may
read larger blocks underneath it. When the reference omits a length, the
caller limit supplies the bound and SHA-256 establishes content identity.
Checkpoint bundle example (local Lab record `docs/results/2026/11-25/artifact-pinned-length.md`)

## A cache hit is another source of bytes

Content addressing uses the expected digest as the cache filename. If two
different source paths contain `b"hello\n"`, they refer to one cache entry
because their digests agree. The location of the bytes can change while the
expected digest stays fixed. In the [CLI example](../../README.md#verify-the-hello-fixture),
the first run writes an object under that name. The second hashes the stored
bytes again before reporting reuse. A cache entry with the correct filename and
the wrong bytes fails the same verification as a changed source file.

## Publish only after verification

An in-progress copy has a separate staging name. After the bounded copy
passes verification, the writer flushes the Python buffer and asks the
filesystem to sync the file. Then `os.link` gives the file a second name
under the digest. The final name appears with the full contents. When
two writers race, the link operation preserves the first entry, and the
second writer hashes those winning bytes before returning. Removing the
staging name leaves the published name attached to the file. This is the
publication property exercised in the concurrent and interrupted-write tests.
[Python link API](https://docs.python.org/3.11/library/os.html#os.link) ·
[System link and collision semantics](https://man7.org/linux/man-pages/man2/link.2.html)

The file and its directory store different information. The file holds
the bytes. The directory records which name refers to that file. Syncing
the file before linking requests writeback of the bytes. Syncing the
directory after linking and cleaning up the staging name requests writeback
of the final directory entry. The operation reports success after both
requests succeed. Filesystem and device behavior during sudden power loss
requires separate evidence. [Linux fsync manual](https://man7.org/linux/man-pages/man2/fsync.2.html) · [Apple fsync manual](https://developer.apple.com/library/archive/documentation/System/Conceptual/ManPages_iPhoneOS/man2/fsync.2.html)

For example, a file sync error while materializing the six-byte hello fixture
occurs before the digest name exists. If the directory sync fails instead,
the digest name may already point to all six bytes, and the caller still gets
an error. Retrying checks the contents at that name and repeats both sync
requests. It can report `reused` even if the original source is gone.

A content digest answers whether a consumer has an expected sequence of
bytes. A model loader has a second question: whether those bytes represent
the requested model and tokenizer. If you keep the model bytes identical
and change the expected tokenizer revision, the digest still agrees and the
model load fails. Domain owners also determine dataset splits, trainer
resume compatibility and promotion policy.

The serving handoff restores both model and tokenizer to a new cache.
Two tokenizers can have the same vocabulary projection and different
artifact digests. Serving can load either file as an artifact, but the
model accepts only the full tokenizer identity it declares.
Restored bundle and CPU worker checks (local Lab record `docs/results/2026/11-21/serving-artifact-launch.md`)

Two valid simulator snapshots can yield the same public observation and
different later rewards. The artifact reader uses the retained digest to
select one particular snapshot from the bundle. The environment reader
checks that the saved state follows from its initial state and recorded
actions.
Two-actor snapshot handoff (local Lab record `docs/results/2026/11-21/two-actor-snapshot-transport.md`)

The sliced-model archive illustrates the same boundary for structured
payloads. A bundle can verify all member hashes while a pin document
contains two decoded spellings of `candidate`. The Lab restorer requires
one digest per named role before it writes the replay directory.
Sliced-model pin validation (local Lab record `docs/results/2026/11-20/sliced-unique-json.md`)

## Checks for the local backend

The [tests](../../tests/README.md) use tiny authored files and exercise the
following boundaries.

| Case | Observable proof required |
| --- | --- |
| Known fixture | Expected and observed digest/length agree; consumer gets complete bytes |
| Changed byte, wrong length, or missing source | Explicit failure; no valid materialized result |
| Corrupted existing cache entry | Same integrity failure as a corrupted new transfer |
| Interrupted write | Staging remains distinguishable from valid output; cleanup ownership is explicit |
| File or directory sync failure | File sync failure precedes publication. Directory sync failure propagates even when verified bytes are visible |
| Existing different destination | Declared collision behavior; no silent replacement of an immutable object |
| Concurrent attempts | No consumer observes a partial or wrong result; identities and outcomes remain attributable |
| Unsupported scheme or destination | Explicit rejection without implicit transfer or unrelated writes |

Standalone archive verification covers local byte materialization and the
documented outcomes. An object-store adapter would add its own transfer,
identity and publication rules.

## Pin the container and its contents

A bundle keeps two kinds of identity. The caller's archive SHA-256 selects
the exact file, including the names and manifest. Each blob SHA-256 lets the
reader check how the archive's bytes satisfy the manifest. A new ZIP
checksum can describe a modified member accurately while that member still
differs from the selected SHA-256.

For example, two licenses can have different declared locations and the
same content digest. The bundle stores one blob and maps both names to it.
During capture, the experiment still needs an observation of each original
location if the provenance claim concerns both sources. During detached
replay, the experiment instead checks the bundle's names and observations
against its frozen input lock.
[Portable bundle example](../specs/portable-bundle-v1.md)

Compressing the same JSON twice with different gzip timestamps gives two
archive digests and one decoded-payload digest. `read_local` checks the
archive digest and returns those verified bytes. The caller can bound
decompression and check the payload digest from its own manifest. The
A27 timing study checks both archived copies of every case and groups
the decoded episodes by their original schedule and method.
A27 archive replay (local Lab record `docs/results/2026/11-20/information-timing-summary-replay.md`)

### Check both copies of ZIP member metadata

A stored ZIP puts a local header immediately before each payload. Its
central directory repeats fields such as compression method and byte length
so a reader can jump directly to a named member. A directory-based reader
can find a six-byte member even if its local header claims seven bytes.
A sequential reader using the local length can then consume the first byte
of the next header. The blob digest proves what was read through one
interpretation, and the archive digest selects the complete file. Neither
digest checks whether the two headers agree.

The portable bundle reader now checks each local header against its
directory entry before verifying payloads. In the B03 control, the source
license payload and its declared digest still match. Its local header claims
one extra byte, so inspection and both replay modes stop before emitting a
report. B03 regression and installed verification (local Lab record `docs/results/2026/11-20/portable-zip-header-consistency.md`)

## Verify every member and retain selected bytes

An inventory check might need a 16-byte record from a bundle that also holds
a 6 MiB result. The reader still has to check the large object's digest before
it can certify the entire named inventory. It can read that object in chunks
and discard each chunk after updating the digest. Only the small record needs
to remain in the returned payload map.

The temporary snapshot fixes the bytes between checking the full archive
digest and walking its members. That trades disk space for lower Python
memory use. Reading selected payloads can therefore reduce memory retention
while still reading and verifying every archive member. If a member outside
the selection fails its hash or size check, the reader returns an error before
exposing any requested payload. Experiment Kit can then use the complete
verified name-to-digest map to validate the input lock.
[Selected readback contract](../specs/portable-bundle-v1.md#read-selected-payloads) · B03 inventory check (local Lab record `docs/results/2026/11-20/bundle-selection-readback.md`)

If the selected payload is itself a portable bundle, the caller already
holds an immutable archive. The same reader can verify its reference and
walk its members from those bytes. In B16, the outer bundle carries both
the full and periodic schedules. The selected reader retains one inner
bundle. It checks every member of that bundle and reconstructs only the
requested checkpoint and any required anchor.
B16 selective checkpoint recovery (local Lab record `experiments/checkpoint_delta_lock/README.md`)

## Restore a verified set

Restoring a large bundle separates file size from retained memory. Stream
the file once into a private snapshot while hashing it. A ZIP reader
can then seek within those same bytes. Reopening the producer path after
hashing would let a different file arrive between verification and parsing.

The classic ZIP end record identifies the central directory. The v1
profile fixes the directory entry names and header widths, so the reader
can bound the directory before the ZIP library loads it. Member bytes
then move in chunks. The trade-off is temporary disk space for the checked
archive and the missing objects until publication. [ZIP format specification](https://pkware.cachefly.net/webdocs/casestudies/APPNOTE.TXT)

Suppose a bundle names two unique objects and the second fails verification.
Even when the first passed, the cache receives neither new entry. Once both
pass, two separate exclusive links install them. If the first link succeeds
and the second fails, the first entry is already verified and can be used
or reused on retry. The completed restore checks the whole set and syncs
the cache directory before returning the mapping. The calling experiment
can separately compare that mapping to the names and hashes in its own input lock.
[Restore contract](../specs/portable-bundle-v1.md#restore-to-a-cache)

## Store full anchors and lossless deltas

Two checkpoints often contain repeating byte sequences. A preset dictionary
lets a compressor refer to some of those sequences before it has seen them
in the new checkpoint. Delta v1 uses the last 32 KiB of a verified base as
the dictionary. The reader needs those same bytes to reconstruct the target.
The header binds the entire base, including bytes outside that window, so
two files with a common suffix retain distinct provenance.
[Python zlib reference](https://docs.python.org/3/library/zlib.html)

Suppose four independently compressed checkpoints would each occupy 100 KiB,
and a checkpoint relative to its preceding anchor occupies 30 KiB. Saving
updates 1 and 3 in full and updates 2 and 4 as deltas uses 260 KiB instead
of 400 KiB. To recover update 4, the reader decompresses update 3 and uses it
to restore update 4. No dependency on updates 1 and 2 enters that restore.
Losing update 3 makes update 4 unavailable until the exact base is recovered.

### Recover a group of checkpoints

For a periodic schedule, let `S` be the set of checkpoints you want.
Each delta adds its full anchor to the required set. Recovering the union
of `S` and its anchors counts any shared anchor once. For example, in the
B16 schedule, SFT weight updates 3 and 4 take two inflations together.
Update 3 is already one of the requested outputs and supplies the
dictionary for update 4. Two separate requests would inflate it twice.

A checkpoint's encoded member hash verifies the stored representation.
Its target hash verifies the result after inflation. The Lab batch reader
checks the complete encoded inventory, then restores only the requested
members and their anchors. Use this distinction when estimating cost.
Fewer inflations reduce decoding work. The reader still scans the input
bytes covered by the archive and membership checks.
Batch API and example (local Lab record `experiments/checkpoint_delta_lock/README.md`)

### Verify the dictionary declaration

Suppose update 4 has both a full encoding and a periodic encoding. Both
reconstruct the same checkpoint bytes. Replacing the zlib stream inside
the periodic header with the full stream leaves the target hash correct.
The new stream can also pass its own transport digest. It still carries
the wrong dependency declaration for the periodic entry.

The reader compares the zlib preset dictionary flag with the base length
before decompressing. A nonempty base requires the flag. An empty base
requires it to be clear. This check preserves the declared storage mode
even when the reconstructed target would have the correct bytes. The
flag records the dictionary requirement. The actual compression savings
come from comparing the stored sizes.
[Zlib header specification](https://www.rfc-editor.org/rfc/rfc1950.html#section-2.2) · Locked checkpoint regression (local Lab record `docs/results/2026/11-20/checkpoint-delta-dictionary.md`)

The comparison uses the same full compression on the baseline and the anchors.
Similar weights can produce small deltas while optimizer moments and sampler
state produce a different savings profile. The Lab replay measures both and
tests continuation from verified optimizer bytes. That verifies compatibility
in the same runtime under the frozen trainer inputs. A reader that only
reconstructs bytes needs separate evidence of trainer compatibility.
Lab checkpoint comparison (local Lab record `docs/results/2026/11-20/checkpoint-deltas.md`)
