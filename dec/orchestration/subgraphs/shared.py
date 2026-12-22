"""Common, bounded inference edges for reports and chat."""

import itertools
from time import monotonic

from langgraph.graph import END

from dec.agents.investigation import Limit, record, run_agent
from dec.core.security import authorize
from dec.guardrails.policies import verified
from dec.knowledge.prompts import PROMPTS
from dec.models.ai import Execution
from dec.workflows.etl_test_generator.advisory import scenarios
from dec.workflows.sql_optimizer.advisory import recommendations, validate_identifiers


def load(flow):
    authorize(flow.service.db, flow.user, flow.p, "write")
    flow.doc = flow.service._doc(flow.p, flow.document)


def inference(flow, steps, entry, finish):
    gateway = flow.service.gateway
    chat = flow.kind == "knowledge"
    agent = (getattr(flow, "chat_mode", "ai") if chat else flow.options.get("mode")) == "agent"
    flow.agent_log = []
    flow.observations = []
    task = "ask" if chat else flow.kind
    flow.attempts = 0
    flow.tokens = None
    flow.output = None
    flow.failure = ""
    flow.start = monotonic()

    def retrieve(state):
        if task == "reconcile":
            from .reconciliation_graph import evidence

            flow.items, flow.hits, flow.query = evidence(flow)
            return {"evidence": [h["id"] for h in flow.hits]}
        try:
            flow.items, flow.hits, flow.query = flow.service.evidence_for(
                flow.p, task, flow.document, flow.report, local_only=agent
            )
        except (ValueError, TypeError, KeyError, IndexError):
            flow.failure = "Unable to construct safe evidence"
            flow.hits = []
        return {"evidence": [h["id"] for h in flow.hits]}

    def prompt(state):
        flow.start = monotonic()
        if not gateway.enabled:
            flow.failure = "disabled"
            return {}
        try:
            flow.hits = verified(flow)
            data = flow.items or None
            if flow.observations:
                data = {"findings": data, "untrusted_tool_observations": flow.observations}
            flow.turns = gateway.prepare(task, flow.query, flow.hits, data)
        except (ValueError, TypeError, KeyError):
            flow.turns = None
        if not flow.turns:
            flow.failure = "insufficient or unsafe evidence"

    def invoke(state):
        authorize(flow.service.db, flow.user, flow.p, "read" if chat else "write")
        flow.attempts += 1
        flow.raw = None
        flow.failure = ""
        try:
            flow.raw, tokens = (
                flow.budget.call(flow, flow.turns) if agent else gateway.invoke(flow.turns)
            )
            if type(tokens) is int and tokens >= 0:
                flow.tokens = (flow.tokens or 0) + tokens
                flow.last_tokens = tokens
        except Limit as exc:
            flow.attempts -= 1
            flow.failure = str(exc)
            flow.budget.stop = flow.failure
            record(flow, flow.failure)
        except Exception:  # noqa: BLE001 - provider-specific failures cannot enter graph state
            flow.failure = "provider failure"
        return {"llm_response": "received" if flow.raw is not None else "unavailable"}

    def validate(state):
        try:
            flow.output = gateway.validate(task, flow.raw, flow.hits)
        except (ValueError, TypeError, AttributeError, KeyError):
            flow.failures += 1
            flow.output = None
            flow.failure = "invalid structured response"
        return {
            "validation": state.get("validation", []) + [flow.failure or "schema and citations verified"]
        }

    def bind(state):
        try:
            if task == "sql_review":
                value = recommendations(flow.output, flow.items)
                for rec in value:
                    if not any(
                        h["document_id"] == flow.document and h["id"] in rec["citations"]
                        for h in flow.hits
                    ):
                        raise ValueError("Missing original SQL citation")
                    validate_identifiers(
                        rec["suggested_sql"], flow.parsed, flow.options.get("schema", [])
                    )
            elif task == "reconcile":
                from .reconciliation_graph import hypotheses

                value = hypotheses(flow)
            elif task == "tests":
                value = scenarios(flow.output, flow.items, flow.hits, flow.rows)
            else:
                value = [flow.output] if flow.output["citations"] else []
            if not value:
                flow.failure = "Insufficient evidence"
                return {}
            cited = {i for row in value for i in row["citations"]}
            flow.report.update(
                mode="AI advisory", ai_evidence=[h for h in flow.hits if h["id"] in cited]
            )
            flow.report[
                {
                    "tests": "ai_scenarios",
                    "sql_review": "ai_recommendations",
                    "mapping": "ai_analysis",
                    "reconcile": "hypotheses",
                }[task]
            ] = value
        except Exception:  # noqa: BLE001 - reject unsupported SQL and invalid references
            flow.failures += 1
            flow.failure = "invalid SQL or source reference"
        return {"validation": state.get("validation", []) + [flow.failure or "references checked"]}

    def retry(state):
        flow.retry_count += 1
        return {"retries": state.get("retries", 0) + 1}

    def fallback(state):
        flow.output = None
        flow.failure = flow.failure or getattr(flow, "report", {}).get(
            "ai_status", "Insufficient evidence"
        )
        return {"error": flow.failure, "llm_response": "fallback"}

    def complete(state):
        flow.execution = Execution(
            provider=gateway.s.llm_provider,
            model=gateway.s.llm_model,
            prompt=PROMPTS[task][0],
            attempts=flow.attempts,
            tokens=flow.tokens,
            latency_ms=int((monotonic() - flow.start) * 1000),
            status=flow.failure or "ok",
        ).model_dump()
        if agent:
            if flow.failure:
                flow.flag("Clarify missing evidence or investigation limits")
            record(flow, flow.failure or "Validated response")
        if not chat:
            if agent:
                flow.report["investigation"] = flow.agent_log
                if flow.kind == "tests" and flow.report.get("review_required"):
                    flow.flag("Confirm business assumptions")
            flow.report.update(ai_status=flow.execution["status"], ai_execution=flow.execution)
            flow.report.setdefault("mode", "deterministic fallback")

    def recover(state):
        if agent and flow.budget.stop:
            return "fallback"
        return "retry" if flow.attempts <= gateway.s.llm_retries else "fallback"

    nodes = {
        "build_prompt": prompt,
        "invoke_model": invoke,
        "validate_response": validate,
        "retry": retry,
        "fallback": fallback,
        "execution_metadata": complete,
    }
    if not chat:
        nodes.update(retrieve_guidance=retrieve, validate_sql=bind)
    if agent:
        nodes["investigate"] = lambda state: run_agent(flow, state)
    graph = flow.graph({**steps, **nodes})
    if agent:
        graph.add_conditional_edges(
            "investigate", lambda s: "fallback" if flow.failure else "build_prompt"
        )
    if not chat:
        graph.add_conditional_edges(
            "retrieve_guidance",
            lambda s: "investigate" if agent else ("build_prompt" if flow.hits else "fallback"),
        )
        graph.add_conditional_edges(
            "validate_sql",
            lambda s: recover(s) if flow.failure.startswith("invalid") else "execution_metadata",
        )
    graph.add_conditional_edges("build_prompt", lambda s: "fallback" if flow.failure else "invoke_model")
    graph.add_conditional_edges(
        "invoke_model", lambda s: recover(s) if flow.failure else "validate_response"
    )
    graph.add_conditional_edges(
        "validate_response",
        lambda s: recover(s) if flow.failure else ("execution_metadata" if chat else "validate_sql"),
    )
    graph.add_edge("retry", "invoke_model")
    graph.add_edge("fallback", "execution_metadata")
    graph.add_edge("execution_metadata", finish)
    graph.set_entry_point(entry)
    return graph


def chain(graph, *names):
    for source, dest in itertools.pairwise(names):
        graph.add_edge(source, dest)


def report_route(flow):
    return "retrieve_guidance" if flow.options.get("mode") in {"ai", "agent"} else "consolidate"


def mapping_graph(flow):
    def analyze(state):
        from dec.workflows import analyze_mapping

        load(flow)
        flow.report = analyze_mapping(flow.doc)

    graph = inference(
        flow,
        {"analyze_mapping": analyze, "consolidate": lambda s: {"status": "draft"}},
        "analyze_mapping",
        "consolidate",
    )
    graph.add_conditional_edges("analyze_mapping", lambda s: report_route(flow))
    graph.add_edge("consolidate", END)
    return graph.compile(checkpointer=False)
