"""Load and normalize tool specifications from JSON manifests or Python files."""

from __future__ import annotations

import importlib.util
import inspect
import json
import sys
from pathlib import Path
from typing import Annotated, Any, get_args, get_origin, get_type_hints

from toolpreflight.models import ToolSpec


def parse_tool_payload(payload: Any) -> list[ToolSpec]:
    """Normalize MCP, OpenAI, Anthropic, or Gemini JSON structures into ToolSpecs."""
    if isinstance(payload, dict):
        if "result" in payload and isinstance(payload["result"], dict):
            payload = payload["result"]
        if "tools" in payload and isinstance(payload["tools"], list):
            return [_parse_single_tool(item) for item in payload["tools"]]
        if "functionDeclarations" in payload and isinstance(
            payload["functionDeclarations"], list
        ):
            return [
                _parse_gemini_declaration(item)
                for item in payload["functionDeclarations"]
            ]
        # Single tool object
        return [_parse_single_tool(payload)]

    if isinstance(payload, list):
        tools: list[ToolSpec] = []
        for item in payload:
            if isinstance(item, dict) and "functionDeclarations" in item:
                for decl in item["functionDeclarations"]:
                    tools.append(_parse_gemini_declaration(decl))
            else:
                tools.append(_parse_single_tool(item))
        return tools

    raise ValueError(f"Unsupported tool manifest root type: {type(payload).__name__}")


def _parse_single_tool(raw: Any) -> ToolSpec:
    if not isinstance(raw, dict):
        raise ValueError(f"Tool entry must be an object, got {type(raw).__name__}")

    # OpenAI tool wrapper: {"type": "function", "function": {...}}
    if raw.get("type") == "function" and isinstance(raw.get("function"), dict):
        fn = raw["function"]
        return ToolSpec(
            name=str(fn.get("name", "")),
            description=str(fn.get("description") or ""),
            input_schema=_ensure_dict(fn.get("parameters")),
            source_format="openai",
        )

    # Anthropic tool object: {"name": ..., "description": ..., "input_schema": {...}}
    if "input_schema" in raw and "inputSchema" not in raw:
        return ToolSpec(
            name=str(raw.get("name", "")),
            description=str(raw.get("description") or ""),
            input_schema=_ensure_dict(raw.get("input_schema")),
            annotations=_ensure_dict(raw.get("annotations")),
            source_format="anthropic",
        )

    # Gemini declaration shape if passed directly
    if "parametersJsonSchema" in raw or (
        "parameters" in raw and "inputSchema" not in raw
    ):
        return _parse_gemini_declaration(raw)

    # Standard MCP tool shape
    return ToolSpec(
        name=str(raw.get("name", "")),
        description=str(raw.get("description") or ""),
        input_schema=_ensure_dict(raw.get("inputSchema")),
        annotations=_ensure_dict(raw.get("annotations")),
        source_format="mcp",
    )


def _parse_gemini_declaration(raw: dict[str, Any]) -> ToolSpec:
    schema = raw.get("parametersJsonSchema")
    if schema is None:
        schema = raw.get("parameters")
    return ToolSpec(
        name=str(raw.get("name", "")),
        description=str(raw.get("description") or ""),
        input_schema=_ensure_dict(schema),
        source_format="gemini",
    )


def _ensure_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _python_type_to_schema(annotation: Any) -> dict[str, Any]:
    """Convert common Python type annotations to JSON Schema without heavy deps."""
    if annotation is inspect.Parameter.empty or annotation is Any:
        return {}
    if annotation is str:
        return {"type": "string"}
    if annotation is int:
        return {"type": "integer"}
    if annotation is float:
        return {"type": "number"}
    if annotation is bool:
        return {"type": "boolean"}
    if annotation is type(None):
        return {"type": "null"}

    # Pydantic BaseModel support if installed
    if hasattr(annotation, "model_json_schema"):
        return annotation.model_json_schema()

    origin = get_origin(annotation)
    args = get_args(annotation)

    # Unwrap typing.Annotated[T, Field(...)] and preserve description/constraints
    if origin is Annotated and args:
        base_schema = _python_type_to_schema(args[0])
        for meta in args[1:]:
            _apply_field_metadata(base_schema, meta)
        return base_schema

    if origin in (list, tuple, set):
        item_schema = _python_type_to_schema(args[0]) if args else {}
        return {"type": "array", "items": item_schema} if item_schema else {"type": "array"}

    if origin is dict:
        return {"type": "object"}

    if str(origin) in ("typing.Literal", "<class 'typing.Literal'>") or getattr(
        origin, "__name__", ""
    ) == "Literal":
        return {"enum": list(args)}

    # Union / Optional (typing.Union or types.UnionType on 3.10+)
    if origin is not None and args:
        return {"anyOf": [_python_type_to_schema(arg) for arg in args]}

    return {}


