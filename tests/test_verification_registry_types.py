"""Malformed registry fields must not certify mathematical claims."""
import asyncio
import json
import sys
import tempfile
import unittest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class RegistryTypeTests(unittest.IsolatedAsyncioTestCase):
    async def test_mcp_rejects_malformed_registry_fields(self):
        cases = (
            ("logical_validity", {"proof_steps": "not verified"}),
            ("logical_validity", {"proof_steps": ["step"], "logical_gaps": None}),
            ("special_case_testing", {"special_cases": ["n=0"], "special_cases_checked": "not checked: n=0"}),
            ("counterexample_search", {"counterexample_search_conducted": "false"}),
            ("counterexample_search", {"counterexample_search_conducted": True, "counterexamples_found": None}),
            ("known_identity_matching", {"known_identities_checked": "not checked"}),
            ("known_identity_matching", {"known_identities_checked": ["identity"], "identity_mismatches": None}),
            ("type_consistency", {"type_errors": None}),
            ("convergence_verification", {"convergence_claims": ["limit exists"], "convergence_justified": "not justified: limit exists"}),
            ("convergence_verification", {"convergence_claims": None}),
            ("notation_consistency", {"conventions_checked": True}),
            ("notation_consistency", {"notation_violations": None}),
        )
        with tempfile.TemporaryDirectory() as project:
            parameters = StdioServerParameters(command=sys.executable, args=["-m", "gmd.mcp.verification_server"], cwd=project)
            async with asyncio.timeout(15):
                async with stdio_client(parameters) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        for check, evidence in cases:
                            with self.subTest(check=check, evidence=evidence):
                                response = await session.call_tool("run_verification", {"evidence": evidence})
                                self.assertFalse(response.isError, response.content)
                                verdict = json.loads(response.content[0].text)
                                self.assertEqual("FAIL", verdict["results"][check]["status"])
                                self.assertEqual("FAIL", verdict["overall"])
                                summary = await session.call_tool("get_verdict", {"evidence": evidence})
                                self.assertFalse(summary.isError, summary.content)
                                self.assertIn(check, {
                                    r["check_id"] for r in json.loads(summary.content[0].text)["critical_failures"]
                                })
                        response = await session.call_tool("run_verification", {"evidence": {
                            "proof_steps": ["step"], "logical_gaps": [],
                            "special_cases": ["n=0"], "special_cases_checked": ["n=0"],
                            "counterexample_search_conducted": True, "counterexamples_found": [],
                            "known_identities_checked": ["identity"], "identity_mismatches": [],
                            "type_errors": [], "convergence_claims": ["limit exists"],
                            "convergence_justified": ["limit exists"], "conventions_checked": 1,
                            "notation_violations": [],
                        }})
                        self.assertFalse(response.isError, response.content)
                        self.assertEqual("PASS", json.loads(response.content[0].text)["overall"])


if __name__ == "__main__":
    unittest.main()
