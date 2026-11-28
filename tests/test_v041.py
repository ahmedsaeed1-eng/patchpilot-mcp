import json
import subprocess
import sys
import unittest
from pathlib import Path

from patchpilot import analysis, diff, python_review, common
from patchpilot.changed import review_changed, review_source
from patchpilot.compact import compact_report
from patchpilot.json_review import review_json
from patchpilot.js_review import review_javascript
from patchpilot.snapshot import review_snapshot

ROOT = Path(__file__).resolve().parents[1]


class PatchRegressionTests(unittest.TestCase):
    def test_public_facade_identity(self):
        self.assertIs(analysis.parse_diff, diff.parse_diff)
        self.assertIs(analysis.review_diff, diff.review_diff)
        self.assertIs(analysis.ChangedFile, diff.ChangedFile)
        self.assertIs(analysis.review_python, python_review.review_python)
        self.assertIs(analysis.InputError, common.InputError)
        self.assertEqual(analysis.MAX_FINDINGS, common.MAX_FINDINGS)

    def test_cli_encoding_strict(self):
        for raw in (b"x = '\xff'", b"\xc3", b"\xed\xa0\x80"):
            p = subprocess.run(
                [sys.executable, "-m", "patchpilot", "python"],
                cwd=ROOT,
                input=raw,
                capture_output=True,
            )
            self.assertEqual(p.returncode, 2)
            self.assertIn(
                "Invalid UTF-8 encoding at byte offset", json.loads(p.stderr)["error"]
            )
            error = json.loads(p.stderr)
            self.assertEqual(error["error_code"], "INPUT_ENCODING")
            self.assertIsInstance(error["byte_offset"], int)
            self.assertEqual(p.stdout, b"")
        with self.assertRaises(common.InputError):
            review_source("\ud800", "f.py")

    def test_empty_input_and_intentional_empty_file(self):
        for result in (
            analysis.review_diff(""),
            analysis.review_python(""),
            review_json(""),
            review_javascript(""),
            review_source("", complete=False),
            review_source(""),
        ):
            self.assertIsNone(result["syntax_ok"])
            self.assertEqual(result["coverage"], "unknown_empty_input")
            self.assertEqual(result["findings"][0]["code"], "NO_INPUT")
        self.assertTrue(review_source("", "empty.py", complete=True)["syntax_ok"])
        self.assertTrue(review_source("", "empty.js", complete=True)["syntax_ok"])
        self.assertFalse(review_source("", "empty.json", complete=True)["syntax_ok"])
        self.assertFalse(review_changed("", [])["coverage_complete"])
        for action in ("python", "json", "javascript", "diff", "source", "changed"):
            p = subprocess.run(
                [sys.executable, "-m", "patchpilot", action],
                cwd=ROOT,
                input=b"",
                capture_output=True,
            )
            self.assertEqual(p.returncode, 3, p.stderr)
            self.assertIsNone(json.loads(p.stdout)["syntax_ok"])

    def test_comprehension_scope(self):
        code = "def f(items):\n    used = set(items)\n    shadow = 1\n    truly_unused = 2\n    return [n for n in items if n in used] + [shadow for shadow in items]\n"
        findings = review_source(code)["findings"]
        messages = [
            f["message"] for f in findings if f["code"] == "POSSIBLY_UNUSED_LOCAL"
        ]
        self.assertEqual(len(messages), 2)
        self.assertTrue(any("'shadow'" in x for x in messages))
        self.assertTrue(any("'truly_unused'" in x for x in messages))
        self.assertFalse(any("'used'" in x for x in messages))
        for code in (
            "def f(items):\n    vals=set(items)\n    return {n:n in vals for n in items}\n",
            "def f(items):\n    vals=set(items)\n    return (n for n in items if n in vals)\n",
            "def f(items):\n    vals=set(items)\n    return {n for n in items if n in vals}\n",
        ):
            self.assertFalse(
                any(
                    f["code"] == "POSSIBLY_UNUSED_LOCAL"
                    for f in review_source(code)["findings"]
                )
            )

    def test_exact_source_caps_and_propagation(self):
        py = "".join(f"def f{i}(x=[]): pass\n" for i in range(105))
        js = "".join(f"function f{i}() {{ return; let x = 1; }}\n" for i in range(105))
        jsn = "{" + ",".join('"key":1' for _ in range(106)) + "}"
        samples = [("cap.py", py), ("cap.js", js), ("cap.json", jsn)]
        for path, source in samples:
            with self.subTest(path=path):
                r = review_source(source, path)
                self.assertEqual(r["omitted_findings"], 5)
                self.assertEqual(r["original_finding_count"], 105)
                self.assertEqual(r["coverage"], "checked_incomplete_findings")
                snapshot = review_snapshot(
                    [{"path": path, "source": source}], complete_snapshot=True
                )
                self.assertEqual(snapshot["omitted_source_findings"], 5)
                self.assertEqual(snapshot["omitted_findings"], 5)
                self.assertFalse(snapshot["manifest"][0]["reviewed"])
                self.assertTrue(compact_report(snapshot)["coverage_incomplete"])
                p = subprocess.run(
                    [sys.executable, "-m", "patchpilot", "source"],
                    cwd=ROOT,
                    input=json.dumps({"path": path, "source": source}),
                    text=True,
                    capture_output=True,
                )
                self.assertEqual(p.returncode, 3, p.stderr)
        diff_text = "--- /dev/null\n+++ b/cap.py\n@@ -0,0 +1,105 @@\n" + "".join(
            "+" + line + "\n" for line in py.splitlines()
        )
        changed = review_changed(diff_text, [{"path": "cap.py", "source": py}])
        self.assertFalse(changed["coverage_complete"])
        self.assertEqual(changed["omitted_source_findings"], 5)
        self.assertEqual(changed["omitted_findings"], 5)

    def test_strict_gate_and_snapshot_empty_scope(self):
        from tools.self_check import evaluate

        self.assertEqual(evaluate(review_source("x=1\n"), "demo.py"), [])
        self.assertTrue(evaluate(review_source("def f(x=[]): pass\n"), "demo.py"))
        self.assertTrue(evaluate(review_source("", complete=False), "demo.py"))
        for request, status in (
            ({"entries": []}, 3),
            ({"entries": [], "complete_snapshot": True}, 0),
        ):
            p = subprocess.run(
                [sys.executable, "-m", "patchpilot", "snapshot"],
                cwd=ROOT,
                input=json.dumps(request),
                text=True,
                capture_output=True,
            )
            self.assertEqual(p.returncode, status, p.stderr)
