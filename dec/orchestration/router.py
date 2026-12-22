from dec.workflows import KINDS


def route(state):
    kind = state["workflow"]
    if kind in {"knowledge", "sql_review", "tests", "reconcile"}:
        return kind
    if kind in KINDS:
        return "standard"
    raise ValueError("Unknown workflow")
