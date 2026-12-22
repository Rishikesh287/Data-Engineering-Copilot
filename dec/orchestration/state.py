"""Only opaque references, counts and fixed status codes cross checkpoint boundaries."""

from typing import TypedDict

from pydantic import BaseModel, ConfigDict, Field

from dec.workflows import KINDS


class State(TypedDict, total=False):
    execution_id: str
    workspace: str
    user: str
    workflow: str
    documents: list[str]
    versions: dict[str, str]
    request_ref: str
    evidence: list[str]
    findings: int
    llm_response: str
    validation: list[str]
    retries: int
    status: str
    error: str
    report_id: str
    human_review: str
    reasons: list[str]


class Request(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    execution_id: str = Field(pattern="^[a-f0-9]{32}$")
    workspace: str = Field(min_length=1)
    user: str = Field(min_length=1)
    workflow: str
    documents: list[str] = Field(max_length=20)

    def initial(self):
        if self.workflow not in KINDS | {"knowledge"} or bool(self.documents) == (
            self.workflow == "knowledge"
        ):
            raise ValueError("Invalid workflow request")
        return State(
            **self.model_dump(),
            request_ref=self.execution_id,
            status="started",
            retries=0,
            validation=[],
            evidence=[],
            findings=0,
            llm_response="none",
            error="",
            human_review="none",
            reasons=[],
        )
