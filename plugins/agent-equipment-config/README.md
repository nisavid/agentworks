# Agent Equipment Config Plugin

This plugin (`agent-equipment-config`, version `0.2.0`) equips coding-agent
harnesses with the Agent Equipment Config routing skill, a self-contained stdio
MCP runtime and launcher, and a `PreToolUse` guard hook for Config local-write
MCP tools.

## Packaging Surfaces

One plugin tree (`plugins/agent-equipment-config/`) serves multiple harnesses:

| Surface | Manifest / Wiring | Verified basis and boundaries |
| --- | --- | --- |
| Claude Code | `.claude-plugin/marketplace.json` + `plugins/agent-equipment-config/.claude-plugin/plugin.json` (inline `mcpServers` using `${CLAUDE_PLUGIN_ROOT}` and `-I -S`), auto-discovered `skills/` and `hooks/hooks.json` | Grounded in official Claude Code plugin, hook, and MCP reference docs (`code.claude.com/docs/en/plugins-reference`, `code.claude.com/docs/en/hooks`, `code.claude.com/docs/en/mcp`). Note: `docs/harness-capabilities/vanilla/claude_code.toml` (`2.1.138`, checked `2026-05-10`) has not been refreshed yet and is tracked for follow-up. Omits default `hooks` and `skills` keys in `.claude-plugin/plugin.json` so Claude Code auto-discovers them without duplicate-hook errors; keeps Codex's dialect MCP map out of root `.mcp.json`. Local Claude Code verification passed (`claude plugin validate --strict`, standalone non-Agentworks MCP launch at `0.2.0`, external schema fragment resolution, and `PreToolUse` guard hook); signed-in model/API tests, GitHub install/update until merged, macOS/Windows/cloud, and Codex account-backed live review (tracked in `#229`) remain untested/deferred, and user-home installation requires separate operator confirmation. |
| Codex | `.agents/plugins/marketplace.json` + `plugins/agent-equipment-config/.codex-plugin/plugin.json` + `.codex-plugin/mcp.json` direct server map + `.codex-plugin/hooks.json` | Grounded in `docs/harness-capabilities/vanilla/codex.toml` (`0.139.0`). `.codex-plugin/mcp.json` keeps the locally verified direct server map, `cwd: "."`, `-I -S`, `env_vars: ["AGENTWORKS_ROOT"]`, and prompt approval overrides without occupying Claude Code's root `.mcp.json` auto-discovery slot, and `.codex-plugin/hooks.json` wires Codex's `${PLUGIN_ROOT}` guard command separately from Claude Code's `hooks/hooks.json`. Account-backed Codex live review is deferred (tracked in `#229`); non-account scratch mechanics and integrity checks remain verified. |
| Antigravity | `skills/agent-equipment-config/SKILL.md`; operator-configured stdio MCP or bundled CLI fallback | No dedicated Vanilla Harness Capability Profile exists yet in `docs/harness-capabilities/vanilla/`. Wire MCP via an operator-managed server entry running `python3.14 -I -S <installed-plugin-root>/mcp/agent_equipment_config_launcher.py`, or use the bundled CLI fallback. Does not claim `hooks/hooks.json` execution. |
| Pi | `--skill <installed-plugin-root>/skills/agent-equipment-config` (or `pi install <source> [-l]`), `pi mcp add`, or bundled CLI fallback | No dedicated Vanilla Harness Capability Profile exists yet in `docs/harness-capabilities/vanilla/`; projection is grounded in local `pi 1.10.0` CLI help. Register stdio MCP in a trusted project with `pi mcp add agent-equipment-config -l -- python3.14 -I -S <installed-plugin-root>/mcp/agent_equipment_config_launcher.py`, or use the bundled CLI fallback under `--no-mcp`. Does not claim `hooks/hooks.json` execution. |
| Portable Agent Plugins root `plugin.json` | Deferred (not shipped in `0.2.0`) | Deferred alongside Codex Agent-Plugins profile refresh and `#218`: upstream Codex prefers a root `plugin.json` over `.codex-plugin/plugin.json`, hardcodes `./mcp.json`, and clears hooks without `extensions["com.openai"]`, which would break Codex MCP and hook discovery if shipped prematurely. |

Do not copy secrets into plugin files. Live installation into user harness
homes requires separate operator confirmation outside repository changes.

## Claude Code Installation and Prerequisites

