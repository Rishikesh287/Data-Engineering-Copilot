"""Optional hosted embeddings for knowledge retrieval."""

import httpx

from dec.core.security import redact


def can_embed(settings):
    # retrieve() checks this because some chat providers cannot create embeddings.
    return bool(
        settings.llm_provider == "compatible"
        and not settings.databricks_serving
        and settings.remote_allowed
        and settings.llm_base_url
        and settings.embedding_model
    )


def embed(settings, request, texts):
    # Keep each vector (a list of numbers) in the same order as its input text.
    # If this fails, return None so retrieve() can still search by keyword.
    if not can_embed(settings):
        return None
    try:
        reply = request(
            "/embeddings", {"model": settings.embedding_model, "input": [redact(t) for t in texts]}
        )
        rows = sorted(reply["data"], key=lambda x: x["index"])
        vectors = [x["embedding"] for x in rows]
        if (
            len(vectors) != len(texts)
            or not vectors
            or not all(
                isinstance(v, list)
                and len(v) == len(vectors[0])
                and all(isinstance(x, (float, int)) for x in v)
                for v in vectors
            )
        ):
            return None
        return vectors
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return None
