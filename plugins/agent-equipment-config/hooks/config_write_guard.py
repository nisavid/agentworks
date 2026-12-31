#!/usr/bin/env python3.14
from __future__ import annotations

import json
import re
import sys
from typing import Any


CONFIG_SERVER_NAMES = {
    "agent_equipment_config",
    "plugin_agent_equipment_config_agent_equipment_config",
}
WRITE_TOOLS = {"config_apply", "migrate_config_apply"}


def normalized_tool_name(value: str) -> str:
    normalized = re.sub(r"[^0-9A-Za-z]+", "_", value).strip("_").lower()
    return re.sub(r"_+", "_", normalized)


def matched_config_local_write_tool(tool_name: str) -> str | None:
    parts = tool_name.split("__", 2)
    if len(parts) != 3 or parts[0] != "mcp":
        return None
    server, tool = parts[1], parts[2]
    if normalized_tool_name(server) not in CONFIG_SERVER_NAMES:
        return None
    normalized_tool = normalized_tool_name(tool)
    if normalized_tool not in WRITE_TOOLS:
        return None
    return normalized_tool


def tool_input(payload: dict[str, Any]) -> dict[str, Any]:
    value = payload.get("tool_input")
    if not isinstance(value, dict):
        value = payload.get("arguments")
    if not isinstance(value, dict):
        value = {}
    nested_arguments = value.get("arguments")
    if isinstance(nested_arguments, dict):
        return nested_arguments
    return value


def safe_summary_text(value: str, limit: int = 200) -> str:
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", " ", value).strip()
    if len(cleaned) > limit:
        return cleaned[: limit - 3] + "..."
    return cleaned


def hook_decision(permission_decision: str, reason: str) -> dict[str, Any]:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": permission_decision,
            "permissionDecisionReason": reason,
        }
    }


def deny_decision(
    reason: str = 'Agent Equipment Config local-write MCP tools require caller intent marker apply_authority = "operator".',
) -> dict[str, Any]:
    return hook_decision("deny", reason)


def ask_decision(write_tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if write_tool == "config_apply":
        plan = arguments.get("plan")
        raw_plan_kind = plan.get("plan_kind") if isinstance(plan, dict) else None
        raw_source_target = plan.get("source_target") if isinstance(plan, dict) else None
        cleaned_kind = safe_summary_text(raw_plan_kind, 64) if isinstance(raw_plan_kind, str) else ""
        cleaned_target = safe_summary_text(raw_source_target) if isinstance(raw_source_target, str) else ""
        operation = cleaned_kind or "local write"
        target = cleaned_target or "unspecified target"
        reason = f"Operator confirmation required for config.apply ({operation}) targeting {target}."
    else:
        layer_paths = arguments.get("layer_paths")
        targets: list[str] = []
        extra_count = 0
        if isinstance(layer_paths, list):
            for entry in layer_paths:
                if isinstance(entry, str):
                    cleaned_entry = safe_summary_text(entry, 120)
                    if cleaned_entry:
                        if len(targets) < 5:
                            targets.append(cleaned_entry)
                        else:
                            extra_count += 1
        if targets:
            target_summary = ", ".join(targets)
            if extra_count:
                target_summary = f"{target_summary} (+{extra_count} more)"
        else:
            target_summary = "unspecified layer_paths"
        reason = f"Operator confirmation required for migrate.config_apply (migration apply) targeting {target_summary}."
    return hook_decision("ask", reason)


def evaluate(payload: dict[str, Any]) -> dict[str, Any] | None:
    hook_event = payload.get("hook_event_name")
    if hook_event is not None:
        if not isinstance(hook_event, str):
            return deny_decision("Agent Equipment Config guard hook received invalid hook_event_name.")
        if hook_event != "PreToolUse":
            return None
    tool_name = payload.get("tool_name")
    if not isinstance(tool_name, str) or not tool_name.strip():
        return deny_decision("Agent Equipment Config guard hook received missing or invalid tool_name.")
    write_tool = matched_config_local_write_tool(tool_name)
    if write_tool is None:
        return None
    arguments = tool_input(payload)
    if arguments.get("apply_authority") == "operator":
        return ask_decision(write_tool, arguments)
    return deny_decision()


def emit_decision(decision: dict[str, Any]) -> None:
    print(json.dumps(decision, separators=(",", ":"), sort_keys=True))


def main() -> int:
    try:
        raw = sys.stdin.buffer.read()
        text = raw.decode("utf-8")
        payload = json.loads(text)
    except UnicodeDecodeError:
        emit_decision(deny_decision("Agent Equipment Config guard hook received invalid UTF-8 input."))
        return 0
    except json.JSONDecodeError:
        emit_decision(deny_decision("Agent Equipment Config guard hook received malformed JSON input."))
        return 0
    except Exception:
        emit_decision(deny_decision("Agent Equipment Config guard hook failed closed while reading input."))
        return 0
    try:
        if not isinstance(payload, dict):
            emit_decision(deny_decision("Agent Equipment Config guard hook received non-object JSON input."))
            return 0
        decision = evaluate(payload)
        if decision is not None:
            emit_decision(decision)
    except Exception:
        emit_decision(deny_decision("Agent Equipment Config guard hook failed closed while evaluating tool call."))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
