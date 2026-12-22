"""Shared relational persistence: SQLite on laptops, PostgreSQL in deployment."""

import contextlib
import json
import sqlite3
import time
import uuid
from pathlib import Path

DDL = """
CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL, password TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), expires BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, name TEXT NOT NULL, created BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS members (project_id TEXT NOT NULL REFERENCES projects(id), user_id TEXT NOT NULL REFERENCES users(id), role TEXT NOT NULL, PRIMARY KEY(project_id,user_id));
CREATE TABLE IF NOT EXISTS documents (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), filename TEXT NOT NULL, digest TEXT NOT NULL, revision TEXT NOT NULL, kind TEXT NOT NULL, content TEXT NOT NULL, created BIGINT NOT NULL, UNIQUE(project_id,filename,digest));
CREATE TABLE IF NOT EXISTS artifacts (document_id TEXT PRIMARY KEY REFERENCES documents(id), original BYTEA, metadata TEXT NOT NULL, archived INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS vector_state (document_id TEXT PRIMARY KEY REFERENCES documents(id), model TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS chunks (id TEXT PRIMARY KEY, document_id TEXT NOT NULL REFERENCES documents(id), location TEXT NOT NULL, content TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS graph_drafts (execution TEXT PRIMARY KEY, project TEXT NOT NULL, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tool_grants (token TEXT PRIMARY KEY, actor TEXT NOT NULL, project TEXT NOT NULL, agent TEXT NOT NULL, expires BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS evaluation_runs (id TEXT PRIMARY KEY, project TEXT NOT NULL, created BIGINT NOT NULL, report TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_evaluations ON evaluation_runs(project,created);
CREATE TABLE IF NOT EXISTS policy_events (id TEXT PRIMARY KEY, project TEXT NOT NULL, execution TEXT NOT NULL, created BIGINT NOT NULL, summary TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_policy ON policy_events(project,created);
CREATE TABLE IF NOT EXISTS agent_events (id TEXT PRIMARY KEY, project TEXT NOT NULL, execution TEXT NOT NULL, started BIGINT NOT NULL, summary TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_agent_events ON agent_events(project,execution);
CREATE TABLE IF NOT EXISTS graph_events (id TEXT PRIMARY KEY, project TEXT NOT NULL, execution TEXT NOT NULL, node TEXT NOT NULL, started BIGINT NOT NULL, duration BIGINT, calls INTEGER, tokens BIGINT, retries INTEGER, failures INTEGER);
CREATE INDEX IF NOT EXISTS ix_graph_events ON graph_events(project,execution,started);
CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), author TEXT NOT NULL REFERENCES users(id), kind TEXT NOT NULL, payload TEXT NOT NULL, state TEXT NOT NULL, created BIGINT NOT NULL, lease BIGINT NOT NULL DEFAULT 0, claim TEXT NOT NULL DEFAULT '', attempts INTEGER NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS reports (id TEXT PRIMARY KEY REFERENCES jobs(id), project_id TEXT NOT NULL REFERENCES projects(id), author TEXT NOT NULL REFERENCES users(id), kind TEXT NOT NULL, result TEXT NOT NULL, status TEXT NOT NULL, note TEXT NOT NULL, reviewer TEXT, created BIGINT NOT NULL, prior TEXT);
CREATE TABLE IF NOT EXISTS result_cache (project_id TEXT NOT NULL REFERENCES projects(id), cache_key TEXT NOT NULL, result TEXT NOT NULL, expires BIGINT NOT NULL, PRIMARY KEY(project_id,cache_key));
CREATE TABLE IF NOT EXISTS audit (id TEXT PRIMARY KEY, project_id TEXT, actor TEXT, event TEXT NOT NULL, detail TEXT NOT NULL, created BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS conversations (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), user_id TEXT NOT NULL REFERENCES users(id), created BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS turns (id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations(id), question TEXT NOT NULL, response TEXT NOT NULL, created BIGINT NOT NULL);
CREATE TABLE IF NOT EXISTS rate_limits (scope TEXT NOT NULL, bucket BIGINT NOT NULL, hits INTEGER NOT NULL, PRIMARY KEY(scope,bucket));
CREATE INDEX IF NOT EXISTS ix_chunks_doc ON chunks(document_id);
CREATE INDEX IF NOT EXISTS ix_jobs_state ON jobs(state,created);
CREATE INDEX IF NOT EXISTS ix_docs_project ON documents(project_id);
CREATE INDEX IF NOT EXISTS ix_audit_project ON audit(project_id,created);
"""


def uid():
    return uuid.uuid4().hex


def now():
    return int(time.time())


def dumps(x):
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"))


def loads(x):
    return json.loads(x)


class Connection:
    def __init__(self, raw, pg):
        self.raw, self.pg = raw, pg

    def execute(self, sql, params=()):
        return self.raw.execute(sql.replace("?", "%s") if self.pg else sql, params)


class Store:
    def __init__(self, url):
        self.url = url
        self.pg = url.startswith(("postgresql://", "postgres://"))
        if not self.pg:
            Path(url).parent.mkdir(parents=True, exist_ok=True)

    @contextlib.contextmanager
    def connect(self):
        if self.pg:
            import psycopg
            from psycopg.rows import dict_row

            raw = psycopg.connect(self.url, row_factory=dict_row)
        else:
            raw = sqlite3.connect(self.url, timeout=15)
            raw.row_factory = sqlite3.Row
            raw.execute("PRAGMA foreign_keys=ON")
            raw.execute("PRAGMA busy_timeout=15000")
        try:
            yield Connection(raw, self.pg)
            raw.commit()
        except BaseException:
            raw.rollback()
            raise
        finally:
            raw.close()

    def initialize(self):
        with self.connect() as c:
            if not self.pg:
                if (
                    c.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='documents'"
                    ).fetchone()
                    and not c.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='artifacts'"
                    ).fetchone()
                ):
                    backups = Path(self.url).parent / "backups"
                    backups.mkdir(mode=0o700, exist_ok=True)
                    with contextlib.closing(sqlite3.connect(backups / f"legacy-{uid()}.db")) as dest:
                        c.raw.backup(dest)
                        if dest.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                            raise RuntimeError("Invalid backup")
                c.execute("PRAGMA journal_mode=WAL")
            for sql in DDL.split(";"):
                if sql.strip():
                    c.execute(sql)

    def one(self, sql, args=()):
        with self.connect() as c:
            row = c.execute(sql, args).fetchone()
            return dict(row) if row else None

    def all(self, sql, args=()):
        with self.connect() as c:
            return [dict(r) for r in c.execute(sql, args).fetchall()]

    def audit(self, actor, project, event, detail=""):
        with self.connect() as c:
            c.execute(
                "INSERT INTO audit VALUES(?,?,?,?,?,?)", (uid(), project, actor, event, detail, now())
            )

    def rate(self, key, limit):
        bucket = now() // 60
        with self.connect() as c:
            x = c.execute(
                "INSERT INTO rate_limits VALUES(?,?,1) ON CONFLICT(scope,bucket) DO UPDATE SET hits=rate_limits.hits+1 RETURNING hits",
                (key, bucket),
            ).fetchone()
            c.execute("DELETE FROM rate_limits WHERE bucket < ?", (bucket - 120,))
            return x["hits"] <= limit
