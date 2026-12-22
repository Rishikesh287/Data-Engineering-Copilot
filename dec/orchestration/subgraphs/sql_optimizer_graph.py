from langgraph.graph import END

from dec.workflows.sql_optimizer import extract_sections, parse_statements, review_sql

from .shared import chain, inference, load, report_route


def build(flow):
    def parse(state):
        flow.sql = "\n".join(page["text"] for page in flow.doc["pages"])
        flow.parsed = parse_statements(flow.sql)
        if not flow.parsed[2] or any(stmt[5] is None for stmt in flow.parsed[2]):
            flow.failures += 1
            return {"error": "partial parse"}
        return {"error": ""}

    def sections(state):
        flow.sections = extract_sections(flow.parsed)

    def rules(state):
        flow.report = review_sql(
            flow.sql, flow.doc["filename"], flow.options, parsed=flow.parsed, extracted=flow.sections
        )
        if any(f["severity"] == "high" for f in flow.report["findings"]):
            flow.flag("High-risk SQL finding")
        return {"findings": len(flow.report["findings"])}

    def parse_warning(state):
        flow.flag("SQL parsing needs clarification")
        flow.failure = "Parsing incomplete - static analysis only"

    def metadata(state):
        flow.flag("Schema missing - verify identifiers against source")
        flow.report["warnings"].append("No mapping schema provided. Verify column types and joins.")

    def consolidate(state):
        counts = {}
        for f in flow.report["findings"]:
            counts[f["section"]] = counts.get(f["section"], 0) + 1
        flow.report["section_counts"] = counts
        if any(
            r["severity"] == "high" or r["semantic_risks"]
            for r in flow.report.get("ai_recommendations", [])
        ):
            flow.flag("Review SQL semantic risks")

    def draft(state):
        flow.report["review_required"] = list(flow.reasons)
        return {"status": "draft", "reasons": list(flow.reasons)}

    graph = inference(
        flow,
        {
            "load_sql": lambda s: load(flow),
            "parse_sql": parse,
            "extract_ctes": sections,
            "static_rules": rules,
            "parse_warning": parse_warning,
            "missing_schema": metadata,
            "consolidate": consolidate,
            "draft_sql_report": draft,
        },
        "load_sql",
        "consolidate",
    )
    chain(graph, "load_sql", "parse_sql", "extract_ctes", "static_rules")
    graph.add_conditional_edges(
        "static_rules",
        lambda s: (
            "parse_warning"
            if s.get("error") or flow.report["warnings"]
            else ("missing_schema" if not flow.options.get("schema") else report_route(flow))
        ),
    )
    graph.add_conditional_edges(
        "parse_warning",
        lambda s: "fallback" if flow.options.get("mode") in {"ai", "agent"} else "consolidate",
    )
    graph.add_conditional_edges("missing_schema", lambda s: report_route(flow))
    chain(graph, "consolidate", "draft_sql_report", END)
    return graph.compile(checkpointer=False)
