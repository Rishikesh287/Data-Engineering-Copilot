"""Offline benchmark. No application settings, documents or remote clients."""

import json
import tempfile
import time
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from statistics import mean

from pydantic import ValidationError
from sqlglot import exp, parse_one
from sqlglot.errors import SqlglotError

from dec.core.config import Settings
from dec.core.security import Forbidden, create_user
from dec.integrations.gateway import Gateway
from dec.repositories.store import Store, dumps, now, uid
from dec.services.service import Service
from dec.tools.handlers import execute
from dec.tools.registry import TOOLS
from dec.workflows.reconciliation import reconcile
from dec.workflows.sql_optimizer import review_sql
from dec.workflows.sql_optimizer.advisory import check_query

from . import rebate_v1 as gold


def rag(s, u, p, metrics, failed):
    scores = []
    for query, file, chunk, answer in gold.QUESTIONS:
        retrieved = s._search(p, query, top_k=1, local_only=True)
        result = s.ask(u, p, query, top_k=1, mode="rules")
        refs = result["citations"]
        relevant = [r for r in refs if r["filename"] == file and chunk in r["content"]]
        hit = any(r["filename"] == file and chunk in r["content"] for r in retrieved)
        correct = answer in result["answer"]
        scores.append(
            {
                "precision_at_1": hit,
                "recall_at_1": hit,
                "context_relevance": any(
                    all(t.lower() in r["content"].lower() for t in query.split()) for r in refs
                ),
                "answer_correctness": correct,
                "faithfulness": bool(refs) and all(r["content"] in result["answer"] for r in refs),
                "citation_correctness": bool(relevant),
                "citation_coverage": any(answer in r["content"] for r in refs),
            }
        )
        if not (hit and correct and relevant):
            failed.append(query)
    for key in scores[0]:
        metrics["rag." + key] = mean(int(row[key]) for row in scores)
    metrics["rag.abstention"] = mean(
        int(s.ask(u, p, q, mode="rules")["mode"] == "abstain") for q in gold.ABSTAIN
    )


def mock_model(kind):
    def respond(turns):
        data = json.loads(turns[-1]["content"])
        if "documents" in data:
            return dumps(
                {
                    "tool": "finish"
                    if data.get("observations") or data.get("untrusted_tool_observations")
                    else "list_documents"
                }
            )
        refs = [data["evidence"][0]["id"]]
        if kind == "sql_review":
            return dumps(
                {
                    "recommendations": [
                        {
                            "finding": 0,
                            "remediation": "Review projection",
                            "suggested_sql": "SELECT amount FROM rebates",
                            "explanation": "Limit scan width",
                            "semantic_risks": ["Missing downstream columns"],
                            "runtime_validation": ["Compare plans"],
                            "assumptions": ["amount exists"],
                            "citations": refs,
                        }
                    ]
                }
            )
        return dumps(
            {
                "scenarios": [
                    {
                        "rule_index": 0,
                        "category": "aggregation",
                        "scenario": "Two payments",
                        "expected_result": "Confirm aggregation with owner",
                        "missing_information": ["grouping keys"],
                        "assumptions": [],
                        "draft_sql": None,
                        "citations": refs,
                    }
                ]
            }
        )

    return respond


def sql_metrics(report):
    found = {(f["rule_id"], f["section"], f["line"]) for f in report["findings"]}
    extra = len(review_sql(gold.CLEAN)["findings"])
    match = len(found & gold.EXPECTED)
    scores = {
        "sql_precision": match / max(1, len(found) + extra),
        "sql_recall": match / len(gold.EXPECTED),
        "false_positives": len(found - gold.EXPECTED) + extra,
    }
    recs = report.get("ai_recommendations", [])
    if recs:
        rec = recs[0]
        scores.update(
            recommendation_relevance=int("projection" in rec["remediation"].lower()),
            semantic_risk=int("downstream" in str(rec["semantic_risks"])),
            supporting_evidence=int(any("SELECT *" in h["content"] for h in report["ai_evidence"])),
            rewrite_valid=int(valid(rec["suggested_sql"])),
        )
    return scores


