# Agent Equipment Config Integration Guide

Status: Published integration guide
Promotion state: published

Use this guide when a Smith adds Agent Equipment Config support to equipment,
when a Wielder supplies Config to existing equipment, or when an Outfitter maps
Config into a harness, plugin, hook, skill, CLI, or MCP surface.

Authoritative contracts live in the
[Agent Equipment Config PRD](../prd/agent-equipment-config.md), the
[runtime guide](agent-equipment-config.md), and the
[Equipment Blueprint](../../specs/agent-equipment-config/). This guide explains
how those contracts fit together during integration. It does not replace the
spec, and it does not define new Config operation surfaces.

## Integration contract

Agent Equipment Config has an explicit-load contract:

1. A caller discovers the relevant layer and handoff paths.
2. The caller registers the consuming equipment's schema fragment.
3. The caller chooses the requested behavior, such as `advisory` or
   `mutation`.
4. Config resolves effective values, diagnostics, provenance, safety status,
   migration previews, and enforcement projection.
5. The consuming equipment turns that evidence into a consumer action decision.

The runtime does not discover files, import equipment packages, resolve secret
values, mutate external systems, or enforce harness controls. Source writes are
limited to registered `migrate config apply` operations and reviewed
`config apply` operations on eligible local TOML sources. `config propose`,
`config patch`, and `create-layer` provide non-migration authoring proposal and
reviewed plan generation. `config apply` consumes those reviewed plan artifacts
from a file or stdin and rechecks authority, source preconditions, validation,
semantic safety, secret boundaries, all-or-nothing behavior, and mutation audit
evidence before writing. Revision writes and richer audit/query behavior remain
Config Authoring Surfaces follow-up work outside reviewed plan-artifact apply.

The product operation vocabulary is:

| User intent | Product operation | Current runtime basis |
| --- | --- | --- |
| Inspect Config identity, version, contracts, and operations | `config capabilities` | read-only `agentworks.equipment-capabilities.v1` descriptor |
| Read, explain, and trace effective Config | `config resolve` | `effective-config` |
| Check readiness without dumping full output | `config validate` | effective-config validation and safety classification |
| Compare two effective outputs | `config diff` | `config-diff` |
| Propose authoring changes without a target | `config propose` | target-agnostic proposal artifact |
| Plan an authored source patch | `config patch` | read-only `patch-layer` reviewed plan artifact |
| Plan a new authored layer | `create-layer` | read-only `create-layer` reviewed plan artifact |
| Apply a reviewed authored source plan | `config apply` | reviewed plan-artifact apply |
| Plan first-run, resume, restart, or revise work | `onboard config` | `onboarding-plan` |
| Preview registered source migrations | `migrate config preview` | `migration-apply` without `--apply` |
| Apply registered source migrations | `migrate config apply` | `migration-apply --apply` |

The fluent CLI commands are the supported invocation surface. The runtime
command names remain available for implementation debugging and evidence
comparison.

