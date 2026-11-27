# Third-party components

PatchPilot's analysis logic, documentation and identity artwork are original.
The stdio server uses the [official Model Context Protocol Python SDK](https://github.com/modelcontextprotocol/python-sdk), MIT, version 1.29.0. It and its dependencies are installed separately and retain their licenses. The core and CLI use only the Python standard library; SDK installation is needed for the MCP server and protocol test.

The typed MCP request schema also uses [Pydantic](https://github.com/pydantic/pydantic), MIT, version range 2.11–2.x.

Static syntax uses [Tree-sitter](https://github.com/tree-sitter/py-tree-sitter) (MIT, 0.25.2) with the [JavaScript grammar](https://github.com/tree-sitter/tree-sitter-javascript) (MIT, 0.25.0) and [TypeScript/TSX grammar](https://github.com/tree-sitter/tree-sitter-typescript) (MIT, 0.23.2). All are installed as dependencies, not copied. The optional test suite uses Hypothesis (MPL-2.0), Ruff (MIT), and Black (MIT).
