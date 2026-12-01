"""Command-line interface for toolpreflight."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from toolpreflight.analyzer import analyze_tools
from toolpreflight.compat import SUPPORTED_PROVIDERS, normalize_schema
from toolpreflight.loaders import load_tools
from toolpreflight.render import render_report
from toolpreflight.stdio_probe import McpProbeError, probe_stdio_server


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="toolpreflight",
        description=(
            "Pre-flight linter, token auditor, cross-provider compatibility checker, "
            "and live stdio probe for MCP servers & AI agent tools."
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    check_p = sub.add_parser(
        "check",
        help="Lint and audit a JSON tool manifest, Python module, or stdio MCP server.",
    )
    check_p.add_argument(
        "source",
        nargs="?",
        help="Path to JSON manifest (MCP/OpenAI/Anthropic/Gemini), .py file, or '-' for stdin.",
    )
    check_p.add_argument(
        "--stdio",
        help="Command to launch a live stdio MCP server instead of reading a file.",
    )
    check_p.add_argument(
        "--target",
        default=",".join(SUPPORTED_PROVIDERS),
        help=f"Comma-separated provider targets ({','.join(SUPPORTED_PROVIDERS)}).",
    )
    check_p.add_argument(
        "--max-tokens",
        type=int,
        default=None,
        help="Fail if total tool definitions exceed this token budget.",
    )
    check_p.add_argument(
        "--per-tool-limit",
        type=int,
        default=500,
        help="Warn when a single tool exceeds this token threshold (default: 500).",
    )
    check_p.add_argument(
        "--format",
        choices=("text", "json", "markdown"),
        default="text",
        help="Output format (default: text).",
    )
    check_p.add_argument(
        "--fail-on",
        choices=("error", "warning", "none"),
        default="error",
        help="Minimum severity that triggers a non-zero exit code (default: error).",
    )

    probe_p = sub.add_parser(
        "probe",
        help="Launch a live stdio MCP server, verify handshake, and audit its tools.",
    )
    probe_p.add_argument(
        "--stdio",
        required=True,
        help="Command to launch the MCP server (e.g. 'python server.py').",
    )
    probe_p.add_argument(
        "--timeout",
        type=float,
        default=10.0,
        help="Seconds to wait for each JSON-RPC response (default: 10.0).",
    )
    probe_p.add_argument(
        "--smoke-invalid",
        action="store_true",
        help="Safely test invalid arguments on tools annotated with readOnlyHint=true.",
    )
    probe_p.add_argument(
        "--target",
        default=",".join(SUPPORTED_PROVIDERS),
        help=f"Comma-separated provider targets ({','.join(SUPPORTED_PROVIDERS)}).",
    )
    probe_p.add_argument(
        "--max-tokens",
        type=int,
        default=None,
        help="Fail if total tool definitions exceed this token budget.",
    )
    probe_p.add_argument(
        "--format",
        choices=("text", "json", "markdown"),
        default="text",
        help="Output format (default: text).",
    )
    probe_p.add_argument(
        "--fail-on",
        choices=("error", "warning", "none"),
        default="error",
        help="Minimum severity that triggers a non-zero exit code (default: error).",
    )

    fix_p = sub.add_parser(
        "fix",
        help="Normalize tool schemas for a target LLM provider.",
    )
    fix_p.add_argument("source", help="Path to JSON manifest or .py file.")
    fix_p.add_argument(
        "--target",
        choices=SUPPORTED_PROVIDERS,
        default="openai_strict",
        help="Target provider schema profile (default: openai_strict).",
    )
    fix_p.add_argument(
        "-o",
        "--output",
        default="-",
        help="Output JSON file path (default: stdout).",
    )
    fix_p.add_argument(
        "--no-preserve-constraints",
        action="store_true",
        help="Do not append stripped validation constraints into property descriptions.",
    )

    return parser


def _parse_targets(raw: str) -> list[str]:
    targets = [t.strip() for t in raw.split(",") if t.strip()]
    for t in targets:
        if t not in SUPPORTED_PROVIDERS:
            raise ValueError(
                f"Unknown target '{t}'. Choose from: {', '.join(SUPPORTED_PROVIDERS)}"
            )
    return targets


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "check":
            targets = _parse_targets(args.target)
            if args.stdio:
                tools, probe_meta = probe_stdio_server(args.stdio)
                source_label = f"stdio:{args.stdio}"
            elif args.source:
                tools = load_tools(args.source)
                probe_meta = None
                source_label = args.source
            else:
                parser.error("Either <source> or --stdio must be provided.")
                return 2

            report = analyze_tools(
                tools,
                source=source_label,
                targets=targets,
                max_tokens_budget=args.max_tokens,
                per_tool_token_limit=args.per_tool_limit,
                probe=probe_meta,
            )
            print(render_report(report, args.format))
            return 1 if report.should_fail(args.fail_on) else 0

        if args.command == "probe":
            targets = _parse_targets(args.target)
            tools, probe_meta = probe_stdio_server(
                args.stdio,
                timeout_sec=args.timeout,
                smoke_invalid=args.smoke_invalid,
            )
            report = analyze_tools(
                tools,
                source=f"stdio:{args.stdio}",
                targets=targets,
                max_tokens_budget=args.max_tokens,
                probe=probe_meta,
            )
            smoke_failed = any(
                not item["handled_invalid_cleanly"] for item in probe_meta.smoke_checks
            )
            print(render_report(report, args.format))
            if smoke_failed or report.should_fail(args.fail_on):
                return 1
            return 0

        if args.command == "fix":
            tools = load_tools(args.source)
            fixed_tools = []
            for tool in tools:
                tool_dict = tool.to_mcp_dict()
                tool_dict["inputSchema"] = normalize_schema(
                    tool.input_schema,
                    target=args.target,
                    preserve_constraints=not args.no_preserve_constraints,
                )
                fixed_tools.append(tool_dict)

            rendered = json.dumps({"tools": fixed_tools}, indent=2)
            if args.output == "-":
                print(rendered)
            else:
                Path(args.output).write_text(rendered + "\n", encoding="utf-8")
            return 0

    except (FileNotFoundError, ValueError, json.JSONDecodeError, McpProbeError) as exc:
        print(f"toolpreflight error: {exc}", file=sys.stderr)
        return 2

    return 0
