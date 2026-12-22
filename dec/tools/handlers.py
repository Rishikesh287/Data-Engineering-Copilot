"""Read-only adapter. The DEC API remains the authorization boundary."""

import re

from dec.core.security import Forbidden, authorize, injection, redact
from dec.integrations.azure_devops import AzureRepos
from dec.knowledge.prompts import sanitize
from dec.repositories.store import dumps
from dec.workflows import analyze_mapping, generate_tests, review_sql
from dec.workflows.sql_optimizer.advisory import check_query

from .registry import POLICIES, TOOLS, Cases, Query, Repo, Result, Search

CATEGORIES = {
    "retrieve_business_rules": ["BRD", "FSD", "Data Quality Rules"],
    "retrieve_business_requirements": ["BRD", "FSD", "Technical Specification"],
    "retrieve_schema_metadata": ["PDM", "Source-to-Target Mapping", "Technical Specification"],
    "retrieve_sql_best_practices": ["Architecture Document", "Technical Specification", "Other", "FSD"],
}
CATEGORIES["search_sql_best_practices"] = CATEGORIES["retrieve_sql_best_practices"]


def bounded(rows=(), sources=(), offset=0, limit=8):
    items = []
    refs = []
    size = 0
    truncated = len(rows) > offset + limit or len(sources) > 8
    for row in rows[offset : offset + limit]:
        safe = sanitize(row)
        data = dumps(safe)
        if injection(data) or len(data) > 5000 or size + len(data) > 12000:
            truncated = True
            continue
        items.append(safe)
        size += len(data)
    for h in sources[:8]:
        ref = sanitize(
            {k: h[k] for k in ("id", "document_id", "filename", "revision", "location", "content")}
        )
        if not injection(dumps(ref)):
            refs.append(ref)
    return Result(items=items, sources=refs, truncated=truncated)


def repository(service, name, args):
    if args.sample and service.settings.profile == "ENTERPRISE_LOCAL":
        raise Forbidden("Sample repository unavailable")
    file = name == "get_repository_sql"
    if file and not args.path.lower().endswith(".sql"):
        raise ValueError("Select a SQL file")
    rows = []
    base = args.path.strip("/")
    for path, commit, data in AzureRepos(service.settings).files(args.project_id, args, probe=not file):
        row = {"path": path, "commit": commit}
        if file:
            if path.strip("/") != base:
                continue
            row.update(sql=redact(data.decode("utf-8-sig"))[:3200], partial=len(data) > 3200)
        if name == "list_repository_folder":
            relative = path.strip("/").removeprefix(base).strip("/")
            if "/" in relative:
                row = {"folder": relative.split("/")[0]}
        if row not in rows:
            rows.append(row)
    if name == "test_repository_connection":
        return bounded([{"connected": True, "files": len(rows)}])
    return bounded(rows, limit=20)


