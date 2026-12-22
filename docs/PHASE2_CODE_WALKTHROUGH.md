# DEC Phase 2 code walkthrough

Run `uv pip install -r requirements.txt` in the Python 3.12 environment. Run `uv run --no-sync python -m unittest tests.test_phase2 -v` for synthetic checks. In `test_sql_advisory`, a rebate CTE and a projection guide feed a queued review. The injected model proposes a narrower projection. A second response attempts a DELETE and a third simulates timeout. Both preserve the static report. This exercise cannot establish live model quality.

## Local verification on 21 December 2026

Python 3.12 ran 36 tests with 35 passes and one Tesseract-dependent skip. The headless Edge smoke test exercised disabled-provider fallback, reports and chat. The Chroma test used synthetic vectors and reopened the persistent client before retrieval. A separate offline check loaded a tiny bag-of-words sentence-transformers fixture. Groq invocation was mocked. No live provider or pretrained semantic quality evaluation was performed.

## Gateway

```mermaid
flowchart LR
  A[Gateway.generate] --> B{Enabled}
  B -->|No| F[Local fallback]
  B -->|Yes| C[Gateway._chat]
  C --> D[ChatGroq or compatible HTTP or injected mock]
  D --> E[Schema and execution metadata]
  E -->|Exhausted retries| F
```

`dec/core/config.py` loads the settings shared by API and worker. `dec/integrations/gateway.py` keeps remote calls behind explicit consent. The Groq integration uses LangChain with SDK retries disabled. DEC owns the attempt limit and records elapsed milliseconds and successful response token counts when available. The compatible HTTP adapter preserves existing installations. An injected callable allows offline tests without vendor credentials. A single gateway simplifies auditing but has no automatic cross-provider failover.

## Prompt management

```mermaid
flowchart LR
  Task --> PROMPTS --> Version
  PROMPTS --> Instructions --> System
  Schema --> System
  Request --> Data
  Evidence --> Data
  Findings --> Data
  Data --> Sanitize --> User
```

`dec/knowledge/prompts.py` maps ask, mapping, sql_review and tests to a version, task instruction and Pydantic schema. `messages` serializes untrusted input separately from the system contract. Bump versions on edits. A Python registry keeps prompt and schema changes reviewable together. A runtime registry would support faster experiments but require access control and deployment history.

## Chunking and embedding

```mermaid
flowchart LR
  Upload --> parse
  parse --> Pages
  parse --> Rows
  parse --> Sections
  Pages --> Chunks
  Rows --> Chunks
  Sections --> Chunks
  Chunks --> Cache --> Encoder
```

`dec/ingestion/parsers.parse` retains PDF page locations, Word heading styles, Markdown headings, SQL line offsets and common WITH alias boundaries. The existing CSV and Excel parser emits labeled records with worksheet and physical row numbers, including mapping fields. Long pieces use 850-character windows at stride 700. Chunk boundaries are heuristic. SQLGlot in the review workflow provides stronger syntax analysis. Whole-document embeddings would lose row specificity. `Vectors.encode` caches up to 2,048 texts in memory and batches misses with a local-only sentence transformer. Model weights must already exist.

## Chroma indexing

```mermaid
flowchart TD
  Library.ingest --> Commit[Commit document and chunks]
  Commit --> Index[Library._index]
  Reindex --> Index
  Library.manage --> Archive --> Remove
  Library.manage --> Reprocess --> Library.ingest
  Index --> Replace[Vectors.replace]
  Replace --> Chroma
  Remove --> Chroma
  Index --> State[vector_state]
```

`dec/knowledge/vectors.py` derives a collection per workspace and model under `DEC_WORKSPACE_ROOT/vectors`. Replacement deletes that document's old vectors and upserts existing chunk IDs in batches of 64. Identical uploads skip indexing. Library Details can rebuild from stored chunks even without original bytes. Reprocess regenerates chunks when original bytes exist. Archive hides the relational record first. An unavailable index or a different model may leave unreachable vectors on disk. Protect local storage and rebuild when changing model weights. Embedded Chroma avoids a service dependency for single-process use. It lacks an atomic transaction with SQL and should be evaluated separately for distributed deployments.

