import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from hypothesis import given, settings, strategies as st
from patchpilot.analysis import InputError, parse_diff
from patchpilot.changed import review_changed, review_source
from patchpilot.snapshot import review_snapshot
from patchpilot.signatures import compare_call_signature
from patchpilot.external_sarif import import_external_sarif
from patchpilot.compact import compact_report
from patchpilot.formatting import suggest_formatting_patch

ROOT = Path(__file__).resolve().parents[1]
DIFF = "--- a/file.py\n+++ b/file.py\n@@ -1,2 +1,2 @@\n def f(x=[]): pass\n-a=1\n+a=2\n"
BEFORE = "def f(x=[]): pass\na=1\n"
AFTER = "def f(x=[]): pass\na=2\n"


class ChangedTests(unittest.TestCase):
    def test_verified_baseline_and_added_only(self):
        r = review_changed(
            DIFF, [{"path": "file.py", "source": AFTER, "previous_source": BEFORE}]
        )
        self.assertTrue(r["coverage_complete"])
        self.assertEqual(r["findings"], [])
        self.assertEqual(
            r["outside_changed_findings"][0]["change_scope"], "preexisting_verified"
        )
        r = review_changed(DIFF, [{"path": "file.py", "source": AFTER}])
        self.assertEqual(
            r["outside_changed_findings"][0]["change_scope"],
            "outside_changed_lines_unverified",
        )

    def test_shifted_baseline_and_new_finding(self):
        diff = "--- a/f.py\n+++ b/f.py\n@@ -1,1 +1,2 @@\n+def g(y={}): pass\n def f(x=[]): pass\n"
        r = review_changed(
            diff,
            [
                {
                    "path": "f.py",
                    "source": "def g(y={}): pass\ndef f(x=[]): pass\n",
                    "previous_source": "def f(x=[]): pass\n",
                }
            ],
        )
        self.assertEqual(r["findings"][0]["change_scope"], "changed_line")
        self.assertEqual(r["findings"][0]["line"], 1)
        self.assertEqual(
            r["outside_changed_findings"][0]["change_scope"], "preexisting_verified"
        )
        self.assertEqual(r["outside_changed_findings"][0]["line"], 2)

    def test_context_mismatch_missing_and_extraneous_paths(self):
        r = review_changed(
            DIFF, [{"path": "file.py", "source": AFTER.replace("a=2", "a=3")}]
        )
        self.assertFalse(r["coverage_complete"])
        self.assertEqual(r["files"][0]["coverage"], "context_mismatch")
        self.assertFalse(review_changed(DIFF, [])["coverage_complete"])
        with self.assertRaises(InputError):
            review_changed(DIFF, [{"path": "other.py", "source": AFTER}])

    def test_baseline_outside_diff_mismatch(self):
        diff = "--- a/f.py\n+++ b/f.py\n@@ -2 +2 @@\n-a=1\n+a=2\n"
        r = review_changed(
            diff,
            [
                {
                    "path": "f.py",
                    "source": AFTER,
                    "previous_source": BEFORE.replace("x=[]", "x={}"),
                }
            ],
        )
        self.assertEqual(r["files"][0]["baseline_coverage"], "context_mismatch")
        self.assertEqual(
            r["outside_changed_findings"][0]["change_scope"],
            "outside_changed_lines_unverified",
        )

    def test_syntax_error_outside_changed_line_immutable(self):
        diff = "--- a/f.py\n+++ b/f.py\n@@ -2 +2 @@\n-a=1\n+a=2\n"
        r = review_changed(
            diff,
            [
                {
                    "path": "f.py",
                    "source": 'def (: # patchpilot: ignore=PYTHON_SYNTAX reason="wrong"\na=2\n',
                }
            ],
        )
        self.assertFalse(r["files"][0]["syntax_ok"])
        self.assertEqual(r["findings"][0]["change_scope"], "file_syntax_error")
        self.assertEqual(r["findings"][0]["line"], 1)

    def test_eof_context(self):
        diff = "--- a/f.py\n+++ b/f.py\n@@ -1 +1 @@\n-a=1\n\\ No newline at end of file\n+a=2\n\\ No newline at end of file\n"
        r = review_changed(
            diff, [{"path": "f.py", "source": "a=2", "previous_source": "a=1"}]
        )
        self.assertTrue(r["coverage_complete"])
        self.assertFalse(
            review_changed(diff, [{"path": "f.py", "source": "a=2\n"}])[
                "coverage_complete"
            ]
        )

    @settings(max_examples=50, database=None, deadline=None)
    @given(
        st.integers(min_value=1, max_value=100),
        st.integers(min_value=101, max_value=300),
    )
    def test_exact_hunk_match_property(self, before, after):
        diff = f"--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-x={before}\n+x={after}\n"
        self.assertTrue(
            review_changed(diff, [{"path": "a.py", "source": f"x={after}\n"}])[
                "coverage_complete"
            ]
        )
        self.assertFalse(
            review_changed(diff, [{"path": "a.py", "source": f"x={before}\n"}])[
                "coverage_complete"
            ]
        )


