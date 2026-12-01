"""Zero-dependency JSON-RPC 2.0 stdio client for probing live MCP servers."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import time
from typing import Any

from toolpreflight.loaders import parse_tool_payload
from toolpreflight.models import ProbeMetadata, ToolSpec


class McpProbeError(RuntimeError):
    """Raised when a live stdio MCP probe fails handshake or protocol checks."""


def probe_stdio_server(
    command: str,
    *,
    timeout_sec: float = 10.0,
    smoke_invalid: bool = False,
) -> tuple[list[ToolSpec], ProbeMetadata]:
    """Spawn a stdio MCP server, run handshake + tools/list, and optionally smoke-test."""
    raw_args = shlex.split(command, posix=(os.name != "nt"))
    args = [
        a[1:-1] if len(a) >= 2 and a[0] == a[-1] and a[0] in ('"', "'") else a
        for a in raw_args
    ]
    if not args:
        raise McpProbeError("Empty stdio command.")

    proc = subprocess.Popen(
        args,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=0,
    )

    try:
        t0 = time.perf_counter()
        _send_jsonrpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "toolpreflight", "version": "0.1.0"},
                },
            },
        )
        init_resp = _read_jsonrpc_response(proc, expected_id=1, timeout_sec=timeout_sec)
        handshake_ms = round((time.perf_counter() - t0) * 1000, 2)

        if "error" in init_resp:
            raise McpProbeError(f"MCP initialize failed: {init_resp['error']}")

        init_result = init_resp.get("result") or {}
        server_info = init_result.get("serverInfo") or {}
        protocol_version = str(init_result.get("protocolVersion") or "unknown")

        _send_jsonrpc(
            proc,
            {
                "jsonrpc": "2.0",
                "method": "notifications/initialized",
            },
        )

        t1 = time.perf_counter()
        _send_jsonrpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/list",
                "params": {},
            },
        )
        list_resp = _read_jsonrpc_response(proc, expected_id=2, timeout_sec=timeout_sec)
        tools_list_ms = round((time.perf_counter() - t1) * 1000, 2)

        if "error" in list_resp:
            raise McpProbeError(f"MCP tools/list failed: {list_resp['error']}")

        tools = parse_tool_payload(list_resp)
        smoke_checks: list[dict[str, Any]] = []

        if smoke_invalid:
            next_id = 3
            for tool in tools:
                if tool.annotations.get("readOnlyHint") is not True:
                    continue
                req_id = next_id
                next_id += 1
                _send_jsonrpc(
                    proc,
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "method": "tools/call",
                        "params": {
                            "name": tool.name,
                            "arguments": {"__toolpreflight_invalid_probe__": 12345},
                        },
                    },
                )
                call_resp = _read_jsonrpc_response(
                    proc, expected_id=req_id, timeout_sec=timeout_sec
                )
                handled_cleanly = bool(
                    "error" in call_resp
                    or (call_resp.get("result") or {}).get("isError") is True
                )
                smoke_checks.append(
                    {
                        "tool": tool.name,
                        "handled_invalid_cleanly": handled_cleanly,
                        "response_kind": "jsonrpc_error"
                        if "error" in call_resp
                        else "tool_result",
                    }
                )

        meta = ProbeMetadata(
            command=command,
            protocol_version=protocol_version,
            server_name=str(server_info.get("name") or ""),
            server_version=str(server_info.get("version") or ""),
            handshake_ms=handshake_ms,
            tools_list_ms=tools_list_ms,
            smoke_checks=smoke_checks,
        )
        return tools, meta
    finally:
        _terminate_process(proc)


def _send_jsonrpc(proc: subprocess.Popen[bytes], payload: dict[str, Any]) -> None:
    if proc.stdin is None:
        raise McpProbeError("Subprocess stdin is unavailable.")
    line = (json.dumps(payload) + "\n").encode("utf-8")
    proc.stdin.write(line)
    proc.stdin.flush()


def _read_jsonrpc_response(
    proc: subprocess.Popen[bytes], *, expected_id: int, timeout_sec: float
) -> dict[str, Any]:
    if proc.stdout is None:
        raise McpProbeError("Subprocess stdout is unavailable.")

    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        raw_line = proc.stdout.readline()
        if not raw_line:
            stderr_msg = ""
            if proc.stderr is not None:
                stderr_msg = proc.stderr.read().decode("utf-8", errors="replace").strip()
            raise McpProbeError(
                f"MCP server exited before responding to id={expected_id}. "
                f"stderr: {stderr_msg or '<empty>'}"
            )

        line = raw_line.decode("utf-8", errors="replace").strip()
        if not line:
            continue

        # Support Content-Length framing if server emits LSP-style headers
        if line.lower().startswith("content-length:"):
            length = int(line.split(":", 1)[1].strip())
            while True:
                hdr = proc.stdout.readline().decode("utf-8", errors="replace").strip()
                if hdr == "":
                    break
            body = proc.stdout.read(length).decode("utf-8", errors="replace")
            msg = json.loads(body)
        else:
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue

        if isinstance(msg, dict) and msg.get("id") == expected_id:
            return msg

    raise McpProbeError(f"Timed out after {timeout_sec}s waiting for JSON-RPC id={expected_id}.")


def _terminate_process(proc: subprocess.Popen[bytes]) -> None:
    try:
        if proc.stdin:
            proc.stdin.close()
    except OSError:
        pass
    try:
        proc.wait(timeout=1.5)
    except subprocess.TimeoutExpired:
        proc.terminate()
        try:
            proc.wait(timeout=1.5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=1.5)
    finally:
        for stream in (proc.stdout, proc.stderr):
            try:
                if stream:
                    stream.close()
            except OSError:
                pass
