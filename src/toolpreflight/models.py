"""Core data models for toolpreflight."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class Severity(str, Enum):
    """Severity level for lint and compatibility findings."""

    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


@dataclass(slots=True)
class ToolSpec:
    """Normalized representation of an MCP or agent tool definition."""

    name: str
    description: str = ""
    input_schema: dict[str, Any] = field(default_factory=dict)
    annotations: dict[str, Any] = field(default_factory=dict)
    source_format: str = "mcp"

    def to_mcp_dict(self) -> dict[str, Any]:
        """Serialize back to an MCP `tools/list` entry."""
        payload: dict[str, Any] = {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
        }
        if self.annotations:
            payload["annotations"] = self.annotations
        return payload


@dataclass(slots=True)
class Finding:
    """A single lint or provider-compatibility diagnostic."""

    code: str
    severity: Severity
    tool_name: str
    message: str
    json_path: str = "$"
    hint: str = ""
    provider: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["severity"] = self.severity.value
        return data


@dataclass(slots=True)
class TokenBreakdown:
    """Token consumption breakdown for a single tool."""

    tool_name: str
    name_tokens: int
    description_tokens: int
    schema_tokens: int
    total_tokens: int
    tokenizer: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class ProviderSummary:
    """Compatibility status summary for one target LLM provider."""

    provider: str
    compatible: bool
    error_count: int
    warning_count: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class ProbeMetadata:
    """Metadata captured from a live stdio MCP server handshake."""

    command: str
    protocol_version: str
    server_name: str = ""
    server_version: str = ""
    handshake_ms: float = 0.0
    tools_list_ms: float = 0.0
    smoke_checks: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class PreflightReport:
    """Aggregated pre-flight report across lint, tokens, and provider checks."""

    source: str
    tool_count: int
    total_tokens: int
    max_tokens_budget: int | None
    grade: str
    findings: list[Finding] = field(default_factory=list)
    token_breakdowns: list[TokenBreakdown] = field(default_factory=list)
    provider_summaries: list[ProviderSummary] = field(default_factory=list)
    probe: ProbeMetadata | None = None

    @property
    def error_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == Severity.ERROR)

    @property
    def warning_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == Severity.WARNING)

    @property
    def info_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == Severity.INFO)

    @property
    def budget_exceeded(self) -> bool:
        return (
            self.max_tokens_budget is not None
            and self.total_tokens > self.max_tokens_budget
        )

    def should_fail(self, fail_on: str = "error") -> bool:
        """Determine non-zero exit condition based on policy."""
        if self.budget_exceeded:
            return True
        if fail_on == "none":
            return False
        if fail_on == "warning":
            return (self.error_count + self.warning_count) > 0
        return self.error_count > 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "tool_count": self.tool_count,
            "total_tokens": self.total_tokens,
            "max_tokens_budget": self.max_tokens_budget,
            "budget_exceeded": self.budget_exceeded,
            "grade": self.grade,
            "summary": {
                "errors": self.error_count,
                "warnings": self.warning_count,
                "info": self.info_count,
            },
            "providers": [p.to_dict() for p in self.provider_summaries],
            "tokens": [t.to_dict() for t in self.token_breakdowns],
            "findings": [f.to_dict() for f in self.findings],
            "probe": self.probe.to_dict() if self.probe else None,
        }
