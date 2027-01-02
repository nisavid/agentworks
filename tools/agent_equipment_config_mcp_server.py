#!/usr/bin/env python3
"""Stdio MCP server wrapper for Agent Equipment Config."""

from __future__ import annotations

import argparse
import json
import sys
from json import JSONDecodeError
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import agent_equipment_config


SERVER_NAME = "agent-equipment-config"
SERVER_VERSION = "0.2.0"
SUPPORTED_PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18")


def jsonrpc_result(request_id: object, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def jsonrpc_error(request_id: object, code: int, message: str, data: object | None = None) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": request_id, "error": error}


def initialize_result(protocol_version: str) -> dict[str, Any]:
    return {
        "protocolVersion": protocol_version,
        "capabilities": {"tools": {"listChanged": False}},
        "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
    }


def handle_request(
    message: dict[str, Any],
    *,
    allowed_root: Path | None = None,
    forbidden_write_roots: Iterable[Path] = (),
    expected_root_identity: tuple[int, int] | None = None,
    root_pin_error: str | None = None,
) -> dict[str, Any] | None:
    forbidden_roots = tuple(forbidden_write_roots)
    is_notification = "id" not in message
    request_id = message.get("id")
    method = message.get("method")
    params = message.get("params", {})

    if is_notification:
        return None
    if not isinstance(method, str):
        return jsonrpc_error(request_id, -32600, "JSON-RPC method must be a string")
    if method == "initialize":
        if not isinstance(params, dict):
            return jsonrpc_error(request_id, -32602, "initialize params must be an object")
        protocol_version = params.get("protocolVersion")
        if protocol_version not in SUPPORTED_PROTOCOL_VERSIONS:
            return jsonrpc_error(
                request_id,
                -32602,
                "unsupported MCP protocol version",
                {
                    "requestedProtocolVersion": protocol_version,
                    "supportedProtocolVersions": list(SUPPORTED_PROTOCOL_VERSIONS),
                },
            )
        return jsonrpc_result(request_id, initialize_result(str(protocol_version)))
    if method == "tools/list":
        try:
            return jsonrpc_result(request_id, {"tools": agent_equipment_config.mcp_tool_definitions()})
        except Exception:
            return jsonrpc_error(request_id, -32603, "internal error while listing Config tools")
    if method == "tools/call":
        if not isinstance(params, dict):
            return jsonrpc_error(request_id, -32602, "tools/call params must be an object")
        name = params.get("name")
        if not isinstance(name, str):
            return jsonrpc_error(request_id, -32602, "tools/call params.name must be a string")
        arguments = params.get("arguments", {})
        try:
            call_kwargs: dict[str, Any] = {}
            if allowed_root is not None:
                call_kwargs["allowed_root"] = allowed_root
            if forbidden_roots:
                call_kwargs["forbidden_write_roots"] = forbidden_roots
            if expected_root_identity is not None:
                call_kwargs["expected_root_identity"] = expected_root_identity
            if root_pin_error is not None:
                call_kwargs["root_pin_error"] = root_pin_error
            return jsonrpc_result(request_id, agent_equipment_config.call_mcp_tool(name, arguments, **call_kwargs))
        except Exception:
            return jsonrpc_result(
                request_id,
                {
                    "content": [{"type": "text", "text": "internal error while calling Config tool"}],
                    "isError": True,
                    "structuredContent": {"tool": name, "error": "internal error while calling Config tool"},
                },
            )

    return jsonrpc_error(request_id, -32601, f"unknown method {method!r}")


def response_for_line(
    line: str,
    *,
    allowed_root: Path | None = None,
    forbidden_write_roots: Iterable[Path] = (),
    expected_root_identity: tuple[int, int] | None = None,
    root_pin_error: str | None = None,
) -> dict[str, Any] | None:
    if not line.strip():
        return None
    try:
        message = json.loads(line)
    except JSONDecodeError as exc:
        return jsonrpc_error(None, -32700, f"parse error: {exc.msg}")
    if not isinstance(message, dict):
        return jsonrpc_error(None, -32600, "JSON-RPC message must be an object")
    return handle_request(
        message,
        allowed_root=allowed_root,
        forbidden_write_roots=forbidden_write_roots,
        expected_root_identity=expected_root_identity,
        root_pin_error=root_pin_error,
    )


def serve_stdio(
    stdin: Any = sys.stdin,
    stdout: Any = sys.stdout,
    *,
    allowed_root: Path | None = None,
    forbidden_write_roots: Iterable[Path] = (),
) -> int:
    forbidden_roots = tuple(forbidden_write_roots)
    expected_root_identity: tuple[int, int] | None = None
    root_pin_error: str | None = None
    try:
        expected_root_identity = agent_equipment_config.capture_allowed_write_root_identity(allowed_root)
    except agent_equipment_config.ConfigError as exc:
        root_pin_error = str(exc)
    for line in stdin:
        response = response_for_line(
            line,
            allowed_root=allowed_root,
            forbidden_write_roots=forbidden_roots,
            expected_root_identity=expected_root_identity,
            root_pin_error=root_pin_error,
        )
        if response is not None:
            # stdout is the MCP protocol channel; Config redacts tool results before this wrapper serializes them.
            stdout.write(json.dumps(response, separators=(",", ":")) + "\n")  # lgtm[py/clear-text-logging-sensitive-data]
            stdout.flush()
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Stdio MCP server wrapper for Agent Equipment Config.")
    parser.add_argument(
        "--allowed-root",
        help="Operator-anchored root directory containing eligible .toml write targets (defaults to cwd).",
    )
    parser.add_argument(
        "--forbid-write-root",
        action="append",
        default=[],
        help="Directory subtree where local Config writes are always refused (repeatable).",
    )
    parser.add_argument(
        "--stdio",
        action="store_true",
        help="Run stdio JSON-RPC server (default).",
    )
    args = parser.parse_args(argv)
    if args.allowed_root is not None and not args.allowed_root.strip():
        parser.error("--allowed-root must be a non-empty directory path")
    for item in args.forbid_write_root:
        if not item.strip():
            parser.error("--forbid-write-root must be a non-empty directory path")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    allowed_root = Path(args.allowed_root) if args.allowed_root is not None else None
    forbidden_write_roots = tuple(Path(item) for item in args.forbid_write_root)
    return serve_stdio(allowed_root=allowed_root, forbidden_write_roots=forbidden_write_roots)


if __name__ == "__main__":
    raise SystemExit(main())
