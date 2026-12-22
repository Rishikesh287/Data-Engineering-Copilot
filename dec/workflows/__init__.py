from .change_impact import compare
from .documentation import documentation, summarize
from .etl_test_generator import generate_tests
from .mapping_analyzer import analyze_mapping
from .reconciliation import reconcile
from .sql_optimizer import RULES as RULES
from .sql_optimizer import review_sql

KINDS = {"mapping", "tests", "compare", "sql_review", "reconcile", "documentation", "analysis"}


def run(kind, docs, options):
    if kind == "mapping":
        return analyze_mapping(docs[0])
    if kind == "tests":
        return generate_tests(docs[0])
    if kind == "compare":
        return compare(*docs)
    if kind == "sql_review":
        reviews = [
            review_sql("\n".join(p["text"] for p in doc["pages"]), doc["filename"], options)
            for doc in docs
        ]
        if len(reviews) == 1:
            return reviews[0]
        return {"summary": f"Static review of {len(reviews)} scripts", "reviews": reviews}
    if kind == "reconcile":
        return reconcile(*docs, options.get("keys", []))
    if kind == "documentation":
        return documentation(docs[0])
    if kind == "analysis":
        return summarize(docs[0])
    raise ValueError("Unknown workflow")
