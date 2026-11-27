import unittest
from pathlib import Path
from patchpilot.analysis import review_diff, review_python, InputError

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/inventory.diff"


class DiffTests(unittest.TestCase):
    def test_totals_and_exact_lines(self):
        result = review_diff(EXAMPLE.read_text())
        self.assertEqual(
            result["totals"], {"files": 2, "added": 4, "removed": 1, "churn": 5}
        )
        self.assertEqual(result["files"][0]["added_lines"], [2, 3, 4])
        self.assertEqual(result["files"][0]["removed_lines"], [2])
        self.assertEqual(result["test_paths"], ["tests/test_inventory.py"])
        self.assertFalse(result["budget"]["exceeded"])

    def test_budget_and_no_test_hint(self):
        source = "--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-old\n+new  \n"
        r = review_diff(source, change_budget=1)
        self.assertTrue(r["budget"]["exceeded"])
        self.assertEqual(
            {f["code"] for f in r["findings"]},
            {"CHANGE_BUDGET", "NO_TEST_PATH", "TRAILING_WHITESPACE"},
        )
        self.assertEqual(
            [f for f in r["findings"] if f["code"] == "TRAILING_WHITESPACE"][0]["line"],
            1,
        )

    def test_new_and_deleted_files(self):
        text = "--- /dev/null\n+++ b/new.py\n@@ -0,0 +1 @@\n+x=1\n--- a/old.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-x=0\n"
        r = review_diff(text)
        self.assertEqual([f["path"] for f in r["files"]], ["new.py", "old.py"])
        self.assertEqual(r["totals"]["churn"], 2)

    def test_marker_and_header_like_content(self):
        text = "--- a/file\n+++ b/file\n@@ -1 +1 @@\n--- old\n\\ No newline at end of file\n+++ new\n\\ No newline at end of file\n"
        r = review_diff(text)
        self.assertEqual(r["totals"]["churn"], 2)

    def test_bad_diffs(self):
        for text in (
            "",
            "Binary files a and b differ",
            "--- a/x\n+++ b/x\n@@ -1 +1 @@\n-old\n",
            "--- a/x\n+++ b/x\n@@ -1 +1 @@\n+new\n+extra\n",
            "--- a/x\n+++ b/x\n@@ -1 +1 @@\n-old\n+new\n@@ -1 +1 @@\n-old\n+new\n",
            "--- a/x\n+++ b/x\n",
        ):
            with self.subTest(text=text), self.assertRaises(InputError):
                review_diff(text)

    def test_bounds(self):
        with self.assertRaises(InputError):
            review_diff("x" * 262145)
        with self.assertRaises(InputError):
            review_diff(EXAMPLE.read_text(), file_budget=0)

    def test_unicode_is_not_a_line_break(self):
        r = review_diff("--- a/x\n+++ b/x\n@@ -1 +1 @@\n-old\n+new\u2028text\n")
        self.assertEqual(r["totals"]["added"], 1)


class PythonTests(unittest.TestCase):
    def test_syntax_offset(self):
        r = review_python("def bad(:\n", path="module.py", start_line=42)
        self.assertFalse(r["syntax_ok"])
        self.assertEqual(r["findings"][0]["line"], 42)
        self.assertEqual(r["findings"][0]["evidence"], "fact")

    def test_duplicate_definition_and_scope(self):
        r = review_python(
            "def a(): pass\ndef a(): pass\nclass X:\n def a(self): pass\n"
        )
        findings = [f for f in r["findings"] if f["code"] == "DUPLICATE_DEFINITION"]
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["line"], 2)

    def test_accessors_are_excluded(self):
        r = review_python(
            "class A:\n @property\n def x(self): return 1\n @x.setter\n def x(self, val): pass\n"
        )
        self.assertFalse(
            any(f["code"] == "DUPLICATE_DEFINITION" for f in r["findings"])
        )

    def test_import_hints_only_for_complete_module(self):
        source = "from __future__ import annotations\nimport os\nimport math\nfrom x import y as y\nprint(math.pi)\n"
        self.assertEqual(review_python(source)["findings"], [])
        findings = review_python(source, complete_module=True)["findings"]
        self.assertEqual(len(findings), 1)
        self.assertIn("'os'", findings[0]["message"])

    def test_complexity_nested_functions_not_counted_twice(self):
        source = "def outer(x):\n def inner(y):\n  if y and x: return 1\n  return 0\n return inner(x)\n"
        r = review_python(source, complexity_threshold=3)
        self.assertEqual([f["branch_score"] for f in r["functions"]], [1, 3])
        self.assertEqual(r["findings"][0]["line"], 2)

    def test_no_execution_and_path_label(self):
        r = review_python(
            "raise RuntimeError('never execute me')", path="/arbitrary/example.py"
        )
        self.assertTrue(r["syntax_ok"])
        self.assertEqual(r["path"], "/arbitrary/example.py")

    def test_compiler_context_and_correctness_checks(self):
        self.assertFalse(review_python("return 1")["syntax_ok"])
        source = "def f():\n return {'x': 1, 'x': 2}\n print('never')\n"
        findings = review_python(source)["findings"]
        self.assertEqual(
            {f["code"] for f in findings},
            {"DUPLICATE_LITERAL_KEY", "UNREACHABLE_STATEMENT"},
        )

    def test_invalid_threshold(self):
        with self.assertRaises(InputError):
            review_python("x=1", complexity_threshold=1)


if __name__ == "__main__":
    unittest.main()
