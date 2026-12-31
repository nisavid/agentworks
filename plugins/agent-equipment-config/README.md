# Agent Equipment Config Plugin

This plugin (`agent-equipment-config`, version `0.2.0`) equips coding-agent
harnesses with the Agent Equipment Config routing skill, a self-contained stdio
MCP runtime and launcher, and a `PreToolUse` guard hook for Config local-write
MCP tools.

## Packaging Surfaces

One plugin tree (`plugins/agent-equipment-config/`) serves multiple harnesses:

| Surface | Manifest / Wiring | Verified basis and boundaries |
| --- | --- | --- |
| Portable Agent Plugins v1.0.0 | `plugin.json` (`$schema`: `https://agent-plugins.org/schemas/1.0.0/plugin.schema.json`) + `skills/agent-equipment-config/SKILL.md` | Strict v1.0.0 core metadata with zero custom top-level keys and no unratified `extensions` block (reserved for `#218`). Clients that pin v1.0.0 reject unrecognized `$schema` versions; Agent Plugins v1.1.0 (`mcp.json`/`hooks.json`) adoption is deferred until target clients accept `1.1.0`. |
| Claude Code | `.claude-plugin/marketplace.json` + `plugins/agent-equipment-config/.claude-plugin/plugin.json` (inline `mcpServers` using `${CLAUDE_PLUGIN_ROOT}` and `-I -S`), auto-discovered `skills/` and `hooks/hooks.json` | Grounded in `docs/harness-capabilities/vanilla/claude_code.toml` (`2.1.138`). Omits default `hooks` and `skills` keys in `.claude-plugin/plugin.json` so Claude Code auto-discovers them without duplicate-hook errors. User-home installation requires separate operator confirmation. |
| Codex | `.agents/plugins/marketplace.json` + `plugins/agent-equipment-config/.codex-plugin/plugin.json` + direct `.mcp.json` server map + `hooks/hooks.json` | Grounded in `docs/harness-capabilities/vanilla/codex.toml` (`0.139.0`). `.mcp.json` keeps the locally verified direct server map, `cwd: "."`, `-I -S`, `env_vars: ["AGENTWORKS_ROOT"]`, and prompt approval overrides. Account-backed Codex live review is deferred awaiting regaining ChatGPT access; non-account scratch mechanics and integrity checks remain verified. |
| Antigravity | Portable `plugin.json` + `skills/agent-equipment-config/SKILL.md`; operator-configured stdio MCP or bundled CLI fallback | No dedicated Vanilla Harness Capability Profile exists yet in `docs/harness-capabilities/vanilla/`. Wire MCP via an operator-managed server entry running `python3.14 -I -S <installed-plugin-root>/mcp/agent_equipment_config_launcher.py`, or use the bundled CLI fallback. Does not claim `hooks/hooks.json` execution. |
| Pi | `--skill <installed-plugin-root>/skills/agent-equipment-config` (or `pi install <source> [-l]`), `pi mcp add`, or bundled CLI fallback | No dedicated Vanilla Harness Capability Profile exists yet in `docs/harness-capabilities/vanilla/`; projection is grounded in local `pi 1.10.0` CLI help. Register stdio MCP in a trusted project with `pi mcp add agent-equipment-config -l -- python3.14 -I -S <installed-plugin-root>/mcp/agent_equipment_config_launcher.py`, or use the bundled CLI fallback under `--no-mcp`. Does not claim `hooks/hooks.json` execution. |

Do not copy secrets into plugin files. Live installation into user harness
homes requires separate operator confirmation outside repository changes.

## MCP Runtime and Workspace-Aware Launcher

The launcher (`./mcp/agent_equipment_config_launcher.py`) runs with Python
isolation flags `-I -S` and starts the self-contained runtime snapshot bundled
under `mcp/runtime/tools/` (`__init__.py`, `agent_equipment_config.py`, and
`agent_equipment_config_mcp_server.py`, reporting `serverInfo.version = "0.2.0"`).

- **Any external consumer workspace works without `AGENTWORKS_ROOT`:** when
  neither `AGENTWORKS_ROOT` nor the current working directory's ancestors
  resolve to a marked Agentworks checkout, the launcher keeps the caller's
  current working directory and executes the bundled MCP server directly.
