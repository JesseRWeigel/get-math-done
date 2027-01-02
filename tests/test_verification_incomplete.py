"""A registry containing no proof cannot yield an overall PASS."""
import asyncio
import json
import sys
import tempfile
import unittest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class IncompleteProofTests(unittest.IsolatedAsyncioTestCase):
    async def test_mcp_requires_proof_evidence_for_pass(self):
        cases = (
            ({}, "SKIP", "PARTIAL"),
            ({"proof_steps": []}, "SKIP", "PARTIAL"),
            ({"counterexample_search_conducted": True, "total_cases": 2}, "SKIP", "PARTIAL"),
            ({"logical_gaps": ["unsupported implication"]}, "FAIL", "FAIL"),
            ({"proof_steps": ["verified step"]}, "PASS", "PASS"),
        )
        with tempfile.TemporaryDirectory() as project:
            params = StdioServerParameters(command=sys.executable, args=["-m", "gmd.mcp.verification_server"], cwd=project)
            async with asyncio.timeout(15):
                async with stdio_client(params) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        for evidence, status, overall in cases:
                            with self.subTest(evidence=evidence):
                                response = await session.call_tool("run_verification", {"evidence": evidence})
                                self.assertFalse(response.isError, response.content)
                                result = json.loads(response.content[0].text)
                                self.assertEqual(status, result["results"]["logical_validity"]["status"])
                                self.assertEqual(overall, result["overall"])
                                summary = await session.call_tool("get_verdict", {"evidence": evidence})
                                self.assertFalse(summary.isError, summary.content)
                                self.assertEqual(overall, json.loads(summary.content[0].text)["overall"])
