# AI guardrails

```mermaid
flowchart LR
  I[Request or upload] --> A[Authorize workspace and validate type]
  A --> V[Select active source versions]
  V --> S[Screen and bound evidence]
  S --> G[Gateway request policy]
  G --> P[Pydantic and citation checks]
  P --> B[Bind SQL finding or mapping row]
  B --> D[Pending draft]
  P -->|invalid| R[Bounded retries]
  R --> F[Extractive response or deterministic fallback]
  S -->|no evidence| X[Abstain]
```

The knowledge graph accepts questions of 2 to 2000 characters. Service.submit validates modes and documents. Settings bounds DEC_RAG_K, DEC_CONTEXT_CHARS and DEC_PROMPT_CHARS. Gateway.invoke checks roles and length before transport. Gateway.validate rejects unknown citation IDs, malformed structures and credential exposure. output_policy checks duplicate references, numeric claims and lexical overlap. These checks can miss a contradiction using the same words.

```mermaid
flowchart TD
  U[Question and file content] --> N[Normalize and screen]
  T[Tool data] --> N
  N -->|unsafe| X[Exclude or deny]
  N -->|candidate| V[Recheck DB IDs and redact]
  V --> J[JSON user data]
  S[Server owned system instruction] --> G[Gateway]
  J --> G
  G --> C[Validate response independently]
```

dec/knowledge/prompts.py messages keeps instructions separate from evidence. SQL comments, worksheet cells, Azure text and MCP responses remain untrusted. Unicode normalization and pattern matching miss obfuscation, paraphrases and split payloads. Raw original uploads can still contain credentials. Do not upload secrets. Permissions are workspace-wide. There is no independent per-file ACL. Explicit historical requests can select active older revisions.

```mermaid
flowchart LR
  L[Planner proposal] --> A[Specialist allowlist]
  A --> B[Bind project and validate arguments]
  B --> C[Budget and duplicate checks]
  C --> M[Loopback MCP capability]
  M --> E[Registry permission and live membership]
  E --> R[Read-only handler and typed result]
  R --> V[Screen content and verify source IDs]
```

No model receives a command interpreter or SQL execution capability. Tool schemas reject extra fields. MCP permissions are enforced again by the server. DEC_AGENT_ITERATIONS and the tool, call, context, token and time budgets limit loops. Cooperative timeouts depend on transport behavior.

SQLGlot check_query rejects multiple statements, writes, incomplete projections and unsupported external calls. validate_identifiers compares names to parsed inputs and optional mapping metadata. semantic_checks highlights joins, filters, grain and null changes. Name matching cannot resolve every scope, catalog, type or UDF. A rewrite still needs independent result comparison and authorized Databricks plans and runtime metrics.

ETL scenarios must reference the original mapping row. Unsupported transformations require clarification and null draft SQL. Review business keys, grain, PDM compatibility and expected values with the requirement owner. Reconciliation causes remain hypotheses. Documentation uses deterministic extracts and mapping drafts. No generated query runs automatically.

