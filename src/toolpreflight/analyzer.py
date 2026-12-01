"""High-level analysis orchestration for toolpreflight."""

from __future__ import annotations

from toolpreflight.compat import SUPPORTED_PROVIDERS, check_compatibility
from toolpreflight.models import (
    PreflightReport,
    ProbeMetadata,
    Severity,
    ToolSpec,
)
from toolpreflight.rules import lint_tools
from toolpreflight.tokens import measure_tool_tokens


def analyze_tools(
    tools: list[ToolSpec],
    *,
    source: str = "<memory>",
    targets: list[str] | None = None,
    max_tokens_budget: int | None = None,
    per_tool_token_limit: int = 500,
    probe: ProbeMetadata | None = None,
) -> PreflightReport:
    """Run token estimation, lint rules, and provider compatibility checks."""
    active_targets = targets if targets is not None else list(SUPPORTED_PROVIDERS)

    breakdowns = [measure_tool_tokens(tool) for tool in tools]
    total_tokens = sum(item.total_tokens for item in breakdowns)
    token_map = {item.tool_name: item.total_tokens for item in breakdowns}

    lint_findings = lint_tools(
        tools,
        per_tool_token_limit=per_tool_token_limit,
        token_totals=token_map,
    )
    compat_findings, provider_summaries = check_compatibility(tools, active_targets)
    all_findings = lint_findings + compat_findings

    budget_exceeded = (
        max_tokens_budget is not None and total_tokens > max_tokens_budget
    )
    grade = _compute_grade(
        error_count=sum(1 for f in all_findings if f.severity == Severity.ERROR),
        warning_count=sum(1 for f in all_findings if f.severity == Severity.WARNING),
        budget_exceeded=budget_exceeded,
    )

    return PreflightReport(
        source=source,
        tool_count=len(tools),
        total_tokens=total_tokens,
        max_tokens_budget=max_tokens_budget,
        grade=grade,
        findings=all_findings,
        token_breakdowns=breakdowns,
        provider_summaries=provider_summaries,
        probe=probe,
    )


def _compute_grade(
    *, error_count: int, warning_count: int, budget_exceeded: bool
) -> str:
    score = 100 - (error_count * 18) - (warning_count * 5) - (15 if budget_exceeded else 0)
    if score >= 90 and error_count == 0:
        return "A"
    if score >= 75:
        return "B"
    if score >= 60:
        return "C"
    if score >= 40:
        return "D"
    return "F"
