import sys
import json
from jsonschema import Draft202012Validator
import unittest
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]


class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_stdio(self):
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "patchpilot.server"], cwd=ROOT
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as client:
                await client.initialize()
                tools = await client.list_tools()
                self.assertEqual(
                    {t.name for t in tools.tools},
                    {
                        "review_diff",
                        "review_python",
                        "review_json",
                        "review_snapshot",
                        "review_javascript",
                        "export_sarif",
                        "review_source",
                        "review_changed",
                        "compare_call_signature",
                        "import_external_sarif",
                        "compact_report",
                        "suggest_formatting_patch",
                    },
                )
                self.assertTrue(all(t.annotations.readOnlyHint for t in tools.tools))
                response = await client.call_tool(
                    "review_diff",
                    {"diff": (ROOT / "examples/inventory.diff").read_text()},
                )
                self.assertFalse(response.isError)
                self.assertEqual(response.structuredContent["totals"]["files"], 2)
                response = await client.call_tool(
                    "review_python", {"source": "x =", "start_line": 9}
                )
                self.assertFalse(response.isError)
                self.assertEqual(response.structuredContent["findings"][0]["line"], 9)
                response = await client.call_tool(
                    "review_json", {"source": '{"a":1,"a":2}'}
                )
                self.assertFalse(response.isError)
                self.assertEqual(
                    response.structuredContent["findings"][0]["code"],
                    "JSON_DUPLICATE_KEY",
                )
                entries = [{"path": "a.py", "source": "x=1"}]
                first = await client.call_tool("review_snapshot", {"entries": entries})
                self.assertFalse(first.isError)
                s = await client.call_tool(
                    "review_snapshot",
                    {
                        "entries": entries,
                        "previous_manifest": first.structuredContent["manifest"],
                    },
                )
                self.assertFalse(s.isError)
                self.assertEqual(s.structuredContent["checked_files"], 0)
                response = await client.call_tool(
                    "review_javascript",
                    {"source": "const = ;", "language": "typescript"},
                )
                self.assertFalse(response.isError)
                self.assertFalse(response.structuredContent["syntax_ok"])
                sarif = await client.call_tool(
                    "export_sarif", {"findings": response.structuredContent["findings"]}
                )
                self.assertFalse(sarif.isError)
                self.assertEqual(sarif.structuredContent["version"], "2.1.0")
                schema = json.loads(
                    (ROOT / "schemas/tool-results-v0.4.1.json").read_text()
                )
                Draft202012Validator.check_schema(schema)

                async def checked(name, args):
                    value = await client.call_tool(name, args)
                    self.assertFalse(value.isError, name)
                    Draft202012Validator(
                        {"$ref": f"#/$defs/{name}", "$defs": schema["$defs"]}
                    ).validate(value.structuredContent)
                    return value.structuredContent

                d = "--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-x=1\n+x=2  \n"
                entry = {"path": "a.py", "source": "x=2  \n"}
                changed = await checked(
                    "review_changed", {"diff": d, "entries": [entry]}
                )
                await checked(
                    "review_source", {"source": "def f(x=[]): pass", "path": "a.py"}
                )
                await checked(
                    "compare_call_signature",
                    {
                        "call_source": "f()",
                        "signature": {"name": "f", "parameters": [{"name": "x"}]},
                    },
                )
                await checked("compact_report", {"report": changed})
                await checked(
                    "suggest_formatting_patch", {"diff": d, "entries": [entry]}
                )
                await checked(
                    "import_external_sarif",
                    {"sarif_text": '{"version":"2.1.0","runs":[]}'},
                )
                await checked("review_diff", {"diff": d})
                await checked("review_python", {"source": "def f(): pass"})
                await checked("review_json", {"source": "{}"})
                await checked("review_javascript", {"source": "let x=1"})
                await checked("review_snapshot", {"entries": [entry]})
                await checked("export_sarif", {"findings": changed["findings"]})
                for name, args in [
                    ("review_diff", {"diff": ""}),
                    ("review_python", {"source": ""}),
                    ("review_json", {"source": ""}),
                    ("review_javascript", {"source": ""}),
                    ("review_source", {"source": "", "complete": False}),
                    ("review_source", {"source": ""}),
                ]:
                    empty = await checked(name, args)
                    self.assertIsNone(empty["syntax_ok"])
                    self.assertEqual(empty["findings"][0]["code"], "NO_INPUT")
                cap = await checked(
                    "review_source",
                    {
                        "source": "".join(
                            f"def f{i}(x=[]): pass\n" for i in range(105)
                        ),
                        "path": "cap.py",
                    },
                )
                self.assertEqual(cap["omitted_findings"], 5)
                self.assertEqual(cap["coverage"], "checked_incomplete_findings")
                prompts = await client.list_prompts()
                self.assertEqual([p.name for p in prompts.prompts], ["bounded_review"])
                selected = await client.get_prompt("bounded_review")
                self.assertTrue(selected.messages)
                response = await client.call_tool("review_diff", {"diff": "not a diff"})
                self.assertTrue(response.isError)
