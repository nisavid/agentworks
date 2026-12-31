---
name: agent-equipment-config
description: Use when Smith, Wielder, or Outfitter work involves Agent Equipment Config policy layers, external declarative schema fragments, effective-config explanation, migration preview, or reviewed local Config writes across harnesses.
---

# Agent Equipment Config

Use this skill when work involves Agent Equipment Config policy layers,
declarative external schema fragments, effective-config explanation, config
diff, onboarding, migration preview, or reviewed local Config writes.

## Route

When working inside an Agentworks checkout, consult these reference documents:

1. Read `docs/equipment/agent-equipment-config.md` for runtime behavior,
   boundaries, external schema fragments, and CLI commands.
2. Read `docs/equipment/agent-equipment-config-integration.md` before wiring
   Config into a harness, plugin, hook, skill, script, or MCP workflow.
3. Read `specs/agent-equipment-config/mcp-tools.md` before using or changing
   MCP tool contracts.
4. Prefer the `agent-equipment-config` MCP server when your harness exposes it
   (Claude Code, Codex, Antigravity, Pi, or another MCP-capable client). When
   MCP is unavailable, fall back to the fluent CLI:
   - From an installed plugin in any workspace:
     `python3.14 -I -S <plugin-root>/mcp/runtime/tools/agent_equipment_config.py <operation> ...`
   - From an Agentworks checkout:
     `python3.14 tools/agent_equipment_config.py <operation> ...`

## Explicit-Load & Path Conventions

Agent Equipment Config never discovers files or imports external code. Always
pass layer paths, plain-handoff paths, and declarative `fragment_paths` (or
CLI `--schema-fragment <path>`) explicitly:

- **Committed durable config:** repository-owned policy layer (for example,
  `config/agent-equipment.toml`).
- **Local-only operator config:** caller-discovered operator layer (for
  example, under `$XDG_CONFIG_HOME/agent-equipment/`), never committed as
  project policy.
- **Session override / plain handoff:** per-session layer or plain handoff used
  when shared Config is absent or narrowed for one session.
- **Workspace-relative vs. absolute paths:** workspace-relative `layer_paths`
  and `fragment_paths` resolve when the MCP server inherits the consumer
  workspace working directory (such as Claude Code, Pi, Antigravity, or
  standalone CLI/MCP), provided `AGENTWORKS_ROOT` is not exported to a marked
  Agentworks checkout in the parent environment (if `AGENTWORKS_ROOT` points to
  a marked Agentworks checkout, the launcher changes directory to that checkout;
  unset `AGENTWORKS_ROOT` or pass absolute paths in external workspaces). Also
  pass absolute paths when a host launches MCP from a plugin cache directory
  without changing working directory (such as Codex `.codex-plugin/mcp.json`
  outside an Agentworks checkout).

External equipment dependency declarations, compatibility checks, and install or
upgrade authority are tracked separately in Agentworks `#218`; when shared
Config is absent, fall back cleanly to the consuming equipment's plain handoff.

## Local Writes

Prefer read-only inspect, validate, explain, diff, and migration-preview
operations while shaping the work.

Use `config.apply` or `migrate.config_apply` only when a reviewed plan is ready
and the call includes `apply_authority = "operator"`. Harnesses that load
`hooks/hooks.json` (Codex and Claude Code, including Claude Code's
plugin-scoped MCP tool names) deny those local-write MCP calls in `PreToolUse`
when that authority is missing; the runtime itself enforces
`apply_authority = "operator"` across every harness.

## Boundaries

Agent Equipment Config records secret references but does not resolve secret
values. Harnesses, plugins, hooks, scripts, and operators own discovery,
provider lookup, network calls, and broader enforcement outside the Config
runtime.
