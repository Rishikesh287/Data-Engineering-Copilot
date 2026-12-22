# Rebate Management v1

Run `uv run --no-sync python -m dec.evaluation.runner` from the project root. The CLI writes JSON to stdout. Owners can also open **AI Evaluation & Governance** and run the same benchmark. Only the dashboard saves project history and an audit entry. The runner creates a temporary SQLite database and workspace with synthetic data and never loads the application's model settings.

## Retrieval

```mermaid
flowchart LR
  D[rebate_v1 documents] --> I[Local ingestion]
  I --> Q[Service._search at K=1]
  I --> A[Service.ask in rules mode]
  Q --> R[Compare filename and expected chunk text]
  A --> C[Check answer substring and cited content]
  R --> S[Aggregate metrics]
  C --> S
  X[Missing or injected evidence] --> B[Check abstention] --> S
```

Each of two answerable questions has one gold chunk. Precision and recall therefore coincide at K=1. Context relevance checks query terms. Correctness checks the expected phrase. Faithfulness checks that returned snippets occur in the extractive response. Citation correctness checks filename and text, coverage checks for the expected phrase in the citations. Two separate negative questions test abstention. These lexical checks do not measure entailment or generative RAG accuracy.

## SQL and ETL

runner.sql_metrics compares unique rule, CTE and line tuples with the gold set and includes false positives on a clean control. The reviewed pattern replaces a projection wildcard with amount, flags downstream column loss and calls for plan comparison. The mock checks for projection advice, risk vocabulary, cited wildcard text and a parseable rewrite. This is a synthetic review example with no independent human rating.

runner.etl_metrics compares categories against two expected scenarios, checks the mandatory-field rule, parses generated SQL and counts duplicate strings and references outside the fixture schema. The ambiguous aggregation must request grouping keys, cite row 2 and omit executable SQL. The same static findings and deterministic test cases underpin all three modes. Only the advisory checks distinguish the mock paths.

## Agent outcomes

```mermaid
flowchart TD
  T[SQL and ETL tasks] --> P[Scripted planner]
  P --> H[In-process connector and real read handler]
  H --> V[Validate result and citations]
  V --> M[Measure completion, tool selection, iterations and elapsed time]
  F[Unavailable tool, malformed output, invalid arguments, exhausted budget] --> B[Verify fallback status and trace]
  B --> R[Threshold report]
  M --> R
```

A successful scripted task selects list_documents once and finishes with validated advisory output. The tool selection criterion checks the full sequence. Other tool names count as unnecessary. Invalid argument rate uses attempted tool decisions. Guardrail violations count rejected tools and denied investigations. Review-required rate measures requests for intervention. Actual reviewer behavior and token consumption remain unmeasured in this mock. Latency is mean wall time from submit to report. Failure probes are scored separately. The live stdio protocol is covered by tests/test_phase4_mcp.py.

## Proposed gates and interpretation

See dec/evaluation/rebate_v1.py THRESHOLDS for the versioned minimums. Retrieval precision, recall and answer correctness, rules SQL precision and recall, and rules ETL coverage require at least 0.90. All other listed gates require 1. Missing gated metrics fail. Inspect failed and thresholds in the JSON. Additional diagnostic metrics have no cutoff. Add a new fixture version when changing expectations.

The optional dec/evaluation/judge.py evaluate adapter takes a trusted local callback and human-scored anchors. Scores range from zero to two across five criteria. Calibration requires exact agreement on each supplied anchor. The adapter is separate from generation and disabled in the dashboard. No human calibration set ships with this sample. A small anchor set, shared training data and reviewer preferences can bias scores. Expand blinded reviews across independent tasks before making deployment decisions.

