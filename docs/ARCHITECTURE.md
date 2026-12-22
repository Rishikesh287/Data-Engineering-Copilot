# DEC — Data Engineering Copilot — technical architecture

## Purpose and boundaries
An independent portfolio implementation inspired by the EDIS business capabilities, specializing in data engineering. No EDIS source, branding, instructor/customer datasets, API keys, Git history or environment were copied. All demo data is synthetic. Do not imply this has been deployed for a real client.

## Phase 4 investigation

The explicit workflow selects one of four specialist policies in [investigation.py](../dec/agents/investigation.py). A bounded action loop runs inside the relevant graph. The host validates structured JSON choices, injects workspace identity and opens the existing MCP entry point as a child process using the official SDK. The child calls the authenticated loopback API. The [tool registry](../dec/tools/registry.py) and [handlers](../dec/tools/handlers.py) enforce allowed names, schemas, current roles and project scope. Existing deterministic validation and human decision gates remain authoritative.

Temporary tool_grants store token digests with actor, project, agent and expiry. The agent_events table holds decision labels and bounded source references. Neither table is a prompt history. Only human-operated authenticated admin clients can request repository tools. The RCA graph keeps confirmed discrepancies separate from inferred causes.

See [Phase 4 diagrams and operational limits](PHASE4_CODE_WALKTHROUGH.md) and [the function reference](PHASE4_INTERVIEW_WALKTHROUGH.md).

## Phase 3 orchestration

The [parent graph](../dec/orchestration/parent_graph.py) uses workflow names from the authenticated service and records checkpoint references in a local SQLite file. The SQL, ETL and knowledge graphs share versioned prompt preparation, single-attempt invocation and schema checks. SQL and ETL keep their deterministic findings through provider failure. The parent stages reports in graph_drafts and publishes through the active job claim. The graph pauses for independent review while other jobs continue. The reviewer decision resumes the original workspace thread.

The application database owns reports, audit, job leases and graph_events. Checkpoint and application transactions are separate. In-flight child work may repeat after interruption. Report IDs are unique per job. The local saver assumes shared filesystem access between API and worker. See the [recovery sequence and diagrams](PHASE3_CODE_WALKTHROUGH.md).

## Logical architecture

```mermaid
flowchart TD
  UI[Browser workspace] --> API[Authenticated FastAPI]
  MCP[Read-only MCP server and stdio client] --> API
  ETL[Operator folder ingestion CLI] --> Service
  API --> Service[Project-scoped service]
  Azure[AzureRepos read-only Git Items] --> Service
  Inbox[Workspace folder] --> Service
  Service --> Parser[ingestion.parsers PDF DOCX TXT SQL PY CSV XLSX OCR]
  Service --> RAG[BM25 plus feature matching and rank fusion]
  Parser --> Vectors[Local sentence transformer and persistent Chroma]
  Vectors --> RAG
  RAG --> Gateway[Optional hosted chat and embeddings]
  Service --> Jobs[Durable leased job queue]
  Jobs --> Worker[One or more workers]
  Worker --> Parent[LangGraph parent and workflow subgraphs]
  Parent --> Checkpoints[(Local SQLite checkpoints)]
  Parent --> Engines[Mapping analysis, test generation, diff, SQL review, reconciliation, documentation]
  Parent --> Gateway
  Worker --> Reports[Pending report, review and revisions]
  Service --> DB[(SQLite local or PostgreSQL shared)]
  Reports --> DB
  API --> Metrics[Logs, health, protected metrics]
```

## Roles
| Role | Read | Upload/run workflows | Review other authors | Grant members |
|---|---|---|---|---|
| Owner | Yes | Yes | Yes | Yes |
| Engineer | Yes | Yes | No | No |
| Reviewer | Yes | No | Yes | No |
| Viewer | Yes | No | No | No |

Each project has its own membership, documents, knowledge chunks, conversations, tasks, cache and reports. Application-level authorization is enforced before reads and writes. The database is not accessible to ordinary end users. The CLI is a trusted operator interface, not a delegated business-user service.

