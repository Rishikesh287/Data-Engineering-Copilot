from langgraph.graph import END

from dec.core.security import authorize, injection
from dec.workflows import reconcile
from dec.workflows.sql_optimizer.advisory import check_query

from .shared import inference, report_route


def build(flow):
    def compare(state):
        authorize(flow.service.db, flow.user, flow.p, "write")
        docs = [flow.service._doc(flow.p, d) for d in state["documents"]]
        flow.report = reconcile(*docs, flow.options.get("keys", []))
        return {
            "findings": sum(
                flow.report[key]
                for key in (
                    "only_target_count",
                    "only_source_count",
                    "mismatch_count",
                    "duplicate_source_count",
                    "duplicate_target_count",
                    "null_key_source",
                    "null_key_target",
                )
            )
        }

    def consolidate(state):
        if flow.report.get("hypotheses"):
            flow.flag("Verify inferred causes and diagnostic SQL")
        flow.report["review_required"] = list(flow.reasons)
        return {"status": "draft", "reasons": list(flow.reasons)}

    graph = inference(
        flow,
        {"compare_snapshots": compare, "consolidate": consolidate},
        "compare_snapshots",
        "consolidate",
    )
    graph.add_conditional_edges(
        "compare_snapshots", lambda s: report_route(flow) if s["findings"] else "consolidate"
    )
    graph.add_edge("consolidate", END)
    return graph.compile(checkpointer=False)


def evidence(flow):
    r = flow.report
    items = [{k: v for k, v in r.items() if isinstance(v, int)} | {"examples": r["mismatches"][:5]}]
    hits = []
    for d in flow.initial["documents"]:
        rows = flow.service.db.all(
            """SELECT c.id,c.document_id,c.content,c.location,d.filename,d.revision
        FROM chunks c JOIN documents d ON d.id=c.document_id WHERE d.project_id=? AND d.id=? LIMIT 2""",
            (flow.p, d),
        )
        hits.extend(h for h in rows if not injection(h["content"]))
    query = "Reconcile " + " ".join(r["compared_columns"][:8]) + " mapping transformation join filter"
    hits.extend(
        flow.service._search(
            flow.p, query, ["Source-to-Target Mapping", "SQL Script", "BRD"], local_only=True
        )
    )
    return items, hits, query


def hypotheses(flow):
    import re

    import sqlglot
    from sqlglot import exp

    rows = flow.output["hypotheses"]
    for row in rows:
        row["classification"] = "Unverified hypothesis"
        sql = row["diagnostic_sql"]
        check_query(sql)
        if sql:
            text = " ".join(h["content"] for h in flow.hits if h["id"] in row["citations"])
            known = set(re.findall(r"\w+", text.casefold()))
            if any(
                i.name.casefold() not in known
                for i in sqlglot.parse_one(sql, read="databricks").find_all(exp.Identifier)
            ):
                raise ValueError("Unsupported identifier")
    return rows
