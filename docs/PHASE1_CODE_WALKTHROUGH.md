# DEC Phase 1 code walkthrough

Start with the [solution diagram](ARCHITECTURE.md) and the [file inventory](PHASE1_DELIVERY.md). Follow one mapping from a browser request to a reviewed draft. A workspace is stored as a project. An input version gets a document ID. A completed job and its report share an ID. Keeping these three identifiers separate lets two teams upload the same filename and review results independently.

## 1. Entry points and module dependencies

```mermaid
flowchart TD
    UI[web/index.html + app.js + workspace.js] --> API[api/__init__.py]
    API --> Models[models/__init__.py]
    API --> Azure[integrations/azure_devops/__init__.py]
    API --> S[services/service.py Service]
    CLI[cli.py + services/rebate.py] --> S
    W[worker/__main__.py] --> S
    Azure --> L[ingestion/ingestion_service.py Library]
    S --> L
    L --> P[ingestion/parsers/__init__.py]
    P --> Models
    L --> DB[repositories/store.py Store]
    S --> DB
    S --> R[knowledge/retrieval.py]
    S --> G[integrations/gateway.py]
    S --> F[workflows.run]
    F --> M[mapping_analyzer]
    F --> C[change_impact + reconciliation]
    F --> D[documentation]
    F --> SQL[sql_optimizer]
    S --> A[core/security.py]
    A --> DB
    API --> Config[core/config.py Settings]
```

`dec/api/__init__.py` provides an application factory. `dec.api:app` resolves lazily through module `__getattr__` so importing `create_app` for tests does not initialize the user's database. `Settings.from_env` loads dotenv, then reads DEC variables. Passing a Settings object explicitly makes tests independent of live provider credentials.

```mermaid
sequenceDiagram
    participant U as Uvicorn
    participant A as api.create_app
    participant D as Store
    participant S as Service
    U->>A: Resolve dec.api:app
    A->>D: initialize
    opt Legacy SQLite without artifacts
        D->>D: backup and integrity_check
    end
    D->>D: Apply additive DDL
    A->>S: Service(store, settings)
    A-->>U: FastAPI routes and lifespan
    opt inline_worker
        U->>S: Poll work_once in lifespan thread
    end
```

Use `DEC_INLINE_WORKER=0` when running `dec.worker.__main__.main` as a separate process. The worker receives the same database URL. `Store.connect` wraps commit, rollback and closing. Its Connection translates bound placeholders for psycopg. Store centralizes the repository operations `one`, `all`, `audit` and `rate`. Service methods keep multi-statement business transactions together. The schema uses JSON text for flexible workflow output and relational keys for access control and queue state.

## 2. Identity and workspace creation

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as api/__init__.py
    participant S as core/security.py
    participant D as Store
    B->>A: POST /api/login
    A->>S: login
    S->>D: Read account and verify salted scrypt
    S->>D: Insert digest of random session token
    S-->>B: Bearer session via API
    B->>A: Request workspace resource
    A->>S: current calls authenticate
    S->>D: Match digest and check expiry
    A->>S: authorize(user, project, action)
    S->>D: Lookup members and evaluate ROLES
```

`password_hash` uses a random salt for new hashes and the stored salt during verification. `validate_password` applies to creation and change. Login accepts the historical credential length to avoid locking out migrated users. `reset_password` is an administrative function for trusted database operators. The CLI uses hidden confirmation prompts. Self-service password changes require the existing password. Both paths revoke sessions.

Sessions last eight hours by default. `app.js` keeps the token in sessionStorage and sends it as a bearer header. A role returned to the frontend is a usability hint. Server authorization is authoritative, including read permission for preview and write permission for uploading or submitting work.

```mermaid
flowchart LR
    N[New workspace] --> P[POST /api/projects]
    P --> S[Service.create_project]
    S --> I[uid and Library.inbox]
    I --> F[Create UUID documents directory]
    F --> T[Insert project and owner in one transaction]
    T --> A[project.created audit]
