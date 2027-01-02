# Agent Equipment Config Plugin Security Closeout

Scope: repo marketplace entries, Codex and Claude Code plugin manifests,
bundled MCP configs, plugin-local launcher, `PreToolUse` guard hook, routing
skill, and validator coverage for the Agent Equipment Config plugin.

## Historical Pre-#223 Baseline Boundary

Before `#223` decoupled the launcher for cross-harness consumption, the Codex
plugin bound back to a live Agentworks checkout only when `AGENTWORKS_ROOT` or
the process working directory resolved to a checkout containing these markers:

- `tools/agent_equipment_config_mcp_server.py`
- `inventory/equipment.toml`
- `.agents/plugins/marketplace.json`

In that baseline, the MCP launcher failed closed when no Agentworks checkout
was found, and stored Codex's direct MCP map at `.mcp.json`. See
`## Cross-Harness Packaging and Decoupled Launcher Addendum (#223)` below for
the current `0.2.0` boundary (including workspace-aware consumer execution,
`.codex-plugin/mcp.json`, Claude Code `.claude-plugin/` packaging, and
plugin-scoped guard matching).

## Historical Pre-#223 Baseline Controls

- The Codex direct local server map (now moved to `.codex-plugin/mcp.json`)
  uses `python3.14 -I -S`, plugin-local launcher args,
  `env_vars = ["AGENTWORKS_ROOT"]`, default prompt approval, and prompt
  overrides for `config.apply` and `migrate.config_apply`.
- No static secrets, HTTP MCP endpoint, broad server environment pass-through,
  or alternate executable path is allowed by the validator.
- The launcher rejects lookalike roots without the Agentworks marketplace marker,
  uses an absolute interpreter path and an `AGENTWORKS_ROOT`-only server
  environment for the final `exec`. (Pre-`#223` it exited when no checkout was
  found; under `#223` it runs in the caller workspace instead.)
- The guard hook no-ops unrelated tools and denies Config local-write MCP calls
  unless the tool input includes `apply_authority = "operator"`.
- The validator requires the complete launcher and guard ASTs to match reviewed
  programs owned by the trusted validator. Comments and formatting may differ;
  executable statements, expressions, bindings, signatures, and annotations may
  not. Candidate source is parsed from bytes so Python encoding declarations
  cannot change the program after validation. Semantic plugin changes require
  reviewing and updating those programs.
- Behavior probes execute only those validator-owned programs with isolated
  Python (`-I -S -c`), an empty environment, and time limits. Guard output remains
  bounded. They never import or execute Python from the checkout under review,
  including after a candidate file changes between validation and probing.
- The shipped launcher and guard commands use `-I -S` to exclude ambient import paths
  and site startup code. Validation rejects additional entries in the
  plugin's `mcp` and `hooks` runtime directories; tests exercise both shipped
  commands with standard-library shadow modules in those directories.
- Codex hook trust and MCP approval prompts remain host policy surfaces.

## Review Disposition

The review loop found actionable validator gaps: launchers without `_argv`
assignment could pass static validation, reviewed functions could carry
decorators that run during import, stock inventory could omit the plugin
component paths while the plugin files still existed, and launcher failure
branches could pass with nonterminal return or misplaced module-entrypoint
shapes. The validator now requires the `_argv` assignment, rejects decorators on
reviewed launcher and guard functions before behavior probes,
checks inventory component projection, accepts only terminal failure returns in
the reviewed launcher guards, and requires the module entrypoint to be final
after `launch()`.

Subsequent current-code security revalidation found that partial AST allowlists
still admitted indirect calls, extra assignment targets, and import-time
defaults. Complete AST comparison replaces that execution boundary; probes run
trusted canonical programs rather than reopening candidate files. Regression
coverage rejects unreviewed code before probing and replaces candidate files at
the probe boundary to verify that their contents cannot execute. Positive
controls retain the current plugin contract, comment and formatting flexibility,
root discovery with `start_dir` omitted, environment filtering, and the guard's
allow/deny decisions. This control assumes the validator itself comes from a
trusted checkout, as described in the repository threat model.

Before the identity rename, a fresh isolated Codex prototype using `CODEX_HOME` under `/tmp` installed
`agent-equipment-config@agent-armory` from `.agents/plugins/marketplace.json`
and exposed the bundled MCP server from the cached plugin path. That confirms
the marketplace source path is resolved from the marketplace root, not the JSON
file's directory.

