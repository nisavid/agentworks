---
name: agent-equipment-config
description: Use when Smith, Wielder, or Outfitter work involves Agent Equipment Config policy layers, external declarative schema fragments, effective-config explanation, migration preview, or reviewed local Config writes across harnesses.
---

# Agent Equipment Config

Use this skill when work involves Agent Equipment Config policy layers,
declarative external schema fragments, effective-config explanation, config
diff, onboarding, migration preview, or reviewed local Config writes.

## Route

Prefer the `agent-equipment-config` MCP server when your harness exposes it
(Claude Code, Codex, Antigravity, Pi, or another MCP-capable client). When MCP
is unavailable, fall back to the fluent CLI:

- From an installed plugin in any workspace:
  `python3.14 -I -S <plugin-root>/mcp/runtime/tools/agent_equipment_config.py <operation> ...`
- From an Agentworks checkout:
  `python3.14 tools/agent_equipment_config.py <operation> ...`

When working inside an Agentworks checkout, also consult these reference
documents:

1. Read `docs/equipment/agent-equipment-config.md` for runtime behavior,
   boundaries, external schema fragments, and CLI commands.
2. Read `docs/equipment/agent-equipment-config-integration.md` before wiring
   Config into a harness, plugin, hook, skill, script, or MCP workflow.
3. Read `specs/agent-equipment-config/mcp-tools.md` before using or changing
   MCP tool contracts.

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
  workspace `cwd`, `AGENTWORKS_ROOT` is not exported to a marked Agentworks
  checkout, and the workspace is not nested inside a marked Agentworks checkout
  ancestor (otherwise the launcher `chdir`s to that checkout). Pass **absolute
  paths** in Claude Code—especially after entering a worktree mid-session
  (`EnterWorktree`) or in worktree-isolated subagents—because Claude Code
  starts the MCP server once in the initial session directory, so relative
  paths resolve against the original checkout (a write can land in the original
  checkout and report success; `claude --worktree <name>` is fine because the
  server starts inside the worktree). Also pass absolute paths when
  `AGENTWORKS_ROOT` is set, inside an Agentworks checkout ancestor, or when a
  host launches MCP from a plugin cache directory without changing `cwd` (such
  as Codex `.codex-plugin/mcp.json` outside an Agentworks checkout).

External equipment dependency declarations, compatibility checks, and install or
upgrade authority are tracked separately in Agentworks `#218`; when shared
Config is absent, fall back cleanly to the consuming equipment's plain handoff.

## Local Writes

Prefer read-only inspect, validate, explain, diff, and migration-preview
operations while shaping the work.

Use `config.apply` or `migrate.config_apply` only when a reviewed plan is ready,
the target `.toml` path sits under the operator-anchored root without symlinks
(never inside the installed plugin root), and the call includes caller intent
marker `apply_authority = "operator"` (passing `layer_paths` on `config.apply`
whenever other layers hold Policy Authority locks). Local writes default to
resolved `Path.cwd()` (the launcher pins `--allowed-root` to initial `cwd` and
forbids the installed plugin root) with no MCP caller override: absolute paths
outside the anchored root work for read-only MCP calls, while writes outside it
require the bundled CLI with `--allowed-root <dir>`. Actual write authorization
comes from operator confirmation (the `PreToolUse` guard hook in
`hooks/hooks.json` / `.codex-plugin/hooks.json` denies missing
`apply_authority = "operator"` and returns `"ask"` when present) or direct CLI
operator execution.

## Boundaries

Agent Equipment Config records secret references but does not resolve secret
values. Harnesses, plugins, hooks, scripts, and operators own discovery,
provider lookup, network calls, and broader enforcement outside the Config
runtime.
