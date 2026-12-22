# Security and governance operations

Use PERSONAL_DEMO for synthetic demonstrations. ENTERPRISE_LOCAL requires an approved matching endpoint and explicit remote permission for hosted inference. Leave DEC_ALLOW_REMOTE_DOCUMENTS disabled until data owners authorize transfer. Keep MCP on loopback and Azure credentials scoped to read-only repository access. Provision secrets outside source control. Protect original uploads, vector files, checkpoints and backups with OS permissions and encryption. Ignore rules alone cannot protect already tracked files.

## Human review

```mermaid
flowchart LR
  A[Author] --> D[Pending report with source versions]
  D --> G[LangGraph human_review_gate]
  G --> C{Independent reviewer authorized?}
  C -->|No| X[Deny]
  C -->|Yes| R[Review evidence and risks]
  R --> P[Approve and audit]
  R --> F[Request changes and preserve prior report]
```

Service.review checks the reviewer and report status. Benchmark runs do not approve reports. A workspace owner controls the evaluation page and routes. Review membership changes and suspicious tool denials in audit history. Restrict access to the database because it contains source material and operational metadata.

## Backup and restore procedure

1. Stop API, workers and ingestion. Record the code revision, settings excluding secrets, model identifiers, workspace root and database location.
2. Take a SQLite backup using the backup API or a consistent PostgreSQL dump. Capture the entire workspace tree, including originals, indexes and checkpoint files, at the same boundary. Include any separately mounted storage. Encrypt the snapshot, record checksums, restrict restore rights and keep credentials in a separate vault.
3. Restore to an isolated location with network transfers disabled. Verify checksums, restore the matching code and settings and point DEC_DATABASE and DEC_WORKSPACE_ROOT at the restored copies. Run SQLite integrity_check or validate the restored PostgreSQL database. Compare audit, membership, report, evaluation and version counts with the snapshot.
4. Check archived-source exclusion, representative citations, pending reviews and checkpoint recovery with test accounts. Reindex from restored documents if vectors are missing. Invalidate restored sessions and rotate exposed credentials before reconnecting. Keep the prior snapshot until an authorized operator accepts the restore. Record actual recovery time and data loss.

## Telemetry and limits

Local graph and policy records exclude prompt and completion bodies. Disable third-party instrumentation unless approved. An operator may enable aggregate Prometheus scraping with DEC_METRICS_TOKEN. Restrict it to trusted networks. The endpoint includes global job, policy event and evaluation counts. No application content is needed for scraping.

The application has no production certification. Remaining controls include independent ACLs for individual files, stronger DLP, malware scanning, enterprise identity, audit immutability, retention enforcement and a tested disaster recovery objective. Prompt screening and static SQL checks cannot establish safety or business correctness independently.