## Hybrid RAG

```mermaid
flowchart LR
  Metadata --> Eligible[Workspace and revision and category]
  Eligible --> BM25
  Eligible --> Chroma
  Chroma --> IDs[Check against eligible chunk IDs]
  IDs --> Fusion
  BM25 --> Fusion
  Fusion --> Limit[Top k and character budget]
```

`Service.sources` groups active documents by filename using creation time and sequence. Explicit revision selects matching labels. Legacy versions created in the same second with nonnumeric labels may need explicit selection. `Service._search` loads database text and `dec/knowledge/retrieval.retrieve` fuses lexical and dense ranks. Character trigrams provide a local fallback with lexical support. Dense-only hits require similarity of at least 0.55. Reciprocal ranks avoid calibrating incompatible score scales. The in-memory lexical scan costs more as a workspace grows.

## Knowledge Assistant

```mermaid
flowchart LR
  converse --> Ownership --> Followup --> ask
  ask --> Search --> Evidence
  Evidence -->|Empty| Abstain
  Evidence -->|Present| Gateway
  Gateway --> Answer
  Gateway -->|Unavailable| Excerpts
  Answer --> Turns
  Excerpts --> Turns
```

`dec/services/service.py` scopes turns by project and user. Limited follow-up enrichment keeps the prior question available without sending a complete transcript. The chat form supports category, revision and top-k filters. The server resolves citations to file, version, location and excerpt. Extractive mode is easy to audit but requires the reader to synthesize the answer.

## SQL optimization

```mermaid
flowchart LR
  submit --> work_once --> review_sql
  review_sql --> Findings
  Findings --> Context[CTE dependencies and original lines]
  Context --> enhance
  Guides[Workspace Spark guidance] --> enhance
  enhance --> Review --> recommendations --> Report
  Findings --> Report
```

`dec/workflows/sql_optimizer/advisory.py` selects up to eight findings per file with dependencies. Add an authorized Spark guide as Technical Specification or Architecture Document for relevant best practices. `Service.enhance` retrieves nearby source chunks and guidance, limits evidence and deterministic input, and calls the gateway separately for each script. The server restores original lines, section, severity and static category by finding index. Spark categories include Storage, Skew, Spill, Shuffle and Serialization. Some static checks concern readability. A bounded sample controls cost and can miss later issues. The full static review remains available.

## ETL test generation

```mermaid
flowchart LR
  generate_tests --> Deterministic --> Report
  generate_tests --> Rules[rules_for_review] --> Rows
  Rows --> Prompt
  BRD --> Prompt
  PDM --> Prompt
  Prompt --> Tests --> scenarios --> Report
```

`dec/workflows/etl_test_generator/advisory.py` ties generated scenarios to selected mapping records and requires a matching row citation. Up to four unsupported or ambiguous rules are considered. Scenario SQL identifiers are screened against cited text. A missing schema should yield a null SQL draft and explicit gaps. Rules-only generation costs less and is reproducible. Reviewers must verify all expected results and business assumptions.

## Guardrail validation

```mermaid
flowchart TD
  Authorize --> Screen --> Redact --> Generate
  Generate --> Pydantic --> Citations --> SQLGlot
  SQLGlot --> Advisory --> Approval
  Pydantic -->|Invalid| Fallback
  Citations -->|Unknown ID| Fallback
  SQLGlot -->|Invalid query| Fallback
```

`dec/models/ai.py` rejects extra fields and malformed responses. `dec/core/security.py` screens common injection phrases and credential formats. `check_query` accepts a single parsed query for draft SQL. Parsing cannot verify performance, equivalence or safety of execution. ID validation cannot prove a claim follows from a passage. These lightweight checks need human review and cannot replace data-loss prevention. DEC never executes proposed SQL or writes to Azure DevOps.

Jobs retain the existing lease, approval and export flow. Key material includes prompt definitions, retrieval settings, provider, model and current source versions for AI requests. AI jobs bypass cache reuse to avoid stale recommendations after retrieval changes. This costs a call per review. Deterministic results retain the shared TTL cache.
