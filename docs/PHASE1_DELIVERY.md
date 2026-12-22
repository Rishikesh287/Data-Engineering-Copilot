# DEC Phase 1 delivery and acceptance

## Scope and change inventory

The [Windows guide](../README.md) covers startup, VS Code, migration, backups and rollback. The current checkout uses the following layout.

```text
data-engineering-copilot/
  dec/
    __init__.py  cli.py  mcp_client.py  mcp_server.py
    api/                __init__.py
    core/               config.py  security.py
    models/             __init__.py
    services/           service.py  rebate.py
    repositories/       store.py
    ingestion/          file_upload.py  folder_scanner.py  ingestion_service.py
      parsers/          __init__.py
    workflows/
      mapping_analyzer/  etl_test_generator/  sql_optimizer/
      change_impact/     reconciliation/      documentation/
    integrations/       gateway.py  azure_devops/
    knowledge/          retrieval.py
    worker/             __main__.py
  web/                  index.html  app.js  workspace.js  style.css  dec.svg
  workspaces/           <workspace-id>/documents/
  scripts/              start.ps1
  data/                 database, protected backups and logs
  docs/                 ARCHITECTURE.md  PHASE1_CODE_WALKTHROUGH.md  GAP_MATRIX.md
                        IMPLEMENTATION_ROADMAP.md  PHASE1_DELIVERY.md
  tests/                test_dec.py  test_phase1.py  browser_smoke.py
  samples/  deploy/  .github/  .vscode/
  .env.example  .gitignore  .dockerignore  Dockerfile  compose.yaml  pyproject.toml
  requirements.txt  requirements-dev.txt  requirements-enterprise.txt  README.md
```

| Area | File changes |
|---|---|
| Package migration | Moved dataspec to dec. Updated package initializer, api, cli, config, security, service, store, retrieval, worker, mcp_client and mcp_server. Added models and rebate. |
| Split modules | ingest.py became ingestion/parsers and ingestion/ingestion_service.py. Moved gateway.py to integrations and added azure_devops. Split workflows.py into dispatch, mapping, sql, comparison and documents. Added subpackage initializers. |
| Interface | Migrated index.html, style.css and app.js. Added workspace.js and dec.svg. |
| Setup | Added pyproject.toml and .vscode/launch.json. Updated .env.example, ignored local .env, .gitignore, requirements.txt, Dockerfile, compose.yaml, CI, Prometheus example and renamed alert file. |
| Verification | Renamed test_dataspec.py to test_dec.py and adjusted imports, fixture password lengths and metric names. Updated browser_smoke.py and test-results.txt. Added test_phase1.py. |
| Documentation | Reworked README, architecture and gap matrix. Added this inventory, code walkthrough and implementation roadmap. |
| Unchanged inputs | Seven retail samples, enterprise and developer requirements and tests package initializer. Rebate documents are generated in memory by rebate.py. |

## Decisions and migration evidence

The previous service already handled authenticated reports, retrieval, cache, leases, review and exports. The new ingestion layer and engines retain those paths. FastAPI dependencies enforce authentication. Library supplies the common document lifecycle. The parser registry, adapters and workflow dispatcher isolate format and engine choices. Browser templates produce independent use-case forms without a frontend framework migration.

SQLite received an additive artifacts table. Local pre-upgrade files are `data/backups/pre-dec/snapshot.db` and `data/backups/pre-dec/env.bak`. They contain sensitive data and must stay out of source control. Snapshot integrity and post-upgrade integrity returned ok. Row comparisons preserved both users including password hashes, project and membership records, seven documents, chunks, conversation history and nine prior audit entries. The source database had zero jobs and reports. A separate populated legacy fixture verified report access after upgrade. The new Rebate Management workspace contains 11 parsed documents. Only its owner has access initially.

## Results

- Python 3.12.12, uv 0.10.12, SQLGlot 30.41.0. [Unit and integration log](../test-results.txt) records 27 tests, 26 passes and one optional scanned-PDF skip. The installed FastAPI test client warns about future httpx support.
- Headless Edge with Playwright passed login, multi-file upload, SQL input selection, opening a SQL recommendation, ETL report creation, knowledge search and mobile width. It used a temporary database.
- Ruff lint passed. Local API, health, Swagger schema and static assets responded. The unauthenticated project list returned 401.
- Integration verification used mocks and synthetic files. Live Azure, providers, MCP transport, Docker, PostgreSQL, Spark execution and OCR remain unverified in this run.

## Manual acceptance checklist

Use a disposable workspace for edits and permission tests.

- [ ] Sign in with an existing credential. Select the retail workspace and preview an older document. Confirm the owner and reviewer roles.
- [ ] Create two identically named workspaces. Verify distinct folder IDs and independent document lists.
- [ ] Drop a CSV and SQL file onto Document Ingestion. Search the library by filename and filter by category. Verify metadata and preview.
- [ ] Copy a file into the displayed inbox. Scan twice. Expect a duplicate on the second scan. Change the contents and confirm a new version. Try an unsupported file and a malformed workbook.
- [ ] Reprocess a retained file. Archive a disposable version as owner and verify that it disappears from selection and evidence search.
- [ ] In the synthetic Rebate workspace, analyze rebate_mapping.xlsx revision 2. Check source and target types, keys and row references. Generate ETL checks and inspect the unsupported tier rule.
- [ ] Compare revision 1 to 2. Expect currency added and region modified. Reconcile source.csv and target.csv on rebate_id. Expect one source-only key, one target-only key and two changed common keys.
- [ ] Review both SQL files together. Inspect monthly.sql CTE references, category, line number, conditional advice, runtime caveats and formatted preview. Disable a check and compare the result.
- [ ] Test Connections in local sample mode, import /rebates.sql and confirm SQL Optimizer eligibility. No Azure credential is required.
- [ ] Ask a business question about rebate_id. Check source excerpts. Run Document Analysis and Documentation Assistant on a specification.
- [ ] Grant a separate test reviewer access to a disposable workspace. Submit a draft, request changes independently, submit a linked revision, approve and export JSON, Word and PDF. Check the audit log.
- [ ] Test password validation with a disposable user. Confirm a reset invalidates prior sessions. Check narrow screens and keyboard navigation.