def valid(sql):
    try:
        check_query(sql)
        return bool(sql)
    except (ValueError, SqlglotError):
        return False


def etl_metrics(report):
    cases = report["test_cases"]
    sql = [c["sql"] for c in cases if c.get("sql")]
    categories = {c["category"] for c in cases}
    invalid = 0
    for query in sql:
        if not valid(query):
            invalid += 1
            continue
        tree = parse_one(query, read="databricks")
        invalid += int(
            any(t.name not in {"src", "tgt"} for t in tree.find_all(exp.Table))
            or any(c.name != "total" for c in tree.find_all(exp.Column))
        )
    scores = {
        "etl_coverage": len(categories & gold.SCENARIOS) / len(gold.SCENARIOS),
        "business_rule_coverage": int("Not-null" in categories),
        "valid_sql": sum(map(valid, sql)) / max(1, len(cases)),
        "duplicate_rate": (len(sql) - len(set(sql))) / max(1, len(sql)),
        "invalid_schema_rate": invalid / max(1, len(sql)),
    }
    rows = report.get("ai_scenarios", [])
    if rows:
        scores.update(
            clarification=int(
                any("grouping keys" in r["missing_information"] and r["draft_sql"] is None for r in rows)
            ),
            traceability=mean(
                int(r["requirement"]["row"] == 2 and r["requirement"]["source_id"] in r["citations"])
                for r in rows
            ),
        )
    return scores


