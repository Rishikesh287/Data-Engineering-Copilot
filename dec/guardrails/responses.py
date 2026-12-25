"""Validate generated answers and reports before workflows use them."""

import re

from dec.core.security import injection
from dec.guardrails.policies import output_policy
from dec.knowledge.prompts import PROMPTS, sanitize
from dec.models.ai import Answer


def validate_response(task, raw, hits):
    # The workflow and generate() use this to check the reply before showing it.
    # Check the JSON format and make sure every citation points to a passage we sent.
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
