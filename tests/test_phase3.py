"""Phase 3 uses temporary workspaces and injected model responses only."""

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from pydantic import ValidationError

from dec.core.config import Settings
from dec.core.security import Forbidden, create_user
from dec.ingestion import parse
from dec.integrations.gateway import Gateway
from dec.orchestration import checkpoint, parent_graph
from dec.orchestration.router import route
from dec.orchestration.runtime import Flow, history
from dec.orchestration.state import Request
from dec.orchestration.subgraphs import etl_test_graph, knowledge_graph, sql_optimizer_graph
from dec.repositories.store import Store, uid
from dec.services.rebate import large_query, workbook
from dec.services.service import Service


class PhaseThree(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.settings = Settings(database=str(Path(tmp.name) / "app.db"), llm_provider="mock")
        self.db = Store(self.settings.database)
        self.db.initialize()
        self.s = Service(self.db, self.settings)
        self.u = create_user(self.db, "owner", "demo12", self.settings)
        self.p = self.s.create_project(self.u, "Synthetic")
        self.model = Mock(return_value="invalid")
        self.s.gateway = Gateway(self.settings, self.model)

    def sql(self, text="SELECT * FROM rebates"):
        return self.s.ingest(self.u, self.p, "rebate.sql", text.encode())["id"]

    def submit(self, d, kind="sql_review", mode="ai"):
        job = self.s.submit(self.u, self.p, kind, [d], {"mode": mode})
        self.assertTrue(self.s.work_once())
        return job, self.s.report(self.u, self.p, job)["result"]

    def snapshot(self, execution):
        job = self.db.one("SELECT * FROM jobs WHERE id=?", (execution,))
        flow = parent_graph.job_flow(self.s, job)
        with checkpoint.saver(self.s.root) as saver:
            graph = parent_graph.build(flow, saver)
            cfg = checkpoint.config(self.p, execution)
            self.assertGreater(len(list(graph.get_state_history(cfg))), 1)
            return graph.get_state(cfg)

    def test_routing_and_state(self):
        for kind, expected in (
            ("sql_review", "sql_review"),
            ("tests", "tests"),
            ("knowledge", "knowledge"),
            ("compare", "standard"),
        ):
            self.assertEqual(route({"workflow": kind}), expected)
        with self.assertRaises(ValueError):
            route({"workflow": "auto"})
        with self.assertRaises(ValidationError):
            Request(execution_id="bad", workspace=self.p, user=self.u, workflow="tests", documents=[])
        with self.assertRaises(ValueError):
            Request(
                execution_id=uid(), workspace=self.p, user=self.u, workflow="tests", documents=[]
            ).initial()

    def test_independent_graphs(self):
        for kind, module in [
            ("sql_review", sql_optimizer_graph),
            ("tests", etl_test_graph),
            ("knowledge", knowledge_graph),
        ]:
            d = (
                self.s.ingest(self.u, self.p, "map.xlsx", workbook(2))["id"]
                if kind == "tests"
                else self.sql()
            )
            state = Request(
                execution_id=uid(),
                user=self.u,
                workspace=self.p,
                workflow=kind,
                documents=[] if kind == "knowledge" else [d],
            ).initial()
            flow = Flow(self.s, state)
            flow.document = d
            flow.question = "nonsenseunmatched"
            out = module.build(flow).invoke(state)
            self.assertEqual(out["status"], "abstain" if kind == "knowledge" else "draft")
        self.model.assert_not_called()

    def test_retry_and_private_history(self):
        with patch.object(self.s.gateway, "invoke", return_value=("invalid", 7)):
            job, r = self.submit(self.sql("SELECT * FROM private_rebates -- password=hiddenmarker"))
        stats = history(self.db, self.p, job)
        self.assertEqual(
            (stats["calls"], stats["tokens"], stats["retries"], stats["failures"]), (2, 14, 1, 2)
        )
        self.assertEqual(r["mode"], "deterministic fallback")
        self.assertIsNone(history(self.db, "another", job))
        self.assertNotIn("private_rebates", str(stats))
        contents = (self.s.root / "checkpoints" / "graphs.sqlite").read_bytes()
        self.assertNotIn(b"hiddenmarker", contents)
        self.assertNotIn(b"private_rebates", contents)

    def test_interrupt_restart_and_review(self):
        job, r = self.submit(self.sql("SELECT * FROM rebates CROSS JOIN partners"), mode="rules")
        self.assertIn("High-risk SQL finding", r["review_required"])
        self.assertTrue(self.snapshot(job).interrupts)
        other = create_user(self.db, "review", "demo12", self.settings)
        self.s.grant(self.u, self.p, "review", "reviewer")
        self.s = Service(Store(self.settings.database), self.settings)
        self.s.grant(self.u, self.p, "review", "viewer")
        with self.assertRaises(Forbidden):
            self.s.review(other, self.p, job, "approved", "")
        self.s.grant(self.u, self.p, "review", "reviewer")
        self.s.review(other, self.p, job, "changes_requested", "Clarify join keys")
        self.assertEqual(self.snapshot(job).values["human_review"], "changes_requested")
        with self.assertRaises(ValueError):
            self.s.review(other, self.p, job, "approved", "")
        self.assertEqual(self.db.one("SELECT count(*) AS n FROM reports WHERE id=?", (job,))["n"], 1)

    def test_restart_after_failed_publish(self):
        job = self.s.submit(self.u, self.p, "sql_review", [self.sql()], {"mode": "ai"})
        with patch.object(self.s, "publish", side_effect=RuntimeError("private failure")):
            self.s.work_once()
        self.assertEqual(self.model.call_count, 2)
        self.assertEqual(self.snapshot(job).next, ("persist_report",))
        self.s = Service(self.db, self.settings)
        self.s.retry_job(self.u, self.p, job)
        with self.assertRaises(ValueError):
            self.s.retry_job(self.u, self.p, job)
        self.s.work_once()
        self.assertEqual(self.s.report(self.u, self.p, job)["status"], "pending")
        self.assertEqual(history(self.db, self.p, job)["calls"], 2)
        parent_graph.execute_job(self.s, self.db.one("SELECT * FROM jobs WHERE id=?", (job,)))
        self.assertEqual(len(self.db.all("SELECT id FROM reports")), 1)

    def test_parse_failure_and_insufficient_source(self):
        _, r = self.submit(self.sql("SELECT FROM"))
        self.assertIn("Parsing incomplete", r["ai_status"])
        _, r = self.submit(self.sql("SELECT 1"))
        self.assertIn("No findings", r["ai_status"])
        self.model.assert_not_called()

    def test_complex_mapping_and_aliases(self):
        alias = replace(self.settings, mapping_aliases={"target_column": ["Dest Field"]})
        doc = parse("map.csv", b"source_table,source_column,target_table,Dest Field\na,b,c,d", alias)[2]
        self.assertEqual(doc["mapping"][0]["target_column"], "d")
        d = self.s.ingest(self.u, self.p, "map.xlsx", workbook(2))["id"]

        def reply(turns):
            rule = json.loads(turns[1]["content"])["deterministic_findings"][0]
            item = {
                "rule_index": 0,
                "category": "boundary",
                "scenario": "Zero eligible",
                "expected_result": "Confirm tier",
                "assumptions": [],
                "missing_information": ["tier"],
                "citations": [rule["source_id"]],
            }
            return json.dumps({"scenarios": [item, item]})

        self.model.side_effect = reply
        _, r = self.submit(d, "tests")
        self.assertEqual(len(r["worksheets"]), 2)
        self.assertEqual(len(r["ai_scenarios"]), 1)
        self.assertTrue(any("lookup" in x["verify"] for x in r["clarifications"]))
        self.assertTrue(
            any("partner_id" in x["sql"] and "month_id" in x["sql"] for x in r["test_cases"])
        )

    def test_large_sql_graph(self):
        sql = large_query()
        self.assertGreater(len(sql.splitlines()), 1500)
        _, r = self.submit(self.sql(sql), mode="rules")
        self.assertEqual(r["warnings"], ["No mapping schema provided. Verify column types and joins."])
        self.assertEqual(len(r["sections"]), 264)
        self.assertTrue({"projection", "distinct"} <= set(r["counts"]))
        self.assertIn("net", next(x for x in r["sections"] if x["name"] == "by_id")["dependencies"])
        self.assertEqual(r["findings"][0]["line"], 2)

    def test_unknown_identifier_and_recovery(self):
        def reply(turns):
            hits = json.loads(turns[1]["content"])["evidence"]
            return json.dumps(
                {
                    "recommendations": [
                        {
                            "finding": 0,
                            "remediation": "Limit projection",
                            "explanation": "Check schema",
                            "suggested_sql": "SELECT invented FROM rebates",
                            "assumptions": [],
                            "semantic_risks": ["Missing column"],
                            "runtime_validation": ["Compare plan"],
                            "citations": [hits[0]["id"]],
                        }
                    ]
                }
            )

        self.model.side_effect = reply
        job, r = self.submit(self.sql())
        self.assertEqual(r["mode"], "deterministic fallback")
        self.assertNotIn("ai_recommendations", r)
        self.assertEqual(history(self.db, self.p, job)["failures"], 2)

    def test_workspace_recovery_boundary(self):
        job = self.s.submit(self.u, self.p, "sql_review", [self.sql()])
        with patch.object(self.s, "publish", side_effect=RuntimeError()):
            self.s.work_once()
        other = self.s.create_project(self.u, "other")
        with self.assertRaises(ValueError):
            self.s.retry_job(self.u, other, job)
        self.s.retry_job(self.u, self.p, job)
        with self.db.connect() as c:
            c.execute(
                "UPDATE members SET role='viewer' WHERE project_id=? AND user_id=?", (self.p, self.u)
            )
        self.s.work_once()
        self.assertIsNone(self.db.one("SELECT id FROM reports WHERE id=?", (job,)))
        self.assertEqual(self.db.one("SELECT state FROM jobs WHERE id=?", (job,))["state"], "failed")

    def test_rag_abstention_and_no_prompt_checkpoint(self):
        answer = self.s.ask(self.u, self.p, "hiddenquestionmarker")
        self.assertEqual(answer["mode"], "abstain")
        trace = history(self.db, self.p, answer["execution_id"])
        self.assertEqual(trace["calls"], 0)
        self.assertNotIn(
            b"hiddenquestionmarker", (self.s.root / "checkpoints" / "graphs.sqlite").read_bytes()
        )
        self.model.assert_not_called()

    def test_enterprise_policy(self):
        enterprise = Settings(
            profile="ENTERPRISE_LOCAL",
            llm_model="demo",
            llm_base_url="https://example.invalid/v1",
            embedding_model="remote",
        )
        self.assertFalse(Gateway(enterprise).enabled)
        consent = replace(enterprise, allow_remote_documents=True)
        self.assertFalse(Gateway(consent).can_embed)
        allowed = replace(consent, approved_endpoint=consent.llm_base_url)
        self.assertTrue(Gateway(allowed).enabled)
        self.assertFalse(Gateway(replace(allowed, llm_provider="groq", llm_api_key="dummy")).enabled)
        self.assertFalse(Gateway(replace(allowed, llm_base_url=allowed.llm_base_url + "/other")).enabled)
