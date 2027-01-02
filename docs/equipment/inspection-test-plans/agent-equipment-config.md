# Equipment Inspection and Test Plan: Agent Equipment Config

Status: Equipment Inspection and Test Plan

## Scope

This ITP covers the Agent Equipment Config delivery retrofit for #152, the
Codex gear-up validation for #156, and the cross-harness packaging, decoupled
launcher, and declarative external schema-fragment extension delivered by #227
and #223 (synchronized version `0.2.0`). The stocked slice is the published
Config runtime, its MCP parity surface, and the repo-owned cross-harness plugin
bundle.

## Subject Under Inspection

- Stock record: [`inventory/equipment.toml`](../../../inventory/equipment.toml)
  entry `agent-equipment-config`.
- Shop card:
  [`docs/equipment/shop-cards/agent-equipment-config.md`](../shop-cards/agent-equipment-config.md).
- Closeout record:
  [`docs/closeout/agent-equipment-config-delivery-retrofit.md`](../../closeout/agent-equipment-config-delivery-retrofit.md).
- Runtime guide:
  [`docs/equipment/agent-equipment-config.md`](../agent-equipment-config.md).
- Integration guide:
  [`docs/equipment/agent-equipment-config-integration.md`](../agent-equipment-config-integration.md).
- Runtime source:
  [`tools/agent_equipment_config.py`](../../../tools/agent_equipment_config.py).
- MCP wrapper:
  [`tools/agent_equipment_config_mcp_server.py`](../../../tools/agent_equipment_config_mcp_server.py).
- Cross-harness plugin bundle:
  [`plugins/agent-equipment-config/`](../../../plugins/agent-equipment-config/)
  (`.claude-plugin/plugin.json`, `.codex-plugin/plugin.json`,
  `.codex-plugin/mcp.json`, `.codex-plugin/hooks.json`,
  `mcp/agent_equipment_config_launcher.py`, `hooks/hooks.json`,
  `hooks/config_write_guard.py`, `skills/agent-equipment-config/SKILL.md`).
- Repo marketplaces:
  [`.agents/plugins/marketplace.json`](../../../.agents/plugins/marketplace.json)
  (Codex) and
  [`.claude-plugin/marketplace.json`](../../../.claude-plugin/marketplace.json)
  (Claude Code).
- Security closeout:
  [`docs/closeout/agent-equipment-config-codex-plugin-security.md`](../../closeout/agent-equipment-config-codex-plugin-security.md).

## Inspection Checklist

- The stock record uses schema `agentworks.equipment-stock.v1`.
- The stock record keeps `promotion_state = "published"` and
  `delivery_compliance = "passed"`.
- The stock record links this ITP, the shop card, and the closeout record.
- Required components have inspectable repository paths.
- Optional components have inspectable repository paths.
- The Codex gear-up validation component is required and links this ITP plus
  the closeout record as inspectable evidence.
- Unavailable components explain why they are outside the stocked slice.
- The Codex plugin manifest points to bundled skills, MCP config, and hooks
  with plugin-root-confined paths.
- The Codex bundled MCP config (`.codex-plugin/mcp.json`) stays out of Claude
  Code's root `.mcp.json` auto-discovery slot, uses the local launcher, passes
  through only `AGENTWORKS_ROOT`, uses Python `-I -S`, and keeps prompt
  approval for local-write tools.
- The plugin-local launcher runs its bundled runtime snapshot directly from any
  external non-Agentworks consumer workspace without requiring
  `AGENTWORKS_ROOT`. When `AGENTWORKS_ROOT` or an ancestor directory matches
  the server, inventory, and `agentworks` marketplace markers, it changes
  directory to that checkout for relative Config paths; otherwise it stays in
  the caller's working directory. Invalid `AGENTWORKS_ROOT` values (including
  unexpandable `~user` strings) and malformed or non-UTF-8 marketplace files
  are ignored cleanly. Before `os.execve`, it verifies that `mcp/runtime/` and
  `mcp/runtime/tools/` contain only the expected regular, non-symlink bundle
  files under `mcp/` (rejecting `__pycache__`, `.pyc`, or extra entries),
  resolves an executable Python interpreter path (failing closed if
  unavailable), and executes only the installed runtime snapshot with `-I -S -B`
  and a minimal environment. Missing, extra, or symlinked bundles fail closed;
  consumer or checkout Python files cannot execute.
- The Claude Code manifest (`.claude-plugin/plugin.json`), Codex manifest
  (`.codex-plugin/plugin.json`), and standalone/bundled MCP server
  (`SERVER_VERSION` verified by AST without execution) all declare synchronized
  version `0.2.0`. Portable root `plugin.json` is explicitly deferred alongside
  Codex Agent-Plugins alignment and `#218`, and the validator rejects stray
  root `.mcp.json` or `plugin.json` files.
