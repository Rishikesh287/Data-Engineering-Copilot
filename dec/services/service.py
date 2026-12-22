"""Use-case orchestration, durable jobs, shared cache, authorization and citations."""

import hashlib
import logging

from dec.core.security import ROLES, Forbidden, NotFound, authorize, injection, redact
from dec.ingestion.ingestion_service import Library
from dec.integrations.gateway import Gateway
from dec.knowledge.prompts import PROMPTS
from dec.knowledge.retrieval import retrieve
from dec.repositories.store import dumps, loads, now, uid
from dec.workflows import KINDS
from dec.workflows.sql_optimizer.advisory import context

log = logging.getLogger("dec")


class Service(Library):
    def __init__(self, store, settings):
        super().__init__(store, settings)
        self.gateway = Gateway(settings)

    def create_project(self, user, name):
        if not 1 <= len(name.strip()) <= 80:
            raise ValueError("Project name must be 1–80 characters")
        p = uid()
        self.inbox(p)
        with self.db.connect() as c:
            c.execute("INSERT INTO projects VALUES(?,?,?)", (p, name.strip(), now()))
            c.execute("INSERT INTO members VALUES(?,?,?)", (p, user, "owner"))
        self.db.audit(user, p, "project.created")
        return p

    def grant(self, user, p, username, role):
        authorize(self.db, user, p, "admin")
        if role not in ROLES or role == "owner":
            raise ValueError("Choose engineer, reviewer or viewer")
        other = self.db.one("SELECT id FROM users WHERE name=?", (username.strip().lower(),))
        if not other:
            raise NotFound("User not found; create account with CLI first")
        if other["id"] == user:
            raise ValueError("Cannot change your own owner role")
        with self.db.connect() as c:
            c.execute(
                "INSERT INTO members VALUES(?,?,?) ON CONFLICT(project_id,user_id) DO UPDATE SET role=excluded.role",
                (p, other["id"], role),
            )
        self.db.audit(user, p, "member.granted", role)

    def sources(self, p, category=None, revision=None):
        from dec.ingestion.ingestion_service import COLUMNS

        docs = self.db.all(COLUMNS + " AND d.kind!='failed' ORDER BY d.created DESC,d.id", (p,))
        for d in docs:
            meta = loads(d.pop("metadata") or "{}")
            d.update(
                category=meta.get("category", "Other"),
                sequence=meta.get(
                    "sequence",
                    int(d["revision"]) if d["revision"].isdigit() and len(d["revision"]) < 12 else 0,
                ),
            )
        seen = set()
        for d in sorted(docs, key=lambda d: (d["created"], d["sequence"]), reverse=True):
            if revision is not None and d["revision"] != revision:
                continue
            if d["filename"] in seen:
                continue
            seen.add(d["filename"])
            if not category or d["category"] in ([category] if isinstance(category, str) else category):
                yield d

    def _search(
        self, p, question, category=None, revision=None, top_k=None, exclude=None, local_only=False
    ):
        docs = {d["id"]: d for d in self.sources(p, category, revision)}
        rows = []
        for row in self.db.all(
            """SELECT c.id,c.document_id,c.location,c.content,d.filename,d.revision
            FROM chunks c JOIN documents d ON d.id=c.document_id WHERE d.project_id=?""",
            (p,),
        ):
            if row["document_id"] in docs and row["document_id"] != exclude:
                rows.append(dict(row, content=redact(row["content"])))
        return retrieve(
            redact(question),
            rows,
            None if local_only else self.gateway,
            min(max(1, top_k or self.settings.rag_k), self.settings.rag_k),
            self.vectors,
            p,
            self.settings.context_chars,
        )

    def ask(self, user, p, question, category=None, revision=None, top_k=None, mode="ai"):
        authorize(self.db, user, p)
        from dec.orchestration.parent_graph import ask

        return ask(self, user, p, question, category, revision, top_k, mode)

    def render_answer(self, user, p, question, hits, response, execution):
        no = {
            "answer": "I could not establish sufficient evidence in this project's indexed documents.",
            "citations": [],
            "mode": "abstain",
            "missing_information": ["No sufficient matching source evidence"],
        }
        if injection(question):
            return dict(
                no, answer="This request was blocked by the instruction-safety filter.", mode="blocked"
            )
        if not hits:
            return no
        if response is not None:
            if not response["citations"]:
                return dict(
                    no,
                    missing_information=response["missing_information"] or no["missing_information"],
                    execution=execution,
                )
            selected = [c for c in hits if c["id"] in response["citations"]]
            result = {
                "answer": response["answer"],
                "mode": "mock" if execution["provider"] == "mock" else "hosted-llm",
                "citations": selected,
            }
        else:
            snippets = [dict(c, content=c["content"][:850]) for c in hits[:3]]
            result = {
                "answer": "Relevant document excerpts (extractive mode; verify against your source):\n\n"
                + "\n\n".join(c["content"] for c in snippets),
                "mode": "extractive",
                "citations": snippets,
            }
        result.update(
            execution=execution, missing_information=response["missing_information"] if response else []
        )
        self.db.audit(user, p, "chat.completed", result["mode"])
        return result

    def converse(self, user, p, question, conversation=None, **filters):
        authorize(self.db, user, p)
        question = redact(question.strip())
        if conversation:
            if not self.db.one(
                "SELECT id FROM conversations WHERE id=? AND project_id=? AND user_id=?",
                (conversation, p, user),
            ):
                raise Forbidden("Conversation access denied")
        else:
            conversation = uid()
            with self.db.connect() as c:
                c.execute("INSERT INTO conversations VALUES(?,?,?,?)", (conversation, p, user, now()))
        previous = self.db.one(
            "SELECT question FROM turns WHERE conversation_id=? ORDER BY created DESC,id DESC LIMIT 1",
            (conversation,),
        )
        # Conservative follow-up enrichment; retain the original turn in history.
        search = question
        if previous and question.lower().startswith(
            ("and ", "what about ", "how about ", "also ", "in that ", "for that ")
        ):
            search = (previous["question"] + "; follow-up: " + question)[:2000]
        result = self.ask(user, p, search, **filters)
        with self.db.connect() as c:
            c.execute(
                "INSERT INTO turns VALUES(?,?,?,?,?)",
                (uid(), conversation, question, dumps(result), now()),
            )
        return dict(result, conversation_id=conversation)

    def submit(self, user, p, kind, ids, options=None, prior=None):
        authorize(self.db, user, p, "write")
        mode = (options or {}).get("mode", "rules")
        if mode == "agent" and (
            not self.settings.mcp_enabled or kind not in {"sql_review", "tests", "reconcile"}
        ):
            raise ValueError("Agent mode unavailable")
        if mode not in ("ai", "rules", "agent") or (
            mode == "ai" and kind not in ("sql_review", "tests", "mapping", "reconcile")
        ):
            raise ValueError("Unsupported review mode")
        if kind not in KINDS:
            raise ValueError("Unknown workflow")
        n = 2 if kind in {"compare", "reconcile"} else 1
        if kind == "sql_review" and 1 <= len(ids) <= 20:
            n = len(ids)
        if len(ids) != n:
            raise ValueError(f"{kind} requires {n} document(s)")
        for d in ids:
            doc = self._doc(p, d)
            if kind == "sql_review" and doc["kind"] != "sql":
                raise ValueError("Select SQL files")
            if kind in ("mapping", "tests") and not doc.get("mapping"):
                raise ValueError("Select a mapping")
            if kind == "reconcile" and not doc.get("tables"):
                raise ValueError("Select tabular inputs")
        if (options or {}).get("mapping_id") and (
            kind != "sql_review" or not self._doc(p, options["mapping_id"]).get("mapping")
        ):
            raise ValueError("Select mapping metadata")
        if prior:
            original = self.db.one(
                "SELECT id,status,author FROM reports WHERE project_id=? AND id=?", (p, prior)
            )
            if not original or original["status"] != "changes_requested":
                raise ValueError("Only change-requested reports may be revised")
            if original["author"] != user:
                raise Forbidden("Only report author may submit a revision")
        payload = {"ids": ids, "options": options or {}, "prior": prior}
        job = uid()
        with self.db.connect() as c:
            c.execute(
                "INSERT INTO jobs(id,project_id,author,kind,payload,state,created) VALUES(?,?,?,?,?,?,?)",
                (job, p, user, kind, dumps(payload), "queued", now()),
            )
        self.db.audit(user, p, "job.queued", kind)
        return job

    def claim(self):
        # Guarded UPDATE is atomic even when multiple worker processes select same candidate.
        ts = now()
        for candidate in self.db.all(
            "SELECT id FROM jobs WHERE (state='queued' OR (state='running' AND lease<?)) AND attempts<3 ORDER BY created LIMIT 8",
            (ts,),
        ):
            claim = uid()
            with self.db.connect() as c:
                r = c.execute(
                    "UPDATE jobs SET state='running',lease=?,claim=?,attempts=attempts+1 WHERE id=? AND (state='queued' OR (state='running' AND lease<?)) AND attempts<3 RETURNING *",
                    (ts + self.settings.job_lease_seconds, claim, candidate["id"], ts),
                ).fetchone()
                if r:
                    return dict(r)
        with self.db.connect() as c:
            c.execute(
                "UPDATE jobs SET state='failed',error='Retry limit exceeded' WHERE state='running' AND lease<? AND attempts>=3",
                (ts,),
            )
        return None

    def evidence_for(self, p, kind, d, report, local_only=False):
        if kind == "sql_review":
            items = context(report)
            query = "Databricks Spark SQL best practices shuffle skew spill projection " + " ".join(
                f["rule"] for f in items
            )
            categories = ["Technical Specification", "Architecture Document", "Other", "FSD"]
        else:
            items = report.get("rules_for_review", [])[:4]
            query = "BRD PDM mapping business requirements " + " ".join(i["rule"][:100] for i in items)
            categories = [
                "BRD",
                "PDM",
                "Technical Specification",
                "Source-to-Target Mapping",
                "FSD",
                "Data Quality Rules",
            ]
        if not items and kind != "mapping":
            report["ai_status"] = "No findings or ambiguous rules to review"
            return [], [], query
        while len(dumps(items)) > 10000:
            items.pop()
        if not items and kind != "mapping":
            report["ai_status"] = "Finding exceeds prompt limit"
            return [], [], query
        if injection(dumps(items)):
            report["ai_status"] = "Unsafe findings blocked"
            return [], [], query
        source = self.db.all(
            """SELECT c.id,c.content,c.location,c.document_id,d.filename,d.revision
            FROM chunks c JOIN documents d ON c.document_id=d.id
            WHERE d.project_id=? AND d.id=?""",
            (p, d),
        )
        if kind == "sql_review":
            source.sort(
                key=lambda r: (
                    -1
                    if any(r["location"].endswith("/ CTE " + i["section"]) for i in items)
                    else min(abs(int(r["location"].split()[1]) - i["line"]) for i in items)
                    if r["location"].startswith("Line ")
                    else 0
                )
            )
        if kind == "tests":
            matched = []
            for item in items:
                row = next(
                    (
                        r
                        for r in source
                        if r["location"].startswith(item["sheet"] + " ")
                        and r["location"].endswith("row " + str(item["row"]))
                        and not injection(r["content"])
                    ),
                    None,
                )
                if row:
                    matched.append(dict(item, source_id=row["id"]))
            items = matched
            source = [r for r in source if r["id"] in {i["source_id"] for i in items}]
        hits = [r for r in source if not injection(r["content"])][:4]
        if not hits:
            report["ai_status"] = "No safe source evidence"
            return [], [], query
        related = self._search(p, query, categories, exclude=d, local_only=local_only)
        hits.extend(related)
        budget = self.settings.context_chars
        bounded = []
        for hit in hits:
            if budget <= 0:
                break
            bounded.append(dict(hit, content=hit["content"][:budget]))
            budget -= len(bounded[-1]["content"])
        hits = bounded
        return items, hits, query

    def plan(self, job):
        p = job["project_id"]
        payload = loads(job["payload"])
        ai = payload["options"].get("mode") in {"ai", "agent"}
        s = self.settings
        cache_key = hashlib.sha256(
            dumps(
                [
                    "dec-phase5",
                    job["author"],
                    authorize(self.db, job["author"], p, "write"),
                    s.prompt_chars,
                    p,
                    self.gateway.s.llm_provider,
                    s.llm_base_url,
                    s.llm_temperature,
                    s.llm_tokens,
                    s.local_model,
                    s.embedding_model,
                    s.rag_k,
                    s.context_chars,
                    [(k, v, i, m.model_json_schema()) for k, (v, i, m) in PROMPTS.items()]
                    if ai
                    else None,
                    list(self.sources(p)) if ai else None,
                    job["kind"],
                    payload["ids"],
                    payload["options"],
                    self.gateway.enabled,
                    self.settings.llm_model,
                ]
            ).encode()
        ).hexdigest()
        cached = self.db.one(
            "SELECT result FROM result_cache WHERE project_id=? AND cache_key=? AND expires>?",
            (p, cache_key, now()),
        )
        # Repeat AI retrieval each run, including after reindexing or provider recovery.
        if ai:
            cached = None
        if payload["options"].get("mapping_id"):
            payload["options"]["schema"] = self._doc(p, payload["options"]["mapping_id"])["mapping"]
        return payload, cache_key, loads(cached["result"]) if cached else None

    def publish(self, job, result):
        p = job["project_id"]
        payload = loads(job["payload"])
        ai = payload["options"].get("mode") in {"ai", "agent"}
        cache_key = result.pop("_cache_key")
        with self.db.connect() as c:
            valid = c.execute(
                "UPDATE jobs SET lease=lease WHERE id=? AND claim=? AND state='running' RETURNING id",
                (job["id"], job["claim"]),
            ).fetchone()
            if not valid:
                raise ValueError("Expired worker claim")
            if not c.execute("SELECT id FROM reports WHERE id=?", (job["id"],)).fetchone():
                c.execute(
                    "INSERT INTO reports(id,project_id,author,kind,result,status,note,reviewer,created,prior) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (
                        job["id"],
                        p,
                        job["author"],
                        job["kind"],
                        dumps(result),
                        "pending",
                        "",
                        None,
                        now(),
                        payload["prior"],
                    ),
                )
                if not ai:
                    c.execute(
                        "INSERT INTO result_cache VALUES(?,?,?,?) ON CONFLICT(project_id,cache_key) DO UPDATE SET result=excluded.result,expires=excluded.expires",
                        (p, cache_key, dumps(result), now() + 3600),
                    )
            c.execute("DELETE FROM graph_drafts WHERE execution=? AND project=?", (job["id"], p))

    def work_once(self):
        job = self.claim()
        if not job:
            return False
        p = job["project_id"]
        try:
            authorize(self.db, job["author"], p, "write")
            from dec.orchestration.parent_graph import execute_job

            execute_job(self, job)
            with self.db.connect() as c:
                c.execute(
                    "UPDATE jobs SET state='completed' WHERE id=? AND claim=? AND state='running'",
                    (job["id"], job["claim"]),
                )
            self.db.audit(job["author"], p, "job.completed", job["kind"])
        except Exception as e:  # noqa: BLE001 - isolate each worker claim
            message = "Processing failed. Check permissions, input or server configuration."
            with self.db.connect() as c:
                c.execute(
                    "UPDATE jobs SET state='failed',error=? WHERE id=? AND claim=? AND state='running'",
                    (message, job["id"], job["claim"]),
                )
            log.warning("job_failed kind=%s error_type=%s", job["kind"], type(e).__name__)
            self.db.audit(job["author"], p, "job.failed", job["kind"])
        return True

    def retry_job(self, user, p, execution):
        authorize(self.db, user, p, "write")
        with self.db.connect() as c:
            row = c.execute(
                """UPDATE jobs SET state='queued',claim='',lease=0,error=''
                WHERE id=? AND project_id=? AND author=? AND state='failed' AND attempts<3 RETURNING id""",
                (execution, p, user),
            ).fetchone()
            if not row:
                raise ValueError("Only your failed jobs below the retry limit can resume")
        self.db.audit(user, p, "job.retry", execution)
        return {"id": execution}

    def report(self, user, p, id_):
        authorize(self.db, user, p)
        r = self.db.one("SELECT * FROM reports WHERE project_id=? AND id=?", (p, id_))
        if not r:
            raise NotFound("Report not found")
        r["result"] = loads(r["result"])
        return r

    def review(self, user, p, id_, status, note):
        from dec.orchestration.parent_graph import resume

        resume(self, user, p, id_, status, note)

    def _check_review(self, user, p, id_, status, note):
        authorize(self.db, user, p, "review")
        if status not in {"approved", "changes_requested"}:
            raise ValueError("Invalid review decision")
        if status == "changes_requested" and not note.strip():
            raise ValueError("A change request requires feedback")
        r = self.report(user, p, id_)
        if r["author"] == user:
            raise Forbidden("An independent reviewer must approve or request changes")
        if r["status"] != "pending":
            raise ValueError("Already reviewed; create a new revision")

    def _apply_review(self, user, p, id_, status, note):
        self._check_review(user, p, id_, status, note)
        with self.db.connect() as c:
            row = c.execute(
                "UPDATE reports SET status=?,note=?,reviewer=? WHERE id=? AND project_id=? AND status='pending' RETURNING id",
                (status, redact(note[:2000]), user, id_, p),
            ).fetchone()
            if not row:
                raise ValueError("Already reviewed")
        self.db.audit(user, p, "report." + status, id_)
