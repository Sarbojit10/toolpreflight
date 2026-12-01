"""Cross-provider LLM JSON-Schema compatibility checking and normalization."""

from __future__ import annotations

import copy
from typing import Any

from toolpreflight.models import Finding, ProviderSummary, Severity, ToolSpec

SUPPORTED_PROVIDERS = ("openai_strict", "gemini", "anthropic", "local_gbnf")

_OPENAI_STRICT_UNSUPPORTED_KEYWORDS = {
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "multipleOf",
    "minLength",
    "maxLength",
    "pattern",
    "format",
    "minItems",
    "maxItems",
    "uniqueItems",
    "default",
    "oneOf",
    "not",
    "patternProperties",
    "unevaluatedProperties",
    "dependentRequired",
    "dependentSchemas",
}

_GEMINI_UNSUPPORTED_KEYWORDS = {
    "additionalProperties",
    "patternProperties",
    "const",
    "not",
    "dependentRequired",
    "dependentSchemas",
    "unevaluatedProperties",
}

_LOCAL_GBNF_UNSUPPORTED_KEYWORDS = {
    "patternProperties",
    "dependentRequired",
    "dependentSchemas",
    "unevaluatedProperties",
    "not",
}


def check_compatibility(
    tools: list[ToolSpec], providers: list[str]
) -> tuple[list[Finding], list[ProviderSummary]]:
    """Validate all tools against each requested LLM provider profile."""
    all_findings: list[Finding] = []
    summaries: list[ProviderSummary] = []

    for provider in providers:
        if provider not in SUPPORTED_PROVIDERS:
            raise ValueError(
                f"Unknown provider '{provider}'. Choose from: {', '.join(SUPPORTED_PROVIDERS)}"
            )
        provider_findings: list[Finding] = []
        for tool in tools:
            provider_findings.extend(
                _check_tool_for_provider(tool, provider)
            )
        err_count = sum(
            1 for f in provider_findings if f.severity == Severity.ERROR
        )
        warn_count = sum(
            1 for f in provider_findings if f.severity == Severity.WARNING
        )
        summaries.append(
            ProviderSummary(
                provider=provider,
                compatible=(err_count == 0),
                error_count=err_count,
                warning_count=warn_count,
            )
        )
        all_findings.extend(provider_findings)

    return all_findings, summaries


def _check_tool_for_provider(tool: ToolSpec, provider: str) -> list[Finding]:
    schema = tool.input_schema
    if not isinstance(schema, dict) or not schema:
        return []
    findings: list[Finding] = []
    _walk_provider_node(
        tool_name=tool.name or "<unnamed>",
        node=schema,
        path="$.inputSchema",
        provider=provider,
        findings=findings,
    )
    return findings


def _walk_provider_node(
    *,
    tool_name: str,
    node: Any,
    path: str,
    provider: str,
    findings: list[Finding],
) -> None:
    if not isinstance(node, dict):
        return

    if provider == "openai_strict":
        _check_openai_strict_node(tool_name, node, path, findings)
    elif provider == "gemini":
        _check_gemini_node(tool_name, node, path, findings)
    elif provider == "anthropic":
        _check_anthropic_node(tool_name, node, path, findings)
    elif provider == "local_gbnf":
        _check_local_gbnf_node(tool_name, node, path, findings)

    props = node.get("properties")
    if isinstance(props, dict):
        for prop_name, prop_schema in props.items():
            _walk_provider_node(
                tool_name=tool_name,
                node=prop_schema,
                path=f"{path}.properties.{prop_name}",
                provider=provider,
                findings=findings,
            )

    if isinstance(node.get("items"), dict):
        _walk_provider_node(
            tool_name=tool_name,
            node=node["items"],
            path=f"{path}.items",
            provider=provider,
            findings=findings,
        )

    for key in ("$defs", "definitions"):
        defs = node.get(key)
        if isinstance(defs, dict):
            for def_name, def_schema in defs.items():
                _walk_provider_node(
                    tool_name=tool_name,
                    node=def_schema,
                    path=f"{path}.{key}.{def_name}",
                    provider=provider,
                    findings=findings,
                )

    for combiner in ("anyOf", "oneOf", "allOf"):
        variants = node.get(combiner)
        if isinstance(variants, list):
            for idx, variant in enumerate(variants):
                _walk_provider_node(
                    tool_name=tool_name,
                    node=variant,
                    path=f"{path}.{combiner}[{idx}]",
                    provider=provider,
                    findings=findings,
                )


