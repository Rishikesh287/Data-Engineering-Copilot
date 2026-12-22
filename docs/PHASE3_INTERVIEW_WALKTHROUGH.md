# DEC Phase 3 interview walkthrough

Use this guide with the [code walkthrough and diagrams](PHASE3_CODE_WALKTHROUGH.md). It covers all 78 named definitions in the orchestration package and Phase 3 test module, followed by the changed integration points. The [Phase 2 guide](PHASE2_INTERVIEW_WALKTHROUGH.md) explains the original service, retrieval math and parser contracts. Its source line numbers reflect that earlier snapshot.

## A short project explanation

> I added LangGraph to an existing data engineering application. A parent graph checks permissions and routes the selected task to SQL, ETL or knowledge retrieval. I kept SQLGlot and mapping checks deterministic. When AI is explicitly selected, a bounded graph retrieves evidence, calls a configured model and validates the output. A worker stages the result, publishes a pending report and pauses for independent review. Checkpoints hold identifiers and progress. I tested recovery by failing publication, restarting the service and verifying that the same draft produced one report without another inference call.

## Draw this before opening the code

```mermaid
flowchart LR
  A[Request] --> B[Authorize]
  B --> C{Selected task}
  C --> D[SQL]
  C --> E[ETL]
  C --> F[Knowledge]
  D --> G[Validate]
  E --> G
  F --> G
  G --> H[Chat answer]
  G --> I[Publish draft]
  I --> J[Interrupt]
  J --> K[Resume after independent decision]
```

**First explain the boundary.** The queue decides which worker owns a job. LangGraph decides which operation comes next. The SQL store decides whether a pending report can be updated. The LLM proposes content. None of those responsibilities grants permission to execute a query.

**Then trace an example.** An analyst selects two scripts. One parses and has a risky cross join. The other contains incomplete syntax. The first can enter inference when enabled. The second stays on pattern checks. Both appear under one pending batch report. The reviewer can request changes with a note. A revision receives a new job ID linked to the earlier report.

## Reading order

