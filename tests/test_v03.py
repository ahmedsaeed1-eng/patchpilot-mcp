import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from patchpilot.analysis import InputError, review_diff, review_python
from patchpilot.js_review import review_javascript
from patchpilot.sarif import export_sarif
from patchpilot.snapshot import review_snapshot

ROOT = Path(__file__).resolve().parents[1]


class StaticParserTests(unittest.TestCase):
    def test_supported_languages(self):
        examples = {
            "javascript": "let x=1;",
            "jsx": "const x=<main>Hello</main>;",
            "typescript": "const x: number = 1;",
            "tsx": "const x: JSX.Element = <main/>;",
        }
        for language, source in examples.items():
            with self.subTest(language=language):
                self.assertTrue(
                    review_javascript(source, language=language)["syntax_ok"]
                )

    def test_missing_error_and_offset(self):
        result = review_javascript(
            "const x: = ;", path="broken.ts", start_line=42, language="typescript"
        )
        self.assertFalse(result["syntax_ok"])
        self.assertEqual(result["findings"][0]["line"], 42)
        self.assertGreaterEqual(result["findings"][0]["column"], 1)
        with self.assertRaises(InputError):
            review_javascript("x", "x.py", language="python")

    def test_parser_unavailable_is_unknown(self):
        with patch.dict(sys.modules, {"tree_sitter": None}):
            result = review_javascript("const x=1;")
            self.assertIsNone(result["syntax_ok"])
            self.assertEqual(result["coverage"], "unknown_parser_unavailable")

    def test_no_source_execution(self):
        self.assertTrue(
            review_javascript("throw new Error('not executed');")["syntax_ok"]
        )


class PythonRuleTests(unittest.TestCase):
    def test_default_and_bare_except_and_builtin(self):
        text = "def f(list, data=[], *, opts={}):\n try: return data\n except: pass\n"
        codes = [f["code"] for f in review_python(text)["findings"]]
        self.assertEqual(codes.count("MUTABLE_DEFAULT"), 2)
        self.assertIn("BARE_EXCEPT", codes)
        self.assertIn("BUILTIN_SHADOWING", codes)

    def test_scope_correct_unused(self):
        text = """def outer():
    captured=1
    unused=2
    _ignored=3
    data=[i for i in range(3)]
    def inner():
        return captured
    return data,inner
def other():
    unrelated=4
    return unrelated
"""
        findings = [
            f
            for f in review_python(text)["findings"]
            if f["code"] == "POSSIBLY_UNUSED_LOCAL"
        ]
        self.assertEqual(len(findings), 1)
        self.assertIn("unused", findings[0]["message"])

    def test_dynamic_local_lookup_and_globals(self):
        text = """def f():
    x=1
    return locals()
def g():
    global x
    x=2
"""
        self.assertNotIn(
            "POSSIBLY_UNUSED_LOCAL",
            [f["code"] for f in review_python(text)["findings"]],
        )


class GitMetadataTests(unittest.TestCase):
    def test_rename_mode_only(self):
        diff = "diff --git a/foo b/bar\nsimilarity index 100%\nrename from foo\nrename to bar\n"
        f = review_diff(diff)["files"][0]
        self.assertEqual(
            (f["change_kind"], f["old_path"], f["new_path"]), ("renamed", "foo", "bar")
        )
        mode = "diff --git a/foo file b/foo file\nold mode 100644\nnew mode 100755\n"
        f = review_diff(mode)["files"][0]
        self.assertEqual(
            (f["change_kind"], f["old_mode"], f["new_mode"]),
            ("mode_changed", "100644", "100755"),
        )

    def test_quoted_paths_and_changed_rename(self):
        diff = (
            'diff --git "a/\\303\\251.py" "b/\\303\\2512.py"\n'
            'similarity index 50%\nrename from "\\303\\251.py"\nrename to "\\303\\2512.py"\n'
            '--- "a/\\303\\251.py"\n+++ "b/\\303\\2512.py"\n@@ -1 +1 @@\n-a\n+b\n'
        )
        f = review_diff(diff)["files"][0]
        self.assertEqual(
            (f["change_kind"], f["old_path"], f["new_path"]),
            ("renamed", "é.py", "é2.py"),
        )
        self.assertEqual(f["added_lines"], [1])

    def test_bad_metadata_and_counts(self):
        for diff in [
            "diff --git a/x b/y\nrename from x\n",
            "diff --git a/x b/x\nold mode 100644\n",
            "diff --git a/x b/x\nold mode 100644\nnew mode 100644\n",
            '--- "a/\\999"\n+++ b/x\n@@ -1 +1 @@\n-a\n+b\n',
            "--- a/x\n+++ b/x\n@@ -0,0 +0,0 @@\n",
            "--- a/x\n+++ b/x\n@@ -100000000 +1 @@\n-a\n+b\n",
        ]:
            with self.subTest(diff=diff), self.assertRaises(InputError):
                review_diff(diff)


