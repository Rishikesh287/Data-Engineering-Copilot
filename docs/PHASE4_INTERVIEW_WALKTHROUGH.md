# Phase 4 interview walkthrough

See the [architecture and lab guide](PHASE4_CODE_WALKTHROUGH.md) for setup and diagrams. This reference follows the actual functions in the MCP entry points, registry, handlers, shared agent loop, reconciliation graph and both Phase 4 test files. The integration table covers changes to the existing application.

## Explain the project in one minute

> I extended an existing LangGraph data engineering application with four specialist policies. The user selects a workflow, and deterministic code performs the initial analysis. If the user enables investigation, a model can request a specific read tool or finish. The application checks the action, applies limits, invokes the official MCP SDK through a local subprocess and verifies source references against the workspace database. Final recommendations go through existing schema and SQL validation and independent review. I exercised all 27 tool contracts over real stdio using synthetic data. The model responses were scripted, so these tests establish integration behavior rather than model quality.

## Trace a decision

Imagine a SQL report flags SELECT * inside a CTE called paid. A model can propose the following action. The example document ID stands for an authorized synthetic version.

```json
{
  "tool": "analyze_cte_dependencies",
  "arguments": {
    "document_id": "0123456789abcdef0123456789abcdef",
    "section": "paid"
  }
}
```

1. Action rejects additional top-level fields. The host checks the tool against discovered names and the SQL allowlist.
2. DEC supplies project_id from trusted execution state. A model that supplies its own project_id is rejected.
3. The Document input model validates the document ID and optional section, offset and limit. The host resolves the selected document.
4. Host.invoke sends a tools/call request. The server calls the authenticated API. A valid ID from another workspace still fails.
5. The returned sections are observations. The application independently resolves source chunk IDs before using their text as evidence.
6. A subsequent finish action ends investigation. The final recommendation uses the existing finding index, citation and query checks. No query is executed.

## Function reference

### [dec/mcp_client.py](../dec/mcp_client.py)