## Data engineering and AI flows
1. Upload or scheduled folder ingestion. Validate extension/size, parse content, normalize tabular headers, detect mapping schema, redact recognizable credentials, split into chunks, atomically deduplicate/publish. New uploads store the original in artifacts and parsed data in documents. Legacy rows can lack originals. Access to the database and its backups includes the unredacted originals.
2. Document Chat retrieves project-specific chunks. Local BM25 and character-trigram similarity use reciprocal rank fusion; character matching is not semantic embeddings. Local embeddings use a workspace and model scoped Chroma collection. Relational metadata selects eligible chunk IDs and versions before fusion. Compatible hosted embeddings remain optional. A gateway sends only selected context with instructions isolated. Citation IDs are validated, and failed provider output falls back to extractive excerpts. Citation ID validity is not proof of factual correctness.
3. Mapping and validation workflows are deterministic and safe-by-default. Spark SQL strings use validated identifiers and allowed data types; SQL is advisory, never executed. Hosted mode can add separately identified, evidence-cited commentary.
4. A shared job table claims work transactionally; expired leases can be reclaimed up to three attempts. Worker commits result and completed status in one transaction. Report cache is per project and immutable input/version/model configuration scoped with TTL. AI reviews bypass reuse so new retrieval results and provider recovery take effect immediately.
5. A distinct reviewer approves or requests changes. The report author can submit a linked revision with revised sources/options. Feedback is persisted; it does not automatically change deterministic transformation rules. Report status is included in JSON, PDF and Word exports.

## Integration choices
- REST: UI/API boundary, auth bearer token, rate limits, request-ID log correlation.
- MCP uses stdio and the loopback API with an authenticated login or a short-lived scoped grant. No automatic approval or SQL execution.
- LLM: LangChain Groq or OpenAI-compatible configurable base URL, optional embeddings; route through an approved proxy/gateway by configuration. No remote document transfer unless explicitly enabled. No provider cost or model availability claims.
- ETL: trusted CLI scans a dedicated folder idempotently; schedule using Task Scheduler, cron, ADF custom execution or a job runner. File collection is not a provisioned cloud ETL service.
- Data layer: SQLite WAL for local; optional PostgreSQL for shared deployment (not verified here).
- Deployment: Docker and Compose configuration provided; production requires private network, TLS, DB encryption/backup, managed secrets, identity integration, runtime and load testing.
- Monitoring: structured request logs, health checks, scoped metrics and optional protected Prometheus aggregate queue metrics. Alert rules included; dashboards, paging, trace propagation and infra deployment pending.

## Architectural trade-offs
A deterministic mapping engine is less flexible than an LLM but gives reproducible and reviewable checks. LLM is used for grounded chat and explicit AI review of SQL, mapping and ambiguous ETL rules; no autonomous execution. A simple relational cache/queue avoids deploying Redis for learning. PostgreSQL shared state removes process-local queue dependence but requires migrations, backup/restore and load validation. Later use a dedicated vector search service, external object storage, queue and identity provider as scale dictates.

## Azure / Databricks target (design only)
- Entra ID / managed identity, Key Vault, private networking;
- ADLS Gen2 for versioned originals;
- Azure Database for PostgreSQL for app state and queue (or Service Bus);
- Azure Container Apps/API + worker;
- Azure Databricks Vector Search or Azure AI Search for enterprise indexing;
- approved Azure OpenAI / Databricks model endpoint behind an AI gateway;
- App Insights/OpenTelemetry, Azure Monitor, Azure DevOps and private MCP connectors.
No Azure resources are created by this project.

## Phase 5 policy and measurement

The [Phase 5 guide](PHASE5_CODE_WALKTHROUGH.md) follows enforcement through existing LangGraph nodes, the gateway and MCP handlers. Policy summaries use execution IDs to correlate with graph events. Evaluation runs share only their report and audit entry with the owner workspace. Synthetic inputs and workflow state stay in a temporary store.
