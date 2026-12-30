"""T2. Versioned transfer and corruption controls with an in-memory object body."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from research_artifacts import ArtifactError, ArtifactRef
from research_artifacts.s3 import materialize_s3


class Transfer(unittest.TestCase):
    def setUp(self):
        self.cache = Path(self.enterContext(TemporaryDirectory()))
        self.ref = ArtifactRef(sha256(b"hello").hexdigest(), 5)
        self.client = Mock()
        self.response = {"Body": BytesIO(b"hello"), "VersionId": "v1", "ContentLength": 5}
        self.client.get_object.return_value = self.response

    def get(self, **kw):
        options = dict(bucket="example", key="test/data", version_id="v1",
                       expected_owner="123456789012", max_bytes=5)
        return materialize_s3(self.client, self.cache, self.ref, **{**options, **kw})

    def test_transfer_pin_and_no_request_on_cache_hit(self):
        receipt = self.get()
        self.client.get_object.assert_called_once_with(Bucket="example", Key="test/data", VersionId="v1",
                                                       ExpectedBucketOwner="123456789012")
        self.assertTrue(receipt["fetched"])
        self.assertTrue(self.response["Body"].closed)
        self.assertFalse(self.get()["fetched"])
        path = Path(receipt["artifact_path"])
        self.assertEqual(path.read_bytes(), b"hello")
        path.write_bytes(b"wrong")
        with self.assertRaises(ArtifactError):
            self.get()
        self.assertEqual(self.client.get_object.call_count, 1)

    def test_admission_precedes_network(self):
        for change in ({"max_bytes": 4}, {"version_id": "null"}, {"expected_owner": None}, {"bucket": ""}):
            with self.assertRaises(ArtifactError):
                self.get(**change)
        self.client.get_object.assert_not_called()

    def test_mismatch_and_short_reads_close_and_leave_no_bytes(self):
        for change in ({"VersionId": "wrong"}, {"ContentLength": 6}, {"Body": BytesIO(b"hell")},
                       {"Body": BytesIO(b"wrong")}, {"Body": BytesIO(b"hello!")}):
            response = {**self.response, "Body": BytesIO(b"hello"), **change}
            self.client.get_object.return_value = response
            with self.assertRaises(ArtifactError):
                self.get()
            self.assertTrue(response["Body"].closed)
            self.assertEqual(list(self.cache.iterdir()), [])
