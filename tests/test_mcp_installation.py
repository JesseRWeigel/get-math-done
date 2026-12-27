"""Verify the installed package's registered MCP endpoints over stdio.

Run in a fresh Python environment after installing the package:
    python -m pip install .
    python -m unittest discover -s tests -p 'test_*.py'
No model, API credentials, or live project is used.
"""

import asyncio
import json
from pathlib import Path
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

    async def test_advance_plan_rejects_unknown_inactive_and_replayed_phase(self):
        from gmd.core.constants import ProjectLayout
        from gmd.core.state import PhaseState, ProjectState, StateEngine
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        with tempfile.TemporaryDirectory(prefix="gmd-advance-test-") as project:
            layout = ProjectLayout(root=Path(project))
            engine = StateEngine(layout)
            engine.save(ProjectState(
                current_phase="1",
                phases={
                    "1": PhaseState(id="1", title="Conjecture", status="active"),
                    "2": PhaseState(id="2", title="Proof"),
                    "3": PhaseState(id="3", title="Review"),
                },
            ))

            parameters = StdioServerParameters(
                command=sys.executable,
                args=["-m", "gmd.mcp.state_server"],
                cwd=project,
            )
            async with asyncio.timeout(15):
                async with stdio_client(parameters) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()

                        async def advance(phase_id):
                            response = await session.call_tool(
                                "advance_plan", {"phase_id": phase_id}
                            )
                            return json.loads(response.content[0].text)

                        def snapshot():
                            return (layout.state_json.read_bytes(), layout.state_md.read_bytes())

                        original = snapshot()
                        for phase_id in ("missing", "2"):
                            with self.subTest(phase_id=phase_id):
                                self.assertIn("error", await advance(phase_id))
                                self.assertEqual(snapshot(), original)
                        result = await advance("1")
                        self.assertEqual(result["status"], "ok")
                        self.assertEqual(result["current_phase"], "2")
                        after = snapshot()
                        self.assertIn("error", await advance("1"))
                        self.assertEqual(snapshot(), after)
                        self.assertEqual((await advance("2"))["current_phase"], "3")
                        self.assertEqual((await advance("3"))["current_phase"], "")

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
