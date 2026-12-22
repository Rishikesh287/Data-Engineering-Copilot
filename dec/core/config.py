"""Explicit runtime configuration; no credentials are committed."""

import json
import os
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Settings:
    database: str = field(default="data/dataspec.db", repr=False)
    llm_base_url: str = ""
    llm_api_key: str = field(default="", repr=False)
    llm_model: str = ""
    embedding_model: str = ""
    inline_worker: bool = True
    max_upload: int = 12 * 1024 * 1024
    max_pages: int = 150
    max_cells: int = 60000
    session_seconds: int = 8 * 3600
    job_lease_seconds: int = 1800
    request_limit: int = 120
    allow_remote_documents: bool = False
    metrics_token: str = field(default="", repr=False)

    workspace_root: str = ""
    azure_pat: str = field(default="", repr=False)
    azure_scope: str = ""
    password_min: int = 6
    password_max: int = 20
    password_strong: bool = False

    llm_provider: str = "compatible"
    llm_temperature: float = 0.0
    llm_tokens: int = 1600
    llm_timeout: int = 35
    llm_retries: int = 1
    local_model: str = ""
    rag_k: int = 5
    price_per_million: float | None = None
    prompt_chars: int = 64000
    context_chars: int = 6000

    profile: str = "PERSONAL_DEMO"
    approved_endpoint: str = ""
    mapping_aliases: dict[str, list[str]] = field(default_factory=dict)

    databricks_serving: bool = False
    mcp_enabled: bool = False
    api_url: str = "http://127.0.0.1:8080"
    agent_iterations: int = 3
    agent_tools: int = 4
    agent_calls: int = 5
    agent_seconds: int = 90
    agent_context: int = 18000
    agent_tokens: int = 32000

    @property
    def remote_allowed(self):
        if not self.allow_remote_documents:
            return False
        if self.profile == "PERSONAL_DEMO" and not self.databricks_serving:
            return True
        endpoint = urlsplit(self.llm_base_url)
        return bool(
            self.llm_provider == "compatible"
            and self.approved_endpoint
            and self.llm_base_url == self.approved_endpoint
            and endpoint.hostname
            and not (endpoint.username or endpoint.password or endpoint.query or endpoint.fragment)
            and (
                endpoint.scheme == "https"
                or (endpoint.scheme == "http" and endpoint.hostname in {"localhost", "127.0.0.1", "::1"})
            )
        )

    def __post_init__(self):
        if self.mcp_enabled and not re.fullmatch(
            r"http://(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?", self.api_url
        ):
            raise ValueError("Local MCP requires a loopback DEC_API_URL")
        if not (
            1 <= self.agent_iterations <= 12
            and 1 <= self.agent_tools <= 20
            and 1 <= self.agent_calls <= 20
            and 1 <= self.agent_seconds <= 600
            and 256 <= self.agent_tokens <= 200000
            and 512 <= self.agent_context <= 50000
        ):
            raise ValueError("Invalid investigation limits")
        if self.profile not in {"PERSONAL_DEMO", "ENTERPRISE_LOCAL"}:
            raise ValueError("Invalid execution profile")
        if not isinstance(self.mapping_aliases, dict) or any(
            not isinstance(v, list) or not all(isinstance(a, str) for a in v)
            for v in self.mapping_aliases.values()
        ):
            raise ValueError("Mapping aliases must be arrays of header names")
        if not (
            1024 <= self.prompt_chars <= 100000
            and (self.price_per_million is None or 0 <= self.price_per_million <= 1000000)
            and 0 <= self.llm_retries <= 3
            and 1 <= self.llm_timeout <= 120
            and 0 <= self.llm_temperature <= 2
            and 64 <= self.llm_tokens <= 8192
            and 1 <= self.rag_k <= 30
            and 500 <= self.context_chars <= 30000
        ):
            raise ValueError("Invalid AI limits")
        if not 6 <= self.password_min <= self.password_max <= 128:
            raise ValueError("Invalid password limits")

    @classmethod
    def from_env(cls):
        try:
            from dotenv import load_dotenv

            load_dotenv()
        except ImportError:
            pass
        return cls(
            databricks_serving=os.getenv("DEC_DATABRICKS_SERVING", "0") == "1",
            mcp_enabled=os.getenv("DEC_MCP_ENABLED", "0") == "1",
            api_url=os.getenv("DEC_API_URL", "http://127.0.0.1:8080").rstrip("/"),
            agent_iterations=int(os.getenv("DEC_AGENT_ITERATIONS", "3")),
            agent_tools=int(os.getenv("DEC_AGENT_TOOLS", "4")),
            agent_calls=int(os.getenv("DEC_AGENT_LLM_CALLS", "5")),
            agent_seconds=int(os.getenv("DEC_AGENT_SECONDS", "90")),
            agent_context=int(os.getenv("DEC_AGENT_CONTEXT", "18000")),
            agent_tokens=int(os.getenv("DEC_AGENT_TOKENS", "32000")),
            profile=os.getenv("DEC_PROFILE", "PERSONAL_DEMO"),
            approved_endpoint=os.getenv("DEC_APPROVED_LLM_ENDPOINT", "").rstrip("/"),
            mapping_aliases=json.loads(os.getenv("DEC_MAPPING_ALIASES", "{}")),
            llm_provider=str(os.getenv("DEC_LLM_PROVIDER", "compatible")),
            llm_temperature=float(os.getenv("DEC_LLM_TEMPERATURE", "0.0")),
            llm_tokens=int(os.getenv("DEC_LLM_TOKENS", "1600")),
            llm_timeout=int(os.getenv("DEC_LLM_TIMEOUT", "35")),
            llm_retries=int(os.getenv("DEC_LLM_RETRIES", "1")),
            local_model=str(os.getenv("DEC_LOCAL_MODEL", "")),
            rag_k=int(os.getenv("DEC_RAG_K", "5")),
            price_per_million=float(os.environ["DEC_PRICE_PER_MILLION"])
            if os.getenv("DEC_PRICE_PER_MILLION")
            else None,
            prompt_chars=int(os.getenv("DEC_PROMPT_CHARS", "64000")),
            context_chars=int(os.getenv("DEC_CONTEXT_CHARS", "6000")),
            workspace_root=os.getenv("DEC_WORKSPACE_ROOT", ""),
            azure_pat=os.getenv("DEC_AZURE_PAT", ""),
            azure_scope=os.getenv("DEC_AZURE_SCOPE", ""),
            password_min=int(os.getenv("DEC_PASSWORD_MIN", "6")),
            password_max=int(os.getenv("DEC_PASSWORD_MAX", "20")),
            password_strong=os.getenv("DEC_PASSWORD_STRONG", "0") == "1",
            database=os.getenv("DEC_DATABASE", "data/dataspec.db"),
            llm_base_url=os.getenv("DEC_LLM_BASE_URL", "").rstrip("/"),
            llm_api_key=os.getenv("DEC_LLM_API_KEY", ""),
            llm_model=os.getenv("DEC_LLM_MODEL", ""),
            embedding_model=os.getenv("DEC_EMBEDDING_MODEL", ""),
            inline_worker=os.getenv("DEC_INLINE_WORKER", "1") == "1",
            allow_remote_documents=os.getenv("DEC_ALLOW_REMOTE_DOCUMENTS", "0") == "1",
            metrics_token=os.getenv("DEC_METRICS_TOKEN", ""),
        )