```

Even a display name containing path separators is never interpolated into a path. `Library.inbox` accepts the 32-character lowercase hex ID. The root is operator-controlled. A database failure after directory creation can leave an unused empty folder.

## 3. Upload, scan and parsing

```mermaid
sequenceDiagram
    participant B as workspace.js uploadFiles
    participant A as api.upload
    participant L as Library.ingest
    participant P as parsers.parse
    participant D as Store
    loop Selected files
        B->>A: Multipart file, category, revision
        A->>L: Bounded bytes and principal
        L->>D: Check project, filename and digest
        alt Retained duplicate
            L-->>B: Existing ID via API
        else New or legacy original
            L->>P: Validate and parse
            P-->>L: ParsedDocument or failure
            L->>D: Publish document, artifact, chunks and audit
        end
    end
```

```mermaid
flowchart TD
    User[Trusted operator copies authorized files] --> Inbox[UUID documents folder]
    View[GET folder] --> Inbox
    Button[POST scan] --> Scan[Library.scan]
    Scan --> Inbox
    Scan --> Guard{Regular supported file without links}
    Guard -->|No| Skip[Skipped with reason]
    Guard -->|Yes| Ingest[Library.ingest]
    Ingest --> Hash{Same name and SHA-256 in workspace}
    Hash -->|Retained| Dup[Duplicate]
    Hash -->|Changed| Version[Allocate revision and parse]
    Version --> Outcome[Parsed or failed per file]
```

The UI issues one multipart request per file. The scan endpoint accepts no arbitrary filesystem path. The separate operator CLI `ingest-folder` accepts an explicit trusted directory and calls the same ingestion method. Hashing precedes parsing. Duplicate identity includes the filename, so a renamed copy is another logical document. A legacy match attaches the original under its existing ID. Reprocessing replaces derived chunks and clears project cache while preserving the stored original. An owner archive removes the version from active queries and retains the audit and report history.

```mermaid
flowchart TD
    Start[validate_file] --> Registry[PARSERS registry]
    Registry --> PDF[pdf using PyMuPDF]
    PDF --> OCR[Low text pages use Tesseract]
    Registry --> Word[word using python-docx]
    Registry --> Tab[tabular using csv or openpyxl]
    Tab --> Rows[table_rows normalized headers and physical rows]
    Rows --> Map[mapping_rows alias detection]
    Registry --> Text[plain UTF-8 Python SQL TXT Markdown]
    PDF --> Chunks[Redact and split into overlapping chunks]
    OCR --> Chunks
    Word --> Chunks
    Map --> Chunks
    Text --> Chunks
    Chunks --> Model[ParsedDocument]
```

Read `dec/ingestion/parsers/__init__.py` for the registry dispatch.

```python
ext = validate_file(filename, data, settings)
pages, tables, mapping, ocr_pages = PARSERS[ext](data, settings, ext)
```

These parser functions are interchangeable strategies. The registry selects the strategy by extension. Adding a new format requires a parser that supplies the same output, allowlist coverage, UI support and tests. Word text and table cells become paragraphs of text. Excel opens read-only and uses cached values. SQL and Python are decoded without evaluation. CSV and Excel header aliases identify mapping templates. The limits include 12 MiB, 150 PDF pages, 20 worksheets, 100 columns, 60,000 cells and 1.5 million extracted characters. Office archives undergo an expansion check. Chunks are up to 850 characters with a 700-character stride.

```mermaid
flowchart LR
    HTTP[JSON and form inputs] --> Request[Login Project Job Review RepositoryRequest]
    Request --> Service[Service or AzureRepos]
    Data[Parser dictionaries] --> Types[SourceReference ParsedWorksheet MappingRecord]
    Types --> Parsed[ParsedDocument.model_validate]
    Parsed --> Library[Library.ingest]
    Library --> Meta[DocumentMetadata]
    Failure[Parsing failure] --> Issue[ValidationIssue]
    Issue --> Meta
    Meta --> Result[IngestionResult.model_dump]
    Service --> Library
