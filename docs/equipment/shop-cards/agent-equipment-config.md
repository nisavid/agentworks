# Agent Equipment Config

Status: Equipment Shop Card

## Fit

Use Agent Equipment Config when a Smith, Wielder, or Outfitter needs shared,
layered configuration for agent equipment—including external declarative schema
fragments—without making each equipment line rebuild policy loading,
provenance, effective-config explanation, config diff, or local Config
source-write gates.

It fits local repository, operator-local, and session configuration work across
harnesses. It does not fit secret value resolution, harness enforcement,
external mutation, ambient file discovery, or external dependency resolution
(tracked separately in `#218`).

## What is stocked

The stocked slice (`0.2.0`) is the published local Config runtime and its
cross-harness integration surfaces:

- CLI operations in
  [`tools/agent_equipment_config.py`](../../../tools/agent_equipment_config.py)
  for reporting capabilities (`config capabilities`), resolving, validating,
  diffing, onboarding, proposing, planning, applying reviewed Config changes,
  and previewing or applying registered migrations, including repeatable
  `--schema-fragment <path>` loading for declarative
  `agentworks.config.schema-fragment.v1` JSON and TOML descriptors (`#227`).
- MCP parity through the importable runtime and the standalone stdio server in
  [`tools/agent_equipment_config_mcp_server.py`](../../../tools/agent_equipment_config_mcp_server.py)
  (`serverInfo.version = "0.2.0"`), accepting built-in `fragments` and external
  `fragment_paths`.
- Cross-harness plugin packaging under
  [`plugins/agent-equipment-config/`](../../../plugins/agent-equipment-config/)
  with synchronized `0.2.0` manifests:
  - Claude Code manifest
    [`plugins/agent-equipment-config/.claude-plugin/plugin.json`](../../../plugins/agent-equipment-config/.claude-plugin/plugin.json)
    and repo marketplace
    [`.claude-plugin/marketplace.json`](../../../.claude-plugin/marketplace.json).
  - Codex manifest
    [`plugins/agent-equipment-config/.codex-plugin/plugin.json`](../../../plugins/agent-equipment-config/.codex-plugin/plugin.json),
    direct [`.codex-plugin/mcp.json`](../../../plugins/agent-equipment-config/.codex-plugin/mcp.json)
    server map, [`.codex-plugin/hooks.json`](../../../plugins/agent-equipment-config/.codex-plugin/hooks.json),
    and repo marketplace
    [`.agents/plugins/marketplace.json`](../../../.agents/plugins/marketplace.json).
  - Portable root `plugin.json` is deferred alongside Codex Agent-Plugins
    profile refresh and `#218` so it does not hijack Codex manifest discovery.
  - Workspace-aware MCP launcher
    [`plugins/agent-equipment-config/mcp/agent_equipment_config_launcher.py`](../../../plugins/agent-equipment-config/mcp/agent_equipment_config_launcher.py)
    that executes the bundled runtime snapshot directly from any external
    consumer workspace without requiring `AGENTWORKS_ROOT`.
- A thin cross-harness routing skill at
  [`plugins/agent-equipment-config/skills/agent-equipment-config/SKILL.md`](../../../plugins/agent-equipment-config/skills/agent-equipment-config/SKILL.md)
  for Smith, Wielder, and Outfitter Config work, including Antigravity and Pi
  projections and bundled CLI fallback.
- A plugin-bundled `PreToolUse` guard hook (`hooks/hooks.json` with
  `--host claude-code` for Claude Code, `.codex-plugin/hooks.json` with
  `--host codex` for Codex, and `hooks/config_write_guard.py`) that matches
  bare and Claude Code plugin-scoped Config local-write MCP calls: on Claude
  Code it denies calls missing `apply_authority = "operator"` (or invalid input)
  and returns `"ask"` for operator confirmation when valid; on Codex (and any
  unidentified host) it denies MCP local writes and routes them to the direct
  bundled CLI.
- Wielder, Smith, and Outfitter guidance in the
  [runtime guide](../agent-equipment-config.md) and
  [integration guide](../agent-equipment-config-integration.md).
- Example Config layers under [`templates/config/`](../../../templates/config/).

## Delivery status

Delivery compliance: passed.

The canonical stock record is
[`inventory/equipment.toml`](../../../inventory/equipment.toml). The linked
[Inspection and Test Plan](../inspection-test-plans/agent-equipment-config.md)
records the repo-local Codex and cross-harness validation checks and residual
deferrals.

## Gear-up paths

- Use the CLI from an Agentworks checkout or directly from an installed plugin
  bundle in any external workspace when shell commands are the clearest
  evidence surface or MCP is unavailable:

  ```bash
  python3.14 tools/agent_equipment_config.py config validate \
    --layer templates/config/agent-equipment-config-example.toml \
    --issue-tracker-ops \
    --requested-behavior advisory
  ```

  ```bash
  python3.14 -I -S <installed-plugin-root>/mcp/runtime/tools/agent_equipment_config.py \
    config validate \
    --layer <repo-policy.toml> \
    --schema-fragment <fragment.json> \
    --requested-behavior advisory
  ```

