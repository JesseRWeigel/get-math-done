"""Crash and concurrency regression checks for the installed state engine."""

import asyncio
import fcntl
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from gmd.core.constants import ProjectLayout
from gmd.core.state import ProjectState, StateEngine
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class StatePersistenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_interrupted_mcp_write_preserves_authoritative_state(self):
        # Exercise a real OS-enforced partial-write failure rather than mocking
        # the persistence code. Only this disposable subprocess is limited.
        with tempfile.TemporaryDirectory() as project:
            layout = ProjectLayout(root=Path(project))
            engine = StateEngine(layout)
            engine.save(ProjectState(project_name="Synthetic proof"))
            original = layout.state_json.read_bytes(), layout.state_md.read_bytes()
            self.assertLess(len(original[0]), 4096)
            parameters = StdioServerParameters(
                command=sys.executable,
                args=["-c", "import resource, signal, asyncio; "
                      "from gmd.mcp.conventions_server import main; "
                      "signal.signal(signal.SIGXFSZ, signal.SIG_IGN); "
                      "resource.setrlimit(resource.RLIMIT_FSIZE, (4096, 4096)); "
                      "asyncio.run(main())"],
                cwd=project,
            )
            async with asyncio.timeout(15):
                async with stdio_client(parameters) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        rejected = await session.call_tool("convention_set", {
                            "field": "proof_style", "value": "x" * 16384,
                            "locked_by": "synthetic",
                        })
                        self.assertTrue(rejected.isError, rejected.content)
                        self.assertEqual(original, (
                            layout.state_json.read_bytes(), layout.state_md.read_bytes()
                        ))
                        self.assertEqual({}, engine.load().conventions)
                        succeeded = await session.call_tool("convention_set", {
                            "field": "proof_style", "value": "direct",
                            "locked_by": "synthetic",
                        })
                        self.assertEqual("locked", json.loads(succeeded.content[0].text)["status"])
                        self.assertEqual("direct", engine.get_convention("proof_style"))
                        self.assertFalse(layout.state_write_intent.exists())

    def test_interrupted_markdown_publish_recovers_from_new_json(self):
        with tempfile.TemporaryDirectory() as project:
            layout = ProjectLayout(root=Path(project))
            engine = StateEngine(layout)
            engine.save(ProjectState(project_name="Synthetic proof"))
            original_md = layout.state_md.read_bytes()
            real_replace = os.replace

            def interrupt_markdown(source, destination):
                if destination == layout.state_md:
                    raise OSError("synthetic interruption before Markdown publish")
                real_replace(source, destination)

            with patch("gmd.core.state.os.replace", side_effect=interrupt_markdown):
                with self.assertRaises(OSError):
                    engine.set_convention("proof_style", "direct", "phase-1")
            self.assertEqual("direct", engine.get_convention("proof_style"))
            self.assertEqual(original_md, layout.state_md.read_bytes())
            self.assertTrue(layout.state_write_intent.exists())
            self.assertTrue(engine.recover_if_needed())
            self.assertIn("**proof_style**: direct", layout.state_md.read_text())
            self.assertFalse(layout.state_write_intent.exists())
            self.assertFalse(engine.recover_if_needed())

    def test_state_updates_read_under_writer_lock(self):
        class LockRequiredEngine(StateEngine):
            def load(self):
                with (self.layout.gmd_dir / ".state.lock").open("r") as other:
                    try:
                        fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        pass
                    else:
                        fcntl.flock(other, fcntl.LOCK_UN)
                        raise AssertionError("read-modify-write without writer lock")
                return super().load()

        with tempfile.TemporaryDirectory() as project:
            layout = ProjectLayout(root=Path(project))
            engine = StateEngine(layout)
            engine.save(ProjectState(project_name="Synthetic proof"))
            guarded = LockRequiredEngine(layout)
            layout.state_write_intent.write_text("{}")
            layout.state_md.write_text("stale")
            for method in (
                guarded.recover_if_needed, guarded.sync,
                lambda: guarded.add_decision("1", "direct proof", "synthetic"),
                lambda: guarded.set_result("lemma", 42),
            ):
                with self.subTest(method=method):
                    method()
            self.assertEqual(42, engine.get_result("lemma"))
            self.assertEqual("direct proof", engine.load().decisions[0].decision)
            self.assertIn("Synthetic proof", layout.state_md.read_text())


if __name__ == "__main__":
    unittest.main()
