# Stocked Equipment Inventory

This page is the human-facing view of current Works stock. It is a checked
projection of the canonical inventory, not a separate source of stock truth.

## Stock Authority

The canonical stock authority is
[`inventory/equipment.toml`](../../inventory/equipment.toml). The stock
inventory uses schema `agentworks.equipment-stock.v1`.

## Stock Records

- `agent-equipment-config` - Agent Equipment Config - `passed` -
  [shop card](shop-cards/agent-equipment-config.md) -
  [ITP](inspection-test-plans/agent-equipment-config.md)

## Shop Cards

Equipment Shop Cards live in the [shop-card index](shop-cards/README.md).
Stock records reference cards from `inventory/equipment.toml`.

## Inspection and Test Plans

Equipment Inspection and Test Plans live in the
[ITP index](inspection-test-plans/README.md). Stock records reference ITPs from
`inventory/equipment.toml`.

## Gear-Up Paths

[Agent Equipment Config](agent-equipment-config.md) is available now as a
published runtime and cross-harness plugin surface (version `0.2.0`, with Codex
and Claude Code manifests; portable root `plugin.json` is deferred alongside
Codex Agent-Plugins alignment and `#218`), and the
[Config integration guide](agent-equipment-config-integration.md) shows how
Smiths, Wielders, and Outfitters connect that runtime to equipment and harness
surfaces.

Config has a stocked inventory record and
[shop card](shop-cards/agent-equipment-config.md). Its delivery compliance is
passed with repo-local Codex and cross-harness validation evidence (and
explicit deferrals) in the linked ITP.
