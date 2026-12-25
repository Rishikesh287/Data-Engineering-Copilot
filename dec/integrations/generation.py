"""Standalone generation for callers outside the workflow graph."""

import time

from dec.guardrails.responses import validate_response
from dec.knowledge.prompts import PROMPTS, prepare_prompt
from dec.models.ai import Execution


def generate(gateway, task, request, hits, findings=None):
    # connection_test() and answer() skip the normal workflow.
    # Handle retries and track how long the request takes here.
    start = time.monotonic()
    version, _, _schema = PROMPTS[task]
    s = gateway.s

    def finish(value, status, attempts=0, tokens=None):
        # Return a status even if we skip the LLM call. The connection test uses this status.
        return value, Execution(
            provider=s.llm_provider,
            model=s.llm_model,
            prompt=version,
            attempts=attempts,
            latency_ms=int((time.monotonic() - start) * 1000),
            tokens=tokens,
            status=status,
        ).model_dump()

    if not gateway.enabled:
        return finish(None, "disabled")
    turns = prepare_prompt(task, request, hits, findings)
    if not turns:
        return finish(None, "insufficient or unsafe evidence")
    for attempt in range(1, s.llm_retries + 2):
        try:
            raw, tokens = gateway.invoke(turns)
            return finish(validate_response(task, raw, hits), "ok", attempt, tokens)
        except Exception:  # noqa: BLE001 - isolate optional AI dependencies
            if attempt > s.llm_retries:
                break
    return finish(None, "provider failure or invalid output", attempt)
