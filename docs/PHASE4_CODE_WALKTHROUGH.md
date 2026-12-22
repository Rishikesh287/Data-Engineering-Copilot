# DEC Phase 4 code walkthrough

Use this guide to trace one investigation from the browser to a tool and back to a reviewed report. The [interview guide](PHASE4_INTERVIEW_WALKTHROUGH.md) explains the individual functions and alternatives. The [Phase 3 walkthrough](PHASE3_CODE_WALKTHROUGH.md) covers checkpoints, job leases and review.

## Run a real MCP smoke test

From the repository root, use a Python 3.12 virtual environment. This first test needs no API key, production account, running server or downloaded embedding model.

```powershell
uv pip install -r requirements.txt
uv run --no-sync python -m unittest tests.test_phase4_mcp.LiveMCP.test_live_stdio -v
uv run --no-sync python -m unittest tests.test_phase4_mcp.LiveMCP.test_every_registered_contract -v
```

[LiveMCP](../tests/test_phase4_mcp.py) binds a temporary loopback port, creates an isolated SQLite database with synthetic users, starts Uvicorn and launches a separate Python process over stdio. The client initializes the MCP session, discovers schemas and calls actual tools. The first test also tries a foreign workspace, malformed input and a tool outside an agent grant. The second invokes every registered contract. Azure repository responses come from the connector's sample mode.

To exercise all four specialists with real MCP and scripted model decisions, run the following command.

```powershell
uv run --no-sync python -m unittest tests.test_phase4_mcp.LiveMCP.test_live_agents_mock_model -v
```

## Use the application

1. Enable `DEC_MCP_ENABLED=1` in the private configuration. Set `DEC_API_URL=http://127.0.0.1:8080` to match the API. Only local HTTP loopback addresses are accepted for the bridge. Restart both API and separate workers after changes.
2. Keep `DEC_ALLOW_REMOTE_DOCUMENTS=0` for the MCP-only exercise. Optionally create the synthetic workspace with `uv run --no-sync python -m dec.cli rebate admin --phase3` using an existing owner.
3. Start `uv run --no-sync python -m uvicorn dec.api:app --host 127.0.0.1 --port 8080`. Sign in, select a workspace and open Connections. Test MCP connection performs discovery and a scoped list_documents call. Expand tool names to see descriptions and permissions.
4. Only in an authorized environment, configure the model and explicit opt-in described in [README](../README.md). Run Test LLM connection. It uses a synthetic rebate fact. Agentic investigation appears after both tests succeed for the current workspace session. A workspace change resets the checks. A provider may still become unavailable later.
5. Choose SQL Optimizer, ETL Test Generator, Reconciliation or Knowledge Assistant. Select the desired mode. In Jobs & Reports, expand the execution for timing, tool names, result counts, source IDs, limits and response status. A chat investigation appears alongside its answer.
6. For a separate command-line client, supply a current DEC login token as `DEC_MCP_TOKEN` in the local process environment and run `uv run --no-sync python -m dec.mcp_client`. This explicit token is for a human-operated client. The built-in agent obtains its own temporary scoped grant. Never put tokens in a prompt or commit them.

## 1. Agent architecture

```mermaid
flowchart TD
  Browser --> Parent[Existing LangGraph parent]
  Parent --> Router{Selected workflow}
  Router --> SQL[SQL optimization]
  Router --> ETL[ETL tests]
  Router --> Knowledge[Knowledge]
  Router --> RCA[Reconciliation]
  SQL --> Mode
  ETL --> Mode
  Knowledge --> Mode
  RCA --> Mode
  Mode{Selected mode} -->|rules| Local[Deterministic result]
  Mode -->|AI| Generate[Structured generation]
  Mode -->|agent| Investigate[Specialist tool loop]
  Investigate --> Generate
  Generate --> Validate[Existing validators]
  Validate --> Output[Chat or pending report]
  Local --> Output
```

