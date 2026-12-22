"""Live local MCP SDK + subprocess + HTTP. No hosted provider."""

import asyncio
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path

import uvicorn

from dec.api import create_app
from dec.core.config import Settings
from dec.core.security import create_user, login
from dec.mcp_client import capability, connect
from dec.tools.registry import TOOLS


class LiveMCP(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        settings = Settings(
            database=str(Path(tmp.name) / "mcp.db"),
            mcp_enabled=True,
            api_url=self.url,
            inline_worker=False,
            llm_provider="mock",
        )
        app = create_app(settings)
        self.s = app.state.service
        self.u = create_user(self.s.db, "owner", "demo12", settings)
        other = create_user(self.s.db, "other", "demo34", settings)
        self.p = self.s.create_project(self.u, "Synthetic")
        self.other = self.s.create_project(other, "Other")
        self.d = self.s.ingest(
            self.u, self.p, "rebate.sql", b"WITH paid AS (SELECT * FROM rebates) SELECT amount FROM paid"
        )["id"]
        self.token = login(self.s.db, "owner", "demo12", 300)
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()

        def stop():
            server.should_exit = True
            thread.join(10)
            sock.close()

        self.addCleanup(stop)
        for _ in range(150):
            if server.started:
                return
            time.sleep(0.05)
        self.fail("Local API unavailable")

    def test_live_stdio(self):
        async def run():
            async with connect(self.url, self.token) as host:
                self.assertEqual(host.tools, set(TOOLS))
                self.assertEqual((await host.invoke("list_projects", {})).items[0]["id"], self.p)
                result = await host.invoke(
                    "analyze_cte_dependencies",
                    {"project_id": self.p, "document_id": self.d, "section": "paid"},
                )
                self.assertIn("rebates", result.items[0]["dependencies"])
                for args in ({"project_id": self.other}, {"project_id": "bad"}):
                    reply = await host.session.call_tool("list_documents", args)
                    self.assertTrue(reply.isError)
                result = await host.invoke(
                    "get_repository_sql", {"project_id": self.p, "path": "/rebates.sql"}
                )
                self.assertIn("SELECT", result.items[0]["sql"])
            with capability(self.s, self.u, self.p, "knowledge") as token:
                async with connect(self.url, token) as host:
                    reply = await host.session.call_tool("list_projects", {})
                    self.assertTrue(reply.isError)
                    result = await host.invoke(
                        "search_knowledge", {"project_id": self.p, "question": "rebates"}
                    )
                    self.assertEqual(result.sources[0].document_id, self.d)

        asyncio.run(run())
        self.assertFalse(self.s.db.all("SELECT * FROM tool_grants"))
        self.assertTrue(self.s.db.one("SELECT id FROM audit WHERE event='tool.read'"))

    def test_every_registered_contract(self):
        from dec.services.rebate import workbook
        from dec.tools.registry import Cases, Document, Query, Repo, Search

        mapping = self.s.ingest(self.u, self.p, "rules.xlsx", workbook(2))["id"]
        plan = self.s.ingest(self.u, self.p, "plan.txt", b"Exchange spill 220 bytes")["id"]
        self.s.ingest(
            self.u,
            self.p,
            "guide.md",
            b"Spark rebate projection guidance",
            category="Technical Specification",
        )
        self.s.ingest(self.u, self.p, "rebate.md", b"rebate approvals", category="BRD")

        async def exercise():
            async with connect(self.url, self.token) as host:
                for name, spec in TOOLS.items():
                    args = {"project_id": self.p} if spec.scope == "workspace" else {}
                    if spec.arguments == Document:
                        args["document_id"] = (
                            mapping
                            if name
                            in {
                                "retrieve_mapping_rows",
                                "retrieve_transformation_rules",
                                "generate_standard_etl_checks",
                                "analyze_mapping",
                            }
                            else plan
                            if name == "analyze_supplied_execution_plan"
                            else self.d
                        )
                    elif spec.arguments == Search:
                        args["question"] = "rebate projection amount"
                    elif spec.arguments == Query:
                        args["sql"] = "SELECT amount FROM rebates"
                    elif spec.arguments == Cases:
                        args["cases"] = ["tier check", "tier check"]
                    elif spec.arguments == Repo:
                        args["path"] = "/rebates.sql" if name == "get_repository_sql" else "/"
                    result = await host.invoke(name, args)
                    if name != "list_reports":
                        self.assertTrue(result.items or result.sources, name)
                    if name == "deduplicate_test_cases":
                        self.assertEqual(len(result.items), 1)

        asyncio.run(exercise())

    def test_live_agents_mock_model(self):
        import json

        from dec.core.security import create_user
        from dec.integrations.gateway import Gateway
        from dec.orchestration.runtime import history
        from dec.services.rebate import workbook

        mapping = self.s.ingest(self.u, self.p, "map.xlsx", workbook(2))["id"]
        ids = [
            self.s.ingest(self.u, self.p, name, b"id,amount\n1," + amount)["id"]
            for name, amount in [("a.csv", b"10"), ("b.csv", b"12")]
        ]
        self.s.ingest(self.u, self.p, "terms.md", b"rebate eligibility 100 units")
        self.s.ingest(self.u, self.p, "terms.md", b"rebate eligibility 150 units")

        def model(turns):
            data = json.loads(turns[1]["content"])
            if "observations" in data:
                if data["observations"]:
                    return '{"tool":"finish"}'
                return json.dumps({"tool": tool, "arguments": arguments})
            evidence = data["evidence"]
            if kind == "knowledge":
                return json.dumps(
                    {
                        "answer": "Compare the two eligibility thresholds",
                        "citations": [h["id"] for h in evidence],
                    }
                )
            cite = [evidence[0]["id"]]
            if kind == "sql_review":
                return json.dumps(
                    {
                        "recommendations": [
                            {
                                "finding": 0,
                                "remediation": "Check projection",
                                "explanation": "Narrow output",
                                "suggested_sql": "SELECT amount FROM rebates",
                                "assumptions": [],
                                "semantic_risks": ["Check columns"],
                                "runtime_validation": ["Check plan"],
                                "citations": cite,
                            }
                        ]
                    }
                )
            if kind == "tests":
                rule = data["deterministic_findings"]["findings"][0]
                return json.dumps(
                    {
                        "scenarios": [
                            {
                                "rule_index": 0,
                                "category": "boundary",
                                "scenario": "Zero tier",
                                "expected_result": "Confirm rule",
                                "assumptions": [],
                                "missing_information": ["tier"],
                                "citations": [rule["source_id"]],
                            }
                        ]
                    }
                )
            return json.dumps(
                {
                    "hypotheses": [
                        {
                            "cause": "Mapping difference",
                            "uncertainty": "Unverified",
                            "confidence": "low",
                            "next_steps": ["Check join"],
                            "citations": cite,
                        }
                    ]
                }
            )

        self.s.gateway = Gateway(self.s.settings, model)
        for kind, docs, tool, arguments, key in [
            (
                "sql_review",
                [self.d],
                "analyze_cte_dependencies",
                {"document_id": self.d},
                "ai_recommendations",
            ),
            ("tests", [mapping], "retrieve_mapping_rows", {"document_id": mapping}, "ai_scenarios"),
            ("reconcile", ids, "retrieve_transformation_rules", {"document_id": mapping}, "hypotheses"),
        ]:
            job = self.s.submit(self.u, self.p, kind, docs, {"keys": ["id"], "mode": "agent"})
            self.s.work_once()
            report = self.s.report(self.u, self.p, job)
            self.assertEqual(report["status"], "pending")
            r = report["result"]
            self.assertIn(key, r, r.get("ai_status"))
            trace = history(self.s.db, self.p, job)
            self.assertEqual(trace["calls"], 3)
            self.assertIn(tool, [e["tool"] for e in trace["investigation"]])
            if kind == "reconcile":
                self.assertEqual(r["mismatches"][0]["target_minus_source"]["amount"], "2")
                self.assertEqual(r[key][0]["classification"], "Unverified hypothesis")
        reviewer = create_user(self.s.db, "reviewer", "demo34", self.s.settings)
        self.s.grant(self.u, self.p, "reviewer", "reviewer")
        self.s.review(reviewer, self.p, job, "changes_requested", "Confirm join")
        self.assertEqual(self.s.report(self.u, self.p, job)["status"], "changes_requested")
        kind, tool, arguments = (
            "knowledge",
            "search_knowledge",
            {"question": "eligibility", "revision": "1"},
        )
        answer = self.s.ask(self.u, self.p, "Compare eligibility versions", mode="agent")
        self.assertEqual({r["revision"] for r in answer["citations"]}, {"1", "2"})
