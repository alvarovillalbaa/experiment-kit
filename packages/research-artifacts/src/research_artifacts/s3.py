"""Read a versioned S3 object using a caller-configured GetObject client."""

from contextlib import closing, contextmanager
import re

from .local import ArtifactError, ArtifactRef, _materialize, _require_bytes


def materialize_s3(client, cache_dir, reference: ArtifactRef, *, bucket, key, version_id,
                   expected_owner, max_bytes: int) -> dict:
    """Transfer only on a cache miss. Always verify local bytes before returning."""
    if (type(bucket) is not str or not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", bucket)
            or type(expected_owner) is not str or not re.fullmatch(r"[0-9]{12}", expected_owner)):
        raise ArtifactError("expected a bucket name and 12-digit owner")
    for value in (key, version_id):
        if (type(value) is not str or not value.strip() or len(value.encode()) > 1024
                or not value.isprintable()):
            raise ArtifactError("expected an explicit object key and immutable version")
    if version_id == "null":
        raise ArtifactError("unversioned object")
    if type(reference) is not ArtifactRef or reference.size_bytes is None:
        raise ArtifactError("S3 requires a pinned length and digest")
    _require_bytes(max_bytes, "max_bytes")
    if reference.size_bytes > max_bytes:
        raise ArtifactError("expected object exceeds max_bytes")
    source = {"Bucket": bucket, "Key": key, "VersionId": version_id, "ExpectedBucketOwner": expected_owner}
    fetched = False

    @contextmanager
    def open_source():
        nonlocal fetched
        response = client.get_object(**source)
        with closing(response["Body"]) as body:
            if (response.get("VersionId") != version_id or type(response.get("ContentLength")) is not int
                    or response["ContentLength"] != reference.size_bytes or response.get("DeleteMarker")):
                raise ArtifactError("S3 version or length mismatch")
            fetched = True
            yield body

    receipt = _materialize(open_source, cache_dir, reference, max_bytes)
    return {"schema": "research-artifacts.s3/v1", "source": source, "fetched": fetched, **receipt}