## Evidence

This committed closeout is the durable security evidence record for the Codex
plugin delivery. The Codex Security diff scan covered the executable plugin
boundary and found no reportable findings. Instance-scoped scan output stayed in
scratch storage; the durable conclusion is this document's scope, controls, and
findings disposition.

Validation commands completed for the security-relevant surface:

- `python3.14 -m unittest tests.test_agent_equipment_config_codex_plugin`
- `python3.14 -m unittest tests.test_validate_agentworks_integrity`
- `python3.14 -m unittest`
- `python3.14 tools/harness_capability_profiles.py validate --json`
- `python3.14 tools/validate_agentworks_integrity.py --final-closeout --json`
- `git diff --check`


## Installed runtime provenance correction (historical; superseded by #223 below)

Note: this section records the pre-`#223` runtime snapshot baseline. Its
earlier note that `__pycache__` directories were ignored under `mcp/runtime/`
is superseded by `## Cross-Harness Packaging and Decoupled Launcher Addendum (#223)`
below, where the launcher runs with `-B` and both the launcher and repository
validation fail closed on any `__pycache__` or `.pyc` entry across the plugin
tree.

The historical review above did not bind the installed plugin to executable
server bytes. Marker-valid checkout code could replace the server after plugin
installation. Security Cloud finding `csf_e454d541d2d1852ee17c28f8`, occurrence
`occ_e97d6bdcc70fd1253a2798b3`, identified this gap.

The plugin now packages the canonical Config engine and stdio wrapper under
`mcp/runtime/tools/` with an empty package initializer. Launcher startup,
child execution, and the write guard use Python `-I -S`. The selected checkout supplies only the
data working directory; the executable path resolves from the installed
launcher. Missing runtime files fail closed without a checkout fallback.

`tools/build_agent_equipment_config_plugin.py` refreshes the snapshot, and
repository integrity validation checks byte parity, initializer content,
symlink-free bundle paths, installation arguments, and stock component paths.
This preserves one canonical implementation while binding installed executable
behavior to the plugin installation. Runtime updates require updating or
reinstalling the plugin.

The subprocess regression copies the plugin before changing checkout server,
engine, package initializer, and import-shadow files. It exercises environment
selection, ancestor discovery, symlink aliases, initialization, tool listing,
and a read-only Config request using a relative layer path. A separate test
removes each bundled file and verifies refusal without checkout execution.
Existing approval, write guard, and runtime mutation contracts remain in place.

The installed hook command is also exercised with inherited `PYTHONPATH`
pointing at checkout startup code. That code must not execute; normal denial,
operator allowance, migration denial, and malformed-input handling must remain.

Security verification uses the Codex Security finding-fix workflow and a fresh
read-only bypass/regression review. This narrower action covers the executable
boundary and its complete stdlib-only import closure; a new repository-wide scan
would add unrelated scope. The canonical engine and wrapper are copied without
behavior changes. Portable test and review results belong in the PR and tracking
issue. Instance-specific logs and temporary reproducer directories are scratch
evidence and are not retained as project truth.

This correction does not claim installation on an operator machine. Existing
cached plugins require an update or reinstall. Repository-scan status writeback
is separate from code verification.

The runtime snapshot also includes the canonical create-layer payload binding
correction merged in PR #221. Refreshing the bundle preserves that correction
for installed plugins: reviewed changes and canonical metadata determine the
document validated and written. Checkout code remains outside the installed
startup boundary. Canonical and bundled engine bytes must continue to match.


The snapshot checks also inventory `mcp/runtime/` and `mcp/runtime/tools/`.
They reject extra files, packages, and directories: an unexpected module beside
`tools/` could otherwise shadow a standard-library import after the server
inserts its runtime path. Normal `__pycache__` directories are ignored; symlinked
caches and files with that name are rejected. Both builder modes refuse extras
without deleting them. Regression tests exercise rejection in both checks and
preserve the normal-cache control. Bytecode caches remain inside the installed
plugin trust boundary; source parity does not attest arbitrary cache contents.

## Cross-Harness Packaging and Decoupled Launcher Addendum (#223)

