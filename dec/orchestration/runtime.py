"""Invocation-local data. The durable state carries references only."""

import time

from langgraph.graph import StateGraph

from dec.observability.tracing import trace, usage
from dec.repositories.store import loads, uid

from .state import State


class Flow:
    def __init__(self, service, state):
        self.service = service
        self.initial = state
        self.p = state["workspace"]
        self.user = state["user"]
        self.id = state["execution_id"]
        self.kind = state["workflow"]
        self.options = {}
        self.reasons = []
        self.result = None
        self.hits = []
        self.items = []
        self.attempts = 0
        self.tokens = None
        self.retry_count = 0
        self.failures = 0

    def event(self, node, action):
        def timed(state):
            key = uid()
            db = self.service.db
            with db.connect() as c:
                c.execute(
                    "INSERT INTO graph_events VALUES(?,?,?,?,?,NULL,0,NULL,0,0)",
                    (key, self.p, self.id, node, time.time_ns()),
                )
            start = time.monotonic()
            composite = node in {"sql_review", "tests", "knowledge", "standard"}
            before = self.attempts, self.retry_count, self.failures
            self.last_tokens = None
            counts = {}
            token = usage.set(counts)
            out = {}
            try:
                out = action(state) or {}
                return out
            except Exception as err:
                from langgraph.errors import GraphInterrupt

                if isinstance(err, GraphInterrupt):
                    raise
                self.failures += 1
                if node == "validate_question":
                    raise ValueError("Question must be 2 to 2000 characters") from None
                from dec.core.security import Forbidden

                if isinstance(err, Forbidden):
                    raise Forbidden("Workspace permission denied") from None
                raise ValueError("Workflow stage failed: " + node) from None
            finally:
                usage.reset(token)
                with db.connect() as c:
                    trace(
                        c,
                        self,
                        node,
                        key,
                        out,
                        self.failures > before[2] and not composite,
                        counts,
                        round((time.monotonic() - start) * 1000),
                    )
                    c.execute(
                        "UPDATE graph_events SET duration=?,calls=?,tokens=?,retries=?,failures=? WHERE id=?",
                        (
                            round((time.monotonic() - start) * 1000),
                            int(node == "invoke_model" and self.attempts > before[0]),
                            self.last_tokens if node == "invoke_model" else None,
                            self.retry_count - before[1] if not composite else 0,
                            self.failures - before[2] if not composite else 0,
                            key,
                        ),
                    )

        return timed

    def graph(self, nodes):
        graph = StateGraph(State)
        for name, action in nodes.items():
            graph.add_node(name, self.event(name, action))
        return graph

    def flag(self, reason):
        if reason not in self.reasons:
            self.reasons.append(reason)


def histories(db, p, ids):
    if not ids:
        return {}
    groups = {}
    placeholders = ",".join("?" for _ in ids)
    for event in db.all(
        "SELECT execution,node,duration,calls,tokens,retries,failures FROM graph_events WHERE project=? AND execution IN ("
        + placeholders
        + ") ORDER BY started",
        (p, *ids),
    ):
        groups.setdefault(event.pop("execution"), []).append(event)
    summaries = {key: summarize(key, events) for key, events in groups.items()}
    for row in db.all(
        "SELECT execution,summary FROM agent_events WHERE project=? AND execution IN ("
        + placeholders
        + ") ORDER BY started",
        (p, *ids),
    ):
        if row["execution"] not in summaries:
            continue
        graph = summaries[row["execution"]]
        event = loads(row["summary"])
        graph.setdefault("investigation", []).append(event)
        graph["calls"] += event["planner_calls"]
        if event["tokens"] is not None:
            graph["tokens"] = (graph["tokens"] or 0) + event["tokens"]
    return summaries


def history(db, p, execution):
    return histories(db, p, [execution]).get(execution)


def summarize(execution, events):
    if not events:
        return None
    return {
        "execution_id": execution,
        "current_node": events[-1]["node"],
        "completed": [
            {"node": e["node"], "ms": e["duration"]} for e in events if e["duration"] is not None
        ],
        **{k: sum(e[k] or 0 for e in events) for k in ("calls", "retries", "failures")},
        "tokens": sum(e["tokens"] or 0 for e in events)
        if any(e["tokens"] is not None for e in events)
        else None,
    }