**Prerequisite:** `python3.14` must be installed and available on `PATH` before
starting Claude Code with this plugin. Both the MCP launcher and the
`PreToolUse` write-guard hook invoke `python3.14`. If `python3.14` is missing
or the MCP server fails to start, Claude Code skips reconnecting to the failed
MCP server for 15 minutes after a connection failure.

Install from the GitHub marketplace (runs from Claude Code's cached plugin
copy):

```bash
claude plugin marketplace add nisavid/agentworks
claude plugin install agent-equipment-config@agentworks
```

Update an existing cached install after a new plugin version is published:

```bash
claude plugin marketplace update agentworks
claude plugin update agent-equipment-config@agentworks
```

For local plugin development against a checkout, register the checkout path and
install the plugin so Claude Code loads the plugin files in place from that
checkout at session start rather than from a cached copy (if the `agentworks`
marketplace is already registered from GitHub, remove or re-register it first
to switch sources):

```bash
claude plugin marketplace add <local-checkout-path>
claude plugin install agent-equipment-config@agentworks
```

## MCP Runtime and Workspace-Aware Launcher

The launcher (`./mcp/agent_equipment_config_launcher.py`) runs with Python
isolation flags `-I -S` and starts the self-contained runtime snapshot bundled
under `mcp/runtime/tools/` (`__init__.py`, `agent_equipment_config.py`, and
`agent_equipment_config_mcp_server.py`, reporting `serverInfo.version = "0.2.0"`).

- **Any external consumer workspace works without `AGENTWORKS_ROOT`:** when
  neither `AGENTWORKS_ROOT` nor the current working directory's ancestors
  resolve to a marked Agentworks checkout, the launcher keeps the caller's
  current working directory and executes the bundled MCP server directly.
- **Optional Agentworks checkout resolution:** when `AGENTWORKS_ROOT` or an
  ancestor directory matches the Agentworks checkout markers
  (`tools/agent_equipment_config_mcp_server.py`, `inventory/equipment.toml`,
  and `.agents/plugins/marketplace.json`), the launcher changes directory to
  that checkout for relative Config paths. Invalid `AGENTWORKS_ROOT` values
  (including unexpandable `~user` strings) and malformed or non-UTF-8
  marketplace files are safely ignored.
- **Closed-world code isolation and write anchoring:** consumer workspace files
  and canonical `tools/` checkout files outside the plugin bundle never supply
  executable Python code. The launcher captures the caller's initial working
  directory (`initial_cwd`) before any optional `os.chdir` to an Agentworks
  checkout, validates that `mcp/runtime/` and `mcp/runtime/tools/` contain only
  the expected regular, non-symlink bundle files under `mcp/` (failing closed on
  extra entries, `__pycache__`, or `.pyc` files), resolves an executable Python
  interpreter path (failing closed if unavailable), and calls `os.execve` with
  `-I -S -B`, `--allowed-root <initial_cwd>`,
  `--forbid-write-root <installed-plugin-root>`, and a minimal environment
  (`{}` when `AGENTWORKS_ROOT` is unset; `AGENTWORKS_ROOT` only when set).
  Optional `AGENTWORKS_ROOT` checkout discovery never re-anchors writes to the
  Agentworks checkout, and writes targeting inside the installed plugin root
  always fail closed (`ownership_boundary_violation`, including when Codex runs
  with `cwd: "."`). Missing, extra, or symlinked runtime files fail closed with
  exit code `2`.

When the canonical Config engine or server changes, bump the synchronized
plugin version across the plugin manifests
(`.claude-plugin/plugin.json` and `.codex-plugin/plugin.json`), runtime
`EQUIPMENT_VERSION` (`tools/agent_equipment_config.py`), MCP `SERVER_VERSION`
(`tools/agent_equipment_config_mcp_server.py`), and `inventory/equipment.toml`
`version` so `claude plugin update` installs the new build rather than
reporting the plugin as already current, then refresh and verify the snapshot
before publishing:

```bash
python3.14 tools/build_agent_equipment_config_plugin.py
python3.14 tools/build_agent_equipment_config_plugin.py --check
```

