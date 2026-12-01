"""Render PreflightReport as human-readable text, JSON, or GitHub Markdown."""

from __future__ import annotations

import json

from toolpreflight.models import PreflightReport, Severity


def render_report(report: PreflightReport, fmt: str = "text") -> str:
    """Format a PreflightReport in 'text', 'json', or 'markdown'."""
    if fmt == "json":
        return json.dumps(report.to_dict(), indent=2)
    if fmt == "markdown":
        return _render_markdown(report)
    if fmt == "text":
        return _render_text(report)
    raise ValueError(f"Unsupported output format '{fmt}'. Expected text, json, or markdown.")


def _render_text(report: PreflightReport) -> str:
    lines: list[str] = []
    lines.append(f"toolpreflight report | source: {report.source}")
    lines.append("=" * 68)

    budget_str = (
        f" / {report.max_tokens_budget} max"
        if report.max_tokens_budget is not None
        else ""
    )
    budget_flag = " [EXCEEDED]" if report.budget_exceeded else ""
    lines.append(
        f"Grade: {report.grade} | Tools: {report.tool_count} | "
        f"Context Tax: ~{report.total_tokens} tokens{budget_str}{budget_flag}"
    )
    lines.append(
        f"Findings: {report.error_count} error(s), {report.warning_count} warning(s)"
    )

    if report.probe:
        p = report.probe
        lines.append(
            f"Live Probe: {p.server_name or 'server'} v{p.server_version or '?'} "
            f"(protocol {p.protocol_version}, init {p.handshake_ms} ms, "
            f"tools/list {p.tools_list_ms} ms)"
        )
        for check in p.smoke_checks:
            status = "PASS" if check["handled_invalid_cleanly"] else "FAIL"
            lines.append(
                f"  - Smoke invalid probe [{status}] {check['tool']} ({check['response_kind']})"
            )

    if report.provider_summaries:
        lines.append("")
        lines.append("Provider Compatibility:")
        for ps in report.provider_summaries:
            badge = "PASS" if ps.compatible else "FAIL"
            lines.append(
                f"  [{badge}] {ps.provider:<14} "
                f"errors={ps.error_count} warnings={ps.warning_count}"
            )

    if report.token_breakdowns:
        lines.append("")
        lines.append("Token Breakdown (heaviest first):")
        for tb in sorted(
            report.token_breakdowns, key=lambda x: x.total_tokens, reverse=True
        ):
            lines.append(
                f"  - {tb.tool_name:<28} ~{tb.total_tokens:>4} tok "
                f"(desc={tb.description_tokens}, schema={tb.schema_tokens}, {tb.tokenizer})"
            )

    if report.findings:
        lines.append("")
        lines.append("Diagnostics:")
        for f in report.findings:
            tag = "ERR " if f.severity == Severity.ERROR else "WARN"
            prov = f" [{f.provider}]" if f.provider else ""
            lines.append(
                f"  [{tag}] {f.code}{prov} {f.tool_name} ({f.json_path}): {f.message}"
            )
            if f.hint:
                lines.append(f"         hint: {f.hint}")
    else:
        lines.append("")
        lines.append("No issues found.")

    return "\n".join(lines)


def _render_markdown(report: PreflightReport) -> str:
    lines: list[str] = []
    lines.append(f"## `toolpreflight` Report — Grade **{report.grade}**")
    lines.append("")
    lines.append(f"- **Source:** `{report.source}`")
    lines.append(f"- **Tools:** {report.tool_count}")
    budget_note = (
        f" / {report.max_tokens_budget} max"
        + (" (**EXCEEDED**)" if report.budget_exceeded else "")
        if report.max_tokens_budget is not None
        else ""
    )
    lines.append(f"- **Estimated Context Tax:** ~{report.total_tokens} tokens{budget_note}")
    lines.append(
        f"- **Findings:** {report.error_count} error(s), {report.warning_count} warning(s)"
    )

    if report.provider_summaries:
        lines.append("")
        lines.append("### Provider Compatibility")
        lines.append("| Provider | Status | Errors | Warnings |")
        lines.append("| --- | --- | ---: | ---: |")
        for ps in report.provider_summaries:
            status = "PASS" if ps.compatible else "FAIL"
            lines.append(
                f"| `{ps.provider}` | {status} | {ps.error_count} | {ps.warning_count} |"
            )

    if report.token_breakdowns:
        lines.append("")
        lines.append("### Top Tools by Token Footprint")
        lines.append("| Tool | Total Tokens | Description | Schema |")
        lines.append("| --- | ---: | ---: | ---: |")
        for tb in sorted(
            report.token_breakdowns, key=lambda x: x.total_tokens, reverse=True
        )[:10]:
            lines.append(
                f"| `{tb.tool_name}` | ~{tb.total_tokens} | {tb.description_tokens} | {tb.schema_tokens} |"
            )

    if report.findings:
        lines.append("")
        lines.append("### Diagnostics")
        lines.append("| Severity | Code | Tool | Path | Message |")
        lines.append("| --- | --- | --- | --- | --- |")
        for f in report.findings:
            code = f"{f.code} ({f.provider})" if f.provider else f.code
            msg = f.message.replace("|", "\\|")
            lines.append(
                f"| {f.severity.value} | `{code}` | `{f.tool_name}` | `{f.json_path}` | {msg} |"
            )

    return "\n".join(lines)
