"""Request-scoped counters only. No message or completion bodies."""

import time
from contextvars import ContextVar

from dec.guardrails.policies import Decision
from dec.repositories.store import dumps, loads

usage = ContextVar("usage", default=None)


def measure(data):
    target = usage.get()
    if target is None:
        return
    for field, alias in (
        ("input_tokens", "prompt_tokens"),
        ("output_tokens", "completion_tokens"),
        ("total_tokens", "total_tokens"),
    ):
        n = data.get(field, data.get(alias))
        if type(n) is int and 0 <= n <= 10**9:
            target[field] = target.get(field, 0) + n


def trace(c, flow, node, key, out, failed, counts, duration):
    if (
        node
        not in {
            "hybrid_search",
            "validate_question",
            "assess_evidence",
            "retrieve_guidance",
            "investigate",
            "build_prompt",
            "invoke_model",
            "validate_response",
            "validate_sql",
            "fallback",
            "respond",
            "persist_report",
            "validate_output",
            "retry",
            "execution_metadata",
        }
        and not failed
    ):
        return
    outcome = (
        "block"
        if failed or out.get("status") == "blocked"
        else "fallback"
        if node == "fallback"
        else "abstain"
        if out.get("status") == "abstain"
        else "deny"
        if getattr(flow, "failure", "")
        else "allow"
    )
    event = vars(Decision(node, outcome)) | dict(workflow=flow.kind, ms=duration, **counts)
    if node == "investigate":
        event["tool_calls"] = sum(bool(e["tool"]) for e in getattr(flow, "agent_log", []))
    if node in {"invoke_model", "investigate"}:
        settings = flow.service.gateway.s
        event.update(provider=settings.llm_provider, model=settings.llm_model)
        if settings.price_per_million is not None and "total_tokens" in counts:
            event["estimated_cost"] = settings.price_per_million * counts["total_tokens"] / 1e6
    c.execute(
        "INSERT INTO policy_events VALUES(?,?,?,?,?)",
        (key, flow.p, flow.id, time.time_ns(), dumps(event)),
    )


def dashboard(db, p):
    return {
        "runs": [
            dict(id=r["id"], created=r["created"], **loads(r["report"]))
            for r in db.all(
                "SELECT * FROM evaluation_runs WHERE project=? ORDER BY created DESC LIMIT 20", (p,)
            )
        ],
        "events": [
            dict(execution=r["execution"], **loads(r["summary"]))
            for r in db.all(
                "SELECT execution,summary FROM policy_events WHERE project=? ORDER BY created DESC LIMIT 100",
                (p,),
            )
        ],
    }