Repository validation requires byte parity with the canonical sources, checks
`EQUIPMENT_VERSION`, `SERVER_VERSION`, and `inventory/equipment.toml` version
parity against the manifest version (`0.2.0`), and rejects
extra entries—including `__pycache__` directories and `.pyc` files—in both
runtime directories (the launcher passes `-B` so running the plugin never writes
bytecode caches under `mcp/runtime/`). For installs that run from a cached
plugin copy (such as GitHub marketplace installs), switching branches or editing
a checkout does not change the installed plugin's code—bump the version, refresh
the snapshot, and update or reinstall the plugin to adopt changes. By contrast,
when a marketplace is registered from a local checkout path in Claude Code and
the plugin is installed from it, Claude Code loads the plugin files in place
from that checkout at session start rather than from a cached copy (if the
`agentworks` marketplace is already registered from GitHub, remove or
re-register it first to switch sources).

## Caller-Side Layer, Fragment, and CLI Fallback Conventions

The core Config engine stays 100% explicit-load. Callers and harnesses supply:

- **Committed durable config:** repository-owned policy layer (for example,
  `config/agent-equipment.toml`).
- **Local-only operator config:** machine-local operator file (for example,
  under `$XDG_CONFIG_HOME/agent-equipment/`), never committed as project truth.
- **Session override / plain handoff:** per-session layer or plain handoff used
  when shared Config is absent or narrowed for one session.
