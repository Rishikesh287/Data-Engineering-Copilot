"""Validated API and ingestion contracts."""

from typing import Literal

from pydantic import BaseModel, Field

Category = Literal[
    "BRD",
    "FSD",
    "Technical Specification",
    "PDM",
    "Source-to-Target Mapping",
    "SQL Script",
    "PySpark Script",
    "Source Dataset",
    "Target Dataset",
    "Data Quality Rules",
    "Architecture Document",
    "Other",
]


class SourceReference(BaseModel):
    location: str
    text: str


class ParsedWorksheet(BaseModel):
    name: str
    rows: list[dict[str, str]]
    row_numbers: list[int] = []


class MappingRecord(BaseModel):
    source_table: str
    source_column: str
    target_table: str
    target_column: str
    data_type: str
    source_type: str = ""
    nullable: str
    mandatory: str = ""
    primary_key: str
    business_key: str = ""
    transformation: str
    sheet: str
    row: int


class ParsedDocument(BaseModel):
    pages: list[SourceReference]
    tables: list[ParsedWorksheet]
    mapping: list[MappingRecord]
    kind: str
    ocr_pages: int
    chunks: list[dict[str, str]]


class ValidationIssue(BaseModel):
    message: str
    stage: str = "parse"


class DocumentMetadata(BaseModel):
    id: str
    project_id: str
    filename: str
    revision: str
    kind: str
    created: int
    digest: str
    category: Category = "Other"
    file_type: str
    size: int | None = None
    source: Literal["FILE_UPLOAD", "WORKSPACE_FOLDER", "AZURE_DEVOPS", "LEGACY"] = "LEGACY"
    uploader: str | None = None
    status: Literal["parsed", "failed"] = "parsed"
    errors: list[ValidationIssue] = []
    parser_version: str = "legacy"
    repository: dict[str, str] = {}


class IngestionResult(BaseModel):
    id: str
    kind: str
    duplicate: bool = False
    chunks: int = 0
    ocr_pages: int = 0
    revision: str
    status: str
    errors: list[ValidationIssue] = []


class PasswordChange(BaseModel):
    current: str = Field(max_length=128)
    password: str = Field(max_length=128)


class RepositoryRequest(BaseModel):
    sample: bool = True
    organization: str = Field(default="", max_length=100)
    project: str = Field(default="", max_length=120)
    repository: str = Field(default="", max_length=120)
    branch: str = Field(default="main", min_length=1, max_length=200)
    path: str = Field(default="/", max_length=500)


class Login(BaseModel):
    username: str = Field(max_length=80)
    password: str = Field(max_length=128)


class Project(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class Grant(BaseModel):
    username: str = Field(max_length=80)
    role: str


class Ask(BaseModel):
    mode: Literal["ai", "rules", "agent"] = "ai"
    category: Category | None = None
    revision: str | None = None
    top_k: int | None = Field(None, ge=1, le=30)
    question: str = Field(min_length=2, max_length=2000)
    conversation_id: str | None = Field(default=None, max_length=32)


class Job(BaseModel):
    mode: Literal["rules", "ai", "agent"] = "rules"
    kind: str
    document_ids: list[str] = Field(min_length=1, max_length=20)
    keys: list[str] = Field(default_factory=list, max_length=20)
    disabled_rules: list[str] = Field(default_factory=list, max_length=30)
    mapping_id: str | None = None
    prior: str | None = None


class Review(BaseModel):
    status: str
    note: str = Field(default="", max_length=2000)
