# Third-party components

PatchPilot's analysis logic, documentation and identity artwork are original.
The stdio server uses the [official Model Context Protocol Python SDK](https://github.com/modelcontextprotocol/python-sdk), MIT, version 1.29.0. It and its dependencies are installed separately and retain their licenses. Python, diff and JSON analysis use the Python standard library; static grammar analysis additionally requires installed Tree-sitter dependencies. SDK installation is needed for the MCP server and protocol test.

The typed MCP request schema also uses [Pydantic](https://github.com/pydantic/pydantic), MIT, version range 2.11–2.x.

Static syntax uses [Tree-sitter](https://github.com/tree-sitter/py-tree-sitter) (MIT, 0.25.2) with the [JavaScript grammar](https://github.com/tree-sitter/tree-sitter-javascript) (MIT, 0.25.0) and [TypeScript/TSX grammar](https://github.com/tree-sitter/tree-sitter-typescript) (MIT, 0.23.2). All are installed as dependencies, not copied. The optional test suite uses Hypothesis (MPL-2.0), Ruff (MIT), and Black (MIT).

Version 0.4 adds the independently installed MIT grammars for [Go](https://github.com/tree-sitter/tree-sitter-go) (0.25.0), [Java](https://github.com/tree-sitter/tree-sitter-java) (0.23.5), [C#](https://github.com/tree-sitter/tree-sitter-c-sharp) (0.24.0), and [Dart](https://github.com/efrenbl/tree-sitter-dart) (0.1.0). Python 3.10 uses the separately installed [tomli](https://github.com/hukkin/tomli) (MIT) for TOML parsing. JSON Schema validation uses jsonschema (MIT) in tests, and coverage measurement uses coverage.py (Apache-2.0).

The optional benchmark uses tiktoken (MIT) to count a named tokenizer encoding locally. Public sample source attribution and fixed upstream revision/license links are in [benchmark documentation](benchmarks/BENCHMARK.md); no upstream source is bundled in the repository.