1. [State](#state), [router](#router) and [parent graph](#parent-graph) explain identity and control flow.
2. [SQL](#sql-optimizer), [ETL](#etl-tests), [knowledge](#knowledge) and [shared inference](#shared-inference) explain the work.
3. [Checkpoints](#checkpoints) and [runtime](#runtime) explain replay, privacy and measurements.
4. [Tests](#tests) and [practice questions](#practice-questions) help you defend the design.

Each linked signature points to its implementation. A dotted name such as build.validate means a nested Python function. The enclosing function captures flow in a closure. The node receives state and returns a partial update. In the shared functions, p means project ID, d means document ID and cfg is a LangGraph configuration.

## State

[dec/orchestration/state.py](../dec/orchestration/state.py)

[**`Request.initial(self)`**](../dec/orchestration/state.py#L38)

Checks supported workflow and whether documents are present for the right request type. Creates initialized reference state. TypedDict describes allowed keys while the Pydantic constructor performs runtime type checks. A single Pydantic state object could check each update but costs more per transition.

## Router

[dec/orchestration/router.py](../dec/orchestration/router.py)

[**`route(state)`**](../dec/orchestration/router.py#L4)

Maps explicit workflow names to supported branches and rejects unknown ones. A model-based classifier would introduce cost and ambiguous routing where the user already made a selection.

## Parent graph

[dec/orchestration/parent_graph.py](../dec/orchestration/parent_graph.py)

[**`dispatch(flow, state)`**](../dec/orchestration/parent_graph.py#L24)

Obtains the service plan, respects deterministic cache hits, invokes one compiled child per input when required and stages a consolidated draft. Concurrent fan-out could speed batches but needs separate runtime contexts and provider quotas.

[**`build(flow, saver=None)`**](../dec/orchestration/parent_graph.py#L83)

Assembles the parent StateGraph, conditional router, output checks, persistence and human gate. A direct function pipeline is simpler when no branching, durable pauses or replay are needed.

[**`build.validate(state)`**](../dec/orchestration/parent_graph.py#L86)

Rechecks the author's project access, loads active inputs, checks types and records version digests. API validation alone would miss membership changes while queued.

[**`build.specialized(state)`**](../dec/orchestration/parent_graph.py#L98)

Invokes the knowledge child for a question and dispatches report workflows otherwise. A statically attached child is easier to visualize but less convenient for per-file iteration and private runtime objects.

[**`build.final(state)`**](../dec/orchestration/parent_graph.py#L103)

Checks chat citation membership or report summary and selected source IDs. Individual models already validate AI fields. Fully typed report unions could also validate every deterministic report variant.

[**`build.persist(state)`**](../dec/orchestration/parent_graph.py#L115)

Checks write authority and publishes only when a matching report does not already exist. Unique execution identifiers make re-entry safe. A separate random report ID would need an idempotency table.

[**`build.review(state)`**](../dec/orchestration/parent_graph.py#L121)

Pauses with interrupt and accepts a decision via Command. Validates it against the authenticated review context before applying it. A polling loop would waste a worker while humans deliberate.

[**`uid_version(service, p, d)`**](../dec/orchestration/parent_graph.py#L155)

Fetches the stored digest by workspace and document ID. The ID and digest identify the version without storing user-entered labels. Sequence numbers alone can collide across files.

[**`draft(flow)`**](../dec/orchestration/parent_graph.py#L160)

Loads the private staged payload for this workspace and execution. Saving the full payload in LangGraph would simplify state passing but replicate document content into checkpoint history.

[**`job_flow(service, job)`**](../dec/orchestration/parent_graph.py#L169)

Converts an authoritative job row into validated initial state and an invocation-local Flow. Reconstructing the context lets a fresh worker reopen the same execution.

[**`execute_job(service, job)`**](../dec/orchestration/parent_graph.py#L182)

Reauthorizes the worker identity, reads the saved snapshot, checks its identity and starts or continues the parent. Replaying from the beginning would repeat paid inference even after a draft exists.

[**`resume(service, user, p, execution, status, note)`**](../dec/orchestration/parent_graph.py#L202)

Checks reviewer access and an actual suspended report, supports legacy reports and sends the decision into the same graph thread. Exposing arbitrary thread IDs to a browser would weaken isolation.

[**`ask(service, user, p, question, category, revision, top_k)`**](../dec/orchestration/parent_graph.py#L222)

Creates a unique synchronous knowledge run with filters. Keeps the actual question in local memory. A durable asynchronous chat queue would permit deeper recovery but require protected question storage.

## SQL optimizer

[dec/orchestration/subgraphs/sql_optimizer_graph.py](../dec/orchestration/subgraphs/sql_optimizer_graph.py)

[**`build(flow)`**](../dec/orchestration/subgraphs/sql_optimizer_graph.py#L8)

Compiles the SQL workflow and connects parse, schema, mode and inference decisions. Its direct test can run independently of parent report persistence.

[**`build.parse(state)`**](../dec/orchestration/subgraphs/sql_optimizer_graph.py#L9)

Joins parsed pages, calls parse_statements and detects missing trees. The graph can preserve pattern-based findings for unsupported syntax. A fail-fast parser would discard that fallback.

[**`build.sections(state)`**](../dec/orchestration/subgraphs/sql_optimizer_graph.py#L17)

Extracts statement and CTE ranges and dependencies from the same parsed objects. Reconstructing offsets from formatted SQL would shift line numbers.

[**`build.rules(state)`**](../dec/orchestration/subgraphs/sql_optimizer_graph.py#L20)

Runs existing rules with the parsed objects, counts findings and flags high severity. A model-only review would be harder to reproduce.

[**`build.parse_warning(state)`**](../dec/orchestration/subgraphs/sql_optimizer_graph.py#L28)

Marks incomplete parsing as a clarification reason and avoids sending uncertain SQL for AI rewriting. Attempting another dialect could mask a real incompatibility.

[**`build.metadata(state)`**](../dec/orchestration/subgraphs/sql_optimizer_graph.py#L32)

Flags absent mapping metadata and asks reviewers to confirm identifiers and joins. Source-only review remains useful for scripts with no mapping.

[**`build.consolidate(state)`**](../dec/orchestration/subgraphs/sql_optimizer_graph.py#L36)

Counts static findings by query section and checks advisory risk fields. A global total alone hides which CTE needs attention.

[**`build.draft(state)`**](../dec/orchestration/subgraphs/sql_optimizer_graph.py#L47)

Adds review reasons and returns the draft state. The parent owns publication so a batch produces one report.

## ETL tests

[dec/orchestration/subgraphs/etl_test_graph.py](../dec/orchestration/subgraphs/etl_test_graph.py)

[**`build(flow)`**](../dec/orchestration/subgraphs/etl_test_graph.py#L23)

Compiles steps from mapped input through deterministic checks and optional inference to a consolidated report. Reusing one shared inference builder avoids a second retry policy.

[**`build.extract(state)`**](../dec/orchestration/subgraphs/etl_test_graph.py#L24)

Reads structured mapping rows already extracted by ingestion and lists worksheet names. Reopening the workbook in each job would repeat parsing and bypass normalized data.

[**`build.analyze(state)`**](../dec/orchestration/subgraphs/etl_test_graph.py#L28)

Reuses mapping analysis for table sets, keys and issues. Missing types become a reviewer flag. A connected catalog would offer stronger validation but requires access to the data platform.

[**`build.deterministic(state)`**](../dec/orchestration/subgraphs/etl_test_graph.py#L37)

Generates reproducible tests before any model call and attaches worksheet and schema context. A generation-only approach would offer no stable baseline during outages.

[**`build.classify(state)`**](../dec/orchestration/subgraphs/etl_test_graph.py#L42)

Tags unresolved transformations using recognizable words and expressions. A grammar could distinguish true expressions from descriptive text but cannot invent omitted requirements.

[**`build.deduplicate(state)`**](../dec/orchestration/subgraphs/etl_test_graph.py#L54)

Keeps the first matching scenario per requirement, target, normalized description or SQL and expectation. Embedding-based deduplication could find paraphrases but might merge distinct boundaries.

[**`build.draft(state)`**](../dec/orchestration/subgraphs/etl_test_graph.py#L71)

Updates the count of deterministic tests and adds the human checklist. A separate report renderer could support additional output formats but the existing exports already use the result dictionary.

## Knowledge

[dec/orchestration/subgraphs/knowledge_graph.py](../dec/orchestration/subgraphs/knowledge_graph.py)

[**`build(flow)`**](../dec/orchestration/subgraphs/knowledge_graph.py#L8)

Connects question validation, search, assessment, shared inference and rendering. Missing evidence goes directly to abstention. Query rewriting would need its own relevance and latency evaluation.

[**`build.validate(state)`**](../dec/orchestration/subgraphs/knowledge_graph.py#L11)

Checks the user, redacts the question and checks length and injection indicators. Earlier rejection prevents unnecessary retrieval. A learned detector may improve coverage but remains fallible.

[**`build.retrieve(state)`**](../dec/orchestration/subgraphs/knowledge_graph.py#L18)

Calls the existing hybrid retrieval service and returns only eligible chunk IDs to graph state. A separate graph-specific index would duplicate lifecycle and access rules.

[**`build.assess(state)`**](../dec/orchestration/subgraphs/knowledge_graph.py#L22)

Removes empty and nonpositive hits after the retrieval layer applies its thresholds. This is a basic relevance check. A reranker could evaluate meaning at greater latency.

[**`build.respond(state)`**](../dec/orchestration/subgraphs/knowledge_graph.py#L26)

Calls the service renderer and attaches the execution ID for correlation. UI-only citation resolution would let untrusted client data influence source attribution.

## Shared inference

[dec/orchestration/subgraphs/shared.py](../dec/orchestration/subgraphs/shared.py)

[**`load(flow)`**](../dec/orchestration/subgraphs/shared.py#L15)

Checks write permission and loads the active selected document. Passing previously loaded content would save a read but risk stale authorization and larger checkpoint state.

[**`inference(flow, steps, entry, finish)`**](../dec/orchestration/subgraphs/shared.py#L20)

Installs shared prompt, provider, validation, retry and fallback nodes. The caller supplies the entry point and the node that receives the outcome. Framework retries alone would hide invalid business output from routing.

[**`inference.retrieve(state)`**](../dec/orchestration/subgraphs/shared.py#L30)

Requests selected primary evidence and related guidance from the existing service. Failed evidence construction can lead to fallback. A single whole-workspace prompt would raise cost and leakage risk.

[**`inference.prompt(state)`**](../dec/orchestration/subgraphs/shared.py#L40)

Checks provider availability and prepares a screened task prompt. Avoids generating model input for disabled chat. Template systems are an alternative for more complex prompt families.

[**`inference.invoke(state)`**](../dec/orchestration/subgraphs/shared.py#L52)

Checks authorization immediately before the call, records one attempt and captures optional usage. One invocation per graph visit keeps retry counts auditable.

[**`inference.validate(state)`**](../dec/orchestration/subgraphs/shared.py#L66)

Applies the gateway's strict schema, redaction and citation rules. Invalid JSON or fabricated IDs increment validation failures. JSON parsing alone cannot enforce these constraints.

[**`inference.bind(state)`**](../dec/orchestration/subgraphs/shared.py#L77)

Binds SQL recommendations or ETL scenarios to trusted source records. Checks proposed queries before attaching advisory fields. Syntax and lexical checks still leave semantics for human review.

[**`inference.retry(state)`**](../dec/orchestration/subgraphs/shared.py#L106)

Increments the retry counter when the graph takes the retry edge. A counter in a nested SDK would be harder to display and could multiply requests.

[**`inference.fallback(state)`**](../dec/orchestration/subgraphs/shared.py#L110)

Clears unusable model output and assigns a bounded status message. Users can still inspect deterministic evidence. Raising through the entire job would discard useful results.

[**`inference.complete(state)`**](../dec/orchestration/subgraphs/shared.py#L117)

Builds Execution metadata using elapsed time, totals and prompt version. Keeps reported model usage separate from document content. Estimating missing provider tokens could mislead operators.

[**`inference.recover(state)`**](../dec/orchestration/subgraphs/shared.py#L131)

Compares attempts to the configured retry count. With one retry, attempt one may return to the model and attempt two must fall back. A time-based deadline could further bound latency.

[**`chain(graph, *names)`**](../dec/orchestration/subgraphs/shared.py#L168)

Adds ordinary edges between adjacent node names using pairwise iteration. Explicit edges remain clearer for conditional paths.

[**`report_route(flow)`**](../dec/orchestration/subgraphs/shared.py#L173)

Selects retrieval only for AI mode. A user-selected rule review should make zero model calls even when a provider is configured.

[**`mapping_graph(flow)`**](../dec/orchestration/subgraphs/shared.py#L177)

Compiles the existing mapping analysis workflow with optional shared AI commentary. A separate mapping agent would provide little benefit for a known route.

[**`mapping_graph.analyze(state)`**](../dec/orchestration/subgraphs/shared.py#L178)

Loads the authorized mapping and calls the deterministic analyzer. Keeping the existing analyzer avoids diverging definitions of mapping quality.

## Checkpoints

[dec/orchestration/checkpoint.py](../dec/orchestration/checkpoint.py)

[**`config(workspace, execution)`**](../dec/orchestration/checkpoint.py#L10)

Creates a workspace-scoped LangGraph thread ID and a recursion ceiling. A random thread on every retry would lose recovery history. The ceiling is a last resort after bounded edges.

[**`saver(root)`**](../dec/orchestration/checkpoint.py#L15)

Opens SQLite with a context manager and disables LangSmith tracing during graph use. A managed PostgreSQL saver would suit multiple hosts but adds service operations and migrations.

## Runtime

[dec/orchestration/runtime.py](../dec/orchestration/runtime.py)

[**`Flow.__init__(self, service, state)`**](../dec/orchestration/runtime.py#L13)

Creates one mutable execution context. The service, inputs and counters have invocation lifetime. Sharing this object across requests could mix evidence from different workspaces.

[**`Flow.event(self, node, action)`**](../dec/orchestration/runtime.py#L30)

Returns a wrapper for each graph node. Central instrumentation avoids manually timing every business function. A tracing platform would offer more views but needs approved data handling.

[**`Flow.event.timed(state)`**](../dec/orchestration/runtime.py#L31)

Records a start event, executes the node and records duration and counter deltas in finally. GraphInterrupt must propagate to LangGraph. Replacing it with an ordinary exception would break the pause.

[**`Flow.graph(self, nodes)`**](../dec/orchestration/runtime.py#L74)

Builds a typed StateGraph and registers wrapped nodes. Shared registration ensures that direct subgraph tests also produce events. A separate decorator per node risks gaps.

[**`Flow.flag(self, reason)`**](../dec/orchestration/runtime.py#L80)

Adds a fixed review reason once. Deduplicating by readable label is simple. Stable reason codes would make localization easier.

[**`histories(db, p, ids)`**](../dec/orchestration/runtime.py#L85)

Fetches event rows for a list of job IDs with a workspace predicate and bound values. One grouped fetch avoids a database query per dashboard row. Large history tables may need pagination.

[**`history(db, p, execution)`**](../dec/orchestration/runtime.py#L100)

Provides the same summary for a single execution. Useful for targeted checks without reimplementing aggregation.

[**`summarize(execution, events)`**](../dec/orchestration/runtime.py#L104)

Converts ordered events to the latest node, elapsed steps and totals. Missing usage stays unknown. A time-series store could provide percentiles and long-term trends.

## Tests

[tests/test_phase3.py](../tests/test_phase3.py)

[**`PhaseThree.setUp(self)`**](../tests/test_phase3.py#L27)

Creates a separate SQLite database, workspace, owner and injected model per test. This eliminates mutable shared fixtures.

[**`PhaseThree.sql(self, text='SELECT * FROM rebates')`**](../tests/test_phase3.py#L39)

Ingests a synthetic script and returns the real document ID. Direct SQL inserts would skip the ingestion contract.

[**`PhaseThree.submit(self, d, kind='sql_review', mode='ai')`**](../tests/test_phase3.py#L42)

Runs submit, one worker iteration and a real report read. A mocked job table would miss persistence regressions.

[**`PhaseThree.snapshot(self, execution)`**](../tests/test_phase3.py#L47)

Reopens the SQLite saver, checks history and reads the current snapshot. Inspecting the in-memory return alone would not prove restartability.

[**`PhaseThree.test_routing_and_state(self)`**](../tests/test_phase3.py#L56)

Verifies deterministic branches and rejects malformed IDs or missing job inputs. Negative cases protect the request boundary.

[**`PhaseThree.test_independent_graphs(self)`**](../tests/test_phase3.py#L73)

Invokes each of the three specialized child graphs without the parent. This separates node behavior from queue and publication concerns.

[**`PhaseThree.test_retry_and_private_history(self)`**](../tests/test_phase3.py#L98)

Injects malformed replies with usage and checks exact retry counts, workspace-scoped history and absence of source markers in checkpoint bytes.

[**`PhaseThree.test_interrupt_restart_and_review(self)`**](../tests/test_phase3.py#L112)

Restarts the service while a risky report is pending. Revokes review permission, verifies rejection, restores it and requests changes. A second decision cannot create a duplicate.

[**`PhaseThree.test_restart_after_failed_publish(self)`**](../tests/test_phase3.py#L129)

Simulates a failed publication, verifies the saved next node, resumes and checks that inference counts and report cardinality remain stable.

[**`PhaseThree.test_parse_failure_and_insufficient_source(self)`**](../tests/test_phase3.py#L145)

Uses malformed SQL and a query with no findings to verify both static fallback paths and zero model calls.

[**`PhaseThree.test_complex_mapping_and_aliases(self)`**](../tests/test_phase3.py#L152)

Parses an alternate header and a real two-sheet workbook. Checks composite keys, lookup clarification and duplicate scenario removal.

[**`PhaseThree.test_complex_mapping_and_aliases.reply(turns)`**](../tests/test_phase3.py#L158)

Returns a duplicate scenario bound to the current mapping row ID. This exercises deduplication after successful validation.

[**`PhaseThree.test_large_sql_graph(self)`**](../tests/test_phase3.py#L180)

Checks over 1,500 lines, 264 query sections, an actual CTE dependency, expected rules and original line numbering.

[**`PhaseThree.test_unknown_identifier_and_recovery(self)`**](../tests/test_phase3.py#L190)

Supplies syntactically valid SQL with an unknown column and verifies rejection on both attempts.

[**`PhaseThree.test_unknown_identifier_and_recovery.reply(turns)`**](../tests/test_phase3.py#L191)

Builds a cited fixture with a deliberately unsupported projection. It isolates identifier checking from JSON and citation failures.

[**`PhaseThree.test_workspace_recovery_boundary(self)`**](../tests/test_phase3.py#L216)

Attempts cross-project retry and revokes write access before the worker runs. Both cases must prevent publication.

[**`PhaseThree.test_rag_abstention_and_no_prompt_checkpoint(self)`**](../tests/test_phase3.py#L232)

Checks that an unanswered question makes no model call and that the checkpoint omits its raw marker.

[**`PhaseThree.test_enterprise_policy(self)`**](../tests/test_phase3.py#L242)

Tests consent, exact endpoint matching and rejected Groq configuration in enterprise mode without contacting a provider.

## Integration points outside the graph package

| Function | Why the graph uses it and what could replace it |
|---|---|
| [Settings.remote_allowed](../dec/core/config.py#L47) | Applies opt-in and enterprise endpoint checks to both compatible chat and remote embeddings. Network egress controls provide another layer. |
| [mapping_rows](../dec/ingestion/parsers/__init__.py#L72) | Merges normalized project-independent configuration with built-in aliases. A per-client schema registry would allow different mappings in one installation. |
| [parse_statements](../dec/workflows/sql_optimizer/__init__.py#L175) | Keeps original offsets and an optional SQLGlot tree for every nonempty statement. A whole-script parse could make one error affect the entire file. |
| [extract_sections](../dec/workflows/sql_optimizer/__init__.py#L217) | Collects CTE spans, joins, tables and unused aliases. Full column lineage would require more metadata. |
| [review_sql](../dec/workflows/sql_optimizer/__init__.py#L275) | Accepts precomputed phase results while preserving direct callers. Repeated parsing would increase large-script cost. |
| [validate_identifiers](../dec/workflows/sql_optimizer/advisory.py#L27) | Checks names against source AST identifiers and supplied mapping fields. A catalog-aware binder would better resolve scopes. |
| [Gateway.prepare](../dec/integrations/gateway.py#L104) | Builds the existing versioned prompt and evidence contract. Keeping preparation centralized avoids divergent redaction rules. |
| [Gateway.invoke](../dec/integrations/gateway.py#L137) | Performs one provider attempt. Calling generate here would nest retry loops. |
| [Gateway.validate](../dec/integrations/gateway.py#L114) | Applies JSON, schema, citation and sensitive-output checks. Provider-native JSON mode alone cannot enforce DEC authorization. |
| [Service.ask](../dec/services/service.py#L93) and [render_answer](../dec/services/service.py#L99) | Keep the public API and response shapes while moving control flow into the graph. Rewriting the browser and existing MCP calls would create unnecessary compatibility work. |
| [evidence_for](../dec/services/service.py#L236) | Selects nearby SQL or precise mapping rows and related guidance. Whole-document context would increase exposure and cost. |
| [plan](../dec/services/service.py#L312) | Derives workflow options and the cache key. Deterministic work may be reused. Fresh AI execution avoids stale recommendations. |
| [publish](../dec/services/service.py#L353) | Guards the active claim, inserts a unique pending report and removes the temporary draft. Separate writes could leave partial results. |
| [work_once](../dec/services/service.py#L388) | Rechecks access and invokes the durable parent. The existing lease mechanism remains useful independently of graph checkpoints. |
| [retry_job](../dec/services/service.py#L415) | Requeues only an eligible failed job by its author. A new submission would lose the saved execution identity. |
| [review](../dec/services/service.py#L436), [_check_review](../dec/services/service.py#L441) and [_apply_review](../dec/services/service.py#L453) | Separate public review, policy checks and the conditional database update. A human decision can arrive long after initial authorization. |
| [API retry_job and jobs](../dec/api/__init__.py#L354) | Accept a bounded resume request and join job status with execution counters. WebSockets could replace polling when real-time updates justify extra infrastructure. |
| [seed](../dec/services/rebate.py#L141) | An optional phase3 argument isolates enhanced fixtures from older workspaces. Updating old samples in place could change a user's existing demo. |

## Practice questions

**Why LangGraph over a Python loop?** A loop is enough for a fixed sequence. This workflow has fallbacks, explicit branches, retries, a long-lived pause and process recovery. LangGraph provides transition and checkpoint machinery. The trade-off is more state management, persistence overhead and dependency compatibility testing.

**Why TypedDict plus Pydantic?** TypedDict gives the graph named channels and supports partial updates. Pydantic checks the external request and AI payloads at runtime. Python annotations by themselves do not reject malformed input.

**Why store references instead of whole documents in graph state?** Checkpoints can duplicate state across steps. An ID points back to a permission-checked store and keeps prompts out of history. Rehydration costs database reads and requires consistent backups.

**What happens at interrupt?** The node yields a small review request and the parent saves its position. A worker can finish while approval is pending. Resume re-enters the node from its start. Put irreversible work after the interrupt or make it idempotent. The report already exists before the gate.

**How do you prevent duplicate work?** There are three distinct guarantees. A conditional claim limits concurrent ownership. A stable report primary key prevents a second report for that job. A conditional pending-state update prevents a second accepted decision. An external model call can repeat after a crash inside a child.

**How do the retry limits differ?** DEC permits up to three job claims and zero to three configured model retries per inference loop. For two files, one model retry and no worker restart, at most four chat attempts are possible if both reach inference. A rules-only run makes zero chat calls.

**How can a schema check pass while SQL is wrong?** A model may reference existing columns with a many-to-many join or change null handling. SQLGlot accepts the syntax and the names may all exist. Ask for the expected grain, duplicate-key rate, null semantics, reconciliation counts and comparable execution plans. No generated statement runs in DEC.

**What would you measure?** Track invalid output rates, citations supported by text, fallback frequency, review decisions, p95 job duration and actual provider usage. Parent and child timing intervals overlap. Avoid summing them to estimate wall time.

**What would change for a distributed deployment?** Use a shared supported checkpoint backend, multi-worker integration tests, coordinated draft retention, recovery drills and production identity and network policy. The current SQLite checkpoint file is intended for local use.

## Debugging exercise

Run these tests individually in the project interpreter. Break on dispatch, invoke, validate, persist and review. Inspect only the synthetic fixture.

```powershell
uv run --no-sync python -m unittest tests.test_phase3.PhaseThree.test_retry_and_private_history -v
uv run --no-sync python -m unittest tests.test_phase3.PhaseThree.test_restart_after_failed_publish -v
uv run --no-sync python -m unittest tests.test_phase3.PhaseThree.test_interrupt_restart_and_review -v
```

Predict two malformed replies, one retry and fourteen reported tokens in the first exercise. In the second, look for persist_report as the next saved node. In the third, explain why downgrading a reviewer to viewer prevents resume. The simulated failure logs are expected. Live provider authentication, model quality and cluster performance remain separate evaluation tasks.