```

Pydantic checks shape and type. It cannot prove a mapping is complete. Missing column values remain visible to the analyzer. `DocumentMetadata` combines existing document columns and artifact metadata at read time. Failed parsing is persisted for inspection and retry. An invalid extension or oversized request is rejected before retaining the file. `ValueError`, `Forbidden` and `NotFound` map to 422, 403 and 404. Unauthenticated calls return 401 and rate-limit failures return 429. Validation responses omit request bodies.

## 4. Persistence and lineage

```mermaid
erDiagram
    users ||--o{ sessions : authenticates
    users ||--o{ members : belongs
    projects ||--o{ members : authorizes
    projects ||--o{ documents : scopes
    documents ||--o| artifacts : retains
    documents ||--o{ chunks : indexes
    users ||--o{ jobs : submits
    projects ||--o{ jobs : queues
    jobs ||--o| reports : produces
    reports o|--o{ reports : prior
    projects ||--o{ result_cache : caches
    users ||--o{ conversations : starts
    projects ||--o{ conversations : isolates
    conversations ||--o{ turns : records
    projects o|--o{ audit : tracks
```

`audit` can contain global account events. `prior` is an application-managed link. `rate_limits` stores bucketed counters by scope, independent of project rows. Job payloads hold the input document IDs, optional mapping ID, reconciliation keys, disabled rules and prior report ID. The worker resolves IDs within the job's project. `result_cache` keys include workflow, inputs, options and model configuration. A cache hit creates a fresh pending report, preserving the independent approval decision.

## 5. Azure DevOps

```mermaid
sequenceDiagram
    participant B as Connections
    participant A as AzureRepos.run
    participant G as Azure Git Items
    participant L as Library.ingest
    B->>A: RepositoryRequest and probe flag
    alt Local sample
        A->>A: Read SAMPLES
    else Live
        A->>A: Check owner and DEC_AZURE_SCOPE
        A->>G: GET branch and scopePath
        G-->>A: Paths, commit IDs and optional continuation
        opt Import
            A->>G: GET each SQL file by commit
        end
    end
    opt Import
        A->>L: SQL bytes and provenance
    end
    A-->>B: Per-file status
```

The client pins the HTTPS host, disables redirects, and passes the PAT as HTTP authentication. A probe lists metadata. A batch allows 50 files and 50 listing pages. Earlier successful files survive a later network error. Tests inject `httpx.MockTransport` to exercise paging, download, authentication errors and timeouts without contacting a repository.

## 6. Engineering engines

```mermaid
flowchart LR
    Input[SQL document] --> Review[sql_optimizer.review_sql]
    Review --> Mask[Mask comments and literals for pattern offsets]
    Mask --> Statements[Statement boundaries]
    Statements --> Parse[SQLGlot Databricks AST]
    Parse --> Structure[CTEs tables dependencies joins filters aggregations]
    Parse --> Format[Formatted preview]
    Parse --> Schema[Compare qualified mapping types]
    Statements --> Patterns[Enabled pattern rules]
    Structure --> Findings[Finding models]
    Schema --> Findings
    Patterns --> Findings
    Statements --> Fallback[Warn on unsupported syntax]
```

`RULES` supplies stable IDs, labels, impact categories, reasons and conditional advice. `emit` maps offsets to one-based lines using binary search. CTE ranges associate findings with local sections. The structured result keeps counts and up to 40 examples per rule per file. The side-by-side display contains remediation and conditional templates. Only the original is source evidence. A repeated relation may be reused by an optimizer. A UNION ALL alternative changes duplicate semantics. A static signal for skew, spill, shuffle, storage or serialization requires independent runtime measurement.

`mapping_analyzer.analyze_mapping` groups rows by normalized target table and column. Review missing identifiers, duplicate destinations, source/target type differences and key flags. `generate_tests` permits validated Spark identifiers and recognized types. It produces null, composite uniqueness, business key, count, conversion and mapping checks. Direct, identity, copy, 1:1, upper, lower and trim are supported. Empty and unknown rules are flagged separately. One-way EXCEPT ALL compares value multiplicities and cannot establish per-key correctness.

`change_impact.compare` groups mappings or produces a bounded unified text diff. `reconcile` indexes two single-table extracts by the selected key tuple, separates duplicate or missing keys and compares normalized string values for unambiguous pairs. `documentation.documentation` turns a mapping into a draft specification or falls back to `summarize` excerpts. Document Analysis is also reachable from the library.

```mermaid
flowchart TD
    Job[Service.submit] --> Queue[queued]
    Queue --> Claim[Service.claim guarded UPDATE]
    Claim --> Access[Recheck author write access]
    Access --> Cache{Cache hit}
    Cache -->|No| Run[workflows.run]
    Cache -->|Yes| Commit[Commit completed job and pending report]
    Run --> Commit
    Run --> Failure[Safe failure and audit]
    Commit --> Review[Service.review by another principal]
    Review --> Approved[approved]
    Review --> Changes[changes_requested]
    Changes --> Revision[Author submits with prior]
    Revision --> Queue
```

Claim IDs prevent stale workers from overwriting a newer claim. Default leases last 1,800 seconds with up to three attempts. A revision requires the original author and a change-requested parent. The report API can export pending, approved and returned drafts as JSON, DOCX or PDF.

## 7. API map and browser

The paths below use `/api` and workspace prefix `/api/projects/{p}`. See `/openapi.json` for the current typed schemas.

| Prefix | Methods and paths | Purpose |
|---|---|---|
| Root | GET /, /static/*, /docs, /metrics | Browser, Swagger and separately protected Prometheus |
| API | GET /health, /metrics, /me, /preferences | Health, account metrics, identity, categories, password policy and rules |
| API | POST /login, /logout and PUT /password | Session and credential management |
| API | GET and POST /projects | List and create workspaces |
| Workspace | GET and POST /members and GET /audit | Owner management and recent history |
| Workspace | GET and POST /documents, GET /folder, POST /scan | Listing, multipart intake and authorized folder intake |
| Workspace | GET and DELETE /documents/{d}, POST /documents/{d}/reprocess | Preview, archive and parse again |
| Workspace | POST /azure and POST /chat | Probe or import, and scoped conversation |
| Workspace | GET and POST /jobs | Queue status and submission |
| Workspace | GET /reports, /reports/{id_}, /reports/{id_}/export | Results, detail and format selection |
| Workspace | PUT /reports/{id_}/review | Approve or request changes |

`web/index.html` holds semantic sections and a workflow template. `style.css` controls layout. `app.js` provides the API wrapper, login, project and review actions. `workspace.js` creates a distinct form per capability, filters eligible documents and builds report details with textContent. This keeps document text out of HTML interpretation. Collaboration depends on the server permissions even if UI controls are modified.

## 8. Retrieval and existing optional integrations

`Service.converse` scopes turns by user and workspace. `ask` filters instruction-like inputs and uses `retrieval.retrieve` to rank project chunks via BM25 and character trigrams. Rank fusion combines evidence. Insufficient evidence leads to abstention. `integrations.gateway.Gateway` can embed a bounded candidate pool or request cited commentary only with explicit opt-in. Citation checks enforce known IDs. They cannot establish truth. The stdio `mcp_client` exercises `mcp_server` over the same authenticated REST API. The four existing tools are list_projects, list_documents, search_knowledge and list_reports. No vector database, agent loop or new provider was introduced.

## 9. End-to-end example

```mermaid
sequenceDiagram
    participant E as Engineer
    participant B as workspace.js
    participant A as api/__init__.py
    participant S as Service
    participant D as Store
    participant W as Worker
    participant R as Reviewer
    E->>B: Upload mapping workbook
    B->>A: POST documents
    A->>S: ingest
    S->>D: Save version, original and chunks
    E->>B: Select ETL Test Generator
    B->>A: POST jobs with document ID
    A->>S: submit
    S->>D: Queue payload
    W->>D: Claim lease
    W->>W: Run generate_tests
    W->>D: Complete and save pending report
    B->>A: GET reports
    R->>A: PUT review with feedback
    A->>S: review
    S->>D: Update status and audit
    E->>A: GET export
```

For interview practice, explain how a filename collision differs from duplicate content, why a cache hit cannot inherit approval, and why a type difference is a review signal. Trace the corresponding tests in `tests/test_dec.py` and `tests/test_phase1.py`.
