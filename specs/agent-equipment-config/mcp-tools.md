# MCP Tools: Agent Equipment Config

Status: Equipment Blueprint
Promotion state: planned

Agent Equipment Config exposes MCP parity for the safe read, authoring,
onboarding, migration-preview, and apply CLI/runtime slices through typed tool
definitions and structured tool-call results. The importable runtime source is
`tools.agent_equipment_config.mcp_tool_definitions()` for tool metadata and
`tools.agent_equipment_config.call_mcp_tool()` for direct tool dispatch. The
current standalone server is the stdio JSON-RPC wrapper at
`tools/agent_equipment_config_mcp_server.py`. It wraps those functions without
redefining Config behavior and intentionally does not add HTTP, SSE, network
access, secret resolution, config discovery, or a separate Config product
surface.

This spec describes desired behavior and the current runtime boundary. It does not implement Agent Equipment.

The plugin bundle (`plugins/agent-equipment-config/`) distributes a
byte-identical snapshot of that server (`serverInfo.version = "0.2.0"`) and the
Config engine under `plugins/agent-equipment-config/mcp/runtime/tools/`, with
synchronized `0.2.0` manifests for Codex (`.codex-plugin/plugin.json`,
`.codex-plugin/mcp.json`, and repo `.agents/plugins/marketplace.json`) and
Claude Code (`.claude-plugin/plugin.json` and repo
`.claude-plugin/marketplace.json`), plus documented projections and bundled CLI
fallback for Antigravity and Pi. Its launcher captures the caller's initial
working directory (`initial_cwd`) before any optional `os.chdir`, runs the
bundled snapshot directly in any consumer workspace without requiring
`AGENTWORKS_ROOT` (optionally changing directory when `AGENTWORKS_ROOT` or an
ancestor matches an Agentworks checkout), fails closed if any bundled file or
runtime directory is missing, symlinked, or contains unexpected entries
(including `__pycache__` or `.pyc` files), and executes only installed code
with Python `-I -S -B`, `--allowed-root <initial_cwd>`,
`--forbid-write-root <installed-plugin-root>`, and a minimal environment. That
keeps MCP local writes anchored to `initial_cwd` (never re-anchoring writes to
an optional `AGENTWORKS_ROOT` checkout) and refuses any write targeting inside
the installed plugin root (`ownership_boundary_violation`). Its `PreToolUse` guard hook (`hooks/hooks.json` for Claude
Code using `${CLAUDE_PLUGIN_ROOT}` and `--host claude-code`,
`.codex-plugin/hooks.json` for Codex using `${PLUGIN_ROOT}` and
`--host codex`, and `hooks/config_write_guard.py`) matches bare and Claude
Code plugin-scoped MCP server names. On Claude Code, it denies `config.apply`
and `migrate.config_apply` calls missing the caller intent marker
`apply_authority = "operator"`, malformed/non-UTF-8 input, boundary
whitespace, disallowed characters, or `migrate.config_apply` calls exceeding
the 8-layer (`LAYER_PRECEDENCE`) MCP guard limit (directing operators to run
`migrate config apply` through the direct bundled CLI with the full layer
set), and returns `permissionDecision: "ask"` when valid (for `config.apply`,
showing the caller-written target, the number of supplied `layer_paths`, and an
omitted-layers warning; for `migrate.config_apply`, listing every supplied
`layer_paths` entry numbered in full and warning that omitted policy layers
remain unchecked; neither shows the values that change). On Codex (and any
unidentified host), it denies
matched MCP local-write calls and routes operators to the direct bundled CLI. Refresh the snapshot with
`tools/build_agent_equipment_config_plugin.py` when canonical sources change
(keeping plugin manifests, `EQUIPMENT_VERSION` in
`tools/agent_equipment_config.py`, `SERVER_VERSION` in
`tools/agent_equipment_config_mcp_server.py`, and `inventory/equipment.toml`
`version` synchronized); repository validation enforces byte parity, clean
runtime directories, and `EQUIPMENT_VERSION` / `SERVER_VERSION` / inventory
version parity. For installs that run from a cached plugin copy
(such as GitHub marketplace installs), an existing installation adopts runtime
changes only through a plugin update or reinstall; when a marketplace is
registered from a local checkout path in Claude Code and the plugin is
installed from it, Claude Code loads the plugin files in place from that
checkout at session start rather than from a cached copy (if the `agentworks`
marketplace is already registered from GitHub, remove or re-register it first
to switch sources).