- **Optional Agentworks checkout resolution:** when `AGENTWORKS_ROOT` or an
  ancestor directory matches the Agentworks checkout markers
  (`tools/agent_equipment_config_mcp_server.py`, `inventory/equipment.toml`,
  and `.agents/plugins/marketplace.json`), the launcher changes directory to
  that checkout for relative Config paths.
- **Closed-world code isolation:** checkout or consumer workspace files never
  supply executable Python code. The launcher validates that `mcp/runtime/`,
  `mcp/runtime/tools/`, and every bundled file exist as regular, non-symlink
  files contained under `mcp/` before calling `os.execve` with `-I -S` and a
  minimal environment (`{}` when `AGENTWORKS_ROOT` is unset; `AGENTWORKS_ROOT`
  only when set). Missing or symlinked runtime files fail closed with exit code
  `2`.

When the canonical Config engine or server changes, refresh the snapshot before
publishing the plugin:

```bash
python3.14 tools/build_agent_equipment_config_plugin.py
python3.14 tools/build_agent_equipment_config_plugin.py --check
```

Repository validation requires byte parity with the canonical sources and
rejects extra entries in both runtime directories. Ordinary `__pycache__`
directories are ignored; symlinks and files with that name are rejected. Update
or reinstall the plugin to adopt a new runtime snapshot; switching branches or
editing a checkout does not change an already installed plugin's code.

## Caller-Side Layer, Fragment, and CLI Fallback Conventions

The core Config engine stays 100% explicit-load. Callers and harnesses supply:

- **Committed durable config:** repository-owned policy layer (for example,
  `config/agent-equipment.toml`).
- **Local-only operator config:** machine-local operator file (for example,
  under `$XDG_CONFIG_HOME/agent-equipment/`), never committed as project truth.
- **Session override / plain handoff:** per-session layer or plain handoff used
  when shared Config is absent or narrowed for one session.
- **Declarative schema fragments:** built-in `fragments` (`["issue_tracker_ops"]`)
  and/or explicit `fragment_paths` (`.json` or `.toml` descriptors conforming to
  `agentworks.config.schema-fragment.v1`). Use workspace-relative paths when
  the MCP server inherits the consumer workspace `cwd` (Claude Code, Pi,
  standalone server), and absolute paths when a host launches MCP from a plugin
  cache directory without changing `cwd` (such as Codex `.mcp.json` outside an
  Agentworks checkout).

When MCP is unavailable or disabled, invoke the bundled CLI directly from any
workspace:

```bash
python3.14 -I -S <installed-plugin-root>/mcp/runtime/tools/agent_equipment_config.py \
  config validate \
  --layer <repo-policy.toml> \
  --schema-fragment <fragment.json> \
  --requested-behavior advisory
```

External equipment dependency declarations, compatibility checks, and install
or upgrade authority are tracked separately in Agentworks `#218`.

## Hook Trust

`hooks/hooks.json` registers a `PreToolUse` command hook through
`python3.14 -I -S "${PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT}}/hooks/config_write_guard.py"`.
The isolation flags exclude ambient import paths and site startup code, and the
quoted path is safe for plugin cache paths containing whitespace. The hook
ignores unrelated MCP tools and denies Agent Equipment Config local-write MCP
calls unless `apply_authority = "operator"` is present in the tool input.

Hook trust and MCP approval prompts remain host policy surfaces. Codex and
Claude Code load `hooks/hooks.json` natively; harnesses without a verified
`PreToolUse` hook surface (such as Antigravity and Pi) still enforce
`apply_authority = "operator"` inside the Config runtime itself alongside their
own tool approval controls.

## Validate

Run these checks from an Agentworks checkout:

```bash
python3.14 tools/build_agent_equipment_config_plugin.py --check
python3.14 -m unittest tests.test_agent_equipment_config_codex_plugin
python3.14 tools/validate_agentworks_integrity.py
```

Use the routing skill for Smith, Wielder, and Outfitter workflows; use
`docs/equipment/agent-equipment-config-integration.md` before changing adapter
behavior.
