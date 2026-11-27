import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class CLITests(unittest.TestCase):
    def run_cli(self, args, text):
        return subprocess.run(
            [sys.executable, "-m", "patchpilot", *args],
            input=text,
            text=True,
            capture_output=True,
            cwd=ROOT,
            check=False,
        )

    def test_read_diff(self):
        out = self.run_cli(["diff"], (ROOT / "examples/inventory.diff").read_text())
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout)["totals"]["churn"], 5)

    def test_invalid_python(self):
        out = self.run_cli(["python", "--start-line", "21"], "return 1")
        self.assertEqual(out.returncode, 1, out.stderr)
        self.assertEqual(json.loads(out.stdout)["findings"][0]["line"], 21)

    def test_bad_diff(self):
        out = self.run_cli(["diff"], "bad")
        self.assertEqual(out.returncode, 2)
        self.assertIn("error", json.loads(out.stderr))

    def test_json_and_snapshot(self):
        out = self.run_cli(["json"], '{"a":1,"a":2}')
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(
            json.loads(out.stdout)["findings"][0]["code"], "JSON_DUPLICATE_KEY"
        )
        request = json.dumps({"entries": [{"path": "file.json", "source": "bad"}]})
        out = self.run_cli(["snapshot"], request)
        self.assertEqual(out.returncode, 1, out.stderr)
        self.assertFalse(json.loads(out.stdout)["files"][0]["syntax_ok"])
