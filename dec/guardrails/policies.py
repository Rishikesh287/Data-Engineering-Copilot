"""Deterministic policy gates shared by chat, reports and agent planning."""

import re
from dataclasses import dataclass

from dec.core.security import authorize, injection, redact


@dataclass(frozen=True)
class Decision:
    stage: str
    outcome: str

    def enforce(self):
        if self.outcome != "allow":
            raise ValueError(self.stage + " policy denied")


def request_policy(turns, settings):
    allowed = (
        [m["role"] for m in turns] == ["system", "user"]
        and sum(len(m["content"]) for m in turns) <= settings.prompt_chars
        and not injection(turns[-1]["content"])
        and redact(turns[-1]["content"]) == turns[-1]["content"]
    )
    return Decision("prompt", "allow" if allowed else "block")


def knowledge_ids(flow):
    revisions = {flow.options.get("revision")}
    if None in revisions and re.search(r"\b(?:versions|revisions)\b", flow.query, re.IGNORECASE):
        revisions.update(getattr(flow, "comparison_revisions", set()))
    return {
        d["id"]
        for revision in revisions
        for d in flow.service.sources(flow.p, flow.options.get("category"), revision)
    }


def verified(flow):
    """Rebuild evidence from live rows, including explicitly selected historical sources."""
    service = flow.service
    authorize(service.db, flow.user, flow.p, "read" if flow.kind == "knowledge" else "write")
    eligible = None
    if flow.kind == "knowledge":
        eligible = knowledge_ids(flow)
    remaining = service.settings.context_chars
    hits = []
    for h in flow.hits:
        if eligible is not None and h["document_id"] not in eligible:
            continue
        if remaining <= 0:
            break
        row = service.db.one(
            """SELECT c.id,c.document_id,c.content,c.location,d.filename,d.revision
        FROM chunks c JOIN documents d ON c.document_id=d.id LEFT JOIN artifacts a ON a.document_id=d.id
        WHERE c.id=? AND d.id=? AND d.project_id=? AND d.kind!='failed' AND COALESCE(a.archived,0)=0""",
            (h["id"], h["document_id"], flow.p),
        )
        if not row or injection(str(row)):
            continue
        row["content"] = redact(row["content"])[:remaining]
        remaining -= len(row["content"])
        if "score" in h:
            row["score"] = h["score"]
        hits.append(row)
    return hits


def output_policy(task, rows, hits):
    seen = set()
    for row in rows:
        refs = set(row.citations)
        if len(refs) != len(row.citations):
            return Decision("duplicate citation", "block")
        evidence = " ".join(h["content"] for h in hits if h["id"] in refs).lower()
        if task in {"ask", "mapping"} and row.answer:
            words = set(re.findall(r"\w{3,}", row.answer.lower()))
            numbers = set(re.findall(r"\d+(?:\.\d+)?", row.answer))
            if numbers - set(re.findall(r"\d+(?:\.\d+)?", evidence)) or (
                words and not words.intersection(re.findall(r"\w{3,}", evidence))
            ):
                return Decision("unsupported answer", "block")
        if task == "sql_review":
            if not all(row.semantic_risks + row.runtime_validation):
                return Decision("missing review checks", "block")
            key = row.finding
        elif task == "reconcile":
            key = row.cause.casefold()
        else:
            continue
        if key in seen:
            return Decision("duplicate finding", "block")
        seen.add(key)
    return Decision("output", "allow")
