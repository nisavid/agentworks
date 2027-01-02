# External Equipment Dependencies

Status: Equipment Blueprint
Promotion state: planned

This specification defines the normative contract for non-Agentworks
("external") equipment declaring, verifying, and consuming Agentworks equipment
dependencies—starting with Agent Equipment Config—without migrating into
Agentworks or adopting the rest of the Works.

This spec describes desired behavior and the current capability introspection
boundary. It does not implement Agent Equipment.

Issue: [#218](https://github.com/nisavid/agentworks/issues/218)

Architecture decision:
[ADR 0024: External Equipment Dependency Contract](../../docs/adr/0024-external-equipment-dependency-contract.md).

## Purpose

External equipment ecosystems need a portable, closed-world way to:

1. declare which Agentworks equipment (`equipment_id`), SemVer range, contract
   schemas, and invocation surfaces (`mcp`, `cli`) they depend on;
2. inspect an available provider's canonical identity and capabilities without
   filesystem scanning, arbitrary code execution, or hidden network calls;
3. keep runtime consumption strictly separate from operator-authorized
   installation, upgrade, and rollback;
4. protect local-config privacy and trust boundaries across repositories and
   harnesses;
5. distinguish *not present / not set* from *present but unreadable*,
   *incompatible*, and *untrusted* states so advisory flows degrade cleanly
   while mutation-capable and restriction-governed flows fail closed.

Consuming one Agentworks equipment line (such as Agent Equipment Config) must
never require an external consumer to migrate into `nisavid/agentworks` or
adopt Repo Ops, Issue Tracker Ops, Periodic Actions, or any other Works
component.

## Contract Reconciliation

This contract reuses existing Agentworks authorities rather than creating
parallel ones:

| Existing Works contract | Authoritative source | Reused semantics in this contract |
| --- | --- | --- |
| Agent Equipment Config | [Config PRD](../../docs/prd/agent-equipment-config.md), [Config Blueprint](../agent-equipment-config/README.md), [Config Integration Guide](../../docs/equipment/agent-equipment-config-integration.md) | Explicit-load contract (zero ambient discovery), `agentworks.config.schema-fragment.v1` composable per-plugin descriptors, Layer Precedence, Policy Authority locks, Config Safety Status, `consumer_action_decision`, and `config_onboarding_plan(shared_config_present=False)`. Adds read-only `config capabilities` / `config.capabilities` introspection. |
| Existing Equipment Onboarding | [Existing Equipment Onboarding PRD](../../docs/prd/existing-equipment-onboarding.md) | Non-mutating preflight by default, explicit operator authority before repo-local or user-global mutations, separation of Consumer Compatibility Entries from Equipment Dispositions, fail-closed evidence gaps, and non-mutating compatibility verification. |
| Harness Capability Profiles | [Harness Capability Catalog](../../docs/harness-capabilities.md), `docs/harness-capabilities/vanilla/` | Evidence-backed per-harness surface claims (MCP, CLI, hooks, plugin manifests) so dependency surface checks and operator bootstrap hints never overclaim harness capabilities or rely on unsupported extensions. |
| Published Equipment Delivery | [Published Equipment Delivery](../../docs/equipment-delivery.md), [`inventory/equipment.toml`](../../inventory/equipment.toml) | `inventory/equipment.toml` (`agentworks.equipment-stock.v1`) remains canonical stock authority, extended with optional backward-compatible `version` and `contracts` fields synchronized with runtime `config capabilities` and plugin manifests. |

## Provider Capability and Identity Introspection (`agentworks.equipment-capabilities.v1`)

Every Agentworks equipment surface participating in this contract exposes a
read-only, closed-world capability and identity descriptor with schema version
`agentworks.equipment-capabilities.v1`.

For Agent Equipment Config, this surface is implemented directly as:

- **Fluent CLI:** `python3.14 tools/agent_equipment_config.py config capabilities`
  (or from an installed plugin bundle:
  `python3.14 -I -S <installed-plugin-root>/mcp/runtime/tools/agent_equipment_config.py config capabilities`)
- **MCP tool:** `config.capabilities` (`readOnlyHint: true`,
  `openWorldHint: false`, `read_write_classification: "read-only"`,
  `additionalProperties: false`, zero side effects, zero filesystem access)

Generic required top-level fields for any equipment conforming to
`agentworks.equipment-capabilities.v1`:

- `schema_version`: `"agentworks.equipment-capabilities.v1"`
- `equipment_id`: canonical stock identifier (for Config,
  `"agent-equipment-config"`, matching `inventory/equipment.toml` `id` and MCP
  `initialize.serverInfo.name`)
- `version`: synchronized SemVer string (for Config, `"0.2.0"`, matching
  `EQUIPMENT_VERSION`, MCP `initialize.serverInfo.version`, plugin manifests,
  and `inventory/equipment.toml` `version`)
- `supported_contracts`: sorted unique list of canonical contract schema
  identifiers currently implemented by this runtime (for Config `0.2.0`:
  `"agentworks.config.authoring-plan.v1"`,
  `"agentworks.config.schema-fragment.v1"`, and
  `"agentworks.equipment-capabilities.v1"`; planned schemas such as
  `"agentworks.equipment-dependency.v1"` must not be advertised until their
  runtime evaluator ships)
- `supported_surfaces`: sorted unique list of supported invocation surfaces
  (for Config: `["cli", "mcp"]`)
- `auto_install_supported`: boolean (`false` for all Agentworks equipment under
  this contract)
- `supported_operations`: object mapping each surface listed in
  `supported_surfaces` (for example, `cli` and/or `mcp`) to a sorted unique
  list of operation identifiers derived directly from the runtime's registry
- `read_write_classifications`: object mapping every canonical operation
  identifier to its exact read/write classification (`"read-only"`,
  `"read-only policy decision"`, or `"local write"`)
- `operation_map`: sorted list of entries with required
  `read_write_classification` and `read_only` fields plus optional
  `cli_operation` and `mcp_tool` fields (at least one of `cli_operation` or
  `mcp_tool` is required per entry at the cross-equipment `v1` level so
  CLI-only or MCP-only equipment conforms cleanly; dual-surface Config supplies
  both fields on every entry)

Optional equipment-specific sub-objects:

- `config_capabilities`: optional at the cross-equipment `v1` spec level and
  required in Agent Equipment Config's own concrete `config.capabilities`
  output schema, carrying Config-specific boundary metadata:
  - `builtin_fragments`: sorted list of built-in schema fragment names
    (`["issue_tracker_ops"]`)
  - `explicit_load_only`: `true`
  - `ambient_discovery_supported`: `false`
  - `provider_value_resolution`: `false`

Normative consistency invariant: evaluators must reject any
`agentworks.equipment-capabilities.v1` descriptor whose
`supported_operations`, `read_write_classifications`, and `operation_map`
projections disagree (including missing or extra operations across surfaces,
conflicting `read_write_classification` or `read_only` flags, or duplicate
entries).

Because `config.capabilities` is pure read-only metadata, write-guard hooks
(`plugins/agent-equipment-config/hooks/config_write_guard.py`) must never
classify or intercept it as a write tool, and calling it must never read or
write workspace files.

## Dependency Declaration Schema (`agentworks.equipment-dependency.v1`)

External consumers publish one or more declarative dependency manifests in
UTF-8 JSON (`.json`) or TOML (`.toml`) regular files.

### Static and Closed-World Bounds

Any loader or evaluator for `agentworks.equipment-dependency.v1` enforces the
same closed-world hygiene as `agentworks.config.schema-fragment.v1`:

- regular files only (symlinks, directories, FIFOs, device files, and
  NUL-containing paths are rejected fail-closed);
- maximum file size `262,144` bytes;
- maximum pre-parse structural nesting depth `64` and value nesting depth `16`;
- duplicate JSON keys and non-standard JSON constants (`NaN`, `Infinity`)
  rejected;
- strict closed-world keys on every object except reserved reverse-domain
  `extensions`;
- zero external code execution, zero ambient directory traversal, and zero
  hidden network requests.

### Top-Level Structure

| Field | Type | Required | Normative rule |
| --- | --- | --- | --- |
| `schema_version` | string | Yes | Must equal `"agentworks.equipment-dependency.v1"`. |
| `consumer` | object | Yes | Identifies the external consumer owning the declaration. |
| `dependencies` | array of objects | Yes | Non-empty (1..32 entries), unique `equipment_id` per entry. |
| `privacy` | object | No | Explicit privacy boundary assertions (defaults enforce strict non-disclosure). |
| `extensions` | object | No | Reserved non-authoritative reverse-domain metadata mirror only (see Agent Plugins §8 boundary). |

### `consumer` Object

| Field | Type | Required | Normative rule |
| --- | --- | --- | --- |
| `id` | string | Yes | Stable consumer identifier matching `^[a-z][a-z0-9_-]{0,63}$`. |
| `name` | string | Yes | Non-empty human-readable consumer name. |
| `version` | string | No | Consumer SemVer string (`MAJOR.MINOR.PATCH` with optional prerelease/build). |
| `repository` | string | No | Canonical repository identifier or URL. |
| `owns_standalone_fallback` | boolean | No | Defaults to `true`; declares whether the consumer functions standalone without optional Agentworks equipment. |

### `dependencies[]` Entry

| Field | Type | Required | Normative rule |
| --- | --- | --- | --- |
| `equipment_id` | string | Yes | Canonical Agentworks equipment identifier matching `^[a-z][a-z0-9_-]{0,63}$` (for example, `"agent-equipment-config"`). |
| `requirement` | string | Yes | One of `"optional"`, `"required_for_mutation"`, or `"required"`. |
| `compatibility` | object | Yes | SemVer, contract, surface, and operation compatibility requirements. |
| `config_binding` | object | No | Config-specific namespaces, schema fragments, setting kinds, Policy Authority locks, coexistence policy, and layer mapping. |
| `unavailable_behavior` | object | Yes | Deterministic behavior when provider or settings are not present, unreadable, incompatible, or untrusted. |
| `install_upgrade_authority` | object | Yes | Non-mutating install/upgrade/rollback authority declaration. |

#### `compatibility` Object

- `version_range` (required, string): comma-separated SemVer comparator list
  using `>=`, `<=`, `>`, `<`, `==`, `!=` over `MAJOR.MINOR.PATCH` (for example,
  `">=0.2.0,<1.0.0"`). Prerelease provider versions match only when the
  constraint explicitly names a prerelease boundary.
- `required_contracts` (optional, unique string array): every listed contract
  schema ID (such as `"agentworks.config.schema-fragment.v1"`) must appear in
  the provider's `supported_contracts`.
- `required_surfaces` (optional, unique subset of `["cli", "mcp"]`, default
  `[]`): surfaces the consumer can invoke.
- `surface_mode` (optional, `"any"` or `"all"`, default `"any"`): `"any"`
  allows MCP with CLI fallback; `"all"` requires every listed surface.
- `required_operations` (optional, unique string array): canonical MCP or CLI
  operation identifiers (for example, `"config.resolve"`, `"config.validate"`,
  `"config.capabilities"`) that must appear in the provider's
  `supported_operations`.

#### `config_binding` Object

Used when `equipment_id == "agent-equipment-config"` (or another Config-backed
equipment surface):

- `namespaces` (required, non-empty unique string array): plugin-owned Config
  namespaces matching `^[a-z][a-z0-9_]{0,63}$` (never reserved
  `agent_equipment_config`).
- `schema_fragments` (optional, array of objects): declarative per-plugin
  fragment bindings `{namespace, schema_version, path?, min_fragment_version?}`,
  where `namespace` belongs to `namespaces`, `schema_version` equals
  `"agentworks.config.schema-fragment.v1"`, and optional `path` is an explicit
  consumer-owned relative path (never root-escaping or symlinked).
- `setting_kinds` (optional, unique subset of
  `["preference", "permission", "restriction"]`, default `["preference"]`):
  declares which kinds of settings the consumer reads from Config.
- `restriction_bearing` (optional, boolean): defaults to
  `"restriction" in setting_kinds`. If explicitly set to `false` while
  `"restriction"` appears in `setting_kinds`, the descriptor is invalid and
  rejected fail-closed.
- `policy_authority_locks` (optional, array of objects): declares settings
  whose Policy Authority locks must hold for mutation-capable behavior:
  - `namespace` (required, string in `namespaces`)
  - `field` (required, string matching `^[a-zA-Z_][a-zA-Z0-9_-]{0,63}$`)
  - `required_for` (optional, `"advisory"` | `"mutation"` | `"always"`,
    default `"mutation"`)
  - `non_overridable` (optional, boolean, default `true`)
  - `authority` (optional, non-empty string naming the expected Policy
    Authority identifier when an authority gate is required)
- `unknown_setting_policy` (optional, `"ignore_non_policy"` |
  `"warn_and_ignore"` | `"fail_closed"`, default `"warn_and_ignore"`): controls
  multi-version coexistence for undeclared keys within the consumer's namespace
  when `fragment_versions.<namespace>` does not exceed the consumer's fragment
  version. A layer declaring `fragment_versions.<namespace>` greater than the
  consumer's registered fragment version always fails closed via Config's
  `schema conflict` diagnostic. Note: Agent Equipment Config `0.2.0` read
  evaluation currently ignores undeclared own-namespace keys (while authoring
  fails closed on unknown fields), so the follow-on `#218` evaluator (or a
  future Config option) owns enforcing `warn_and_ignore` and `fail_closed` on
  read layers.
- `layer_mapping` (optional, array of objects): explicit mapping from an
  external ecosystem's layer model (such as Provingkit's five fixed layers) to
  Config's canonical `LAYER_PRECEDENCE` and `SOURCE_CATEGORIES`:
  - `consumer_layer` (required, non-empty string)
  - `config_layer` (required, one of Config's canonical `LAYER_PRECEDENCE`
    names)
  - `source_category` (required, one of Config's canonical `SOURCE_CATEGORIES`)
  - `policy_authority_capable` (optional, boolean, default `false`)

#### `unavailable_behavior` Object

- `when_not_present` (required): `"standalone_default"` |
  `"advisory_fallback"` | `"fail_closed_mutation"` | `"fail_closed_all"`
  - **Normative invariant:** When `requirement` is `"required"` or
    `"required_for_mutation"`, `when_not_present` must be
    `"fail_closed_mutation"` or `"fail_closed_all"`; declaring
    `"standalone_default"` or `"advisory_fallback"` is rejected fail-closed.
    For `"required_for_mutation"` with `"fail_closed_mutation"`, advisory
    requests degrade to `advisory_fallback` (`degraded_optional`) using
    standalone defaults or a plain handoff while mutation requests stop with
    `fail_closed_mutation` (`unavailable`).
- `when_unreadable` (required): `"advisory_fallback"` |
  `"fail_closed_mutation"` | `"fail_closed_all"`
  - **Normative invariant:** When `config_binding.restriction_bearing` is
    `true` (or `requirement` is `"required"` or `"required_for_mutation"`),
    `when_unreadable` must be `"fail_closed_mutation"` or `"fail_closed_all"`;
    declaring `"advisory_fallback"` is rejected fail-closed as an unsafe
    declaration.
- `when_incompatible` (required): `"advisory_fallback"` |
  `"fail_closed_mutation"` | `"fail_closed_all"`
  - **Normative invariant:** When `config_binding.restriction_bearing` is
    `true` (or `requirement` is `"required"` or `"required_for_mutation"`),
    `when_incompatible` must be `"fail_closed_mutation"` or
    `"fail_closed_all"`; declaring `"advisory_fallback"` is rejected
    fail-closed so an incompatible provider can never silently bypass
    restrictions or mutation gates.
- `when_untrusted` (optional, default `"fail_closed_mutation"`):
  `"fail_closed_mutation"` | `"fail_closed_all"`
- `plain_handoff_supported` (optional, boolean, default `true`)

#### `install_upgrade_authority` Object

- `auto_install` (required, boolean): **must be `false`**. Any declaration
  setting `auto_install = true` is rejected fail-closed.
- `auto_upgrade` (required, boolean): **must be `false`**. Any declaration
  setting `auto_upgrade = true` is rejected fail-closed.
- `requires_operator_confirmation` (required, boolean): **must be `true`**.
- `bootstrap_guidance` (optional, object with closed string keys):
  - `install_hint`: non-mutating operator command or doc pointer to install
  - `upgrade_hint`: non-mutating operator command or doc pointer to upgrade
  - `rollback_hint`: non-mutating operator command or doc pointer to roll back
  - `docs_ref`: canonical documentation reference

#### `privacy` Object

- `disclose_unrelated_local_config` (optional, boolean, default `false`): must
  be `false`; setting `true` is rejected fail-closed.
- `allow_secret_values` (optional, boolean, default `false`): must be `false`;
  setting `true` is rejected fail-closed.
- `allow_ambient_discovery` (optional, boolean, default `false`): must be
  `false`; setting `true` is rejected fail-closed.

### Worked Example: Policy Authority Lock Fixture (`[surreal_mergecraft.hosted_review]`)

This example illustrates how a restriction-bearing external consumer declares a
dependency on Agent Equipment Config and pairs a Policy Authority lock on
`[surreal_mergecraft.hosted_review]` so later or lower-authority override
layers (such as `user/operator local overrides` or `session overrides`) cannot
weaken locked hosted-review rules.

Consumer dependency descriptor (`surreal-mergecraft.dependency.toml`):

```toml
schema_version = "agentworks.equipment-dependency.v1"

[consumer]
id = "surreal-mergecraft"
name = "Surreal Mergecraft"
version = "1.0.0"
owns_standalone_fallback = true

[privacy]
disclose_unrelated_local_config = false
allow_secret_values = false
allow_ambient_discovery = false

[[dependencies]]
equipment_id = "agent-equipment-config"
requirement = "required_for_mutation"

[dependencies.compatibility]
version_range = ">=0.2.0,<1.0.0"
required_contracts = [
  "agentworks.config.schema-fragment.v1",
  "agentworks.equipment-capabilities.v1",
]
required_surfaces = ["mcp", "cli"]
surface_mode = "any"
required_operations = [
  "config.capabilities",
  "config.resolve",
  "config.validate",
]

[dependencies.config_binding]
namespaces = ["surreal_mergecraft"]
setting_kinds = ["preference", "permission", "restriction"]
restriction_bearing = true
unknown_setting_policy = "warn_and_ignore"

[[dependencies.config_binding.schema_fragments]]
namespace = "surreal_mergecraft"
schema_version = "agentworks.config.schema-fragment.v1"
min_fragment_version = 1

[[dependencies.config_binding.policy_authority_locks]]
namespace = "surreal_mergecraft"
field = "hosted_review"
required_for = "mutation"
non_overridable = true
authority = "repo-maintainers"

[dependencies.unavailable_behavior]
when_not_present = "fail_closed_mutation"
when_unreadable = "fail_closed_mutation"
when_incompatible = "fail_closed_mutation"
when_untrusted = "fail_closed_mutation"
plain_handoff_supported = true

[dependencies.install_upgrade_authority]
auto_install = false
auto_upgrade = false
requires_operator_confirmation = true

[dependencies.install_upgrade_authority.bootstrap_guidance]
install_hint = "claude plugin marketplace add nisavid/agentworks && claude plugin install agent-equipment-config@agentworks"
upgrade_hint = "claude plugin marketplace update agentworks && claude plugin update agent-equipment-config@agentworks"
rollback_hint = "Restore the prior plugin version or revert committed config layers in version control."
docs_ref = "plugins/agent-equipment-config/README.md"
```

Paired committed repository policy layer (`repo-policy.toml`):

```toml
[agent_equipment_config.layer]
name = "repository policy"
category = "committed durable config"
trusted = true

[agent_equipment_config.authority]
repo-maintainers = "usable"

[agent_equipment_config.fragment_versions]
surreal_mergecraft = 1

[agent_equipment_config.policy.surreal_mergecraft.hosted_review]
non_overridable = true
authority = "repo-maintainers"
required_for = "mutation"

[surreal_mergecraft.hosted_review]
required_approving_reviewers = ["coderabbitai"]
allow_substitute_reviewers = false
on_rate_limit = "wait_for_reset"
allow_dismiss_changes_requested_on_rate_limit = false
```

Because `hosted_review` is declared as an object-typed field under
`namespace = "surreal_mergecraft"` and locked atomically under
`[agent_equipment_config.policy.surreal_mergecraft.hosted_review]`, any later
or session override layer attempting to change any key inside
`[surreal_mergecraft.hosted_review]` triggers a `blocked override` diagnostic,
preserves the locked repository policy value, sets
`safety_status = "conflicted"`, and fails closed for mutation. Pairing
`requirement = "required_for_mutation"` with
`when_not_present = "fail_closed_mutation"` lets advisory/read-only runs
degrade to `advisory_fallback` (`degraded_optional`) via standalone defaults or
a plain handoff when shared Config is absent, while mutation requests fail
closed (`fail_closed_mutation` / `unavailable`).

## Normative Rules

### 1. Authority Rules

- **Zero silent installation or upgrade:** Runtime dependency evaluation must
  never download, install, update, uninstall, enable, or restart plugins,
  packages, MCP servers, hooks, or harness settings. Both `auto_install` and
  `auto_upgrade` must remain `false`.
- **Operator confirmation required:** Every installation, upgrade, or rollback
  in a user harness home or repository requires explicit operator action or
  confirmation. Evaluators may emit copyable, harness-appropriate guidance
  derived from `bootstrap_guidance` and verified harness profiles, never side
  effects.
- **No silent adoption of the Works:** Declaring a dependency on
  `agent-equipment-config` grants no authority to install or activate Repo Ops,
  Issue Tracker Ops, Periodic Actions, or any undeclared equipment.

### 2. Privacy Rules

- **Zero secret values:** Dependency declarations, capability reports,
  compatibility diagnostics, and bootstrap guidance must never include secret
  values or resolve secret providers. Secret references stay inside Config's
  redacted secret-reference boundary.
- **Zero unrelated local-config disclosure:** A consumer must pass only its own
  registered namespace schema fragment(s) and must never exfiltrate, print, or
  forward unrelated namespaces or unrelated local operator configuration files
  in diagnostics, reports, or cross-repository handoffs.
- **No host-local leakage in durable artifacts:** Durable dependency manifests
  and portable diagnostics must avoid host-local user home paths or private
  machine identifiers.

### 3. Trust Boundaries

- **Closed-world inputs only:** Evaluators accept only caller-supplied
  dependency manifest paths and caller-supplied provider capability evidence
  (from `config capabilities` / `config.capabilities`, MCP `initialize` and
  `tools/list`, or `inventory/equipment.toml`). Core tooling never scans the
  host filesystem, imports external Python modules, or executes consumer code.
- **Untrusted providers and layers fail closed:** A provider whose capability
  evidence fails schema validation, comes from an untrusted source, contradicts
  verified runtime identity, or has tampered/symlinked plugin runtime files is
  classified `untrusted` and must never authorize mutation-capable behavior.
- **Code isolation preserved:** Consuming Agent Equipment Config through the
  plugin bundle executes only the verified bundled runtime snapshot under
  Python `-I -S -B` with write-target containment anchored to the caller's
  initial working directory and writes inside the installed plugin root
  forbidden.

### 4. Compatibility Checking

Compatibility verification evaluates explicitly supplied provider evidence
against each declared dependency entry in deterministic order:

1. **Identity match:** Provider `equipment_id` must exactly match the declared
   `equipment_id`.
2. **Trust check:** Provider evidence must pass schema/trust validation; any
   trust violation yields `untrusted` immediately.
3. **SemVer range check:** Provider `version` (synchronized across runtime
   `config capabilities`, MCP `initialize.serverInfo.version`, plugin
   manifests, and `inventory/equipment.toml`) must satisfy
   `compatibility.version_range`.
4. **Contract schema check:** Every contract ID in
   `compatibility.required_contracts` must appear in the provider's
   `supported_contracts`.
5. **Surface check:** Provider `supported_surfaces` must satisfy
   `compatibility.required_surfaces` under `surface_mode` (`"any"` or `"all"`).
6. **Operation check:** Every operation listed in
   `compatibility.required_operations` must appear in the provider's
   `supported_operations` (matching MCP tool names or CLI operations).

Any failed check on items 3–6 yields `incompatible` with structured mismatch
diagnostics naming the exact failing axis (version, missing contracts, missing
surfaces, or missing operations).

### 5. Upgrade and Rollback Guidance

When evaluation produces `unavailable`, `incompatible`, or stale-schema
diagnostics, non-mutating guidance must separate:

- **Provider install / upgrade:** harness-specific operator commands matching
  verified delivery surfaces (for example, Claude Code marketplace update and
  plugin update, Codex local marketplace/plugin refresh, bundled plugin
  snapshot verification via
  `python3.14 tools/build_agent_equipment_config_plugin.py --check`, or
  operator-configured stdio MCP / bundled CLI fallback for Antigravity and Pi).
- **Provider rollback:** explicit operator steps to restore the prior verified
  plugin version or checkout without silent auto-downgrade.
- **Config layer rollback:** revert committed durable config layers through
  version control or restore local-only operator layers from local backup;
  refused or blocked checks perform zero writes and require no file rollback.

### 6. Deterministic Evaluation Outcomes and Degradation vs. Fail-Closed Mutation

Dependency evaluation classifies each dependency into one of five outcomes:

| Outcome | Meaning |
| --- | --- |
| `satisfied` | Trusted provider present; identity, SemVer range, required contracts, surfaces, and operations all match, and supplied settings (if any) are readable. |
| `degraded_optional` | Provider is absent (`not_present`) for an `optional` dependency (or `required_for_mutation` during an `advisory` request) and the consumer supports standalone or plain-handoff fallback. |
| `unavailable` | Provider is absent when required for the requested behavior, or a required config layer/fragment is `present_unreadable`. |
| `incompatible` | Provider is present and trusted, but fails SemVer range, required contracts, required surfaces, or required operations. |
| `untrusted` | Provider evidence or config source fails trust, integrity, or authority boundary checks. |

Outcomes map to deterministic effective consumer modes:

| Effective consumer mode | Behavior permitted |
| --- | --- |
| `full` | All declared advisory and mutation-capable behaviors proceed, subject to Config `safety_status` and `consumer_action_decision`. |
| `standalone_default` | Reachable only when an `optional` dependency is `not_present` (`degraded_optional`) and declares `when_not_present = "standalone_default"`. The consumer runs its built-in standalone behavior or plain handoff with zero Config-backed standing permissions or mutation elevation; never reachable for unreadable, incompatible, untrusted, or required dependencies. |
| `advisory_fallback` | Read-only, dry-run, explanation, and standalone defaults continue with explicit diagnostics; no Config-backed standing permissions are granted and Config-gated mutations are blocked. |
| `fail_closed_mutation` | Advisory/read-only flows may continue with visible diagnostics (using standalone defaults or a plain handoff where safe), but mutation-capable behavior must stop before side effects. |
| `fail_closed_all` | Both advisory and mutation-capable execution stop until the operator resolves the missing, unreadable, incompatible, or untrusted dependency. |

Required outcome-to-mode matrix:

| Condition | `optional` (advisory) | `optional` (mutation) | `required_for_mutation` (advisory) | `required_for_mutation` (mutation) | `required` (any) |
| --- | --- | --- | --- | --- | --- |
| Provider `satisfied` & settings `present_readable` | `full` | `full` (gated by `consumer_action_decision`) | `full` | `full` (gated by `consumer_action_decision`) | `full` (gated by `consumer_action_decision`) |
| Provider `not_present` | `standalone_default` or `advisory_fallback` (`degraded_optional`), or `fail_closed_all` per `when_not_present` | `when_not_present` (`standalone_default`, `advisory_fallback`, `fail_closed_mutation`, or `fail_closed_all`) | `advisory_fallback` (`degraded_optional`) when `when_not_present = "fail_closed_mutation"`, or `fail_closed_all` (`unavailable`) | **`fail_closed_mutation`** or `fail_closed_all` per `when_not_present` (`unavailable`) | **`fail_closed_mutation`** or `fail_closed_all` per `when_not_present` (`unavailable`) |
| Settings `present_unreadable` (`restriction_bearing = false`) | `advisory_fallback` + warning (or `fail_closed_all` per `when_unreadable`); zero settings permissions | `when_unreadable` (`advisory_fallback` + warning with zero settings permissions where an explicit operator task action may proceed, `fail_closed_mutation`, or `fail_closed_all`) | `advisory_fallback` + warning (or `fail_closed_all` per `when_unreadable`); zero settings permissions | **`fail_closed_mutation`** or `fail_closed_all` per `when_unreadable` | **`fail_closed_mutation`** or `fail_closed_all` per `when_unreadable` |
| Settings `present_unreadable` (`restriction_bearing = true`) | `advisory_fallback` + warning (or `fail_closed_all` per `when_unreadable`); zero settings permissions | **`fail_closed_mutation`** or `fail_closed_all` per `when_unreadable` | `advisory_fallback` + warning (or `fail_closed_all` per `when_unreadable`); zero settings permissions | **`fail_closed_mutation`** or `fail_closed_all` per `when_unreadable` | **`fail_closed_mutation`** or `fail_closed_all` per `when_unreadable` |
| Provider `incompatible` (`restriction_bearing = false`) | `advisory_fallback` + upgrade guidance (or `fail_closed_all` per `when_incompatible`) | `when_incompatible` (`advisory_fallback`, `fail_closed_mutation`, or `fail_closed_all`) + upgrade guidance | `advisory_fallback` + upgrade guidance (or `fail_closed_all` per `when_incompatible`) | **`fail_closed_mutation`** or `fail_closed_all` per `when_incompatible` + upgrade guidance | **`fail_closed_mutation`** or `fail_closed_all` per `when_incompatible` + upgrade guidance |
| Provider `incompatible` (`restriction_bearing = true`) | `advisory_fallback` + upgrade guidance (or `fail_closed_all` per `when_incompatible`) | **`fail_closed_mutation`** or `fail_closed_all` per `when_incompatible` + upgrade guidance | `advisory_fallback` + upgrade guidance (or `fail_closed_all` per `when_incompatible`) | **`fail_closed_mutation`** or `fail_closed_all` per `when_incompatible` + upgrade guidance | **`fail_closed_mutation`** or `fail_closed_all` per `when_incompatible` + upgrade guidance |
| Provider `untrusted` | `advisory_fallback` (when `when_untrusted = "fail_closed_mutation"`) or `fail_closed_all` (zero trust) | **`fail_closed_mutation`** or `fail_closed_all` per `when_untrusted` | `advisory_fallback` (when `when_untrusted = "fail_closed_mutation"`) or `fail_closed_all` (zero trust) | **`fail_closed_mutation`** or `fail_closed_all` per `when_untrusted` | **`fail_closed_mutation`** or `fail_closed_all` per `when_untrusted` |

### 7. Missing vs. Unreadable Settings and Multi-Version Coexistence

- **Not present (`not_present`):** No shared Config provider is active, or no
  layer sets the consumer's namespace/fields. The consumer runs with its own
  standalone defaults or plain session handoff (`config_onboarding_plan(shared_config_present=False)`).
- **Present but unreadable (`present_unreadable`):** A caller-supplied or
  caller-discovered layer or schema fragment exists on disk (or a Config
  provider fails health/compatibility checks) and cannot be read, decoded,
  parsed, or validated:
  - Standing `permission` settings from unreadable sources fall away completely
    (never assumed granted).
  - `preference` settings fall back to safe consumer defaults with explicit
    unreadable-source diagnostics.
  - For **non-restriction-bearing** domains (`restriction_bearing = false`), an
    explicit operator request in the current task may still proceed with an
    unreadable-settings warning because no setting in that domain could have
    forbidden the operator's explicit request.
  - For **restriction-bearing** domains (`restriction_bearing = true`), an
    unreadable policy layer could have contained a Policy Authority lock or
    prohibition forbidding the mutation. Mutation-capable behavior must
    **fail closed** by default, naming the exact unreadable source(s) and
    affected namespace. Proceeding requires either fixing the unreadable
    source/provider or receiving an explicit, informed, task-scoped operator
    override acknowledging the specific unchecked policy source.
- **Composable fragments and multi-version coexistence:** Each external plugin
  ships an independent `agentworks.config.schema-fragment.v1` file for its own
  namespace. When an older and newer copy of the same plugin read the same
  layered files, undeclared additive keys under the same or earlier
  `fragment_versions` follow `unknown_setting_policy` (`warn_and_ignore` by
  default; note that Config `0.2.0` read evaluation ignores undeclared
  own-namespace keys while authoring fails closed, so the follow-on `#218`
  evaluator or a future Config option owns enforcing `warn_and_ignore` and
  `fail_closed` on read layers), whereas bumping `agent_equipment_config.fragment_versions.<namespace>`
  above an older copy's registered fragment version triggers Config's fail-closed
  `schema conflict` diagnostic so older copies never silently bypass newly
  introduced restrictions.

### 8. Agent Plugins v1.1.0 §8 Extension Boundary

Per [ADR 0024](../../docs/adr/0024-external-equipment-dependency-contract.md),
Agent Plugins v1.1.0 §8 defines no portable extension loading, validation, or
failure semantics and §11 mandates ignoring unknown extensions without error.
Therefore:

- `agentworks.equipment-dependency.v1` is the sole authoritative portable
  dependency format across all harnesses.
- Any reverse-domain entry under `extensions` in a future Agent Plugins
  `plugin.json` or in `agentworks.equipment-dependency.v1` is strictly optional,
  non-authoritative metadata that must name an owning client and retain full
  fallback to the portable contract.
- Evaluators validate extension key format (`^[a-z0-9-]+(\.[a-z0-9-]+)+$`) and
  must never grant authority, satisfy compatibility checks, or relax
  fail-closed mutation rules from unknown extension entries.

## Harness Projections and Deferrals

| Harness | Verified surface basis | Dependency verification and bootstrap posture |
| --- | --- | --- |
| Claude Code | `.claude-plugin/marketplace.json`, `.claude-plugin/plugin.json`, auto-discovered `skills/` and `hooks/hooks.json` | Prefers `config.capabilities` MCP tool via bundled launcher (`0.2.0`) with bundled CLI fallback; bootstrap guidance uses explicit operator `claude plugin marketplace` / `claude plugin install` / `update` commands. |
| Codex | `.agents/plugins/marketplace.json`, `.codex-plugin/plugin.json`, `.codex-plugin/mcp.json`, `.codex-plugin/hooks.json` | Supports `config.capabilities` via MCP or bundled CLI fallback; local writes route to bundled CLI per Codex guard hook. Portable root `plugin.json` remains deferred until Codex Agent-Plugins alignment. Account-backed Codex live review remains deferred (tracked in `#229`). |
| Antigravity | Skill routing, operator-configured stdio MCP launcher, bundled CLI fallback | Uses `config.capabilities` over operator-configured MCP or bundled CLI `config capabilities`. No `hooks/hooks.json` enforcement or Vanilla Harness Capability Profile is claimed yet. |
| Pi | `--skill`, `pi mcp add` in trusted projects, bundled CLI fallback under `--no-mcp` | Uses `config.capabilities` over MCP or bundled CLI `config capabilities`. No `hooks/hooks.json` enforcement or Vanilla Harness Capability Profile is claimed yet. |
| OpenClaw, Hermes Agent, Cursor, OpenCode | Portable CLI surface grounded in `docs/harness-capabilities.md` | Use bundled or checkout CLI `config capabilities` and explicit-load Config CLI commands; harness-specific blocking controls remain adapter-owned. |

## Planned Follow-On Slice Boundary

This specification and the `config capabilities` / `config.capabilities`
introspection surface establish the contract foundation. The follow-on
implementation slice for `#218` delivers:

- the closed-world `agentworks.equipment-dependency.v1` loader and evaluator
  runtime;
- verified non-migrating external consumer prototype fixtures and end-to-end
  tests for Provingkit five-layer stack configuration (`provingkit#519`),
  Provingkit Rolecasting (`provingkit#1307`/`#1325`), Mergecraft hosted-review
  Policy Authority locks (`[surreal_mergecraft.hosted_review]`), and Real Skills
  `[Unleashed]` (`real-skills#187`);
- delivery and closeout qualification evidence.

## Non-Goals

- Silent or automatic installation, upgrade, downgrade, or harness restart.
- Requiring external consumers to migrate into Agentworks or adopt other Works
  equipment lines.
- Implementing a client-side Agent Plugins §8 extension loader inside third-party
  harnesses.
- Resolving secret values or mutating secret providers.
- Editing external consumer repositories as part of Agentworks `#218`.
