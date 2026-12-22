"""Local, process-independent SQLite checkpoints. Never serialize the service or prompt."""

import sqlite3
from contextlib import closing, contextmanager

from langgraph.checkpoint.sqlite import SqliteSaver
from langsmith import tracing_context


def config(workspace, execution):
    return {"configurable": {"thread_id": f"dec:{workspace}:{execution}"}, "recursion_limit": 80}


@contextmanager
def saver(root):
    folder = root / "checkpoints"
    if any(p.is_symlink() or p.is_junction() for p in (root, folder)):
        raise ValueError("Invalid checkpoint folder")
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (
        tracing_context(enabled=False),
        closing(sqlite3.connect(folder / "graphs.sqlite", timeout=20, check_same_thread=False)) as conn,
    ):
        yield SqliteSaver(conn)
