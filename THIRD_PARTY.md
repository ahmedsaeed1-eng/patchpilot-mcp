# Third-party components

PatchPilot's analysis logic, documentation and identity artwork are original.
The stdio server uses the [official Model Context Protocol Python SDK](https://github.com/modelcontextprotocol/python-sdk), MIT, version 1.29.0. It and its dependencies are installed separately and retain their licenses. The core and CLI use only the Python standard library; SDK installation is needed for the MCP server and protocol test.

The typed MCP request schema also uses [Pydantic](https://github.com/pydantic/pydantic), MIT, version range 2.11–2.x.