[**`capability(service, user, p, agent)`**](../dec/mcp_client.py#L18)

Checks current membership and creates a temporary grant tied to the user, project and specialist. Only the token digest is stored. The finally block revokes the grant. Passing a full login session instead would enlarge the agent's authority.

[**`Host.__init__(self, session, tools)`**](../dec/mcp_client.py#L37)

Retains an initialized SDK session and the accepted tool names. A process-wide singleton could reduce startup cost but complicates user isolation.

[**`Host.invoke(self, name, arguments)`**](../dec/mcp_client.py#L41)

Validates arguments, awaits a time-limited tools/call request and checks structuredContent and injection patterns. Plain text tool responses would require ambiguous parsing.

[**`connect(url, token)`**](../dec/mcp_client.py#L57)

Opens stdio and ClientSession using nested async context managers. Discovers contracts and checks schemas. Keeping the process open per investigation saves startup overhead across multiple calls.

[**`probe(service, user, p)`**](../dec/mcp_client.py#L76)

Uses a grant limited to list_documents and makes a real scoped read. A socket probe alone cannot establish that initialization, authentication and tool dispatch work.

[**`main()`**](../dec/mcp_client.py#L83)

Runs the operator smoke command with a current session token. The isolated live test is preferable when you do not want to supply any account credentials.

### [dec/mcp_server.py](../dec/mcp_server.py)

[**`discover()`**](../dec/mcp_server.py#L18)

Converts each registry entry to an SDK Tool containing input and output JSON schemas and read-only hints. Hints improve discovery. Actual restrictions are enforced by the API.

[**`call(name, arguments)`**](../dec/mcp_server.py#L32)

Validates the name, arguments and loopback address, posts authenticated JSON with redirects disabled and returns validated data. A direct database connector would duplicate DEC role checks.

[**`main()`**](../dec/mcp_server.py#L59)

Runs the SDK server on stdio. Its stdout belongs to protocol messages. A network transport would require a separate hosting and authentication design.

### [dec/tools/registry.py](../dec/tools/registry.py)

[**`register(name, description, model=Document, **kw)`**](../dec/tools/registry.py#L77)

Creates a Tool contract once for both server discovery and host validation. This avoids updating two schema lists. An extensible plugin loader could discover more tools dynamically but increases the trusted code surface.

### [dec/tools/handlers.py](../dec/tools/handlers.py)

[**`bounded(rows=(), sources=(), offset=0, limit=8)`**](../dec/tools/handlers.py#L23)

Screens and redacts rows and passages, limits response size and marks truncation. Pagination can recover more rows without sending a whole file to a model.

[**`repository(service, name, args)`**](../dec/tools/handlers.py#L45)

Delegates reads to AzureRepos.files with probe mode where possible. Records commit IDs and bounds file excerpts. Importing a document here would turn a read tool into a mutation.

[**`document(service, user, name, args)`**](../dec/tools/handlers.py#L70)

Loads an active document by workspace, then reuses SQL or mapping functions and attaches selected source chunks. A precomputed analysis index could improve repeated lookups on large scripts.

[**`metadata(row)`**](../dec/tools/handlers.py#L149)

Projects a small allowlist of fields for document listings. Returning full internal metadata could expose unnecessary repository or uploader information.

[**`execute(service, user, name, data, grant=None)`**](../dec/tools/handlers.py#L153)

Revalidates the contract and restricts a grant to a project and an agent policy. Rechecks role and injection patterns, dispatches and audits. A prompt instruction alone cannot enforce a user's permissions.

### [dec/agents/investigation.py](../dec/agents/investigation.py)

[**`Budget.__init__(self, flow)`**](../dec/agents/investigation.py#L46)

Captures limits and one monotonic deadline for the execution attempt. Sharing counters across a SQL batch bounds total work. Separate allowances per file would make the worst-case cost grow with batch size.

[**`Budget.remaining(self)`**](../dec/agents/investigation.py#L52)

Computes remaining seconds and raises Limit after expiry. A monotonic clock remains meaningful across system clock changes.

[**`Budget.call(self, flow, turns, planning=False)`**](../dec/agents/investigation.py#L58)

Reserves a conservative prompt and completion allowance before invoking a shallow copy of the gateway with reduced limits. An exact provider tokenizer could reduce overestimation at the cost of model-specific dependencies.

[**`record(flow, status, tool=None, result=None, ms=0, planner_calls=0, tokens=None)`**](../dec/agents/investigation.py#L86)

Stores fixed decision labels, tool names, timings, counts and source identifiers. Logging raw provider messages would be more detailed but could disclose prompts and documents.

[**`decide(flow, available)`**](../dec/agents/investigation.py#L108)

Builds a short action contract from permitted tools and current observations, then validates one JSON choice. Native provider function calling is another option. DEC uses the same JSON selection interface for compatible providers and mocks.

[**`accept(flow, result)`**](../dec/agents/investigation.py#L158)

Screens tool results and resolves source IDs through active workspace rows. Explicit knowledge filters are respected. Trusting text returned by a tool without re-resolution would weaken provenance.

[**`investigate(flow)`**](../dec/agents/investigation.py#L191)

Runs discovery and the budgeted decision loop. Rejects repeated arguments, forged workspace fields and tools outside the allowlist. Parallel tool calls could reduce latency but require coordinated caps and cancellation.

[**`run_agent(flow, state)`**](../dec/agents/investigation.py#L263)

Supplies the synchronous LangGraph node with an isolated async session. Handles disabled providers, timeouts, SDK exception groups and evidence gaps. A fully async graph could avoid this bridge at the cost of changing the existing worker path.

[**`needs_more(query)`**](../dec/agents/investigation.py#L302)

Recognizes comparison, version and section questions that merit extra retrieval. The heuristic costs no model request. It can miss complex wording or over-trigger on simple conjunctions.

### [dec/orchestration/subgraphs/reconciliation_graph.py](../dec/orchestration/subgraphs/reconciliation_graph.py)

[**`build(flow)`**](../dec/orchestration/subgraphs/reconciliation_graph.py#L10)

Connects the reconciliation workflow to shared AI inference and the normal review gate. If there is no discrepancy, it skips inference.

[**`build.compare(state)`**](../dec/orchestration/subgraphs/reconciliation_graph.py#L11)

Authorizes the actor, loads both snapshots, calls reconcile and counts discrepancy categories. A warehouse join would scale better for very large inputs but require live database access.

[**`build.consolidate(state)`**](../dec/orchestration/subgraphs/reconciliation_graph.py#L30)

Adds a review flag for inferred causes and diagnostic SQL. A valid model response still requires a human decision.

[**`evidence(flow)`**](../dec/orchestration/subgraphs/reconciliation_graph.py#L49)

Combines counts and a small discrepancy sample with source and target excerpts plus related guidance. A targeted key index could retrieve stronger evidence than the current bounded sample.

[**`hypotheses(flow)`**](../dec/orchestration/subgraphs/reconciliation_graph.py#L69)

Labels each cause as unverified and checks any draft query and identifiers against cited passages. A syntactically correct query cannot establish causality.

### [tests/test_phase4.py](../tests/test_phase4.py)

[**`Controls.setUp(self)`**](../tests/test_phase4.py#L25)

Provides a temporary database and scripted dependencies to isolate agent behavior. Faster than starting a server for every failure branch.

[**`Controls.setUp.connect(url, token)`**](../tests/test_phase4.py#L40)

Replaces the async client context manager with an injected host. This test double exercises caller behavior only. Real transport tests live in the other file.

[**`Controls.run_agent(self, choices, **overrides)`**](../tests/test_phase4.py#L45)

Configures limits, queues a SQL job and captures persisted results and history. This tests the full worker path rather than a standalone decision function.

[**`Controls.test_schema_permission_and_isolation(self)`**](../tests/test_phase4.py#L54)

Rejects additional schema fields, foreign projects, privileged tools and invalid settings. Negative tests cover conditions missed by successful discovery.

[**`Controls.test_injection_filters(self)`**](../tests/test_phase4.py#L80)

Checks hostile uploaded text and hostile tool responses. Pattern screening still needs broader adversarial evaluation.

[**`Controls.test_invalid_and_denied_actions(self)`**](../tests/test_phase4.py#L95)

Proposes malformed document IDs, unauthorized tools, a forged project and unexpected reasoning fields. Verifies no tool is invoked.

[**`Controls.test_protocol_failure(self)`**](../tests/test_phase4.py#L107)

Raises a synthetic host error and checks static fallback and privacy of the trace.

[**`Controls.test_limits(self)`**](../tests/test_phase4.py#L114)

Exercises iteration, tool, model and token ceilings plus an expired deadline. Deterministic fixtures keep this test independent of a provider's response time.

[**`Controls.test_ordinary_rag_skips_tools(self)`**](../tests/test_phase4.py#L130)

Confirms that straightforward local evidence bypasses MCP calls even in investigation mode.

[**`Controls.test_serving_transport_mock(self)`**](../tests/test_phase4.py#L144)

Mocks HTTP to check the exact approved Databricks invocation URL and payload. This cannot establish a live endpoint's compatibility.

### [tests/test_phase4_mcp.py](../tests/test_phase4_mcp.py)

[**`LiveMCP.setUp(self)`**](../tests/test_phase4_mcp.py#L21)

Creates synthetic accounts and workspaces on a temporary database, binds an ephemeral loopback socket and starts the actual API. The process boundary distinguishes this suite from the mocked unit suite.

[**`LiveMCP.setUp.stop()`**](../tests/test_phase4_mcp.py#L49)

Stops Uvicorn, joins its thread and closes the socket. Cleanup avoids port conflicts across runs.

[**`LiveMCP.test_live_stdio(self)`**](../tests/test_phase4_mcp.py#L61)

Checks SDK discovery, authorization and the grant lifecycle. Uses real subprocess communication with synthetic repository data.

[**`LiveMCP.test_live_stdio.run()`**](../tests/test_phase4_mcp.py#L62)

Opens sessions using a human login token and a scoped knowledge grant. Exercises both allowed and rejected requests.

[**`LiveMCP.test_every_registered_contract(self)`**](../tests/test_phase4_mcp.py#L91)

Seeds a workbook, plan and guidance files so every registered tool has an appropriate synthetic input.

[**`LiveMCP.test_every_registered_contract.exercise()`**](../tests/test_phase4_mcp.py#L106)

Builds arguments by contract type and invokes all 27 tools through the client. A successful envelope alone does not establish domain accuracy.

[**`LiveMCP.test_live_agents_mock_model(self)`**](../tests/test_phase4_mcp.py#L140)

Exercises SQL, ETL, RCA and version-aware knowledge retrieval through actual MCP while scripting the model. Also tests independent review and request for changes.

[**`LiveMCP.test_live_agents_mock_model.model(turns)`**](../tests/test_phase4_mcp.py#L156)

Returns controlled tool choices, finish actions and cited final outputs. This isolates transport and validation from the nondeterminism of a live model.

## Integration points

| Code | Interview point |
|---|---|
| [Input models and immutable Tool](../dec/tools/registry.py) | Pydantic performs runtime validation. The registry includes argument type, permission, scope, timeout, output type and read classification. |
| [API tool_call and probe_mcp](../dec/api/__init__.py#L217) | Authenticate and rate-limit the caller. Support normal sessions and temporary grants. The frontend checks operational readiness without receiving a service credential. |
| [Settings](../dec/core/config.py) | Profile, consent, approved URL, loopback address and budget limits are deployment choices. A model cannot change these values. |
| [Gateway.request](../dec/integrations/gateway.py#L43) | The serving option uses the exact approved chat invocation address. The ordinary compatible provider still appends its API path. |
| [Gateway.prepare and validate](../dec/integrations/gateway.py#L110) | Include source filenames and revision labels and validate cited recommendation, test, knowledge or hypothesis outputs. |
| [Service.evidence_for](../dec/services/service.py#L242) | Reuses scoped SQL and mapping evidence. Agent searches avoid remote embedding calls outside the explicit inference budget. |
| [Shared inference](../dec/orchestration/subgraphs/shared.py#L21) | Adds investigation before final prompt construction and applies the remaining budget on final attempts. Direct AI mode retains its original path. |
| [Parent dispatch](../dec/orchestration/parent_graph.py) | Paired reconciliation inputs share one comparison. A SQL batch evaluates one child per script. The report passes through the independent human gate. |
| [reconcile](../dec/workflows/reconciliation/__init__.py#L7) | For changed numeric fields in sampled mismatches, calculate a signed difference with Decimal. String comparison still determines mismatch status. |
| [Runtime summaries](../dec/orchestration/runtime.py) | Combine planner and final call counts. Missing token usage is unknown. Decisions and source IDs can be displayed without exposing model reasoning. |
| [Browser controls](../web/workspace.js) and [report timeline](../web/app.js) | Enable agent choices after both connection checks, list discovered contracts and render observed evidence separately from assumptions and hypotheses. |

## Interview questions

**How did you prove MCP actually worked?** A Python client initialized a separate stdio server, discovered contracts and invoked tools. The child made authenticated loopback requests to a running Uvicorn API. The suite tested a foreign workspace and inspected the database audit. A mocked host was used separately for failure injection.

**Why not call a local Python function directly?** Static rules and validators already do. MCP earns its cost where clients need a discoverable interface with structured contracts across a process boundary. Process startup, marshaling and another authentication hop are the trade-offs.

**Why no supervisor?** The selected workflow already identifies the specialist. A supervisor would add latency and routing uncertainty. The model's narrower decision is which missing evidence to retrieve next.

**Is this native provider tool calling?** The model proposes a structured JSON action through the existing gateway. The application validates and executes it through MCP. This keeps the protocol independent of a provider's native function-call format.

**What if the model asks for a repository token?** Tokens are absent from model inputs. Repository operations are outside agent allowlists. A human operator needs the administrative role and an authorized configured repository for live access.

**How do you account for model usage?** One tool choice, one finish decision and one final response cost three model calls and one MCP invocation. SDK initialization and discovery do not count as inference. Token reservations are conservative estimates, separate from usage returned by a provider.

**Why might a comparison show a mismatch with a numeric delta of zero?** Values such as 10 and 10.00 differ as normalized strings but are equal as decimal numbers. Whether that difference matters is a domain decision. Missing keys and duplicates need separate analysis.

**What is the strongest claim you can make about root cause?** A changed amount is observed. A missing join predicate or wrong aggregation is a hypothesis. A reviewer must verify grain, filters and source data before accepting causality.

**Which risks remain?** Injection filters can miss novel wording. A valid citation may not entail a claim. A provider can continue processing after client timeout. Replayed workers may repeat inference. These are useful topics for evaluation and later deployment hardening.

## Debug practice

Set breakpoints at decide, Host.invoke, execute and accept. Run `uv run --no-sync python -m unittest tests.test_phase4_mcp.LiveMCP.test_live_agents_mock_model -v`. Inspect the allowed names, selected tool, result counts and citation IDs. Avoid displaying the environment, grant token or raw documents. To see a rejection without an external process, run `uv run --no-sync python -m unittest tests.test_phase4.Controls.test_invalid_and_denied_actions -v`.