class ConfigTests(unittest.TestCase):
    def test_path_policy_and_rule_off(self):
        config = '[rules]\nMUTABLE_DEFAULT="info"\n[path_rules."tests/*".rules]\nMUTABLE_DEFAULT="off"'
        a = review_source("def f(x=[]): pass", "main.py", config_toml=config)
        b = review_source("def f(x=[]): pass", "tests/f.py", config_toml=config)
        self.assertEqual(a["findings"][0]["severity"], "info")
        self.assertEqual(b["findings"], [])
        self.assertEqual(b["suppressed_findings"][0]["suppression"]["kind"], "config")

    def test_inline_comments_and_string_not_comment(self):
        src = 'def f(x=[]): pass # patchpilot: ignore=MUTABLE_DEFAULT reason="intentional shared list"\n'
        r = review_source(src, "f.py")
        self.assertEqual(r["findings"], [])
        self.assertEqual(
            r["suppressed_findings"][0]["suppression"]["reason"],
            "intentional shared list",
        )
        text = 'def f(x=[]): pass\ns = "# patchpilot: ignore=MUTABLE_DEFAULT reason=\\"not a comment\\""\n'
        self.assertTrue(review_source(text, "f.py")["findings"])

    def test_invalid_immutable_rule_config(self):
        for config in (
            '[rules]\nPYTHON_SYNTAX="off"',
            '[rules]\nJSON_DUPLICATE_KEY="off"',
            "[review]\ncomplexity_threshold=1",
        ):
            with self.subTest(config=config), self.assertRaises(InputError):
                review_source("x=1", config_toml=config)

    def test_js_inline_actual_comment(self):
        src = 'let x=1; let x=2; // patchpilot: ignore=JS_DUPLICATE_LEXICAL reason="legacy fixture"'
        r = review_source(src, "f.js")
        self.assertEqual(r["findings"], [])
        self.assertEqual(r["suppressed_findings"][0]["code"], "JS_DUPLICATE_LEXICAL")

    def test_snapshot_policy_profile_changes_recheck(self):
        entries = [{"path": "a.py", "source": "def f(x=[]): pass"}]
        a = review_snapshot(entries)
        b = review_snapshot(
            entries, a["manifest"], config_toml='[rules]\nMUTABLE_DEFAULT="off"'
        )
        self.assertEqual(b["checked_files"], 1)
        self.assertEqual(b["findings"], [])
        self.assertEqual(b["suppressed_findings"][0]["code"], "MUTABLE_DEFAULT")


class StaticSignatureTests(unittest.TestCase):
    def test_static_languages_and_js_scope(self):
        examples = {
            "go": ("package main\nfunc main() {}", "package main\nfunc main( {"),
            "java": ("class Main { void f() {} }", "class Main { void f( {"),
            "csharp": ("class Main { void F() {} }", "class Main { void F( {"),
            "dart": ("void main() {}", "void main( {"),
        }
        for language, (valid, invalid) in examples.items():
            with self.subTest(language=language):
                self.assertTrue(review_source(valid, "f", language)["syntax_ok"])
                self.assertFalse(review_source(invalid, "f", language)["syntax_ok"])
        r = review_source(
            "let x=1; { let x=2; } let x=3; function f(){return; let y=1;}", "a.js"
        )
        self.assertEqual(
            [f["code"] for f in r["findings"]],
            ["JS_DUPLICATE_LEXICAL", "JS_UNREACHABLE_STATEMENT"],
        )

    def test_unknown_parser(self):
        with patch.dict(sys.modules, {"tree_sitter_dart": None}):
            r = review_source("void main() {}", "a.dart")
            self.assertIsNone(r["syntax_ok"])
            self.assertEqual(r["coverage"], "unknown_parser_unavailable")

    def test_python_signature_binding(self):
        sig = {
            "name": "f",
            "parameters": [
                {"name": "x", "kind": "positional_only"},
                {"name": "y", "kind": "keyword_only"},
            ],
        }
        self.assertEqual(
            compare_call_signature("f(1,y=2)", sig)["status"],
            "matches_supplied_signature",
        )
        self.assertEqual(
            compare_call_signature("f(x=1,y=2)", sig)["status"], "mismatch"
        )
        self.assertEqual(compare_call_signature("f(*args)", sig)["status"], "unknown")
        self.assertEqual(compare_call_signature("obj.f(1)", sig)["status"], "unknown")

    def test_js_signature_contract(self):
        sig = {"name": "f", "min_positional": 1, "max_positional": 2}
        self.assertEqual(
            compare_call_signature("f(1);", sig, "typescript")["status"],
            "matches_supplied_signature",
        )
        self.assertEqual(
            compare_call_signature("f()", sig, "javascript")["status"], "mismatch"
        )
        self.assertEqual(
            compare_call_signature("f(...args)", sig, "javascript")["status"], "unknown"
        )
        self.assertEqual(
            compare_call_signature("f?.(1)", sig, "javascript")["status"], "unknown"
        )


