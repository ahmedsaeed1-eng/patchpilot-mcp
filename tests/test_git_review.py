import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from patchpilot.common import InputError
from patchpilot.git_review import review_staged_git


@unittest.skipUnless(shutil.which("git"), "requires Git")
class GitStagedTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
        self.git("init", "-q")
        self.git("config", "user.name", "PatchPilot test")
        self.git("config", "user.email", "fixture@example.test")
        self.git("config", "core.autocrlf", "false")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.hooksPath", str(self.path / "no-hooks"))

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.path)

    def write(self, name, value):
        (self.path / name).write_bytes(value)

    def review(self):
        root = Path(__file__).resolve().parents[1]
        env = dict(os.environ, PYTHONPATH=str(root))
        return subprocess.run(
            [sys.executable, "-m", "patchpilot", "git-staged"],
            cwd=self.path,
            env=env,
            capture_output=True,
            check=False,
        )

    def test_empty_index_is_not_a_pass(self):
        result = self.review()
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertEqual(json.loads(result.stdout)["findings"][0]["code"], "NO_INPUT")

    def test_reads_staged_content_not_working_file(self):
        name = "staged sample.py"
        self.write(name, b"def load(items=None):\n    return items\n")
        self.git("add", "--", name)
        self.git("commit", "-qm", "baseline")
        self.write(name, b"def load(items=[]):\n    return items\n")
        self.git("add", "--", name)
        self.write(name, b"this is not valid Python !!!\n")
        index_before = self.git("ls-files", "--stage", "-z")
        result = self.review()
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["coverage_complete"], report)
        self.assertIn("MUTABLE_DEFAULT", [f["code"] for f in report["findings"]])
        self.assertEqual(report["files"][0]["path"], name)
        self.assertEqual(self.git("ls-files", "--stage", "-z"), index_before)
        self.assertEqual(
            (self.path / name).read_bytes(), b"this is not valid Python !!!\n"
        )

    def test_initial_commit_and_explicit_empty_file(self):
        self.write("empty.py", b"")
        self.git("add", "--", "empty.py")
        result = self.review()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["coverage_complete"])

    def test_binary_input_cannot_pass(self):
        self.write("binary.py", b"\0abc\n")
        self.git("add", "--", "binary.py")
        result = self.review()
        self.assertEqual(result.returncode, 2)
        self.assertIn("Binary blobs", json.loads(result.stderr)["error"])
        self.assertEqual(result.stdout, b"")

    def test_index_change_during_review_requires_retry(self):
        zero = b"0" * 40
        one = b"1" * 40
        raw = b":000000 100644 " + zero + b" " + one + b" A\0item.py\0"
        results = [raw, b"diff", b"pass\n", b""]
        with patch("patchpilot.git_review._git", side_effect=results):
            with self.assertRaisesRegex(InputError, "index or HEAD changed"):
                review_staged_git()
