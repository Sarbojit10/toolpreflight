"""Integration tests for live stdio MCP probing and CLI commands."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from toolpreflight.cli import main
from toolpreflight.stdio_probe import probe_stdio_server

ROOT = Path(__file__).resolve().parents[1]
DEMO_SERVER = ROOT / "examples" / "demo_mcp_server.py"
SAMPLE_TOOLS = ROOT / "examples" / "sample_mcp_tools.json"


class StdioAndCliTests(unittest.TestCase):
    def test_live_stdio_probe_and_smoke_invalid(self) -> None:
        cmd = f'"{sys.executable}" "{DEMO_SERVER}"'
        tools, meta = probe_stdio_server(cmd, smoke_invalid=True)
        self.assertEqual(len(tools), 1)
        self.assertEqual(tools[0].name, "get_weather")
        self.assertEqual(meta.server_name, "demo-weather-mcp")
        self.assertEqual(len(meta.smoke_checks), 1)
        self.assertTrue(meta.smoke_checks[0]["handled_invalid_cleanly"])

    def test_cli_check_json_and_markdown_exit_codes(self) -> None:
        buf = StringIO()
        with patch("sys.stdout", buf):
            code = main(
                ["check", str(SAMPLE_TOOLS), "--format", "json", "--fail-on", "error"]
            )
        self.assertEqual(code, 1)
        data = json.loads(buf.getvalue())
        self.assertEqual(data["tool_count"], 2)
        self.assertGreater(data["summary"]["errors"], 0)

        md_buf = StringIO()
        with patch("sys.stdout", md_buf):
            code_md = main(
                ["check", str(SAMPLE_TOOLS), "--format", "markdown", "--fail-on", "none"]
            )
        self.assertEqual(code_md, 0)
        self.assertIn("## `toolpreflight` Report", md_buf.getvalue())

    def test_cli_fix_writes_valid_openai_strict_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = Path(tmpdir) / "fixed.json"
            exit_code = main(
                [
                    "fix",
                    str(SAMPLE_TOOLS),
                    "--target",
                    "openai_strict",
                    "-o",
                    str(out_path),
                ]
            )
            self.assertEqual(exit_code, 0)
            fixed_data = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(len(fixed_data["tools"]), 2)
            for t in fixed_data["tools"]:
                self.assertEqual(t["inputSchema"]["additionalProperties"], False)


if __name__ == "__main__":
    unittest.main()