class OpenFindingTests(unittest.TestCase):
    def test_retention_and_resolution(self):
        first = review_snapshot([{"path": "a.py", "source": "def f(x=[]): pass"}])
        self.assertEqual(first["open_findings"][0]["state"], "current")
        second = review_snapshot(
            [{"path": "a.py", "source": "def f(x=[]): pass"}],
            first["manifest"],
            previous_findings=first["open_findings"],
        )
        self.assertEqual(second["checked_files"], 0)
        self.assertEqual(second["findings"], [])
        self.assertEqual(second["open_findings"][0]["state"], "carried_unchanged")
        third = review_snapshot(
            [{"path": "a.py", "source": "def f(x=None): pass"}],
            second["manifest"],
            previous_findings=second["open_findings"],
        )
        self.assertEqual(third["open_findings"], [])

    def test_unknown_fragment_and_removed(self):
        first = review_snapshot([{"path": "a.py", "source": "def f(x=[]): pass"}])
        omitted = review_snapshot(
            [], first["manifest"], previous_findings=first["open_findings"]
        )
        self.assertEqual(omitted["open_findings"][0]["state"], "carried_unknown")
        removed = review_snapshot(
            [],
            first["manifest"],
            complete_snapshot=True,
            previous_findings=first["open_findings"],
        )
        self.assertEqual(removed["open_findings"], [])
        fragment = review_snapshot(
            [{"path": "a.py", "source": "x=1", "complete": False}],
            first["manifest"],
            previous_findings=first["open_findings"],
        )
        self.assertEqual(fragment["open_findings"][0]["state"], "carried_unknown")

    def test_js_snapshot(self):
        first = review_snapshot([{"path": "a.tsx", "source": "const x=<div/>;"}])
        self.assertTrue(first["files"][0]["syntax_ok"])
        self.assertEqual(first["files"][0]["language"], "tsx")

    def test_sarif_schema_shape(self):
        report = review_snapshot([{"path": "a é.py", "source": "def f(x=[]): pass"}])
        sarif = export_sarif(report["open_findings"])
        self.assertEqual(sarif["version"], "2.1.0")
        self.assertEqual(sarif["runs"][0]["results"][0]["level"], "warning")
        self.assertEqual(
            sarif["runs"][0]["results"][0]["locations"][0]["physicalLocation"][
                "artifactLocation"
            ]["uri"],
            "a%20%C3%A9.py",
        )

    def test_sarif_cli_and_js_cli(self):
        commands = [
            ("javascript", "const = ;", 1),
            ("sarif", json.dumps({"findings": []}), 0),
        ]
        for action, text, code in commands:
            with self.subTest(action=action):
                proc = subprocess.run(
                    [sys.executable, "-m", "patchpilot", action],
                    input=text,
                    text=True,
                    capture_output=True,
                    cwd=ROOT,
                )
                self.assertEqual(proc.returncode, code, proc.stderr)
                self.assertIsInstance(json.loads(proc.stdout), dict)

    def test_reject_unknown_rule_from_sarif(self):
        with self.assertRaises(InputError):
            export_sarif(
                [
                    dict(
                        code="UNKNOWN",
                        path="a.py",
                        line=1,
                        severity="warning",
                        evidence="heuristic",
                        message="unknown",
                        recommendation="review",
                    )
                ]
            )
