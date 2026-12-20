# DEC — Data Engineering Copilot
**Your intelligent companion for everyday data engineering.**

Repository name `data-engineering-copilot`. The import package remains `dataspec`.

An independent portfolio reference implementation for AI-assisted data engineering: turn technical specifications, mappings and SQL into traceable answers, quality checks, comparisons and reconciliation reports. DEC is a technical demonstration, not a production-certified system and not copied from EDIS; credit the EDIS learning case if presenting the inspiration. Use only synthetic or authorized non-sensitive data.

## What works in the local demo
- Project-scoped document library for PDF, DOCX, TXT, Markdown, SQL, CSV, XLSX and PySpark source (.py). English OCR for scanned PDF pages when Tesseract installed.
- Mapping analyzer, mapping version comparison, Spark/Databricks draft ETL test generation, static SQL review, dataset reconciliation, technical documentation and extractive summary.
- Evidence-grounded knowledge assistant: BM25 and character-feature matching; optional hosted dense retrieval and LLM with citation validation and extractive fallback. Persisted scoped conversations, basic follow-up enrichment.
- Independent engineer/reviewer workflow, review status, linked revisions, JSON/DOCX/PDF export.
- Project roles, authenticated API, hashed passwords/tokens, rate limiting, request IDs, audit events.
- Durable job queue, cache, a worker and optional shared PostgreSQL configuration.
- Optional read-only MCP server/client, scheduled-folder ETL CLI, protected metrics and deployment configurations.

**No model key is needed for the local mode.** Local answers are excerpts, not semantic LLM synthesis. SQL is never executed. See [gap matrix](docs/GAP_MATRIX.md) for verified and pending scope.

## 1. Run on Windows (PowerShell)
Extract the zip, open the data-engineering-copilot folder in VS Code, and run:

```powershell
uv python install 3.12
uv venv --python 3.12
uv pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m dataspec.cli demo
.\.venv\Scripts\python.exe -m uvicorn dataspec.api:app --host 127.0.0.1 --port 8080
```

The demo command prints randomly generated passwords for demo_engineer (workspace owner and author) and demo_reviewer (independent reviewer) once. Store them securely. It creates a synthetic retail migration workspace and automatically indexes the seven sample files. Open **http://127.0.0.1:8080**. Use the printed credentials. For another demo use a fresh DATASPEC_DATABASE path or create an account:

```powershell
.\.venv\Scripts\python.exe -m dataspec.cli create-user your_username
```

On Linux/macOS use .venv/bin/python and cp .env.example .env. Python 3.12 is the tested runtime. For scanned PDFs install Tesseract OCR with English language data and include it on PATH. Ordinary PDF text extraction and all demo modules work without OCR.

### Phase 1 local setup

Existing installation owners should keep their current database and skip the demo bootstrap. Stop writers and back up the database before the first launch of the updated API or CLI. For the default SQLite path, use a fresh backup filename each time.

~~~powershell
.\.venv\Scripts\python.exe -c "import sqlite3,uuid; src=sqlite3.connect('file:data/dataspec.db?mode=ro',uri=True); dst=sqlite3.connect('data/backup-'+uuid.uuid4().hex+'.db'); src.backup(dst); print(dst.execute('pragma integrity_check').fetchone())"
~~~

The API and CLI initialize the additive schema on startup. For PostgreSQL, take and test a native backup first. Protect backups and database files as sensitive data. Originals are stored byte-for-byte and may contain secrets. Use synthetic data.

Local development uses both DATASPEC_ENV=local and DATASPEC_LOCAL_PASSWORDS=1. Omit either to require 12–128 characters. Both policies require a letter and a decimal digit. Local mode allows 6–20 characters. Compose explicitly disables the relaxation. Use **Change password** in the application or run the trusted operator command below. The command prompts twice without echoing the password. All sessions for that account expire on reset. Existing passwords still work at login.

~~~powershell
.\.venv\Scripts\python.exe -m dataspec.cli reset-password demo_engineer
~~~

### Rebate Management

For a new installation run the following once after creating the owner. Skip this if Rebate Management already exists.

~~~powershell
.\.venv\Scripts\python.exe -m dataspec.cli rebate demo_engineer
~~~

1. Choose Rebate Management and preview requirements.md. In Knowledge assistant, select that document and ask how rebates are rounded.
2. Compare the two mapping workbooks. Expect a new memo field and changed rounding. Generate ETL tests from mapping_v2.xlsx. Review transform.sql as text.
3. Reconcile source.csv and target.csv on claim_id. Claim 102 differs, 104 is missing and 105 is unexpected.
4. Create an empty workspace. From Engineering workflows use the upload shortcut. Drop both workbooks from samples/rebate into Document library, choose Source-to-Target Mapping and a version, then click Upload Documents. Each result appears independently. Repeat with the same version for duplicates or change the version for independent records.
5. Archive one version and verify that it leaves the workflow choices. Restore it in the library. Use the library for explicit versions and categories. Direct workflow uploads default to version 1.

