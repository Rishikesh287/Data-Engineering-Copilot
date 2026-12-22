# Phase 5 implementation guide

Start with the [guardrails](AI_GUARDRAILS.md), [benchmark](AI_EVALUATION_FRAMEWORK.md) and [operations guide](SECURITY_AND_GOVERNANCE.md).

## Project structure and changes

| Files under dec/ | Execution path |
| --- | --- |
| core/config.py, core/security.py | Settings validates budgets and endpoint policy. authorize, injection and redact are shared by the API and background paths. |
| ingestion/parsers/__init__.py, ingestion/ingestion_service.py | validate_file, parse and Library._doc control supported formats, parsed rows and active project documents. |
| services/service.py, knowledge/retrieval.py | Service.sources selects revisions. Service._search calls retrieve. Service.evidence_for prioritizes a matching SQL CTE and associates ambiguous mappings with sheet rows. |
| guardrails/policies.py, integrations/gateway.py | Decision, request_policy, verified and output_policy guard Gateway.prepare, invoke and validate. Existing Pydantic contracts live in models/ai.py. |
| orchestration/parent_graph.py, orchestration/subgraphs/knowledge_graph.py, orchestration/subgraphs/shared.py | build validates inputs and final evidence. inference routes retry, fallback, schema validation and source binding. |
| workflows/sql_optimizer/advisory.py, workflows/etl_test_generator/advisory.py | recommendations and scenarios bind model suggestions back to authoritative findings and rows. |
| agents/investigation.py, tools/handlers.py, tools/registry.py | Budget, investigate, accept, execute and TOOLS constrain specialist actions. The offline evaluator injects a connector on its private Service instance. |
| repositories/store.py, orchestration/runtime.py, observability/tracing.py | Store.initialize creates additive tables. Flow.event measures each node. measure accumulates provider counts. trace writes summaries. |
| evaluation/rebate_v1.py, evaluation/runner.py, evaluation/judge.py | Frozen cases, run and save, and optional calibrated evaluate function. |
| api/__init__.py | create_app registers project evaluation routes. GET reads history and POST takes a per-process lock, runs the isolated suite and saves a report plus audit entry. |

The browser shell in web/index.html hosts the governance section. web/workspace.js builds the navigation and governance() renders text nodes. web/app.js clears the panel on workspace changes. tests/test_phase5.py verifies boundaries and tests/browser_smoke.py exercises the owner interaction.

## Observability

```mermaid
flowchart LR
  G[LangGraph nodes] --> F[Flow.event and execution ID]
  M[Gateway usage] --> C[ContextVar counters] --> F
  F --> D[(graph_events and policy_events)]
  A[Specialist tool status] --> E[(agent_events)]
  E --> J[Jobs and Reports]
  D --> J
  D --> O[Owner governance page]
  R[(evaluation_runs)] --> O
  H[Job state counts] --> P[Optional authenticated Prometheus scrape]
```

Keep graph and tool timings separate because a parent duration includes its children. A policy event records the stage outcome inferred from node results and failures. A denial may reflect provider unavailability. Consult job history for retries and failed stages. Missing provider usage stays absent. DEC_PRICE_PER_MILLION is a single blended estimate in the operator's chosen currency per million reported tokens.

A synchronous local benchmark keeps installation small. Each API process admits one run at a time. A shared worker queue would support distributed quotas and cancellation. The dashboard reads the latest 20 runs and 100 events for one workspace. History retention needs an operator policy.