- Use the standalone stdio MCP server or the decoupled plugin launcher when the
  harness can launch a local MCP process:

  ```bash
  python3.14 tools/agent_equipment_config_mcp_server.py
  ```

- Use the plugin manifests for Claude Code (`.claude-plugin/marketplace.json`)
  and Codex (`.agents/plugins/marketplace.json`), or follow the documented
  Antigravity and Pi projections in
  [`plugins/agent-equipment-config/README.md`](../../../plugins/agent-equipment-config/README.md).

- Use the [Config integration guide](../agent-equipment-config-integration.md)
  when adding Config awareness to equipment, harness adapters, hooks, scripts,
  plugins, or local workflows.

## Component manifest

- Required: Config CLI runtime,
  [`tools/agent_equipment_config.py`](../../../tools/agent_equipment_config.py).
- Required: stdio MCP server wrapper,
  [`tools/agent_equipment_config_mcp_server.py`](../../../tools/agent_equipment_config_mcp_server.py).
  MCP behavior is specified in
  [`specs/agent-equipment-config/mcp-tools.md`](../../../specs/agent-equipment-config/mcp-tools.md).
- Required: runtime and integration docs,
  [runtime guide](../agent-equipment-config.md),
  [integration guide](../agent-equipment-config-integration.md), and
  [Equipment Blueprint](../../../specs/agent-equipment-config/).
- Optional: example Config layers,
  [`templates/config/agent-equipment-config-example.toml`](../../../templates/config/agent-equipment-config-example.toml),
  [`templates/config/example.toml`](../../../templates/config/example.toml),
  and
  [`templates/config/issue-tracker-ops-plain-handoff.toml`](../../../templates/config/issue-tracker-ops-plain-handoff.toml).
- Required: Codex plugin,
  [`plugins/agent-equipment-config/.codex-plugin/plugin.json`](../../../plugins/agent-equipment-config/.codex-plugin/plugin.json),
  [`.codex-plugin/mcp.json`](../../../plugins/agent-equipment-config/.codex-plugin/mcp.json),
  [`.codex-plugin/hooks.json`](../../../plugins/agent-equipment-config/.codex-plugin/hooks.json),
  [MCP launcher](../../../plugins/agent-equipment-config/mcp/agent_equipment_config_launcher.py),
  [guard hook](../../../plugins/agent-equipment-config/hooks/config_write_guard.py),
  [README](../../../plugins/agent-equipment-config/README.md), and repo
  [marketplace](../../../.agents/plugins/marketplace.json).
- Required: Cross-harness plugin manifests,
  [`plugins/agent-equipment-config/.claude-plugin/plugin.json`](../../../plugins/agent-equipment-config/.claude-plugin/plugin.json),
  Claude Code [hooks](../../../plugins/agent-equipment-config/hooks/hooks.json),
  and Claude Code repo
  [marketplace](../../../.claude-plugin/marketplace.json).
- Required: Config routing skill,
  [`plugins/agent-equipment-config/skills/agent-equipment-config/SKILL.md`](../../../plugins/agent-equipment-config/skills/agent-equipment-config/SKILL.md).
- Required: Codex gear-up validation evidence,
  [Inspection and Test Plan](../inspection-test-plans/agent-equipment-config.md)
  and
  [delivery closeout](../../closeout/agent-equipment-config-delivery-retrofit.md).
- Unavailable: secret value resolution. Config records secret references and
  leaves provider lookup, authentication, value lifetime, and private audit to
  the provider-owning surface.

## Inspection and evidence

- Delivery gate:
  [Agent Equipment Config Inspection and Test Plan](../inspection-test-plans/agent-equipment-config.md).
- Story closeout:
  [Agent Equipment Config Delivery Retrofit Closeout](../../closeout/agent-equipment-config-delivery-retrofit.md).
- Security closeout:
  [Agent Equipment Config Plugin Security Closeout](../../closeout/agent-equipment-config-codex-plugin-security.md).
- Runtime evidence:
  [Validation Plan](../../../specs/agent-equipment-config/validation-plan.md)
  and
  [Closeout Evidence Plan](../../../specs/agent-equipment-config/closeout-evidence-plan.md).
- Security evidence:
  [Security and Control Classification](../../../specs/agent-equipment-config/security-control-classification.md)
  and the repository
  [threat model](../../security/threat-model.md).

## Support and lifecycle

The published runtime slice (`0.2.0`) is supported as local repository and
cross-harness plugin equipment. Its delivery compliance is backed by the linked
ITP, closeout records, bundled CLI fallback, stdio MCP smoke paths, decoupled
launcher isolation tests, cross-harness manifests, and routing skill.

User-home live harness installations require separate operator confirmation.
Account-backed Codex live review is deferred (tracked in `#229`);
external dependency declaration and upgrade authority belong to `#218`.
Rollback is documentation- and manifest-scoped: revise or revert the stock
record, plugin manifests, and linked cards if a later review withdraws a
surface.
