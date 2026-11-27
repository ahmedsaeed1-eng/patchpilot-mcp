import sys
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
                response = await client.call_tool("review_diff", {"diff": "not a diff"})
                self.assertTrue(response.isError)
