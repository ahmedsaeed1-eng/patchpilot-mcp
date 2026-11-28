import hashlib
import unittest
from patchpilot.analysis import InputError, review_python
from patchpilot.json_review import review_json
from patchpilot.snapshot import review_snapshot, attach_ids


class JSONTests(unittest.TestCase):
    def test_valid_primitives_unicode_large_numbers(self):
        for source in (
            "null",
            '[true,false,null,1e9999,"\\u0645"]',
            '{"nested": {"x": 1}}',
            "-0.01E+9",
            "[]",
            "{}",
        ):
            with self.subTest(source=source):
                self.assertTrue(review_json(source)["syntax_ok"])

    def test_invalid_grammar(self):
        for source in (
            "",
            "NaN",
            "Infinity",
            "01",
            "-",
            "1.",
            "1e",
            "[1,]",
            '{"x":1,}',
            '{"x" 1}',
            "{}[]",
            '"bad\\q"',
            "// comment",
        ):
            with self.subTest(source=source):
                r = review_json(source, complete=True)
                self.assertFalse(r["syntax_ok"])
                self.assertEqual(r["findings"][0]["code"], "JSON_SYNTAX")

    def test_duplicate_decoded_key_locations_and_scope(self):
        source = '{"a": 1,\n "\\u0061": 2, "a": 3, "inner": {"a": 4}}'
        r = review_json(source, path="config.json", start_line=7)
        self.assertTrue(r["syntax_ok"])
        self.assertEqual(
            [(f["line"], f["column"]) for f in r["findings"]], [(8, 2), (8, 15)]
        )
        self.assertEqual(len(attach_ids(r["findings"])), 2)

    def test_bounds(self):
        with self.assertRaises(InputError):
            review_json("[" * 102 + "0" + "]" * 102)
        with self.assertRaises(InputError):
            review_json(" " * 262145)

    def test_source_unicode_encoding_rejected(self):
        with self.assertRaises(InputError):
            review_json(chr(0xD800))


class SnapshotTests(unittest.TestCase):
    def test_incremental_rechecks_only_changed(self):
        original = [
            {"path": "a.py", "source": "x=1"},
            {"path": "b.json", "source": "{}"},
        ]
        first = review_snapshot(original, complete_snapshot=True)
        self.assertEqual(first["checked_files"], 2)
        revised = [original[0], {"path": "b.json", "source": '{"x":1,"x":2}'}]
        result = review_snapshot(revised, first["manifest"], complete_snapshot=True)
        self.assertEqual(
            result["counts"],
            dict(added=0, changed=1, unchanged=1, removed=0, omitted_unknown=0),
        )
        self.assertEqual(result["checked_files"], 1)
        a, b = result["files"]
        self.assertEqual(a["coverage"], "not_rechecked")
        self.assertIsNone(a["syntax_ok"])
        self.assertTrue(b["syntax_ok"])
        self.assertEqual(result["findings"][0]["code"], "JSON_DUPLICATE_KEY")
        self.assertEqual(len(b["test_plan"]), 1)
        self.assertNotIn("source", result["manifest"][0])
        again = review_snapshot(revised, first["manifest"], complete_snapshot=True)
        self.assertEqual(again["findings"][0]["id"], result["findings"][0]["id"])

    def test_unknown_omission_vs_explicit_complete_snapshot(self):
        old = review_snapshot([{"path": "a.py", "source": "x=1"}])["manifest"]
        unknown = review_snapshot([], old)
        self.assertEqual(unknown["counts"]["omitted_unknown"], 1)
        self.assertEqual(len(unknown["manifest"]), 1)
        removed = review_snapshot([], old, complete_snapshot=True)
        self.assertEqual(removed["counts"]["removed"], 1)
        self.assertEqual(removed["manifest"], [])
        self.assertTrue(removed["files"][0]["test_plan"])

    def test_digest_only_then_source_gets_reviewed(self):
        digest = hashlib.sha256(b"x=").hexdigest()
        first = review_snapshot([{"path": "file.py", "digest": digest}])
        self.assertEqual(first["files"][0]["coverage"], "unknown_digest_only")
        second = review_snapshot(
            [{"path": "file.py", "source": "x="}], first["manifest"]
        )
        self.assertEqual(second["counts"]["unchanged"], 1)
        self.assertEqual(second["checked_files"], 1)
        self.assertFalse(second["files"][0]["syntax_ok"])

    def test_explicit_unchecked_unsupported_fragment(self):
        r = review_snapshot(
            [
                {"path": "a.unknown", "source": "function ???"},
                {
                    "path": "b.py",
                    "source": "def f(:",
                    "complete": False,
                    "start_line": 32,
                },
            ]
        )
        self.assertEqual(r["files"][0]["coverage"], "unknown_unsupported_language")
        self.assertIsNone(r["files"][0]["syntax_ok"])
        self.assertEqual(r["files"][1]["coverage"], "checked_fragment")
        self.assertEqual(r["findings"][0]["line"], 32)

    def test_recheck_switch_and_changed_profile(self):
        entries = [{"path": "a.py", "source": "x=1"}]
        old = review_snapshot(entries)["manifest"]
        self.assertEqual(review_snapshot(entries, old)["checked_files"], 0)
        self.assertEqual(
            review_snapshot(entries, old, recheck_unchanged=True)["checked_files"], 1
        )
        self.assertEqual(
            review_snapshot(entries, old, complexity_threshold=5)["checked_files"], 1
        )

    def test_manifest_validation(self):
        for entries in (
            [{"path": "a.py", "digest": "bad"}],
            [{"path": "a.py", "source": "x", "digest": "0" * 64}],
            [{"path": "a.py", "source": "x"}, {"path": "a.py", "source": "y"}],
            [{"path": "a.py", "source": "x", "start_line": 2}],
            [{"path": "a.py", "source": "x", "complete": "false"}],
            [{"path": "a.py", "source": "x", "unknown": True}],
        ):
            with self.subTest(entries=entries), self.assertRaises(InputError):
                review_snapshot(entries)

    def test_batch_limit(self):
        entries = [{"path": f"{n}.txt", "source": "x" * 250000} for n in range(5)]
        with self.assertRaises(InputError):
            review_snapshot(entries)

    def test_stable_ids_dedup_and_prior_errors_not_clean(self):
        entry = {"path": "a.py", "source": "x={'é':1, 'é':2, 'é':3}"}
        result = review_snapshot([entry])
        self.assertEqual(len({f["id"] for f in result["findings"]}), 2)
        self.assertEqual(
            len(attach_ids([result["findings"][0], result["findings"][0]])), 1
        )
        bad = review_snapshot([{"path": "bad.py", "source": "x="}])
        self.assertFalse(bad["files"][0]["syntax_ok"])
        same = review_snapshot([{"path": "bad.py", "source": "x="}], bad["manifest"])
        self.assertIsNone(same["files"][0]["syntax_ok"])
        self.assertEqual(same["checked_files"], 0)

    def test_error_priority_when_capped(self):
        noisy = "{" + ",".join('"a":1' for i in range(102)) + "}"
        r = review_snapshot(
            [{"path": "a.json", "source": noisy}, {"path": "z.py", "source": "x="}]
        )
        self.assertEqual(len(r["findings"]), 100)
        self.assertEqual(r["findings"][0]["severity"], "error")
        self.assertGreater(r["omitted_findings"], 0)

    def test_python_columns_unicode_and_cr(self):
        r = review_python("x=0\rdata={'é':1, 'é':2}")
        f = r["findings"][0]
        self.assertEqual((f["line"], f["column"]), (2, 14))
