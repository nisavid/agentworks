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
  `serverInfo.version = "0.2.0"`), cross-harness plugin manifests (portable
  Agent Plugins v1.0.0 `plugin.json`, Claude Code `.claude-plugin/plugin.json`
  and `.claude-plugin/marketplace.json`, Codex `.codex-plugin/plugin.json` and
  `.agents/plugins/marketplace.json`), documented Antigravity and Pi
  projections, and Config routing skill. The plugin packages a runtime snapshot
  and runs from any external consumer workspace without requiring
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
  harness capability grounding, and delivery closeout refresh.
- Follow-up boundaries: #218 tracks external equipment dependency declarations,
  compatibility negotiation, and install/upgrade authority; account-backed
  Codex live review is deferred awaiting regaining ChatGPT access; live
  user-home harness installations require separate operator confirmation.
- Dependency state: #147 has no live native dependency blockers. #152 and
  #156 are closed evidence slices for delivery retrofit and Codex gear-up
  validation. #180 and #181 remain open styled design and Storefront follow-ups,
  not blockers for closing the original delivery-system epic.
- #156 labels at closeout: `enhancement`, `ready-for-agent`, `depth:L3`,
  `kind:implementation`, `mode:afk-implementation`, `brief:present`,
  `dependency:unblocked`.
- Projected issue comment or PR summary: Config delivery surfaces are stocked,
  and delivery compliance is passed with repo-local Codex gear-up evidence.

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
- Full unit suite: `python3.14 -m unittest` passed with 909 tests (exit 0).
- Final closeout validation: `python3.14 tools/validate_agentworks_integrity.py --final-closeout` passed with 0 failed and 460 passed (exit 0).
- Diff hygiene: `git diff --check` passed (exit 0).
- Deferrals: account-backed Codex live review is deferred awaiting regaining ChatGPT access; live Claude Code cross-harness review is tracked before merge; user-home live harness installations require separate operator confirmation; external dependency declaration and upgrade authority belong to `#218`.

This record is durable project evidence. Raw local command logs and temporary
review scratch files are instance-scoped evidence and belong in PR summaries
only as concise conclusions.

## Ralph Review Until Clean

- Cross-Boundary Coherence Ralph Review: `Ralph Review Cycle 1` found duplicate
  validator-suite evidence in this closeout record after the concrete result was
  recorded; the duplicate placeholder is removed.
- Story Quality Ralph Review: `Ralph Review Cycle 1` found no runtime API,
  security, gear-up UX, or documentation overclaim in the stocked slice after
  the evidence correction.
- Latest clean cycle: `Ralph Review Cycle 2` found the issue projection,
  validator contract, stock record, shop card, ITP, closeout, security evidence,
  and residual limits aligned.

## Completion Decision

Completion status: complete

Delivery compliance: passed

Decision owner: Ivan D Vasin

Decision date: 2026-06-16

Rationale: #152 is delivery retrofit debt for an already published runtime
slice, and #156 records the repo-local Codex gear-up validation needed for the
passed delivery-compliance claim. #23 and #135 remain closed because this
closeout records stocked presentation and delivery-standard evidence, not new
runtime or MCP parity behavior.
