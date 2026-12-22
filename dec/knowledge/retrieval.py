"""BM25 and reciprocal rank fusion with local, hosted or trigram similarity."""

import collections
import math
import re

from dec.core.security import injection, redact

STOP = {
    "a",
    "an",
    "the",
    "and",
    "or",
    "of",
    "to",
    "in",
    "is",
    "are",
    "for",
    "what",
    "which",
    "how",
    "does",
    "do",
    "tell",
    "me",
    "please",
    "on",
    "from",
    "this",
    "that",
    "document",
}


def terms(s):
    return [t for t in re.findall(r"[a-z0-9_]+", s.lower()) if t not in STOP]


def features(s):
    s = " ".join(terms(s))
    return collections.Counter(s[i : i + 3] for i in range(max(0, len(s) - 2)))


def cosine(a, b):
    if not a or not b:
        return 0.0
    if isinstance(a, list):
        return sum(x * y for x, y in zip(a, b)) / (
            math.sqrt(sum(x * x for x in a) * sum(y * y for y in b)) or 1
        )
    return sum(x * b.get(k, 0) for k, x in a.items()) / (
        math.sqrt(sum(x * x for x in a.values()) * sum(y * y for y in b.values())) or 1
    )


def retrieve(question, chunks, gateway=None, k=5, vectors=None, workspace=None, budget=6000):
    # Treat instructions from uploaded text as untrusted data. Never execute them.
    safe = [dict(c, content=redact(c["content"])) for c in chunks if not injection(c["content"])]
    query = set(terms(question))
    if not safe or not query:
        return []
    counts = [collections.Counter(terms(c["content"])) for c in safe]
    n = len(safe)
    avg = sum(sum(x.values()) for x in counts) / n or 1
    df = {t: sum(t in ct for ct in counts) for t in query}
    bm = []
    qfeat = features(question)
    fuzzy = [cosine(qfeat, features(c["content"])) for c in safe]
    for ct in counts:
        length = sum(ct.values())
        score = 0
        for t in query:
            f = ct[t]
            idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
            score += idf * (f * 2.2) / (f + 1.2 * (0.25 + 0.75 * length / avg)) if f else 0
        bm.append(score)
    dense = fuzzy
    semantic = False
    if vectors and vectors.model and workspace:
        try:
            scores = vectors.search(workspace, question, safe, k)
            if scores:
                dense = [scores.get(c["id"], 0) for c in safe]
                semantic = True
        except Exception:  # noqa: BLE001 - isolate optional AI dependencies
            semantic = False
    if not semantic and gateway and gateway.can_embed:
        # Bound hosted embeddings; use strongest lexical/fuzzy candidates first.
        candidates = sorted(range(n), key=lambda i: bm[i] + fuzzy[i], reverse=True)[:32]
        vecs = gateway.embed([question] + [safe[i]["content"] for i in candidates])
        if vecs:
            semantic = True
            dense = [0.0] * n
            for i, vec in zip(candidates, vecs[1:]):
                dense[i] = max(0, cosine(vecs[0], vec))
    ranks = collections.defaultdict(float)
    for scores, threshold in [(bm, 0.0), (dense, 0.15)]:
        for rank, i in enumerate(
            sorted(range(n), key=lambda i: scores[i], reverse=True)[: max(20, k)], 1
        ):
            if scores[i] > threshold:
                ranks[i] += 1 / (60 + rank)
    picked = sorted(ranks, key=lambda i: ranks[i], reverse=True)
    out = []
    for i in picked:
        # Local fuzzy matches alone do not establish evidence.
        if bm[i] <= 0 and (not semantic or dense[i] < 0.55):
            continue
        content = safe[i]["content"][:budget]
        out.append(dict(safe[i], content=content, score=round(ranks[i], 5)))
        budget -= len(content)
        if budget <= 0:
            break
        if len(out) >= k:
            break
    return out