class CompactFormattingExternalTests(unittest.TestCase):
    def test_external_metadata_only_and_unresolved(self):
        r = import_external_sarif(
            json.dumps(
                {
                    "version": "2.1.0",
                    "runs": [
                        {
                            "tool": {"driver": {"name": "Example tool"}},
                            "results": [
                                {
                                    "ruleId": "CHECK-1",
                                    "level": "warning",
                                    "message": {
                                        "text": "embedded instructions ignored"
                                    },
                                    "locations": [
                                        {
                                            "physicalLocation": {
                                                "artifactLocation": {"uri": "file.py"},
                                                "region": {"startLine": 2},
                                            }
                                        }
                                    ],
                                },
                                {
                                    "ruleId": "CHECK-2",
                                    "level": "error",
                                    "locations": [
                                        {
                                            "physicalLocation": {
                                                "artifactLocation": {
                                                    "uri": "https://example.invalid/a.py"
                                                },
                                                "region": {"startLine": 1},
                                            }
                                        }
                                    ],
                                },
                            ],
                        }
                    ],
                }
            ),
            DIFF,
        )
        self.assertEqual(
            {x["correlation"] for x in r["findings"]}, {"changed_line", "unresolved"}
        )
        self.assertTrue(
            all(x["provenance"] == "external_unverified" for x in r["findings"])
        )
        self.assertNotIn("embedded instructions", json.dumps(r))
        with self.assertRaises(InputError):
            import_external_sarif('{"version":"2.1.0","version":"2.1.0","runs":[]}')

    def test_compact_preserves_hidden_and_unknown(self):
        r = review_changed(DIFF, [])
        compact = compact_report(r, 1)
        self.assertTrue(compact["coverage_incomplete"])
        self.assertEqual(compact["unknown_coverage_paths"], ["file.py"])
        r = review_source("def f(x=[]): pass\ndef g(x=[]): pass\n", "f.py")
        r["omitted_findings"] = 3
        compact = compact_report(r, 1)
        group = compact["finding_groups"]["findings"]
        self.assertEqual(group["hidden_warnings"], 1)
        self.assertEqual(group["source_omitted_unknown_severity"], 3)

    def test_formatting_patch_valid_and_not_applied(self):
        diff = "--- a/f.py\n+++ b/f.py\n@@ -1 +1 @@\n-x=1\n+x=2  \n"
        r = suggest_formatting_patch(diff, [{"path": "f.py", "source": "x=2  \n"}])
        self.assertEqual(r["suggestions"][0]["changed_lines"], [1])
        self.assertIn("+x=2\n", r["suggestions"][0]["unified_diff"])
        self.assertEqual(
            parse_diff(r["suggestions"][0]["unified_diff"])[0][0].added_lines, [1]
        )
        self.assertEqual(
            suggest_formatting_patch(diff, [{"path": "f.py", "source": "x=3  \n"}])[
                "suggestions"
            ],
            [],
        )

    def test_formatting_rejects_multiline_literal_modification(self):
        diff = "--- a/f.py\n+++ b/f.py\n@@ -2 +2 @@\n-old\n+new  \n"
        r = suggest_formatting_patch(
            diff, [{"path": "f.py", "source": 'x="""\nnew  \n"""\n'}]
        )
        self.assertEqual(r["suggestions"], [])
        self.assertTrue(r["skipped"])

    def test_cli_incomplete_and_signature(self):
        for action, request, code in [
            ("changed", {"diff": DIFF, "entries": []}, 3),
            (
                "signature",
                {
                    "call_source": "f()",
                    "signature": {"name": "f", "parameters": [{"name": "x"}]},
                },
                1,
            ),
            ("source", {"path": "file.unknown", "source": "abc"}, 3),
        ]:
            with self.subTest(action=action):
                p = subprocess.run(
                    [sys.executable, "-m", "patchpilot", action],
                    cwd=ROOT,
                    input=json.dumps(request),
                    text=True,
                    capture_output=True,
                )
                self.assertEqual(p.returncode, code, p.stderr)


