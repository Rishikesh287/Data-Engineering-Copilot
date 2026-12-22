# DEC Phase 2 interview walkthrough

**Start with a single question.** A rebate analyst uploads two versions of a policy and asks which threshold applies. How does DEC avoid sending both versions to a model? Follow the IDs from ingestion to the answer. Then explain what happens when the model is unavailable.

This guide covers every named Python function and method under `dec/` and in `tests/test_phase2.py` at the time of writing, including nested helpers. It also maps the browser entry points. The [architecture walkthrough](PHASE2_CODE_WALKTHROUGH.md) contains nine diagrams. The source links below point to the implementation, with line numbers from this snapshot.

## A 45-second project explanation

> DEC is a workspace-based data engineering assistant. I extended an existing parser, retrieval engine and report queue. The relational database owns document versions and permissions. Optional local embeddings help find passages with different wording. The assistant combines lexical and semantic results and resolves citations against authorized chunks. SQL and ETL jobs first produce deterministic findings. An explicit AI mode can add recommendations, which the application checks before saving a report for human review. When the model fails, users still get the deterministic work. I tested the provider boundary with mocks and verified local Chroma persistence separately.

## Study paths

- **Ten minutes** · Read the four traces and ranking example. Practice the questions at the end.
- **Thirty minutes** · Open [Service](#service), [Gateway](#gateway), [retrieval](#retrieval) and [vectors](#vectors). Explain the inputs, output and failure path of each method aloud.
- **Code review** · Use the [function index](#function-index) to jump to a module. Set a breakpoint in the linked source and run one synthetic test from the [practice lab](#practice-lab).

## Four traces to draw on a whiteboard

### 1. From workbook to searchable evidence

Suppose sheet Rules has a header on row 1 and a transformation on row 2. Its row number must remain 2 even if later rows are blank.

1. `upload → ingest_upload → Library.ingest` checks rights, size and filename. The file digest identifies an exact repeat within the same workspace and filename. A changed file can become a new revision.
2. `parse → tabular → table_rows → mapping_rows` produces text for retrieval and structured rows for workflows in one pass through the parser pipeline. A chunk gets a source location such as Rules · row 2.
3. The transaction records document identity, original bytes, parsed JSON and chunk rows. A document ID identifies one version. A chunk ID identifies one passage from that version. Reprocessing can change chunk IDs.
4. `_index → Vectors.replace → encode` runs after the SQL commit. A failed embedding does not erase the parsed source. Reindex retries from saved chunks. Reprocess needs original bytes and reruns parsing.

**Interview follow-up** · What if the process crashes between the two stores? The document can remain searchable lexically while the vector index is missing or incomplete. A repair job could compare active chunk IDs with the collection. A transactional outbox would persist the intention to index alongside the document.

### 2. From question to cited answer

Imagine policy.md revision 1 says 100 units and revision 2 says 150. These numbers are fictional.

1. `chat → converse` verifies that a supplied conversation belongs to the user and workspace. A follow-up such as “What about returns?” can inherit the previous question for search.
2. `ask → _search → sources` selects the current active version by filename unless a revision was requested. With the default filters, revision 1 should never reach the prompt. Selecting revision 1 explicitly can recover the older passage.
3. `retrieve` removes flagged text and ranks eligible chunks. `Gateway.generate` receives bounded evidence and a schema. The model can return a chunk ID, for example `c2`, but the server supplies the filename, revision, location and excerpt.
4. A valid answer with citations becomes hosted or mock mode. Empty evidence means abstention. A flagged request is blocked. An unavailable provider or rejected response leads to extractive mode if passages exist. A valid model abstention remains an abstention.

**Interview follow-up** · Could a valid citation still support a wrong answer? Yes. A reply saying 100 can cite the real passage saying 150. ID membership validates provenance. Entailment checks, numeric comparisons and human review address a different problem.

### 3. From SQL script to reviewed recommendation

```sql
WITH paid AS (SELECT * FROM rebates)
SELECT amount FROM paid
```

A common table expression (CTE) names a query within a statement. Here the outer query references paid, and paid reads rebates.

1. `submit` queues the selected IDs and mode. `work_once → claim` reserves a job with a lease. The worker checks the author's permissions again.
2. `run → review_sql` uses SQLGlot to inspect syntax and sections. Masking comments and quoted literals with spaces retains character positions. The projection rule can flag the inner star. The original line and category come from the static finding.
3. In AI mode, `enhance → context` selects findings and dependencies. Related Spark guidance comes from workspace documents. The model sees a bounded sample. The first eight findings per file and four ambiguous ETL rules are upper bounds, and further character limits can reduce coverage.
4. `recommendations → check_query` binds each suggestion to its finding and parses optional draft SQL. The test accepts a candidate selecting amount from rebates and rejects DELETE. The worker saves the report for independent review.

**Interview follow-up** · Would narrowing SELECT * speed this query up? The optimizer may already prune columns. Check the physical scan schema, query plan and bytes read on comparable inputs. Verify output columns, duplicates, nulls and row counts. DEC itself neither runs this experiment nor promises a speedup.

### 4. From ambiguous mapping to a draft ETL scenario

A mapping says “aggregate rebates” without specifying grouping keys. `generate_tests` can still create checks supported by known metadata. It also emits the transformation in `rules_for_review`. The AI path retrieves related business requirements (BRD), physical data model (PDM) and mapping passages. `scenarios` requires the correct mapping row citation.

A defensible draft asks how two payments for the same customer should aggregate, identifies the missing grouping keys and leaves draft SQL null until the rule is known. The report keeps `test_cases` and `ai_scenarios` separate so reviewers can see which assertions came from deterministic rules.

## Ranking by hand

**BM25** emphasizes informative query terms, saturates repeated matches and accounts for chunk length. DEC uses unique query terms, k1 = 1.2 and b = 0.75. Exact names like rebate_id are valuable here. **Embeddings** represent text as vectors. A trained encoder may connect “refund” and “money returned” even when words differ. The fallback character trigrams capture spelling similarity.

**Reciprocal rank fusion (RRF)** adds `1 / (60 + rank)` for every qualifying ranked list. Ranks start at one. Assume all shown matches pass their respective thresholds.

| Chunk | BM25 rank | Similarity rank | Calculation | Score |
|---|---:|---:|---|---:|
| A | 1 | absent | 1/61 | 0.01639 |
| B | 2 | 2 | 1/62 + 1/62 | 0.03226 |
| C | absent | 1 | 1/61 | 0.01639 |

B wins because both signals support it. C can survive without a keyword hit only when real dense similarity reaches 0.55. Similarity above 0.15 participates in ranking, but that lower threshold alone cannot admit a semantic-only result. These scores are ranking signals, never probabilities.

**Cost question** · DEC currently loads workspace chunks and computes lexical statistics in Python. For N eligible chunks and Q distinct query terms, the document-frequency loop does about N × Q membership checks in addition to tokenization. Ranking sorts lists in O(N log N). Returning five passages does not cap the initial scan. A large deployment could push filtering and lexical indexing into a search engine and evaluate recall against a labeled dataset.

## Python concepts to explain while reading

| Construct | DEC example | Why it matters |
|---|---|---|
| `self`, inheritance and `super()` | Service extends Library | A Service instance can call inherited ingestion methods and share the same store. |
| `@dataclass(frozen=True)` | Settings | Creates a constructor and discourages reassignment after startup. |
| `@classmethod` | Settings.from_env | Receives the class as cls and constructs an instance. |
| `@property` | Gateway.enabled | Computes a boolean at access time. Read it without parentheses. |
| `@lru_cache` | encoder and client | Reuses expensive objects within one process. This cache is distinct from the text embedding cache. |
| `yield` | sources and Store.connect | Produces eligible metadata lazily after sorting, or hands control to a with block inside a context manager. |
| Closure | finish, emit, state | A nested helper reads variables from its enclosing function without repeatedly passing them. |
| `**filters` | converse | Forwards optional named settings to ask. The API schema limits accepted fields. |
| `zip(..., strict=True)` | enhance | Raises on mismatched sequence lengths so a report cannot silently lose its paired document. |
| `RLock` | replace calls encode | The same thread can acquire the lock twice. Coordination stops at the process boundary. |
| `async def` and `await` | telemetry | The middleware yields control while waiting for the downstream HTTP handler. Blocking model code remains synchronous. |
| Leading underscore | _doc, _index, _chat | Signals internal use by convention. Permissions must still be checked explicitly. |

## Output contracts

Read [AI models](../dec/models/ai.py), [API models](../dec/models/__init__.py) and [Finding](../dec/workflows/sql_optimizer/__init__.py#L18). These classes declare fields and inherit validation behavior, so they need few explicit methods.

| Type | Responsibility and boundary |
|---|---|
| Strict | Forbids unexpected fields, enables strict types, strips whitespace and limits string length. |
| Citation | Validates the ID, content and location supplied as evidence. The full display record comes from database rows. |
| Answer | Contains answer text, citation IDs and information gaps. The gateway also checks consistency between answer and citations. |
| Execution | Carries provider, model, prompt version, attempts, elapsed time, optional token total and status. |
| Finding | Static observation with original source coordinates and rule metadata. |
| Recommendation and AI Review | A proposed change references a finding index. Review limits the list to ten. An invalid index is rejected during binding. |
| Scenario and Tests | A scenario references an ambiguous rule and supplies expected results, assumptions, missing facts and optional SQL. Tests allows up to sixteen scenarios. |
| Ask and Job | FastAPI input contracts for chat filters and workflow selection. The separate API Review model handles human decisions. |

`model_json_schema()` describes the expected response to the model. `model_validate_json()` checks the returned JSON at runtime. `model_dump()` converts the validated object to ordinary Python data for persistence. A schema can require an explanation field. It cannot guarantee the explanation is correct.

## Function index

The 182 entries below follow the source order within each module. Each signature links to the definition. Read the first sentence as the job of the function and the rest as the design discussion. Nested names such as create_app.chat identify the enclosing function. In these signatures p is usually the project or workspace ID, d is a document ID, s often means settings or a string, and hits are retrieved evidence rows.

[Service](#service) · [Gateway](#gateway) · [Prompts](#prompts) · [Retrieval](#retrieval) · [Vectors](#vectors) · [Library](#library) · [Parsers](#parsers) · [Upload](#upload) · [Folder scanner](#folder-scanner) · [SQL rules](#sql-rules) · [SQL advisory](#sql-advisory) · [ETL rules](#etl-rules) · [ETL advisory](#etl-advisory) · [Workflow dispatch](#workflow-dispatch) · [Mapping analyzer](#mapping-analyzer) · [Reconciliation](#reconciliation) · [Change impact](#change-impact) · [Documentation](#documentation) · [Settings](#settings) · [Security](#security) · [Store](#store) · [FastAPI](#fastapi) · [Worker](#worker) · [CLI](#cli) · [Azure DevOps](#azure-devops) · [MCP client](#mcp-client) · [MCP server](#mcp-server) · [Rebate fixtures](#rebate-fixtures) · [Phase 2 tests](#phase-2-tests)

## Service

[dec/services/service.py](../dec/services/service.py)

[**`Service.__init__(self, store, settings)`**](../dec/services/service.py#L18)

Initializes inherited Library facilities and creates the shared gateway for this service. Composition could separate ingestion from workflow orchestration as the class grows.

[**`Service.create_project(self, user, name)`**](../dec/services/service.py#L22)

Validates the name, creates a workspace ID and folders, inserts project and owner membership and audits. Lazy folder creation avoids unused directories but delays filesystem failures.

[**`Service.grant(self, user, p, username, role)`**](../dec/services/service.py#L33)

Checks administrator rights, target account and permitted role before upserting membership. Central identity groups would reduce manual grants but require synchronization.

[**`Service.sources(self, p, category=None, revision=None)`**](../dec/services/service.py#L49)

Yields eligible metadata for each filename after sorting active, successfully parsed versions by time and sequence. Explicit revision filters precede family selection. A database window function would reduce Python memory use. A generator here still sorts materialized rows.

[**`Service._search(self, p, question, category=None, revision=None, top_k=None, exclude=None)`**](../dec/services/service.py#L72)

Gets eligible document IDs, selects workspace chunks, optionally excludes the reviewed source, and passes rows and budgets to retrieve. A SQL join with filtered current versions would avoid loading discarded text. This internal method relies on an authorized caller.

[**`Service.ask(self, user, p, question, category=None, revision=None, top_k=None)`**](../dec/services/service.py#L92)

Authorizes, validates the question, screens injection and searches. No hits cause abstention. Valid model citations select database excerpts. Provider failure returns up to three excerpts. Always calling a model would add latency even when evidence is absent.

[**`Service.converse(self, user, p, question, conversation=None, **filters)`**](../dec/services/service.py#L138)

Checks conversation ownership, enriches certain follow-ups with the previous question, calls ask and persists the turn. A rolling summary could handle longer dialogues but may introduce drift.

[**`Service.submit(self, user, p, kind, ids, options=None, prior=None)`**](../dec/services/service.py#L169)

Checks write permission, review mode, document types, batch size and revision ownership. Inserts a queued job and returns its ID. Synchronous execution is simpler for short tasks but ties up the request.

[**`Service.claim(self)`**](../dec/services/service.py#L213)

Uses a conditional UPDATE with RETURNING to claim queued or expired jobs. A lease and claim token protect publication. PostgreSQL SKIP LOCKED can improve throughput but is less portable to SQLite.

[**`Service.enhance(self, p, kind, ids, result)`**](../dec/services/service.py#L235)

Processes each report separately, selects findings or ambiguous rules, retrieves source and related evidence, calls generate and validates the advisory. Failures retain deterministic output. A separate worker per script would improve parallelism but complicate batch assembly.

[**`Service.work_once(self)`**](../dec/services/service.py#L338)

Claims a job, rechecks permission, computes a configuration-aware key, runs deterministic workflows, optionally enhances, then records the report under a guarded claim. AI bypasses cache reuse. A queue broker can scale better but adds infrastructure.

[**`Service.report(self, user, p, id_)`**](../dec/services/service.py#L438)

Authorizes and fetches by both project and report ID before decoding stored JSON. Row-level database policies would provide a second isolation layer but require backend-specific configuration.

[**`Service.review(self, user, p, id_, status, note)`**](../dec/services/service.py#L446)

Enforces independent review and feedback on changes requested. Conditional updates protect pending state. A configurable approval engine would support multi-stage reviews at greater complexity.

## Gateway

[dec/integrations/gateway.py](../dec/integrations/gateway.py)

[**`Gateway.__init__(self, settings, provider=None)`**](../dec/integrations/gateway.py#L14)

Stores settings and an optional callable. Dependency injection lets a test provide a reply without a network call. A provider interface with typed methods would suit several vendors.

[**`Gateway.enabled(self)`**](../dec/integrations/gateway.py#L19)

Checks whether chat can run. Mock needs an injected provider. Hosted paths require permission, a model and provider-specific settings. A startup-only check would prevent running offline when configuration is incomplete.

[**`Gateway.can_embed(self)`**](../dec/integrations/gateway.py#L34)

Checks the independent hosted embedding path. It needs compatible mode, consent, URL and embedding model. Separate embedding credentials would let deployments isolate vendors.

[**`Gateway.request(self, path, body)`**](../dec/integrations/gateway.py#L42)

Sends authenticated JSON to the configured endpoint with a timeout, redirects off and environment proxies disabled. A shared HTTP client would reuse sockets but needs lifecycle management.

[**`Gateway.embed(self, texts)`**](../dec/integrations/gateway.py#L51)

Redacts input, requests embeddings, orders by returned index and checks dimensions and numeric values. Returns None on handled failures so retrieval can continue. Local embeddings avoid document transfer but need model files and compute.

[**`Gateway._chat(self, turns)`**](../dec/integrations/gateway.py#L75)

Chooses the injected callable, LangChain ChatGroq or compatible HTTP. Returns text and optional token count. A provider registry would reduce branching once there are more adapters.

[**`Gateway.generate(self, task, request, hits, findings=None)`**](../dec/integrations/gateway.py#L104)

Builds evidence records, checks input, calls the selected provider and validates JSON, safety and citation membership. Returns a pair of payload and execution metadata. Provider-native structured output can improve formatting, while server-side validation still enforces DEC rules.

[**`Gateway.generate.finish(value, status, attempts=0, tokens=None)`**](../dec/integrations/gateway.py#L109)

Nested helper captures start time, settings and prompt version. It gives disabled, successful and failed attempts the same return shape. A decorator could time several methods but would need task-specific status information.

[**`Gateway.answer(self, question, evidence)`**](../dec/integrations/gateway.py#L157)

Thin knowledge-answer wrapper returning the payload only. Keeps callers that expect a dictionary or None working. New callers use generate directly to retain execution details.

## Prompts

[dec/knowledge/prompts.py](../dec/knowledge/prompts.py)

[**`sanitize(value)`**](../dec/knowledge/prompts.py#L30)

Walks nested lists and dictionaries to redact string values before JSON encoding and to inspect output. Redacting one serialized blob risks missing escaped values. Schema-based allowlists are stronger for known sensitive fields.

[**`messages(task, request, evidence, findings)`**](../dec/knowledge/prompts.py#L40)

Builds system instructions plus JSON schema separately from the user data containing request, evidence and findings. A LangChain prompt template offers reusable composition but adds another abstraction for two messages.

## Retrieval

[dec/knowledge/retrieval.py](../dec/knowledge/retrieval.py)

[**`terms(s)`**](../dec/knowledge/retrieval.py#L37)

Lowercases and extracts ASCII word tokens, preserving underscores in identifiers such as rebate_id. Removes frequent English words. A multilingual tokenizer improves language coverage but can split technical identifiers.

[**`features(s)`**](../dec/knowledge/retrieval.py#L41)

Counts overlapping three-character windows of normalized terms. This helps spelling and partial matches without model weights. Edit distance is another option for short names but costs more per pair.

[**`cosine(a, b)`**](../dec/knowledge/retrieval.py#L46)

Computes normalized dot products for dense lists or sparse counters, guarding empty and zero vectors. Cosine focuses on direction. Raw dot product also rewards magnitude.

[**`retrieve(question, chunks, gateway=None, k=5, vectors=None, workspace=None, budget=6000)`**](../dec/knowledge/retrieval.py#L58)

Filters suspicious chunks, computes BM25, picks a similarity backend, fuses ranks and applies evidence, count and character limits. A learned reranker could improve precision given labels, time and compute. See the worked example above.

## Vectors

[dec/knowledge/vectors.py](../dec/knowledge/vectors.py)

[**`encoder(model)`**](../dec/knowledge/vectors.py#L9)

Caches up to two SentenceTransformer instances by model. Loading weights for each query would hurt latency. A model service can share memory across workers but introduces another failure point.

[**`client(path)`**](../dec/knowledge/vectors.py#L16)

Caches up to four persistent Chroma clients by path and disables anonymized telemetry. A hosted vector service can handle distributed access but needs network controls.

[**`Vectors.__init__(self, root, model)`**](../dec/knowledge/vectors.py#L24)

Stores the vector directory, selected model, in-memory cache and reentrant lock. One instance per library keeps setup local. A shared service could coordinate multiple processes.

[**`Vectors.collection(self, p)`**](../dec/knowledge/vectors.py#L30)

Hashes workspace ID and model into a collection name and selects cosine distance. Different models can have incompatible dimensions. A shared collection with tenant filters simplifies administration but increases reliance on correct filtering. Hashing alone provides no authorization.

[**`Vectors.encode(self, texts)`**](../dec/knowledge/vectors.py#L36)

Deduplicates missing texts, encodes batches of 32 with normalization and restores input order. Evicts oldest inserted entries above 2,048. A persistent cache saves work after restart but requires model versioning and retention policies.

[**`Vectors.replace(self, p, d, chunks)`**](../dec/knowledge/vectors.py#L47)

Under the same lock, deletes a document's previous vectors and upserts chunks in groups of 64. An empty list removes archived content. Versioned shadow collections could avoid a search gap during failure but need extra disk and cleanup.

[**`Vectors.search(self, p, query, rows, k)`**](../dec/knowledge/vectors.py#L59)

Embeds the query, restricts Chroma by workspace and document IDs, then intersects returned chunk IDs with eligible rows. Converts cosine distance to similarity. Searching every vector exactly could improve recall on tiny collections but costs more as they grow.

## Library

[dec/ingestion/ingestion_service.py](../dec/ingestion/ingestion_service.py)

[**`Library.__init__(self, store, settings)`**](../dec/ingestion/ingestion_service.py#L20)

Stores relational persistence and settings, resolves the workspace root and creates a lazy vector adapter. Constructor injection makes temporary test databases possible. A global singleton complicates isolation.

[**`Library.reindex(self, user, p, d)`**](../dec/ingestion/ingestion_service.py#L32)

Checks write access and resolves an active parsed document, then indexes its stored chunks. Reprocessing from original bytes is useful when parsing changes but is unnecessary for switching embedding models.

[**`Library._index(self, p, d, remove=False)`**](../dec/ingestion/ingestion_service.py#L37)

Records indexing state, loads chunks or an empty removal list and delegates to Vectors.replace. Failure leaves relational text usable. A durable outbox could retry interrupted indexing after process crashes.

[**`Library._index.state(status)`**](../dec/ingestion/ingestion_service.py#L41)

Nested upsert records model and status in vector_state and returns that status. A separate event log would preserve history but cost more storage.

[**`Library.inbox(self, p)`**](../dec/ingestion/ingestion_service.py#L59)

Validates the workspace ID, rejects linked folders and creates uploads, processed, failed, reports and legacy documents directories. A managed object store would better suit distributed workers.

[**`Library.documents(self, user, p)`**](../dec/ingestion/ingestion_service.py#L74)

Lists active metadata with chunk count and model-specific index status. Two queries keep content out of the listing. A single aggregate join could give a more consistent snapshot during concurrent ingestion.

[**`Library._doc(self, p, d)`**](../dec/ingestion/ingestion_service.py#L104)

Fetches parsed JSON scoped by project and document, excluding archives and rejecting failed parses. Passing full document objects between requests could avoid reads but increases stale-data risk.

[**`Library.ingest(self, user, p, filename, data, revision='', category='Other', source='FILE_UPLOAD', repository=None, *, reprocess=False)`**](../dec/ingestion/ingestion_service.py#L116)

Validates and hashes bytes, checks duplicates, parses, assigns a revision, saves original bytes, metadata and chunks transactionally, then indexes. An asynchronous pipeline improves upload latency but requires pending states and retry handling.

[**`Library.manage(self, user, p, d, archive=False)`**](../dec/ingestion/ingestion_service.py#L281)

Archives after checking active job references or reprocesses original bytes through ingest. A soft archive preserves reports and auditability. Hard deletion would require a retention and dependency policy.

[**`Library.scan(self, user, p, category='Other', revision='')`**](../dec/ingestion/ingestion_service.py#L316)

Forwards a folder scan to the scanner so HTTP and local flows use the same library behavior. A filesystem watcher can automate discovery but must handle incomplete writes.

## Parsers

[dec/ingestion/parsers/__init__.py](../dec/ingestion/parsers/__init__.py)

[**`norm(x)`**](../dec/ingestion/parsers/__init__.py#L33)

Canonicalizes headers to lowercase underscore names so common spreadsheet variants align. Explicit source templates give stricter contracts but require configuration.

[**`row_text(row)`**](../dec/ingestion/parsers/__init__.py#L37)

Serializes each row as labeled key-value pairs. Labels make individual rows searchable outside the worksheet. JSON preserves structure more precisely but adds prompt overhead.

[**`table_rows(rows, settings)`**](../dec/ingestion/parsers/__init__.py#L41)

Validates unique headers and cell limits, skips blank rows, redacts sensitive values and preserves physical row numbers. A dataframe simplifies bulk analysis but may coerce IDs or obscure source row numbers.

[**`mapping_rows(rows, numbers)`**](../dec/ingestion/parsers/__init__.py#L72)

Resolves aliases and creates canonical mapping records when required fields are present. An explicit schema registry could distinguish ambiguous layouts but adds onboarding work.

[**`_validate_archive(data)`**](../dec/ingestion/parsers/__init__.py#L87)

Checks Office ZIP expansion before opening the document. A sandboxed parser process could enforce stronger memory and CPU limits at higher operational cost.

[**`_ocr(page)`**](../dec/ingestion/parsers/__init__.py#L94)

Uses the local OCR path on an image page when text extraction is insufficient. Cloud OCR can improve difficult layouts but transfers document data and incurs cost.

[**`pdf(data, settings, ext)`**](../dec/ingestion/parsers/__init__.py#L107)

Extracts text per page with page and raster limits, tracks OCR use and preserves source locations. Layout-aware parsing can recover complex tables at higher cost.

[**`word(data, settings, ext)`**](../dec/ingestion/parsers/__init__.py#L131)

Reads Word paragraphs and tables, marking styled headings for later section detection. Traversing raw XML could preserve richer layout but requires more format-specific code.

[**`tabular(data, settings, ext)`**](../dec/ingestion/parsers/__init__.py#L149)

Reads CSV or spreadsheets, iterates worksheets and builds tables, mappings and row-level text from one representation. Separate file-specific pipelines could optimize formats but risk inconsistent semantics.

[**`plain(data, settings, ext)`**](../dec/ingestion/parsers/__init__.py#L182)

Decodes UTF-8 with optional BOM for text, Markdown, Python and SQL. Automatic encoding detection supports more files but can silently misread text.

[**`validate_file(filename, data, settings)`**](../dec/ingestion/parsers/__init__.py#L201)

Rejects unsafe names, unsupported extensions and invalid sizes. File signatures could add validation because an extension alone is weak evidence of format.

[**`parse(filename, data, settings)`**](../dec/ingestion/parsers/__init__.py#L212)

Dispatches through PARSERS, redacts text, limits extracted size and splits pages or sections into overlapping windows. Token-aware splitting would track model limits more accurately but requires tokenizer choice.

## Upload

[dec/ingestion/file_upload.py](../dec/ingestion/file_upload.py)

[**`ingest_upload(service, user, p, file, revision, category)`**](../dec/ingestion/file_upload.py#L8)

Reads a bounded upload and hands it to the library. Centralizing ingestion prevents different validation rules for each input path. Streaming to temporary storage would reduce peak memory for larger files.

## Folder scanner

[dec/ingestion/folder_scanner.py](../dec/ingestion/folder_scanner.py)

[**`scan_folder(service, user, p, category='Other', revision='')`**](../dec/ingestion/folder_scanner.py#L8)

Checks write permission and scans uploads plus legacy documents without recursion. Skips linked or unsupported files, ingests eligible bytes and records per-file results. A one-time move would simplify discovery but risks collisions and lost references.

## SQL rules

[dec/workflows/sql_optimizer/__init__.py](../dec/workflows/sql_optimizer/__init__.py)

[**`review_sql(sql, filename='query.sql', options=None)`**](../dec/workflows/sql_optimizer/__init__.py#L175)

Redacts, masks comments and quoted strings while preserving offsets, checks configured rules and parses Databricks statements with SQLGlot. Produces sections, findings, warnings and formatted SQL. AST-only checks reduce pattern false positives but lose some coverage when parsing fails.

[**`review_sql.emit(code, offset)`**](../dec/workflows/sql_optimizer/__init__.py#L201)

Maps an offset to a line and section and creates a validated Finding with severity, category and guidance. Uses enclosing state so rules share consistent formatting. A dedicated builder class would be easier to unit-test independently.

[**`review_sql.describe(node, name, lo, hi)`**](../dec/workflows/sql_optimizer/__init__.py#L254)

Extracts section boundaries, referenced tables, dependencies, joins, filters and aggregates from a parsed node. A full lineage graph could resolve nested scopes more precisely but needs catalog context.

[**`review_sql.describe.render(e)`**](../dec/workflows/sql_optimizer/__init__.py#L255)

Renders an AST expression in Databricks syntax for readable dependencies. Keeping raw AST objects would make reports harder to serialize.

## SQL advisory

[dec/workflows/sql_optimizer/advisory.py](../dec/workflows/sql_optimizer/advisory.py)

[**`check_query(sql)`**](../dec/workflows/sql_optimizer/advisory.py#L7)

Parses optional suggested SQL in Databricks dialect, requiring one query and rejecting disallowed nodes. A database EXPLAIN would check more engine-specific details but requires access to a live system.

[**`context(report)`**](../dec/workflows/sql_optimizer/advisory.py#L19)

Selects the first eight findings and attaches up to six dependencies per matching section. Severity-aware sampling could prioritize critical findings. The current order can omit later issues.

[**`recommendations(output, items)`**](../dec/workflows/sql_optimizer/advisory.py#L27)

Uses the returned finding index to recover trusted original SQL line, file, section, category and severity. Validates proposed queries before combining fields. Stable finding IDs would survive reordering better than positional references.

## ETL rules

[dec/workflows/etl_test_generator/__init__.py](../dec/workflows/etl_test_generator/__init__.py)

[**`generate_tests(doc)`**](../dec/workflows/etl_test_generator/__init__.py#L9)

Derives repeatable draft checks from canonical mapping rows and surfaces unsupported or ambiguous rules for review. A metadata-driven rule engine would make business customization easier but requires rule governance.

[**`generate_tests.add(category, target, sql, expected, rationale)`**](../dec/workflows/etl_test_generator/__init__.py#L16)

Appends a consistent test record with sequential TC identifier, target, SQL, expected result and rationale. A Pydantic test-case class could validate every deterministic record at extra cost.

## ETL advisory

[dec/workflows/etl_test_generator/advisory.py](../dec/workflows/etl_test_generator/advisory.py)

[**`scenarios(output, items, hits)`**](../dec/workflows/etl_test_generator/advisory.py#L4)

Resolves rule_index, requires the matching source row citation, validates draft SQL and screens identifiers against cited text. A catalog-aware resolver would handle aliases and types more reliably. A word match alone cannot establish schema correctness.

## Workflow dispatch

[dec/workflows/__init__.py](../dec/workflows/__init__.py)

[**`run(kind, docs, options)`**](../dec/workflows/__init__.py#L12)

Dispatches a validated workflow kind. SQL review runs once per document and returns a single result or a reviews list. A dispatch registry would help when workflows become plugin-based.

## Mapping analyzer

[dec/workflows/mapping_analyzer/__init__.py](../dec/workflows/mapping_analyzer/__init__.py)

[**`mapping(doc)`**](../dec/workflows/mapping_analyzer/__init__.py#L7)

Requires a recognized mapping and returns its rows. Guessing fields could support irregular templates but risks incorrect relationships.

[**`key(r)`**](../dec/workflows/mapping_analyzer/__init__.py#L15)

Forms a case-insensitive target-table and target-column tuple for matching. A stable field ID could also track renames.

[**`truth(v)`**](../dec/workflows/mapping_analyzer/__init__.py#L19)

Normalizes common affirmative primary-key markers. Strict enums would be clearer but reject varied spreadsheet conventions.

[**`required(v)`**](../dec/workflows/mapping_analyzer/__init__.py#L23)

Recognizes non-null markers in nullable fields. Explicit booleans would remove ambiguity if input templates were controlled.

[**`ident(s)`**](../dec/workflows/mapping_analyzer/__init__.py#L27)

Validates one to three identifier parts and backtick-quotes them for SQL drafts. An AST builder could represent a wider dialect safely.

[**`column(s)`**](../dec/workflows/mapping_analyzer/__init__.py#L34)

Requires an unqualified column before applying identifier validation. Allowing arbitrary qualified names would complicate table binding.

[**`analyze_mapping(doc)`**](../dec/workflows/mapping_analyzer/__init__.py#L40)

Groups mapping metadata and reports quality issues. A data catalog could validate the mapping against actual tables but requires a connection.

## Reconciliation

[dec/workflows/reconciliation/__init__.py](../dec/workflows/reconciliation/__init__.py)

[**`reconcile(a, b, keys)`**](../dec/workflows/reconciliation/__init__.py#L6)

Compares two snapshots by key, reporting duplicate, missing and differing rows. Distributed SQL joins would suit data larger than memory.

[**`reconcile.snapshot(d)`**](../dec/workflows/reconciliation/__init__.py#L10)

Requires one nonempty table with the specified keys. A worksheet selector could support multi-sheet snapshots.

[**`reconcile.index(rows)`**](../dec/workflows/reconciliation/__init__.py#L23)

Groups rows under tuple keys and counts missing keys. Keeping lists preserves duplicates. A single-value dictionary would silently overwrite them.

## Change impact

[dec/workflows/change_impact/__init__.py](../dec/workflows/change_impact/__init__.py)

[**`compare(a, b)`**](../dec/workflows/change_impact/__init__.py#L7)

Compares mappings by target identity and otherwise uses a text diff. Semantic lineage comparison could detect renames but requires stronger metadata.

## Documentation

[dec/workflows/documentation/__init__.py](../dec/workflows/documentation/__init__.py)

[**`summarize(doc)`**](../dec/workflows/documentation/__init__.py#L4)

Returns excerpts from up to twelve pages with source locations. A generative summary could synthesize topics but requires additional grounding checks.

[**`documentation(doc)`**](../dec/workflows/documentation/__init__.py#L15)

Builds a technical specification from mapping analysis or falls back to excerpts. A custom document template would improve presentation at maintenance cost.

## Settings

[dec/core/config.py](../dec/core/config.py)

[**`Settings.__post_init__(self)`**](../dec/core/config.py#L40)

Runs after the frozen dataclass constructor. Rejects invalid retry, timeout, temperature, token and retrieval limits before the first request. Pydantic Settings could express these constraints declaratively at the cost of a configuration dependency.

[**`Settings.from_env(cls)`**](../dec/core/config.py#L54)

Loads optional dotenv values and converts environment strings to a Settings instance. A class method can construct cls for subclasses. A deployment secret manager offers rotation but needs a runtime integration.

## Security

[dec/core/security.py](../dec/core/security.py)

[**`password_hash(password, salt=None)`**](../dec/core/security.py#L27)

Derives a salted scrypt password verifier. A managed identity service could remove local password storage entirely.

[**`validate_password(password, policy)`**](../dec/core/security.py#L36)

Applies configured length and character rules to new passwords. A central identity policy would simplify enforcement across applications.

[**`reset_password(store, name, password, policy)`**](../dec/core/security.py#L51)

Updates the verifier, invalidates sessions and records an administrative reset in one transaction. A self-service recovery flow would need verified identity.

[**`create_user(store, name, password, policy=None)`**](../dec/core/security.py#L67)

Normalizes and validates the username, checks policy and stores a password verifier. Directory provisioning could centralize account creation.

[**`digest(token)`**](../dec/core/security.py#L80)

Hashes a high-entropy session token for lookup so the raw bearer secret is absent from session rows. A managed session store could handle expiry.

[**`login(store, name, password, seconds)`**](../dec/core/security.py#L84)

Checks credentials, creates a random token and saves its digest and expiry. Server-side sessions support immediate revocation. Stateless tokens reduce lookups but make revocation harder.

[**`authenticate(store, token)`**](../dec/core/security.py#L99)

Resolves an unexpired session and returns the user. This answers who is calling. A federated identity token would move verification outside DEC.

[**`authorize(store, user, project, action='read')`**](../dec/core/security.py#L109)

Checks membership and role permissions for a project and action. This answers what the user may do. Database row-level security could add enforcement beneath application code.

[**`sensitive_field(name)`**](../dec/core/security.py#L130)

Recognizes credential-like column names to mask whole cells. A data classification catalog could recognize more domain-specific fields.

[**`injection(text)`**](../dec/core/security.py#L134)

Screens common hostile instruction patterns. This is a heuristic with both false positives and misses. A classifier might broaden detection but requires evaluation and still needs access controls.

[**`redact(text)`**](../dec/core/security.py#L138)

Replaces recognizable credentials in strings. A dedicated DLP service could cover more formats but adds a sensitive processing dependency.

## Store

[dec/repositories/store.py](../dec/repositories/store.py)

[**`uid()`**](../dec/repositories/store.py#L33)

Generates UUID-derived identifiers without a database round trip. Sequential keys improve locality but need coordination.

[**`now()`**](../dec/repositories/store.py#L37)

Returns integer epoch seconds for persisted timestamps and leases. Higher precision would reduce same-second ties. Elapsed time uses monotonic clocks elsewhere.

[**`dumps(x)`**](../dec/repositories/store.py#L41)

Encodes compact Unicode JSON for storage. Typed relational columns are easier to query for stable fields.

[**`loads(x)`**](../dec/repositories/store.py#L45)

Decodes persisted JSON for services. Schema-validated loading would catch incompatible historic payloads earlier.

[**`Connection.__init__(self, raw, pg)`**](../dec/repositories/store.py#L50)

Wraps a driver connection and records the backend. A full ORM offers richer dialect support at additional complexity.

[**`Connection.execute(self, sql, params=())`**](../dec/repositories/store.py#L53)

Adapts parameter placeholders for PostgreSQL while keeping values bound separately. Literal question marks would complicate this simple replacement. A SQL toolkit could handle dialects explicitly.

[**`Store.__init__(self, url)`**](../dec/repositories/store.py#L58)

Detects PostgreSQL URLs and creates local parent folders for SQLite. Separate backend classes would isolate differences if they grow.

[**`Store.connect(self)`**](../dec/repositories/store.py#L65)

Yields a transaction, commits success, rolls back errors and closes the connection. A connection pool would reduce setup cost under concurrency.

[**`Store.initialize(self)`**](../dec/repositories/store.py#L85)

Initializes additive schema and performs legacy SQLite backup checks. A migration framework offers more control over schema evolution.

[**`Store.one(self, sql, args=())`**](../dec/repositories/store.py#L107)

Fetches one record as a dictionary or None. Raising on absence is useful where every lookup must succeed.

[**`Store.all(self, sql, args=())`**](../dec/repositories/store.py#L112)

Materializes rows as dictionaries. A cursor iterator would bound memory for large result sets.

[**`Store.audit(self, actor, project, event, detail='')`**](../dec/repositories/store.py#L116)

Persists actor, workspace, event and detail for traceability. An external append-only log would improve tamper resistance.

[**`Store.rate(self, key, limit)`**](../dec/repositories/store.py#L122)

Atomically counts hits in minute buckets and removes old counters. Fixed windows can allow bursts across boundaries. A token bucket smooths traffic.

## FastAPI

[dec/api/__init__.py](../dec/api/__init__.py)

[**`create_app(settings=None)`**](../dec/api/__init__.py#L50)

Creates settings, store, service, routes and static frontend in one app factory. Tests can inject temporary settings. A module-level instance is shorter but risks writing to a real database at import.

[**`create_app.loop()`**](../dec/api/__init__.py#L57)

Polls work_once, pauses when idle and backs off on errors. Polling keeps setup simple. A message queue would wake workers immediately.

[**`create_app.lifespan(app)`**](../dec/api/__init__.py#L67)

Starts the optional daemon worker at startup and signals it to stop on shutdown. The yield separates startup and teardown. A separate worker process avoids tying work to HTTP server lifetime.

[**`create_app.invalid_input(request, e)`**](../dec/api/__init__.py#L89)

Converts request validation failures into a short HTTP 422 naming the field. Detailed validation payloads help debugging but can echo sensitive values.

[**`create_app.value_error(request, e)`**](../dec/api/__init__.py#L99)

Redacts and truncates application validation errors before returning 422. Typed error codes would help clients localize messages.

[**`create_app.forbidden(request, e)`**](../dec/api/__init__.py#L103)

Maps permission denial to 403 so clients can distinguish access issues. A uniform 404 is another policy for hiding object existence.

[**`create_app.not_found(request, e)`**](../dec/api/__init__.py#L107)

Maps missing resources to 404. Returning an empty object would obscure the difference between absent and empty data.

[**`create_app.telemetry(request, call_next)`**](../dec/api/__init__.py#L111)

Wraps requests with timing, request IDs, protective headers and route-level logging. Middleware avoids repeated route code. An API gateway can apply cross-service policies but lacks application details.

[**`create_app.current(request: Request, credentials: HTTPAuthorizationCredentials | None=bearer)`**](../dec/api/__init__.py#L143)

Resolves a bearer token to a user and enforces per-user limits. FastAPI Depends reuses this boundary. Middleware could protect every route but would need explicit public exceptions.

[**`create_app.home()`**](../dec/api/__init__.py#L163)

Serves the browser entry page. A CDN could offload static delivery but requires deployment coordination.

[**`create_app.health()`**](../dec/api/__init__.py#L167)

Exposes a health probe. A deeper readiness probe could check dependencies but increases probe cost.

[**`create_app.metrics(user=principal)`**](../dec/api/__init__.py#L172)

Returns authenticated project count, backend and gateway enablement. A global dashboard would require stronger administrative authorization.

[**`create_app.prometheus(request: Request)`**](../dec/api/__init__.py#L181)

Exposes protected monitoring output. Pushing metrics to a collector avoids inbound scraping but adds client configuration.

[**`create_app.sign_in(body: Login, request: Request)`**](../dec/api/__init__.py#L195)

Rate-limits login by address and issues a bearer token on success. SSO would delegate user lifecycle and authentication.

[**`create_app.logout(request: Request, user=principal)`**](../dec/api/__init__.py#L205)

Deletes the digest of this session to revoke it. Revoking all sessions would also disconnect other devices.

[**`create_app.me(user=principal)`**](../dec/api/__init__.py#L213)

Returns the resolved identity so the UI can restore a session. Embedding identity in a signed token reduces lookups but complicates freshness.

[**`create_app.preferences(user=principal)`**](../dec/api/__init__.py#L217)

Exposes categories, rule titles, password policy and nonsecret provider settings. Hardcoding options in JavaScript would allow frontend and backend drift.

[**`create_app.change(body: PasswordChange, user=principal)`**](../dec/api/__init__.py#L230)

Handles authenticated password change. A central identity provider could own this flow and associated policy.

[**`create_app.projects(user=principal)`**](../dec/api/__init__.py#L248)

Lists projects available through membership. Returning every project and filtering in the browser would disclose names.

[**`create_app.project(body: Project, user=principal)`**](../dec/api/__init__.py#L255)

Creates a project through the service. A provisioning job could handle expensive future setup.

[**`create_app.grant(p: str, body: Grant, user=principal)`**](../dec/api/__init__.py#L259)

Delegates membership changes to service-level authorization. A central directory could own group membership.

[**`create_app.members(p: str, user=principal)`**](../dec/api/__init__.py#L264)

Returns scoped users and roles for the workspace UI. Pagination would suit large directories.

[**`create_app.documents(p: str, user=principal)`**](../dec/api/__init__.py#L272)

Returns document metadata through Library.documents. Lazy detail fetching avoids transferring original bytes in a list.

[**`create_app.upload(p: str, file: UploadFile=upload_field, revision: str=Form(''), category: Category=category_field, user=principal)`**](../dec/api/__init__.py#L276)

Accepts multipart file and form fields, then passes them to ingest_upload. Direct-to-object-storage uploads are useful for large files but need a completion protocol.

[**`create_app.folder(p: str, user=principal)`**](../dec/api/__init__.py#L286)

Returns the authorized server uploads path for Copy Folder Path. A remote deployment might expose a workspace URI instead.

[**`create_app.scan(p: str, category: Category='Other', revision: str='', user=principal)`**](../dec/api/__init__.py#L291)

Starts the shared nonrecursive folder scan. A queued scan would tolerate longer runs but require progress reporting.

[**`create_app.preview(p: str, d: str, user=principal)`**](../dec/api/__init__.py#L295)

Returns parsed preview pages. Serving original bytes would preserve formatting but expose unredacted content.

[**`create_app.reindex(p: str, d: str, user=principal)`**](../dec/api/__init__.py#L300)

Requests vector rebuilding for one stored version. Bulk reindex jobs would help large migrations.

[**`create_app.connection_test(p: str, user=principal)`**](../dec/api/__init__.py#L304)

Uses a synthetic rebate fact and returns execution metadata. This checks the configured chat path. A TCP probe would miss schema failures. Even a successful response here cannot establish factual accuracy.

[**`create_app.reprocess(p: str, d: str, user=principal)`**](../dec/api/__init__.py#L311)

Runs the existing parser again on stored bytes. Reindex alone is cheaper when only the vector model changes.

[**`create_app.archive(p: str, d: str, user=principal)`**](../dec/api/__init__.py#L315)

Requests an authorized soft archive. A purge would need separate retention controls.

[**`create_app.azure(p: str, body: RepositoryRequest, probe: bool=True, user=principal)`**](../dec/api/__init__.py#L319)

Calls the scoped Azure adapter for probing or importing. Cloning an entire repository would increase local exposure and storage.

[**`create_app.chat(p: str, body: Ask, user=principal)`**](../dec/api/__init__.py#L323)

Maps Ask fields to converse, including category, revision and top_k. A stateless ask endpoint could omit conversation storage but would lose follow-up context.

[**`create_app.job(p: str, body: Job, user=principal)`**](../dec/api/__init__.py#L335)

Maps Job fields to submit and returns a job ID with HTTP 202. Holding the connection open would simplify a tiny demo but make retries ambiguous.

[**`create_app.jobs(p: str, user=principal)`**](../dec/api/__init__.py#L353)

Returns workspace job state for polling. Server-sent events could reduce repeated requests.

[**`create_app.reports(p: str, user=principal)`**](../dec/api/__init__.py#L361)

Lists project report summaries. Full report payloads here would increase page-load size.

[**`create_app.report(p: str, id_: str, user=principal)`**](../dec/api/__init__.py#L369)

Loads one authorized report through the service. A presigned artifact link would improve large downloads but introduce expiry handling.

[**`create_app.review(p: str, id_: str, body: Review, user=principal)`**](../dec/api/__init__.py#L373)

Maps a reviewer decision to the service. Placing the approval logic in the endpoint alone would make other entry points inconsistent.

[**`create_app.export(p: str, id_: str, format: str='json', user=principal)`**](../dec/api/__init__.py#L378)

Builds JSON, Word or PDF from the stored report. Rendering on demand avoids stale files. Pre-rendered exports lower repeated CPU cost.

[**`create_app.export.append(value, depth=0)`**](../dec/api/__init__.py#L397)

Recursively renders nested structures in Word with headings and paragraphs. A fixed template gives more visual control but must evolve with each result schema.

[**`create_app.audit(p: str, user=principal)`**](../dec/api/__init__.py#L452)

Returns recent audit entries to workspace admins. A dedicated audit store would support longer retention and advanced querying.

[**`__getattr__(name)`**](../dec/api/__init__.py#L463)

Lazily creates the ASGI app when the module attribute app is requested. This avoids database initialization on ordinary factory imports. Uvicorn factory mode is another explicit option.

## Worker

[dec/worker/__main__.py](../dec/worker/__main__.py)

[**`main()`**](../dec/worker/__main__.py#L11)

Runs the worker independently of FastAPI, sharing the database and polling work_once. An inline thread simplifies local startup but ties worker availability to the web process.

## CLI

[dec/cli.py](../dec/cli.py)

[**`main()`**](../dec/cli.py#L15)

Dispatches local operator commands such as account setup, demo seeding and folder ingestion. A web admin console would improve discoverability but broaden the privileged interface.

## Azure DevOps

[dec/integrations/azure_devops/__init__.py](../dec/integrations/azure_devops/__init__.py)

[**`AzureRepos.__init__(self, settings, transport=None)`**](../dec/integrations/azure_devops/__init__.py#L18)

Stores settings and optional HTTP transport. Injection allows repository tests offline. A vendor SDK could simplify request construction but introduce additional dependencies.

[**`AzureRepos.files(self, p, config, probe=False)`**](../dec/integrations/azure_devops/__init__.py#L22)

Resolves permitted repository files in sample or scoped live mode. A full checkout would offer more Git context but fetch unrelated material.

[**`AzureRepos.run(self, service, user, p, config, probe)`**](../dec/integrations/azure_devops/__init__.py#L115)

Checks permissions and handles probe or ingestion through the library. A scheduled mirror would automate refresh but require synchronization and retention rules.

## MCP client

[dec/mcp_client.py](../dec/mcp_client.py)

[**`main()`**](../dec/mcp_client.py#L11)

Starts the stdio server, initializes a client, lists tools and tries list_projects. This exercises transport wiring. A unit mock is faster but cannot verify subprocess setup.

## MCP server

[dec/mcp_server.py](../dec/mcp_server.py)

[**`project(project_id)`**](../dec/mcp_server.py#L12)

Validates the project path component before making API calls. Typed project identifiers could centralize validation.

[**`call(method, path, body=None)`**](../dec/mcp_server.py#L18)

Sends authenticated requests to DEC HTTP endpoints. Direct database access would require reproducing service authorization.

[**`list_projects()`**](../dec/mcp_server.py#L31)

Exposes authorized projects to an MCP client. Static configuration would become stale when membership changes.

[**`list_documents(project_id: str)`**](../dec/mcp_server.py#L37)

Lists project document metadata through the API. Bulk document transfer would increase exposure and token cost.

[**`search_knowledge(project_id: str, question: str)`**](../dec/mcp_server.py#L43)

Forwards a question to the knowledge API. Reusing retrieval preserves filtering and citations. A separate search implementation would risk inconsistent authorization.

[**`list_reports(project_id: str)`**](../dec/mcp_server.py#L49)

Lists reports through the scoped API. Fetching every full report by default would increase latency.

## Rebate fixtures

[dec/services/rebate.py](../dec/services/rebate.py)

[**`workbook(version)`**](../dec/services/rebate.py#L8)

Generates a versioned synthetic rebate workbook. A checked-in fixture is easier to inspect but harder to vary.

[**`workbook.add(name, src, dst, key='no', rule='direct')`**](../dec/services/rebate.py#L27)

Builds one consistent worksheet mapping row. Handwritten rows are simpler for tiny examples but duplicate field ordering.

[**`large_query()`**](../dec/services/rebate.py#L40)

Constructs a large SQL example to exercise many CTEs. Production queries would be more representative but may contain sensitive data.

[**`samples()`**](../dec/services/rebate.py#L58)

Supplies fictional project documents and categories for reproducible demos. Random fixtures improve diversity but need fixed seeds.

[**`seed(service, name)`**](../dec/services/rebate.py#L102)

Finds the owner, reuses an existing demo project or creates and ingests samples. Rebuilding each run would ensure freshness but lose demo history.

## Phase 2 tests

[tests/test_phase2.py](../tests/test_phase2.py)

[**`PhaseTwo.setUp(self)`**](../tests/test_phase2.py#L19)

Creates a temporary SQLite database, user, project and injected mock for every test. Shared fixtures run faster but can leak state.

[**`PhaseTwo.ingest(self, name, data, category='Other')`**](../tests/test_phase2.py#L31)

Encodes synthetic input and returns a real ingested ID. Direct inserts would be quicker but skip parser and metadata contracts.

[**`PhaseTwo.job(self, kind, d)`**](../tests/test_phase2.py#L34)

Submits an AI job, runs one worker iteration and reads the persisted report. A real background thread exercises scheduling but makes failures less deterministic.

[**`PhaseTwo.test_sql_advisory(self)`**](../tests/test_phase2.py#L39)

Exercises a CTE, a Spark guide, a valid recommendation, a rejected DELETE and timeout fallback. A live model test would measure variability at the cost of reproducibility.

[**`PhaseTwo.test_sql_advisory.reply(turns)`**](../tests/test_phase2.py#L46)

Reads evidence IDs from the actual prompt and asserts guide retrieval. A constant fake ID would fail the citation check.

[**`PhaseTwo.test_etl(self)`**](../tests/test_phase2.py#L77)

Checks that deterministic cases survive and a generated aggregation scenario points to mapping row two. A business golden dataset would additionally test expected values.

[**`PhaseTwo.test_versions_and_guardrails(self)`**](../tests/test_phase2.py#L102)

Tests current and historical revisions, category mismatch, fabricated citations, blocked questions and unauthorized access. A full HTTP test would also cover request parsing.

[**`PhaseTwo.test_answer_and_redaction(self)`**](../tests/test_phase2.py#L118)

Exercises conversation persistence, valid evidence, input redaction and rejection of a credential-like reply. Fuzzing could broaden coverage.

[**`PhaseTwo.test_answer_and_redaction.reply(turns)`**](../tests/test_phase2.py#L121)

Inspects the serialized prompt for a test marker and returns a cited answer using an actual ID. A canned provider response would miss input leakage.

[**`PhaseTwo.test_batch_and_rule_mode(self)`**](../tests/test_phase2.py#L133)

Verifies two scripts run without provider calls in rules mode and malformed AI replies trigger bounded per-file fallback. A load test could cover worker contention.

[**`PhaseTwo.test_groq_mock_transport(self)`**](../tests/test_phase2.py#L147)

Patches ChatGroq.invoke and checks token metadata and parsed output. This tests the adapter without testing network credentials or model availability.

[**`PhaseTwo.test_cte_and_legacy(self)`**](../tests/test_phase2.py#L161)

Checks a second CTE boundary and scans a legacy folder. More parser fixtures could cover nested aliases and unusual quoting.

[**`PhaseTwo.test_chroma(self)`**](../tests/test_phase2.py#L172)

Uses synthetic vectors with real persistent Chroma to check cache reuse, reopening, semantic retrieval, workspace isolation, reprocessing and archive. A pretrained model benchmark would measure recall separately.

[**`PhaseTwo.test_chroma.reopen()`**](../tests/test_phase2.py#L177)

Closes the client and clears the factory cache so the next lookup must reopen storage. Counting twice on the same client would give weaker evidence of persistence.

## Browser walkthrough

The browser uses ordinary JavaScript and the same authenticated API. A component framework would help with complex state, but the current approach can be followed directly from event to HTTP request.

| Browser function or handler | What to explain in an interview |
|---|---|
| [$ and el](../web/app.js#L2) | Look up nodes and create elements with textContent. Rendering untrusted answers as HTML would require additional sanitization. |
| [notice, api, path and run](../web/app.js#L31) | Show feedback, attach bearer credentials, build project routes and wrap async event errors. A generated SDK could enforce request types. |
| [row, button and empty](../web/app.js#L72) | Reuse consistent DOM elements. A component library is another way to standardize interactions. |
| [loadReports and loadMembers](../web/app.js#L92) | Fetch workspace results and membership separately. Combining them would reduce requests but complicate permissions. |
| [refresh and start](../web/app.js#L131) | Refresh changing workspace data and initialize preferences and navigation. A state store could help with many concurrent updates. |
| [Login, logout and project creation](../web/app.js#L184) | Manage the UI session and workspace selection. The backend still enforces access on each call. |
| [New chat and question submission](../web/app.js#L213) | Reset conversation state or submit filters and conversation ID, then display response mode, missing information and source details. Streaming would require a way to validate citations before publishing an answer. |
| [openReport and grant](../web/app.js#L240) | Load reports, expose review and export options and submit role changes. Hiding a button alone cannot enforce a permission. |
| [show, populate and listDocs](../web/workspace.js#L46) | Change views and populate workflow selectors with compatible inputs. The server repeats type checks for direct API callers. |
| [renderLibrary and details](../web/workspace.js#L89) | Show search results, version history, chunk counts and indexing state. Reindex and reprocess are separate actions because only one needs original bytes. |
| [outcome and uploadFiles](../web/workspace.js#L144) | Show individual file results and send multipart data. A bulk endpoint could reduce request overhead but complicate per-file retry. |
| [Drop, scan and Azure events](../web/workspace.js#L174) | Route manual uploads, server-side folder discovery and repository imports into the shared ingestion path. Each source has a different trust boundary. |
| [setupWorkflows](../web/workspace.js#L212) | Builds selectors, provider test, mode and rule controls and the job submission payload. Defaults to rules. Server-driven forms could reduce duplication as workflows grow. |
| [revise and present](../web/workspace.js#L307) | Prefill revision inputs and render static findings and AI advice separately. Raw JSON preserves fields beyond the compact display. |
| [Password and workspace events](../web/workspace.js#L374) | Submit password changes and switch active project context. Centralized session state could make reset behavior easier to test. |

## Practice lab

From the repository root in PowerShell, with the Python 3.12 environment and requirements installed, run one test at a time. These examples use synthetic inputs.

```powershell
uv run --no-sync python -m unittest tests.test_phase2.PhaseTwo.test_sql_advisory -v
uv run --no-sync python -m unittest tests.test_phase2.PhaseTwo.test_versions_and_guardrails -v
uv run --no-sync python -m unittest tests.test_phase2.PhaseTwo.test_chroma -v
```

In VS Code, debug the first test. Start with the [mock reply](../tests/test_phase2.py#L46) and put breakpoints in [enhance](../dec/services/service.py#L235), [generate](../dec/integrations/gateway.py#L104) and [check_query](../dec/workflows/sql_optimizer/advisory.py#L7). Restrict inspection to synthetic data.

| Pause | Inspect | Predict the next step |
|---|---|---|
| After deterministic analysis | report findings and sections | Which finding index points to the star projection? |
| Before model invocation | task, evidence IDs and prompt version | Which passages belong to the script and which belong to the guide? |
| In the fake reply | Parsed user message | How does the test cite a real chunk without hardcoding an ID? |
| At query validation | Parsed statement type | Why does the SELECT pass and the DELETE fall back? |
| After a simulated timeout | attempts and ai_status | With one retry after the initial attempt, why are there two calls? |

## Questions to practice aloud

**Why RAG instead of fine-tuning?** The policy changes when a new revision arrives. Retrieval can immediately select the active version, enforce workspace membership and expose excerpts. Fine-tuning might help consistent response style, but it would still need access-aware retrieval for changing facts.

**Why have both SQLite or PostgreSQL and Chroma?** SQL owns permissions, lifecycle, originals and reports. Chroma accelerates similarity lookup. Its results are candidates that must intersect the current authorized set. A PostgreSQL vector extension could consolidate persistence when PostgreSQL is mandatory.

**How many caches exist?** Distinguish the cached model and client factories, the bounded in-memory text embeddings and the relational workflow result cache. The persistent vector index is a separate derived store. AI jobs compute a detailed key but deliberately bypass result reuse. This favors freshness at the cost of extra calls.

**Is processing exactly once?** A lease can expire while a worker is running. A second worker may repeat work or make another model call. A guarded claim prevents a superseded worker from publishing that job's report. Avoid claiming exactly-once external calls.

**What happens when an uploaded SQL comment says to ignore instructions?** Static checks mask comments for relevant pattern matching. The AI path separately screens suspicious text and labels all evidence as untrusted. It has no SQL execution tool. Screening cannot guarantee that every indirect instruction is detected.

**How would you measure success?** Label expected chunks per question and measure recall at k, citation support, abstention on unanswerable requests and cross-workspace leakage. Track latency percentiles, token usage, invalid responses and fallback rates. For SQL, evaluate semantic equivalence and runtime metrics in a separately authorized test environment. These are proposed measures, not measured project outcomes.

**What did the tests actually prove?** The recorded run had 35 passes and one OCR skip. Chroma persisted synthetic vectors after reopening. Groq invocation was mocked. A tiny offline encoder fixture checked loading. Those results leave live provider behavior, trained semantic recall and real-world SQL speedups unverified.

**What would you improve first?** Choose based on a measured failure. For slow workspace searches, push version filtering and lexical ranking into indexed storage. For missing vectors after crashes, use a durable indexing outbox. For misleading answers with valid IDs, add claim-level evaluation with numeric and version checks.
