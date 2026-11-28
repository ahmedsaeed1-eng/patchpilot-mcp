"""Regression tests for the literal stdin byte boundary."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from patchpilot.common import EncodingError
from patchpilot.changed import review_source

ROOT = Path(__file__).resolve().parents[1]


def run_bytes(data):
    return subprocess.run(
        [sys.executable, "-m", "patchpilot", "python"],
        cwd=ROOT,
        input=data,
        capture_output=True,
    )


class EncodingBoundaryTests(unittest.TestCase):
    def test_replacement_is_valid_utf8_but_invalid_python(self):
        raw = run_bytes(b"x=\xff")
        replacement = run_bytes("x=\ufffd".encode("utf-8"))
        self.assertEqual(raw.returncode, 2)
        self.assertEqual(raw.stdout, b"")
        self.assertEqual(json.loads(raw.stderr)["error_code"], "INPUT_ENCODING")
        self.assertEqual(json.loads(raw.stderr)["byte_offset"], 2)
        self.assertEqual(replacement.returncode, 1)
        self.assertEqual(replacement.stderr, b"")
        self.assertEqual(
            json.loads(replacement.stdout)["findings"][0]["code"], "PYTHON_SYNTAX"
        )
        self.assertEqual(run_bytes("label='مرحبا'\n".encode("utf-8")).returncode, 0)

    def test_binary_file_redirect_matches_raw_stdin(self):
        with tempfile.TemporaryDirectory() as tmp:
            sample = Path(tmp) / "sample.py"
            sample.write_bytes(b"x=\xff")
            with sample.open("rb") as stream:
                out = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "patchpilot",
                        "python",
                        "--path",
                        "sample.py",
                    ],
                    cwd=ROOT,
                    stdin=stream,
                    capture_output=True,
                )
        self.assertEqual(out.returncode, 2)
        self.assertEqual(out.stdout, b"")
        self.assertEqual(json.loads(out.stderr)["byte_offset"], 2)
        self.assertEqual(json.loads(out.stderr)["error_code"], "INPUT_ENCODING")

    def test_nonserializable_unicode_is_encoding_error(self):
        with self.assertRaises(EncodingError):
            review_source("\ud800", "snippet.py")
