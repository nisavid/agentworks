#!/usr/bin/env python3.14
from __future__ import annotations

import json
import os
import sys
from pathlib import Path


REPO_SERVER = Path("tools/agent_equipment_config_mcp_server.py")
BUNDLED_SERVER = Path("runtime/tools/agent_equipment_config_mcp_server.py")
BUNDLED_RUNTIME_FILES = (
    "__init__.py",
    "agent_equipment_config.py",
    "agent_equipment_config_mcp_server.py",
)
REPO_MARKER = Path("inventory/equipment.toml")
MARKETPLACE_MARKER = Path(".agents/plugins/marketplace.json")
SERVER_ENV_VAR_NAMES = ("AGENTWORKS_ROOT",)


def has_agentworks_marketplace(candidate: Path) -> bool:
    try:
        data = json.loads((candidate / MARKETPLACE_MARKER).read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeDecodeError):
        return False
    if not isinstance(data, dict) or data.get("name") != "agentworks":
        return False
    plugins = data.get("plugins")
    if not isinstance(plugins, list):
        return False
    return any(
        isinstance(plugin, dict)
        and plugin.get("name") == "agent-equipment-config"
        and isinstance(plugin.get("source"), dict)
        and plugin["source"].get("source") == "local"
        and plugin["source"].get("path") == "./plugins/agent-equipment-config"
        for plugin in plugins
    )


def candidate_is_agentworks_root(candidate: Path) -> bool:
    return (
        (candidate / REPO_SERVER).is_file()
        and (candidate / REPO_MARKER).is_file()
        and has_agentworks_marketplace(candidate)
    )


def find_agentworks_root(*, env_root: str | None = None, start_dir: Path | None = None) -> Path | None:
    if env_root:
        try:
            env_candidate = Path(env_root).expanduser()
        except (OSError, RuntimeError):
            env_candidate = None
        if env_candidate is not None and candidate_is_agentworks_root(env_candidate):
            return env_candidate.resolve()
    current = (start_dir if start_dir is not None else Path.cwd()).expanduser().resolve()
    if candidate_is_agentworks_root(current):
        return current
    for candidate in current.parents:
        if candidate_is_agentworks_root(candidate):
            return candidate.resolve()
    return None


def bundled_server_path() -> Path | None:
    mcp_dir = Path(__file__).resolve().parent
    runtime_dir = mcp_dir / "runtime"
    tools_dir = runtime_dir / "tools"
    if (
        runtime_dir.is_symlink()
        or not runtime_dir.is_dir()
        or tools_dir.is_symlink()
        or not tools_dir.is_dir()
    ):
        return None
    try:
        runtime_entries = list(runtime_dir.iterdir())
        tools_entries = list(tools_dir.iterdir())
    except OSError:
        return None
    if any(entry.name != "tools" for entry in runtime_entries):
        return None
    if {entry.name for entry in tools_entries} != set(BUNDLED_RUNTIME_FILES):
        return None
    for name in BUNDLED_RUNTIME_FILES:
        entry = tools_dir / name
        if entry.is_symlink() or not entry.is_file():
            return None
        try:
            entry.resolve(strict=True).relative_to(mcp_dir)
        except (OSError, ValueError):
            return None
    return tools_dir / BUNDLED_SERVER.name


def resolve_python_executable() -> str | None:
    if sys.executable:
        try:
            candidate = Path(sys.executable).resolve(strict=True)
        except OSError:
            candidate = None
        if candidate is not None and candidate.is_file():
            return str(candidate)
    try:
        fallback = Path("/proc/self/exe").resolve(strict=True)
    except OSError:
        return None
    if fallback.is_file() and os.access(fallback, os.X_OK):
        return str(fallback)
    return None


def server_environment() -> dict[str, str]:
    return {
        name: value
        for name in SERVER_ENV_VAR_NAMES
        if (value := os.environ.get(name)) is not None
    }


def launch(argv: list[str] | None = None) -> int:
    _argv = argv if argv is not None else sys.argv[1:]
    try:
        initial_cwd = Path.cwd().resolve(strict=True)
    except OSError as error:
        print(
            f"Agent Equipment Config MCP launcher could not resolve current working directory: {error}",
            file=sys.stderr,
        )
        return 2
    root = find_agentworks_root(
        env_root=os.environ.get("AGENTWORKS_ROOT"),
    )
    server = bundled_server_path()
    if server is None:
        print(
            "Agent Equipment Config MCP launcher could not find a complete, "
            f"symlink-free runtime bundle near {BUNDLED_SERVER} in the installed "
            "plugin. Reinstall the plugin.",
            file=sys.stderr,
        )
        return 2

    python_executable = resolve_python_executable()
    if python_executable is None:
        print(
            "Agent Equipment Config MCP launcher could not resolve an executable "
            "Python interpreter path.",
            file=sys.stderr,
        )
        return 2

    plugin_root = Path(__file__).resolve().parent.parent
    if root is not None:
        os.chdir(root)
    try:
        os.execve(
            python_executable,
            [
                python_executable,
                "-I",
                "-S",
                "-B",
                str(server),
                *_argv,
                "--allowed-root",
                str(initial_cwd),
                "--forbid-write-root",
                str(plugin_root),
            ],
            server_environment(),
        )
    except OSError as error:
        print(
            f"Agent Equipment Config MCP launcher could not execute {python_executable}: {error}",
            file=sys.stderr,
        )
        return 127
    return 127


if __name__ == "__main__":
    raise SystemExit(launch())
