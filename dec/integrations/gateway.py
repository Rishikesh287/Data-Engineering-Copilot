"""Central provider access. Hosted document transfer is opt-in."""

import re
import time

import httpx

from dec.core.security import injection, redact
from dec.guardrails.policies import output_policy, request_policy
from dec.knowledge.prompts import PROMPTS, messages, sanitize
from dec.models.ai import Answer, Citation, Execution
from dec.observability.tracing import measure


class Gateway:
    def __init__(self, settings, provider=None):
        self.provider = provider
        self.s = settings

    @property
    def enabled(self):
        s = self.s
        if s.llm_provider == "mock":
            return self.provider is not None
        return bool(
            s.remote_allowed
            and s.llm_model
            and (
                self.provider
                or (s.llm_provider == "groq" and s.llm_api_key)
                or (s.llm_provider == "compatible" and s.llm_base_url)
            )
        )

    @property
    def can_embed(self):
        return bool(
            self.s.llm_provider == "compatible"
            and not self.s.databricks_serving
            and self.s.remote_allowed
            and self.s.llm_base_url
            and self.s.embedding_model
        )

    def request(self, path, body):
        if not self.s.remote_allowed:
            raise ValueError("Remote access disabled")
        headers = {"Authorization": "Bearer " + self.s.llm_api_key} if self.s.llm_api_key else {}
        with httpx.Client(timeout=self.s.llm_timeout, follow_redirects=False, trust_env=False) as client:
            if self.s.databricks_serving:
                if path != "/chat/completions":
                    raise ValueError("Serving endpoint only supports chat")
                path = ""
                body = {k: v for k, v in body.items() if k != "model"}
            r = client.post(self.s.llm_base_url + path, headers=headers, json=body)
            r.raise_for_status()
            return r.json()

    def embed(self, texts):
        if not self.can_embed:
            return None
        try:
            reply = self.request(
                "/embeddings", {"model": self.s.embedding_model, "input": [redact(t) for t in texts]}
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

    def _chat(self, turns):
        s = self.s
        if self.provider:
            return self.provider(turns), None
        if s.llm_provider == "groq":
            from langchain_groq import ChatGroq

            model = ChatGroq(
                model=s.llm_model,
                api_key=s.llm_api_key,
                temperature=s.llm_temperature,
                max_tokens=s.llm_tokens,
                timeout=s.llm_timeout,
                max_retries=0,
                base_url=s.llm_base_url or None,
            )
            response = model.invoke(turns)
            measure(response.usage_metadata or {})
            return response.content, (response.usage_metadata or {}).get("total_tokens")
        reply = self.request(
            "/chat/completions",
            {
                "model": s.llm_model,
                "messages": turns,
                "temperature": s.llm_temperature,
                "max_tokens": s.llm_tokens,
            },
        )
        measure(reply.get("usage") or {})
        return reply["choices"][0]["message"]["content"], reply.get("usage", {}).get("total_tokens")

    def prepare(self, task, request, hits, findings=None):
        evidence = [
            Citation(id=h["id"], content=h["content"], location=h.get("location", "")).model_dump()
            | {k: h[k] for k in ("filename", "revision", "document_id") if k in h}
            for h in hits
        ]
        turns = messages(task, request, evidence, findings)
        if not evidence or injection(turns[-1]["content"]):
            return None
        return turns

    def validate(self, task, raw, hits):
        schema = PROMPTS[task][2]
        allowed = {h["id"] for h in hits}
        if len(raw) > 64000:
            raise ValueError
        obj = schema.model_validate_json(raw.strip().removeprefix("```json").removesuffix("```"))
        clean = obj.model_dump_json()
        if (
            injection(clean)
            or sanitize(obj.model_dump()) != obj.model_dump()
            or (task == "sql_review" and re.search(r"\d\s*(%|percent)", clean, re.IGNORECASE))
        ):
            raise ValueError
        if isinstance(obj, Answer):
            if bool(obj.answer) != bool(obj.citations):
                raise ValueError
            rows = [obj]
        else:
            rows = (
                obj.recommendations
                if task == "sql_review"
                else obj.hypotheses
                if task == "reconcile"
                else obj.scenarios
            )
        if any(set(row.citations) - allowed for row in rows):
            raise ValueError
        output_policy(task, rows, hits).enforce()
        return obj.model_dump()

    def invoke(self, turns):
        if not self.enabled:
            raise ValueError("Provider disabled")
        request_policy(turns, self.s).enforce()
        return self._chat(turns)

    def generate(self, task, request, hits, findings=None):
        start = time.monotonic()
        version, _, _schema = PROMPTS[task]
        s = self.s

        def finish(value, status, attempts=0, tokens=None):
            return value, Execution(
                provider=s.llm_provider,
                model=s.llm_model,
                prompt=version,
                attempts=attempts,
                latency_ms=int((time.monotonic() - start) * 1000),
                tokens=tokens,
                status=status,
            ).model_dump()

        if not self.enabled:
            return finish(None, "disabled")
        turns = self.prepare(task, request, hits, findings)
        if not turns:
            return finish(None, "insufficient or unsafe evidence")
        for attempt in range(1, s.llm_retries + 2):
            try:
                raw, tokens = self.invoke(turns)
                return finish(self.validate(task, raw, hits), "ok", attempt, tokens)
            except Exception:  # noqa: BLE001 - isolate optional AI dependencies
                if attempt > s.llm_retries:
                    break
        return finish(None, "provider failure or invalid output", attempt)

    def answer(self, question, evidence):
        return self.generate("ask", question, evidence)[0]
