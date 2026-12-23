# DEC — Data Engineering Copilot

**Your intelligent companion for everyday data engineering.**

## Local documentation

Install uv and run these commands from the repository root. The first command
installs Python if needed. The second fetches the docs dependencies into an
isolated environment and starts MkDocs Material.

```powershell
uv python install 3.12
uv run --no-project --isolated --python 3.12 --with-requirements requirements-docs.txt mkdocs serve
```

Open [the local docs](http://127.0.0.1:8000/) and stop with Ctrl+C. No DEC
installation, API, worker, database, credentials or workspace is required.
Replace `serve` with `build --strict` to check links and generate `site/`.

Keep the server on loopback. The site and search index include this README,
the synthetic migration example and the Markdown guides named in `mkdocs.yml`.
Keep private content out of these files. Source links open GitHub.
Material loads Mermaid from `unpkg.com` in the browser, so diagrams need
access to that CDN.

## Application overview

See the [Windows PowerShell command guide](docs/RUN_COMMANDS.md) for daily startup, first-time setup, accounts, LLM and MCP configuration, evaluation, Docker and troubleshooting.

See the [Git command guide](docs/GIT_COMMANDS.md) for staging, committing, pushing to GitHub and resolving common Git issues.

DEC is a Phase 5 reference application for reading specifications, generating draft Spark SQL tests, comparing mappings, reconciling extracts, and reviewing Databricks SQL. Local knowledge answers quote indexed evidence. The application never runs document code or generated SQL. Use fictional or authorized nonsensitive files only. This independent implementation credits the EDIS learning case for inspiration.

## Phase 5 evaluation and governance

After setup, run `uv run --no-sync python -m dec.evaluation.runner` or open **AI Evaluation & Governance** as a workspace owner. The offline benchmark exercises fictional Rebate Management data with local rules and scripted model responses. Owners can inspect run history, thresholds, failures and recent policy events. Hosted inference stays disabled by default.

See the [implementation guide](docs/PHASE5_CODE_WALKTHROUGH.md), [guardrails](docs/AI_GUARDRAILS.md), [metrics and limitations](docs/AI_EVALUATION_FRAMEWORK.md) and [restore procedure](docs/SECURITY_AND_GOVERNANCE.md).

## Phase 4 investigation and MCP

Read the [Phase 4 code walkthrough](docs/PHASE4_CODE_WALKTHROUGH.md) and [interview guide](docs/PHASE4_INTERVIEW_WALKTHROUGH.md). The existing SQL, ETL and knowledge graphs support bounded tool selection. Reconciliation compares snapshots first and can add cited hypotheses and draft diagnostic queries. DEC has no automatic SQL executor.

After installing the requirements in the Python 3.12 environment, run the local smoke test from the repository root. It creates an isolated API and MCP stdio subprocess, with no hosted model or user credentials required.

```powershell
uv run --no-sync python -m unittest tests.test_phase4_mcp.LiveMCP.test_live_stdio -v
uv run --no-sync python -m unittest tests.test_phase4_mcp.LiveMCP.test_every_registered_contract -v
```

For the browser, enable `DEC_MCP_ENABLED=1` and set `DEC_API_URL` to the matching local loopback API. Restart the API and any worker. Use Connections to test MCP discovery. Agentic investigation becomes selectable after both the MCP and model checks succeed for the current workspace. Leave remote transfer disabled for MCP-only use. See the walkthrough for profile controls and the approved Databricks model-serving option.

## Phase 3 foundations

Follow the [LangGraph code walkthrough](docs/PHASE3_CODE_WALKTHROUGH.md) or the [function-by-function interview guide](docs/PHASE3_INTERVIEW_WALKTHROUGH.md). The parent graph coordinates SQL optimization, ETL test generation and knowledge retrieval. Report jobs pause for independent review after the worker publishes a pending draft. Jobs & Reports shows node timings, validation failures, usage and retry counts. A failed job can be resumed by its author while attempts remain.

After the Windows setup below, use `uv run --no-sync python -m dec.cli rebate admin --phase3` with an existing owner to create a separate synthetic demonstration workspace. Run `uv run --no-sync python -m unittest tests.test_phase3 -v` for the isolated graph tests.

`DEC_PROFILE=PERSONAL_DEMO` supports the synthetic exercise. For `ENTERPRISE_LOCAL`, keep `DEC_ALLOW_REMOTE_DOCUMENTS=0` for offline use. An administrator can configure a compatible approved endpoint using matching `DEC_APPROVED_LLM_ENDPOINT` and `DEC_LLM_BASE_URL` before explicit opt-in. No hosted provider is necessary. Use the same protected workspace root for API and worker. Include `checkpoints/graphs.sqlite` in local recovery plans alongside the relational database.

## Phase 2 foundations

Read the [code walkthrough](docs/PHASE2_CODE_WALKTHROUGH.md). Run the synthetic SQL demonstration with `uv run --no-sync python -m unittest tests.test_phase2.PhaseTwo.test_sql_advisory -v` after setup. It uses an injected mock and temporary SQLite database.

For local semantic retrieval set `DEC_LOCAL_MODEL` to a trusted, complete local sentence-transformers directory, restart and select Library > Details > Reindex for existing versions. New uploads index automatically. With no model configured, lexical retrieval remains available.

For an authorized synthetic rebate demo use a separate database and workspace root. Set `DEC_LLM_PROVIDER=groq`, a supported `DEC_LLM_MODEL`, a private `DEC_LLM_API_KEY` and `DEC_ALLOW_REMOTE_DOCUMENTS=1`. Leave the base URL blank for Groq defaults. Restart and use Connections > Test LLM connection. Opt-in applies across the installation, including chat. Select AI-enhanced on SQL Optimizer or ETL Test Generator to request an advisory. The compatible provider retains the previous endpoint settings.

## Run on Windows

Run in PowerShell from the project root. Python 3.12 and uv are required.

```powershell
uv python install 3.12
if (!(Test-Path .venv)) { uv venv --python 3.12 }
uv pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
.\.venv\Scripts\python.exe -m uvicorn dec.api:app --host 127.0.0.1 --port 8080
```

Open [DEC](http://127.0.0.1:8080), [health](http://127.0.0.1:8080/api/health) or [Swagger](http://127.0.0.1:8080/docs). Stop a foreground server with Ctrl+C. In VS Code, open this folder, select `.venv\Scripts\python.exe` using Python Select Interpreter and run **DEC local** with F5 using the Python Debugger extension. Run only one instance on 8080.

Existing installations use the existing accounts. **Only on a fresh database**, run the following before starting the server. The first command prints one-time demo passwords. Keep them private.

```powershell
.\.venv\Scripts\python.exe -m dec.cli demo
.\.venv\Scripts\python.exe -m dec.cli rebate demo_engineer
```

To seed only the synthetic Rebate Management workspace for an existing owner, use `python -m dec.cli rebate admin` with the project interpreter. Repeating the command returns the existing workspace. Its 11 documents include two generated Excel versions, requirements, data model, SQL, PySpark, rules and two snapshots. The original retail demo still reads the seven files in `samples/`.

## Upgrade and backup

1. Stop previous API and worker processes. Protect the entire data directory and .env with OS permissions. Take a consistent database backup using SQLite backup or a PostgreSQL dump. The first initialization of a legacy SQLite database also creates an integrity-checked `backups/legacy-*.db` alongside it. Retain any existing filesystem originals separately.
2. Replace `DATASPEC_` with `DEC_` in .env, shell secrets, scheduled jobs and deployment variables. Keep the exact database value, including `data/dataspec.db`. Switch `dataspec.api:app` to `dec.api:app` and `python -m dataspec.<module>` to `python -m dec.<module>`. Replace metric names and scrape job prefixes with `dec_` and `dec`. Sign in again in the browser.
3. Run the setup commands above. The additive `artifacts` table stores new original bytes, metadata and archive state. Older documents keep their IDs and parsed content. Upload the same filename and bytes to attach a missing original. Historical uploader and size are unknown until then. Existing hashes remain valid even for passwords outside the new creation policy.
4. For rollback, stop processes and point a separate copy of the older code and configuration at a restored copy of the snapshot. Preserve the newer database for reconciliation. An older reader ignores archive state.
5. The frontend now lives in top-level `web/`. Move any existing `data/workspaces/` inboxes to top-level `workspaces/` while the application is stopped, or configure `DEC_WORKSPACE_ROOT` to retain a custom location. Keep the database and backups under `data/`. Run `./scripts/start.ps1` in PowerShell for a foreground server. Existing API, CLI, worker and MCP entry commands remain valid.

## Administration

```powershell
.\.venv\Scripts\python.exe -m dec.cli create-user analyst
.\.venv\Scripts\python.exe -m dec.cli reset-password admin
.\.venv\Scripts\python.exe -m dec.cli ingest-folder --project <workspace-id> --user admin --directory <trusted-directory> --revision 2
```

Use an interactive, trusted terminal for password prompts. Reset revokes that account's sessions and keeps its ID. Access & Audit also offers authenticated password change. New local passwords use 6–20 characters with an ASCII letter and digit. For stronger deployments, for example, set `DEC_PASSWORD_MIN=14`, `DEC_PASSWORD_MAX=128` and `DEC_PASSWORD_STRONG=1` for mixed case and a special character. Apply settings consistently to API, CLI and workers.

`DEC_WORKSPACE_ROOT` defaults to the project’s top-level workspaces directory with the standard database path. Each project gets `<id>/uploads`, `processed`, `failed` and `reports`. Scan also reads legacy `documents` without moving originals. Reports and processing results remain in the database. The folder displayed on Document Ingestion is on the **server**. Limit filesystem access to trusted operators. Browser uploads are retained inside the database. Scanning is nonrecursive. Unchanged filename and SHA-256 pairs are skipped per workspace. Archive hides a version from new use and retains originals and existing reports.

## Connections and optional components

- Azure DevOps opens in local sample mode. Live access requires an owner, `DEC_AZURE_SCOPE=<workspace-id>/<organization>/<project>/<repository>` and `DEC_AZURE_PAT` supplied through a protected server environment. Use a dedicated read-only credential scoped to the approved repository. Get the ID from `GET /api/projects`. Choose branch and path in Connections, test and then import. The owner can choose any branch and SQL path in that repository. Imports are visible to project members. See Microsoft's [Git Items list](https://learn.microsoft.com/en-us/rest/api/azure/devops/git/items/list?view=azure-devops-rest-7.1) and [download](https://learn.microsoft.com/en-us/rest/api/azure/devops/git/items/get?view=azure-devops-rest-7.1) contracts.
- `DEC_ALLOW_REMOTE_DOCUMENTS=0` keeps model transfer off. Only for approved data, set it to 1 and configure `DEC_LLM_BASE_URL`, `DEC_LLM_API_KEY`, `DEC_LLM_MODEL` and optionally `DEC_EMBEDDING_MODEL`. This opt-in affects all workspaces. No new provider is required.
- Optional enterprise packages install with `uv pip install -r requirements-enterprise.txt`. For an operator-run stdio MCP client, enable MCP on DEC and supply `DEC_API_URL` and `DEC_MCP_TOKEN` in the process environment, then run `python -m dec.mcp_client` or configure `python -m dec.mcp_server`. Use a scoped temporary login token. The registry includes 27 read-only tools. See the Phase 4 walkthrough for supported inputs and structured results.
- `DEC_INLINE_WORKER=0` requires a separate `python -m dec.worker` with the same database. Compose provides a PostgreSQL template. Set `POSTGRES_PASSWORD` privately before `docker compose up --build`. Protect `/metrics` with `DEC_METRICS_TOKEN` and mount the corresponding secret for Prometheus. See `deploy/`.

## Verification and learning

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
uv pip install -r requirements-dev.txt
$env:DEC_CHROMIUM_PATH='C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
.\.venv\Scripts\python.exe -m tests.browser_smoke
```

Scanned PDFs require English Tesseract on PATH. The OCR regression also needs DejaVuSans.ttf. Browser smoke runs on a temporary database and port 8765.

See [architecture](docs/ARCHITECTURE.md), [code walkthrough](docs/PHASE1_CODE_WALKTHROUGH.md), [migration inventory and acceptance checklist](docs/PHASE1_DELIVERY.md), [gaps](docs/GAP_MATRIX.md) and [roadmap](docs/IMPLEMENTATION_ROADMAP.md).
