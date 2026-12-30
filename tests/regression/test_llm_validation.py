"""T1: malformed specs produce issues; booleans and NaN are not quantities."""
import unittest

from experiment_kit import validate_spec


class LlmValidationRegressionTests(unittest.TestCase):
    def test_non_object_specs_return_an_issue_instead_of_crashing(self):
        for value in (None, [], "spec", 1, True):
            with self.subTest(value=value):
                self.assertEqual(validate_spec(value), ["spec must be an object"])

    def test_invalid_stage_types_return_an_issue_instead_of_crashing(self):
        for stage in (None, False, 1, [], {}, ["pretrain"]):
            with self.subTest(stage=stage):
                self.assertIn(f"invalid stage: {stage}", validate_spec({"stage": stage}))

    def test_boolean_integers_are_rejected(self):
        for section, key in (("model", "parameters"), ("resources", "gpus"),
                             ("resources", "nodes"), ("checkpointing", "interval_steps"),
                             ("training", "tokens_target"), ("training", "sequence_length")):
            with self.subTest(section=section, key=key):
                self.assertIn(f"{section}.{key} must be a positive integer",
                              validate_spec({section: {key: True}}))

    def test_nonfinite_and_boolean_float_fields_are_rejected(self):
        for section, key in (("resources", "utilization"), ("budget", "hard_cap_usd")):
            for value in (True, False, float("nan"), float("inf"), -float("inf")):
                with self.subTest(section=section, value=value):
                    self.assertTrue(any(issue.startswith(f"{section}.{key} must be")
                                        for issue in validate_spec({section: {key: value}})))

    def test_utilization_cannot_exceed_one(self):
        for value in (1.01, 2, 10 ** 400):
            with self.subTest(value=value):
                self.assertIn("resources.utilization must not exceed 1",
                              validate_spec({"resources": {"utilization": value}}))


if __name__ == "__main__":
    unittest.main()