- **Declarative schema fragments:** built-in `fragments` (`["issue_tracker_ops"]`)
  and/or explicit `fragment_paths`—`.json` or `.toml` descriptors conforming to
  `agentworks.config.schema-fragment.v1` (see
  [specs/agent-equipment-config/README.md](https://github.com/nisavid/agentworks/blob/main/specs/agent-equipment-config/README.md)).
  MCP collapses fragment-load errors to `invalid schema fragment`; when
  debugging a malformed fragment, run the bundled CLI below to get detailed
  file and field diagnostics.
- **Workspace-relative vs. absolute paths and write anchoring:**
  workspace-relative `layer_paths` and `fragment_paths` resolve when the MCP
  server inherits the consumer workspace `cwd` (Pi, Antigravity, standalone
  server, or a Claude Code session whose working directory has not changed),
  `AGENTWORKS_ROOT` is not exported to a marked Agentworks checkout, and the
  workspace is not nested inside a marked Agentworks checkout ancestor. In
  Claude Code, the MCP server starts once in the initial session directory: when
  a session later enters a worktree (`EnterWorktree`) or runs a
  worktree-isolated subagent, workspace-relative paths still resolve against the
  original checkout rather than the worktree (a write can land in the original
  checkout and report success; starting with `claude --worktree <name>` is fine
  because the server starts inside the worktree). Pass **absolute paths** in
  Claude Code—especially after entering a worktree mid-session or in
  worktree-isolated subagents—as well as when `AGENTWORKS_ROOT` is set to a
  marked Agentworks checkout, inside an Agentworks checkout ancestor, or when a
  host launches MCP from a plugin cache directory without changing `cwd` (such
  as Codex `.codex-plugin/mcp.json` outside an Agentworks checkout). Local
  writes default to anchoring under resolved `Path.cwd()` (or the launcher's
  captured `initial_cwd`), forbid writes inside the installed plugin root, and
  expose no MCP caller override: absolute paths outside the MCP server's
  anchored root work for read-only MCP calls, while local writes outside that
  root require the bundled CLI with `--allowed-root <dir>`.

Minimal `agentworks.config.schema-fragment.v1` example (`.json`):

```json
{
  "schema_version": "agentworks.config.schema-fragment.v1",
  "namespace": "my_equipment",
  "version": 1,
  "description": "Example declarative schema fragment.",
  "fields": {
    "mode": {
      "type": "string",
      "required": true,
      "enum": ["dry-run", "execute"],
      "description": "Execution mode."
    },
    "api_token": {
      "type": "object",
      "required": false,
      "secret_reference": true,
      "description": "Provider-owned secret reference."
    }
  }
}
```

When MCP is unavailable or disabled, invoke the bundled CLI directly from any
workspace:

```bash
python3.14 -I -S <installed-plugin-root>/mcp/runtime/tools/agent_equipment_config.py \
  config validate \
  --layer <repo-policy.toml> \
  --schema-fragment <fragment.json> \
  --requested-behavior advisory
```

Use read-only `config.capabilities` (MCP) or `config capabilities` (bundled
CLI) to inspect canonical `equipment_id`, synchronized `version` (`0.2.0`),
`supported_contracts`, and operation classifications without reading or writing
workspace files. The external equipment dependency contract
(`agentworks.equipment-dependency.v1`) and non-mutating install, upgrade, and
rollback authority live in
`specs/external-equipment-dependencies/README.md` (`#218`).

## Hook Trust

Each supported hook harness loads its own `PreToolUse` command file so each
environment resolves only its own root variable and passes its explicit
`--host` flag:

- Claude Code auto-discovers `hooks/hooks.json`, invoking
  `python3.14 -I -S -B "${CLAUDE_PLUGIN_ROOT}/hooks/config_write_guard.py" --host claude-code`
  inside a 5-second command timeout wrapper (`|| exit 2`) where the `timeout`
  command exists (otherwise only the guard's own alarm applies), with a
  10-second hook timeout.
- Codex loads `.codex-plugin/hooks.json` (via `.codex-plugin/plugin.json`),
  invoking `python3.14 -I -S -B "${PLUGIN_ROOT}/hooks/config_write_guard.py" --host codex`
  inside a 5-second command timeout wrapper (`|| exit 2`) where the `timeout`
  command exists (otherwise only the guard's own alarm applies), with a
  10-second hook timeout.

The isolation flags exclude ambient import paths, site startup code, and
bytecode cache writes, and the quoted path is safe for plugin cache paths
containing whitespace. Both hook matchers and `config_write_guard.py` match
bare MCP server names (`mcp__agent-equipment-config__...`) and Claude Code
plugin-scoped MCP server names
(`mcp__plugin_agent-equipment-config_agent-equipment-config__...`). The guard
ignores unrelated MCP tools and fails closed with `permissionDecision: "deny"`
on invalid input, over-length targets (`> 200` characters), leading or trailing
whitespace, non-printable characters or characters in Unicode general
categories `Cc`, `Cf`, `Cs`, `Co`, or `Cn` (control, format, surrogate,
private-use, and unassigned characters), `migrate.config_apply` calls exceeding
the 8-layer (`LAYER_PRECEDENCE`) MCP guard limit (directing operators to run
`migrate config apply` through the direct bundled CLI with the full layer set),
or whenever `apply_authority = "operator"` is absent. Missing interpreters,
crashes, and internal 4-second timeouts (plus wrapper 5-second timeouts where
the `timeout` command exists; otherwise only the guard's own alarm applies)
fail closed with exit code `2` before the 10-second hook timeout.

Host identification is explicit and fail-closed via `--host`:
- Under `--host claude-code`, when `apply_authority = "operator"` is present
  and inputs are valid, the guard returns `permissionDecision: "ask"` naming
  the tool, target or numbered `layer_paths` in full, the supplied
  `supplied_layer_paths` count, and an explicit note that omitted policy layers
  remain unchecked (or that no `layer_paths` were supplied) — and for
  `migrate.config_apply`, noting that any eligible stale file among the
  supplied `layer_paths` may be rewritten. For `config.apply`, the confirmation
  prompt shows the target as the caller wrote it and only the number of
  `layer_paths`. For `migrate.config_apply`, it shows the supplied paths.
  Neither shows the values that change.
- Under `--host codex` (or any omitted, unknown, or extra `--host` argument),
  the guard denies matched MCP local-write tools with
  `permissionDecision: "deny"` because interactive `PreToolUse` confirmation
  prompts are not enforced there, and directs operators to run local writes
  through the direct bundled CLI instead.

`apply_authority = "operator"` is a caller intent marker, not standalone
operator authority: actual write authorization comes from Claude Code's
operator confirmation prompt triggered by the guard hook's `"ask"` decision,
host tool approval controls, or direct CLI operator execution. Hook trust and
MCP approval prompts remain host policy surfaces. Harnesses without an
interactive `PreToolUse` `"ask"` hook surface (including Codex, Antigravity,
and Pi) rely on direct bundled CLI execution or host tool approval controls
alongside the Config runtime's `apply_authority = "operator"` check,
write-target containment (`.toml` files under the operator-anchored root with
no `..` path segments and no symlink between the root and the target), and
apply-time `layer_paths` policy evaluation when supplied.

## Validate

Run these checks from an Agentworks checkout:

```bash
python3.14 tools/build_agent_equipment_config_plugin.py --check
python3.14 -m unittest tests.test_agent_equipment_config_codex_plugin
python3.14 tools/validate_agentworks_integrity.py
```

Use the routing skill for Smith, Wielder, and Outfitter workflows; use
`docs/equipment/agent-equipment-config-integration.md` before changing adapter
behavior.