Scope: decoupling the plugin MCP launcher from mandatory `AGENTWORKS_ROOT`
checkout discovery, moving Codex's direct MCP server map to
`.codex-plugin/mcp.json`, adding Claude Code (`.claude-plugin/plugin.json`,
`.claude-plugin/marketplace.json`) manifests, extending the `PreToolUse` guard
hook to Claude Code plugin-scoped MCP server names, synchronizing the `0.2.0`
plugin and MCP server version (verified by AST), deferring portable root
`plugin.json`, and integrating declarative external schema fragments (`#227`).

### Updated Boundary and Controls

- **External consumer workspaces without `AGENTWORKS_ROOT`:** The launcher no
  longer exits when `AGENTWORKS_ROOT` and ancestor Agentworks checkout markers
  are absent. Instead, it keeps the caller's current working directory and
  executes the bundled snapshot directly. When `AGENTWORKS_ROOT` or an ancestor
  matches the three Agentworks checkout markers, it still changes directory to
  that checkout for Agentworks-relative paths. Invalid `AGENTWORKS_ROOT` values
  (such as unexpandable `~user` strings) and malformed or non-UTF-8 marketplace
  files are safely ignored without crashing.
- **Symlink-free bundled runtime and interpreter verification:** Before calling
  `os.chdir` or `os.execve`, `bundled_server_path()` verifies that
  `mcp/runtime/` and `mcp/runtime/tools/` contain only the expected regular,
  non-symlink entries (`__init__.py`, `agent_equipment_config.py`,
  `agent_equipment_config_mcp_server.py`) whose resolved paths stay contained
  under `mcp/` (failing closed on any extra entry, `__pycache__` directory, or
  `.pyc` file), and `resolve_python_executable()` resolves a regular executable
  interpreter path (falling back to `/proc/self/exe` if `sys.executable` is
  empty). Any missing, extra, or symlinked runtime entry or unresolvable
  interpreter fails closed with exit code `2` and empty stdout.
- **Zero consumer or checkout code execution and write anchoring:** The launcher
  captures the caller's initial working directory (`initial_cwd`) before any
  optional `os.chdir` to an Agentworks checkout and runs the bundled snapshot
  with Python `-I -S -B` (never writing bytecode caches under `mcp/runtime/`),
  `--allowed-root <initial_cwd>`, `--forbid-write-root <installed-plugin-root>`,
  and a minimal environment (`{}` when `AGENTWORKS_ROOT` is unset;
  `AGENTWORKS_ROOT` only when set). Optional `AGENTWORKS_ROOT` checkout
  discovery never re-anchors writes to the Agentworks checkout, and writes
  targeting inside the installed plugin root always fail closed
  (`ownership_boundary_violation`). Hostile shadow modules
  (`tools/agent_equipment_config_mcp_server.py`,
  `tools/agent_equipment_config.py`, `tools/__init__.py`, `json.py`,
  `sitecustomize.py`) placed in an external consumer workspace cannot execute.
  Builder `--check` and repository integrity validation (both default and
  `--final-closeout`) reject any `__pycache__` or `.pyc` entry under the
  runtime bundle and plugin tree.
- **Closed-world AST, probe, and version parity (`#222`):**
  `tools/validate_agentworks_integrity.py` updates `REVIEWED_LAUNCHER_SOURCE`,
  `REVIEWED_GUARD_SOURCE`, and their isolated `-I -S -c` probes while
  preserving byte-parsed full-AST verification and never reopening or executing
  candidate files. It also AST-parses `SERVER_VERSION` from
  `tools/agent_equipment_config_mcp_server.py` bytes (zero execution) to verify
  exact `0.2.0` parity across manifests and the MCP server.
- **Cross-harness manifest isolation and closed-world allowlists:**
  - Codex's direct MCP map is relocated to `.codex-plugin/mcp.json` (and
    referenced from `.codex-plugin/plugin.json`) so it never collides with
    Claude Code's root `.mcp.json` auto-discovery slot.
  - Portable root `plugin.json` is intentionally deferred alongside Codex
    Agent-Plugins alignment and `#218` because upstream Codex prefers root
    `plugin.json` over `.codex-plugin/plugin.json`, hardcodes `./mcp.json`, and
    clears hooks without `extensions["com.openai"]`. The validator forbids
    stray root `.mcp.json` and `plugin.json` files.
  - `plugins/agent-equipment-config/.claude-plugin/plugin.json` is validated
    with closed key allowlists (including typed `homepage`, `license`,
    `keywords`, closed `author` keys, inline `mcpServers` running
    `python3.14 -I -S ${CLAUDE_PLUGIN_ROOT}/mcp/agent_equipment_config_launcher.py`,
    and forbidding duplicate `hooks` or `skills` keys).
  - `.claude-plugin/marketplace.json` enforces closed-world key allowlists on
    top-level (`name`, `owner`, `description`, `plugins`), `owner` (`name`,
    `url`), and plugin entries (`name`, `description`, `source`, `category`),
    rejecting arbitrary extra keys (`hooks`, `mcpServers`, `commands`,
    `strict`) or unreviewed plugin records.
