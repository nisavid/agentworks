#!/usr/bin/env python3.14
from __future__ import annotations

import json
import re
import signal
import sys
import unicodedata
from typing import Any


CONFIG_SERVER_NAMES = {
    "agent_equipment_config",
    "plugin_agent_equipment_config_agent_equipment_config",
}
WRITE_TOOLS = {"config_apply", "migrate_config_apply"}
SUPPORTED_HOSTS = frozenset({"claude-code", "codex"})
GUARD_TIMEOUT_SECONDS = 4
MAX_PLAN_KIND_LENGTH = 64
MAX_TARGET_LENGTH = 200
MAX_MIGRATION_LAYER_PATHS = 8
MAX_DECISION_OUTPUT_BYTES = 8192
DISALLOWED_UNICODE_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Co", "Cn"})
CONFLICTING_TOP_LEVEL_KEYS = frozenset({"plan", "layer_paths", "apply_authority"})


class GuardTimeoutError(BaseException):
    pass


def handle_alarm(signum: int, frame: Any) -> None:
    raise GuardTimeoutError("Agent Equipment Config guard hook timed out while evaluating tool call.")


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


def tool_input(payload: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    value = payload.get("tool_input")
    if not isinstance(value, dict):
        value = payload.get("arguments")
    if not isinstance(value, dict):
        return {}, None
    nested_arguments = value.get("arguments")
    if isinstance(nested_arguments, dict):
        if any(key in value for key in CONFLICTING_TOP_LEVEL_KEYS):
            return None, (
                "Agent Equipment Config guard hook denied call combining nested arguments "
                "with top-level plan, layer_paths, or apply_authority."
            )
        return nested_arguments, None
    return value, None


def has_disallowed_characters(value: str) -> bool:
    for ch in value:
        if not ch.isprintable() or unicodedata.category(ch) in DISALLOWED_UNICODE_CATEGORIES:
            return True
    return False


def parse_host_arg(argv: list[str]) -> str | None:
    if len(argv) == 2 and argv[0] == "--host" and argv[1] in SUPPORTED_HOSTS:
        return argv[1]
    return None


def validate_summary_text(value: str, *, limit: int) -> tuple[str | None, str | None]:
    if len(value) > limit:
        return None, f"exceeds maximum length of {limit} characters"
    if has_disallowed_characters(value):
        return None, "contains disallowed control, format, or non-printable characters"
    if value != value.strip():
        return None, "contains leading or trailing whitespace"
    return value, None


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


def host_deny_decision(host: str | None) -> dict[str, Any]:
    if host == "codex":
        return deny_decision(
            "Agent Equipment Config MCP local writes are denied on Codex because interactive "
            "PreToolUse confirmation prompts are not enforced there; run local writes through "
            "the direct bundled CLI instead."
        )
    return deny_decision(
        "Agent Equipment Config MCP local writes are denied for an unidentified host because "
        "interactive PreToolUse confirmation prompts cannot be verified; run local writes "
        "through the direct bundled CLI instead."
    )


def ask_decision(write_tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if write_tool == "config_apply":
        plan = arguments.get("plan")
        if plan is not None and not isinstance(plan, dict):
            return deny_decision("Agent Equipment Config guard hook received invalid plan object.")
        raw_plan_kind = plan.get("plan_kind") if isinstance(plan, dict) else None
        raw_source_target = plan.get("source_target") if isinstance(plan, dict) else None
        if raw_plan_kind is None:
            cleaned_kind = ""
        elif not isinstance(raw_plan_kind, str):
            return deny_decision("Agent Equipment Config guard hook received invalid plan_kind.")
        else:
            cleaned_kind, error = validate_summary_text(raw_plan_kind, limit=MAX_PLAN_KIND_LENGTH)
            if error is not None or cleaned_kind is None:
                return deny_decision(f"Agent Equipment Config guard hook denied plan_kind: {error}.")
        if raw_source_target is None:
            cleaned_target = ""
        elif not isinstance(raw_source_target, str):
            return deny_decision("Agent Equipment Config guard hook received invalid source_target.")
        else:
            cleaned_target, error = validate_summary_text(raw_source_target, limit=MAX_TARGET_LENGTH)
            if error is not None or cleaned_target is None:
                return deny_decision(f"Agent Equipment Config guard hook denied source_target: {error}.")
        layer_paths = arguments.get("layer_paths")
        if layer_paths is None:
            policy_note = "no layer_paths supplied; locks in other layers not checked"
        elif not isinstance(layer_paths, list):
            return deny_decision("Agent Equipment Config guard hook received invalid layer_paths.")
        else:
            for entry in layer_paths:
                if not isinstance(entry, str) or not entry:
                    return deny_decision(
                        "Agent Equipment Config guard hook denied empty or non-string layer_paths entry."
                    )
                if has_disallowed_characters(entry):
                    return deny_decision(
                        "Agent Equipment Config guard hook denied layer_paths entry with disallowed characters."
                    )
                if entry != entry.strip():
                    return deny_decision(
                        "Agent Equipment Config guard hook denied layer_paths entry: contains leading or trailing whitespace."
                    )
            if layer_paths:
                policy_note = f"supplied_layer_paths={len(layer_paths)}; omitted policy layers remain unchecked"
            else:
                policy_note = "no layer_paths supplied; locks in other layers not checked"
        operation = cleaned_kind or "local write"
        target = cleaned_target or "unspecified target"
        reason = (
            f"Operator confirmation required for config.apply ({operation}) "
            f"targeting {target} ({policy_note})."
        )
    else:
        layer_paths = arguments.get("layer_paths")
        supplied_paths: list[str] = []
        if layer_paths is not None:
            if not isinstance(layer_paths, list):
                return deny_decision("Agent Equipment Config guard hook received invalid layer_paths.")
            if len(layer_paths) > MAX_MIGRATION_LAYER_PATHS:
                return deny_decision(
                    f"Agent Equipment Config guard hook denied migrate.config_apply with {len(layer_paths)} layer_paths: "
                    f"exceeds the {MAX_MIGRATION_LAYER_PATHS}-layer MCP guard limit. "
                    "Run migrate config apply through the direct bundled CLI with the full layer set instead."
                )
            for entry in layer_paths:
                if not isinstance(entry, str):
                    return deny_decision(
                        "Agent Equipment Config guard hook received non-string migrate.config_apply layer_paths entry."
                    )
                cleaned_entry, error = validate_summary_text(entry, limit=MAX_TARGET_LENGTH)
                if error is not None or cleaned_entry is None:
                    return deny_decision(
                        f"Agent Equipment Config guard hook denied migrate.config_apply layer_paths entry: {error}."
                    )
                if not cleaned_entry:
                    return deny_decision(
                        "Agent Equipment Config guard hook denied empty migrate.config_apply layer_paths entry."
                    )
                supplied_paths.append(cleaned_entry)
        if supplied_paths:
            numbered = "; ".join(f"{index}. {item}" for index, item in enumerate(supplied_paths, start=1))
            reason = (
                f"Operator confirmation required for migrate.config_apply "
                f"(supplied_layer_paths={len(supplied_paths)}; any eligible stale file among them may be rewritten; "
                f"omitted policy layers remain unchecked): {numbered}."
            )
        else:
            reason = (
                "Operator confirmation required for migrate.config_apply "
                "(no layer_paths supplied; locks in other layers not checked; "
                "any eligible stale file among supplied layer_paths may be rewritten)."
            )
    decision = hook_decision("ask", reason)
    if len(json.dumps(decision, ensure_ascii=True, separators=(",", ":"), sort_keys=True)) >= MAX_DECISION_OUTPUT_BYTES:
        return deny_decision(
            "Agent Equipment Config guard hook denied call: confirmation prompt exceeds maximum safe output size. "
            "Run this operation through the direct bundled CLI instead."
        )
    return decision


def evaluate(payload: dict[str, Any], *, host: str | None = None) -> dict[str, Any] | None:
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
    if host != "claude-code":
        return host_deny_decision(host)
    arguments, input_error = tool_input(payload)
    if input_error is not None or arguments is None:
        return deny_decision(input_error or "Agent Equipment Config guard hook received invalid tool input.")
    if arguments.get("apply_authority") == "operator":
        return ask_decision(write_tool, arguments)
    return deny_decision()


def emit_decision(decision: dict[str, Any]) -> None:
    print(json.dumps(decision, ensure_ascii=True, separators=(",", ":"), sort_keys=True), flush=True)


def emit_fail_closed(reason: str) -> None:
    try:
        emit_decision(deny_decision(reason))
    except BaseException:
        pass
    try:
        print(reason, file=sys.stderr, flush=True)
    except BaseException:
        pass


def read_and_evaluate() -> int:
    host = parse_host_arg(sys.argv[1:])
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
        decision = evaluate(payload, host=host)
        if decision is not None:
            emit_decision(decision)
    except Exception:
        emit_decision(deny_decision("Agent Equipment Config guard hook failed closed while evaluating tool call."))
    return 0


def main() -> int:
    previous_handler = None
    alarm_armed = False
    if hasattr(signal, "SIGALRM") and hasattr(signal, "alarm"):
        previous_handler = signal.signal(signal.SIGALRM, handle_alarm)
        signal.alarm(GUARD_TIMEOUT_SECONDS)
        alarm_armed = True
    try:
        return read_and_evaluate()
    except GuardTimeoutError:
        emit_fail_closed("Agent Equipment Config guard hook timed out; failing closed.")
        return 2
    finally:
        if alarm_armed:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, previous_handler)


def run_entrypoint() -> int:
    try:
        return main()
    except SystemExit as exc:
        if exc.code == 0:
            return 0
        if exc.code != 2:
            emit_fail_closed("Agent Equipment Config guard hook failed closed on unexpected exit.")
        return 2
    except BaseException:
        emit_fail_closed("Agent Equipment Config guard hook failed closed on unexpected termination.")
        return 2


if __name__ == "__main__":
    try:
        exit_code = run_entrypoint()
    except BaseException:
        emit_fail_closed("Agent Equipment Config guard hook failed closed on unexpected termination.")
        exit_code = 2
    raise SystemExit(exit_code)
