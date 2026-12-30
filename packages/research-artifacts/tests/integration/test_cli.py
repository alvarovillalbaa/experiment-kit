"""T2 CLI and standalone archive checks with the known-answer hello file."""

from importlib.util import find_spec
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipapp

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = Path(find_spec("research_artifacts").origin).resolve().parent
HELLO_DIGEST = "5891b5b522d5df086d0ff0b110fbd9d21bb4fc7163af34d08286a2e846f6be03"


class ArtifactCliTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cache = self.root / "cache"
        self.cache.mkdir()

    def run_cli(self, command, digest=HELLO_DIGEST, source=ROOT / "examples" / "hello.txt"):
        return subprocess.run(
            [sys.executable, "-B", *command, str(source), "--cache-dir", str(self.cache),
             "--sha256", digest, "--size-bytes", "6", "--max-bytes", "6"],
            cwd=self.root, env={"PYTHONPATH": str(PACKAGE.parent)},
            capture_output=True, text=True, timeout=10,
        )

    def test_module_cli_produces_one_json_receipt(self):
        result = self.run_cli(["-m", "research_artifacts"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        receipt = json.loads(result.stdout)
        self.assertEqual(receipt["outcome"], "created")
        self.assertEqual(receipt["observed"], {"sha256": HELLO_DIGEST, "size_bytes": 6})
        self.assertEqual(Path(receipt["artifact_path"]).read_bytes(), b"hello\n")

    def test_failed_cli_emits_diagnostic_without_receipt_or_cached_file(self):
        for digest, source, message in (
            ("0" * 64, ROOT / "examples" / "hello.txt", "SHA-256 mismatch"),
            (HELLO_DIGEST, "fixture://example/hello.txt", "local filesystem path"),
        ):
            with self.subTest(digest=digest, source=source):
                result = self.run_cli(["-m", "research_artifacts"], digest, source)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(message, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertEqual(list(self.cache.iterdir()), [])

    def test_standalone_zipapp_works_in_isolated_python_and_propagates_exit_code(self):
        archive = self.root / "research-artifacts.pyz"
        source = self.root / "archive-source"
        source.mkdir()
        shutil.copyfile(ROOT / "src/__main__.py", source / "__main__.py")
        shutil.copytree(PACKAGE, source / PACKAGE.name, ignore=shutil.ignore_patterns("__pycache__"))
        zipapp.create_archive(source, archive)
        standalone = ["-I", "-S", str(archive)]
        result = self.run_cli(standalone)
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = json.loads(result.stdout)
        self.assertEqual(receipt["outcome"], "created")
        self.assertEqual(Path(receipt["artifact_path"]).read_bytes(), b"hello\n")
        failed = self.run_cli(standalone, digest="0" * 64)
        self.assertEqual(failed.returncode, 1, failed.stderr)
        self.assertEqual(failed.stdout, "")
        self.assertEqual(list(self.cache.iterdir()), [self.cache / HELLO_DIGEST])
