"""toolpreflight: Pre-flight linter, token auditor, and compatibility checker for AI tools."""

from toolpreflight.analyzer import analyze_tools
from toolpreflight.compat import SUPPORTED_PROVIDERS, check_compatibility, normalize_schema
from toolpreflight.loaders import load_tools, parse_tool_payload
from toolpreflight.models import (
    Finding,
    PreflightReport,
    ProbeMetadata,
    ProviderSummary,
    Severity,
    TokenBreakdown,
    ToolSpec,
)
from toolpreflight.render import render_report
from toolpreflight.stdio_probe import McpProbeError, probe_stdio_server

__all__ = [
    "SUPPORTED_PROVIDERS",
    "Finding",
    "McpProbeError",
    "PreflightReport",
    "ProbeMetadata",
    "ProviderSummary",
    "Severity",
    "TokenBreakdown",
    "ToolSpec",
    "analyze_tools",
    "check_compatibility",
    "load_tools",
    "normalize_schema",
    "parse_tool_payload",
    "probe_stdio_server",
    "render_report",
]
__version__ = "0.1.0"
