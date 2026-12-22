"""Protocol contracts shared by MCP server, host and authenticated API."""

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from dec.models import RepositoryRequest


class Input(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)


class Project(Input):
    project_id: str = Field(pattern="^[a-f0-9]{32}$")


class Browse(Project):
    offset: int = Field(default=0, ge=0, le=100000)
    limit: int = Field(default=8, ge=1, le=20)


class Document(Browse):
    document_id: str = Field(pattern="^[a-f0-9]{32}$")
    section: str = Field(default="", max_length=128)


class Search(Project):
    question: str = Field(min_length=2, max_length=1000)
    revision: str | None = Field(default=None, max_length=80)
    limit: int = Field(default=4, ge=1, le=8)


class Query(Project):
    sql: str = Field(min_length=1, max_length=5000)


class Cases(Project):
    cases: list[str] = Field(min_length=1, max_length=30)


class Repo(Project, RepositoryRequest):
    pass


class Evidence(Input):
    id: str
    document_id: str
    filename: str
    revision: str
    location: str
    content: str = Field(max_length=1000)


class Result(Input):
    items: list[dict] = Field(default_factory=list, max_length=20)
    sources: list[Evidence] = Field(default_factory=list, max_length=8)
    truncated: bool = False


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    arguments: type[Input]
    permission: str = "read"
    scope: str = "workspace"
    timeout: int = 15
    output: type[Result] = Result
    access: Literal["read"] = "read"


TOOLS = {}


def register(name, description, model=Document, **kw):
    TOOLS[name] = Tool(name, description, model, **kw)


register("list_projects", "List workspaces visible to the current user.", Input, scope="membership")
register("list_documents", "List active documents and their version IDs.", Browse)
register("list_reports", "List recent report references without content.", Browse)
register("get_document_metadata", "Read one document's category and version.")
register("get_document_content", "Read bounded source chunks filtered by location.")
register("retrieve_mapping_rows", "Inspect mapping rows by worksheet or row.")
for name, description in {
    "search_knowledge": "Find cited passages using hybrid search with optional revision.",
    "retrieve_business_rules": "Search business and data quality rules.",
    "retrieve_business_requirements": "Retrieve BRD, FSD and technical requirements.",
    "retrieve_schema_metadata": "Find mapping or physical schema evidence.",
    "retrieve_sql_best_practices": "Retrieve Spark and Databricks guidance.",
    "search_sql_best_practices": "Search for SQL performance guidance.",
}.items():
    register(name, description, Search)
for name, description in {
    "parse_sql": "Parse supplied SQL and return query sections.",
    "analyze_cte_dependencies": "Inspect selected CTEs and their dependencies.",
    "run_sql_review_rules": "Read static Databricks findings.",
    "analyze_supplied_execution_plan": "Find scan, spill, exchange and join markers in uploaded text.",
    "analyze_mapping": "Check mapping metadata and data types.",
    "retrieve_transformation_rules": "Find transformation rules in a mapping.",
    "generate_standard_etl_checks": "Generate deterministic draft ETL checks.",
}.items():
    register(name, description)
register("validate_sql_syntax", "Check a single proposed read-only Databricks query.", Query)
register("validate_test_sql", "Check a draft test query without executing it.", Query)
register("deduplicate_test_cases", "Return unique normalized scenario descriptions.", Cases)
for name, description in {
    "test_repository_connection": "Probe configured repository access.",
    "list_repository_files": "List authorized SQL files.",
    "get_repository_sql": "Read a bounded SQL file at the resolved commit.",
    "get_repository_metadata": "Return permitted SQL paths and commit IDs.",
    "list_repository_folder": "List immediate permitted folder entries.",
}.items():
    register(name, description, Repo, permission="admin", timeout=30)

COMMON = {
    "list_documents",
    "get_document_metadata",
    "get_document_content",
    "search_knowledge",
    "retrieve_schema_metadata",
}
POLICIES = {
    "sql_review": COMMON
    | {
        "parse_sql",
        "analyze_cte_dependencies",
        "run_sql_review_rules",
        "retrieve_mapping_rows",
        "search_sql_best_practices",
        "analyze_supplied_execution_plan",
    },
    "tests": COMMON
    | {
        "analyze_mapping",
        "retrieve_mapping_rows",
        "retrieve_business_requirements",
        "retrieve_transformation_rules",
        "retrieve_business_rules",
        "generate_standard_etl_checks",
    },
    "knowledge": COMMON
    | {
        "retrieve_mapping_rows",
        "retrieve_transformation_rules",
        "retrieve_business_requirements",
        "retrieve_business_rules",
        "retrieve_sql_best_practices",
    },
    "reconcile": COMMON
    | {
        "retrieve_mapping_rows",
        "retrieve_transformation_rules",
        "analyze_cte_dependencies",
        "retrieve_business_rules",
    },
    "probe": {"list_documents"},
}
