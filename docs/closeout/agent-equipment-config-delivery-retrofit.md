# Agent Equipment Config Delivery Retrofit Closeout

Status: Equipment Epic Closeout Record

## Scope

This closeout records the delivery retrofit for Agent Equipment Config, the
Codex gear-up validation that promotes delivery compliance to passed, and the
#227 / #223 cross-harness extension (version `0.2.0`) adding declarative
external schema fragments, a decoupled workspace-aware MCP launcher, and
cross-harness plugin manifests. The stocked equipment builds on the published
runtime slice completed by #23 and MCP parity work completed by #135. This
closeout does not reopen either issue.

## Delivery Surfaces

- Stock record: [`inventory/equipment.toml`](../../inventory/equipment.toml)
  entry `agent-equipment-config`.
- Shop card:
  [`docs/equipment/shop-cards/agent-equipment-config.md`](../equipment/shop-cards/agent-equipment-config.md).
- Inspection and Test Plan:
  [`docs/equipment/inspection-test-plans/agent-equipment-config.md`](../equipment/inspection-test-plans/agent-equipment-config.md).
- Closeout record:
  `docs/closeout/agent-equipment-config-delivery-retrofit.md`.
- Advertised gear-up surfaces: Config CLI runtime
  (`tools/agent_equipment_config.py`, plus bundled CLI fallback under
  `plugins/agent-equipment-config/mcp/runtime/tools/agent_equipment_config.py`),
  stdio MCP server (`tools/agent_equipment_config_mcp_server.py`,
  `serverInfo.version = "0.2.0"`), cross-harness plugin manifests (Claude Code
  `.claude-plugin/plugin.json` and `.claude-plugin/marketplace.json`; Codex
  `.codex-plugin/plugin.json`, `.codex-plugin/mcp.json`,
  `.codex-plugin/hooks.json`, and `.agents/plugins/marketplace.json`; portable
  root `plugin.json` deferred alongside Codex Agent-Plugins alignment and
  `#218`), documented Antigravity
  and Pi projections, and Config routing skill. The plugin packages a runtime
  snapshot and runs from any external consumer workspace without requiring
  `AGENTWORKS_ROOT` (with optional Agentworks checkout discovery). Refresh
  snapshots with `tools/build_agent_equipment_config_plugin.py` before
  publication.
- Component manifest: required CLI, MCP, docs, Codex plugin, cross-harness
  plugin manifests, and Config routing skill surfaces; required Codex gear-up
  validation evidence; optional example Config layers; unavailable secret value
  resolution.

## Issue Ops Projection

- Parent issue: #147.
- Delivery retrofit issue: #152.
- Codex gear-up validation issue: #156.
- Historical completed issues: #23, #135, and #227 remain closed because their
  runtime-slice, MCP-parity, and declarative external schema-fragment work is
  complete. #223 closes cross-harness packaging, launcher decoupling, verified
  harness capability grounding, and delivery closeout refresh. Its consumer
  contract proof exercises in-repository fixtures (`rolecasting` and
  `real_skills_unleashed` under `tests/fixtures/agent_equipment_config/`),
  distinct from live external-repository adoption, which belongs to downstream
  consumer repositories after `#223` ships.
- Follow-up boundaries: #218 tracks external equipment dependency declarations,
  compatibility negotiation, and install/upgrade authority; account-backed
  Codex live review is deferred (tracked in `#229`); live
  user-home harness installations require separate operator confirmation.
- Dependency state: #147 has no live native dependency blockers. #152 and
  #156 are closed evidence slices for delivery retrofit and Codex gear-up
  validation. #180 and #181 remain open styled design and Storefront follow-ups,
  not blockers for closing the original delivery-system epic.
- #156 labels at closeout: `enhancement`, `ready-for-agent`, `depth:L3`,
  `kind:implementation`, `mode:afk-implementation`, `brief:present`,
  `dependency:unblocked`.
