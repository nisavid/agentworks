# Agent Equipment Config

Status: Equipment Blueprint
Promotion state: planned

This Equipment Design Bundle describes desired behavior and includes the first
standard-library runtime engine slice for fluent CLI operations,
effective-config, config-diff, diagnostics, plain handoff promotion, authority
checks, projection classification, reusable consumer action decisions,
onboarding output, explicit migration apply, MCP parity tool definitions,
deliberate edit boundaries, read-only authoring proposal and plan-generation
surfaces, and the published runtime guide. It does not resolve secrets, mutate
external systems, or implement harness controls. This Blueprint does not
implement Agent Equipment.
This spec describes desired behavior only. It does not implement Agent Equipment.
The runtime guide names the currently published slice.

Issue: [#23](https://github.com/nisavid/agentworks/issues/23)

Product requirements:
[docs/prd/agent-equipment-config.md](../../docs/prd/agent-equipment-config.md).

## Purpose

Agent Equipment Config is the shared configuration primitive for Agent
Equipment. It lets equipment declare typed schemas and namespaced schema
fragments, compose layered config, explain effective-config results, produce
config-diff output, and project enforceable policy without making Repo Ops,
Issue Tracker Ops, Periodic Actions, Harness Capability Profiles, recurring
Harness Capability Refresh, or future equipment own the generic config system.

Agent Equipment Config is progressive enhancement. Equipment that accepts
configuration must still support session-scoped behavior and a plain
equipment-specific config handoff when the shared Config equipment is absent.
When Config is present, that plain shape becomes a schema fragment and policy
layer inside the shared system.

## Bundle map

- [Capability card](capability-card.md)
- [Interface decision record](interface-decision-record.md)
- [Security and control classification](security-control-classification.md)
- [MCP tools](mcp-tools.md)
- [Edit boundaries](edit-boundaries.md)
- [Authoring plan/apply model](authoring-plan-apply-model.md)
- [Pressure scenarios](pressure-scenarios.md)
- [Validation plan](validation-plan.md)
- [Closeout evidence plan](closeout-evidence-plan.md)

## V0 contract

The v0 contract centers on explainable effective-config behavior:

- Layer Precedence defines the canonical value merge order.
- Policy Authority defines who may mark settings non-overridable or
  mutation-gated.
- Human-authored config layers and plain equipment-specific config handoff
  records use TOML.
- Schema fragments, effective-config output, config-diff output, semantic
  validators, conflict diagnostics, audit records, and deterministic tool output
  use JSON-compatible objects.
- Config Safety Status values are `usable`, `incomplete`, `unsafe`, `stale`,
  `untrusted`, and `conflicted`.
- Secret references describe where secrets are resolved without storing secret
  values in config. Direct secret values make effective Config `unsafe`.
- Migrations may run at read time for preview and diagnostics; source rewrites
  require an explicit audited config mutation.

## Runtime slice

The first runtime slice provides a standard-library Python effective-config
engine for deterministic validation and pressure coverage. It previews source
migrations, classifies enforcement projections, exposes reusable consumer action
decision helpers, and emits onboarding-plan output for missing, partial,
interrupted, resumed, and restarted configuration flows. It also applies
registered source migrations to eligible TOML sources after dry-run review and
an explicit authority gate. It exposes typed MCP parity definitions and direct
tool dispatch for the same safe operation families. It defines deliberate
`propose`, `patch`, `migrate`, `revise`, and `apply` edit boundaries. It emits
target-agnostic authoring proposals and read-only `patch-layer` or
`create-layer` reviewed plan artifacts. It applies those reviewed artifacts
through `config apply` and applies registered migrations through
`migrate config apply`. It does not resolve secrets, mutate external systems,
or implement harness controls.

Published runtime guidance lives in
[docs/equipment/agent-equipment-config.md](../../docs/equipment/agent-equipment-config.md).
Published integration guidance lives in
[docs/equipment/agent-equipment-config-integration.md](../../docs/equipment/agent-equipment-config-integration.md).

### Load contract

The runtime uses explicit caller-supplied inputs. It does not discover default
paths, import schema fragments from equipment packages, scan hook or plugin
directories, resolve secret values, read secret providers, or decide harness
enforcement.

Scripts, hooks, harness adapters, repository equipment, and operators own these
load duties:

- discover candidate config paths through their own harness or repository
  conventions;
- select which sources apply to the requested behavior;
- pass authored TOML layers through `--layer` or Python `layer_paths`;
- pass plain session handoffs through `--plain-handoff` or
  `plain_handoff_paths`;
- order same-precedence sources deliberately;
- register schema fragments before validation;
- preserve and consume the provenance, diagnostics, discovery proposals,
  migration previews, refusals, and audit records emitted by the runtime.

Authored TOML layers declare `agent_equipment_config.layer.name`,
`agent_equipment_config.layer.category`, and optional
`agent_equipment_config.layer.trusted`. Layer `name` maps to Layer Precedence.
Layer `category` must be one of the source categories below. `trusted = false`
keeps the source visible for diagnostics without letting it authorize mutation.

Schema fragments are caller-registered. Python callers pass `SchemaFragment`
objects (or load declarative descriptors through `load_schema_fragment` /
`load_schema_fragments`) to the runtime functions. CLI callers register
built-in fragments (`--issue-tracker-ops`) and/or repeatable explicit
declarative descriptor paths (`--schema-fragment <path>`). MCP callers pass
built-in `fragments` and/or explicit `fragment_paths`.

Declarative external schema fragments use schema version
`agentworks.config.schema-fragment.v1` in pure JSON (`.json`) or TOML (`.toml`)
regular files. The loader enforces closed-world key validation, rejects
symlinks, non-regular files, NUL-containing paths, duplicate JSON keys,
non-standard JSON constants, oversized or overly nested descriptors, reserved
namespace `agent_equipment_config`, duplicate namespaces (including
redefinition of built-in `issue_tracker_ops`), and direct secret values, and
never executes external code.

Normative `agentworks.config.schema-fragment.v1` summary:

- **Top-level keys:** required `schema_version` (`"agentworks.config.schema-fragment.v1"`),
  `namespace` (`^[a-z][a-z0-9_]{0,63}$`), positive integer `version`, and
  `fields`; optional `description`, `migrations`, and `semantic_rules`.
- **Field keys (`fields.<name>`):** required `type` (`string`, `integer`,
  `number`, `boolean`, `object`, `array`); optional `required`, `default`,
  `enum`, `deprecated`, `replacement`, `description`, and `secret_reference`
  (`type = "object"` only). Fields with `secret_reference = true` or sensitive
  object field names forbid `enum`, value predicates, and `allowed_combinations`.
- **Migration keys (`migrations[]`):** required positive integer
  `from_version` (`< version`, unique) and non-empty `note`; optional
  `field_renames` mapping source field names to declared scalar target fields
  (`string`, `integer`, `number`, `boolean`) without rename chains.
- **Semantic rule keys (`semantic_rules[]`):** required `kind` (`require_when`,
  `allowed_combinations`, `mutually_exclusive`, `forbid_when`) and non-empty
  `message`; optional unique `id` (`^[a-zA-Z0-9_.-]{1,64}$`),
  `requested_behaviors` (`["advisory", "mutation"]` default), `path` (declared
  field name), and kind-specific `when`, `require_fields`, `require_values`,
  `fields`, and `combinations`.
- **Predicates & evaluation semantics:** `when` and `require_values` map
  declared fields to literal values (shorthand for `equals`) or predicate
  tables with closed keys from `equals`, `not_equals`, `in`, `not_in`, and
  `present` (secret-reference and sensitive-object fields permit `present`
  only). Absent (`null`/unset) fields fail `equals`/`in` and satisfy
  `not_equals`/`not_in`; `allowed_combinations` evaluates only when all listed
  fields are non-null; `mutually_exclusive` treats boolean fields as active
  only when `true` and non-boolean fields as active when present.
- **Static bounds:** max file size `262,144` bytes, max pre-parse structural
  nesting depth `64`, max value nesting depth `16`, max `256` fields, `128`
  enum/predicate list items, `64` migrations, `128` semantic rules, `16`
  `mutually_exclusive` fields, `8` `allowed_combinations` fields, and `128`
  combinations per rule. Source layers declaring a `fragment_versions` entry
  newer than the registered fragment `version` fail closed with a blocking
  `schema conflict` diagnostic.

### Consumption contract

Consuming equipment derives its own consumer action decision from effective
Config output. Shared Config does not know every equipment action; it provides
machine-visible evidence that a consumer evaluates against its own side-effect
boundary.

The consumer must:

- register the equipment schema fragment before validation;
- keep defaults, required fields, migrations, semantic validators, and
  equipment-specific policy gates in that fragment;
- pass the requested behavior, such as advisory or mutation, into the Config
  runtime;
- inspect `safety_status`, diagnostics, provenance, policy authority evidence,
  secret reference metadata, migration previews, and
  `enforcement_projection`;
- emit a consumer action decision before mutation, external calls, hook
  execution, workflow changes, or durable publication.

Consumer action decision states:

| State | Required meaning |
| --- | --- |
| `allowed` | The requested behavior may run because effective Config is `usable`, consumer semantic validators pass, and the required capability is supported. |
| `advisory` | Read-only, dry-run, explanation, or model-facing guidance may continue, but no side effect is authorized. |
| `warning` | The requested behavior may run with visible non-blocking diagnostics, such as deprecation or migration-preview evidence. |
| `blocking` | The requested behavior must not run because Config is missing, incomplete, unsafe, stale, untrusted, conflicted, missing required Policy Authority, or otherwise classified as blocking for the behavior. |
| `unsupported` | The required capability cannot be applied by the consumer or harness; mutation-capable behavior fails closed and only an explicit safe fallback may continue. |

The runtime's `enforcement_projection` is evidence for this decision. Importable
consumers use `evaluate_consumer_config` to load effective Config through the
explicit-load contract and receive a consumer action decision, or
`consumer_action_decision` when effective-config output is already available.

Issue Tracker Ops provides the current concrete adapter projection for live
GitHub issue mutation. Its `consumer_enforcement_projection` consumes
effective-config output and the consumer action decision, then maps mutation
requests to `allow` or `block` before the adapter calls `gh`. The projection
records the `issue_tracker_ops.github_api_mutation_preflight` surface,
effective Config Safety Status, diagnostic kinds, decision state, fallback, and
`approval_behavior = "not_supported"`. Harness-level hook, permission,
sandbox, and approval projections remain advisory or unsupported unless a
specific harness adapter consumes this output and enforces it.

Progressive fallback is required. A consumer uses a plain
equipment-specific session handoff when shared Config is absent. When effective
Config exists but cannot authorize the requested behavior, the consumer may
continue only with a narrower explicit behavior such as dry-run, read-only
explanation, advisory guidance, or no action. A fallback must not silently turn
an unsupported or blocking mutation into a write.

Example consumer-owned decision shape for Issue Tracker Ops:

```json
{
  "equipment": "issue_tracker_ops",
  "requested_behavior": "mutation",
  "state": "blocking",
  "source": "effective_config.enforcement_projection",
  "reason": "missing usable Policy Authority for live tracker writes",
  "fallback": "advisory dry-run"
}
```

### Runtime-slice harness projections

The runtime slice exposes one portable CLI. Each harness projection invokes the
CLI with the layer paths it can discover, receives effective-config,
config-diff, or migration-apply JSON, and treats `blocking` classifications as decision evidence
until a later harness adapter implements blocking controls.

| Harness | Discovery and exposure for this slice | Blocking and advisory boundary |
| --- | --- | --- |
| Codex | A Codex agent, plugin, hook, automation, or external `codex exec` wrapper supplies repository-committed TOML, local-only TOML, checkout-local state, generated state, `--plain-handoff` session TOML, and schema fragments through the bundled MCP server or Python CLI. Effective-config and config-diff JSON are returned to the invoking surface. Secret references stay unresolved metadata. | The bundled `PreToolUse` guard hook (`.codex-plugin/hooks.json` with `--host codex` and `hooks/config_write_guard.py`) denies matched Config local-write MCP calls because interactive `PreToolUse` confirmation prompts are not enforced on Codex, and directs operators to run local writes through the direct bundled CLI; broader diagnostic, permission-profile, or automation blocking remains a future adapter concern. Account-backed Codex live review is deferred (tracked in `#229`). |
| OpenClaw | An OpenClaw command, hook, cron job, heartbeat turn, or plugin background service supplies the same layer categories and schema fragments to the portable CLI. Effective-config and config-diff JSON are exposed through the invoking command or plugin surface. Secret references stay unresolved metadata. | The engine classifies blocking conditions deterministically; actual OpenClaw hook, webhook, cron, or plugin blocking remains a future adapter concern. |
| Hermes Agent | A Hermes Agent gateway hook, plugin hook, cron job, curator job, terminal process, or profile-driven command invokes the CLI with committed, local-only, checkout-local, generated, session, and secret-reference inputs. Effective-config and config-diff JSON are returned to the invoking agent surface. | Blocking classifications are decision evidence only until a Hermes-specific gateway, plugin, toolset, or profile adapter enforces them. |
| Claude Code | A Claude Code plugin (`.claude-plugin/plugin.json` + `.claude-plugin/marketplace.json`), hook, Routine, scheduled task, or command invokes the bundled MCP server or CLI with the available layer paths and schema fragments. Effective-config and config-diff JSON are returned through MCP structured content or command output. Secret references remain typed pointers. | The bundled `PreToolUse` guard hook (`hooks/hooks.json` with `--host claude-code` and `hooks/config_write_guard.py`) denies bare and Claude Code plugin-scoped Config local-write MCP calls missing the caller intent marker `apply_authority = "operator"` (or invalid input) and returns `"ask"` for operator confirmation when valid; broader runtime-diagnostic and settings enforcement remains a future adapter concern. Local Claude Code verification passed (`claude plugin validate --strict`, standalone non-Agentworks MCP launch at `0.2.0`, external schema fragment resolution, and `PreToolUse` guard hook); signed-in model/API tests, GitHub install/update until merged, macOS/Windows/cloud, and Codex account-backed live review (tracked in `#229`) remain untested/deferred. |
| Cursor | Cursor rules, hooks, Cloud Agent Automations, SDK agents, or CLI configuration can invoke the CLI with the discovered layer paths and schema fragments. Effective-config and config-diff JSON are exposed through the caller. Secret references remain unresolved metadata. | Blocking classifications are advisory until a Cursor hook, automation, SDK agent, or policy surface consumes the JSON and prevents the action. |
| OpenCode | An OpenCode command template, plugin hook, GitHub Action, external scheduler, or `opencode run` wrapper invokes the CLI with committed, local-only, checkout-local, generated, session, and secret-reference inputs. Effective-config and config-diff JSON are returned to the invoking surface. | Blocking classifications are not enforced by OpenCode in this slice; a future plugin hook, permission, or wrapper may turn them into blocking controls. |

## Layer Precedence

The canonical layer order is:

1. equipment defaults
2. harness or adapter defaults
3. organization or tracker policy
4. repository policy
5. project or issue-set policy
6. user/operator local overrides
7. checkout-local state
8. session overrides

Later layers normally win by Layer Precedence, but Policy Authority can block a
later value from overriding a non-overridable or mutation-gated setting. Blocked
values remain visible in diagnostics instead of silently disappearing.
Later or lower-authority layers cannot mint authority for an earlier Policy
Authority gate.

## Source categories

The v0 contract defines source categories and discovery duties rather than one
universal filename:

| Source category | Input surface | Core discovery | Mutation apply |
| --- | --- | --- | --- |
| `committed durable config` | `--layer` or `layer_paths` | None | Eligible after authority gates |
| `local-only operator config` | `--layer` or `layer_paths` | None | Eligible after authority gates |
| `checkout-local state` | `--layer` or `layer_paths` | None | Read-only |
| `generated cache or state` | `--layer` or `layer_paths` | None | Read-only |
| `secret reference source` | `--layer` or `layer_paths` | None | Read-only; unresolved secret metadata only |
| `session override` | `--layer`, `--plain-handoff`, `layer_paths`, or `plain_handoff_paths` | None | Read-only |

Every harness or equipment projection must state where it discovers each
category and whether that category is committed, local-only, session-scoped, or
generated.

## Deliberate edit boundary

Source writes require an explicit edit intent, eligible source category,
trusted provenance, applicable authority, schema and semantic validation,
reviewable diff or change set, final source precondition check, and audit
record. Read-only operations such as inspect, explain, trace, compare, validate,
and propose do not authorize source mutation.

The supported edit intents are `propose`, `patch`, `migrate`, `revise`, and
`apply`. Current source writing is limited to `migrate config apply` for
registered migrations and `config apply` for reviewed `patch-layer` and
`create-layer` artifacts on `committed durable config` and
`local-only operator config`. General source patching outside reviewed plan
artifacts, revision writes, and richer audit/query behavior remain separate
Config Authoring Surfaces work. The
[authoring plan/apply model](authoring-plan-apply-model.md) defines the
non-migration proposal, `patch-layer`, `create-layer`, reviewed plan artifacts,
precondition fingerprint, virtual post-change effective Config,
all-or-nothing apply, durability classification, and rollback stance contract.
The current runtime implements the proposal, plan-generation, and apply portions
of that contract.

## Operation surfaces

The Config PRD owns the product vocabulary for agent-facing operations. The MVP
target is a fluent CLI with MCP parity:

| Operation family | CLI surface | MCP surface |
| --- | --- | --- |
| Capability/identity introspection | `config capabilities` | `config.capabilities` |
| Resolve/read/explain/trace | `config resolve` | `config.resolve` |
| Validate | `config validate` | `config.validate` |
| Compare | `config diff` | `config.diff` |
| Authoring proposal | `config propose` | `config.propose` |
| Authoring patch plan | `config patch` | `config.patch` |
| Authoring create-layer plan | `create-layer` | `config.create_layer` |
| Authoring apply | `config apply` | `config.apply` |
| Onboard/revise planning | `onboard config` | `onboard.config` |
| Migration preview | `migrate config preview` | `migrate.config_preview` |
| Migration apply | `migrate config apply` | `migrate.config_apply` |

The fluent CLI commands are the supported invocation surface. Runtime commands
remain available for implementation debugging and evidence comparison. MCP
tool definitions live in [MCP tools](mcp-tools.md) and the importable runtime.
Skills and docs route agents to CLI or MCP usage; they are not substitutes for
those surfaces. Current CLI and MCP authoring operations produce reviewed plan
artifacts and apply those artifacts through `config apply` / `config.apply`
while preserving the reviewed plan artifact contract.

## Harness projections

Every implementation slice must discuss projections for:

- Codex
- OpenClaw
- Hermes Agent
- Claude Code
- Cursor
- OpenCode

Each projection states where committed config is discovered, where local-only
config is discovered, how session overrides are provided, which settings can be
blocked or enforced, which settings are advisory only, how secret references are
handled, how schema fragments are registered, and how effective-config output is
exposed to Agents and humans.

Cross-harness packaging (`0.2.0`) also documents operator-configured stdio MCP
and bundled CLI fallback projections for Antigravity and Pi while explicitly
noting that neither has a dedicated Vanilla Harness Capability Profile under
`docs/harness-capabilities/vanilla/` yet and neither claims `PreToolUse` hook
enforcement. Portable root `plugin.json` packaging is deferred alongside Codex
Agent-Plugins profile refresh and `#218`; account-backed Codex live review is
deferred (tracked in `#229`); live user-home harness
installations require separate operator confirmation; and
[External Equipment Dependencies](../external-equipment-dependencies/README.md)
(`#218`) owns external dependency declarations, compatibility checks, and
non-mutating install/upgrade authority.

## Non-goals

- Agent Equipment Config is not Repo Ops.
- Agent Equipment Config is not Issue Tracker Ops, Periodic Actions, Harness
  Capability Refresh, a scheduler, a harness catalog, or a secret store.
- Agent Equipment Config does not make unconfigured equipment safe for writes.
- Agent Equipment Config does not require every equipment invocation to have a
  durable config file.
- Agent Equipment Config does not make the v0 contract a final runtime schema.
