# DEC Phase 4 gap matrix

This matrix differentiates code implemented, local verification and cloud work. It is not a production-readiness or certification claim.

| Original gap / enhancement | Current implementation | Remaining work |
|---|---|---|
| LangGraph | Deterministic parent router, SQL, ETL and knowledge child graphs, shared retry edges | Test concurrency, large batches and cross-version checkpoints |
| Recovery and approval | Local SQLite saver, staged drafts, claim guards and independent interrupt/resume | Shared enterprise saver, coordinated backup and retention, replay drills |
| Graph observability | Workspace-scoped node duration, validation failures, retries and reported usage | Retention controls, long-term aggregation and load testing |
| Profiles | Offline by default, compatible endpoint allowlist in ENTERPRISE_LOCAL, graph tracing disabled | Organization-managed settings, egress enforcement and authorized provider verification |
| Phase 3 verification | 47 passes, one OCR skip, browser smoke, offline encoder fixture and mock providers | Trained semantic benchmark, live integrations and production operations |
| Excel mappings | CSV/XLSX header validation, canonical aliases, mapping report and SQL test generation | Validate real PDM templates, complex mappings and formulas |
| Data reconciliation | Key-based CSV/XLSX snapshots, missing keys, duplicates, mismatches | Databricks/Snowflake connection, tolerance and numerical type handling; secure live comparison |
| Scanned document OCR | Tesseract English OCR on pages with little extracted text | Multilingual OCR, layout/table fidelity, image-only file support and OCR quality benchmark |
| Department-level RBAC | Project membership roles and independent report review | SSO/Entra ID groups, SCIM, revocation UX, row/field policies, encryption, retention and permanent purge and threat model |
| Prompt injection / PII safeguards | Heuristic injection screen, recognizable credential redaction, no-evidence handling, output citation checks, no tool execution by LLM | Comprehensive adversarial eval, DLP, contextual injection defense, claim-level verification, privacy/vendor reviews |
| AI evaluation | Synthetic tests for retrieval, refusal, citation checks and access isolation; optional OCR and report exports in unittest suite | Curated realistic data-engineering golden questions and hosted model evaluation, precision/recall and semantic faithfulness, load/cost measurement |
| MCP client/server | Official SDK over local stdio, 27 read-only tools, schema matching, authenticated API, scoped grants and audit | External client interoperability, high-concurrency testing and production service identity |
| Specialized investigations | SQL, ETL, knowledge and reconciliation policies with bounded JSON actions and validated responses | Measure tool choice quality, context cost and real provider reliability |
| Root cause analysis | Confirmed snapshot differences, signed numeric deltas, cited hypotheses and guarded query drafts | Validate causes with data owners and execution evidence |
| Phase 4 checks | 57 passed, one OCR skip. Real stdio discovery and all 27 tool invocations with synthetic data. Headless Edge passed. | Hosted model decisions, Azure DevOps and Databricks model serving remain unverified |
| LLM gateway | LangChain Groq and compatible gateway, versioned prompts, Pydantic validation, configurable bounded retries, explicit remote opt-in | Configure and verify actual approved provider/proxy, fallback routing/budgets/circuit breakers |
| Hybrid search | Local sentence-transformers, persistent Chroma, BM25 fusion, category and revision filters | Evaluate domain recall, multi-process storage and model upgrades |
| AI advisories | Static findings and ambiguous mapping rules with cited SQL proposals and ETL scenarios | Validate business semantics, runtime costs and live provider behavior |
| Automated ETL | Workspace scans plus trusted folder ingestion command, deduplication; operational scheduling example | Authorize connectors, queue ingestion, cloud scheduler provisioning, DLQ and end-to-end monitoring |
| Shared queue and cache | Persistent leases and scoped DB TTL cache; PostgreSQL adapter/compose | Test actual PostgreSQL multi-replica execution, queue expiry/retry policies, migrations/backups, production load. No Redis included |
| Docker/cloud deployment | Container and Compose stack plus CI, Azure target blueprint | Run image and PostgreSQL stack, vulnerability remediation, actual cloud deploy, TLS, network, secrets, DR |
| Observability | Request IDs, logs, health, protected Prometheus job aggregates, example alerts | Deploy monitoring/alert receiver, distributed traces, latency/token histograms and dashboards |
| Report quality | Mapping diff, documentation drafts, test SQL, static review, independent approval and feedback/linked revision | Specific domain rules, semantic change analysis, execution-based validation; reviewer feedback requires author to update inputs |
| Conversation | Scoped persisted conversations, simple follow-up enrichment and New chat | Advanced multi-turn intent routing, history browser, general chat, streaming, retrieval tuning |
| Report export | JSON, Word and basic PDF export | Rich PDF layout, Unicode fonts and very large export testing |
| Workspace storage | Original bytes, metadata, scan, versions, archive, backup and reprocessing | Legacy originals require re-upload. OS and database permissions protect originals. No at-rest encryption layer, malware scanner, recursive scan or automated purge. |
| Azure Repos | Read-only SQL retrieval, commit provenance, probe, paging and local sample mode | Live service verification pending. One workspace and repository per configured scope. Identical basenames share a version family. |
| SQL Optimizer | SQLGlot Databricks parsing, statement and CTE ranges, static checks, mapping-backed types and conditional suggestions | Pattern and alias resolution can misclassify nested scopes and unsupported syntax. Up to 40 examples per rule per file. No runtime statistics or execution. |
| Local credentials | Configurable creation policy, existing hashes preserved, CLI reset and self-service change | Strong policy, TLS, enterprise identity, key management and MFA are deployment concerns. |
| Test coverage | Python regression suite and Edge smoke completed, 260-CTE synthetic script parsed | Scanned PDF test skipped locally due to missing Tesseract. Live Azure, hosted model, Docker, PostgreSQL unverified in this run. |
| AI guardrails | Scoped evidence, bounded prompts, Pydantic outputs, advisory SQL and clarification checks | Pattern evasion, factual entailment, per-file ACLs and full semantic analysis remain open. |
| AI evaluation | Owner dashboard, local traces and synthetic rules, mock AI and agent comparisons | Small golden sample. No live model, human calibration or measured Databricks performance. |
