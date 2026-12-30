"""T2: CLI outcomes using authored JSON files in disposable directories."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

from experiment_kit.cli import main


class CliContractTests(unittest.TestCase):
    def invoke(self, content, profile="record"):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "request.json"
            path.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
            stdout, stderr = io.StringIO(), io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                code = main([str(path), "--profile", profile])
            return code, stdout.getvalue(), stderr.getvalue()

    def test_valid_common_record_exits_zero(self):
        content = {"schema_version": 1, "experiment_id": "fixture", "kind": "cpu",
                   "objective": "test", "code_ref": "fixture@1", "seed": 0,
                   "inputs": [], "resources": {"device": "cpu", "gpus": 0}}
        self.assertEqual(self.invoke(json.dumps(content)), (0, "OK\n", ""))

    def test_validation_issues_exit_one_without_success_output(self):
        code, stdout, stderr = self.invoke("{}")
        self.assertEqual((code, stdout), (1, ""))
        self.assertIn("ERROR: schema_version must be 1", stderr)

    def test_malformed_json_and_non_objects_exit_two(self):
        for content in ("{", "[]", "null", '"text"'):
            with self.subTest(content=content):
                code, stdout, stderr = self.invoke(content)
                self.assertEqual((code, stdout), (2, ""))
                self.assertTrue(stderr.startswith("ERROR:"))

    def test_invalid_stage_type_is_a_validation_issue(self):
        code, stdout, stderr = self.invoke('{"stage": []}', profile="llm")
        self.assertEqual((code, stdout), (1, ""))
        self.assertIn("invalid stage: []", stderr)

    def test_both_profiles_reject_ambiguous_bytes_before_validation(self):
        cases = (
            (rb'{"seed":0,"\u0073eed":0}', "JSON object keys must be unique"),
            (b'{"extension":[{"name":0,"name":1}]}', "JSON object keys must be unique"),
            (b'{"extension": NaN}', "JSON numbers must be finite"),
            (b'{"extension": Infinity}', "JSON numbers must be finite"),
            (b'{"extension": -Infinity}', "JSON numbers must be finite"),
            (b'{"extension": 1e400}', "JSON numbers must be finite"),
            (b'{"extension": 2e-324}', "JSON number underflows to zero"),
            (b'{"extension": -1E-400}', "JSON number underflows to zero"),
            (b'{"extension": "\xff"}', "utf-8"),
            (b"[" * 1500 + b"]" * 1500, "ERROR:"),
        )
        for profile in ("llm", "record"):
            for content, message in cases:
                with self.subTest(profile=profile, content=content[:60]):
                    code, stdout, stderr = self.invoke(content, profile)
                    self.assertEqual((code, stdout), (2, ""))
                    self.assertIn(message, stderr)
                    self.assertNotIn("Traceback", stderr)

    def test_common_record_accepts_exact_zero_and_nonzero_subnormal_literals(self):
        content = {"schema_version": 1, "experiment_id": "fixture", "kind": "cpu",
                   "objective": "test", "code_ref": "fixture@1", "seed": 0,
                   "inputs": [], "resources": {"device": "cpu", "gpus": 0}}
        prefix = json.dumps(content)[:-1]
        for value in ("0e-400", "-0E+400", "3e-324"):
            with self.subTest(value=value):
                self.assertEqual(self.invoke(prefix + ', "extension": ' + value + "}"), (0, "OK\n", ""))


if __name__ == "__main__":
    unittest.main()
