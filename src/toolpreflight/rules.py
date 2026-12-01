"""Deterministic lint rules for MCP and AI agent tool definitions."""

from __future__ import annotations

import re
from typing import Any

from toolpreflight.models import Finding, Severity, ToolSpec

_GENERIC_DESCRIPTIONS = {
    "todo",
    "tbd",
    "helper",
    "tool",
    "run tool",
    "execute",
    "perform action",
    "no description",
}

_MUTATING_PREFIXES = (
    "delete_",
    "remove_",
    "drop_",
    "destroy_",
    "purge_",
    "write_",
    "create_",
    "update_",
    "patch_",
    "put_",
    "post_",
    "send_",
    "exec_",
    "execute_",
    "run_",
    "modify_",
    "set_",
    "cancel_",
    "revoke_",
)

_STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "for",
    "from",
    "in",
    "into",
    "is",
    "it",
    "of",
    "on",
    "or",
    "that",
    "the",
    "this",
    "to",
    "using",
    "with",
}

_WORD_RE = re.compile(r"[a-z0-9]+")


def lint_tools(
    tools: list[ToolSpec],
    *,
    per_tool_token_limit: int = 500,
    token_totals: dict[str, int] | None = None,
    similarity_threshold: float = 0.58,
) -> list[Finding]:
    """Run all TPxxx quality, ergonomics, and safety lint rules."""
    findings: list[Finding] = []
    seen_names: set[str] = set()

    for tool in tools:
        if tool.name in seen_names:
            findings.append(
                Finding(
                    code="TP011",
                    severity=Severity.ERROR,
                    tool_name=tool.name or "<unnamed>",
                    message=f"Duplicate tool name '{tool.name}'.",
                    json_path="$.name",
                    hint="Ensure every tool exposes a unique name within the server.",
                )
            )
        elif tool.name:
            seen_names.add(tool.name)

        findings.extend(_lint_single_tool(tool))

        if token_totals and tool.name in token_totals:
            tok_count = token_totals[tool.name]
            if tok_count > per_tool_token_limit:
                findings.append(
                    Finding(
                        code="TP009",
                        severity=Severity.WARNING,
                        tool_name=tool.name,
                        message=(
                            f"Tool definition uses ~{tok_count} tokens "
                            f"(recommended <= {per_tool_token_limit})."
                        ),
                        json_path="$",
                        hint="Trim verbose prose or split overly broad schemas into focused tools.",
                    )
                )

    findings.extend(_lint_tool_collisions(tools, similarity_threshold))
    return findings


def _lint_single_tool(tool: ToolSpec) -> list[Finding]:
    findings: list[Finding] = []
    name = tool.name or "<unnamed>"
    desc = tool.description.strip()

    if not desc:
        findings.append(
            Finding(
                code="TP001",
                severity=Severity.ERROR,
                tool_name=name,
                message="Tool description is missing.",
                json_path="$.description",
                hint="Add a clear 1-2 sentence description explaining when and why to call this tool.",
            )
        )
    elif len(desc) < 20 or desc.lower().rstrip(".") in _GENERIC_DESCRIPTIONS:
        findings.append(
            Finding(
                code="TP002",
                severity=Severity.WARNING,
                tool_name=name,
                message=f"Tool description is too short or generic ({len(desc)} chars).",
                json_path="$.description",
                hint="Describe inputs, side effects, and when to prefer this tool over alternatives.",
            )
        )

    schema = tool.input_schema
    if not isinstance(schema, dict) or not schema:
        findings.append(
            Finding(
                code="TP003",
                severity=Severity.ERROR,
                tool_name=name,
                message="Missing or empty inputSchema.",
                json_path="$.inputSchema",
                hint='Provide at minimum {"type": "object", "properties": {}}.',
            )
        )
    else:
        root_type = schema.get("type")
        if root_type != "object":
            findings.append(
                Finding(
                    code="TP003",
                    severity=Severity.ERROR,
                    tool_name=name,
                    message=f"Root inputSchema type must be 'object', got {root_type!r}.",
                    json_path="$.inputSchema.type",
                    hint="Wrap parameters inside a top-level JSON Schema object.",
                )
            )
        findings.extend(_walk_schema(name, schema, "$.inputSchema", depth=0))

    if _looks_mutating(name) and not _has_safety_annotations(tool.annotations):
        findings.append(
            Finding(
                code="TP008",
                severity=Severity.WARNING,
                tool_name=name,
                message="Mutating/destructive tool name lacks MCP safety annotations.",
                json_path="$.annotations",
                hint="Set annotations.readOnlyHint and annotations.destructiveHint explicitly.",
            )
        )

    return findings


