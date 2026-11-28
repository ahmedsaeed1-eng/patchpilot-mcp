"""Bounded property-based checks, using Hypothesis-generated benign inputs."""

import json
import unittest
from hypothesis import given, settings, strategies as st
from patchpilot.analysis import InputError, review_diff
from patchpilot.json_review import review_json
from patchpilot.snapshot import review_snapshot

settings.register_profile("patchpilot", max_examples=75, deadline=None, database=None)
settings.load_profile("patchpilot")


class PropertyTests(unittest.TestCase):
    @given(
        st.lists(st.text(alphabet="abc 123+-", max_size=30), min_size=1, max_size=20)
    )
    def test_diff_addition_line_invariant(self, rows):
        text = (
            f"--- /dev/null\n+++ b/sample.txt\n@@ -0,0 +1,{len(rows)} @@\n"
            + "".join("+" + r + "\n" for r in rows)
        )
        result = review_diff(text)
        self.assertEqual(result["totals"]["added"], len(rows))
        self.assertEqual(
            result["files"][0]["added_lines"], list(range(1, len(rows) + 1))
        )

    @given(st.text(alphabet='abc+-@\\ "\n0123', max_size=300))
    def test_adversarial_diff_text_returns_or_rejects(self, text):
        try:
            result = review_diff(text)
        except InputError:
            return
        if text == "":
            self.assertEqual(result["coverage"], "unknown_empty_input")
        else:
            self.assertGreater(result["totals"]["files"], 0)

    @given(
        st.recursive(
            st.none()
            | st.booleans()
            | st.integers(min_value=-100000, max_value=100000)
            | st.text(max_size=20),
            lambda child: st.lists(child, max_size=5)
            | st.dictionaries(st.text(max_size=10), child, max_size=5),
            max_leaves=20,
        )
    )
    def test_valid_json_generated(self, value):
        self.assertTrue(review_json(json.dumps(value))["syntax_ok"])

    @given(st.integers(min_value=0, max_value=100000))
    def test_unchanged_snapshot_does_not_recheck(self, value):
        entries = [{"path": "x.py", "source": f"x={value}"}]
        first = review_snapshot(entries)
        second = review_snapshot(entries, first["manifest"])
        self.assertEqual(second["checked_files"], 0)
        self.assertEqual(second["counts"]["unchanged"], 1)
