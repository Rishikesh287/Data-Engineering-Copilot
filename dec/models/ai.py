from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Strict(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, str_strip_whitespace=True, str_max_length=5000
    )


class Execution(Strict):
    provider: str
    model: str
    prompt: str
    attempts: int
    latency_ms: int
    tokens: int | None = None
    status: str


class Citation(Strict):
    id: str
    content: str
    location: str


class Answer(Strict):
    answer: str
    citations: list[str]
    missing_information: list[str] = []


class Recommendation(Strict):
    finding: int = Field(ge=0)
    remediation: str = Field(min_length=1)
    suggested_sql: str | None = None
    explanation: str = Field(min_length=1)
    assumptions: list[str]
    semantic_risks: list[str] = Field(min_length=1)
    runtime_validation: list[str] = Field(min_length=1)
    citations: list[str] = Field(min_length=1)


class Review(Strict):
    recommendations: list[Recommendation] = Field(max_length=10)


class Scenario(Strict):
    rule_index: int = Field(ge=0)
    category: Literal[
        "business", "positive", "negative", "boundary", "complex", "aggregation", "reconciliation"
    ]
    scenario: str = Field(min_length=1)
    expected_result: str = Field(min_length=1)
    draft_sql: str | None = None
    assumptions: list[str]
    missing_information: list[str]
    citations: list[str] = Field(min_length=1)


class Tests(Strict):
    scenarios: list[Scenario] = Field(max_length=16)


class Hypothesis(Strict):
    cause: str = Field(min_length=1)
    confidence: Literal["low", "medium", "high"]
    uncertainty: str = Field(min_length=1)
    diagnostic_sql: str | None = None
    next_steps: list[str] = Field(min_length=1)
    citations: list[str] = Field(min_length=1)


class Investigation(Strict):
    hypotheses: list[Hypothesis] = Field(max_length=5)
