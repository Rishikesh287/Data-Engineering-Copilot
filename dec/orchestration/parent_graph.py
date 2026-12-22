"""Route explicitly. Checkpoint only reference state at durable boundaries."""

from langgraph.graph import END
from langgraph.types import Command, interrupt

from dec.core.security import authorize
from dec.repositories.store import dumps, loads, uid
from dec.workflows import run

from . import checkpoint
from .router import route
from .runtime import Flow
from .state import Request
from .subgraphs import etl_test_graph, knowledge_graph, reconciliation_graph, sql_optimizer_graph
from .subgraphs.shared import mapping_graph

BUILDERS = {
    "sql_review": sql_optimizer_graph.build,
    "tests": etl_test_graph.build,
    "mapping": mapping_graph,
    "reconcile": reconciliation_graph.build,
}


def dispatch(flow, state):
    service = flow.service
    payload, key, cached = service.plan(flow.job)
    flow.options = payload["options"]
    ids = payload["ids"]
    update = {}
    if cached is not None:
        result = cached
    elif flow.kind in BUILDERS:
        reports = []
        for d in ids[:1] if flow.kind == "reconcile" else ids:
            flow.document = d
            flow.hits = []
            flow.items = []
            flow.reasons = []
            child = BUILDERS[flow.kind](flow)
            output = child.invoke(
                {**state, "error": "", "validation": [], "retries": 0, "findings": 0, "evidence": []}
            )
            reports.append(flow.report)
            for field in ("validation", "evidence"):
                update.setdefault(field, []).extend(output.get(field, []))
            for field in ("findings", "retries"):
                update[field] = update.get(field, 0) + output.get(field, 0)
            update["llm_response"] = output.get("llm_response", "none")
            if output.get("error"):
                update["error"] = output["error"]
        result = (
            reports[0]
            if len(reports) == 1
            else {"summary": f"Static review of {len(reports)} scripts", "reviews": reports}
        )
    else:
        result = run(flow.kind, [service._doc(flow.p, d) for d in ids], flow.options)
    reasons = list(
        dict.fromkeys(
            reason for r in result.get("reviews", [result]) for reason in r.get("review_required", [])
        )
    )
    result.update(
        source_ids=ids,
        mapping_id=flow.options.get("mapping_id"),
        reused_cache=cached is not None,
        review_required=reasons,
        _cache_key=key,
    )
    with service.db.connect() as c:
        if not c.execute(
            "SELECT id FROM jobs WHERE id=? AND claim=? AND state='running'",
            (flow.id, flow.job["claim"]),
        ).fetchone():
            raise ValueError("Expired claim")
        c.execute(
            "INSERT INTO graph_drafts VALUES(?,?,?) ON CONFLICT(execution) DO UPDATE SET payload=excluded.payload",
            (flow.id, flow.p, dumps(result)),
        )
    return dict(update, reasons=reasons, status="draft")


def build(flow, saver=None):
    service = flow.service

    def validate(state):
        authorize(service.db, flow.user, flow.p, "read" if flow.kind == "knowledge" else "write")
        versions = {}
        for d in state["documents"]:
            doc = service._doc(flow.p, d)
            if (flow.kind == "sql_review" and doc["kind"] != "sql") or (
                flow.kind == "tests" and not doc.get("mapping")
            ):
                raise ValueError("Invalid document type")
            versions[d] = uid_version(service, flow.p, d)
        return {"versions": versions, "status": "authorized"}

    def specialized(state):
        if flow.kind == "knowledge":
            return knowledge_graph.build(flow).invoke(state)
        return dispatch(flow, state)

    def final(state):
        if flow.kind == "knowledge":
            if not flow.result or not {row["id"] for row in flow.result["citations"]} <= set(
                state["evidence"]
            ):
                raise ValueError("Invalid citations")
        else:
            result = draft(flow)
            if not result.get("summary") or result["source_ids"] != state["documents"]:
                raise ValueError("Invalid report")
        return {"validation": state["validation"] + ["final output verified"]}

    def persist(state):
        authorize(service.db, flow.user, flow.p, "write")
        if not service.db.one("SELECT id FROM reports WHERE project_id=? AND id=?", (flow.p, flow.id)):
            service.publish(flow.job, draft(flow))
        return {"status": "awaiting review", "report_id": flow.id, "human_review": "pending"}

    def review(state):
        decision = interrupt({"report_id": flow.id, "reasons": state["reasons"]})
        reviewer, status, note = flow.decision
        if decision != status:
            raise ValueError("Invalid decision")
        service._apply_review(reviewer, flow.p, flow.id, status, note)
        return {"human_review": status, "status": "finished"}

    graph = flow.graph(
        {
            "authorize_request": validate,
            "sql_review": specialized,
            "tests": specialized,
            "knowledge": specialized,
            "standard": specialized,
            "reconcile": specialized,
            "validate_output": final,
            "persist_report": persist,
            "human_review_gate": review,
        }
    )
    graph.set_entry_point("authorize_request")
    graph.add_conditional_edges(
        "authorize_request", route, ["sql_review", "tests", "knowledge", "reconcile", "standard"]
    )
    for name in ("sql_review", "tests", "knowledge", "reconcile", "standard"):
        graph.add_edge(name, "validate_output")
    graph.add_conditional_edges(
        "validate_output", lambda s: END if s["workflow"] == "knowledge" else "persist_report"
    )
    graph.add_edge("persist_report", "human_review_gate")
    graph.add_edge("human_review_gate", END)
    return graph.compile(checkpointer=saver)