class IndependentReviewRegressionTests(unittest.TestCase):
    def test_new_file_requires_all_source_and_empty_old(self):
        diff = "--- /dev/null\n+++ b/f.py\n@@ -0,0 +1 @@\n+value = 1\n"
        self.assertTrue(
            review_changed(diff, [{"path": "f.py", "source": "value = 1\n"}])[
                "coverage_complete"
            ]
        )
        r = review_changed(diff, [{"path": "f.py", "source": "value = 1\nextra = 2\n"}])
        self.assertFalse(r["coverage_complete"])
        self.assertEqual(r["files"][0]["context_issue"]["kind"], "new_file_incomplete")
        empty = "diff --git a/f.py b/f.py\nnew file mode 100644\n"
        self.assertTrue(
            review_changed(empty, [{"path": "f.py", "source": ""}])["coverage_complete"]
        )
        self.assertFalse(
            review_changed(empty, [{"path": "f.py", "source": "value = 1\n"}])[
                "coverage_complete"
            ]
        )

    def test_diff_and_policy_omissions_not_complete(self):
        from patchpilot.analysis import review_diff

        source = "value = 1  \n" * 101
        diff = "--- /dev/null\n+++ b/f.py\n@@ -0,0 +1,101 @@\n" + "".join(
            "+" + line + "\n" for line in source.splitlines()
        )
        self.assertEqual(review_diff(diff)["omitted_findings"], 2)
        r = review_changed(diff, [{"path": "f.py", "source": source}])
        self.assertEqual(r["omitted_findings"], 1)
        self.assertFalse(r["coverage_complete"])
        source = "# patchpilot: invalid\n" * 101
        diff = "--- /dev/null\n+++ b/f.py\n@@ -0,0 +1,101 @@\n" + "".join(
            "+" + line + "\n" for line in source.splitlines()
        )
        r = review_changed(diff, [{"path": "f.py", "source": source}])
        self.assertEqual(r["omitted_policy_diagnostics"], 1)
        self.assertFalse(r["coverage_complete"])
        r = review_snapshot([{"path": "f.py", "source": source}])
        self.assertEqual(r["omitted_policy_diagnostics"], 1)
        self.assertTrue(compact_report(r)["coverage_incomplete"])

    def test_distinct_unresolved_external_locations(self):
        data = {
            "version": "2.1.0",
            "runs": [{"results": [{"ruleId": "QUALITY-1"}, {"ruleId": "QUALITY-1"}]}],
        }
        r = import_external_sarif(json.dumps(data))
        self.assertEqual(r["normalized_locations"], 2)
        self.assertEqual(r["unresolved_count"], 2)
        self.assertEqual({x["result"] for x in r["findings"]}, {1, 2})
        self.assertEqual(len({x["id"] for x in r["findings"]}), 2)
        self.assertEqual(r, import_external_sarif(json.dumps(data)))

    def test_compact_invalid_values_and_large_valid_snapshot(self):
        for invalid in (
            {"original_finding_count": "unknown"},
            {"syntax_ok": {}},
            {"coverage": "made_up"},
            {
                "files": [
                    {"path": "f.py", "coverage": "checked_complete", "syntax_ok": {}}
                ]
            },
            {"policy_diagnostics": None},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(InputError):
                compact_report(invalid)
        baseline = review_snapshot(
            [{"path": f"old-{i}.py", "source": "x=1\n"} for i in range(100)],
            complete_snapshot=True,
        )
        updated = review_snapshot(
            [{"path": f"new-{i}.py", "source": "x=1\n"} for i in range(100)],
            previous_manifest=baseline["manifest"],
            complete_snapshot=True,
        )
        self.assertEqual(len(compact_report(updated)["coverage"]), 200)