See [architecture and contracts](docs/ARCHITECTURE.md) and [gap matrix](docs/GAP_MATRIX.md).

## 2. Demo walkthrough
1. Sign in as demo_engineer. Open Document library and inspect mapping_v1.csv and mapping_v2.xlsx.
2. Knowledge assistant: ask "What is the business key customer_id?" Inspect cited source locations.
3. Engineering workflows → Mapping analyzer → mapping_v2.xlsx → Generate draft report. Job status: Jobs & reports → Refresh.
4. ETL test generator on mapping_v2.xlsx. Inspect NOT NULL, composite PK uniqueness, type convertibility, row count and warnings.
5. Change impact analyzer, reference mapping_v1.csv and updated mapping_v2.csv. Expected 1 added, 2 modified, 2 unchanged target fields.
6. Reconciliation, source_snapshot.csv and target_snapshot.csv, key customer_id. Expected 1 source-only, 1 target-only and 1 changed value.
7. SQL review assistant on customer_transform.sql. Review UNION, DISTINCT, wildcard projection and ORDER BY. Do not assume optimization without an execution plan.
8. Sign out, sign in as demo_reviewer, select the same workspace, open a pending report and approve or request changes. Authors cannot approve their own report. Export JSON, Word or PDF.
9. After changes are requested, return as engineer and prepare a revision. Select updated source documents or options; the revision links to the previous report.

## 3. Project structure
```
data-engineering-copilot/
├── dataspec/
│   ├── api.py              # REST endpoints, auth, reports, health and telemetry
│   ├── config.py           # environment configuration
│   ├── store.py            # relational schema and persistence
│   ├── security.py         # accounts, RBAC, token hashing, basic guardrails
│   ├── ingest.py           # PDF/DOCX/Excel/CSV/SQL parsing + OCR
│   ├── retrieval.py        # lexical/fuzzy rank fusion and optional dense retrieval
│   ├── gateway.py          # centralized optional LLM/embedding endpoint
│   ├── workflows.py        # mapping, tests, diff, SQL review, recon, docs
│   ├── service.py          # workflow orchestration, cache, jobs, review
│   ├── worker.py           # separate durable job consumer
│   ├── cli.py              # local accounts and scheduled ingestion
│   ├── mcp_server.py       # scoped read-only MCP tools
│   ├── mcp_client.py       # optional stdio MCP smoke client
│   └── web/                # original responsive HTML, CSS and JavaScript workspace
├── samples/                # synthetic demo documents, mapping & snapshots
├── tests/                  # deterministic regressions and optional browser smoke
├── docs/                   # architecture and gap implementation matrix
├── deploy/                 # monitoring examples
├── .github/workflows/ci.yml
├── Dockerfile
├── compose.yaml
├── .env.example
└── requirements*.txt
```

## 4. Enable a hosted LLM (optional)
Only use authorized documents. Setting a model URL, credential and model name does not send any content until explicit opt-in. Provider availability and costs must be checked with the provider.
```dotenv
DATASPEC_LLM_BASE_URL=<approved OpenAI-compatible base ending in /v1>
DATASPEC_LLM_API_KEY=<your own key>
DATASPEC_LLM_MODEL=<model id enabled for your account>
DATASPEC_EMBEDDING_MODEL=
DATASPEC_ALLOW_REMOTE_DOCUMENTS=1
```
Use an approved gateway/proxy API base if your organization has one. Configure an embedding model only if the endpoint supports /embeddings (some chat-only providers do not). Hosted commentary and citation validation are separate from deterministic SQL output. No external model was called for the local automated tests; provider contract is tested with mocks. Local retrieval is lexical and fuzzy, not true semantic search.

## 5. Automated folder ingestion
A trusted operator may schedule the idempotent CLI against a dedicated, approved folder. It uses project RBAC but trusts operating-system/database access of the operator.
```powershell
.\.venv\Scripts\python.exe -m dataspec.cli ingest-folder --project <project_id> --user demo_engineer --directory samples --revision 2
```
Find the project ID using the authenticated /api/projects endpoint. In Windows Task Scheduler invoke the command at the agreed interval, use the project folder as working directory and do not store API keys in task arguments. Cloud scheduling is not provisioned.