- Projected issue comment or PR summary: Config delivery surfaces (`0.2.0`)
  are stocked with declarative external schema fragments (`#227`), a decoupled
  workspace-aware MCP launcher, and Codex + Claude Code plugin packaging
  (`#223`), with delivery compliance passed, local Claude Code verification
  passed (`claude plugin validate --strict`, standalone non-Agentworks MCP
  launch at `0.2.0`, external schema fragment resolution, and `PreToolUse` guard
  hook), and explicit deferrals recorded for signed-in model/API tests, GitHub
  install/update until merged, macOS/Windows/cloud, account-backed Codex live
  review (tracked in `#229`), portable root `plugin.json`, Antigravity/Pi
  Vanilla profiles, user-home installs, and `#218` dependency authority.

Issue comments and PR text summarize this closeout record. They are not the
delivery authority.

## Validation and Evidence

- Inventory validation:
  `python3.14 -m unittest tests.test_validate_armory_integrity.PublishedEquipmentDeliveryValidationTests`
  passed with 40 tests.
- Armory integrity validation: `python3.14 tools/validate_armory_integrity.py`
  passed with 0 failed and 451 passed.
- Final closeout validation:
  `python3.14 tools/validate_armory_integrity.py --final-closeout` passed with
  0 failed and 452 passed.
- CLI fallback smoke:
  `python3.14 tools/agent_equipment_config.py config validate --layer templates/config/agent-equipment-config-example.toml --issue-tracker-ops --requested-behavior advisory`
  passed with `passed: true`, `safety_status: usable`, ready authority, ready
  `issue_tracker_ops` fragment, and advisory enforcement projection.
- MCP smoke:
  `python3.14 -m unittest tests.test_agent_equipment_config_mcp_server.AgentEquipmentConfigMcpServerTests.test_server_initializes_and_lists_config_tools tests.test_agent_equipment_config_mcp_server.AgentEquipmentConfigMcpServerTests.test_server_calls_read_only_config_tool`
  passed with 2 tests.
- MCP test module:
  `python3.14 -m unittest tests.test_agent_equipment_config_mcp_server`
  passed with 13 tests.
- Codex plugin test module:
  `python3.14 -m unittest tests.test_agent_equipment_config_codex_plugin`
  passed with 48 tests.
- Config runtime smoke:
  `python3.14 -m unittest tests.test_agent_equipment_config.AgentEquipmentConfigTests.test_published_config_example_loads_as_repository_policy tests.test_agent_equipment_config.AgentEquipmentConfigTests.test_cli_config_validate_outputs_lower_noise_report_and_exit_status`
  passed with 2 tests.
- Full validator suite: `python3.14 -m unittest tests.test_validate_armory_integrity`
  passed with 440 tests.
- Full unit suite: `python3.14 -m unittest` passed with 850 tests.
- Manual evidence: stock routes point to the shop card and inventory authority;
  no README or docs map replaces `inventory/equipment.toml` as the source of
  stock truth.
- Real local Codex install dogfood: not run. No explicit operator approval was
  granted for local Codex installation or plugin enablement in this
  implementation session.
- Security evidence: Codex Security diff scan covered the local patch across
  the validator, stock TOML, tests, ITP, closeout, shop card, and inventory
  projection. It found no plausible security candidates. The scan wrote
  instance-scoped markdown and HTML reports under
  `/tmp/codex-security-scans/agent-armory/local_patch_20260616T000000Z_issue156/`.
- Documentation evidence: human-facing delivery surfaces now present Config as
  passed; agent-facing always-loaded policy does not need a change because this
  stocked equipment is discoverable through the inventory, shop card, ITP,
  closeout, and routing skill.
- Diff hygiene: `git diff --check` passed.
- Residual limit: local Codex installation, marketplace install UI behavior,
  and operator-machine plugin enablement remain outside this validation without
  explicit local-environment approval.

### Cross-Harness Packaging and External Schema Fragments Update (#227 / #223, `0.2.0`)