def uid_version(service, p, d):
    # Version labels are user-provided. Keep only the immutable document ID and digest.
    return service.db.one("SELECT digest FROM documents WHERE project_id=? AND id=?", (p, d))["digest"]


def draft(flow):
    row = flow.service.db.one(
        "SELECT payload FROM graph_drafts WHERE project=? AND execution=?", (flow.p, flow.id)
    )
    if not row:
        raise ValueError("Draft unavailable")
    return loads(row["payload"])


def job_flow(service, job):
    state = Request(
        execution_id=job["id"],
        workspace=job["project_id"],
        user=job["author"],
        workflow=job["kind"],
        documents=loads(job["payload"])["ids"],
    ).initial()
    flow = Flow(service, state)
    flow.job = job
    return flow


def execute_job(service, job):
    flow = job_flow(service, job)
    authorize(service.db, flow.user, flow.p, "write")
    cfg = checkpoint.config(flow.p, flow.id)
    with checkpoint.saver(service.root) as store:
        graph = build(flow, store)
        snapshot = graph.get_state(cfg)
        if snapshot.values:
            if (
                snapshot.values["user"] != flow.user
                or snapshot.values["documents"] != flow.initial["documents"]
            ):
                raise ValueError("Execution identity mismatch")
            if snapshot.interrupts or not snapshot.next:
                return snapshot.values
            for d in flow.initial["documents"]:
                service._doc(flow.p, d)
        return graph.invoke(None if snapshot.values else flow.initial, cfg)


def resume(service, user, p, execution, status, note):
    service._check_review(user, p, execution, status, note)
    job = service.db.one("SELECT * FROM jobs WHERE project_id=? AND id=?", (p, execution))
    if not job or not service.db.one(
        "SELECT id FROM graph_events WHERE project=? AND execution=?", (p, execution)
    ):
        return service._apply_review(user, p, execution, status, note)
    if job["state"] != "completed":
        raise ValueError("Wait for worker completion")
    flow = job_flow(service, job)
    flow.decision = (user, status, note)
    cfg = checkpoint.config(p, execution)
    with checkpoint.saver(service.root) as store:
        graph = build(flow, store)
        snapshot = graph.get_state(cfg)
        if not snapshot.interrupts or snapshot.values.get("report_id") != execution:
            raise ValueError("Pending review checkpoint unavailable")
        return graph.invoke(Command(resume=status), cfg)


def ask(service, user, p, question, category, revision, top_k, mode="ai"):
    if mode not in {"rules", "ai", "agent"} or (mode == "agent" and not service.settings.mcp_enabled):
        raise ValueError("Unavailable knowledge mode")
    state = Request(
        execution_id=uid(), user=user, workspace=p, workflow="knowledge", documents=[]
    ).initial()
    flow = Flow(service, state)
    flow.question = question
    flow.chat_mode = mode
    flow.options = {"category": category, "revision": revision, "top_k": top_k}
    with checkpoint.saver(service.root) as store:
        build(flow, store).invoke(state, checkpoint.config(p, flow.id))
    return flow.result