## 6. Container / PostgreSQL deployment template
Install Docker and Compose. Copy .env.example to .env. Set POSTGRES_PASSWORD to a strong URL-safe password (letters/numbers), then:
```shell
docker compose up --build -d
docker compose exec api python -m dataspec.cli demo
```
The API is bound to localhost; worker uses shared relational state. This is a reference deployment configuration, not a production-hardened AWS or Azure deployment. PostgreSQL and Docker were not run in the authoring environment. Use migrations/backups, private network, TLS, an external identity provider and a secrets manager before production. Do not expose the database to the public.

## 7. MCP (optional)
Install the optional enterprise dependencies:
```powershell
uv pip install -r requirements-enterprise.txt
```
Obtain a session token from POST /api/login using an authorized account; use the viewer role for read-only access. Configure DATASPEC_API_URL and DATASPEC_MCP_TOKEN via secure environment settings in your MCP host. Launch python -m dataspec.mcp_server over stdio. The server has only list-project, list-document, search-knowledge and list-report tools. It cannot submit jobs, approve reports or execute queries. For a smoke call run python -m dataspec.mcp_client. Sessions expire after 8 hours.

## 8. Tests and evaluation

See [Phase 1](docs/IMPLEMENTATION_PLAN.md) for the verification procedure and operational limits.
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
No provider keys needed. Unit and API tests cover mapping XLSX, change detection, test generation, reconciliation, static SQL rules, retrieval/citations, abstention, injection screening and redaction, project isolation, HITL, revision linkage, deduplication/cache, queue claim concurrency, API login/exports, scoped conversation and mock gateway validation. OCR test requires Tesseract and a TrueType font.
Optional UI smoke: install Playwright, run python -m playwright install chromium, then python -m tests.browser_smoke. It starts an ephemeral local server. On Windows set DATASPEC_CHROMIUM_PATH to a local Edge or Chrome executable to reuse it.

## 9. Monitoring
Health endpoint: /api/health. Request logs emit request ID, route, status and duration, not prompts or credentials. Set DATASPEC_METRICS_TOKEN to protect /metrics with a separate bearer credential and use the example Prometheus configuration and alert rules. These files are not a deployed monitoring stack.

See [architecture](docs/ARCHITECTURE.md), [gap status](docs/GAP_MATRIX.md) and [test results](test-results.txt). This project is for learning and evolving toward enterprise readiness; it is not an authorization to publish confidential client material.

## POC file copies

With DATASPEC_ENV=local and DATASPEC_COPY_UPLOADS=1, new SQLite uploads also create ordinary files under data/uploads/<workspace>/<category> beside the database. Existing files are never overwritten. Conflicting names get a version and document ID suffix. Keep .workspace-id in each directory to separate workspaces sharing a name. SQLite remains authoritative. Folder sync can import edits or renamed copies. Moving or deleting a copy never removes an indexed document. Archiving retains copies. Check the audit log for document.copy_failed if the filesystem is unavailable.

Local copies contain unredacted originals and inherit filesystem access, independent of application roles. Use synthetic data and restrict access to the data directory. Set DATASPEC_COPY_UPLOADS=0 and restart to stop future copying. This leaves existing files intact.

### Detect and process local files

With local SQLite copies enabled, DATASPEC_WATCH_UPLOADS=1 turns on monitoring while the API runs. Restart after changing environment settings. Set it to 0 for manual processing only. Use one local API instance. Folder importing trusts the person writing files to the local machine. Limit write access to trusted operators, as automatic imports use the workspace owner and become readable by workspace members.

1. Find your workspace under data/uploads. For example, put a new mapping workbook in data/uploads/Rebate Management/Mapping/. Keep .workspace-id in place. A new workspace folder appears on the next scan.
2. Put files directly inside the workspace for general documents or one level below it in a recognized category folder. Use the category names from the library or the aliases Mapping, PDM, BRD and SQL. The shared uploads root, unknown subfolders, deeper folders, links, hidden names and temporary names beginning with ~ are skipped. Local SQL and Python files are text only.
3. Automatic scans run about every 10 seconds and wait for two matching file observations. Open library, chat, overview and workflow pages refresh their choices every 10 seconds. Allow about 30 seconds plus parsing time.
4. For immediate processing, owners and engineers can open Document Library and click Sync Documents once copying is complete. The result reports the actual workspace folder, imported files, duplicates and errors. This retries failed files. Other users can see successfully indexed documents according to their workspace roles.
5. For each file, DEC checks the workspace, filename and SHA-256 against all stored versions, including archived documents. New content gets the next numeric revision. Previously indexed bytes are skipped. The scanner also recognizes DEC-generated version filenames. No local file is moved or deleted. Use the library to archive or restore records.
