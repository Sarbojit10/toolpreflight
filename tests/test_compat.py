"""Tests for cross-provider compatibility checks and schema normalization."""

from __future__ import annotations

import unittest

from toolpreflight.compat import check_compatibility, normalize_schema
from toolpreflight.models import ToolSpec


class CompatTests(unittest.TestCase):
    def test_detects_openai_and_gemini_incompatibilities(self) -> None:
        tool = ToolSpec(
            name="create_ticket",
            description="Create an engineering issue ticket with priority.",
            input_schema={
                "type": "object",
                "$defs": {
                    "Meta": {
                        "type": "object",
                        "properties": {"source": {"type": "string"}},
                    }
                },
                "properties": {
                    "title": {"type": "string", "minLength": 3},
                    "priority": {"type": "integer", "minimum": 1, "default": 2},
                    "meta": {"$ref": "#/$defs/Meta"},
                },
                "required": ["title"],
            },
        )
        findings, summaries = check_compatibility([tool], ["openai_strict", "gemini"])
        summary_map = {s.provider: s for s in summaries}
        self.assertFalse(summary_map["openai_strict"].compatible)
        self.assertFalse(summary_map["gemini"].compatible)
        codes = {f.code for f in findings}
        self.assertIn("OAI001", codes)
        self.assertIn("OAI002", codes)
        self.assertIn("OAI003", codes)
        self.assertIn("GEM001", codes)

    def test_normalize_schema_for_openai_strict_and_gemini(self) -> None:
        raw = {
            "type": "object",
            "$defs": {
                "Meta": {
                    "type": "object",
                    "properties": {"source": {"type": "string"}},
                }
            },
            "properties": {
                "count": {"type": "integer", "minimum": 1, "description": "Max rows."},
                "meta": {"$ref": "#/$defs/Meta"},
            },
            "required": ["count"],
        }

        oai_fixed = normalize_schema(raw, target="openai_strict")
        oai_tool = ToolSpec(
            name="query_rows",
            description="Query rows from the warehouse safely.",
            input_schema=oai_fixed,
        )
        _, oai_sum = check_compatibility([oai_tool], ["openai_strict"])
        self.assertTrue(oai_sum[0].compatible)
        self.assertEqual(oai_sum[0].warning_count, 0)
        self.assertIn("minimum=1", oai_fixed["properties"]["count"]["description"])
        self.assertEqual(oai_fixed["properties"]["meta"]["type"], ["object", "null"])

        gem_fixed = normalize_schema(raw, target="gemini")
        gem_tool = ToolSpec(
            name="query_rows",
            description="Query rows from the warehouse safely.",
            input_schema=gem_fixed,
        )
        _, gem_sum = check_compatibility([gem_tool], ["gemini"])
        self.assertTrue(gem_sum[0].compatible)


if __name__ == "__main__":
    unittest.main()
