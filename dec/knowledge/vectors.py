"""Local-only embeddings. Chroma returns IDs, never authoritative document text."""

import hashlib
import os
from functools import lru_cache
from threading import RLock


@lru_cache(maxsize=2)
def encoder(model):
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ["HF_HUB_OFFLINE"] = "1"
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(model, local_files_only=True, trust_remote_code=False)


@lru_cache(maxsize=4)
def client(path):
    import chromadb
    from chromadb.config import Settings

    return chromadb.PersistentClient(path=path, settings=Settings(anonymized_telemetry=False))


class Vectors:
    def __init__(self, root, model):
        self.path = str(root / "vectors")
        self.model = model
        self.cache = {}
        self.lock = RLock()

    def collection(self, p):
        key = hashlib.sha256((p + "|" + self.model).encode()).hexdigest()
        return client(self.path).get_or_create_collection(
            "dec-" + key[:48], metadata={"hnsw:space": "cosine"}
        )

    def encode(self, texts):
        with self.lock:
            missing = list(dict.fromkeys(t for t in texts if t not in self.cache))
            if missing:
                values = encoder(self.model).encode(missing, batch_size=32, normalize_embeddings=True)
                self.cache.update(zip(missing, values.tolist(), strict=True))
            result = [self.cache[t] for t in texts]
            while len(self.cache) > 2048:
                self.cache.pop(next(iter(self.cache)))
            return result

    def replace(self, p, d, chunks):
        with self.lock:
            col = self.collection(p)
            col.delete(where={"document": d})
            for i in range(0, len(chunks), 64):
                batch = chunks[i : i + 64]
                col.upsert(
                    ids=[r["id"] for r in batch],
                    embeddings=self.encode([r["content"] for r in batch]),
                    metadatas=[{"document": d, "workspace": p} for r in batch],
                )

    def search(self, p, query, rows, k):
        ids = {r["id"] for r in rows}
        docs = list({r["document_id"] for r in rows})
        result = self.collection(p).query(
            query_embeddings=self.encode([query]),
            n_results=min(len(ids), max(20, k)),
            where={"$and": [{"workspace": p}, {"document": {"$in": docs}}]},
            include=["distances"],
        )
        return {i: 1 - dist for i, dist in zip(result["ids"][0], result["distances"][0]) if i in ids}
