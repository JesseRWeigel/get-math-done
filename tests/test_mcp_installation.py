"""Verify the installed package's registered MCP endpoints over stdio.

Run in a fresh Python environment after installing the package:
    python -m pip install .
    python -m unittest discover -s tests -p 'test_*.py'
No model, API credentials, or live project is used.
"""

import asyncio
import importlib.metadata
import sys
import tempfile
import unittest


class McpInstallationTests(unittest.IsolatedAsyncioTestCase):
    def test_sdk_is_a_declared_runtime_dependency(self):
        requirements = importlib.metadata.requires("get-math-done") or []
        self.assertTrue(
            any(requirement.startswith(("mcp<", "mcp>", "mcp=", "mcp~"))
                or requirement == "mcp" for requirement in requirements),
            "The installer registers six MCP servers, but the package does not "
            "declare the MCP SDK as a runtime dependency.",
        )

    async def test_registered_servers_initialize_and_list_tools(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        endpoints = {
            "state": "get_state",
            "conventions": "convention_list",
            "protocols": "list_protocols",
            "verification": "get_check_list",
            "errors": "get_error_catalog",
            "patterns": "get_patterns",
        }
        with tempfile.TemporaryDirectory(prefix="gmd-mcp-test-") as project:
            for name, expected_tool in endpoints.items():
                with self.subTest(server=name):
                    parameters = StdioServerParameters(
                        command=sys.executable,
                        args=["-m", f"gmd.mcp.{name}_server"],
                        cwd=project,
                    )
                    async with asyncio.timeout(15):
                        async with stdio_client(parameters) as (read, write):
                            async with ClientSession(read, write) as session:
                                response = await session.initialize()
                                self.assertEqual(response.serverInfo.name, f"gmd-{name}")
                                listed = await session.list_tools()
                                self.assertIn(expected_tool, {tool.name for tool in listed.tools})


if __name__ == "__main__":
    unittest.main()
