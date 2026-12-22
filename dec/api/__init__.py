"""FastAPI application, authenticated REST API, static workspace and telemetry."""

import hmac
import io
import json
import logging
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import get_args

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles

from dec import __version__
from dec.core.config import Settings
from dec.core.security import (
    Forbidden,
    NotFound,
    authenticate,
    authorize,
    digest,
    login,
    password_hash,
    redact,
    validate_password,
)
from dec.ingestion.file_upload import ingest_upload
from dec.integrations.azure_devops import AzureRepos
from dec.models import (
    Ask,
    Category,
    Grant,
    Job,
    Login,
    PasswordChange,
    Project,
    RepositoryRequest,
    Review,
)
from dec.repositories.store import Store, uid
from dec.services.service import Service
from dec.workflows import RULES


def create_app(settings=None):
    settings = settings or Settings.from_env()
    store = Store(settings.database)
    store.initialize()
    service = Service(store, settings)
    stop = threading.Event()

    def loop():
        while not stop.is_set():
            try:
                if not service.work_once():
                    stop.wait(0.5)
            except Exception:
                logging.getLogger("dec").exception("worker_iteration_failed")
                stop.wait(2)

    @asynccontextmanager
    async def lifespan(app):
        stop.clear()
        worker = None
        if settings.inline_worker:
            worker = threading.Thread(target=loop, daemon=True)
            worker.start()
        yield
        stop.set()
        if worker:
            worker.join(timeout=3)

    app = FastAPI(
        title="DEC — Data Engineering Copilot",
        version=__version__,
        description="Your intelligent companion for everyday data engineering.",
        lifespan=lifespan,
    )
    app.state.service = service
    web = Path(__file__).resolve().parents[2] / "web"
    app.mount("/static", StaticFiles(directory=web), name="static")

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request, e):
        return JSONResponse(
            status_code=422,
            content={
                "detail": "Invalid input for "
                + str(e.errors()[0]["loc"][-1] if e.errors()[0]["loc"] else "request")[:60]
            },
        )

    @app.exception_handler(ValueError)
    async def value_error(request, e):
        return JSONResponse(status_code=422, content={"detail": redact(str(e))[:240]})

    @app.exception_handler(Forbidden)
    async def forbidden(request, e):
        return JSONResponse(status_code=403, content={"detail": str(e)})

    @app.exception_handler(NotFound)
    async def not_found(request, e):
        return JSONResponse(status_code=404, content={"detail": str(e)})

    @app.middleware("http")
    async def telemetry(request, call_next):
        start = time.monotonic()
        request_id = uid()
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        # Use restrictive CSP for workspace; FastAPI docs use their own assets.
        if request.url.path == "/" or request.url.path.startswith("/static/"):
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'"
            )
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        route = request.scope.get("route")
        logging.getLogger("dec").info(
            json.dumps(
                {
                    "event": "http.request",
                    "id": request_id,
                    "method": request.method,
                    "route": getattr(route, "path", "unknown"),
                    "status": response.status_code,
                    "ms": round((time.monotonic() - start) * 1000),
                }
            )
        )
        return response

    bearer = Depends(HTTPBearer(auto_error=False))

    def current(
        request: Request,
        credentials: HTTPAuthorizationCredentials | None = bearer,
    ):
        token = request.headers.get("Authorization", "")
        if not token.startswith("Bearer "):
            raise HTTPException(401, "Sign in required")
        try:
            user = authenticate(store, token[7:])
        except Forbidden:
            raise HTTPException(401, "Session invalid or expired")
        if not store.rate("user:" + user["id"], settings.request_limit):
            raise HTTPException(429, "Request limit reached")
        return user

    principal = Depends(current)
    upload_field = File(...)
    category_field = Form("Other")

    @app.get("/", include_in_schema=False)
    def home():
        return FileResponse(web / "index.html")

    @app.get("/api/health")
    def health():
        store.one("SELECT 1 AS ok")
        return {"status": "ok", "version": __version__}

    @app.get("/api/metrics")
    def metrics(user=principal):
        # Project membership is enforced; no global cross-project report contents.
        return {
            "projects": len(store.all("SELECT project_id FROM members WHERE user_id=?", (user["id"],))),
            "backend": "postgresql" if store.pg else "sqlite",
            "hosted_llm_enabled": service.gateway.enabled,
        }

    @app.get("/metrics", include_in_schema=False)
    def prometheus(request: Request):
        expected = settings.metrics_token
        incoming = request.headers.get("Authorization", "")
        if not expected or not hmac.compare_digest(incoming, "Bearer " + expected):
            raise HTTPException(404, "Not found")
        rows = store.all("SELECT state,COUNT(*) AS n FROM jobs GROUP BY state")
        lines = ["# HELP dec_jobs Current persisted jobs by state", "# TYPE dec_jobs gauge"]
        counts = {r["state"]: r["n"] for r in rows}
        for state in ("queued", "running", "completed", "failed"):
            lines.append('dec_jobs{state="' + state + '"} ' + str(counts.get(state, 0)))
        for table in ("policy_events", "evaluation_runs"):
            count = store.one(f"SELECT COUNT(*) AS n FROM {table}")["n"]
            lines.extend([f"# TYPE dec_{table} gauge", f"dec_{table} {count}"])
        lines.extend(["# TYPE dec_health gauge", "dec_health 1"])
        return Response("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")

    @app.post("/api/login")
    def sign_in(body: Login, request: Request):
        addr = request.client.host if request.client else "unknown"
        if not store.rate("login:" + addr, 10):
            raise HTTPException(429, "Try again in a minute")
        token = login(store, body.username, body.password, settings.session_seconds)
        if not token:
            raise HTTPException(401, "Invalid credentials")
        return {"token": token, "token_type": "bearer"}

    @app.post("/api/logout")
    def logout(request: Request, user=principal):
        with store.connect() as c:
            c.execute(
                "DELETE FROM sessions WHERE token=?", (digest(request.headers["Authorization"][7:]),)
            )
        return {"ok": True}

    @app.get("/api/me")
    def me(user=principal):
        return user

    @app.post("/api/mcp/tools/{name}")
    def tool_call(name: str, request: Request, body: dict):
        from dec.repositories.store import now
        from dec.tools.handlers import execute

        header = request.headers.get("Authorization", "")
        if not settings.mcp_enabled or not header.startswith("Bearer "):
            raise Forbidden("MCP unavailable")
        token = header[7:]
        grant = store.one(
            "SELECT actor,project,agent FROM tool_grants WHERE token=? AND expires>?",
            (digest(token), now()),
        )
        actor = grant["actor"] if grant else authenticate(store, token)["id"]
        if not store.rate("tools:" + actor, settings.request_limit):
            raise HTTPException(429, "Tool limit reached")
        try:
            return execute(service, actor, name, body, grant)
        except Forbidden:
            raise
        except Exception:  # noqa: BLE001 - hide tool internals
            raise HTTPException(422, "Invalid or unavailable tool") from None

    @app.post("/api/projects/{p}/mcp/probe")
    def probe_mcp(p: str, user=principal):
        import asyncio

        from dec.mcp_client import probe
        from dec.tools.registry import TOOLS

        authorize(store, user["id"], p)
        try:
            names = asyncio.run(probe(service, user["id"], p))
        except Exception:  # noqa: BLE001 - hide protocol errors
            return {"connected": False, "tools": []}
        return {
            "connected": True,
            "server": "DEC-local / stdio",
            "tools": [
                {
                    "name": k,
                    "description": TOOLS[k].description,
                    "permission": TOOLS[k].permission,
                    "scope": TOOLS[k].scope,
                    "access": TOOLS[k].access,
                }
                for k in names
            ],
        }

    @app.get("/api/preferences")
    def preferences(user=principal):
        return {
            "mcp_enabled": settings.mcp_enabled,
            "profile": settings.profile,
            "provider": settings.llm_provider,
            "model": settings.llm_model,
            "enabled": service.gateway.enabled,
            "rules": {k: v[1] for k, v in RULES.items()},
            "categories": get_args(Category),
            "minimum": settings.password_min,
            "maximum": settings.password_max,
            "strong": settings.password_strong,
        }

    @app.put("/api/password")
    def change(body: PasswordChange, user=principal):
        validate_password(body.password, settings)
        if not store.rate("password:" + user["id"], 5):
            raise HTTPException(429, "Try later")
        old = store.one("SELECT password FROM users WHERE id=?", (user["id"],))["password"]
        if not hmac.compare_digest(password_hash(body.current, bytes.fromhex(old.split(":")[0])), old):
            raise Forbidden("Incorrect current password")
        with store.connect() as c:
            if not c.execute(
                "UPDATE users SET password=? WHERE id=? AND password=? RETURNING id",
                (password_hash(body.password), user["id"], old),
            ).fetchone():
                raise Forbidden("Sign in again")
            c.execute("DELETE FROM sessions WHERE user_id=?", (user["id"],))
        store.audit(user["id"], None, "password.changed")
        return {"ok": True}

    @app.get("/api/projects")
    def projects(user=principal):
        return store.all(
            "SELECT p.id,p.name,m.role FROM projects p JOIN members m ON p.id=m.project_id WHERE m.user_id=? ORDER BY p.created DESC",
            (user["id"],),
        )

    @app.post("/api/projects", status_code=201)
    def project(body: Project, user=principal):
        return {"id": service.create_project(user["id"], body.name)}

    @app.post("/api/projects/{p}/members")
    def grant(p: str, body: Grant, user=principal):
        service.grant(user["id"], p, body.username, body.role)
        return {"ok": True}

    @app.get("/api/projects/{p}/members")
    def members(p: str, user=principal):
        authorize(store, user["id"], p, "admin")
        return store.all(
            "SELECT u.name,m.role FROM members m JOIN users u ON u.id=m.user_id WHERE m.project_id=?",
            (p,),
        )

    @app.get("/api/projects/{p}/documents")
    def documents(p: str, user=principal):
        return service.documents(user["id"], p)

    @app.post("/api/projects/{p}/documents", status_code=201)
    def upload(
        p: str,
        file: UploadFile = upload_field,
        revision: str = Form(""),
        category: Category = category_field,
        user=principal,
    ):
        return ingest_upload(service, user["id"], p, file, revision, category)

    @app.get("/api/projects/{p}/folder")
    def folder(p: str, user=principal):
        authorize(store, user["id"], p, "write")
        return {"path": str(service.inbox(p))}

    @app.post("/api/projects/{p}/scan")
    def scan(p: str, category: Category = "Other", revision: str = "", user=principal):
        return service.scan(user["id"], p, category, revision)

    @app.get("/api/projects/{p}/documents/{d}")
    def preview(p: str, d: str, user=principal):
        authorize(store, user["id"], p)
        return service._doc(p, d)["pages"][:100]

    @app.post("/api/projects/{p}/documents/{d}/reindex")
    def reindex(p: str, d: str, user=principal):
        return service.reindex(user["id"], p, d)

    @app.post("/api/projects/{p}/connection-test")
    def connection_test(p: str, user=principal):
        authorize(store, user["id"], p, "write")
        return service.gateway.generate(
            "ask", "What is the rebate?", [{"id": "sample", "content": "Synthetic rebate is 2 units."}]
        )[1]

    @app.post("/api/projects/{p}/documents/{d}/reprocess")
    def reprocess(p: str, d: str, user=principal):
        return service.manage(user["id"], p, d)

    @app.delete("/api/projects/{p}/documents/{d}")
    def archive(p: str, d: str, user=principal):
        return service.manage(user["id"], p, d, True)

    @app.post("/api/projects/{p}/azure")
    def azure(p: str, body: RepositoryRequest, probe: bool = True, user=principal):
        return AzureRepos(settings).run(service, user["id"], p, body, probe)

    @app.post("/api/projects/{p}/chat")
    def chat(p: str, body: Ask, user=principal):
        return service.converse(
            user["id"],
            p,
            body.question,
            body.conversation_id,
            category=body.category,
            revision=body.revision,
            top_k=body.top_k,
            mode=body.mode,
        )

    @app.post("/api/projects/{p}/jobs", status_code=202)
    def job(p: str, body: Job, user=principal):
        return {
            "id": service.submit(
                user["id"],
                p,
                body.kind,
                body.document_ids,
                {
                    "keys": body.keys,
                    "mode": body.mode,
                    "disabled_rules": body.disabled_rules,
                    "mapping_id": body.mapping_id,
                },
                body.prior,
            )
        }

    @app.post("/api/projects/{p}/jobs/{execution}/retry")
    def retry_job(p: str, execution: str, user=principal):
        return service.retry_job(user["id"], p, execution)

    @app.get("/api/projects/{p}/jobs")
    def jobs(p: str, user=principal):
        authorize(store, user["id"], p)
        from dec.orchestration.runtime import histories

        rows = store.all(
            """SELECT j.id,j.kind,j.state,j.created,j.author,j.attempts,j.error,r.status AS report_status
            FROM jobs j LEFT JOIN reports r ON j.id=r.id AND j.project_id=r.project_id
            WHERE j.project_id=? ORDER BY j.created DESC LIMIT 100""",
            (p,),
        )
        graphs = histories(store, p, [job["id"] for job in rows])
        for job in rows:
            job["graph"] = graphs.get(job["id"])
        return rows

    @app.get("/api/projects/{p}/reports")
    def reports(p: str, user=principal):
        authorize(store, user["id"], p)
        return store.all(
            "SELECT id,kind,status,created,author,prior FROM reports WHERE project_id=? ORDER BY created DESC LIMIT 100",
            (p,),
        )

    @app.get("/api/projects/{p}/reports/{id_}")
    def report(p: str, id_: str, user=principal):
        return service.report(user["id"], p, id_)

    @app.put("/api/projects/{p}/reports/{id_}/review")
    def review(p: str, id_: str, body: Review, user=principal):
        service.review(user["id"], p, id_, body.status, body.note)
        return {"ok": True}

    @app.get("/api/projects/{p}/reports/{id_}/export")
    def export(p: str, id_: str, format: str = "json", user=principal):
        r = service.report(user["id"], p, id_)
        if format == "json":
            return Response(
                json.dumps(
                    dict(r, application="DEC — Data Engineering Copilot"), ensure_ascii=False, indent=2
                ),
                media_type="application/json",
                headers={"Content-Disposition": f'attachment; filename="dec-{id_}.json"'},
            )
        if format == "docx":
            from docx import Document

            doc = Document()
            doc.add_heading("DEC — Data Engineering Copilot — " + r["kind"].replace("_", " ").title(), 0)
            doc.add_paragraph("Status: " + r["status"] + " | Report ID: " + id_)
            if r["note"]:
                doc.add_paragraph("Reviewer feedback: " + r["note"])

            def append(value, depth=0):
                if isinstance(value, dict):
                    for k, v in value.items():
                        if isinstance(v, (dict, list)):
                            doc.add_heading(k.replace("_", " ").title(), min(depth + 2, 9))
                            append(v, depth + 1)
                        else:
                            doc.add_paragraph(f"{k}: {v}")
                elif isinstance(value, list):
                    for item in value:
                        if isinstance(item, dict):
                            doc.add_paragraph(" • ".join(f"{k}: {v}" for k, v in item.items()))
                        else:
                            doc.add_paragraph(str(item))
                else:
                    doc.add_paragraph(str(value))

            append(r["result"])
            out = io.BytesIO()
            doc.save(out)
            return Response(
                out.getvalue(),
                media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                headers={"Content-Disposition": f'attachment; filename="dec-{id_}.docx"'},
            )
        if format == "pdf":
            from xml.sax.saxutils import escape

            from reportlab.lib.pagesizes import A4
            from reportlab.lib.styles import getSampleStyleSheet
            from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

            out = io.BytesIO()
            styles = getSampleStyleSheet()
            story = [
                Paragraph("DEC — Data Engineering Copilot — " + escape(r["kind"]), styles["Title"]),
                Paragraph("Review status: " + escape(r["status"]), styles["Normal"]),
                Spacer(1, 10),
            ]
            lines = json.dumps(r["result"], ensure_ascii=False, indent=2).splitlines()
            for line in lines:
                # Wrap long entries across paragraphs rather than overflowing the page.
                for start in range(0, max(1, len(line)), 180):
                    story.append(Paragraph(escape(line[start : start + 180]) or " ", styles["Code"]))
            SimpleDocTemplate(
                out, pagesize=A4, rightMargin=32, leftMargin=32, topMargin=32, bottomMargin=32
            ).build(story)
            return Response(
                out.getvalue(),
                media_type="application/pdf",
                headers={"Content-Disposition": f'attachment; filename="dec-{id_}.pdf"'},
            )
        raise ValueError("Format must be json, docx or pdf")

    evaluation_lock = threading.Lock()

    @app.get("/api/projects/{p}/evaluations")
    def evaluations(p: str, user=principal):
        from dec.observability.tracing import dashboard

        authorize(store, user["id"], p, "admin")
        return dashboard(store, p)

    @app.post("/api/projects/{p}/evaluations")
    def evaluate(p: str, user=principal):
        from dec.evaluation.runner import save

        authorize(store, user["id"], p, "admin")
        if not evaluation_lock.acquire(blocking=False):
            raise HTTPException(409, "An evaluation is already running")
        try:
            save(store, p, user["id"])
            return evaluations(p, user)
        finally:
            evaluation_lock.release()

    @app.get("/api/projects/{p}/audit")
    def audit(p: str, user=principal):
        authorize(store, user["id"], p, "admin")
        return store.all(
            "SELECT event,detail,actor,created FROM audit WHERE project_id=? ORDER BY created DESC LIMIT 100",
            (p,),
        )

    return app


# Keep importing the factory free of database writes during tests and CLI tooling.
def __getattr__(name):
    if name == "app":
        globals()["app"] = create_app()
        return globals()["app"]
    raise AttributeError(name)