### Cross-harness packaging and deferral boundary

- **Account-backed Codex live review:** deferred (tracked in `#229`);
  non-account scratch mechanics and repository integrity checks remain
  verified.
- **Claude Code verification:** local Claude Code verification passed
  (`claude plugin validate --strict`, standalone non-Agentworks MCP launch at
  `0.2.0`, external schema fragment resolution, and `PreToolUse` guard hook).
  Signed-in model/API tests, GitHub install/update until merged,
  macOS/Windows/cloud, and Codex account-backed live review (tracked in `#229`)
  remain untested/deferred. `docs/harness-capabilities/vanilla/claude_code.toml`
  (`2.1.138`, checked `2026-05-10`) is tracked for refresh, and current
  packaging claims cite official Claude Code plugin, hook, and MCP reference
  docs directly.
- **User-home live installations:** excluded from repository changes and
  require separate operator confirmation.
- **Antigravity and Pi:** no dedicated Vanilla Harness Capability Profiles
  exist yet under `docs/harness-capabilities/vanilla/`; projections cover
  documented discovery, operator-configured stdio MCP, and bundled CLI fallback
  without claiming `PreToolUse` hook enforcement.
- **Portable root `plugin.json`:** deferred alongside Codex Agent-Plugins
  profile refresh and `#218` because upstream Codex prefers root `plugin.json`
  over `.codex-plugin/plugin.json`, hardcodes `./mcp.json`, and clears hooks
  without `extensions["com.openai"]`.
- **External dependency and upgrade authority:** owned by `#218`.

## Tool definition contract

Each Config MCP tool definition includes:

- `name`, `title`, `description`, `inputSchema`, and `outputSchema`;
- MCP `annotations` for read-only, destructive, idempotent, and open-world
  hints;
- `x-agentworks` metadata for CLI parity, read/write classification, auth
  source, side effects, approval requirements, mutation gate, and failure
  modes.

Tool-call results return an MCP-style object with text `content` and
`structuredContent`. The structured content contains the MCP operation name,
paired CLI operation, read/write classification, and the redacted runtime
result.
The direct dispatcher rejects arguments outside the published input schema and
requires every schema-required argument before invoking runtime behavior.

## Standalone stdio server

Launch the standalone server with:

```bash
python3.14 tools/agent_equipment_config_mcp_server.py [--allowed-root <dir>] [--forbid-write-root <dir>]
```

The server reads newline-delimited JSON-RPC messages from stdin and writes only
newline-delimited JSON-RPC responses to stdout. It supports MCP protocol
versions `2025-11-25` and `2025-06-18`, advertises the static tool list, and
handles `initialize`, `notifications/initialized`, `tools/list`, and
`tools/call`. Optional server-launch flags `--allowed-root <dir>` (defaulting
to resolved `Path.cwd()`) and repeatable `--forbid-write-root <dir>` anchor
write-target containment on the host/launcher side and are never exposed in MCP
tool input schemas. Absolute paths outside the server's anchored write root
remain supported for read-only MCP calls, while local writes outside that
anchored root require the bundled CLI with `--allowed-root <dir>`. Tool-call
failures are returned as MCP result objects with `isError: true`; malformed
JSON-RPC envelopes return JSON-RPC error responses such as parse-error or
invalid-request codes. Diagnostics must not be written to stdout.

## Operation map

| CLI operation | MCP tool | Read/write classification |
| --- | --- | --- |
| `config capabilities` | `config.capabilities` | read-only |
| `config resolve` | `config.resolve` | read-only |
| `config validate` | `config.validate` | read-only |
| `config diff` | `config.diff` | read-only |
| `config propose` | `config.propose` | read-only |
| `config patch` | `config.patch` | read-only policy decision |
| `create-layer` | `config.create_layer` | read-only policy decision |
| `config apply` | `config.apply` | local write |
| `onboard config` | `onboard.config` | read-only |
| `migrate config preview` | `migrate.config_preview` | read-only |
| `migrate config apply` | `migrate.config_apply` | local write |

All tools are closed-world local Config operations. They do not call networks,
resolve secret values, mutate external systems, or discover config paths. MCP
structured results use the same CLI redaction boundary for secret-reference
names and direct secret values.

## Shared inputs

Read operations that load Config accept:

