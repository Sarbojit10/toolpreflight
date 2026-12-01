"""Tests for multi-format tool loading."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from toolpreflight.loaders import load_tools, parse_tool_payload


class LoaderTests(unittest.TestCase):
    def test_parse_mcp_tools_list(self) -> None:
        payload = {
            "result": {
                "tools": [
                    {
                        "name": "ping",
                        "description": "Ping a service endpoint and return latency.",
                        "inputSchema": {"type": "object", "properties": {}},
                    }
                ]
            }
        }
        tools = parse_tool_payload(payload)
        self.assertEqual(len(tools), 1)
        self.assertEqual(tools[0].source_format, "mcp")
        self.assertEqual(tools[0].name, "ping")

    def test_parse_openai_anthropic_gemini_formats(self) -> None:
        openai_tools = parse_tool_payload(
            [
                {
                    "type": "function",
                    "function": {
                        "name": "lookup_user",
                        "description": "Look up a user profile by email address.",
                        "parameters": {"type": "object", "properties": {}},
                    },
                }
            ]
        )
        self.assertEqual(openai_tools[0].source_format, "openai")

        anthropic_tools = parse_tool_payload(
            [
                {
                    "name": "lookup_user",
                    "description": "Look up a user profile by email address.",
                    "input_schema": {"type": "object", "properties": {}},
                }
            ]
        )
        self.assertEqual(anthropic_tools[0].source_format, "anthropic")

        gemini_tools = parse_tool_payload(
            {
                "functionDeclarations": [
                    {
                        "name": "lookup_user",
                        "description": "Look up a user profile by email address.",
                        "parametersJsonSchema": {"type": "object", "properties": {}},
                    }
                ]
            }
        )
        self.assertEqual(gemini_tools[0].source_format, "gemini")

    def test_load_python_module_functions(self) -> None:
        code = '''
from typing import Annotated
from pydantic import Field

def summarize_notes(
    topic: Annotated[str, Field(description="Topic to summarize.", min_length=2)],
    max_items: Annotated[int, Field(description="Max notes.", ge=1)] = 5,
) -> str:
    """Summarize stored project notes for a given topic."""
    return topic
'''
        with tempfile.TemporaryDirectory() as tmpdir:
            py_path = Path(tmpdir) / "my_tools.py"
            py_path.write_text(code, encoding="utf-8")
            tools = load_tools(str(py_path))

        self.assertEqual(len(tools), 1)
        self.assertEqual(tools[0].name, "summarize_notes")
        self.assertEqual(tools[0].input_schema["required"], ["topic"])
        props = tools[0].input_schema["properties"]
        self.assertEqual(props["topic"]["description"], "Topic to summarize.")
        self.assertEqual(props["topic"]["minLength"], 2)
        self.assertEqual(props["max_items"]["default"], 5)
        self.assertEqual(props["max_items"]["minimum"], 1)


if __name__ == "__main__":
    unittest.main()