def document(service, user, name, args):
    p, d = args.project_id, args.document_id
    if name == "get_document_metadata":
        service._doc(p, d)
        return bounded([metadata(r) for r in service.documents(user, p) if r["id"] == d])
    doc = service._doc(p, d)
    term = args.section.casefold()
    rows = service.db.all(
        """SELECT c.id,c.document_id,c.location,c.content,d.filename,d.revision
        FROM chunks c JOIN documents d ON c.document_id=d.id WHERE d.project_id=? AND d.id=?""",
        (p, d),
    )
    sources = [r for r in rows if term in r["location"].casefold() and not injection(r["content"])]
    items = []
    if name in {"parse_sql", "run_sql_review_rules", "analyze_cte_dependencies"}:
        if doc["kind"] != "sql":
            raise ValueError("SQL required")
        report = review_sql("\n".join(x["text"] for x in doc["pages"]), doc["filename"])
        key = "findings" if name == "run_sql_review_rules" else "sections"
        items = [
            {k: v[:12] if isinstance(v, list) else v for k, v in row.items()}
            for row in report[key]
            if term in row.get("name", row.get("section", "")).casefold()
        ]
        items.extend({"warning": w} for w in report["warnings"])
    elif name == "analyze_supplied_execution_plan":
        sources = [
            h
            for h in sources
            if re.search(r"(?i)scan|exchange|shuffle|spill|join|skew|duration|bytes", h["content"])
        ]
        items = [
            {
                "location": h["location"],
                "markers": sorted(
                    set(
                        re.findall(
                            r"(?i)scan|exchange|shuffle|spill|join|skew|duration|bytes", h["content"]
                        )
                    )
                ),
            }
            for h in sources
        ]
    elif name in {
        "retrieve_mapping_rows",
        "retrieve_transformation_rules",
        "analyze_mapping",
        "generate_standard_etl_checks",
    }:
        if name == "analyze_mapping":
            result = analyze_mapping(doc)
            items = [{"summary": result["summary"]}, *result["issues"]]
        elif name == "generate_standard_etl_checks":
            items = generate_tests(doc)["test_cases"]
        else:
            items = [
                r
                for r in doc["mapping"]
                if term in f"{r['sheet']} row {r['row']}".casefold()
                or term in r["transformation"].casefold()
            ]
            if term:
                locations = {(r["sheet"], r["row"]) for r in items[:20]}
                sources = [
                    h
                    for h in rows
                    if any(
                        h["location"].startswith(sheet + " ")
                        and h["location"].endswith("row " + str(row))
                        for sheet, row in locations
                    )
                ]
    selected = sources[args.offset : args.offset + args.limit]
    result = bounded(items, selected, args.offset, args.limit)
    result.truncated |= len(sources) > args.offset + args.limit
    return result


def metadata(row):
    return {k: row[k] for k in ("id", "filename", "revision", "category", "kind")}


def execute(service, user, name, data, grant=None):
    tool = TOOLS.get(name)
    if not tool:
        raise Forbidden("Unknown tool")
    p = None
    try:
        args = tool.arguments.model_validate(data)
        p = getattr(args, "project_id", None)
        if grant and (grant["project"] != p or name not in POLICIES[grant["agent"]]):
            raise Forbidden("Tool outside grant")
        if p:
            authorize(service.db, user, p, tool.permission)
            if grant and grant["agent"] not in {"knowledge", "probe"}:
                authorize(service.db, user, p, "write")
        if injection(dumps(data)):
            raise ValueError("Unsafe arguments")
        if name == "list_projects":
            result = bounded(
                service.db.all(
                    "SELECT p.id,p.name,m.role FROM projects p JOIN members m ON m.project_id=p.id WHERE m.user_id=? ORDER BY p.id LIMIT 21",
                    (user,),
                ),
                limit=20,
            )
        elif name == "list_documents":
            result = bounded(
                [metadata(r) for r in service.documents(user, p)], offset=args.offset, limit=args.limit
            )
        elif name == "list_reports":
            result = bounded(
                service.db.all(
                    "SELECT id,kind,status,created FROM reports WHERE project_id=? ORDER BY created DESC",
                    (p,),
                ),
                offset=args.offset,
                limit=args.limit,
            )
        elif isinstance(args, Search):
            hits = service._search(
                p, args.question, CATEGORIES.get(name), args.revision, args.limit, local_only=True
            )
            result = bounded(sources=hits)
        elif isinstance(args, Repo):
            result = repository(service, name, args)
        elif isinstance(args, Query):
            try:
                check_query(args.sql)
                valid = True
            except Exception:  # noqa: BLE001 - parser messages may contain SQL
                valid = False
            result = bounded([{"valid": valid}])
        elif isinstance(args, Cases):
            unique = list(dict.fromkeys(" ".join(t.split()).casefold() for t in args.cases))
            result = bounded([{"scenario": t} for t in unique], limit=20)
        else:
            result = document(service, user, name, args)
    except Exception:
        service.db.audit(user, None, "tool.denied_or_failed", name)
        raise
    service.db.audit(user, p, "tool.read", name)
    return result