- `layer_paths`: explicit authored TOML layer paths;
- `plain_handoff_paths`: explicit plain handoff TOML paths promoted as session
  overrides;
- `fragments`: built-in schema fragment names to register before validation
  (currently `issue_tracker_ops`);
- `fragment_paths`: explicit declarative schema fragment descriptor file paths
  (`.json` or `.toml`, schema `agentworks.config.schema-fragment.v1`) to
  register before validation without executing external code;
- `requested_behavior`: `advisory` or `mutation`.

Fragment-consuming read, onboarding, migration, proposal, and plan-generation
tools require at least one of `fragments` or `fragment_paths` (`anyOf`).
`config.apply` accepts optional `layer_paths` and optional `fragment_paths`
alongside its required `plan` and caller intent marker `apply_authority` inputs
so Policy Authority locks in other layers are enforced when supplied at apply
time, caller-supplied fragment descriptors for external namespaces are resolved
and validated, and any plan namespace lacking a valid registered fragment fails
closed.

`config.diff` accepts typed `before` and `after` JSON objects rather than file
paths. The CLI fallback remains `config diff --before <file> --after <file>`
for command-line evidence comparison.

## Tool specs

### `config.capabilities`

Purpose: report canonical `equipment_id` (`"agent-equipment-config"`),
synchronized SemVer `version` (`"0.2.0"`), currently implemented
`supported_contracts` (`agentworks.config.authoring-plan.v1`,
`agentworks.config.schema-fragment.v1`, and
`agentworks.equipment-capabilities.v1`), `supported_surfaces`,
`auto_install_supported`, `supported_operations`,
`read_write_classifications`, `operation_map`, and Config-specific
`config_capabilities` metadata (`builtin_fragments`, `explicit_load_only`,
`ambient_discovery_supported`, `provider_value_resolution`) without reading or
writing workspace files. See
[External Equipment Dependencies](../external-equipment-dependencies/README.md).

Input schema:

```json
{
  "type": "object",
  "properties": {},
  "additionalProperties": false
}
```