def _apply_field_metadata(schema: dict[str, Any], meta: Any) -> None:
    """Extract description and numeric/string constraints from Pydantic FieldInfo or metadata."""
    desc = getattr(meta, "description", None)
    if isinstance(desc, str) and desc.strip():
        schema["description"] = desc.strip()

    # Direct attributes (e.g. custom metadata) and Pydantic v2 `.metadata` list
    sources = [meta, *list(getattr(meta, "metadata", []) or [])]
    attr_map = {
        "ge": "minimum",
        "le": "maximum",
        "gt": "exclusiveMinimum",
        "lt": "exclusiveMaximum",
        "min_length": "minLength",
        "max_length": "maxLength",
        "pattern": "pattern",
    }
    for src in sources:
        for attr, json_kw in attr_map.items():
            val = getattr(src, attr, None)
            if val is not None:
                schema[json_kw] = val


def _callable_to_tool_spec(name: str, fn: Any) -> ToolSpec:
    sig = inspect.signature(fn)
    try:
        hints = get_type_hints(fn, include_extras=True)
    except Exception:
        hints = {}

    properties: dict[str, Any] = {}
    required: list[str] = []
    for param_name, param in sig.parameters.items():
        if param_name in ("self", "cls", "ctx", "context"):
            continue
        if param.kind in (
            inspect.Parameter.VAR_POSITIONAL,
            inspect.Parameter.VAR_KEYWORD,
        ):
            continue
        ann = hints.get(param_name, param.annotation)
        prop_schema = _python_type_to_schema(ann)
        if param.default is not inspect.Parameter.empty:
            if param.default is not None:
                prop_schema["default"] = param.default
        else:
            required.append(param_name)
        properties[param_name] = prop_schema

    schema: dict[str, Any] = {
        "type": "object",
        "properties": properties,
    }
    if required:
        schema["required"] = required

    return ToolSpec(
        name=name,
        description=inspect.getdoc(fn) or "",
        input_schema=schema,
        source_format="python",
    )


def load_tools_from_python_file(path: Path) -> list[ToolSpec]:
    """Import a Python module and extract top-level functions or Pydantic models."""
    module_name = f"_toolpreflight_user_{path.stem}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ValueError(f"Could not load Python module from {path}")

    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(module_name, None)

    tools: list[ToolSpec] = []
    for attr_name, obj in inspect.getmembers(module):
        if attr_name.startswith("_"):
            continue
        if getattr(obj, "__module__", None) != module_name:
            continue
        if inspect.isfunction(obj):
            tools.append(_callable_to_tool_spec(attr_name, obj))
        elif inspect.isclass(obj) and hasattr(obj, "model_json_schema"):
            tools.append(
                ToolSpec(
                    name=attr_name,
                    description=inspect.getdoc(obj) or "",
                    input_schema=obj.model_json_schema(),
                    source_format="pydantic",
                )
            )
    return tools


def load_tools(source: str) -> list[ToolSpec]:
    """Load ToolSpecs from '-', a JSON file path, or a Python file path."""
    if source == "-":
        raw = sys.stdin.read()
        return parse_tool_payload(json.loads(raw))

    path = Path(source)
    if not path.exists():
        raise FileNotFoundError(f"Tool source not found: {source}")

    if path.suffix.lower() == ".py":
        return load_tools_from_python_file(path)

    content = path.read_text(encoding="utf-8")
    return parse_tool_payload(json.loads(content))