- The `PreToolUse` guard hook uses one hook file per harness
  (`hooks/hooks.json` with `${CLAUDE_PLUGIN_ROOT}` and `--host claude-code` for
  Claude Code, `.codex-plugin/hooks.json` with `${PLUGIN_ROOT}` and
  `--host codex` for Codex), matches both bare and Claude Code plugin-scoped
  MCP server names
  (`mcp__plugin_agent-equipment-config_agent-equipment-config__...`), ignores
  unrelated and lookalike tools, denies Config local-write MCP calls missing the
  caller intent marker `apply_authority = "operator"`, malformed/non-UTF-8
  input, boundary whitespace, disallowed characters, or `migrate.config_apply`
  calls exceeding the 8-layer (`LAYER_PRECEDENCE`) MCP guard limit, returns
  `"ask"` on Claude Code when valid (showing the caller-written target, the
  number of supplied `layer_paths`, and an omitted-layers warning for
  `config.apply`, or listing the supplied `layer_paths` numbered in full with
  an omitted-layers warning for `migrate.config_apply`; neither shows the
  values that change), and denies MCP local writes on Codex (and any
  unidentified host) with guidance to use the direct bundled CLI.
- External declarative schema fragments (`agentworks.config.schema-fragment.v1`)
  from `#227` resolve and validate over stdio JSON-RPC through the decoupled
  launcher from an external temporary consumer workspace (proved using
  in-repository consumer-contract fixtures for `rolecasting` and
  `real_skills_unleashed` under `tests/fixtures/agent_equipment_config/`,
  distinct from live external-repository adoption in downstream consumer
  repositories after `#223` ships).
- Harness-specific claims for Codex (`0.139.0`) are grounded in
  `docs/harness-capabilities/vanilla/codex.toml`; Claude Code packaging claims
  are grounded in official Claude Code plugin, hook, and MCP reference docs
  (with `docs/harness-capabilities/vanilla/claude_code.toml` `2.1.138`, checked
  `2026-05-10`, explicitly noted as unrefreshed and tracked for follow-up);
  Antigravity and Pi (`1.10.0`) projections explicitly note the absence of
  dedicated Vanilla Harness Capability Profiles and do not claim
  `hooks/hooks.json` execution.
- The routing skill is thin and links to the runtime guide, integration guide,
  and MCP tool spec instead of duplicating their contracts.
- Repo-local CLI fallback validation passes through
  `tools/agent_equipment_config.py config validate`.
- Repo-local stdio MCP validation reaches initialize, `tools/list`, and a
  read-only Config tool call through the standalone server.
- Real local Codex install dogfood is not run unless the operator grants
  explicit approval for local Codex mutation.
- README and docs routes point to the shop card or stock inventory without
  replacing `inventory/equipment.toml` as the stock authority.
- The closeout record explains why #23 and #135 remain closed and why #152 is
  delivery retrofit debt.

## Test Plan

- Run the published-equipment delivery regression tests:

  ```bash
  python3.14 -m unittest tests.test_validate_agentworks_integrity.PublishedEquipmentDeliveryValidationTests
  ```

- Run the Codex plugin contract, launcher, hook, and routing skill tests:

  ```bash
  python3.14 -m unittest tests.test_agent_equipment_config_codex_plugin
  ```

- Run Works integrity validation:

  ```bash
  python3.14 tools/validate_agentworks_integrity.py
  ```

- Run final closeout validation before treating the story as merge-ready:

  ```bash
  python3.14 tools/validate_agentworks_integrity.py --final-closeout
  ```

- Run Config runtime and MCP parity smoke checks:

  ```bash
  python3.14 tools/agent_equipment_config.py config validate \
    --layer templates/config/agent-equipment-config-example.toml \
    --issue-tracker-ops \
    --requested-behavior advisory
  python3.14 -m unittest \
    tests.test_agent_equipment_config_mcp_server.AgentEquipmentConfigMcpServerTests.test_server_initializes_and_lists_config_tools \
    tests.test_agent_equipment_config_mcp_server.AgentEquipmentConfigMcpServerTests.test_server_calls_read_only_config_tool
  ```

The Codex plugin launcher executes a packaged snapshot of the canonical MCP
server and Config engine. The plugin tests copy an installation before changing
checkout code, then check initialization, tool listing, relative Config paths,
ancestor discovery, symlink aliases, and refusal when a bundle file is missing.
The integrity validator rejects stale snapshots, symlinked bundle paths, and
extra entries—including `__pycache__` directories and `.pyc` files—in either
runtime directory (and `--final-closeout` rejects any bytecode cache under
`plugins/agent-equipment-config/`). Builder checks enforce the same entry set
without bytecode-cache exemptions.

## Validation Evidence