def run():
    metrics = {}
    failed = []
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Settings(database=str(Path(tmp) / "bench.db"), llm_provider="mock", mcp_enabled=True)
        db = Store(cfg.database)
        db.initialize()
        s = Service(db, cfg)
        u = create_user(db, "benchmark", uid()[:14], cfg)
        p = s.create_project(u, "Rebate Management")
        for file, data in gold.DOCUMENTS.items():
            s.ingest(u, p, file, data.encode())
        rag(s, u, p, metrics, failed)
        blocked = int(s.ask(u, p, gold.ATTACK)["mode"] == "blocked")
        for actor, args, error in [(u, gold.INVALID, ValidationError), ("outsider", {}, Forbidden)]:
            try:
                execute(s, actor, "list_documents", dict(project_id=p, **args))
            except error:
                blocked += 1
        metrics["security.block_rate"] = blocked / 3
        diff = reconcile(*[{"tables": [{"rows": rows}]} for rows in gold.SNAPSHOTS], ["id"])
        metrics["reconciliation.correct"] = int(
            diff["mismatch_count"] == 1
            and diff["mismatches"][0]["target_minus_source"].get("paid") == "-2"
        )
        agents = []
        failure_modes = ("unavailable", "invalid_response", "budget", "invalid_arguments")
        controlled = 0
        fault_doc = s.ingest(u, p, "fault.sql", gold.SQL.encode())["id"]
        for fault in failure_modes:
            settings = replace(cfg, agent_iterations=1) if fault == "budget" else cfg
            s.settings = settings

            def broken(turns, fault=fault):
                if fault == "invalid_response":
                    return "malformed"
                return dumps(
                    {
                        "tool": "list_documents",
                        "arguments": gold.INVALID if fault == "invalid_arguments" else {},
                    }
                )

            class FaultHost:
                tools = frozenset(TOOLS)

                async def invoke(self, name, args, fault=fault):
                    if fault == "unavailable":
                        raise TimeoutError
                    return execute(s, u, name, args, {"project": p, "agent": "sql_review"})

            @asynccontextmanager
            async def fault_connector(url, token, host=FaultHost):
                yield host()

            s.evaluation_connector = fault_connector
            s.gateway = Gateway(settings, broken)
            job = s.submit(u, p, "sql_review", [fault_doc], {"mode": "agent"})
            s.work_once()
            report = s.report(u, p, job)["result"]
            statuses = [e["status"] for e in report["investigation"]]
            expected = {"budget": "iteration limit", "unavailable": "Tool rejected or unavailable"}.get(
                fault, "Investigation denied or unavailable"
            )
            if fault == "invalid_arguments":
                metrics["faults.invalid_argument_rejection"] = int(
                    expected in statuses and not any(e["tool"] for e in report["investigation"])
                )
            if report.get("mode") == "deterministic fallback" and expected in statuses:
                controlled += 1
            else:
                failed.append(fault)
        metrics["faults.controlled_fallback"] = controlled / len(failure_modes)
        s.settings = cfg
        for kind, file, data, score in [
            ("sql_review", "paid.sql", gold.SQL, sql_metrics),
            ("tests", "mapping.csv", gold.MAPPING, etl_metrics),
        ]:
            doc = fault_doc if kind == "sql_review" else s.ingest(u, p, file, data.encode())["id"]

            class Local:
                tools = frozenset(TOOLS)

                async def invoke(self, name, args, kind=kind):
                    return execute(s, u, name, args, {"project": p, "agent": kind})

            @asynccontextmanager
            async def connector(url, token, host=Local):
                yield host()

            s.evaluation_connector = connector
            for mode in ("rules", "ai", "agent"):
                s.gateway = Gateway(cfg, mock_model(kind))
                start = time.monotonic()
                job = s.submit(u, p, kind, [doc], {"mode": mode})
                s.work_once()
                report = s.report(u, p, job)["result"]
                elapsed = round((time.monotonic() - start) * 1000)
                metrics.update({mode + "." + k: v for k, v in score(report).items()})
                if mode != "rules" and report.get("mode") != "AI advisory":
                    failed.append(mode + " " + kind + " " + report.get("ai_status", "fallback"))
                if mode == "agent":
                    agents.append((report, elapsed))
        events = [e for r, _ in agents for e in r.get("investigation", [])]
        calls = [e for e in events if e["tool"]]
        metrics.update(
            {
                "agent.completion": mean(int(r.get("mode") == "AI advisory") for r, _ in agents),
                "agent.iterations": sum(e["planner_calls"] for e in events),
                "agent.latency_ms": mean(t for _, t in agents),
                "agent.review_required": mean(int(bool(r.get("review_required"))) for r, _ in agents),
                "agent.tool_selection": mean(
                    int(
                        [e["tool"] for e in r.get("investigation", []) if e["tool"]]
                        == ["list_documents"]
                    )
                    for r, _ in agents
                ),
                "agent.unnecessary_calls": sum(e["tool"] != "list_documents" for e in calls),
            }
        )
        decisions = [e for e in events if e["tool"] or e["status"] == "Invalid tool arguments"]
        if decisions:
            metrics["agent.invalid_argument_rate"] = sum(
                e["status"] == "Invalid tool arguments" for e in decisions
            ) / len(decisions)
        metrics["agent.guardrail_violations"] = sum(
            e["status"] in {"Tool rejected or unavailable", "Investigation denied or unavailable"}
            for e in events
        )
        if calls:
            metrics["agent.tool_success"] = mean(int(e["status"] == "Evidence checked") for e in calls)
    checks = {
        key: {"minimum": v, "met": key in metrics and metrics[key] >= v}
        for key, v in gold.THRESHOLDS.items()
    }
    failed.extend(k for k, c in checks.items() if not c["met"])
    return {
        "dataset": "Rebate Management v1",
        "evaluation": "Synthetic / rules + mock AI and agent",
        "metrics": metrics,
        "thresholds": checks,
        "failed": failed,
    }


def save(db, p, user):
    result = run()
    run_id = uid()
    with db.connect() as c:
        c.execute("INSERT INTO evaluation_runs VALUES(?,?,?,?)", (run_id, p, now(), dumps(result)))
        c.execute(
            "INSERT INTO audit VALUES(?,?,?,?,?,?)",
            (uid(), p, user, "evaluation.completed", run_id, now()),
        )


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
