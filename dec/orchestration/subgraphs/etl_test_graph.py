"""Generate deterministic checks before interpreting ambiguous transformations."""

import re

from langgraph.graph import END

from dec.workflows import analyze_mapping, generate_tests
from dec.workflows.mapping_analyzer import mapping

from .shared import chain, inference, load, report_route

PATTERNS = {
    "conditional": r"\b(if|case|when)\b",
    "lookup": r"look\s*up",
    "join": r"\bjoin\b",
    "aggregation": r"sum|count|average|aggregate|group by",
    "null handling": r"null|coalesce",
    "derived": r"derive|calculate|[+*/-]",
    "reconciliation": r"reconcile|compare|balance",
}


def build(flow):
    def extract(state):
        flow.rows = mapping(flow.doc)
        flow.sheets = sorted({r["sheet"] for r in flow.rows})

    def analyze(state):
        result = analyze_mapping(flow.doc)
        flow.schema = {
            k: result[k]
            for k in ("primary_keys", "business_keys", "source_tables", "target_tables", "issues")
        }
        if any(not r.get("data_type") or not r.get("source_type") for r in flow.rows):
            flow.flag("Missing source or target data types")

    def deterministic(state):
        flow.report = generate_tests(flow.doc)
        flow.report.update(worksheets=flow.sheets, schema_review=flow.schema)
        return {"findings": len(flow.report["test_cases"])}

    def classify(state):
        rules = flow.report["rules_for_review"]
        for rule in rules:
            rule["categories"] = [
                k for k, v in PATTERNS.items() if re.search(v, rule["rule"], re.IGNORECASE)
            ] or ["unspecified"]
        if rules:
            flow.flag("Confirm ambiguous or unsupported mapping rules")
        flow.report["clarifications"] = [
            {"sheet": r["sheet"], "row": r["row"], "verify": r["categories"]} for r in rules
        ]

    def deduplicate(state):
        for field in ("test_cases", "ai_scenarios"):
            if field not in flow.report:
                continue
            unique = {}
            for item in flow.report[field]:
                ref = item.get("requirement", {})
                key = (
                    ref.get("sheet"),
                    ref.get("row"),
                    item.get("target"),
                    " ".join(item.get("scenario", item.get("sql", "")).casefold().split()),
                    item.get("expected_result", item.get("expected")),
                )
                unique.setdefault(key, item)
            flow.report[field] = list(unique.values())

    def draft(state):
        flow.report["review_required"] = list(flow.reasons)
        flow.report["summary"] = (
            f"Generated {len(flow.report['test_cases'])} draft Databricks/Spark SQL checks."
        )
        return {"status": "draft", "reasons": list(flow.reasons)}

    graph = inference(
        flow,
        {
            "load_mapping": lambda s: load(flow),
            "extract_worksheets": extract,
            "analyze_schema": analyze,
            "generate_checks": deterministic,
            "classify_rules": classify,
            "consolidate": deduplicate,
            "draft_test_report": draft,
        },
        "load_mapping",
        "consolidate",
    )
    chain(
        graph,
        "load_mapping",
        "extract_worksheets",
        "analyze_schema",
        "generate_checks",
        "classify_rules",
    )
    graph.add_conditional_edges("classify_rules", lambda s: report_route(flow))
    chain(graph, "consolidate", "draft_test_report", END)
    return graph.compile(checkpointer=False)