- **Per-harness hook boundary and write-target containment:** Claude Code loads
  `hooks/hooks.json` (`"${CLAUDE_PLUGIN_ROOT}/hooks/config_write_guard.py" --host claude-code`)
  and Codex loads `.codex-plugin/hooks.json`
  (`"${PLUGIN_ROOT}/hooks/config_write_guard.py" --host codex`), so each harness
  resolves only its own plugin root variable and identifies itself explicitly
  via `--host`. `hooks/config_write_guard.py` matches both bare
  (`mcp__agent-equipment-config__...`) and Claude Code plugin-scoped
  (`mcp__plugin_agent-equipment-config_agent-equipment-config__...`) local-write
  MCP tool names while ignoring unrelated and lookalike servers. It reads stdin
  as raw bytes, decodes UTF-8 explicitly, and fails closed with
  `permissionDecision: "deny"` on any input/runtime error, leading or trailing
  whitespace, over-length targets, disallowed characters, `migrate.config_apply`
  calls exceeding the 8-layer (`LAYER_PRECEDENCE`) MCP guard limit (directing to
  the direct bundled CLI with the full layer set), missing
  `apply_authority = "operator"`, or any host other than `--host claude-code`.
  Under `--host claude-code`, when `apply_authority = "operator"` is present and
  inputs are valid, it returns `permissionDecision: "ask"` naming the tool and
  an omitted-layers warning — showing the caller-written target and the number
  of supplied `layer_paths` for `config.apply`, or listing the supplied
  `layer_paths` numbered in full for `migrate.config_apply` (neither shows the
  values that change) — so Claude Code prompts the operator for confirmation;
  under
  `--host codex` (or an unidentified host), it emits `permissionDecision: "deny"`
  and routes local writes to the direct bundled CLI. Inside the runtime, local
  write surfaces open the canonical write root component-by-component with
  `O_NOFOLLOW`, retain the verified `root_fd` across validation, existence
  checks, reads, and atomic writes (accepting verified root aliases without
  following in-root symlinks), enforce `.toml` containment under the
  operator-anchored root, use atomic no-replace creation for `create-layer`, and
  evaluate optional `layer_paths` on `config.apply`. Harnesses without an
  interactive `PreToolUse` `"ask"` hook surface (including Codex, Antigravity,
  and Pi) do not rely on hook `"ask"` prompts and route local writes through the
  direct bundled CLI or host tool approval controls alongside the runtime's
  checks.

### Security Analysis Rationale (#223)

Account-backed Codex Security diff scanning is deferred (tracked in `#229`). A
narrower, self-contained security analysis covers the complete executable and
packaging boundary of `#223`: full-AST closed-world verification of both
launcher and guard hook modules without executing candidate code, closed-world
manifest allowlist and forbidden-path checks, byte-parity snapshot verification,
AST-only `SERVER_VERSION` parity checks, isolated subprocess tests exercising
hostile consumer shadow modules, symlink escapes, malformed inputs, and
plugin-scoped guard decisions, plus independent multi-axis review (intent,
runtime, structure).

- **Verification and deferrals:** Local Claude Code verification passed
  (`claude plugin validate --strict`, standalone non-Agentworks MCP launch at
  `0.2.0`, external schema fragment resolution, and `PreToolUse` guard hook).
  Signed-in model/API tests, GitHub install/update until merged,
  macOS/Windows/cloud, and account-backed Codex live review (tracked in `#229`)
  remain untested/deferred; live user-home plugin installation requires
  separate operator confirmation; portable root `plugin.json` and external
  dependency/upgrade authority are deferred alongside Codex Agent-Plugins
  alignment and `#218`.
