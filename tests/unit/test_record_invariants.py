"""T1: common records validate metadata without resolving input artifacts."""
from copy import deepcopy
import unittest

from experiment_kit import validate_record, validate_spec


def record():
    return {"schema_version": 1, "experiment_id": "cpu-test", "kind": "fixture",
            "objective": "check a pure function", "code_ref": "source@revision",
            "seed": 0, "inputs": [], "resources": {"device": "cpu", "gpus": 0}}


class RecordInvariantTests(unittest.TestCase):
    def test_zero_seed_empty_inputs_and_cpu_need_no_llm_fields(self):
        self.assertEqual(validate_record(record()), [])

    def test_required_text_must_be_nonempty(self):
        for field in ("experiment_id", "kind", "objective", "code_ref"):
            for value in (None, "", " \n", 1, []):
                with self.subTest(field=field, value=value):
                    self.assertIn(f"{field} must be a non-empty string",
                                  validate_record({**record(), field: value}))

    def test_seed_and_schema_do_not_coerce_other_types(self):
        for value in (True, False, "1", 1.0, None):
            for field in ("seed", "schema_version"):
                with self.subTest(field=field, value=value):
                    self.assertTrue(validate_record({**record(), field: value}))
        self.assertTrue(validate_record({**record(), "seed": -1}))
        self.assertTrue(validate_record({**record(), "schema_version": 2}))

    def test_input_entries_need_uri_and_lowercase_full_hash(self):
        for item in (None, [], {}, {"uri": " ", "sha256": "a" * 64},
                     {"uri": "fixture://x", "sha256": "A" * 64},
                     {"uri": "fixture://x", "sha256": "a" * 63},
                     {"uri": "fixture://x", "sha256": "g" * 64}):
            with self.subTest(item=item):
                self.assertTrue(validate_record({**record(), "inputs": [item]}))

    def test_valid_reference_is_shape_checked_without_materialization(self):
        value = {**record(), "inputs": [{"uri": "fixture://not-resolved", "sha256": "a" * 64}]}
        original = deepcopy(value)
        self.assertEqual(validate_record(value), [])
        self.assertEqual(value, original)

    def test_device_and_gpu_count_must_agree(self):
        for resources in ({"device": "cpu", "gpus": 1}, {"device": "cuda", "gpus": 0},
                          {"device": "mps", "gpus": 0}, {"device": "other", "gpus": 1},
                          {"device": "cpu", "gpus": True}, {"device": "cpu", "gpus": -1}):
            with self.subTest(resources=resources):
                self.assertTrue(validate_record({**record(), "resources": resources}))
        for device in ("cuda", "mps"):
            self.assertEqual(validate_record({**record(), "resources": {"device": device, "gpus": 1}}), [])

    def test_independent_issues_are_accumulated(self):
        issues = validate_record({**record(), "seed": -1, "objective": "", "inputs": None})
        self.assertIn("seed must be a non-negative integer", issues)
        self.assertIn("objective must be a non-empty string", issues)
        self.assertIn("inputs must be a list", issues)

    def test_large_positive_integer_is_not_coerced_to_a_float(self):
        issues = validate_spec({"budget": {"hard_cap_usd": 10 ** 400}})
        self.assertFalse(any(issue.startswith("budget.hard_cap_usd must be") for issue in issues))


if __name__ == "__main__":
    unittest.main()
