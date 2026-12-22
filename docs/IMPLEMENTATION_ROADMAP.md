# DEC implementation roadmap

## Phase 1 delivered

The API, CLI, worker and MCP entry points share the dec package. The Phase 1 boundary is deterministic ingestion, evidence retrieval, SQL analysis, test generation, comparison, documentation and human approval. The existing optional model adapter remains opt-in.

## Operational work before broader deployment

1. Exercise a restore, RPO and RTO with realistic storage, then run concurrent queue workers against PostgreSQL and test lease recovery.
2. Validate Azure against an authorized test organization. Check repository permissions, pagination, branch movement, rate limits and audit retention.
3. Establish role provisioning, data classification, malware scanning, encrypted storage, filesystem ACLs, deletion policy and secret rotation. Benchmark upload and export resource limits.
4. Compare static findings against known plans, Spark UI observations and reviewed mapping examples. Measure precision and false positives by rule before expanding the rule set.

## Phase 2 implemented

The existing gateway now supports Groq, structured outputs and versioned prompts. Local indexing extends ingestion and feeds hybrid retrieval. SQL and ETL jobs keep deterministic results and can request grounded advisory reports. See [execution flow](PHASE2_CODE_WALKTHROUGH.md).

Before deployment, evaluate retrieval and abstention on reviewed questions, test model and prompt upgrades, measure memory on large workspaces, check backup consistency and validate Groq with synthetic rebate inputs under explicit authorization.

## Phase 3 implemented

- Explicit LangGraph routing and reusable SQL, ETL and knowledge subgraphs now run behind existing services.
- Local checkpoints, scoped execution history and interrupt-based independent review support recovery. Replaying child work can repeat model calls.
- Personal and enterprise profiles, multi-sheet rebate examples and local dashboard checks are covered in the [walkthrough](PHASE3_CODE_WALKTHROUGH.md).
- Before wider use, exercise coordinated database and checkpoint restores, review file permissions and retention, benchmark large workspaces and evaluate permitted model endpoints against reviewed examples.

## Phase 4 implemented

- Extended the existing MCP client and server with real SDK discovery, structured invocation, temporary scoped grants and a centralized read-only registry.
- Added bounded specialist investigation to SQL, ETL and knowledge workflows, plus a reconciliation graph with explicit hypotheses and human review.
- Added connection testing and execution summaries. Local tests use actual stdio with synthetic fixtures and scripted model behavior. See the [guide](PHASE4_CODE_WALKTHROUGH.md) and [interview reference](PHASE4_INTERVIEW_WALKTHROUGH.md).

Phase 5 remains deferred. Proposed work includes comprehensive evaluation of tool choice and groundedness, advanced guardrails and release hardening.

## Phase 5 implemented locally

Run [Rebate Management v1](AI_EVALUATION_FRAMEWORK.md) for offline regression evidence. Before production use, expand the human-reviewed holdout, validate approved endpoints and runtime plans independently, test recovery procedures and define retention limits. See [security operations](SECURITY_AND_GOVERNANCE.md).
