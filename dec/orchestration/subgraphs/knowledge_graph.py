from langgraph.graph import END

from dec.core.security import authorize, injection, redact
from dec.guardrails.policies import verified

from .shared import inference


def build(flow):
    mode = getattr(flow, "chat_mode", "ai")
    flow.execution = None

    def validate(state):
        authorize(flow.service.db, flow.user, flow.p)
        flow.query = redact(flow.question.strip())
        if not 2 <= len(flow.query) <= 2000:
            raise ValueError("Question must be 2 to 2000 characters")
        return {"status": "blocked" if injection(flow.query) else "searching"}

    def retrieve(state):
        flow.hits = flow.service._search(flow.p, flow.query, local_only=mode != "ai", **flow.options)
        return {"evidence": [h["id"] for h in flow.hits]}

    def assess(state):
        flow.hits = [h for h in verified(flow) if h["score"] > 0 and h["content"].strip()]
        return {"status": "supported" if flow.hits else "abstain"}

    def respond(state):
        flow.result = flow.service.render_answer(
            flow.user, flow.p, flow.query, flow.hits, flow.output, flow.execution
        )
        flow.result["execution_id"] = flow.id
        if mode == "agent":
            flow.result["investigation"] = flow.agent_log
            if flow.failure or not flow.hits:
                flow.result.setdefault("missing_information", []).append(
                    "Please clarify the required document, revision or business rule."
                )
        return {"status": flow.result["mode"]}

    graph = inference(
        flow,
        {
            "validate_question": validate,
            "hybrid_search": retrieve,
            "assess_evidence": assess,
            "respond": respond,
        },
        "validate_question",
        "respond",
    )
    graph.add_conditional_edges(
        "validate_question", lambda s: "respond" if s["status"] == "blocked" else "hybrid_search"
    )
    graph.add_edge("hybrid_search", "assess_evidence")
    graph.add_conditional_edges(
        "assess_evidence",
        lambda s: (
            "investigate"
            if mode == "agent"
            else ("build_prompt" if mode == "ai" and s["status"] == "supported" else "respond")
        ),
    )
    graph.add_edge("respond", END)
    return graph.compile(checkpointer=False)
