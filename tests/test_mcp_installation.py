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
import subprocess
import sysconfig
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

    def test_installed_cli_initializes_project_without_overwriting_state(self):
        from gmd import __version__
        from gmd.core.constants import ProjectLayout
        from gmd.core.config import GMDConfig
        from gmd.core.state import StateEngine

        scripts = Path(sysconfig.get_path("scripts"))
        cli = scripts / ("gmd.exe" if sys.platform == "win32" else "gmd")
        with tempfile.TemporaryDirectory(prefix="gmd-cli-test-") as project:
            root = Path(project)
            layout = ProjectLayout(root=root / "research")

            def run(*args):
                return subprocess.run([str(cli), *args], cwd=root,
                                      capture_output=True, text=True, timeout=15)

            help_result = run("--help")
            self.assertEqual(help_result.returncode, 0, help_result.stderr)
            self.assertIn("init", help_result.stdout)
            version = run("--version")
            self.assertEqual(version.returncode, 0, version.stderr)
            self.assertEqual(version.stdout.strip(), __version__)
            self.assertFalse(layout.gmd_dir.exists())
            layout.root.mkdir()
            unrelated = layout.root / "notes.txt"
            unrelated.write_text("keep me")
            initialized = run("init", str(layout.root), "--name", "Synthetic proof")
            self.assertEqual(initialized.returncode, 0, initialized.stderr)
            self.assertEqual(StateEngine(layout).load().project_name, "Synthetic proof")
            self.assertEqual(GMDConfig.load(layout), GMDConfig())
            files = (layout.state_json, layout.state_md, layout.config_json)
            original = [file.read_bytes() for file in files]
            refused = run("init", str(layout.root), "--name", "Replacement")
            self.assertNotEqual(refused.returncode, 0)
            self.assertIn("already exists", refused.stderr)
            self.assertEqual([file.read_bytes() for file in files], original)
            self.assertEqual(unrelated.read_text(), "keep me")
            incapable_root = root / "not-a-directory"
            incapable_root.write_text("preserve")
            failed = run("init", str(incapable_root))
            self.assertNotEqual(failed.returncode, 0)
            self.assertNotIn("Initialized local project", failed.stdout)
            self.assertEqual(incapable_root.read_text(), "preserve")
            if sys.platform != "win32":
                alias_root = root / "alias"
                alias_root.mkdir()
                alias = alias_root / ".gmd"
                absent_target = root / "missing-target"
                alias.symlink_to(absent_target, target_is_directory=True)
                refused_alias = run("init", str(alias_root))
                self.assertNotEqual(refused_alias.returncode, 0)
                self.assertIn("already exists", refused_alias.stderr)
                self.assertTrue(alias.is_symlink())
                self.assertFalse(absent_target.exists())

    async def test_advance_plan_rejects_unknown_inactive_and_replayed_phase(self):
        from gmd.core.constants import ProjectLayout
        from gmd.core.state import PhaseState, ProjectState, StateEngine
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        with tempfile.TemporaryDirectory(prefix="gmd-advance-test-") as project:
            layout = ProjectLayout(root=Path(project))
            engine = StateEngine(layout)
            engine.save(ProjectState(
                current_phase="1", current_plan="01-02",
                phases={
                    "1": PhaseState(id="1", title="Conjecture", status="active", current_plan="01-02"),
                    "2": PhaseState(id="2", title="Proof", current_plan="02-01"),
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
                        async def assert_position(phase_id, plan_id):
                            response = await session.call_tool("get_current_position", {})
                            self.assertFalse(response.isError, response.content)
                            position = json.loads(response.content[0].text)
                            self.assertEqual((phase_id, plan_id),
                                             (position["current_phase"], position["current_plan"]))
                            self.assertIn(f"**Plan**: {plan_id or '(none)'}",
                                          layout.state_md.read_text())

                        await assert_position("2", "02-01")
                        self.assertIsNone(engine.load().phases["1"].current_plan)
                        after = snapshot()
                        self.assertIn("error", await advance("1"))
                        self.assertEqual(snapshot(), after)
                        self.assertEqual((await advance("2"))["current_phase"], "3")
                        await assert_position("3", "")
                        self.assertIsNone(engine.load().phases["2"].current_plan)
                        self.assertEqual((await advance("3"))["current_phase"], "")
                        await assert_position("", "")

    async def test_convention_lock_refuses_conflicting_value_and_preserves_provenance(self):
        from gmd.core.constants import ProjectLayout
        from gmd.core.state import StateEngine, ProjectState
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        with tempfile.TemporaryDirectory(prefix="gmd-convention-test-") as project:
            layout = ProjectLayout(root=Path(project))
            engine = StateEngine(layout)
            engine.save(ProjectState(project_name="Synthetic proof"))
            parameters = StdioServerParameters(
                command=sys.executable, args=["-m", "gmd.mcp.conventions_server"],
                cwd=project,
            )
            async with asyncio.timeout(15):
                async with stdio_client(parameters) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()

                        async def lock(value, phase):
                            response = await session.call_tool(
                                "convention_set", {
                                    "field": "set_notation", "value": value,
                                    "locked_by": phase, "rationale": phase,
                                }
                            )
                            return json.loads(response.content[0].text)

                        def snapshot():
                            return (layout.state_json.read_bytes(), layout.state_md.read_bytes())

                        self.assertEqual((await lock("includes zero", "phase-1"))["status"], "locked")
                        original = snapshot()
                        with self.subTest("conflicting"):
                            self.assertIn("error", await lock("excludes zero", "phase-2"))
                            self.assertEqual(snapshot(), original)
                        with self.subTest("idempotent"):
                            self.assertEqual((await lock("includes zero", "phase-3"))["status"], "locked")
                            self.assertEqual(snapshot(), original)
                            self.assertEqual(engine.load().conventions["set_notation"].locked_by, "phase-1")

    async def test_concurrent_convention_locks_keep_one_winner(self):
        from gmd.core.constants import ProjectLayout
        from gmd.core.state import ProjectState, StateEngine
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        with tempfile.TemporaryDirectory(prefix="gmd-concurrent-lock-") as project:
            layout = ProjectLayout(root=Path(project))
            engine = StateEngine(layout)
            engine.save(ProjectState(project_name="Synthetic proof"))
            parameters = StdioServerParameters(
                command=sys.executable, args=["-m", "gmd.mcp.conventions_server"],
                cwd=project,
            )
            async with asyncio.timeout(15):
                async with stdio_client(parameters) as (read_a, write_a):
                    async with ClientSession(read_a, write_a) as session_a:
                        await session_a.initialize()
                        async with stdio_client(parameters) as (read_b, write_b):
                            async with ClientSession(read_b, write_b) as session_b:
                                await session_b.initialize()

                                async def lock(session, value, phase):
                                    response = await session.call_tool(
                                        "convention_set", {
                                            "field": "proof_style", "value": value,
                                            "locked_by": phase,
                                        }
                                    )
                                    return json.loads(response.content[0].text)

                                first, second = await asyncio.gather(
                                    lock(session_a, "direct", "phase-a"),
                                    lock(session_b, "induction", "phase-b"),
                                )
                                winners = [r for r in (first, second) if r.get("status") == "locked"]
                                losers = [r for r in (first, second) if "error" in r]
                                self.assertEqual(len(winners), 1)
                                self.assertEqual(len(losers), 1)
                                stored = engine.load().conventions["proof_style"]
                                self.assertEqual(stored.value, winners[0]["value"])
                                self.assertEqual(stored.locked_by, "phase-a" if stored.value == "direct" else "phase-b")

    async def test_health_check_does_not_create_missing_state(self):
        from gmd.core.constants import ProjectLayout
        from gmd.core.state import ProjectState, StateEngine
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        with tempfile.TemporaryDirectory(prefix="gmd-health-test-") as project:
            layout = ProjectLayout(root=Path(project))
            parameters = StdioServerParameters(
                command=sys.executable,
                args=["-m", "gmd.mcp.state_server"],
                cwd=project,
            )
            async with asyncio.timeout(15):
                async with stdio_client(parameters) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()

                        async def check():
                            response = await session.call_tool("run_health_check", {})
                            return json.loads(response.content[0].text)

                        self.assertEqual((await check())["status"], "unhealthy")
                        self.assertFalse(layout.gmd_dir.exists())
                        layout.gmd_dir.mkdir()
                        layout.state_md.write_text("Existing research")
                        self.assertEqual((await check())["status"], "unhealthy")
                        self.assertEqual(layout.state_md.read_text(), "Existing research")
                        self.assertFalse(layout.state_json.exists())
                        StateEngine(layout).save(ProjectState(project_name="Synthetic"))
                        layout.state_md.write_text("Stale state")
                        result = await check()
                        self.assertEqual(result["status"], "healthy")
                        self.assertEqual(result["project_name"], "Synthetic")
                        self.assertIn("Synthetic", layout.state_md.read_text())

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