- Runtime snapshot parity: `python3.14 tools/build_agent_equipment_config_plugin.py --check` passed (exit 0).
- Harness capability profiles: `python3.14 tools/harness_capability_profiles.py validate --json` passed (20/20 checks ok, exit 0).
- Full unit suite: `python3.14 -m unittest` passed with 927 tests (exit 0).
- Final closeout validation: `python3.14 tools/validate_agentworks_integrity.py --final-closeout` passed with 0 failed and 461 passed (exit 0).
- Security closeout evidence: narrower security analysis recorded in
  [`docs/closeout/agent-equipment-config-codex-plugin-security.md`](agent-equipment-config-codex-plugin-security.md)
  (full-AST closed-world launcher/guard validation, `SERVER_VERSION` AST parity,
  closed-world manifest allowlists, forbidden root `.mcp.json`/`plugin.json`
  guards, symlink-escape and hostile-consumer-shadow subprocess tests, and
  plugin-scoped Claude Code `PreToolUse` guard coverage) while account-backed
  Codex Security scanning is deferred (tracked in `#229`).
- Documentation closeout evidence: updated `README.md`, `docs/README.md`,
  `docs/equipment/inventory.md`, `docs/equipment/agent-equipment-config.md`,
  `docs/equipment/agent-equipment-config-integration.md`,
  `docs/equipment/shop-cards/agent-equipment-config.md`,
  `docs/equipment/inspection-test-plans/agent-equipment-config.md`,
  `specs/agent-equipment-config/{README,mcp-tools,security-control-classification}.md`,
  `plugins/agent-equipment-config/README.md`, and
  `plugins/agent-equipment-config/skills/agent-equipment-config/SKILL.md` for
  cross-harness packaging, explicit deferrals, and accurate provenance.
- Diff hygiene: `git diff --check` passed (exit 0).
- Local Claude Code verification: passed (`claude plugin validate --strict`,
  standalone non-Agentworks MCP launch at `0.2.0`, external schema fragment
  resolution, and `PreToolUse` guard hook).
- Deferrals: signed-in model/API tests, GitHub install/update until merged,
  macOS/Windows/cloud, and account-backed Codex live review (tracked in `#229`)
  remain untested/deferred; `claude_code.toml` refresh is tracked for
  follow-up; portable root `plugin.json` is deferred alongside Codex
  Agent-Plugins alignment and `#218`; Antigravity and Pi lack dedicated Vanilla
  Harness Capability Profiles; user-home live harness installations require
  separate operator confirmation; external dependency declaration and upgrade
  authority belong to `#218`.

This record is durable project evidence. Raw local command logs and temporary
review scratch files are instance-scoped evidence and belong in PR summaries
only as concise conclusions.

## Ralph Review Until Clean

- Historical `#152`/`#156` cycles: `Ralph Review Cycle 1` removed duplicate
  validator-suite evidence; `Ralph Review Cycle 2` verified alignment of the
  original Codex delivery retrofit.
- `#223` multi-axis review cycle (intent, runtime, structure): caught and
  resolved Claude Code plugin-scoped `PreToolUse` server-name matching, moved
  Codex's direct MCP map to `.codex-plugin/mcp.json` out of Claude Code's root
  `.mcp.json` auto-discovery slot, deferred portable root `plugin.json` to
  avoid hijacking Codex manifest discovery, closed `.claude-plugin/marketplace.json`
  and `.claude-plugin/plugin.json` key/type validation, added AST-based
  `SERVER_VERSION` parity, hardened launcher `expanduser`/non-UTF-8/interpreter
  resolution, and aligned specs, provenance, security closeout, epic closeout,
  and orientation docs.

## Completion Decision

Completion status: complete

Delivery compliance: passed

Decision owner: Ivan D Vasin

Decision date: 2026-12-31

Rationale: #152 and #156 established the stocked delivery baseline for the
published runtime slice (#23, #135). #227 and #223 extend that stocked slice to
version `0.2.0` with declarative external schema fragments, a workspace-aware
decoupled MCP launcher, and Codex + Claude Code cross-harness packaging with
verified closed-world validation, documented Antigravity and Pi projections,
and explicit deferrals for unavailable or follow-up surfaces.