MCP parity uses the same operation families with typed inputs and structured
outputs. Use MCP when the harness exposes these tools and an agent can operate
through typed arguments. Use the fluent CLI when MCP is unavailable, when a
human needs a copyable command, or when command output is the clearer review
artifact. See the [runtime guide's MCP parity section](agent-equipment-config.md#mcp-parity)
and the [MCP tools specification](../../specs/agent-equipment-config/mcp-tools.md)
for the authoritative MCP-to-CLI map.

## Smith path

Start with the equipment's plain session handoff. Keep that shape useful when
shared Config is absent, then register the same shape as a namespaced schema
fragment when shared Config is available. External equipment can publish a
pure declarative `agentworks.config.schema-fragment.v1` descriptor (`.json` or
`.toml` regular file) and pass it explicitly via `--schema-fragment <path>`,
MCP `fragment_paths`, or `tools.agent_equipment_config.load_schema_fragment()`
without shipping executable code into Config.

A Config-aware equipment integration should:

- own its namespace, defaults, required fields, semantic validators, and
  registered migrations;
- pass layer paths and plain handoff paths explicitly;
- pass the requested behavior before evaluating effective Config;
- inspect `safety_status`, diagnostics, Policy Authority, secret references,
  migration previews, and `enforcement_projection`;
- produce a consumer action decision before mutation, external calls, hook
  execution, workflow changes, or durable publication;
- fail closed for mutation when the consumer decision is `blocking` or
  `unsupported`;
- keep generic layering, provenance, migration previews, and edit boundaries in
  Agent Equipment Config instead of reimplementing them locally.

Python consumers use the importable runtime when they need a direct decision:

```python
from pathlib import Path

from tools import agent_equipment_config

config = agent_equipment_config.evaluate_consumer_config(
    [Path("templates/config/agent-equipment-config-example.toml")],
    [agent_equipment_config.issue_tracker_ops_fragment()],
    equipment="issue_tracker_ops",
    requested_behavior="advisory",
    required_capabilities=[],
    supported_capabilities=["tracker_read", "tracker_write"],
)

decision = config["consumer_action_decision"]
if decision["state"] in {"blocking", "unsupported"}:
    raise RuntimeError(decision["reason"])
```

Use `consumer_action_decision` directly when the equipment already has
effective-config output and only needs to classify behavior against its
capability boundary.

## Wielder path

Choose Config sources by ownership and durability:

| Source | Use for | Portability |
| --- | --- | --- |
| committed durable config | project, repository, organization, or tracker policy | durable project truth |
| local-only operator config | machine-local choices and operator preferences | local only |
| checkout-local state | state tied to one checkout | local only |
| generated cache or state | generated evidence and cache state | generated, not source truth |
| secret reference source | pointers to secret providers or names | no secret values |
| session override | per-session choices and plain handoffs | session scoped |

Inspect effective Config before relying on it:

```bash
python3.14 tools/agent_equipment_config.py config resolve \
  --layer templates/config/agent-equipment-config-example.toml \
  --issue-tracker-ops \
  --requested-behavior advisory
```

Use validation output when a script or hook needs a lower-noise pass/fail
surface:

```bash
python3.14 tools/agent_equipment_config.py config validate \
  --layer templates/config/agent-equipment-config-example.toml \
  --issue-tracker-ops \
  --requested-behavior mutation
```

For the current Issue Tracker Ops consumer, pass Config to the adapter with
`--config-layer` or a plain handoff with `--config-plain-handoff`:

```bash
python3.14 tools/issue_tracker_ops.py comment \
  --repo OWNER/REPO \
  --issue-number 123 \
  --body "Config-aware dry-run comment" \
  --config-layer templates/config/agent-equipment-config-example.toml
```

The example layer keeps Issue Tracker Ops in `dry-run` mode. If a caller also
passes `--execute`, the adapter must refuse the write unless effective Config
supports live tracker mutation and the Issue Tracker Ops consumer decision is
non-blocking.

The adapter records that gate in
`config.consumer_enforcement_projection.surface =
"issue_tracker_ops.github_api_mutation_preflight"`. For mutation commands,
`adapter_action = "allow"` means the adapter called `gh`; `adapter_action =
"block"` means the adapter refused before any GitHub API mutation. The
projection records the effective Config Safety Status, diagnostic kinds,
consumer decision state, fallback, and `approval_behavior = "not_supported"`.
Issue Tracker Ops therefore blocks incomplete, unsafe, conflicted, stale,
untrusted, missing-authority, and unsupported mutation outputs, while preserving
safe dry-run fallback as advisory behavior.

Secret references remain unresolved until a provider-owning surface resolves
them. For example, an Issue Tracker Ops adapter may decide that
`issue_tracker_ops.github_token` needs an environment variable, but Agent
Equipment Config only reports the reference and safety status. The adapter,
harness, or operator-owned tool reads the environment variable, keychain, vault,
harness secret store, or external provider after it has accepted the Config
decision evidence.

Use a plain handoff when shared Config is absent but the consuming equipment has
a narrow session shape:

```bash
python3.14 tools/issue_tracker_ops.py comment \
  --repo OWNER/REPO \
  --issue-number 123 \
  --body "Config-aware dry-run comment" \
  --config-plain-handoff templates/config/issue-tracker-ops-plain-handoff.toml
```

Plain handoffs are session overrides. They are useful for continuity and
diagnostics, but they are not durable project policy.

### Authoring reviewed changes

Use the authoring CLI when a Wielder needs to change Config through the
reviewed plan contract:

1. Run `config propose` to describe the intended change without selecting a
   source.
2. Run `config patch` for an existing eligible layer, or `create-layer` for a
   new eligible layer, and review the JSON artifact.
3. Run `config apply --plan PATH --apply-authority operator`, or pass the
   reviewed artifact on stdin with `--plan -`. When the plan touches external
   namespaces, pass each matching declarative fragment descriptor via
   `--schema-fragment <path>` (or MCP `fragment_paths`); apply fails closed if
   any plan namespace lacks a valid registered fragment.

The only eligible non-migration authoring targets are `committed durable
config` and `local-only operator config`. A committed target becomes project
truth after a successful apply and belongs in normal project review. A
local-only operator target remains local evidence and must not be represented
as durable project policy.

The reviewed plan artifact carries the selected source target, source category,
source identity, precondition fingerprint, authority evidence, validation
result, virtual post-change effective Config, refusal codes, durability
classification, and rollback stance. `config apply` rechecks those gates before
writing. Stale sources, missing authority, ineligible categories, untrusted
sources, invalid planned source shapes, unsafe virtual Config, direct secret
values, provider-metadata patch paths, and provider mutation attempts refuse
without changing sources.

## Outfitter path

Outfitters decide where a harness or bundle discovers inputs and exposes Config
operations. Keep these responsibilities separate:

- Harness, plugin, hook, skill, or script code discovers candidate paths,
  chooses applicable sources, orders same-precedence inputs, and registers
  schema fragments.
- Agent Equipment Config resolves and validates the supplied inputs.
- Consuming equipment turns Config evidence into behavior-specific action
  decisions.
- Secret provider adapters resolve referenced secrets outside the core Config
  runtime and own the value lifetime, error handling, and private audit boundary.
- Harness controls decide whether a decision becomes advisory evidence,
  approval friction, or a hard block.

Expose the fluent CLI operation names and MCP parity names from the PRD when
designing user-facing surfaces. Use runtime commands only for implementation
debug evidence. Do not turn a skill or prose guide into the product operation
surface.

When exposing MCP, wrap `tools.agent_equipment_config.mcp_tool_definitions()`
and `tools.agent_equipment_config.call_mcp_tool()` rather than hand-copying
the Config operation behavior. The standalone stdio wrapper is
`python3.14 tools/agent_equipment_config_mcp_server.py`; use it when a harness
can launch an MCP server, and use the fluent CLI commands as the fallback when
MCP is unavailable or a command transcript is the clearer evidence surface. The
current MCP layer classifies
`config.capabilities`, `config.resolve`, `config.validate`, `config.diff`,
`config.propose`, `config.patch`, `config.create_layer`, `onboard.config`, and
`migrate.config_preview` as read-only or read-only policy decision tools. It
classifies `config.apply` and `migrate.config_apply` as local writes that
require the caller intent marker `apply_authority = "operator"` paired with
operator confirmation (such as Claude Code's guard hook `"ask"` prompt or host
approval friction; Codex's guard hook denies MCP local writes and routes them
to the direct bundled CLI), plus write-target containment (`.toml` under the
operator-anchored root without symlinks), source category, trusted provenance,
projected safety across supplied `layer_paths`, precondition, and audit gates. See
[`config.apply`](../../specs/agent-equipment-config/mcp-tools.md#configapply),
[`migrate.config_apply`](../../specs/agent-equipment-config/mcp-tools.md#migrateconfig_apply)
and [Migration apply](agent-equipment-config.md#migration-apply) for the full
contracts. Authoring MCP tools use typed changes for proposal and plan
generation, reviewed `agentworks.config.authoring-plan.v1` artifacts for
apply, stable refusal codes, all-or-nothing local source mutation, and audit
output that records durability classification, project-truth status, and
rollback stance.

For multi-harness consumption, use the repo-owned plugin under
`plugins/agent-equipment-config/` when a surface should equip routing guidance,
the self-contained stdio MCP runtime, and local-write hook friction together.
One plugin source ships aligned `0.2.0` metadata and runtime bytes across
harnesses:

- **Claude Code (`.claude-plugin/marketplace.json` +
  `plugins/agent-equipment-config/.claude-plugin/plugin.json`):** grounded in
  official Claude Code plugin, hook, and MCP reference docs
  (`code.claude.com/docs/en/plugins-reference`, `code.claude.com/docs/en/hooks`,
  `code.claude.com/docs/en/mcp`). Note: `docs/harness-capabilities/vanilla/claude_code.toml`
  (`2.1.138`, checked `2026-05-10`) has not been refreshed yet and is tracked
  for follow-up. Declares inline `mcpServers` running
  `python3.14 -I -S ${CLAUDE_PLUGIN_ROOT}/mcp/agent_equipment_config_launcher.py`
  so the server inherits the consumer workspace `cwd` directly, while relying on
  Claude Code's standard auto-discovery for `skills/` and `hooks/hooks.json`
  (whose matcher and guard cover both bare and Claude Code plugin-scoped MCP
  server names). Codex's dialect MCP file lives at `.codex-plugin/mcp.json` so
  it stays out of Claude Code's root `.mcp.json` auto-discovery slot.
- **Codex (`.agents/plugins/marketplace.json` +
  `plugins/agent-equipment-config/.codex-plugin/plugin.json` +
  `.codex-plugin/mcp.json` + `.codex-plugin/hooks.json`):** grounded in
  `docs/harness-capabilities/vanilla/codex.toml` (`0.139.0`). Retains the
  locally verified direct MCP server map, `cwd: "."`,
  `env_vars: ["AGENTWORKS_ROOT"]`, prompt approval overrides, and Codex-scoped
  `.codex-plugin/hooks.json` (`${PLUGIN_ROOT}` with `--host codex`, denying
  MCP local writes and routing them to the direct bundled CLI). Account-backed
  Codex live review is deferred (tracked in `#229`); non-account scratch
  mechanics and validator checks remain verified.
- **Antigravity:** no dedicated Vanilla Harness Capability Profile exists yet
  in `docs/harness-capabilities/vanilla/`. Grounded in
  `skills/agent-equipment-config/SKILL.md`, operator-configured stdio MCP
  invoking
  `python3.14 -I -S <installed-plugin-root>/mcp/agent_equipment_config_launcher.py`,
  and bundled CLI fallback. Does not claim `hooks/hooks.json` enforcement.
- **Pi:** no dedicated Vanilla Harness Capability Profile exists yet in
  `docs/harness-capabilities/vanilla/`. Grounded in local `pi 1.10.0` CLI
  surfaces (`--skill <path>`, `pi install <source> [-l]`, and
  `pi mcp add agent-equipment-config -l -- python3.14 -I -S <installed-plugin-root>/mcp/agent_equipment_config_launcher.py`
  in trusted projects) plus bundled CLI fallback when `--no-mcp` is active.
  Does not claim `hooks/hooks.json` enforcement.
- **Portable Agent Plugins root `plugin.json` (deferred):** intentionally
  omitted from `0.2.0` and deferred alongside Codex Agent-Plugins profile
  refresh and `#218`. Upstream Codex prefers root `plugin.json` over
  `.codex-plugin/plugin.json`, hardcodes `./mcp.json`, and clears hooks without
  `extensions["com.openai"]`, so shipping root `plugin.json` now would hijack
  Codex manifest discovery. External dependency declarations, compatibility
  negotiation, and install/upgrade authority also belong to `#218`.

The bundled launcher (`mcp/agent_equipment_config_launcher.py`) runs from any
external consumer workspace without requiring `AGENTWORKS_ROOT` or Agentworks
checkout markers. It captures the caller's initial working directory
(`initial_cwd`) before any optional checkout discovery. When `AGENTWORKS_ROOT`
or an ancestor directory matches the Agentworks checkout markers
(`tools/agent_equipment_config_mcp_server.py`, `inventory/equipment.toml`, and
`.agents/plugins/marketplace.json`), the launcher changes directory to that
checkout for relative paths; otherwise it stays in the caller's working
directory. Invalid `AGENTWORKS_ROOT` values (such as unexpandable `~user` paths)
and malformed or non-UTF-8 marketplace files are safely ignored. In every case
it validates that `mcp/runtime/` and `mcp/runtime/tools/` contain only the three
expected regular, symlink-free files under `mcp/` (failing closed on
`__pycache__`, `.pyc`, or extra entries), resolves an executable Python
interpreter path (failing closed if unavailable), and executes only the bundled
snapshot with Python `-I -S -B`, `--allowed-root <initial_cwd>`,
`--forbid-write-root <installed-plugin-root>`, and a minimal environment (`{}`
when `AGENTWORKS_ROOT` is unset; `AGENTWORKS_ROOT` only when set). That keeps
writes anchored to `initial_cwd` (never re-anchoring writes to an optional
`AGENTWORKS_ROOT` checkout) and forbids writes targeting inside the installed
plugin root. Consumer workspace files and canonical `tools/` checkout files
outside the plugin bundle never run. Keep behavior in the canonical runtime and
server, keep `EQUIPMENT_VERSION` (`tools/agent_equipment_config.py`),
`SERVER_VERSION` (`tools/agent_equipment_config_mcp_server.py`), plugin
manifests, and `inventory/equipment.toml` `version` synchronized, then refresh
the plugin snapshot with
`python3.14 tools/build_agent_equipment_config_plugin.py`. Repository
validation checks byte parity and `EQUIPMENT_VERSION` / `SERVER_VERSION` /
inventory version parity (`0.2.0`). For
installs that run from a cached copy (such as GitHub marketplace installs),
editing or switching a checkout does not change installed code and the plugin
adopts runtime changes only after an explicit plugin update or reinstall; when
a marketplace is registered from a local checkout path in Claude Code and the
plugin is installed from it, Claude Code loads the plugin files in place from
that checkout at session start rather than from a cached copy (if the
`agentworks` marketplace is already registered from GitHub, remove or
re-register it first to switch sources).

### Caller-side layer, fragment, and CLI-fallback conventions

The core Config runtime remains 100% explicit-load. Consumers and harness
adapters follow these caller-side conventions without adding ambient discovery
to Config:

- **Committed durable config:** repository-owned policy layer (for example,
  `config/agent-equipment.toml`).
- **Local-only operator config:** machine-local operator file discovered by the
  caller (for example, under `$XDG_CONFIG_HOME/agent-equipment/`), never
  committed as project policy.
- **Session override / plain handoff:** per-session layer or plain handoff used
  when shared Config is absent or narrowed for one session.
- **Workspace-relative vs. absolute `layer_paths` and `fragment_paths`:**
  workspace-relative paths resolve when the MCP server inherits the consumer
  workspace `cwd` (Pi, Antigravity, standalone server, direct CLI, or a Claude
  Code session whose working directory has not changed), `AGENTWORKS_ROOT` is
  not exported to a marked Agentworks checkout in the parent shell environment,
  and the consumer workspace does not sit inside a marked Agentworks checkout
  ancestor. In Claude Code, the MCP server starts once in the initial session
  directory: when a session later enters a worktree (`EnterWorktree`) or runs a
  worktree-isolated subagent, workspace-relative paths still resolve against
  the original checkout rather than the worktree (a write can land in the
  original checkout and report success; starting with `claude --worktree <name>`
  is fine because the server starts inside the worktree). Pass **absolute
  paths** in Claude Code—especially after entering a worktree mid-session or in
  worktree-isolated subagents. If `AGENTWORKS_ROOT` points to a marked
  Agentworks checkout—or if the consumer workspace sits inside a marked
  Agentworks checkout even when `AGENTWORKS_ROOT` is unset—the launcher selects
  and changes directory to that Agentworks checkout; pass absolute paths (and
  unset `AGENTWORKS_ROOT` where applicable) in those cases. Also pass absolute
  paths when a host launches MCP from a plugin cache directory without changing
  `cwd` (such as Codex `.codex-plugin/mcp.json` outside an Agentworks checkout).
- **Write-target anchoring (MCP vs. CLI):** local write surfaces default to
  anchoring `.toml` targets under resolved `Path.cwd()` (the plugin launcher
  passes `--allowed-root <initial_cwd>` and
  `--forbid-write-root <installed-plugin-root>`) with no `..` path segments,
  no symlink between the root and the target, and no MCP caller override.
  Absolute paths outside the MCP server's anchored root work for read-only MCP
  calls, while local writes outside that anchored root require the bundled CLI
  with `--allowed-root <dir>` (and optional repeatable `--forbid-write-root
  <dir>`). Atomic no-replace creation for `create-layer` requires hard-link
  support in the destination filesystem; otherwise fails without writing.
- **CLI fallback when MCP is unavailable:** run
  `python3.14 -I -S <installed-plugin-root>/mcp/runtime/tools/agent_equipment_config.py`
  from any external consumer workspace, or
  `python3.14 tools/agent_equipment_config.py` from an Agentworks checkout.
- **Absent-Config fallback and external dependencies:** when shared Config is
  absent, fall back to the consuming equipment's plain handoff. External
  equipment dependency declarations (`agentworks.equipment-dependency.v1`),
  compatibility checks using `config capabilities` / `config.capabilities`,
  missing-vs-unreadable semantics, and non-mutating install, upgrade, and
  rollback authority are defined in
  [External Equipment Dependencies](../../specs/external-equipment-dependencies/README.md)
  and
  [ADR 0024: External Equipment Dependency Contract](../adr/0024-external-equipment-dependency-contract.md).

Before publishing an integration surface, document:

- which layer categories the surface can discover;
- which categories are committed, local-only, generated, secret-reference, or
  session-scoped;
- which Config operation family the surface exposes;
- which schema fragments it can register;
- which provider owns each secret-reference `kind` and how secret names are
  redacted in user-facing output;
- what side effects the consuming equipment may perform;
- how `blocking` and `unsupported` decisions are enforced or handed back;
- where audit evidence and refusal records appear.

## Integration checklist

- Link to the Config PRD, runtime guide, and Equipment Blueprint instead of
  restating unstable internal detail.
- Keep all source selection explicit; do not add hidden default discovery to
  the core runtime.
- Keep secret values out of Config and examples; use secret references and let
  provider-owning adapters resolve values after Config classification.
- Keep local-only paths out of durable examples.
- Demonstrate at least one dry-run path before live mutation.
- Treat `blocking` and `unsupported` as stop signals for mutation-capable
  behavior.
- Record validation, security, and documentation closeout evidence for every
  implementation slice that changes executable code, Config policy, operation
  surfaces, source writes, or harness enforcement.