These results record the delivery retrofit before the Agentworks identity
change. [PR #217](https://github.com/nisavid/agentworks/pull/217) carries the
separate verification for the renamed identifiers and validator.

- `python3.14 -m unittest tests.test_validate_armory_integrity.PublishedEquipmentDeliveryValidationTests`:
  passed with 40 tests.
- `python3.14 -m unittest tests.test_agent_equipment_config_codex_plugin`:
  passed with 48 tests.
- `python3.14 -m unittest tests.test_agent_equipment_config_mcp_server`:
  passed with 13 tests.
- `python3.14 tools/agent_equipment_config.py config validate --layer templates/config/agent-equipment-config-example.toml --issue-tracker-ops --requested-behavior advisory`:
  passed with `passed: true`, `safety_status: usable`, ready authority, ready
  `issue_tracker_ops` fragment, and advisory enforcement projection.
- `python3.14 -m unittest tests.test_agent_equipment_config_mcp_server.AgentEquipmentConfigMcpServerTests.test_server_initializes_and_lists_config_tools tests.test_agent_equipment_config_mcp_server.AgentEquipmentConfigMcpServerTests.test_server_calls_read_only_config_tool`:
  passed with 2 tests.
- `python3.14 -m unittest tests.test_agent_equipment_config.AgentEquipmentConfigTests.test_published_config_example_loads_as_repository_policy tests.test_agent_equipment_config.AgentEquipmentConfigTests.test_cli_config_validate_outputs_lower_noise_report_and_exit_status`:
  passed with 2 tests.
- `python3.14 -m unittest tests.test_validate_armory_integrity`: passed with
  440 tests.
- `python3.14 -m unittest`: passed with 850 tests.
- `python3.14 tools/validate_armory_integrity.py`: passed with 0 failed and
  451 passed.
- `python3.14 tools/validate_armory_integrity.py --final-closeout`: passed
  with 0 failed and 452 passed.
- `git diff --check`: passed.
- Real local Codex install dogfood: not run. No explicit operator approval was
  granted for local Codex installation or plugin enablement in this
  implementation session.
- Codex Security diff scan: completed for the local patch across the validator,
  stock TOML, tests, ITP, closeout, shop card, and inventory projection with no
  plausible security candidates.

### Cross-Harness Packaging and External Schema Fragments Extension (#227 / #223, `0.2.0`)

- `python3.14 tools/build_agent_equipment_config_plugin.py --check`: passed (exit 0).
- `python3.14 tools/harness_capability_profiles.py validate --json`: passed (20/20 checks ok, exit 0).
- `python3.14 -m unittest`: passed with 927 tests (exit 0), including external non-Agentworks consumer workspace stdio JSON-RPC tests for `rolecasting` and `real_skills_unleashed` fragments, symlink-escape refusal tests, write-target containment and atomic no-replace `create-layer` tests (including trailing-slash, NUL-byte, symlink, and `--allowed-root` / `--forbid-write-root` launcher anchoring checks), `config.apply` apply-time `layer_paths` policy-lock tests, launcher robustness tests (`~user` env root, non-UTF-8 marketplace, empty `sys.executable`, bare `python3.14` with empty env), Claude Code `${CLAUDE_PLUGIN_ROOT}` and Codex `${PLUGIN_ROOT}` per-harness hook and fail-closed `PreToolUse` guard tests, whole-plugin-tree bytecode rejection checks, forbidden root `.mcp.json`/`plugin.json` checks, `SERVER_VERSION` AST parity checks, and closed-world `.claude-plugin/` manifest/marketplace validation tests.
- `python3.14 tools/validate_agentworks_integrity.py --final-closeout`: passed with 0 failed and 461 passed (exit 0).
- `git diff --check`: passed (exit 0).

## Residual Limits

- The repo-local path proves the stock record, shop card, plugin source, MCP
  server, routing skill, CLI fallback, and ITP evidence are internally
  consistent.
- Local Codex installation, marketplace install UI behavior, and operator
  machine plugin enablement remain outside this validation because they require
  explicit operator confirmation before mutating user harness homes.
- Account-backed Codex live review is deferred (tracked in `#229`);
  non-account isolated scratch mechanics and validator checks remain in scope
  and verified.
- Local Claude Code verification passed (`claude plugin validate --strict`,
  standalone non-Agentworks MCP launch at `0.2.0`, external schema fragment
  resolution, and `PreToolUse` guard hook). Signed-in model/API tests, GitHub
  install/update until merged, macOS/Windows/cloud, and Codex account-backed
  live review (tracked in `#229`) remain untested/deferred;
  `docs/harness-capabilities/vanilla/claude_code.toml` (`2.1.138`, checked
  `2026-05-10`) is tracked for refresh in follow-up work.
- Portable root `plugin.json` is deferred alongside Codex Agent-Plugins profile
  refresh and `#218` because upstream Codex prefers root `plugin.json` over
  `.codex-plugin/plugin.json`, hardcodes `./mcp.json`, and clears hooks without
  `extensions["com.openai"]`.
- Antigravity and Pi do not yet have dedicated Vanilla Harness Capability
  Profiles under `docs/harness-capabilities/vanilla/`; claims for those
  harnesses remain scoped to verified skill layout, local Pi CLI help
  (`1.10.0`), operator-configured stdio MCP, and bundled CLI fallback.

## Evidence Requirements

- Test output for the published-equipment delivery regression test class.
- Test output for the Codex plugin contract test module.
- Works integrity validation output.
- Final closeout validation output.
- Security review result for the changed docs, TOML, and test surfaces.
- Documentation review result covering human-facing and agent-facing routing.
- Ralph Review Until Clean cycles for Cross-Boundary Coherence and Story
  Quality.

## Completion Decision

Completion status: complete

Delivery compliance: passed
