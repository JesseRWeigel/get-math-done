"""Malformed case evidence must not certify a mathematical proof."""
import asyncio
import json
import sys
import tempfile
import unittest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class CaseEvidenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_case_evidence_requires_correct_types(self):
        malformed = (
            ("base_case_verification", {"uses_induction": "false", "base_cases": ["n=0"], "base_cases_verified": ["n=0"]}),
            ("base_case_verification", {"uses_induction": True, "base_cases": "a", "base_cases_verified": ["a"]}),
            ("base_case_verification", {"uses_induction": True, "base_cases": ["n=0"], "base_cases_verified": "verified n=0? no"}),
            ("base_case_verification", {"uses_induction": True, "base_cases": ["n=0"], "base_cases_verified": {"n=0": False}}),
            ("base_case_verification", {"uses_induction": True, "base_cases": ["n=0"], "base_cases_verified": None}),
            ("completeness", {"total_cases": -1}),
            ("completeness", {"total_cases": True}),
            ("completeness", {"total_cases": "2"}),
            ("completeness", {"total_cases": 1.5}),
            ("completeness", {"total_cases": 2, "missing_cases": None}),
        )
        with tempfile.TemporaryDirectory() as project:
            parameters = StdioServerParameters(command=sys.executable,
                args=["-m", "gmd.mcp.verification_server"], cwd=project)
            async with asyncio.timeout(15):
                async with stdio_client(parameters) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()

                        async def call(tool, evidence):
                            result = await session.call_tool(tool, {"evidence": evidence})
                            self.assertFalse(result.isError, result.content)
                            return json.loads(result.content[0].text)

                        for check, evidence in malformed:
                            with self.subTest(check=check, evidence=evidence):
                                result = await call("run_verification", evidence)
                                self.assertEqual("FAIL", result["results"][check]["status"])
                                self.assertEqual("FAIL", result["overall"])
                                summary = await call("get_verdict", evidence)
                                self.assertIn(check, {r["check_id"] for r in summary["critical_failures"]})

                        for check, evidence, status in (
                            ("base_case_verification", {}, "SKIP"),
                            ("base_case_verification", {"uses_induction": True, "base_cases": ["n=0"], "base_cases_verified": ["n=0"]}, "PASS"),
                            ("base_case_verification", {"uses_induction": True, "base_cases": ["n=0"], "base_cases_verified": []}, "FAIL"),
                            ("completeness", {}, "SKIP"),
                            ("completeness", {"total_cases": 2, "missing_cases": []}, "PASS"),
                            ("completeness", {"total_cases": 2, "missing_cases": ["n=0"]}, "FAIL"),
                        ):
                            with self.subTest(check=check, evidence=evidence):
                                result = await call("run_verification", evidence)
                                self.assertEqual(status, result["results"][check]["status"])


if __name__ == "__main__":
    unittest.main()
