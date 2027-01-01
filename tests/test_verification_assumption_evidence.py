"""An untracked hypothesis cannot certify the proof."""
import asyncio
import json
import sys
import tempfile
import unittest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class AssumptionEvidenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_mcp_tracks_used_hypotheses_and_rejects_malformed_evidence(self):
        cases = (
            ({"assumptions_stated": ["n > 0"], "assumptions_used": ["n > 0", "n is even"]}, "FAIL"),
            ({"assumptions_used": ["n is even"]}, "FAIL"),
            ({"assumptions_stated": "not assumed: n is even", "assumptions_used": ["n is even"]}, "FAIL"),
            ({"assumptions_stated": ["n is even"], "assumptions_used": "not assumed: n is even"}, "FAIL"),
            ({"circular_dependencies": None}, "FAIL"),
            ({"assumptions_stated": ["n > 0"], "assumptions_used": ["n > 0"], "circular_dependencies": []}, "PASS"),
            ({"assumptions_stated": ["n > 0"], "assumptions_used": []}, "WARN"),
            ({"circular_dependencies": ["A relies on A"]}, "FAIL"),
            ({}, "PASS"),
        )
        with tempfile.TemporaryDirectory() as project:
            params = StdioServerParameters(
                command=sys.executable, args=["-m", "gmd.mcp.verification_server"], cwd=project
            )
            async with asyncio.timeout(15):
                async with stdio_client(params) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        for evidence, status in cases:
                            with self.subTest(evidence=evidence):
                                response = await session.call_tool("run_verification", {"evidence": evidence})
                                self.assertFalse(response.isError, response.content)
                                verdict = json.loads(response.content[0].text)
                                self.assertEqual(status, verdict["results"]["assumption_tracking"]["status"])
                                if status == "FAIL":
                                    self.assertEqual("FAIL", verdict["overall"])
                                    summary = await session.call_tool("get_verdict", {"evidence": evidence})
                                    self.assertFalse(summary.isError, summary.content)
                                    self.assertIn("assumption_tracking", {
                                        r["check_id"] for r in json.loads(summary.content[0].text)["critical_failures"]
                                    })


if __name__ == "__main__":
    unittest.main()
