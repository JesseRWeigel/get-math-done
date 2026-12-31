"""Explicit negative evidence cannot be hidden by missing positive metadata."""
import asyncio
import json
import sys
import tempfile
import unittest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class VerificationNegativeEvidenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_mcp_verdict_reports_explicit_failures_even_without_metadata(self):
        cases = (
            ("logical_validity", {"logical_gaps": ["unsupported induction step"]},
             {"proof_steps": ["step"]}),
            ("counterexample_search", {"counterexamples_found": ["n=1"]},
             {"counterexample_search_conducted": True}),
            ("known_identity_matching", {"identity_mismatches": ["identity mismatch"]},
             {"known_identities_checked": ["identity"]}),
        )
        with tempfile.TemporaryDirectory() as project:
            parameters = StdioServerParameters(
                command=sys.executable,
                args=["-m", "gmd.mcp.verification_server"],
                cwd=project,
            )
            async with asyncio.timeout(15):
                async with stdio_client(parameters) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()

                        async def call(tool, evidence):
                            response = await session.call_tool(tool, {"evidence": evidence})
                            self.assertFalse(response.isError, response.content)
                            return json.loads(response.content[0].text)

                        for check, negative, metadata in cases:
                            for evidence in (negative, {**negative, **metadata}):
                                with self.subTest(check=check, evidence=evidence):
                                    result = await call("run_verification", evidence)
                                    self.assertEqual("FAIL", result["overall"])
                                    self.assertEqual("FAIL", result["results"][check]["status"])
                                    summary = await call("get_verdict", evidence)
                                    self.assertIn(check, {r["check_id"] for r in summary["critical_failures"]})
                            with self.subTest(check=check, evidence="absent"):
                                result = await call("run_verification", {})
                                self.assertIn(result["results"][check]["status"], ("SKIP", "WARN"))
                            with self.subTest(check=check, evidence="positive"):
                                result = await call("run_verification", metadata)
                                self.assertEqual("PASS", result["results"][check]["status"])


if __name__ == "__main__":
    unittest.main()