Output schema: `agentworks.equipment-capabilities.v1` object requiring generic
top-level `schema_version`, `equipment_id`, `version`, `supported_contracts`,
`supported_surfaces`, `auto_install_supported`, `supported_operations`,
`read_write_classifications`, and `operation_map` (where `cli_operation` and
`mcp_tool` are each optional per entry at the cross-equipment `v1` spec level
and both are present for Config's dual-surface parity), plus Config's
equipment-specific `config_capabilities` sub-object (`builtin_fragments`,
`explicit_load_only`, `ambient_discovery_supported`, and
`provider_value_resolution`).

Classification: read-only. MCP annotations: `readOnlyHint = true`,
`openWorldHint = false`. Auth source: none. Side effects: none. Approval
requirements: none. Ignored by `hooks/config_write_guard.py` (never treated as
a write tool).

Failure modes: input validation failure.

### `config.resolve`

Purpose: resolve effective Config with values, provenance, diagnostics, safety
status, migration previews, plain-handoff promotion evidence, and enforcement
projection.

Classification: read-only. Auth source: none. Side effects: none. Approval
requirements: none.

Failure modes: input validation failure, config parse failure, schema fragment
validation failure, schema conflict, policy diagnostic, secret boundary
violation.

### `config.validate`

Purpose: return lower-noise readiness evidence without full effective Config by
default. The report includes pass/fail status, Config Safety Status, authority
readiness, fragment readiness, diagnostics, and enforcement projection.

Classification: read-only. Auth source: none. Side effects: none. Approval
requirements: none.

Failure modes: input validation failure, config parse failure, schema fragment
validation failure, blocking validation, policy diagnostic, secret boundary
violation.

### `config.diff`

Purpose: compare two effective Config objects and report value,
secret-reference identity, diagnostic, and safety-status changes.

Classification: read-only. Auth source: none. Side effects: none. Approval
requirements: none.

Failure modes: input validation failure, malformed effective Config input.

### `onboard.config`

Purpose: produce first-run, resume, restart, or revise planning output for
Config onboarding.

Classification: read-only. Auth source: none. Side effects: none. Approval
requirements: none.

Failure modes: input validation failure, config parse failure, schema fragment
validation failure, unknown revise section, policy diagnostic.

### `migrate.config_preview`

Purpose: preview registered migrations, refusals, projected effective Config,
and audit records without rewriting sources.

Classification: read-only. Auth source: none. Side effects: none. Approval
requirements: none.

Failure modes: input validation failure, config parse failure, schema fragment
validation failure, migration refusal, policy diagnostic.

### `migrate.config_apply`

Purpose: apply registered migrations to eligible local TOML sources and return
applications, refusals, write failures, projected effective Config, and audit
records.

Classification: local write. Auth source: caller intent marker
`apply_authority` plus operator confirmation. Side effects: eligible local TOML
source rewrite. Approval requirements: explicit operator or host approval
before the mutation-capable call (`apply_authority = "operator"` is a caller
intent marker; actual write authorization comes from operator confirmation such
as Claude Code's guard hook `"ask"` prompt or direct CLI operator execution;
Codex's guard hook denies MCP local writes and routes them to the direct
bundled CLI, and MCP `migrate.config_apply` calls with more than 8
`layer_paths` also route to the direct bundled CLI with the full layer set).

Mutation gate: eligible source category, trusted provenance, write-target
containment (`.toml` under the operator-anchored root with no `..` path
segments and no symlink between the root and the target), usable projected
Config, caller intent marker `apply_authority` with operator confirmation, and
final source precondition check (normalizing `\r\n` line endings to `\n` and
refusing bare `\r`).

Failure modes: input validation failure, config parse failure, schema fragment
validation failure, missing migration apply authority, ineligible source
refusal, source precondition failure, partial local write failure.

Rollback: restore the source file from version control or the recorded diff.

## Authoring parity contract

The MCP authoring tools mirror the CLI/runtime authoring contract:

- plan-generation tools never write sources;
- every output is structured, redacted, and stable enough for machine routing;
- `config.patch` and `config.create_layer` emit reviewed plan artifacts with
  schema `agentworks.config.authoring-plan.v1`;
- `config.apply` accepts only a reviewed plan artifact, not ad hoc source
  changes;
- apply rechecks precondition fingerprints, authority, source eligibility,
  trust, ownership, schema, semantic safety, secret boundaries, and the virtual
  post-change effective Config before writing;
- apply is all-or-nothing for every supported local filesystem target;
- mutation audit output classifies artifact durability, project-truth status,
  result, refusal reasons, and rollback stance;
- secret values, provider credential material, provider mutation, separate
  secret-reference source writes, generated/cache writes, checkout-local state
  writes, session override writes, untrusted layers, and unsupported source
  categories refuse before any source change.

All authoring tools keep the current closed-world local boundary. They
do not call networks, discover config paths, resolve secrets, read provider
credential stores, mutate providers, or mutate external systems.

### Shared authoring input shapes

The MCP input schemas use typed JSON values instead of CLI `--set` strings.
Every authoring tool that accepts changes uses this shape:

```json
{
  "type": "object",
  "required": ["path", "value"],
  "properties": {
    "path": {
      "type": "string",
      "description": "Namespace-qualified Config field path such as issue_tracker_ops.mode."
    },
    "value": {
      "description": "JSON-compatible value to place at the Config field path."
    }
  },
  "additionalProperties": false
}
```

When a tool definition embeds the schemas below, this shape appears as
`$defs.authoringChange`.

`value` is schema-validated by the registered fragment. Null values, direct
secret values, secret-reference objects with embedded value payloads, and
nested provider-metadata edits refuse through stable refusal codes instead of
being normalized into a write.

Authoring inputs that load Config accept explicit `layer_paths` alongside
built-in `fragments` and/or declarative external `fragment_paths`
(`agentworks.config.schema-fragment.v1` JSON or TOML regular files). Built-in
fragment names currently expose `issue_tracker_ops`; external `fragment_paths`
register additional namespaces under closed-world validation without executing
code or allowing built-in or reserved namespace collisions. Plain handoffs
remain session overrides and are not eligible write targets.

### Shared authoring output shapes

Every authoring tool-call result follows the existing MCP wrapper shape:

```json
{
  "content": [
    {
      "type": "text",
      "text": "redacted human-readable summary"
    }
  ],
  "structuredContent": {
    "tool": "config.patch",
    "operation": "config.patch",
    "cli_operation": "config patch",
    "read_write_classification": "read-only policy decision",
    "result": {}
  }
}
```

`structuredContent.result` is the redacted runtime object that the paired CLI
would emit. Human-readable text is never the contract that apply consumes.

When a tool definition embeds the schemas below, the reviewed authoring plan
artifact appears as `$defs.authoringPlanArtifact`:

```json
{
  "type": "object",
  "required": [
    "schema",
    "operation",
    "plan_surface",
    "plan_kind",
    "source_target",
    "source_category",
    "source_identity",
    "precondition_fingerprint",
    "change_payload",
    "authority_evidence",
    "validation_result",
    "virtual_post_change_effective_config",
    "audit_preview",
    "refusal_codes",
    "durability_classification"
  ],
  "properties": {
    "schema": {"const": "agentworks.config.authoring-plan.v1"},
    "operation": {"enum": ["config patch", "create-layer"]},
    "plan_surface": {"const": "reviewed-plan"},
    "plan_kind": {"enum": ["patch-layer", "create-layer"]},
    "source_target": {"type": "string"},
    "source_category": {"type": "string"},
    "source_identity": {"type": ["object", "null"]},
    "precondition_fingerprint": {"type": ["string", "null"]},
    "change_payload": {"type": "object"},
    "authority_evidence": {"type": "object"},
    "validation_result": {"type": "object"},
    "virtual_post_change_effective_config": {"type": "object"},
    "audit_preview": {"type": "object"},
    "refusal_codes": {"type": "array", "items": {"type": "string"}},
    "durability_classification": {"type": "string"},
    "rationale": {"type": "string"}
  },
  "additionalProperties": true
}
```

### `config.propose`

Purpose: produce target-agnostic candidate Config changes, rationale, affected
namespaces and fields, possible target categories, validation errors, and
refusal codes. It does not select a source target and does not authorize a
write.

Input schema:

```json
{
  "type": "object",
  "required": ["changes"],
  "anyOf": [
    {"required": ["fragments"]},
    {"required": ["fragment_paths"]}
  ],
  "properties": {
    "fragments": {
      "type": "array",
      "items": {"type": "string"},
      "minItems": 1,
      "uniqueItems": true
    },
    "fragment_paths": {
      "type": "array",
      "items": {"type": "string", "minLength": 1},
      "minItems": 1,
      "uniqueItems": true
    },
    "changes": {
      "type": "array",
      "items": {"$ref": "#/$defs/authoringChange"},
      "minItems": 1
    },
    "rationale": {"type": "string"}
  },
  "additionalProperties": false
}
```

Output schema:

```json
{
  "type": "object",
  "required": [
    "operation",
    "plan_surface",
    "source_target",
    "affected_namespaces",
    "affected_fields",
    "possible_target_categories",
    "candidates",
    "path_errors",
    "value_errors",
    "refusal_codes"
  ],
  "properties": {
    "operation": {"const": "config propose"},
    "plan_surface": {"const": "proposal"},
    "source_target": {"type": "null"},
    "affected_namespaces": {"type": "array", "items": {"type": "string"}},
    "affected_fields": {"type": "array", "items": {"type": "string"}},
    "possible_target_categories": {
      "type": "array",
      "items": {"enum": ["committed durable config", "local-only operator config"]}
    },
    "candidates": {"type": "array", "items": {"type": "object"}},
    "path_errors": {"type": "array", "items": {"type": "object"}},
    "value_errors": {"type": "array", "items": {"type": "object"}},
    "refusal_codes": {"type": "array", "items": {"type": "string"}}
  }
}
```

Classification: read-only. MCP annotations: `readOnlyHint = true`,
`openWorldHint = false`. Destructive and idempotent hints are unnecessary for
this read-only tool.
Auth source: none. Side effects: none. Approval requirements: none. Failure
modes: MCP input validation failure, unknown fragment, schema fragment
validation failure, malformed change path, unknown schema namespace or field,
invalid value, non-deterministic duplicate paths, direct secret value,
provider credential material, or provider mutation attempt.

### `config.patch`

Purpose: select one eligible existing authored source and turn reviewed changes
into a `patch-layer` plan artifact. It reads the selected source, records a
precondition fingerprint, validates the planned source shape, builds the
virtual post-change effective Config, and emits an audit preview. It writes no
source.

Input schema:

```json
{
  "type": "object",
  "required": ["layer_paths", "source_target", "changes"],
  "anyOf": [
    {"required": ["fragments"]},
    {"required": ["fragment_paths"]}
  ],
  "properties": {
    "layer_paths": {"type": "array", "items": {"type": "string"}, "minItems": 1},
    "fragments": {"type": "array", "items": {"type": "string"}, "minItems": 1, "uniqueItems": true},
    "fragment_paths": {
      "type": "array",
      "items": {"type": "string", "minLength": 1},
      "minItems": 1,
      "uniqueItems": true
    },
    "source_target": {"type": "string"},
    "changes": {
      "type": "array",
      "items": {"$ref": "#/$defs/authoringChange"},
      "minItems": 1
    },
    "plan_authority": {"enum": ["operator"]},
    "requested_behavior": {"enum": ["advisory", "mutation"], "default": "mutation"},
    "rationale": {"type": "string"}
  },
  "additionalProperties": false
}
```

Output schema:

```json
{
  "allOf": [
    {"$ref": "#/$defs/authoringPlanArtifact"},
    {
      "type": "object",
      "properties": {
        "operation": {"const": "config patch"},
        "plan_kind": {"const": "patch-layer"}
      }
    }
  ]
}
```

Classification: read-only policy decision. MCP annotations:
`readOnlyHint = true`, `openWorldHint = false`. Destructive and idempotent
hints are unnecessary for this read-only tool. Auth source: optional per-call
`plan_authority` or configured `config_authoring_plan` Policy Authority
evidence in the supplied layers. Side effects: local source reads only.
Approval requirements: no write approval; human or harness review is required
before the emitted plan is passed to `config.apply`. Failure modes: MCP input
validation failure, config parse failure, unknown fragment, schema fragment
validation failure, target not present in explicit `layer_paths`, ineligible
source category, untrusted source, missing plan authority, safety status
blocking, planned-source validation failure, secret-boundary violation,
ownership-boundary violation, non-deterministic duplicate paths, and
unsupported source categories.

### `config.create_layer`

Purpose: create a reviewed `create-layer` plan artifact for a new eligible
authored Config layer. It verifies that the destination is an absent local
source target, builds the proposed layer payload, validates the planned source
shape, builds the virtual post-change effective Config, and emits an audit
preview. It writes no source.

Input schema:

```json
{
  "type": "object",
  "required": ["destination", "layer_name", "source_category", "changes"],
  "anyOf": [
    {"required": ["fragments"]},
    {"required": ["fragment_paths"]}
  ],
  "properties": {
    "destination": {"type": "string"},
    "layer_name": {"type": "string"},
    "source_category": {"enum": ["committed durable config", "local-only operator config"]},
    "fragments": {"type": "array", "items": {"type": "string"}, "minItems": 1, "uniqueItems": true},
    "fragment_paths": {
      "type": "array",
      "items": {"type": "string", "minLength": 1},
      "minItems": 1,
      "uniqueItems": true
    },
    "changes": {
      "type": "array",
      "items": {"$ref": "#/$defs/authoringChange"},
      "minItems": 1
    },
    "layer_paths": {
      "type": "array",
      "items": {"type": "string"},
      "description": "Existing explicit layers used only to build the virtual effective Config."
    },
    "plan_authority": {"enum": ["operator"]},
    "requested_behavior": {"enum": ["advisory", "mutation"], "default": "mutation"},
    "rationale": {"type": "string"}
  },
  "additionalProperties": false
}
```

Output schema:

```json
{
  "allOf": [
    {"$ref": "#/$defs/authoringPlanArtifact"},
    {
      "type": "object",
      "properties": {
        "operation": {"const": "create-layer"},
        "plan_kind": {"const": "create-layer"}
      }
    }
  ]
}
```

Classification: read-only policy decision. MCP annotations:
`readOnlyHint = true`, `openWorldHint = false`. Destructive and idempotent
hints are unnecessary for this read-only tool. Auth source: optional per-call
`plan_authority` or configured `config_authoring_plan` Policy Authority
evidence from supplied context layers. Side effects: local destination
existence check and optional explicit layer reads only. Approval requirements:
no write approval; human or harness review is required before the emitted plan
is passed to `config.apply`. Failure modes: MCP input validation failure,
destination already exists, unsupported destination category, unknown fragment,
schema fragment validation failure, malformed change path, missing plan
authority, ownership-boundary violation, safety status blocking, planned-source
validation failure, secret-boundary violation, provider mutation attempt,
non-deterministic duplicate paths, and unsupported source categories.

### `config.apply`

Purpose: apply one reviewed `patch-layer` or `create-layer` authoring plan
artifact after all final gates pass. It is the only MCP authoring tool that
writes Config sources.

Input schema:

```json
{
  "type": "object",
  "required": ["plan", "apply_authority"],
  "properties": {
    "plan": {
      "$ref": "#/$defs/authoringPlanArtifact",
      "description": "A reviewed agentworks.config.authoring-plan.v1 artifact."
    },
    "apply_authority": {
      "enum": ["operator"],
      "description": "Caller intent marker for local Config writes; actual write authorization comes from operator confirmation (such as the guard hook ask prompt) or direct CLI operator execution."
    },
    "layer_paths": {
      "type": "array",
      "items": {"type": "string"},
      "description": "Optional explicit authored TOML layer paths evaluated alongside the target so Policy Authority locks in other layers are enforced when supplied at apply time."
    },
    "fragment_paths": {
      "type": "array",
      "items": {"type": "string", "minLength": 1},
      "uniqueItems": true,
      "description": "Optional explicit declarative schema fragment descriptor paths required when the plan touches external namespaces."
    }
  },
  "additionalProperties": false
}
```

Output schema:

```json
{
  "type": "object",
  "required": [
    "operation",
    "plan_schema",
    "plan_kind",
    "source_target",
    "applied",
    "result",
    "refusal_codes",
    "audit_records"
  ],
  "properties": {
    "operation": {"const": "config apply"},
    "plan_schema": {"const": "agentworks.config.authoring-plan.v1"},
    "plan_kind": {"enum": ["patch-layer", "create-layer"]},
    "source_target": {"type": "string"},
    "applied": {
      "type": "boolean",
      "description": "Must equal true when result is applied and false for every other result."
    },
    "result": {"enum": ["applied", "refused", "blocked", "write-failed"]},
    "refusal_codes": {"type": "array", "items": {"type": "string"}},
    "validation_result": {"type": "object"},
    "audit_records": {"type": "array", "items": {"type": "object"}}
  },
  "allOf": [
    {
      "if": {"properties": {"result": {"const": "applied"}}},
      "then": {"properties": {"applied": {"const": true}}}
    },
    {
      "if": {"properties": {"result": {"not": {"const": "applied"}}}},
      "then": {"properties": {"applied": {"const": false}}}
    }
  ]
}
```

Classification: local write. MCP annotations: `readOnlyHint = false`,
`destructiveHint = true`, `idempotentHint = false`, `openWorldHint = false`.
Auth source: caller intent marker `apply_authority = "operator"` plus operator
confirmation. Side effects: atomic rewrite or atomic no-replace creation of one
eligible local `.toml` source when all gates pass (atomic no-replace creation
for `create-layer` requires hard-link support in the destination filesystem;
otherwise fails without writing).
Approval requirements: the MCP tool metadata requires explicit
operator/harness approval before the call because the call is mutation-capable
(`apply_authority` is a caller intent marker, not standalone operator
authority; actual write authorization comes from operator confirmation such as
Claude Code's guard hook `"ask"` prompt or direct CLI operator execution;
Codex's guard hook denies MCP local writes and routes them to the direct
bundled CLI).
Mutation gate: reviewed plan artifact schema, implemented plan kind, eligible
source category, trusted provenance, write-target containment (`.toml` under
the operator-anchored root with no `..` path segments and no symlink between
the root and the target), source ownership, caller intent marker
`apply_authority` with operator confirmation, matching precondition fingerprint
(normalizing `\r\n` line endings to `\n` and refusing bare `\r`), valid planned
source shape, usable virtual post-change effective Config across supplied
`layer_paths` for the requested behavior, secret-boundary validation,
all-or-nothing refusal handling, atomic local write (no-replace for
`create-layer`), and mutation audit emission.

Failure modes: MCP input validation failure, malformed plan artifact, schema
fragment validation failure, `unsupported_plan_kind`, missing apply authority,
source category ineligible, source untrusted, ownership boundary violation,
`source_changed`, safety status blocking, validation failure, secret-boundary
violation, provider mutation attempt, `partial_write_blocked`, and local
filesystem write failure.

Rollback: for committed durable config, revert the committed config change or
restore the recorded diff from version control. For local-only operator config,
restore the local operator file from the recorded diff or local backup. Refused
and blocked results require no rollback because no source write occurred.

## Fallback path

Agents should prefer MCP when a harness exposes these tools because the input
and output contracts are typed. Agents should fall back to the paired fluent CLI
operation when MCP is unavailable, when a human needs copyable commands, or
when command-line evidence comparison is clearer for review.
