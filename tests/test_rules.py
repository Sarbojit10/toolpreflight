"""Tests for TPxxx lint rules."""

from __future__ import annotations

import unittest

from toolpreflight.models import Severity, ToolSpec
from toolpreflight.rules import lint_tools


class RulesTests(unittest.TestCase):
    def test_clean_tool_has_no_findings(self) -> None:
        tool = ToolSpec(
            name="get_customer",
            description="Fetch customer metadata by unique customer identifier.",
            annotations={"readOnlyHint": True, "destructiveHint": False},
            input_schema={
                "type": "object",
                "properties": {
                    "customer_id": {
                        "type": "string",
                        "description": "Unique customer UUID.",
                    }
                },
                "required": ["customer_id"],
                "additionalProperties": False,
            },
        )
        self.assertEqual(lint_tools([tool]), [])

    def test_catches_missing_desc_unbounded_array_and_annotations(self) -> None:
        bad = ToolSpec(
            name="delete_records",
            description="",
            input_schema={
                "type": "object",
                "properties": {
                    "ids": {"type": "array"},
                },
                "required": ["missing_field"],
            },
        )
        codes = {f.code for f in lint_tools([bad])}
        self.assertIn("TP001", codes)
        self.assertIn("TP004", codes)
        self.assertIn("TP005", codes)
        self.assertIn("TP007", codes)
        self.assertIn("TP008", codes)

    def test_catches_duplicate_and_colliding_tools(self) -> None:
        t1 = ToolSpec(
            name="search_docs",
            description="Search internal markdown documentation files by keyword query.",
            input_schema={"type": "object", "properties": {}, "required": []},
        )
        t2 = ToolSpec(
            name="find_docs",
            description="Search internal markdown documentation files using keyword query.",
            input_schema={"type": "object", "properties": {}, "required": []},
        )
        t3 = ToolSpec(
            name="search_docs",
            description="Duplicate tool entry for documentation lookup.",
            input_schema={"type": "object", "properties": {}, "required": []},
        )
        findings = lint_tools([t1, t2, t3])
        codes = [f.code for f in findings]
        self.assertIn("TP010", codes)
        self.assertIn("TP011", codes)
        self.assertTrue(
            any(f.code == "TP011" and f.severity == Severity.ERROR for f in findings)
        )


if __name__ == "__main__":
    unittest.main()
