# ADR 0024: External Equipment Dependency Contract

Status: Accepted

Issue: [#218](https://github.com/nisavid/agentworks/issues/218)

## Context

Agent Equipment Config (`0.2.0`) now supports pure declarative external schema
fragments (`agentworks.config.schema-fragment.v1`, landed in `#227`) and
cross-harness plugin packaging (`#223`) with a workspace-aware bundled MCP
launcher and CLI fallback. That allows an external repository to invoke Config
with its own namespace and schema descriptor without shipping executable code
into Agentworks or requiring an Agentworks checkout on disk.

What remains undefined is the **dependency contract** between non-Agentworks
("external") equipment and the Agentworks equipment it consumes—starting with
Agent Equipment Config, and immediately relevant to external consumers such as
Provingkit's five-layer stack configuration (`nisavid/provingkit#519`),
Provingkit per-plugin operator customization (`nisavid/provingkit#1307`,
`#1325`), and Real Skills `[Unleashed]` (`nisavid/real-skills#187`).

Without a shared external dependency contract:

- external consumers have no portable, machine-checkable way to declare which
  Agentworks equipment ID, SemVer range, contract schema versions, and surface
  types (`mcp`, `cli`) they depend on;
- Agent Equipment Config exposes no dedicated read-only capability and identity
  introspection surface reconciling runtime identity with `inventory/equipment.toml`
  and plugin manifests;
- there is no authoritative boundary separating runtime dependency verification
  from operator-authorized installation, upgrade, and rollback;
- consumers risk silently degrading when a dependency or policy file is
  unreadable, incompatible, or untrusted, or conversely demanding that external
  ecosystems migrate into Agentworks and adopt unrelated Works components.

## Primary-Source Architecture Comparison

We evaluated three candidate mechanisms against existing Agentworks contracts
(Config explicit-load, Existing Equipment Onboarding, Harness Capability
Profiles, and Published Equipment Delivery) and live primary sources from the
[Agent Plugins Specification v1.1.0](https://agent-plugins.org/specification)
(`https://agent-plugins.org/schemas/1.1.0/plugin.schema.json`, specifically
§5 Manifest, §6 Component discovery, §8 Extensions, §10 Versioning, and
§11 Client conformance) plus observed client surfaces (Claude Code, Codex,
Antigravity, and Pi).

### Option A: Explicit Declarative Dependency Manifests + Closed-World Evaluation

External consumers own a pure declarative JSON or TOML descriptor conforming to
`agentworks.equipment-dependency.v1`. A deterministic, closed-world evaluator
verifies that declaration against explicitly supplied provider capability
evidence—such as `config capabilities` / `config.capabilities`, MCP
`initialize` + `tools/list`, or `inventory/equipment.toml` stock metadata—and
maps the result to deterministic dependency outcomes (`satisfied`,
`degraded_optional`, `incompatible`, `unavailable`, `untrusted`) and consumer
operating modes (`full`, `standalone_default`, `advisory_fallback`,
`fail_closed_mutation`, `fail_closed_all`).

- **Portability:** Works identically across Claude Code, Codex, Antigravity,
  Pi, standalone CLI workflows, and CI regardless of plugin manifest dialect.
- **Security and trust:** Zero arbitrary code execution, zero ambient
  filesystem scanning, zero hidden network calls, and strict closed-world key
  and path validation matching `agentworks.config.schema-fragment.v1`.
- **Non-adoption:** External consumers keep their own repositories, standalone
  defaults, plain handoffs, and namespaces without adopting Repo Ops, Issue
  Tracker Ops, or any other Works component.

### Option B: Bounded Non-Mutating Operator Bootstrap Integration

When a declared dependency is absent, stale, or incompatible, the dependency
contract emits deterministic, harness-appropriate, non-mutating operator
bootstrap, upgrade, and rollback guidance (for example, marketplace install or
update commands, bundled CLI invocation paths, or version-control rollback
instructions).

- **Authority alignment:** Enforces `auto_install = false` and
  `auto_upgrade = false`. Live installation, upgrade, or removal in user
  harness homes or repositories remains strictly operator-authorized, matching
  Existing Equipment Onboarding (`docs/prd/existing-equipment-onboarding.md`) and
  Published Equipment Delivery (`docs/equipment-delivery.md`).
- **Role:** Option B complements Option A rather than replacing it. Bounded
  bootstrap guidance alone cannot check version/contract compatibility or
  distinguish absent from unreadable or untrusted providers, while automatic
  self-installing bootstrap would violate operator authority and supply-chain
  boundaries.

### Option C: Agent Plugins v1.1.0 §8 Client or Shared Extensions

Agent Plugins Specification v1.1.0 introduces `plugin.json` (§5), fixed-path
component discovery including `skills/`, `mcp.json`, and `hooks.json` (§6),
reverse-domain namespaced `extensions` metadata and extension directories (§8),
SemVer manifest versioning (§10), and client conformance rules (§11).

Primary-source constraints make §8 extensions unsuitable as the sole or
authoritative dependency mechanism:

1. **Closed top-level manifest (§5):** `plugin.json` permits only its closed
   top-level fields (`$schema`, `name`, `displayName`, `version`,
   `description`, `author`, `homepage`, `repository`, `license`,
   `privacyPolicyUrl`, `termsOfServiceUrl`, `keywords`, `extensions`), and §5.2
   requires clients to reject unrecognized `$schema` versions.
2. **No portable dependency semantics (§6, §8, §10):** Neither fixed component
   discovery (§6) nor plugin SemVer versioning (§10) defines cross-plugin
   dependency resolution, and §8 defines **zero portable discovery, loading,
   validation, conflict, or failure semantics** for extension payloads.
3. **Mandatory ignore-unknown rule (§11):** Client conformance mandates that
   clients ignore unknown extensions without error. Any safety-critical or
   mutation-gating dependency check placed solely inside a §8 extension would
   silently pass on every non-implementing client instead of failing closed.
4. **Real client readiness:** None of the currently targeted harnesses (Claude
   Code, Codex, Antigravity, Pi) implements an Agentworks dependency-resolver
   §8 extension. Moreover, shipping a portable root `plugin.json` in
   `plugins/agent-equipment-config/` remains deferred because current Codex
   prefers root `plugin.json` over `.codex-plugin/plugin.json`, hardcodes
   `./mcp.json`, and drops hooks without `extensions["com.openai"]`.

## Decision

1. **Adopt Option A (`agentworks.equipment-dependency.v1` explicit declarative
   dependency manifests + deterministic closed-world evaluation) as the
   authoritative portable contract** across all harnesses and external
   consumers.
2. **Pair it with Option B (bounded non-mutating operator bootstrap, upgrade,
   and rollback guidance)** with mandatory `auto_install = false`,
   `auto_upgrade = false`, and explicit operator confirmation for every
   installation, upgrade, or rollback action.
3. **Expose a read-only provider capability and identity introspection surface**
   on Agent Equipment Config (`config capabilities` CLI and
   `config.capabilities` MCP tool, schema `agentworks.equipment-capabilities.v1`)
   reporting generic top-level `equipment_id`, synchronized SemVer `version`,
   `supported_contracts`, `supported_surfaces`, `auto_install_supported`,
   `supported_operations`, `read_write_classifications`, and `operation_map`,
   plus an optional equipment-specific `config_capabilities` sub-object,
   synchronized with optional machine-readable `version` and `contracts`
   metadata in `inventory/equipment.toml`.
4. **Restrict Option C (Agent Plugins v1.1.0 §8 extensions) to an optional,
   non-authoritative future mirror.** A §8 extension namespace may mirror
   `agentworks.equipment-dependency.v1` metadata only when (a) an explicit
   owning client implements and validates its semantics and (b) the consumer
   retains full standalone fallback to the portable
   `agentworks.equipment-dependency.v1` contract. Unknown extensions must never
   grant authority, establish trust, or bypass fail-closed mutation checks.

The normative contract specification lives in
[specs/external-equipment-dependencies/README.md](../../specs/external-equipment-dependencies/README.md).

## Consumer Shape Decisions

Early downstream consumer inputs highlighted four concrete multi-plugin design
requirements. This ADR settles all four so downstream ecosystems can adopt
Agent Equipment Config incrementally without breaking coexistence or safety.

### 1. Per-Plugin Namespaces and Multi-Version Coexistence

Each external plugin or consumer owns its own distinct Config namespace under
`agentworks.config.schema-fragment.v1` (for example, `rolecasting`,
`real_skills_unleashed`, or `surreal_mergecraft`) and does not share a
monolithic namespace with unrelated plugins or Agentworks internals.

Because an older copy and a newer copy of the same plugin may run in the same
session or workspace against the same layered TOML files, multi-version
coexistence follows a two-tier unknown-setting rule:

- **Additive coexistence (compatible schema version):** When a layer omits
  `agent_equipment_config.fragment_versions.<namespace>` or declares a version
  less than or equal to the reader's registered fragment `version`, unknown
  fields in other namespaces are ignored by Config's explicit-fragment
  evaluation, and additive unknown non-policy fields in the consumer's own
  namespace follow the consumer's declared `unknown_setting_policy` (defaulting
  to `warn_and_ignore` for read-only and preference-only consumption so an
  older plugin copy does not crash when a newer copy adds a preference).
- **Breaking or restriction-bearing evolution (newer schema version):** When a
  newer plugin introduces a breaking change or a new restriction-bearing
  invariant that older copies must not ignore, layers using that schema declare
  `agent_equipment_config.fragment_versions.<namespace> = <newer_version>`.
  Agent Equipment Config already fails closed whenever a layer declares a
  fragment version greater than the caller's registered fragment version,
  emitting a blocking `schema conflict` diagnostic (`safety_status = "conflicted"`).

### 2. Distinguishing Not Present vs. Present But Unreadable

Consumers must distinguish three states rather than collapsing absent and
broken configuration into one fallback path:

- **`not_present`:** Shared Config is not installed/supplied, or no layer sets
  the consumer's namespace or setting. The consumer runs with its standalone
  defaults or plain session handoff exactly as it does without Agent Equipment
  Config.
- **`present_readable`:** The Config provider is compatible and trusted, and
  all supplied layers and fragments parse and validate cleanly (subject to
  Policy Authority and `safety_status`).
- **`present_unreadable`:** A Config provider is incompatible or untrusted, or
  a caller-discovered/supplied config file or fragment exists but cannot be
  read, decoded, parsed, or schema-validated.

When settings are `present_unreadable`:

1. **Zero permissions from settings:** Any standing or ambient permission that
   would have come from settings falls away immediately, and the consumer
   reports the exact unreadable source or provider failure.
2. **Answering the unreadable restriction question:** A key design question is
   how a plugin can tell whether an unreadable setting might have *forbidden* a
   requested change. Because a consumer cannot prove a negative from an
   unreadable policy file, the contract resolves this by domain classification
   and layer authority:
   - **Preference-only and permission-only domains (`restriction_bearing = false`):**
     No setting in the consumer's domain can forbid an explicit operator
     command. Preferences revert to safe defaults, ambient permissions from
     settings fall away, an unreadable-settings warning is emitted, and an
     action explicitly requested by the operator in the current task may still
     proceed.
   - **Restriction-bearing or Policy-Authority-governed domains (`restriction_bearing = true`):**
     When a layer capable of carrying restrictions (such as
     `organization or tracker policy`, `repository policy`,
     `project or issue-set policy`, or an operator restriction layer) exists
     but is unreadable—or when the Config provider is `incompatible` or
     `untrusted` while such layers exist—mutation-capable behavior **must fail
     closed (`fail_closed_mutation`)** by default. Read-only and advisory
     behavior may continue in `advisory_fallback` with an explicit warning.
     Proceeding with a mutation requires either repairing the unreadable layer
     or provider so the restriction can be evaluated, or obtaining an explicit,
     informed, task-scoped operator override that names the unreadable policy
     source that could not be checked. A general task instruction given without
     knowledge of the unreadable policy file does not silently override a
     potential restriction.

### 3. Composable Per-Plugin Schema Fragments

Because plugins in external ecosystems are installed one by one, each plugin
ships its own self-contained `agentworks.config.schema-fragment.v1` descriptor
alongside its own `agentworks.equipment-dependency.v1` manifest. Callers pass
all active descriptors explicitly via `--schema-fragment <path>` or MCP
`fragment_paths`. Config enforces closed-world validation, reserved-namespace
protection (`agent_equipment_config`), and duplicate-namespace rejection so
installing, upgrading, or removing one plugin never requires editing another
plugin's fragment or modifying Agentworks.

### 4. Permission, Preference, and Restriction Setting Kinds and Policy Authority Locks

Dependency declarations classify the consumer's settings across three kinds so
evaluation and fallback semantics align with risk:

- **`preference`:** ergonomic or workflow choices (such as preferred tracker or
  default model tier). Absent or unreadable values revert to safe defaults with
  diagnostics.
- **`permission`:** standing grants enabling autonomous or mutating behavior
  (such as pre-authorized write or delegation modes). Absent or unreadable
  settings grant nothing.
- **`restriction`:** prohibitions, mandatory gates, or non-weakening invariants
  (such as merge-method restrictions or mandatory hosted-review requirements).
  Enforced through Config's **Policy Authority locks**
  (`agent_equipment_config.policy.<namespace>.<field>` with
  `non_overridable = true`, optional `authority`, and
  `required_for = "mutation" | "always"`), which block later or lower-authority
  override layers (`user/operator local overrides`, `checkout-local state`,
  `session overrides`) from weakening locked settings.

This model accommodates compound restriction tables directly without changing
the `agentworks.config.schema-fragment.v1` engine. For example, a hosted-review
policy table such as `[surreal_mergecraft.hosted_review]`
(`required_approving_reviewers`, `allow_substitute_reviewers`, `on_rate_limit`,
`allow_dismiss_changes_requested_on_rate_limit`) maps cleanly as an
object-typed field `hosted_review` under plugin-owned namespace
`surreal_mergecraft`, protected atomically by
`[agent_equipment_config.policy.surreal_mergecraft.hosted_review]` with
`non_overridable = true`. Any later or session override layer attempting to
alter or weaken any hosted-review key triggers a `blocked override` diagnostic
(`safety_status = "conflicted"`), causing mutation-capable behavior to fail
closed.

## Consequences

- **Agentworks runtime and inventory:** Agent Equipment Config exposes read-only
  `config capabilities` (CLI) and `config.capabilities` (MCP), and
  `inventory/equipment.toml` carries optional backward-compatible `version` and
  `contracts` metadata verified by repository integrity checks.
- **Follow-on implementation slice:** A follow-on slice implements the
  closed-world `agentworks.equipment-dependency.v1` loader/evaluator and
  qualifies non-migrating external consumer prototypes (Provingkit five-layer
  stack configuration, Rolecasting, Mergecraft hosted-review Policy Authority
  locks, and Real Skills `[Unleashed]`).
- **External consumers:** External repositories declare dependencies via
  `agentworks.equipment-dependency.v1` and per-plugin
  `agentworks.config.schema-fragment.v1` files without migrating into
  Agentworks or coupling to a single harness's plugin format.
- **Explicit deferrals:** Automatic installation/upgrade, client-side Agent
  Plugins §8 extension loaders, portable root `plugin.json` packaging (pending
  Codex Agent-Plugins alignment), and live installation into operator harness
  homes remain out of scope.
