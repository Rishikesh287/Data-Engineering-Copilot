# DEC Phase 3 code walkthrough

Start here to run a synthetic example, follow the data and investigate a failed job. For a function-by-function reference, see the [interview walkthrough](PHASE3_INTERVIEW_WALKTHROUGH.md).

## Run the example

Use the existing Python 3.12 environment from the repository root. The rebate command expects an existing owner. Replace admin with the local username. Follow [account setup](../README.md) for a new installation. Keep remote transfer disabled during this exercise.

```powershell
uv pip install -r requirements.txt
$env:DEC_ALLOW_REMOTE_DOCUMENTS = "0"
uv run --no-sync python -m dec.cli rebate admin --phase3
uv run --no-sync python -m uvicorn dec.api:app --host 127.0.0.1 --port 8080
```

1. Sign in at [DEC](http://127.0.0.1:8080). Select the synthetic rebate workspace whose name ends in Phase 3. The explicit flag creates a separate project so older demos survive. Repeating it for the same owner returns the existing project.
2. In SQL Optimizer, select monthly.sql and AI-enhanced mode. Without a provider, expect static observations and a disabled status. Without a mapping, expect a schema warning. Try the second mapping version as metadata and compare.
3. In ETL Test Generator, choose rebate_mapping.xlsx revision 2. Inspect the two worksheets, composite keys, unsupported transformations and clarification list. The monthly payout example uses 100 minus 20 at 10 percent, giving 8. A missing or overlapping rate needs a decision.
4. Ask Knowledge Assistant which amounts are eligible. Inspect the source excerpt and revision. Try a clearly unrelated term to see abstention.
5. In Jobs & Reports, refresh and expand the execution. Open the pending report. Another account with review permission can approve it or request changes with a note. The author can submit a revised report linked to the previous ID.

## 1. Architecture

```mermaid
flowchart TD
  UI[Browser or existing API] --> Service
  Service -->|submit| Jobs[(SQL jobs)]
  Jobs --> Worker[claim and work_once]
  Worker --> Parent[Parent StateGraph]
  Service -->|ask| Parent
  Parent --> Route{Explicit workflow}
  Route --> SQL[SQL graph]
  Route --> ETL[ETL graph]
  Route --> RAG[Knowledge graph]
  Route --> Other[Mapping graph or existing deterministic workflow]
  SQL --> Validate
  ETL --> Validate
  RAG --> Validate
  Other --> Validate
  Validate -->|chat| Answer
  Validate -->|job| Pending[Pending report]
  Pending --> Gate[Human interrupt]
  Gate --> Decision[Independent decision]
```

[Service](../dec/services/service.py) retains HTTP-facing contracts, job leases, caching, conversations and review checks. [The parent](../dec/orchestration/parent_graph.py) compiles a LangGraph StateGraph per invocation. [route](../dec/orchestration/router.py) reads the selected workflow. The model has no routing authority. The standard branch keeps mapping analysis, comparisons, reconciliation and documentation accessible. The existing MCP surface remains unchanged.

The parent invokes compiled child graphs inside its workflow node. A SQL batch runs one child per file, sequentially, and combines reports in selection order. Each child uses invocation-local objects, including parsed SQL trees. The child can be invoked independently for tests. The parent owns persistence.

## 2. State and privacy

[Request and State](../dec/orchestration/state.py) separate strict input validation from incremental node updates. [Flow](../dec/orchestration/runtime.py) is a short-lived context. Its model adapter, documents, prompts, raw replies and SQLGlot trees stay outside the checkpoint.

| Data | Where it lives | Reason |
|---|---|---|
| Execution, user, workspace and workflow | State | Stable identity and deterministic routing |
| Selected document IDs and digests | State | Version identity without user-entered revision labels |
| Request reference | State | A job ID resolves a persisted request. A chat ID correlates a turn without serializing the question into the checkpoint. |
| Evidence IDs, finding count, response status, validation codes, retries and errors | State | Trace the decision without copying content into checkpoint history |
| Raw user request, retrieved text, draft reasoning inputs | Flow during processing | Bound the lifetime of sensitive material |
| Structured findings, validated advisory and supporting evidence | Relational draft, then report | Restore a validated pending result and preserve existing exports |
| Report ID, reasons and human status | State | Resume the correct gate and show the review checklist |

```mermaid
flowchart LR
  Input --> Request --> State
  State --> Parent
  Flow[Transient Flow] --> Parent
  Parent -->|references| Saver[(SQLite checkpoints)]
  Parent -->|content| Draft[(Relational draft)]
  Draft --> Report[(Relational report)]
  Parent -->|timings and counters| Events[(Graph events)]
```

Keep the database, backups, workspace directories and checkpoints private. Original document bytes, conversation history and report excerpts can contain sensitive content. Redaction is heuristic. The event log omits prompt and document content. Checkpoints are local SQLite files and need operating-system access controls.

## 3. SQL graph

```mermaid
flowchart TD
  Load --> Parse --> CTE[Sections and dependencies] --> Rules
  Rules -->|parse warning| Static[Static findings only]
  Rules -->|missing schema| Flag[Flag type and join checks]
  Rules -->|schema available| Mode
  Flag --> Mode{AI selected}
  Mode -->|no| Merge
  Mode -->|yes| Retrieve[Source and Spark guidance]
  Retrieve -->|no safe source| Static
  Retrieve --> Prompt --> Model --> Schema[Pydantic and citations]
  Schema --> Check[One query and known identifiers]
  Check -->|valid| Merge
  Check -->|invalid| Retry{Budget left}
  Schema -->|invalid| Retry
  Retry -->|yes| Model
  Retry -->|no| Static
  Static --> Merge[Count findings by section]
  Merge --> Draft
```

[SQL graph](../dec/orchestration/subgraphs/sql_optimizer_graph.py) calls the same [SQLGlot analysis](../dec/workflows/sql_optimizer/__init__.py) as direct review. The parser masks quoted strings and comments for offsets, splits statements and retains original text. Section extraction uses aliases and parenthesis boundaries. Static checks receive the parsed trees and sections, avoiding a second parse of the input.

The synthetic monthly query has 260 tier CTEs plus net, by_id and qualified. The first projection remains on line 2. The test checks the by_id dependency on net. A missing schema prompts manual verification while source-grounded advice remains possible. An incomplete parse routes to static analysis.

[Advisory validation](../dec/workflows/sql_optimizer/advisory.py) binds model indices to real findings and accepts optional single read-only query drafts. Identifier names must occur in the parsed source or supplied mapping. This conservative check can reject new aliases and cannot prove column ownership or equivalence. Validate grain, null behavior, plan and scan metrics separately. DEC never executes the SQL.

## 4. ETL graph

```mermaid
flowchart LR
  Workbook --> Rows[Extract worksheets and mapping rows]
  Rows --> Analysis[Analyze schema and keys]
  Analysis --> Checks[Generate deterministic checks]
  Checks --> Classify[Classify unresolved rules]
  Classify -->|rules| Dedup
  Classify -->|AI| Evidence[Mapping row and related specifications]
  Evidence --> Scenarios[Generate and validate drafts]
  Scenarios --> Dedup[Remove duplicate scenarios]
  Dedup --> Report[Checks and clarification list]
```

[The ETL graph](../dec/orchestration/subgraphs/etl_test_graph.py) uses the existing [parser](../dec/ingestion/parsers/__init__.py), [mapping analysis](../dec/workflows/mapping_analyzer/__init__.py) and [test generator](../dec/workflows/etl_test_generator/__init__.py). Additional header aliases are JSON lists keyed by canonical fields. For example, set `DEC_MAPPING_ALIASES={"target_column":["Dest Field"]}` before ingesting or reprocessing a workbook.

Rule labels identify conditions, lookups, joins, aggregation, null handling, derived expressions and reconciliation. These are cues for review. They do not define missing business logic. Retrieval includes BRD, PDM, mapping, FSD, technical specifications and quality rules. The AI path samples up to four rules, binding each to a real sheet and row. Every unresolved rule remains available for review. A draft with unsupported schema terms can be rejected. Deduplication retains the first normalized scenario per requirement, target and expectation. Human review is still needed for semantically similar descriptions.

## 5. Knowledge graph

```mermaid
flowchart TD
  Question --> Validate
  Validate -->|unsafe| Block
  Validate -->|accepted| Search[Current workspace and version filters]
  Search --> Fusion[BM25 and similarity rank fusion]
  Fusion --> Assess
  Assess -->|empty| Abstain
  Assess -->|supported| Context
  Context --> Generate --> Cite[Validate evidence IDs]
  Cite -->|valid| Answer
  Cite -->|failure after retries| Excerpts
  Cite -->|empty answer and citations| Abstain
```

[Knowledge graph](../dec/orchestration/subgraphs/knowledge_graph.py) reuses [retrieval](../dec/knowledge/retrieval.py) with optional local Chroma. The retrieval layer applies eligibility, thresholds and context limits. The graph removes empty passages and abstains immediately if none survive. It does not loop through generated search queries. The server resolves display citations against real hits. Conversation ownership and previous-question enrichment remain in Service.converse.

## 6. Bounded inference

[Shared edges](../dec/orchestration/subgraphs/shared.py) call Gateway.prepare, invoke and validate separately. The [gateway](../dec/integrations/gateway.py) retains generate and answer for direct callers. Graph calls use a single attempt per invoke node to avoid multiplying retry budgets. With one configured retry, a failed file gets at most two inference attempts. A batch has a separate allowance per file. Provider calls can repeat if an interrupted child must restart.

```mermaid
flowchart LR
  Prompt -->|disabled or unsafe| Fallback
  Prompt --> Invoke
  Invoke -->|provider error| Budget
  Invoke --> Validate
  Validate -->|bad JSON or references| Budget
  Budget -->|remaining| Retry --> Invoke
  Budget -->|exhausted| Fallback
  Validate -->|valid| Metadata
  Fallback --> Metadata
```

The static SQL sample includes at most eight findings and six dependencies per selected finding. The evidence budget is in characters. It is separate from the model output token limit. A low budget can omit useful context. Authorization is checked before each inference attempt.

## 7. Recovery and review

```mermaid
sequenceDiagram
  participant W as Worker
  participant G as Parent graph
  participant S as SQL store
  participant C as SQLite saver
  participant R as Reviewer
  W->>G: Claim job and invoke
  G->>S: Stage draft by execution ID
  G->>C: Save references at parent boundaries
  G->>S: Publish pending report under active claim
  G->>C: Interrupt at human review gate
  G-->>W: Release worker
  R->>G: Review API with decision and optional note
  G->>G: Recheck membership and independent reviewer
  G->>C: Resume same thread with Command
  G->>S: Update pending report once
  G->>C: Save final review status
```

[Checkpoint configuration](../dec/orchestration/checkpoint.py) derives thread IDs as `dec:<workspace>:<execution>`. Share the same workspace root and relational database between the API and local worker. The file is `<workspace root>/checkpoints/graphs.sqlite`. Protect and restore it alongside the application database. An existing Phase 2 report without graph events uses the original review path.

- **Worker interruption** · A running job can be reclaimed after its lease expires. The parent reads the saved next node. A crash inside a child can replay the entire child. The graph never claims exactly-once provider invocation.
- **Failed job** · The author can select Resume execution on a failed job below three worker attempts. The retry endpoint queues the same job. A successful publication uses the job ID as the report primary key. An already published report is reused on recovery.
- **Review** · A completed job can have a pending report. The worker finished drafting. The graph is paused for a different authorized user. A request for changes requires feedback. The author creates a linked revision with corrected inputs. Approval never runs generated SQL.
- **Chat** · A synchronous question is checkpointed using metadata. An interrupted question must be submitted again. Raw questions are intentionally absent from checkpoint recovery data.
- **Limits** · The graph saver and application database have separate transactions. A lost checkpoint can prevent a pending review from resuming. Restore consistent backups and inspect job, report and thread state before retrying.

## 8. Observability and profiles

[Runtime instrumentation](../dec/orchestration/runtime.py) records start time, elapsed milliseconds, calls, provider-reported tokens, retries and validation failures. [Jobs API](../dec/api/__init__.py) fetches events for the visible workspace jobs. [The browser](../web/app.js) displays the latest node, timed steps and report status. Parent durations include child work, so summing all durations double counts time. Missing token usage remains unavailable.

| Setting | PERSONAL_DEMO | ENTERPRISE_LOCAL |
|---|---|---|
| Intended data | Synthetic rebate examples | Authorized local workspace documents |
| Remote transfer | Off by default | Off by default |
| Hosted calls after opt-in | Configured Groq or compatible endpoint | Compatible URL must exactly match DEC_APPROVED_LLM_ENDPOINT using HTTPS or loopback HTTP |
| Embeddings | Local model directory or enabled compatible endpoint | Local model directory or the same approved compatible endpoint |
| Tracing | Graph tracing disabled | Graph tracing disabled |

Treat the approved URL as administrator-controlled deployment configuration. DEC cannot independently attest organizational approval. Protect configuration and enforce network policy separately. No live endpoint is required to run the graph or review static results.

## 9. Verification

Run `uv run --no-sync python -m unittest discover -v`. The [Phase 3 suite](../tests/test_phase3.py) exercises child graphs independently, workflow routing, retry limits, recovery, permissions, privacy, identifier validation and complex synthetic data. The [browser test](../tests/browser_smoke.py) needs Playwright and a Chromium browser. It runs against a temporary database with hosted transfer disabled.

The local run completed 48 tests with 47 passes and one missing-Tesseract skip. Headless Edge passed. A separate offline sentence-transformers bag-of-words fixture exercised Chroma ingestion and graph retrieval. Model calls in tests were mocked. Live Groq, enterprise endpoints, pretrained semantic quality, real Azure services, PostgreSQL concurrency and production recovery remain unverified.