def _walk_schema(
    tool_name: str, node: Any, path: str, depth: int
) -> list[Finding]:
    if not isinstance(node, dict):
        return []

    findings: list[Finding] = []
    if depth > 4:
        findings.append(
            Finding(
                code="TP006",
                severity=Severity.WARNING,
                tool_name=tool_name,
                message=f"Schema nesting depth ({depth}) exceeds recommended maximum of 4.",
                json_path=path,
                hint="Flatten deeply nested parameter objects to improve LLM argument accuracy.",
            )
        )
        return findings

    node_type = node.get("type")
    if node_type == "array" and "items" not in node:
        findings.append(
            Finding(
                code="TP005",
                severity=Severity.ERROR,
                tool_name=tool_name,
                message="Array schema is missing 'items'.",
                json_path=path,
                hint="Specify an 'items' schema so LLMs know the element type.",
            )
        )

    props = node.get("properties")
    if isinstance(props, dict):
        required = node.get("required")
        if props and required is None:
            findings.append(
                Finding(
                    code="TP007",
                    severity=Severity.WARNING,
                    tool_name=tool_name,
                    message="Object has properties but omits 'required'.",
                    json_path=path,
                    hint="Explicitly specify 'required' (even if []) for deterministic tool calls.",
                )
            )
        elif isinstance(required, list):
            for req_key in required:
                if req_key not in props:
                    findings.append(
                        Finding(
                            code="TP007",
                            severity=Severity.ERROR,
                            tool_name=tool_name,
                            message=f"'required' references undefined property '{req_key}'.",
                            json_path=f"{path}.required",
                            hint=f"Define '{req_key}' in properties or remove it from required.",
                        )
                    )

        for prop_name, prop_schema in props.items():
            prop_path = f"{path}.properties.{prop_name}"
            if isinstance(prop_schema, dict) and not str(
                prop_schema.get("description") or ""
            ).strip():
                findings.append(
                    Finding(
                        code="TP004",
                        severity=Severity.WARNING,
                        tool_name=tool_name,
                        message=f"Parameter '{prop_name}' is missing a description.",
                        json_path=prop_path,
                        hint="Add a concise description (and units/format examples if relevant).",
                    )
                )
            findings.extend(_walk_schema(tool_name, prop_schema, prop_path, depth + 1))

    if "items" in node and isinstance(node["items"], dict):
        findings.extend(
            _walk_schema(tool_name, node["items"], f"{path}.items", depth + 1)
        )

    for combiner in ("anyOf", "oneOf", "allOf"):
        variants = node.get(combiner)
        if isinstance(variants, list):
            for idx, variant in enumerate(variants):
                findings.extend(
                    _walk_schema(tool_name, variant, f"{path}.{combiner}[{idx}]", depth + 1)
                )

    return findings


def _looks_mutating(tool_name: str) -> bool:
    lowered = tool_name.lower()
    return lowered.startswith(_MUTATING_PREFIXES)


def _has_safety_annotations(annotations: dict[str, Any]) -> bool:
    if not annotations:
        return False
    return "readOnlyHint" in annotations or "destructiveHint" in annotations


def _tokenize_for_similarity(tool: ToolSpec) -> set[str]:
    raw = f"{tool.name.replace('_', ' ').replace('-', ' ')} {tool.description}".lower()
    words = {w for w in _WORD_RE.findall(raw) if len(w) > 2 and w not in _STOPWORDS}
    return words


def _lint_tool_collisions(
    tools: list[ToolSpec], threshold: float
) -> list[Finding]:
    findings: list[Finding] = []
    token_sets = [(t.name, _tokenize_for_similarity(t)) for t in tools]
    for i in range(len(token_sets)):
        name_a, words_a = token_sets[i]
        if len(words_a) < 3:
            continue
        for j in range(i + 1, len(token_sets)):
            name_b, words_b = token_sets[j]
            if name_a == name_b or len(words_b) < 3:
                continue
            union = words_a | words_b
            if not union:
                continue
            jaccard = len(words_a & words_b) / len(union)
            if jaccard >= threshold:
                findings.append(
                    Finding(
                        code="TP010",
                        severity=Severity.WARNING,
                        tool_name=f"{name_a} <-> {name_b}",
                        message=(
                            f"High semantic overlap ({jaccard:.0%}) between "
                            f"'{name_a}' and '{name_b}'."
                        ),
                        json_path="$",
                        hint="Clarify the boundary between these tools in their descriptions.",
                    )
                )
    return findings