[route](../dec/orchestration/router.py) selects a subgraph from the explicit request. [Shared inference](../dec/orchestration/subgraphs/shared.py#L21) adds an investigate node for agent mode. [SPECIALISTS](../dec/agents/investigation.py) supplies task instructions and [POLICIES](../dec/tools/registry.py) limits the tools each specialist can request. They share one loop and never delegate to a supervisor model. Ordinary AI mode retains the Phase 3 generation path. Rule mode runs deterministic logic and local excerpts.

## 2. MCP host, client and server

```mermaid
sequenceDiagram
  participant H as DEC host
  participant C as SDK ClientSession
  participant S as DEC stdio server
  participant A as Local DEC API
  participant D as Workspace services
  H->>A: Create scoped grant in shared store
  H->>C: Start fixed Python child
  C->>S: initialize and tools/list
  S-->>C: Tool names and JSON schemas
  H->>C: Validated tool request
  C->>S: tools/call over stdio
  S->>A: Authenticated loopback POST
  A->>D: Verify membership and invoke handler
  D-->>A: Bounded result
  A-->>S: Structured JSON
  S-->>C: MCP structuredContent
  C-->>H: Validated Result
  H->>H: Close session and revoke grant
```

The application hosts [connect](../dec/mcp_client.py#L57). Its SDK client launches only `python -m dec.mcp_server`. [The server](../dec/mcp_server.py) uses the official low-level SDK to advertise registry schemas and call the authenticated DEC API. The stdio hop speaks MCP. The local HTTP hop reuses application authorization. The server has no direct database connection and receives no model or repository key from the host.

## 3. Discovery and invocation

```mermaid
flowchart LR
  Registry --> Discover[Advertise Pydantic schemas]
  Discover --> Match[Check local schema equality]
  Match --> Allow[Intersect with agent policy]
  Allow --> Validate[Validate arguments and inject workspace]
  Validate --> MCP[Invoke via SDK]
  MCP --> Auth[Recheck grant and role]
  Auth --> Handler --> Result[Validate structured response]
  Result --> Refill[Resolve source IDs from database]
```

[Tool](../dec/tools/registry.py) is an immutable description with name, purpose, models, scope, required permission, timeout and read classification. Individual argument contracts reject unexpected fields. Every tool returns a shared Result envelope containing up to 20 item dictionaries, eight typed source references and a truncation flag. The item fields vary by tool. Page controls are available on Browse and Document. [bounded](../dec/tools/handlers.py#L23) screens values and caps serialized rows. The API audits successful reads and rejected handler calls without storing arguments.

| Area | Tools | Result |
|---|---|---|
| Workspace | list_projects, list_documents, list_reports, get_document_metadata, get_document_content | Membership-scoped IDs, metadata, version labels and selected passages |
| Knowledge | search_knowledge, retrieve_mapping_rows, retrieve_business_rules, retrieve_sql_best_practices | Local hybrid matches, sheet and row evidence |
| SQL | parse_sql, analyze_cte_dependencies, run_sql_review_rules, retrieve_schema_metadata, search_sql_best_practices, validate_sql_syntax, analyze_supplied_execution_plan | Sections, dependencies, rule findings, schema passages, query checks and plan markers |
| ETL | analyze_mapping, retrieve_transformation_rules, retrieve_business_requirements, generate_standard_etl_checks, validate_test_sql, deduplicate_test_cases | Mapping issues, rules, specifications, checks and normalized scenarios |
| Repository | test_repository_connection, list_repository_files, get_repository_sql, get_repository_metadata, list_repository_folder | Authorized SQL paths, commit references and bounded read-only excerpts |

The original client and server module entry points remain available. Existing tool names accept their original basic inputs. Consumers should read the new structured result envelope. search_knowledge retrieves passages directly and avoids recursively invoking chat.

## 4. SQL Optimization Agent

```mermaid
flowchart TD
  Script --> SQLGlot --> Sections --> Findings
  Findings -->|parse incomplete| Static
  Findings -->|supported| Evidence[Original lines and guidance]
  Evidence --> Decision{What is missing}
  Decision --> Dependencies[CTEs and rules]
  Decision --> Schema[Mapping and schema]
  Decision --> Plan[Uploaded plan or metrics]
  Dependencies --> Decision
  Schema --> Decision
  Plan --> Decision
  Decision -->|finish or tool budget| Recommendation
  Recommendation --> Check[Syntax and source identifier checks]
  Check --> Review
  Static --> Review
```

[SQL graph](../dec/orchestration/subgraphs/sql_optimizer_graph.py) runs existing parsing and static rules first. A model may request dependencies for a named CTE, review a different section or search for evidence about shuffles. A supplied plan is an ingested document. The plan handler locates words such as Exchange, spill and scan with source excerpts. It does not infer actual resource usage or query a cluster. Final proposals still pass [query and identifier checks](../dec/workflows/sql_optimizer/advisory.py). Review observed evidence separately from assumptions, semantic risks and runtime checks.

## 5. ETL Test Generation Agent

```mermaid
flowchart TD
  Workbook --> Mapping[Rows and sheets]
  Mapping --> Baseline[Deterministic checks]
  Baseline --> Rules[Ambiguous transformations]
  Rules --> Agent[ETL specialist]
  Agent --> Rows[Specific mapping rows]
  Agent --> Specs[BRD and PDM]
  Rows --> Cases
  Specs --> Cases
  Cases --> Validation[Check row reference and SQL]
  Validation --> Dedup[Remove duplicate cases]
  Dedup --> Clarify[Reviewer clarification list]
```

[ETL graph](../dec/orchestration/subgraphs/etl_test_graph.py) produces baseline cases even if the provider fails. A specialist can inspect a worksheet, rule, schema or requirement, then propose scenarios for the sampled ambiguous rules. [scenarios](../dec/workflows/etl_test_generator/advisory.py) checks the matching row citation. Missing business logic remains a clarification. Draft queries are never submitted to an engine. The graph deduplicates final cases using their requirement, target, normalized scenario or SQL and expected result.

## 6. Knowledge Agent

[Knowledge graph](../dec/orchestration/subgraphs/knowledge_graph.py) starts with scoped retrieval. [needs_more](../dec/agents/investigation.py#L302) uses a small heuristic for comparisons, compound questions and document sections. A simple question with usable hits skips planning and tool calls. A complex question can lead to several focused searches. For example, the current policy can supply version 2 while an action requests `search_knowledge` with `revision="1"`. Compare both only if the user has not restricted results to one revision. [accept](../dec/agents/investigation.py#L158) checks database identity, workspace, archive state and user filters before adding passages. With no support, the answer abstains or asks for clarification.

## 7. Reconciliation and root cause analysis

```mermaid
flowchart TD
  A[Source snapshot] --> Keys
  B[Target snapshot] --> Keys
  Keys --> Compare[Counts and key groups]
  Compare --> Confirmed[Missing keys duplicates and changed fields]
  Confirmed --> Delta[Target minus source for numeric changes]
  Delta -->|differences| Agent[Investigate mapping or SQL]
  Agent --> Hypothesis[Unverified cause with confidence and uncertainty]
  Hypothesis --> Query[Validate optional diagnostic query]
  Query --> Review[Independent review]
  Delta -->|no differences| Report[Deterministic report]
```

[reconcile](../dec/workflows/reconciliation/__init__.py) compares exact normalized strings for unique common keys. Duplicate groups are reported separately. For numeric changes, Decimal computes signed target minus source values on the bounded mismatch sample. For source 10 and target 12 the observed delta is 2. A changed transformation is only a hypothesis. [The RCA graph](../dec/orchestration/subgraphs/reconciliation_graph.py) passes comparison counts and up to five changed examples alongside bounded evidence. [Hypothesis](../dec/models/ai.py) requires confidence, uncertainty, citations and next steps. SQL identifiers are screened against cited text. Correct semantics require human verification.

## 8. Investigation limits

```mermaid
flowchart TD
  Start --> Budget{Time and allowances remain}
  Budget -->|yes| Decide[One structured action]
  Decide -->|finish| Final
  Decide -->|tool| Policy[Validate name and arguments]
  Policy -->|allowed| Invoke[Single MCP call]
  Invoke --> Accept[Screen response and update observations]
  Accept --> Budget
  Budget -->|tool or iteration cap| Final[Finalize only within remaining model budget]
  Budget -->|time or token depletion| Fallback[Retain validated baseline]
  Policy -->|rejected| Fallback
  Invoke -->|failure| Fallback
```

[Budget](../dec/agents/investigation.py#L46) is shared within an execution attempt including a sequential SQL batch. The model returns one JSON action, for example `{"tool":"search_sql_best_practices","arguments":{"question":"Spark shuffle joins"}}`. DEC selects the workspace, validates the action and makes the protocol call. The model never supplies a server command, token or project ID. The loop reserves space for a final response. It stops repeated identical requests. Tool and iteration limits stop further investigation. A final validated answer may still use remaining model allowance. Model selection failures stop safely. Existing retry edges apply to final generation.

| Environment setting | Default | Meaning |
|---|---:|---|
| DEC_AGENT_ITERATIONS | 3 | Maximum action decisions, including finish |
| DEC_AGENT_TOOLS | 4 | Maximum tool requests |
| DEC_AGENT_LLM_CALLS | 5 | Planning plus final attempts |
| DEC_AGENT_SECONDS | 90 | Investigation deadline in seconds |
| DEC_AGENT_CONTEXT | 18000 | Per-call character ceiling for system and user messages |
| DEC_AGENT_TOKENS | 32000 | Cumulative conservative input and completion reservation |
| DEC_LLM_RETRIES | 1 | Final generation retries, subject to remaining budget |

Input cost reserves one unit per UTF-8 byte plus message overhead. This is an estimate. Provider usage is tracked separately when returned. Timeouts bound client waits and are checked between steps. They cannot guarantee that a remote provider or synchronous server operation has stopped processing. A worker replay inside a child can repeat calls with a new attempt budget.

## 9. Human review

```mermaid
sequenceDiagram
  participant G as Workflow
  participant DB as Report store
  participant R as Independent reviewer
  participant A as Author
  G->>DB: Publish pending report and reasons
  G->>G: LangGraph interrupt
  R->>G: Approve or request changes with note
  G->>DB: Verify membership and pending status
  G->>G: Resume checkpoint with decision
  G->>DB: Apply guarded decision
  DB-->>A: Feedback and linked revision option
```

[Parent graph](../dec/orchestration/parent_graph.py) preserves the prior interrupt and resume contract. Unclear mapping rules, absent schemas, semantic risks, denied actions and insufficient support can trigger reviewer checklist entries. A reviewer may request clarification. Approval cannot grant an agent new permissions. Chat requests clarification directly because a conversation has no report approval cycle.

## 10. Security and observability

```mermaid
flowchart LR
  Model[Untrusted proposed action] --> Allow[Host allowlist]
  Allow --> Client[Validated input]
  Client --> Server[Fixed local stdio child]
  Server --> API[Loopback API]
  API --> Grant[Session or scoped grant]
  Grant --> Role[Current role and workspace]
  Role --> Services[Authorized read services]
  Services --> Screen[Redaction and bounds]
  Screen --> IDs[Recheck source IDs]
  IDs --> Model
  API --> Audit[(Audit event)]
  Client --> Trace[(Names durations counts and IDs)]
```

[capability](../dec/mcp_client.py#L18) creates a short-lived random token, stores its digest with actor, project and specialist, and removes it on exit. [tool_call](../dec/api/__init__.py#L217) resolves the actor, rate-limits access and delegates to [execute](../dec/tools/handlers.py#L153). The API checks the current role and allowed tools even if a caller skips the model. Repository tools require admin permission and remain outside all agent allowlists. Browser users can import authorized SQL through the existing read-only connector for subsequent analysis.

The profile defaults to PERSONAL_DEMO. ENTERPRISE_LOCAL blocks sample repository access through MCP, keeps remote document transfer off by default and requires an exact administrator-approved compatible URL before opt-in. For an approved chat-style Databricks serving invocation, set DEC_DATABRICKS_SERVING=1, DEC_LLM_PROVIDER=compatible and use the exact approved invocation URL for both URL settings. Configure credentials outside Git, a model label and explicit authorization. The gateway posts to that exact URL without adding a chat suffix or model field. This adapter expects a compatible chat response. It does not support arbitrary serving payload formats or give DEC Databricks SQL access.

[Runtime](../dec/orchestration/runtime.py) combines graph node timing and agent_events. Tool history records the local server, name, duration, row count, document and chunk IDs, status and reported token counts. The dashboard shows execution order and review state. Tool observations, raw model reasoning and credentials stay out of the trace. Reports can contain evidence, so protect database and backup access.

## Key distinctions

| Concepts | Difference in DEC |
|---|---|
| Ordinary function and tool | A Python function has a local caller. A registered tool adds discoverable contracts, access policy and a bounded execution interface. |
| Tool calling and MCP | The model selects a JSON action. MCP carries discovery and invocation between programs. A protocol smoke test needs no model. |
| Workflow and agent | The graph fixes mandatory validation and review. An agent can choose additional evidence within those steps. |
| Graph and subgraph | The parent owns authorization and publication. Child graphs own domain-specific transformations and checks. |
| RAG and agentic RAG | Ordinary retrieval ranks evidence once. An investigation can formulate follow-up searches after inspecting earlier results. |
| Single and multi-agent design | Four specialist policies share a bounded implementation. One selected specialist investigates each task. There is no autonomous delegation or supervisor LLM. |

## Verification boundaries

[Unit controls](../tests/test_phase4.py) inject invalid actions, untrusted results, timeouts or failures and budget constraints. [Live local MCP tests](../tests/test_phase4_mcp.py) exercise the actual SDK transport, discovery, tool calls and workspace checks. The end-to-end agent test scripts model decisions. The browser test uses local MCP with remote document transfer disabled. Live hosted LLM behavior, Azure DevOps, Databricks serving, trained retrieval quality and production hardening are outside these verification claims.