def _check_openai_strict_node(
    tool_name: str, node: dict[str, Any], path: str, findings: list[Finding]
) -> None:
    if node.get("type") == "object" or "properties" in node:
        if node.get("additionalProperties") is not False:
            findings.append(
                Finding(
                    code="OAI001",
                    severity=Severity.ERROR,
                    tool_name=tool_name,
                    provider="openai_strict",
                    message="OpenAI strict mode requires 'additionalProperties: false' on every object.",
                    json_path=path,
                    hint="Set additionalProperties=false or run `toolpreflight fix --target openai_strict`.",
                )
            )
        props = node.get("properties")
        if isinstance(props, dict) and props:
            req = set(node.get("required") or [])
            missing = [k for k in props if k not in req]
            if missing:
                findings.append(
                    Finding(
                        code="OAI002",
                        severity=Severity.ERROR,
                        tool_name=tool_name,
                        provider="openai_strict",
                        message=(
                            "OpenAI strict mode requires all properties in 'required' "
                            f"(missing: {', '.join(missing)})."
                        ),
                        json_path=f"{path}.required",
                        hint="Include every property in 'required' (use nullable types for optional fields).",
                    )
                )

    for kw in sorted(_OPENAI_STRICT_UNSUPPORTED_KEYWORDS):
        if kw in node:
            sev = Severity.ERROR if kw in ("oneOf", "not", "patternProperties") else Severity.WARNING
            findings.append(
                Finding(
                    code="OAI003",
                    severity=sev,
                    tool_name=tool_name,
                    provider="openai_strict",
                    message=f"Keyword '{kw}' is unsupported or stripped in OpenAI strict schemas.",
                    json_path=f"{path}.{kw}",
                    hint="Move numeric/string constraints into the property description.",
                )
            )


def _check_gemini_node(
    tool_name: str, node: dict[str, Any], path: str, findings: list[Finding]
) -> None:
    if "$ref" in node or "$defs" in node or "definitions" in node:
        findings.append(
            Finding(
                code="GEM001",
                severity=Severity.ERROR,
                tool_name=tool_name,
                provider="gemini",
                message="Gemini schemas commonly reject '$ref' / '$defs' references.",
                json_path=path,
                hint="Inline referenced sub-schemas with `toolpreflight fix --target gemini`.",
            )
        )
    for kw in sorted(_GEMINI_UNSUPPORTED_KEYWORDS):
        if kw in node:
            findings.append(
                Finding(
                    code="GEM002",
                    severity=Severity.ERROR if kw in ("additionalProperties", "const", "not") else Severity.WARNING,
                    tool_name=tool_name,
                    provider="gemini",
                    message=f"Keyword '{kw}' is not supported by Gemini function declarations.",
                    json_path=f"{path}.{kw}",
                    hint=f"Remove '{kw}' (or convert 'const' to single-value 'enum').",
                )
            )


def _check_anthropic_node(
    tool_name: str, node: dict[str, Any], path: str, findings: list[Finding]
) -> None:
    for kw in ("not", "dependentRequired", "dependentSchemas", "unevaluatedProperties"):
        if kw in node:
            findings.append(
                Finding(
                    code="ANT001",
                    severity=Severity.WARNING,
                    tool_name=tool_name,
                    provider="anthropic",
                    message=f"Keyword '{kw}' may be rejected or ignored by Anthropic tool input_schema.",
                    json_path=f"{path}.{kw}",
                    hint="Simplify schema combinators to standard properties/required/anyOf.",
                )
            )


def _check_local_gbnf_node(
    tool_name: str, node: dict[str, Any], path: str, findings: list[Finding]
) -> None:
    for kw in sorted(_LOCAL_GBNF_UNSUPPORTED_KEYWORDS):
        if kw in node:
            findings.append(
                Finding(
                    code="LOC001",
                    severity=Severity.WARNING,
                    tool_name=tool_name,
                    provider="local_gbnf",
                    message=f"Keyword '{kw}' frequently fails in local grammar (GBNF/vLLM) compilers.",
                    json_path=f"{path}.{kw}",
                    hint="Keep local-model tool schemas flat with explicit types and enums.",
                )
            )


