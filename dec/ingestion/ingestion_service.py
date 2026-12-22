"""One ingestion path for uploads, the local inbox and read-only repository files."""

import hashlib
import re
from pathlib import Path
from typing import get_args

from dec.core.security import NotFound, authorize, redact
from dec.ingestion.folder_scanner import scan_folder
from dec.ingestion.parsers import parse, validate_file
from dec.knowledge.vectors import Vectors
from dec.models import Category, DocumentMetadata, IngestionResult
from dec.repositories.store import dumps, loads, now, uid

COLUMNS = """SELECT d.id,d.filename,d.digest,d.project_id,d.kind,d.created,d.revision,a.metadata
 FROM documents d LEFT JOIN artifacts a ON a.document_id=d.id WHERE d.project_id=? AND COALESCE(a.archived,0)=0"""


class Library:
    def __init__(self, store, settings):
        self.db = store
        self.settings = settings
        default = (
            Path(".")
            if store.pg or Path(store.url) == Path("data/dataspec.db")
            else Path(store.url).parent
        )
        self.root = Path(settings.workspace_root or default / "workspaces").absolute()

        self.vectors = Vectors(self.root, settings.local_model)

    def reindex(self, user, p, d):
        authorize(self.db, user, p, "write")
        self._doc(p, d)
        return {"index_status": self._index(p, d)}

    def _index(self, p, d, remove=False):
        if not self.vectors.model:
            return "disabled"

        def state(status):
            with self.db.connect() as c:
                c.execute(
                    "INSERT INTO vector_state VALUES(?,?,?) ON CONFLICT(document_id) DO UPDATE SET model=excluded.model,status=excluded.status",
                    (d, self.vectors.model, status),
                )
            return status

        state("indexing")
        try:
            chunks = (
                [] if remove else self.db.all("SELECT id,content FROM chunks WHERE document_id=?", (d,))
            )
            self.vectors.replace(p, d, chunks)
        except Exception:  # noqa: BLE001 - isolate optional AI dependencies
            return state("failed")
        return state("removed" if remove else "indexed" if chunks else "empty")

    def inbox(self, p):
        if not re.fullmatch("[a-f0-9]{32}", p):
            raise ValueError("Invalid workspace")
        folder = self.root / p / "uploads"
        for part in (
            self.root,
            folder.parent,
            folder,
            *(folder.parent / name for name in ("documents", "processed", "failed", "reports")),
        ):
            if part.is_symlink() or part.is_junction():
                raise ValueError("Linked workspace folders are disallowed")
            part.mkdir(mode=0o700, parents=True, exist_ok=True)
        return folder

    def documents(self, user, p):
        authorize(self.db, user, p)
        states = {
            r["id"]: r
            for r in self.db.all(
                """SELECT d.id,v.model,v.status,
        (SELECT COUNT(*) FROM chunks WHERE document_id=d.id) AS chunks
        FROM documents d LEFT JOIN vector_state v ON v.document_id=d.id WHERE d.project_id=?""",
                (p,),
            )
        }
        result = []
        for row in self.db.all(COLUMNS + " ORDER BY d.created DESC,d.id", (p,)):
            meta = loads(row.pop("metadata") or "{}")
            info = states.get(row["id"], {"model": None, "chunks": 0})
            status = (
                "disabled"
                if not self.vectors.model
                else info["status"]
                if info["model"] == self.vectors.model
                else "pending"
            )
            result.append(
                DocumentMetadata(
                    **row, file_type=Path(row["filename"]).suffix.lower(), **meta
                ).model_dump()
                | {"index_status": status, "chunk_count": info["chunks"]}
            )
        return result

    def _doc(self, p, d):
        item = self.db.one(
            """SELECT d.* FROM documents d LEFT JOIN artifacts a ON a.document_id=d.id
        WHERE d.project_id=? AND d.id=? AND COALESCE(a.archived,0)=0""",
            (p, d),
        )
        if not item:
            raise NotFound("Document not found in workspace")
        if item["kind"] == "failed":
            raise ValueError("Reprocess this document before use")
        return dict(loads(item["content"]), filename=item["filename"], revision=item["revision"])

    def ingest(
        self,
        user,
        p,
        filename,
        data,
        revision="",
        category="Other",
        source="FILE_UPLOAD",
        repository=None,
        *,
        reprocess=False,
    ):
        authorize(self.db, user, p, "write")
        ext = validate_file(filename, data, self.settings)
        if category not in get_args(Category):
            raise ValueError("Invalid category")
        filename = redact(filename)
        revision = redact(revision.strip())
        if len(revision) > 80:
            raise ValueError("Revision exceeds 80 characters")
        digest = hashlib.sha256(data).hexdigest()
        existing = self.db.one(
            """SELECT d.id,d.kind,d.revision,a.metadata,a.archived FROM documents d
        LEFT JOIN artifacts a ON d.id=a.document_id WHERE project_id=? AND filename=? AND digest=?""",
            (p, filename, digest),
        )
        if existing and existing["archived"]:
            raise ValueError("Version archived by workspace owner")
        if existing and existing["metadata"] and not reprocess:
            meta = loads(existing["metadata"])
            return IngestionResult(
                id=existing["id"],
                kind=existing["kind"],
                status=meta["status"],
                errors=meta["errors"],
                revision=existing["revision"],
                duplicate=True,
            ).model_dump()
        doc_id = existing["id"] if existing else uid()
        errors = []
        try:
            _, _, content = parse(filename, data, self.settings)
        except Exception as exc:  # noqa: BLE001 - parser libraries have distinct exception hierarchies
            message = "Invalid file. Check encoding, format or OCR installation."
            if type(exc) is ValueError and str(exc).startswith(
                (
                    "Scanned PDF",
                    "Worksheet",
                    "Table headers",
                    "No extractable",
                    "Maximum",
                    "A row",
                    "Office archive",
                    "Encrypted",
                    "PDF page",
                    "Extracted",
                    "Workbook",
                    "Table cell",
                )
            ):
                message = str(exc)
            if existing and existing["kind"] != "failed":
                raise ValueError(message) from None
            errors = [{"message": message}]
            content = {"kind": "failed", "chunks": [], "ocr_pages": 0, "pages": []}
        chunks = content.pop("chunks")
        kind = content["kind"]
        if category == "Other":
            category = {"mapping": "Source-to-Target Mapping", "sql": "SQL Script"}.get(
                kind, "PySpark Script" if ext == ".py" else "Other"
            )
        status = "failed" if errors else "parsed"
        with self.db.connect() as c:
            if self.db.pg:
                c.execute("SELECT id FROM projects WHERE id=? FOR UPDATE", (p,))
            else:
                c.execute("BEGIN IMMEDIATE")
            revisions = {
                r["revision"]
                for r in c.execute(
                    "SELECT revision FROM documents WHERE project_id=? AND filename=?", (p, filename)
                )
            }
            if existing:
                revision = existing["revision"]
                c.execute(
                    "UPDATE documents SET kind=?,content=? WHERE id=? AND project_id=?",
                    (kind, dumps(content), doc_id, p),
                )
                c.execute("DELETE FROM vector_state WHERE document_id=?", (doc_id,))
                c.execute("DELETE FROM chunks WHERE document_id=?", (doc_id,))
                c.execute("DELETE FROM result_cache WHERE project_id=?", (p,))
            else:
                if not revision or revision in revisions:
                    revision = str(
                        1
                        + max(
                            [int(r) for r in revisions if r.isdecimal() and len(r) < 12]
                            + [len(revisions)]
                        )
                    )
                inserted = c.execute(
                    "INSERT INTO documents VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(project_id,filename,digest) DO NOTHING RETURNING id",
                    (doc_id, p, filename, digest, revision, kind, dumps(content), now()),
                ).fetchone()
                if not inserted:
                    raise ValueError("Version concurrently ingested. Refresh library.")
            meta = {
                "size": len(data),
                "category": category,
                "source": source,
                "uploader": user,
                "status": status,
                "errors": errors,
                "parser_version": "3",
                "sequence": (int(revision) if revision.isdecimal() and len(revision) < 12 else 0)
                if existing
                else len(revisions) + 1,
                "repository": repository or {},
            }
            if existing and existing["metadata"]:
                original = loads(existing["metadata"])
                meta.update(
                    {
                        k: original[k]
                        for k in ("source", "uploader", "category", "repository", "sequence")
                        if k in original
                    }
                )
            DocumentMetadata(
                id=doc_id,
                filename=filename,
                project_id=p,
                revision=revision,
                kind=kind,
                digest=digest,
                created=now(),
                file_type=ext,
                **meta,
            )
            c.execute(
                """INSERT INTO artifacts(document_id,original,metadata) VALUES(?,?,?)
              ON CONFLICT(document_id) DO UPDATE SET metadata=excluded.metadata""",
                (doc_id, data, dumps(meta)),
            )
            for ch in chunks:
                c.execute(
                    "INSERT INTO chunks VALUES(?,?,?,?)", (uid(), doc_id, ch["location"], ch["content"])
                )
            c.execute(
                "INSERT INTO audit VALUES(?,?,?,?,?,?)",
                (uid(), p, user, "document." + ("reprocessed" if reprocess else status), doc_id, now()),
            )
        self._index(p, doc_id)
        return IngestionResult(
            id=doc_id,
            kind=kind,
            chunks=len(chunks),
            ocr_pages=content["ocr_pages"],
            revision=revision,
            status=status,
            errors=errors,
        ).model_dump()

    def manage(self, user, p, d, archive=False):
        authorize(self.db, user, p, "admin" if archive else "write")
        row = self.db.one(
            """SELECT d.filename,a.original FROM documents d LEFT JOIN artifacts a ON d.id=a.document_id
        WHERE project_id=? AND d.id=? AND COALESCE(a.archived,0)=0""",
            (p, d),
        )
        if not row:
            raise NotFound("Document not found")
        if archive:
            with self.db.connect() as c:
                if any(
                    d in loads(j["payload"])["ids"]
                    or d == loads(j["payload"])["options"].get("mapping_id")
                    for j in c.execute(
                        "SELECT payload FROM jobs WHERE project_id=? AND state IN ('queued','running')",
                        (p,),
                    )
                ):
                    raise ValueError("Wait for active jobs")
                c.execute(
                    """INSERT INTO artifacts(document_id,metadata,archived) VALUES(?,'{}',1)
                ON CONFLICT(document_id) DO UPDATE SET archived=1""",
                    (d,),
                )
                c.execute(
                    "INSERT INTO audit VALUES(?,?,?,?,?,?)",
                    (uid(), p, user, "document.archived", d, now()),
                )
            self._index(p, d, True)
            return {"archived": True}
        if row["original"] is None:
            raise ValueError("Legacy version. Upload original to enable reprocessing.")
        return self.ingest(user, p, row["filename"], bytes(row["original"]), reprocess=True)

    def scan(self, user, p, category="Other", revision=""):
        return scan_folder(self, user, p, category, revision)