def normalize_schema(
    schema: dict[str, Any],
    *,
    target: str = "openai_strict",
    preserve_constraints: bool = True,
) -> dict[str, Any]:
    """Normalize a JSON Schema for a target LLM provider while preserving intent."""
    if target not in SUPPORTED_PROVIDERS:
        raise ValueError(
            f"Unknown target '{target}'. Choose from: {', '.join(SUPPORTED_PROVIDERS)}"
        )

    cloned = copy.deepcopy(schema)
    defs: dict[str, Any] = {}
    for def_key in ("$defs", "definitions"):
        if isinstance(cloned.get(def_key), dict):
            defs.update(cloned.pop(def_key))

    normalized = _normalize_node(
        cloned,
        defs=defs,
        target=target,
        preserve_constraints=preserve_constraints,
        visited_refs=set(),
    )
    return normalized


def _normalize_node(
    node: Any,
    *,
    defs: dict[str, Any],
    target: str,
    preserve_constraints: bool,
    visited_refs: set[str],
) -> Any:
    if not isinstance(node, dict):
        return node

    # Inline $ref if pointing to local $defs/definitions
    ref = node.get("$ref")
    if isinstance(ref, str) and (ref.startswith("#/$defs/") or ref.startswith("#/definitions/")):
        ref_name = ref.split("/")[-1]
        if ref_name in defs and ref_name not in visited_refs:
            merged = copy.deepcopy(defs[ref_name])
            for k, v in node.items():
                if k != "$ref":
                    merged.setdefault(k, v)
            return _normalize_node(
                merged,
                defs=defs,
                target=target,
                preserve_constraints=preserve_constraints,
                visited_refs=visited_refs | {ref_name},
            )

    if target == "gemini" and "const" in node:
        const_val = node.pop("const")
        node["enum"] = [const_val]

    strip_set = (
        _OPENAI_STRICT_UNSUPPORTED_KEYWORDS
        if target == "openai_strict"
        else _GEMINI_UNSUPPORTED_KEYWORDS
        if target == "gemini"
        else _LOCAL_GBNF_UNSUPPORTED_KEYWORDS
        if target == "local_gbnf"
        else {"not", "dependentRequired", "dependentSchemas", "unevaluatedProperties"}
    )

    preserved_notes: list[str] = []
    for kw in list(node.keys()):
        if kw in strip_set:
            val = node.pop(kw)
            if preserve_constraints and kw not in ("additionalProperties", "not"):
                preserved_notes.append(f"{kw}={val}")

    if preserved_notes:
        existing_desc = str(node.get("description") or "").strip()
        note_str = f"[constraints: {', '.join(preserved_notes)}]"
        node["description"] = f"{existing_desc} {note_str}".strip()

    if isinstance(node.get("properties"), dict):
        node["properties"] = {
            k: _normalize_node(
                v,
                defs=defs,
                target=target,
                preserve_constraints=preserve_constraints,
                visited_refs=visited_refs,
            )
            for k, v in node["properties"].items()
        }

    if target == "openai_strict" and (node.get("type") == "object" or "properties" in node):
        node["additionalProperties"] = False
        props = node.get("properties")
        if isinstance(props, dict):
            existing_req = set(node.get("required") or [])
            for prop_name, prop_val in props.items():
                if prop_name not in existing_req and isinstance(prop_val, dict):
                    _make_nullable(prop_val)
            node["required"] = list(props.keys())

    if isinstance(node.get("items"), dict):
        node["items"] = _normalize_node(
            node["items"],
            defs=defs,
            target=target,
            preserve_constraints=preserve_constraints,
            visited_refs=visited_refs,
        )

    for combiner in ("anyOf", "oneOf", "allOf"):
        if isinstance(node.get(combiner), list):
            node[combiner] = [
                _normalize_node(
                    item,
                    defs=defs,
                    target=target,
                    preserve_constraints=preserve_constraints,
                    visited_refs=visited_refs,
                )
                for item in node[combiner]
            ]

    return node


def _make_nullable(prop_schema: dict[str, Any]) -> None:
    """Ensure optional properties accept null when promoted to required in OpenAI strict mode."""
    if "anyOf" in prop_schema:
        variants = prop_schema["anyOf"]
        if isinstance(variants, list) and not any(
            isinstance(v, dict) and v.get("type") == "null" for v in variants
        ):
            variants.append({"type": "null"})
        return
    prop_type = prop_schema.get("type")
    if isinstance(prop_type, str) and prop_type != "null":
        prop_schema["type"] = [prop_type, "null"]
    elif isinstance(prop_type, list) and "null" not in prop_type:
        prop_type.append("null")
