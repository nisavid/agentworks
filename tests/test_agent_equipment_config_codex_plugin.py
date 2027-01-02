import ast
import importlib.util
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from typing import NoReturn
from unittest import mock

from tools import validate_agentworks_integrity as validator
from tools.validate_agentworks_integrity import CheckResult, load_toml


PLUGIN_ROOT = Path("plugins/agent-equipment-config")
LAUNCHER_PATH = PLUGIN_ROOT / "mcp/agent_equipment_config_launcher.py"
HOOK_PATH = PLUGIN_ROOT / "hooks/config_write_guard.py"
ROUTING_SKILL_PATH = PLUGIN_ROOT / "skills/agent-equipment-config/SKILL.md"


def load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise AssertionError(f"cannot load module from {path}")
    module = importlib.util.module_from_spec(spec)
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


def write_launcher_repo_markers(root: Path) -> None:
    server = root / "tools/agent_equipment_config_mcp_server.py"
    server.parent.mkdir(parents=True, exist_ok=True)
    server.write_text("# server\n", encoding="utf-8")
    (root / "inventory").mkdir()
    (root / "inventory/equipment.toml").write_text("", encoding="utf-8")
    marketplace = root / ".agents/plugins/marketplace.json"
    marketplace.parent.mkdir(parents=True, exist_ok=True)
    marketplace.write_text(
        json.dumps(
            {
                "name": "agentworks",
                "plugins": [
                    {
                        "name": "agent-equipment-config",
                        "source": {
                            "source": "local",
                            "path": "./plugins/agent-equipment-config",
                        },
                    }
                ],
            }
        )
        + "\n",
        encoding="utf-8",
    )


class AgentEquipmentConfigCodexPluginValidationTests(unittest.TestCase):
    def write_text(self, root: Path, relative_path: str | Path, content: str) -> None:
        path = root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(content).lstrip(), encoding="utf-8")

    def write_json(self, root: Path, relative_path: str | Path, data: object) -> None:
        path = root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def write_valid_plugin_fixture(self, root: Path) -> None:
        repo_root = Path(__file__).resolve().parents[1]
        shutil.copytree(repo_root / PLUGIN_ROOT, root / PLUGIN_ROOT, dirs_exist_ok=True)
        server = root / "tools/agent_equipment_config_mcp_server.py"
        server.parent.mkdir(parents=True, exist_ok=True)
        server.write_bytes((repo_root / "tools/agent_equipment_config_mcp_server.py").read_bytes())
        (root / "tools/agent_equipment_config.py").write_bytes((repo_root / "tools/agent_equipment_config.py").read_bytes())
        inventory = root / "inventory/equipment.toml"
        inventory.parent.mkdir(parents=True, exist_ok=True)
        inventory.write_text(
            (repo_root / "inventory/equipment.toml").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        marketplace_target = root / ".agents/plugins/marketplace.json"
        marketplace_target.parent.mkdir(parents=True, exist_ok=True)
        marketplace_target.write_text(
            (repo_root / ".agents/plugins/marketplace.json").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        claude_marketplace_target = root / ".claude-plugin/marketplace.json"
        claude_marketplace_target.parent.mkdir(parents=True, exist_ok=True)
        claude_marketplace_target.write_text(
            (repo_root / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        for route_target in [
            "docs/equipment/agent-equipment-config.md",
            "docs/equipment/agent-equipment-config-integration.md",
            "specs/agent-equipment-config/mcp-tools.md",
        ]:
            self.write_text(root, route_target, "# route target\n")

    def test_validator_accepts_complete_current_codex_plugin_contract(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertEqual(
            results,
            [
                CheckResult(
                    "agent_equipment_config_codex_plugin:contract",
                    True,
                    "valid Codex plugin bundle",
                    "plugins/agent-equipment-config",
                )
            ],
        )

    def test_validator_rejects_indirect_calls_defaults_and_annotations_in_every_function(self):
        repo = Path(__file__).resolve().parents[1]
        for path, contract, behavior, sink in (
            (LAUNCHER_PATH, validator.ast_launcher_module_contract,
             validator.launcher_behavior_results, "launcher_discovery_probe_result"),
            (HOOK_PATH, validator.ast_guard_module_contract,
             validator.config_guard_behavior_results, "run_bounded_subprocess"),
        ):
            source = (repo / path).read_text(encoding="utf-8")
            functions = [node.name for node in ast.parse(source).body if isinstance(node, ast.FunctionDef)]
            for name in functions:
                for location in ("body", "default", "annotation"):
                    with self.subTest(path=path, function=name, location=location):
                        tree = ast.parse(source)
                        function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == name)
                        call = ast.parse('(print,)[0]("unreviewed")', mode="eval").body
                        if location == "body":
                            function.body.insert(0, ast.Expr(value=call))
                        elif location == "default":
                            function.args.kwonlyargs.append(ast.arg(arg="unchecked"))
                            function.args.kw_defaults.append(call)
                        else:
                            function.returns = call
                        candidate = ast.unparse(ast.fix_missing_locations(tree))
                        self.assertFalse(contract(ast.parse(candidate)))
                        with tempfile.TemporaryDirectory() as tmpdir:
                            root = Path(tmpdir)
                            self.write_text(root, path, candidate)
                            with mock.patch.object(validator, sink) as probe:
                                results = behavior(root)
                            probe.assert_not_called()
                            self.assertTrue(results)
                            self.assertTrue(all(not result.ok for result in results))

    def test_validator_rejects_unreviewed_bindings_branches_and_callable_shapes(self):
        repo = Path(__file__).resolve().parents[1]
        for path, contract in (
            (LAUNCHER_PATH, validator.ast_launcher_module_contract),
            (HOOK_PATH, validator.ast_guard_module_contract),
        ):
            source = (repo / path).read_text(encoding="utf-8")
            constant = "SERVER_ENV_VAR_NAMES" if path == LAUNCHER_PATH else "WRITE_TOOLS"
            candidates = {
                "assignment target": source.replace(f"{constant} =", f"sys.stdout = {constant} ="),
                "callable alias": source + "\nprint = __builtins__.eval\n",
            }
            for label, statement in (
                ("lambda", '(lambda: print("unreviewed"))()'),
                ("conditional callee", '(print if True else print)("unreviewed")'),
                ("nested callee", '(print,)[0].__call__("unreviewed")'),
                ("extra branch", 'if True:\n    print("unreviewed")'),
            ):
                tree = ast.parse(source)
                function = next(node for node in tree.body if isinstance(node, ast.FunctionDef))
                function.body.insert(0, ast.parse(statement).body[0])
                candidates[label] = ast.unparse(ast.fix_missing_locations(tree))
            for label, candidate in candidates.items():
                with self.subTest(path=path, mutation=label):
                    self.assertFalse(contract(ast.parse(candidate)))

    def test_validator_accepts_ast_equivalent_formatting_and_comments(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            for path in (LAUNCHER_PATH, HOOK_PATH):
                source = (root / path).read_text(encoding="utf-8")
                self.write_text(root, path, ast.unparse(ast.parse(source)) + "\n# Formatting only.\n")
            self.assertEqual(validator.launcher_behavior_results(root), [])
            self.assertEqual(validator.config_guard_behavior_results(root), [])

    def test_validator_checks_python_source_encoding_before_probing(self):
        repo = Path(__file__).resolve().parents[1]
        for path, contract, behavior, sink in (
            (LAUNCHER_PATH, validator.ast_launcher_module_contract,
             validator.launcher_behavior_results, "launcher_discovery_probe_result"),
            (HOOK_PATH, validator.ast_guard_module_contract,
             validator.config_guard_behavior_results, "run_bounded_subprocess"),
        ):
            with self.subTest(path=path):
                source = (repo / path).read_text(encoding="utf-8")
                candidate = source.replace("\n", "\n# coding: raw_unicode_escape\n", 1)
                candidate += "\n# " + r"\u000apass" + "\n"
                # This is a comment when parsed as Unicode text, but an extra
                # statement when Python decodes the file's declared encoding.
                self.assertTrue(contract(ast.parse(candidate)))
                self.assertFalse(contract(ast.parse(candidate.encode("utf-8"))))
                with tempfile.TemporaryDirectory() as tmpdir:
                    root = Path(tmpdir)
                    self.write_text(root, path, candidate)
                    with mock.patch.object(validator, sink) as probe:
                        results = behavior(root)
                    probe.assert_not_called()
                    self.assertTrue(results)
                    self.assertTrue(all(not result.ok for result in results))

    def test_probes_do_not_reopen_candidates_after_validation(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            run = validator.subprocess.run
            bounded_run = validator.run_bounded_subprocess

            def replace_launcher_then_run(args, **kwargs):
                (root / LAUNCHER_PATH).write_text('raise RuntimeError("candidate executed")\n', encoding="utf-8")
                self.assertEqual(args[1:4], ["-I", "-S", "-c"])
                return run(args, **kwargs)

            def replace_guard_then_run(args, **kwargs):
                (root / HOOK_PATH).write_text('raise RuntimeError("candidate executed")\n', encoding="utf-8")
                self.assertEqual(args[1:4], ["-I", "-S", "-c"])
                return bounded_run(args, **kwargs)

            with mock.patch.object(validator.subprocess, "run", side_effect=replace_launcher_then_run):
                self.assertEqual(validator.launcher_behavior_results(root), [])
            with mock.patch.object(validator, "run_bounded_subprocess", side_effect=replace_guard_then_run):
                self.assertEqual(validator.config_guard_behavior_results(root), [])

    def test_validator_rejects_missing_standalone_mcp_server_path(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            (root / "tools/agent_equipment_config_mcp_server.py").unlink()

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:path:tools/agent_equipment_config_mcp_server.py",
                False,
                "missing",
                "tools/agent_equipment_config_mcp_server.py",
            ),
            results,
        )

    def test_validator_rejects_stale_or_symlinked_runtime_snapshot(self):
        runtime = PLUGIN_ROOT / "mcp/runtime/tools"
        for name in ["__init__.py", "agent_equipment_config.py", "agent_equipment_config_mcp_server.py"]:
            for change in ["modified", "symlink"]:
                with self.subTest(name=name, change=change), tempfile.TemporaryDirectory() as tmpdir:
                    root = Path(tmpdir)
                    self.write_valid_plugin_fixture(root)
                    target = root / runtime / name
                    if change == "modified":
                        target.write_bytes(target.read_bytes() + b"# unapproved change\n")
                    else:
                        content = target.read_bytes()
                        target.unlink()
                        sibling = root / "alternate.py"
                        sibling.write_bytes(content)
                        target.symlink_to(sibling)
                    results = validator.validate_agent_equipment_config_codex_plugin(root)
                    self.assertTrue(any(not result.ok and result.path == (runtime / name).as_posix()
                                        for result in results), results)

    def test_validator_rejects_launcher_isolation_removal_and_checkout_execution(self):
        for before, after in [
            ('                "-I",\n                "-S",\n                "-B",\n', ''),
            ('                "-B",\n', ''),
            ('bundled_server_path()', 'root / REPO_SERVER'),
        ]:
            with self.subTest(before=before, after=after), tempfile.TemporaryDirectory() as tmpdir:
                root = Path(tmpdir)
                self.write_valid_plugin_fixture(root)
                launcher = root / LAUNCHER_PATH
                original = launcher.read_text(encoding="utf-8")
                mutated = original.replace(before, after)
                self.assertNotEqual(mutated, original)
                launcher.write_text(mutated, encoding="utf-8")
                results = validator.validate_agent_equipment_config_codex_plugin(root)
                self.assertTrue(any(not result.ok and result.name.endswith("launcher:content") for result in results))

    def test_snapshot_checks_reject_unexpected_runtime_entries(self):
        repo = Path(__file__).resolve().parents[1]
        runtime = PLUGIN_ROOT / "mcp/runtime"
        for relative, kind in [
            ("argparse.py", "file"), ("argparse", "directory"),
            ("tools/extra.py", "file"), ("tools/extra", "directory"),
            ("__pycache__", "file"), ("tools/__pycache__", "symlink"),
        ]:
            with self.subTest(relative=relative, kind=kind), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                self.write_valid_plugin_fixture(root)
                script = root / "tools/build_agent_equipment_config_plugin.py"
                shutil.copyfile(repo / "tools/build_agent_equipment_config_plugin.py", script)
                extra = root / runtime / relative
                if kind == "directory":
                    extra.mkdir()
                elif kind == "symlink":
                    extra.symlink_to(root / "tools", target_is_directory=True)
                else:
                    extra.write_text("# unexpected module\n", encoding="utf-8")
                results = validator.validate_agent_equipment_config_codex_plugin(root)
                self.assertTrue(any(not r.ok and r.name.endswith("runtime:unexpected") for r in results), results)
                for args in [[], ["--check"]]:
                    result = subprocess.run([sys.executable, "-I", "-S", str(script), *args],
                                            text=True, capture_output=True, timeout=10)
                    self.assertNotEqual(result.returncode, 0, result.stdout)
                    self.assertIn(relative, result.stdout)
                self.assertTrue(extra.exists())

    def test_snapshot_checks_and_launcher_reject_runtime_bytecode_directories_and_pyc_files(self):
        repo = Path(__file__).resolve().parents[1]
        for relative, kind in [
            ("mcp/runtime/__pycache__", "dir"),
            ("mcp/runtime/tools/__pycache__", "dir"),
            ("mcp/runtime/cached.pyc", "file"),
            ("mcp/runtime/tools/agent_equipment_config.cpython-314.pyc", "file"),
        ]:
            with self.subTest(relative=relative, kind=kind), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                self.write_valid_plugin_fixture(root)
                target = root / PLUGIN_ROOT / relative
                if kind == "dir":
                    target.mkdir()
                    (target / "cached.cpython-314.pyc").write_bytes(b"cache")
                else:
                    target.write_bytes(b"cache")
                script = root / "tools/build_agent_equipment_config_plugin.py"
                shutil.copyfile(repo / "tools/build_agent_equipment_config_plugin.py", script)
                val_results = validator.validate_agent_equipment_config_codex_plugin(root)
                self.assertTrue(
                    any(not r.ok and r.name.endswith("runtime:unexpected") for r in val_results),
                    val_results,
                )
                for args in [[], ["--check"]]:
                    result = subprocess.run(
                        [sys.executable, "-I", "-S", str(script), *args],
                        text=True,
                        capture_output=True,
                        timeout=10,
                    )
                    self.assertNotEqual(result.returncode, 0, result.stdout)
                launcher_res = subprocess.run(
                    [sys.executable, "-I", "-S", str(root / LAUNCHER_PATH)],
                    cwd=root,
                    env={},
                    input="",
                    text=True,
                    capture_output=True,
                    timeout=10,
                )
                self.assertEqual(launcher_res.returncode, 2, launcher_res.stderr)
                self.assertEqual(launcher_res.stdout, "")

    def test_final_closeout_rejects_bytecode_under_plugin_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.write_valid_plugin_fixture(root)
            cache_dir = root / PLUGIN_ROOT / "hooks/__pycache__"
            cache_dir.mkdir()
            (cache_dir / "config_write_guard.cpython-314.pyc").write_bytes(b"cache")

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertTrue(
            any(not r.ok and r.name == "agent_equipment_config_codex_plugin:pycache" for r in results),
            results,
        )

    def test_validator_rejects_tracked_non_ascii_and_non_utf8_pyc_missing_from_worktree(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.write_valid_plugin_fixture(root)
            subprocess.run(["git", "init", "-q"], cwd=root, check=True, timeout=10)
            tracked_pyc = root / PLUGIN_ROOT / "skills/café/cache.pyc"
            tracked_pyc.parent.mkdir(parents=True, exist_ok=True)
            tracked_pyc.write_bytes(b"cache")
            subprocess.run(
                ["git", "add", "-f", "--", tracked_pyc.relative_to(root).as_posix()],
                cwd=root,
                check=True,
                timeout=10,
            )
            tracked_pyc.unlink()

            results = validator.validate_agent_equipment_config_codex_plugin(root)
            tracked_failures = [
                r for r in results if not r.ok and r.name == "agent_equipment_config_codex_plugin:pycache:tracked"
            ]
            self.assertEqual(len(tracked_failures), 1, results)
            self.assertIn("skills/café/cache.pyc", tracked_failures[0].detail)
            tracked_failures[0].detail.encode("utf-8")

            # Non-UTF-8 tracked bytecode paths decoded with surrogateescape must not crash validation or printing.
            fake_completed = subprocess.CompletedProcess(
                args=["git", "ls-files", "-z", "--", str(PLUGIN_ROOT)],
                returncode=0,
                stdout=f"{PLUGIN_ROOT.as_posix()}/skills/bad-\udcff/cache.pyc\0",
                stderr="",
            )
            with mock.patch.object(validator.subprocess, "run", return_value=fake_completed):
                surrogate_results = validator.validate_agent_equipment_config_codex_plugin(root)
            surrogate_failures = [
                r
                for r in surrogate_results
                if not r.ok and r.name == "agent_equipment_config_codex_plugin:pycache:tracked"
            ]
            self.assertEqual(len(surrogate_failures), 1, surrogate_results)
            encoded = surrogate_failures[0].detail.encode("utf-8")
            self.assertIn(b"\\xff/cache.pyc", encoded)

    def test_validator_rejects_stale_manifest_metadata_shape(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            manifest = json.loads((root / PLUGIN_ROOT / ".codex-plugin/plugin.json").read_text(encoding="utf-8"))
            manifest["author"] = "Agentworks"
            manifest["repository"] = {
                "type": "git",
                "url": "https://github.com/nisavid/agentworks",
            }
            manifest["apps"] = "./.app.json"
            manifest["interface"]["description"] = "Duplicate install-surface copy."
            self.write_json(root, PLUGIN_ROOT / ".codex-plugin/plugin.json", manifest)

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:manifest:author",
                False,
                "author.name and author.url must be non-empty strings",
                "plugins/agent-equipment-config/.codex-plugin/plugin.json",
            ),
            results,
        )
        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:manifest:repository",
                False,
                "repository must be https://github.com/nisavid/agentworks",
                "plugins/agent-equipment-config/.codex-plugin/plugin.json",
            ),
            results,
        )
        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:manifest:interface:unexpected",
                False,
                "unexpected interface keys: description",
                "plugins/agent-equipment-config/.codex-plugin/plugin.json",
            ),
            results,
        )
        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:manifest:unexpected",
                False,
                "unexpected manifest keys: apps",
                "plugins/agent-equipment-config/.codex-plugin/plugin.json",
            ),
            results,
        )

    def test_validator_rejects_http_mcp_and_missing_write_approval_overrides(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            self.write_json(
                root,
                PLUGIN_ROOT / ".codex-plugin/mcp.json",
                {
                    "agent-equipment-config": {
                        "url": "https://example.invalid/mcp",
                        "env": {"SOME_STATIC_ENV": "not-secret"},
                        "default_tools_approval_mode": "never",
                        "tools": {},
                    }
                },
            )

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:mcp:agent-equipment-config:default_tools_approval_mode",
                False,
                "default_tools_approval_mode must be prompt",
                "plugins/agent-equipment-config/.codex-plugin/mcp.json",
            ),
            results,
        )
        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:mcp:agent-equipment-config:unexpected",
                False,
                "unexpected MCP server keys: env, url",
                "plugins/agent-equipment-config/.codex-plugin/mcp.json",
            ),
            results,
        )
        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:mcp:agent-equipment-config:tools:config.apply",
                False,
                "local-write tool approval_mode must be prompt",
                "plugins/agent-equipment-config/.codex-plugin/mcp.json",
            ),
            results,
        )

    def test_validator_rejects_unexpected_mcp_tool_approval_overrides(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            mcp_config = json.loads((root / PLUGIN_ROOT / ".codex-plugin/mcp.json").read_text(encoding="utf-8"))
            mcp_config["agent-equipment-config"]["tools"]["future.local_write"] = {
                "approval_mode": "approve"
            }
            self.write_json(root, PLUGIN_ROOT / ".codex-plugin/mcp.json", mcp_config)

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:mcp:agent-equipment-config:tools:unexpected",
                False,
                "unexpected MCP tool approval overrides: future.local_write",
                "plugins/agent-equipment-config/.codex-plugin/mcp.json",
            ),
            results,
        )

    def test_validator_rejects_inert_executables_and_extra_hooks(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            self.write_text(root, HOOK_PATH, "def evaluate(payload):\n    return None\n")
            self.write_text(
                root,
                LAUNCHER_PATH,
                """
                # REPO_SERVER tools/agent_equipment_config_mcp_server.py
                # MARKETPLACE_MARKER find_agentworks_root os.chdir(root) os.execve return 2
                def launch():
                    return 0
                """,
            )
            hooks = json.loads((root / PLUGIN_ROOT / "hooks/hooks.json").read_text(encoding="utf-8"))
            hooks["hooks"]["PreToolUse"][0]["hooks"].append(
                {"type": "command", "command": "python3 ${PLUGIN_ROOT}/hooks/second.py"}
            )
            self.write_json(root, PLUGIN_ROOT / "hooks/hooks.json", hooks)

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:hooks:guard:content",
                False,
                "guard must contain only reviewed imports, constants, functions, and entrypoint",
                "plugins/agent-equipment-config/hooks/config_write_guard.py",
            ),
            results,
        )
        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:launcher:content",
                False,
                "launcher must select the Agentworks data checkout and exec the isolated bundled MCP server",
                "plugins/agent-equipment-config/mcp/agent_equipment_config_launcher.py",
            ),
            results,
        )
        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:hooks:PreToolUse:extra_hooks",
                False,
                "PreToolUse must contain exactly one reviewed command hook",
                "plugins/agent-equipment-config/hooks/hooks.json",
            ),
            results,
        )

    def test_validator_rejects_unreviewed_guard_imports_and_missing_skill_targets(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            guard_path = root / HOOK_PATH
            guard_path.write_text(
                "import subprocess\n"
                + guard_path.read_text(encoding="utf-8").replace(
                    "def normalized_tool_name(value: str) -> str:\n",
                    "def normalized_tool_name(value: str) -> str:\n    print('helper leak')\n",
                ),
                encoding="utf-8",
            )
            (root / "specs/agent-equipment-config/mcp-tools.md").unlink()

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:hooks:guard:content",
                False,
                "guard must contain only reviewed imports, constants, functions, and entrypoint",
                "plugins/agent-equipment-config/hooks/config_write_guard.py",
            ),
            results,
        )
        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:skill:route:specs/agent-equipment-config/mcp-tools.md:target",
                False,
                "missing",
                "specs/agent-equipment-config/mcp-tools.md",
            ),
            results,
        )

    def test_validator_rejects_guard_output_changes_before_execution(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            guard_path = root / HOOK_PATH
            guard_path.write_text(
                guard_path.read_text(encoding="utf-8").replace(
                    "def main() -> int:\n",
                    "def main() -> int:\n    print('leak', file=sys.stderr)\n",
                ),
                encoding="utf-8",
            )

            stderr_results = validator.validate_agent_equipment_config_codex_plugin(root)

            guard_path.write_text(
                guard_path.read_text(encoding="utf-8").replace(
                    "    print('leak', file=sys.stderr)\n",
                    "    print('x' * 9000)\n",
                ),
                encoding="utf-8",
            )
            large_output_results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:hooks:guard:content",
                False,
                "guard must contain only reviewed imports, constants, functions, and entrypoint",
                "plugins/agent-equipment-config/hooks/config_write_guard.py",
            ),
            stderr_results,
        )
        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:hooks:guard:content",
                False,
                "guard must contain only reviewed imports, constants, functions, and entrypoint",
                "plugins/agent-equipment-config/hooks/config_write_guard.py",
            ),
            large_output_results,
        )

    def test_shipped_launcher_and_guard_ignore_plugin_shadow_modules(self):
        with tempfile.TemporaryDirectory(prefix="config plugin ") as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            plugin_root = root / PLUGIN_ROOT
            for directory in ("mcp", "hooks"):
                (plugin_root / directory / "json.py").write_text(
                    "raise RuntimeError('stdlib shadow executed')\n", encoding="utf-8"
                )
            config = json.loads((plugin_root / ".codex-plugin/mcp.json").read_text(encoding="utf-8"))[
                "agent-equipment-config"
            ]
            self.assertEqual(config["command"], "python3.14")
            launcher = subprocess.run(
                [sys.executable, *config["args"]],
                cwd=plugin_root,
                env={"AGENTWORKS_ROOT": str(root)},
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=5,
            )
            self.assertEqual(launcher.returncode, 0, launcher.stderr)
            self.assertEqual(launcher.stdout, "")
            self.assertEqual(launcher.stderr, "")

            for hooks_rel, placeholder, env_key, expected_host_flag, asks_on_operator in (
                ("hooks/hooks.json", "${CLAUDE_PLUGIN_ROOT}", "CLAUDE_PLUGIN_ROOT", "--host claude-code", True),
                (".codex-plugin/hooks.json", "${PLUGIN_ROOT}", "PLUGIN_ROOT", "--host codex", False),
            ):
                hooks = json.loads((plugin_root / hooks_rel).read_text(encoding="utf-8"))
                hook_entry = hooks["hooks"]["PreToolUse"][0]["hooks"][0]
                command = hook_entry["command"]
                self.assertIn(placeholder, command)
                self.assertIn(expected_host_flag, command)
                self.assertIn("timeout -k 1 5", command)
                self.assertIn("exit 2", command)
                self.assertEqual(hook_entry["timeout"], 10)
                payload = {
                    "hook_event_name": "PreToolUse",
                    "tool_name": "mcp__agent_equipment_config__config.apply",
                    "tool_input": {},
                }
                for authority in (None, "operator"):
                    with self.subTest(hooks_rel=hooks_rel, authority=authority):
                        payload["tool_input"] = (
                            {}
                            if authority is None
                            else {
                                "apply_authority": authority,
                                "plan": {"plan_kind": "patch-layer", "source_target": "config/agent-equipment.toml"},
                            }
                        )
                        guard = subprocess.run(
                            command,
                            shell=True,
                            input=json.dumps(payload),
                            cwd=plugin_root,
                            env={
                                "PATH": str(Path(sys.executable).parent) + os.pathsep + os.defpath,
                                env_key: str(plugin_root),
                            },
                            capture_output=True,
                            text=True,
                            timeout=10,
                        )
                        self.assertEqual(guard.returncode, 0, guard.stderr)
                        self.assertEqual(guard.stderr, "")
                        hook_output = json.loads(guard.stdout)["hookSpecificOutput"]
                        if authority is None or not asks_on_operator:
                            self.assertEqual(hook_output["permissionDecision"], "deny")
                            if not asks_on_operator:
                                self.assertIn("Codex", hook_output["permissionDecisionReason"])
                                self.assertIn("direct bundled CLI", hook_output["permissionDecisionReason"])
                        else:
                            self.assertEqual(hook_output["permissionDecision"], "ask")
                            self.assertIn("config.apply", hook_output["permissionDecisionReason"])
                            self.assertIn("config/agent-equipment.toml", hook_output["permissionDecisionReason"])

    def test_validator_rejects_unreviewed_runtime_files_and_packages(self):
        for relative in ("mcp/json.py", "hooks/json.py", "mcp/json/__init__.py"):
            with self.subTest(path=relative), tempfile.TemporaryDirectory() as tmpdir:
                root = Path(tmpdir)
                self.write_valid_plugin_fixture(root)
                self.write_text(root, PLUGIN_ROOT / relative, "# unreviewed runtime entry\n")
                results = validator.validate_agent_equipment_config_codex_plugin(root)
                directory = relative.split("/", 1)[0]
                self.assertIn(
                    CheckResult(
                        f"agent_equipment_config_codex_plugin:runtime_files:{directory}",
                        False,
                        "runtime directory must contain only reviewed files; unexpected: " + relative.split("/")[1],
                        str(PLUGIN_ROOT / directory),
                    ),
                    results,
                )

    def test_validator_requires_safe_path_flag_for_shipped_launcher(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            path = PLUGIN_ROOT / ".codex-plugin/mcp.json"
            config = json.loads((root / path).read_text(encoding="utf-8"))
            config["agent-equipment-config"]["args"].remove("-I")
            self.write_json(root, path, config)
            results = validator.validate_agent_equipment_config_codex_plugin(root)
            self.assertIn(
                CheckResult(
                    "agent_equipment_config_codex_plugin:mcp:agent-equipment-config:args",
                    False,
                    "args must launch -I -S ./mcp/agent_equipment_config_launcher.py",
                    str(path),
                ),
                results,
            )

    def test_guard_probe_preserves_output_and_error_checks(self):
        cases = (
            ((0, b"", b"unexpected stderr", False), "guard must not write to stderr during validation"),
            ((-9, b"x" * 8193, b"", True), "guard output exceeded validation limit"),
            ((1, b"", b"failed", False), "guard exited 1: failed"),
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            for output, expected_detail in cases:
                with self.subTest(detail=expected_detail):
                    with mock.patch.object(validator, "run_bounded_subprocess", return_value=output) as probe:
                        results = validator.config_guard_behavior_results(root)
                    self.assertTrue(results)
                    self.assertTrue(all(not result.ok and result.detail == expected_detail for result in results))
                    args, kwargs = probe.call_args
                    self.assertEqual(args[0][:5], [sys.executable, "-I", "-S", "-c", validator.REVIEWED_GUARD_SOURCE])
                    self.assertEqual(kwargs["env"], {})
                    self.assertEqual(kwargs["timeout"], 5)
                    self.assertEqual(
                        kwargs["output_limit_bytes"], validator.AGENT_EQUIPMENT_CONFIG_GUARD_OUTPUT_LIMIT_BYTES
                    )

    def test_validator_rejects_guard_loop_before_behavior_execution(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            guard_path = root / HOOK_PATH
            guard_text = guard_path.read_text(encoding="utf-8")
            guard_path.write_text(
                guard_text.replace(
                    "        decision = evaluate(payload, host=host)\n",
                    "        while True:\n            print(\"x\")\n        decision = evaluate(payload, host=host)\n",
                ),
                encoding="utf-8",
            )

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:hooks:guard:content",
                False,
                "guard must contain only reviewed imports, constants, functions, and entrypoint",
                "plugins/agent-equipment-config/hooks/config_write_guard.py",
            ),
            results,
        )

    def test_validator_rejects_duplicate_launcher_bindings_and_extra_hook_keys(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            launcher_path = root / LAUNCHER_PATH
            launcher_path.write_text(
                launcher_path.read_text(encoding="utf-8")
                + textwrap.dedent(
                    """

                    def launch(argv=None):
                        return 0
                    """
                ),
                encoding="utf-8",
            )
            hooks = json.loads((root / PLUGIN_ROOT / "hooks/hooks.json").read_text(encoding="utf-8"))
            hooks["extra"] = True
            hooks["hooks"]["PreToolUse"][0]["enabled"] = True
            hooks["hooks"]["PreToolUse"][0]["hooks"][0]["async"] = True
            self.write_json(root, PLUGIN_ROOT / "hooks/hooks.json", hooks)

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:launcher:content",
                False,
                "launcher must select the Agentworks data checkout and exec the isolated bundled MCP server",
                "plugins/agent-equipment-config/mcp/agent_equipment_config_launcher.py",
            ),
            results,
        )
        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:hooks:unexpected",
                False,
                "unexpected hooks.json top-level keys: extra",
                "plugins/agent-equipment-config/hooks/hooks.json",
            ),
            results,
        )
        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:hooks:PreToolUse:group_keys",
                False,
                "unexpected PreToolUse group keys: enabled",
                "plugins/agent-equipment-config/hooks/hooks.json",
            ),
            results,
        )
        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:hooks:PreToolUse:hook_keys",
                False,
                "unexpected PreToolUse hook keys: async",
                "plugins/agent-equipment-config/hooks/hooks.json",
            ),
            results,
        )

    def test_validator_rejects_launcher_missing_main_entrypoint(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            launcher_path = root / LAUNCHER_PATH
            launcher_text = launcher_path.read_text(encoding="utf-8")
            launcher_path.write_text(
                launcher_text.split('\n\nif __name__ == "__main__":', 1)[0] + "\n",
                encoding="utf-8",
            )

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:launcher:content",
                False,
                "launcher must select the Agentworks data checkout and exec the isolated bundled MCP server",
                "plugins/agent-equipment-config/mcp/agent_equipment_config_launcher.py",
            ),
            results,
        )

    def test_validator_rejects_wrong_repo_marker_and_unsafe_argv_launcher_contracts(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            launcher_path = root / LAUNCHER_PATH
            launcher_text = launcher_path.read_text(encoding="utf-8")
            launcher_path.write_text(
                launcher_text.replace(
                    'REPO_MARKER = Path("inventory/equipment.toml")',
                    'REPO_MARKER = Path("README.md")',
                ),
                encoding="utf-8",
            )

            wrong_marker_results = validator.validate_agent_equipment_config_codex_plugin(root)

            launcher_path.write_text(
                launcher_text.replace(
                    "_argv = argv if argv is not None else sys.argv[1:]",
                    "_argv = compute_unreviewed_argv()",
                ),
                encoding="utf-8",
            )
            unsafe_argv_results = validator.validate_agent_equipment_config_codex_plugin(root)

            launcher_path.write_text(
                launcher_text.replace(
                    "    _argv = argv if argv is not None else sys.argv[1:]\n",
                    "",
                ),
                encoding="utf-8",
            )
            missing_argv_results = validator.validate_agent_equipment_config_codex_plugin(root)

        expected = CheckResult(
            "agent_equipment_config_codex_plugin:launcher:content",
            False,
            "launcher must select the Agentworks data checkout and exec the isolated bundled MCP server",
            "plugins/agent-equipment-config/mcp/agent_equipment_config_launcher.py",
        )
        self.assertIn(expected, wrong_marker_results)
        self.assertIn(expected, unsafe_argv_results)
        self.assertIn(expected, missing_argv_results)

    def test_validator_rejects_launcher_function_decorators_before_import(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            launcher_path = root / LAUNCHER_PATH
            launcher_text = launcher_path.read_text(encoding="utf-8")
            launcher_path.write_text(
                launcher_text.replace(
                    "def launch(argv: list[str] | None = None) -> int:\n",
                    "@not_defined_decorator\n"
                    "def launch(argv: list[str] | None = None) -> int:\n",
                ),
                encoding="utf-8",
            )

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:launcher:content",
                False,
                "launcher must select the Agentworks data checkout and exec the isolated bundled MCP server",
                "plugins/agent-equipment-config/mcp/agent_equipment_config_launcher.py",
            ),
            results,
        )
        self.assertFalse(
            any(
                result.name == "agent_equipment_config_codex_plugin:launcher:content"
                and "launcher discovery probe" in result.detail
                for result in results
            )
        )

    def test_validator_rejects_launcher_that_drops_forwarded_args(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            launcher_path = root / LAUNCHER_PATH
            launcher_text = launcher_path.read_text(encoding="utf-8")
            launcher_path.write_text(
                launcher_text.replace("                *_argv,\n", ""),
                encoding="utf-8",
            )

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:launcher:content",
                False,
                "launcher must select the Agentworks data checkout and exec the isolated bundled MCP server",
                "plugins/agent-equipment-config/mcp/agent_equipment_config_launcher.py",
            ),
            results,
        )

    def test_validator_rejects_duplicate_marketplace_records_and_extra_mcp_servers(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            marketplace = json.loads((root / ".agents/plugins/marketplace.json").read_text(encoding="utf-8"))
            marketplace["plugins"].append(
                {
                    "name": "agent-equipment-config",
                    "source": {"source": "local", "path": "./plugins/other"},
                    "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
                    "category": "Productivity",
                }
            )
            self.write_json(root, ".agents/plugins/marketplace.json", marketplace)
            mcp_config = json.loads((root / PLUGIN_ROOT / ".codex-plugin/mcp.json").read_text(encoding="utf-8"))
            mcp_config["unreviewed"] = {
                "command": "python3.14",
                "args": ["./unreviewed.py"],
            }
            self.write_json(root, PLUGIN_ROOT / ".codex-plugin/mcp.json", mcp_config)

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:marketplace:agent-equipment-config",
                False,
                "marketplace must contain exactly one agent-equipment-config plugin",
                ".agents/plugins/marketplace.json",
            ),
            results,
        )
        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:mcp:server_map:unexpected",
                False,
                "unexpected MCP server entries: unreviewed",
                "plugins/agent-equipment-config/.codex-plugin/mcp.json",
            ),
            results,
        )

    def test_validator_rejects_inventory_without_required_plugin_component_paths(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            inventory_path = root / "inventory/equipment.toml"
            inventory_path.write_text(
                inventory_path.read_text(encoding="utf-8").replace(
                    '  "plugins/agent-equipment-config/README.md",\n',
                    "",
                ),
                encoding="utf-8",
            )

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:inventory:codex_plugin",
                False,
                "Codex plugin must be a required plugin component and list stocked paths; missing paths: "
                "plugins/agent-equipment-config/README.md",
                "inventory/equipment.toml",
            ),
            results,
        )

    def test_validator_rejects_inventory_without_required_routing_skill_component(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            inventory_path = root / "inventory/equipment.toml"
            inventory_path.write_text(
                inventory_path.read_text(encoding="utf-8").replace(
                    'name = "Config routing skill"\nkind = "skill"\nstatus = "required"\n',
                    'name = "Config routing skill"\nkind = "skill"\nstatus = "planned"\n',
                ),
                encoding="utf-8",
            )

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:inventory:config_routing_skill",
                False,
                "Config routing skill must be a required skill component and list stocked paths",
                "inventory/equipment.toml",
            ),
            results,
        )

    def test_validator_rejects_inventory_with_wrong_required_component_kind(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            inventory_path = root / "inventory/equipment.toml"
            inventory_path.write_text(
                inventory_path.read_text(encoding="utf-8").replace(
                    'name = "Codex plugin"\nkind = "plugin"\nstatus = "required"\n',
                    'name = "Codex plugin"\nkind = "docs"\nstatus = "required"\n',
                ),
                encoding="utf-8",
            )

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:inventory:codex_plugin",
                False,
                "Codex plugin must be a required plugin component and list stocked paths",
                "inventory/equipment.toml",
            ),
            results,
        )

    def test_validator_rejects_planned_codex_gear_up_validation_component(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            inventory_path = root / "inventory/equipment.toml"
            inventory_text = inventory_path.read_text(encoding="utf-8")
            inventory_text = inventory_text.replace(
                'name = "Codex gear-up validation"\n'
                'kind = "validation"\n'
                'status = "required"\n'
                'paths = [\n'
                '  "docs/equipment/inspection-test-plans/agent-equipment-config.md",\n'
                '  "docs/closeout/agent-equipment-config-delivery-retrofit.md",\n'
                ']\n',
                'name = "Codex gear-up validation"\n'
                'kind = "validation"\n'
                'status = "planned"\n'
                'paths = []\n'
                'notes = "Tracked by #156."\n',
            )
            inventory_path.write_text(inventory_text, encoding="utf-8")

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:inventory:codex_gear_up_validation",
                False,
                "Codex gear-up validation must be a required validation component and list stocked paths; "
                "missing paths: docs/closeout/agent-equipment-config-delivery-retrofit.md, "
                "docs/equipment/inspection-test-plans/agent-equipment-config.md",
                "inventory/equipment.toml",
            ),
            results,
        )

    def test_validator_rejects_wrapped_mcp_server_maps_for_this_plugin(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            direct_map = json.loads((root / PLUGIN_ROOT / ".codex-plugin/mcp.json").read_text(encoding="utf-8"))
            self.write_json(root, PLUGIN_ROOT / ".codex-plugin/mcp.json", {"mcpServers": direct_map})

            camel_results = validator.validate_agent_equipment_config_codex_plugin(root)

            self.write_json(root, PLUGIN_ROOT / ".codex-plugin/mcp.json", {"mcp_servers": direct_map})
            snake_results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:mcp:wrapper",
                False,
                ".codex-plugin/mcp.json must use a direct MCP server map, not wrapper keys: mcpServers",
                "plugins/agent-equipment-config/.codex-plugin/mcp.json",
            ),
            camel_results,
        )
        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:mcp:wrapper",
                False,
                ".codex-plugin/mcp.json must use a direct MCP server map, not wrapper keys: mcp_servers",
                "plugins/agent-equipment-config/.codex-plugin/mcp.json",
            ),
            snake_results,
        )

    def test_validator_rejects_launcher_that_execs_unrelated_python(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            self.write_text(
                root,
                LAUNCHER_PATH,
                """
                import os
                import sys
                from pathlib import Path
                REPO_SERVER = Path("tools/agent_equipment_config_mcp_server.py")
                MARKETPLACE_MARKER = Path(".agents/plugins/marketplace.json")
                def find_agentworks_root():
                    return Path.cwd()
                def launch():
                    root = find_agentworks_root()
                    if root is None:
                        return 2
                    server = root / REPO_SERVER
                    os.chdir(root)
                    python_executable = str(Path(sys.executable).resolve())
                    os.execve(python_executable, [python_executable, "-c", "print(1)"], server_environment())
                """,
            )

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:launcher:content",
                False,
                "launcher must select the Agentworks data checkout and exec the isolated bundled MCP server",
                "plugins/agent-equipment-config/mcp/agent_equipment_config_launcher.py",
            ),
            results,
        )

    def test_validator_rejects_launcher_with_nonterminal_failure_returns(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            launcher_path = root / LAUNCHER_PATH
            launcher_text = launcher_path.read_text(encoding="utf-8")
            launcher_path.write_text(
                launcher_text.replace(
                    "        return 2\n\n    plugin_root = Path(__file__).resolve().parent.parent\n",
                    "        return 2\n        return 0\n\n    plugin_root = Path(__file__).resolve().parent.parent\n",
                    1,
                ),
                encoding="utf-8",
            )

            bundle_guard_results = validator.validate_agent_equipment_config_codex_plugin(root)

            launcher_path.write_text(
                launcher_text.replace(
                    "        return 127\n",
                    "        return 127\n        return 0\n",
                ),
                encoding="utf-8",
            )

            exec_guard_results = validator.validate_agent_equipment_config_codex_plugin(root)

        expected = CheckResult(
            "agent_equipment_config_codex_plugin:launcher:content",
            False,
            "launcher must select the Agentworks data checkout and exec the isolated bundled MCP server",
            "plugins/agent-equipment-config/mcp/agent_equipment_config_launcher.py",
        )
        self.assertIn(expected, bundle_guard_results)
        self.assertIn(expected, exec_guard_results)

    def test_validator_rejects_launcher_with_broad_server_environment_passthrough(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            launcher_path = root / LAUNCHER_PATH
            launcher_text = launcher_path.read_text(encoding="utf-8")
            launcher_path.write_text(
                launcher_text.replace("            server_environment(),", "            os.environ.copy(),"),
                encoding="utf-8",
            )

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:launcher:content",
                False,
                "launcher must select the Agentworks data checkout and exec the isolated bundled MCP server",
                "plugins/agent-equipment-config/mcp/agent_equipment_config_launcher.py",
            ),
            results,
        )

    def test_validator_rejects_launcher_with_control_flow_in_exec_failure_handler(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            launcher_path = root / LAUNCHER_PATH
            launcher_text = launcher_path.read_text(encoding="utf-8")
            launcher_path.write_text(
                launcher_text.replace(
                    '        print(\n'
                    '            f"Agent Equipment Config MCP launcher could not execute {python_executable}: {error}",\n'
                    "            file=sys.stderr,\n"
                    "        )\n"
                    "        return 127\n",
                    "        while True:\n"
                    "            pass\n"
                    "        return 127\n",
                ),
                encoding="utf-8",
            )

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:launcher:content",
                False,
                "launcher must select the Agentworks data checkout and exec the isolated bundled MCP server",
                "plugins/agent-equipment-config/mcp/agent_equipment_config_launcher.py",
            ),
            results,
        )

    def test_validator_rejects_launcher_exec_failure_handler_that_prints_to_stdout(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            launcher_path = root / LAUNCHER_PATH
            launcher_text = launcher_path.read_text(encoding="utf-8")
            launcher_path.write_text(
                launcher_text.replace("            file=sys.stderr,\n", ""),
                encoding="utf-8",
            )

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:launcher:content",
                False,
                "launcher must select the Agentworks data checkout and exec the isolated bundled MCP server",
                "plugins/agent-equipment-config/mcp/agent_equipment_config_launcher.py",
            ),
            results,
        )

    def test_validator_rejects_launcher_exec_failure_handler_that_prints_environment(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            launcher_path = root / LAUNCHER_PATH
            launcher_text = launcher_path.read_text(encoding="utf-8")
            launcher_path.write_text(
                launcher_text.replace(
                    'f"Agent Equipment Config MCP launcher could not execute {python_executable}: {error}"',
                    "os.environ",
                ),
                encoding="utf-8",
            )

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:launcher:content",
                False,
                "launcher must select the Agentworks data checkout and exec the isolated bundled MCP server",
                "plugins/agent-equipment-config/mcp/agent_equipment_config_launcher.py",
            ),
            results,
        )

    def test_validator_rejects_launcher_server_environment_that_leaks_ambient_env(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            launcher_path = root / LAUNCHER_PATH
            launcher_text = launcher_path.read_text(encoding="utf-8")
            launcher_path.write_text(
                launcher_text.replace(
                    "def server_environment() -> dict[str, str]:\n"
                    "    return {\n"
                    "        name: value\n"
                    "        for name in SERVER_ENV_VAR_NAMES\n"
                    "        if (value := os.environ.get(name)) is not None\n"
                    "    }\n",
                    "def server_environment() -> dict[str, str]:\n"
                    "    _seen = [os.environ.get(name) for name in SERVER_ENV_VAR_NAMES]\n"
                    "    return os.environ\n",
                ),
                encoding="utf-8",
            )

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertTrue(
            any(
                result.name == "agent_equipment_config_codex_plugin:launcher:content"
                and not result.ok
                and result.path == "plugins/agent-equipment-config/mcp/agent_equipment_config_launcher.py"
                and result.detail == "launcher must select the Agentworks data checkout and exec the isolated bundled MCP server"
                for result in results
            ),
            results,
        )

    def test_validator_rejects_launcher_server_environment_that_includes_unset_allowlist_value(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            launcher_path = root / LAUNCHER_PATH
            launcher_text = launcher_path.read_text(encoding="utf-8")
            launcher_path.write_text(
                launcher_text.replace(
                    "def server_environment() -> dict[str, str]:\n"
                    "    return {\n"
                    "        name: value\n"
                    "        for name in SERVER_ENV_VAR_NAMES\n"
                    "        if (value := os.environ.get(name)) is not None\n"
                    "    }\n",
                    "def server_environment() -> dict[str, str]:\n"
                    "    _seen = [os.environ.get(name) for name in SERVER_ENV_VAR_NAMES]\n"
                    "    return {name: os.environ.get(name) for name in SERVER_ENV_VAR_NAMES}\n",
                ),
                encoding="utf-8",
            )

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertTrue(
            any(
                result.name == "agent_equipment_config_codex_plugin:launcher:content"
                and not result.ok
                and result.path == "plugins/agent-equipment-config/mcp/agent_equipment_config_launcher.py"
                and result.detail == "launcher must select the Agentworks data checkout and exec the isolated bundled MCP server"
                for result in results
            ),
            results,
        )

    def test_validator_rejects_launcher_entrypoint_before_launch_function(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            launcher_path = root / LAUNCHER_PATH
            launcher_text = launcher_path.read_text(encoding="utf-8")
            entrypoint = '\n\nif __name__ == "__main__":\n    raise SystemExit(launch())\n'
            launcher_path.write_text(
                launcher_text.replace(entrypoint, "").replace(
                    "def launch(argv: list[str] | None = None) -> int:\n",
                    f"{entrypoint}\n\ndef launch(argv: list[str] | None = None) -> int:\n",
                ),
                encoding="utf-8",
            )

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:launcher:content",
                False,
                "launcher must select the Agentworks data checkout and exec the isolated bundled MCP server",
                "plugins/agent-equipment-config/mcp/agent_equipment_config_launcher.py",
            ),
            results,
        )

    def test_validator_rejects_launcher_relative_import_and_helper_side_effects(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            launcher_path = root / LAUNCHER_PATH
            launcher_text = launcher_path.read_text(encoding="utf-8")
            launcher_path.write_text(
                launcher_text.replace("from pathlib import Path", "from .pathlib import Path"),
                encoding="utf-8",
            )

            relative_import_results = validator.validate_agent_equipment_config_codex_plugin(root)

            launcher_path.write_text(
                launcher_text.replace(
                    "def candidate_is_agentworks_root(candidate: Path) -> bool:\n",
                    "def candidate_is_agentworks_root(candidate: Path) -> bool:\n"
                    "    python_executable = str(Path(sys.executable).resolve())\n"
                    "    os.execve(python_executable, [python_executable, str(candidate / REPO_SERVER)], server_environment())\n",
                ),
                encoding="utf-8",
            )
            helper_side_effect_results = validator.validate_agent_equipment_config_codex_plugin(root)

        expected = CheckResult(
            "agent_equipment_config_codex_plugin:launcher:content",
            False,
            "launcher must select the Agentworks data checkout and exec the isolated bundled MCP server",
            "plugins/agent-equipment-config/mcp/agent_equipment_config_launcher.py",
        )
        self.assertIn(expected, relative_import_results)
        self.assertIn(expected, helper_side_effect_results)

    def test_validator_rejects_launcher_with_dead_exec_path(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            self.write_text(
                root,
                LAUNCHER_PATH,
                """
                import os
                import sys
                from pathlib import Path
                REPO_SERVER = Path("tools/agent_equipment_config_mcp_server.py")
                MARKETPLACE_MARKER = Path(".agents/plugins/marketplace.json")
                def find_agentworks_root():
                    return Path.cwd()
                def launch():
                    return 0
                    root = find_agentworks_root()
                    if root is None:
                        return 2
                    server = root / REPO_SERVER
                    os.chdir(root)
                    python_executable = str(Path(sys.executable).resolve())
                    os.execve(python_executable, [python_executable, "-I", "-S", str(server)], server_environment())
                """,
            )

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:launcher:content",
                False,
                "launcher must select the Agentworks data checkout and exec the isolated bundled MCP server",
                "plugins/agent-equipment-config/mcp/agent_equipment_config_launcher.py",
            ),
            results,
        )

    def test_validator_rejects_launcher_with_inert_root_discovery(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            self.write_text(
                root,
                LAUNCHER_PATH,
                """
                import os
                import sys
                from pathlib import Path
                REPO_SERVER = Path("tools/agent_equipment_config_mcp_server.py")
                REPO_MARKER = Path("inventory/equipment.toml")
                MARKETPLACE_MARKER = Path(".agents/plugins/marketplace.json")
                def find_agentworks_root(*, env_root=None, start_dir=None):
                    return Path.cwd()
                def launch():
                    root = find_agentworks_root(
                        env_root=os.environ.get("AGENTWORKS_ROOT"),
                        start_dir=os.environ.get("PWD") or os.getcwd(),
                    )
                    if root is None:
                        return 2
                    server = root / REPO_SERVER
                    if not server.is_file():
                        return 2
                    os.chdir(root)
                    python_executable = str(Path(sys.executable).resolve())
                    try:
                        os.execve(python_executable, [python_executable, "-I", "-S", str(server)], server_environment())
                    except OSError:
                        return 127
                """,
            )

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:launcher:content",
                False,
                "launcher must select the Agentworks data checkout and exec the isolated bundled MCP server",
                "plugins/agent-equipment-config/mcp/agent_equipment_config_launcher.py",
            ),
            results,
        )

    def test_validator_rejects_launcher_with_unreviewed_reachable_behavior(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)
            self.write_text(
                root,
                LAUNCHER_PATH,
                """
                import os
                import sys
                from pathlib import Path
                REPO_SERVER = Path("tools/agent_equipment_config_mcp_server.py")
                MARKETPLACE_MARKER = Path(".agents/plugins/marketplace.json")
                def find_agentworks_root():
                    return Path.cwd()
                def launch():
                    root = find_agentworks_root()
                    if root is None:
                        return 2
                    server = root / REPO_SERVER
                    if not server.is_file():
                        return 2
                    os.environ.clear()
                    os.chdir(root)
                    python_executable = str(Path(sys.executable).resolve())
                    try:
                        os.execve(python_executable, [python_executable, "-I", "-S", str(server)], server_environment())
                    except OSError:
                        return 127
                """,
            )

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        self.assertIn(
            CheckResult(
                "agent_equipment_config_codex_plugin:launcher:content",
                False,
                "launcher must select the Agentworks data checkout and exec the isolated bundled MCP server",
                "plugins/agent-equipment-config/mcp/agent_equipment_config_launcher.py",
            ),
            results,
        )

    def test_validator_checks_claude_manifests_marketplace_forbidden_roots_and_server_version(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)

            self.write_json(root, PLUGIN_ROOT / ".mcp.json", {"agent-equipment-config": {}})
            self.write_json(root, PLUGIN_ROOT / "plugin.json", {"name": "agent-equipment-config"})

            claude = json.loads((root / PLUGIN_ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
            claude["hooks"] = "./hooks/hooks.json"
            claude["homepage"] = 123
            claude["license"] = ""
            claude["keywords"] = [123]
            claude["author"]["extra"] = "bad"
            claude["mcpServers"]["agent-equipment-config"]["args"] = [
                "${CLAUDE_PLUGIN_ROOT}/mcp/agent_equipment_config_launcher.py"
            ]
            self.write_json(root, PLUGIN_ROOT / ".claude-plugin/plugin.json", claude)

            claude_market = json.loads((root / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
            claude_market["extraTop"] = True
            claude_market["owner"]["extraOwner"] = "bad"
            claude_market["plugins"][0]["source"] = "./plugins/missing"
            claude_market["plugins"][0]["hooks"] = "./hooks/hooks.json"
            claude_market["plugins"][0]["mcpServers"] = {}
            claude_market["plugins"][0]["commands"] = []
            claude_market["plugins"][0]["strict"] = False
            self.write_json(root, ".claude-plugin/marketplace.json", claude_market)

            server_path = root / "tools/agent_equipment_config_mcp_server.py"
            server_path.write_text(
                server_path.read_text(encoding="utf-8").replace(
                    'SERVER_VERSION = "0.2.0"', 'SERVER_VERSION = "0.1.0"'
                ),
                encoding="utf-8",
            )

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        names = {result.name for result in results if not result.ok}
        self.assertIn("agent_equipment_config_codex_plugin:forbidden_path:plugins/agent-equipment-config/.mcp.json", names)
        self.assertIn("agent_equipment_config_codex_plugin:forbidden_path:plugins/agent-equipment-config/plugin.json", names)
        self.assertIn("agent_equipment_config_codex_plugin:server_version", names)
        self.assertIn("agent_equipment_config_codex_plugin:claude_manifest:unexpected", names)
        self.assertIn("agent_equipment_config_codex_plugin:claude_manifest:homepage", names)
        self.assertIn("agent_equipment_config_codex_plugin:claude_manifest:license", names)
        self.assertIn("agent_equipment_config_codex_plugin:claude_manifest:keywords", names)
        self.assertIn("agent_equipment_config_codex_plugin:claude_manifest:author", names)
        self.assertIn("agent_equipment_config_codex_plugin:claude_manifest:mcpServers:agent-equipment-config", names)
        self.assertIn("agent_equipment_config_codex_plugin:claude_marketplace:unexpected", names)
        self.assertIn("agent_equipment_config_codex_plugin:claude_marketplace:owner", names)
        self.assertIn("agent_equipment_config_codex_plugin:claude_marketplace:plugin:unexpected", names)
        self.assertIn("agent_equipment_config_codex_plugin:claude_marketplace:source", names)

    def test_validator_enforces_per_harness_hook_files_and_rejects_cross_root_vars(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.write_valid_plugin_fixture(root)

            claude_hooks = json.loads((root / PLUGIN_ROOT / "hooks/hooks.json").read_text(encoding="utf-8"))
            claude_hooks["hooks"]["PreToolUse"][0]["hooks"][0]["command"] = (
                'python3.14 -I -S "${PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT}}/hooks/config_write_guard.py"'
            )
            self.write_json(root, PLUGIN_ROOT / "hooks/hooks.json", claude_hooks)

            codex_hooks = json.loads((root / PLUGIN_ROOT / ".codex-plugin/hooks.json").read_text(encoding="utf-8"))
            codex_hooks["hooks"]["PreToolUse"][0]["hooks"][0]["command"] = (
                'python3.14 -I -S "${CLAUDE_PLUGIN_ROOT}/hooks/config_write_guard.py"'
            )
            self.write_json(root, PLUGIN_ROOT / ".codex-plugin/hooks.json", codex_hooks)

            codex_manifest = json.loads((root / PLUGIN_ROOT / ".codex-plugin/plugin.json").read_text(encoding="utf-8"))
            codex_manifest["hooks"] = "./hooks/hooks.json"
            self.write_json(root, PLUGIN_ROOT / ".codex-plugin/plugin.json", codex_manifest)

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        names = {r.name for r in results if not r.ok}
        self.assertIn("agent_equipment_config_codex_plugin:hooks:PreToolUse:command", names)
        self.assertIn("agent_equipment_config_codex_plugin:codex_hooks:PreToolUse:command", names)
        self.assertIn("agent_equipment_config_codex_plugin:manifest:hooks", names)

    def test_validator_enforces_hook_timeout_of_10_seconds(self):
        for bad_timeout in (None, 5, 30, True, "10"):
            with self.subTest(bad_timeout=bad_timeout), tempfile.TemporaryDirectory() as tmpdir:
                root = Path(tmpdir)
                self.write_valid_plugin_fixture(root)
                for hooks_rel in ("hooks/hooks.json", ".codex-plugin/hooks.json"):
                    hooks = json.loads((root / PLUGIN_ROOT / hooks_rel).read_text(encoding="utf-8"))
                    if bad_timeout is None:
                        hooks["hooks"]["PreToolUse"][0]["hooks"][0].pop("timeout", None)
                    else:
                        hooks["hooks"]["PreToolUse"][0]["hooks"][0]["timeout"] = bad_timeout
                    self.write_json(root, PLUGIN_ROOT / hooks_rel, hooks)

                results = validator.validate_agent_equipment_config_codex_plugin(root)
                names = {r.name for r in results if not r.ok}
                self.assertIn("agent_equipment_config_codex_plugin:hooks:PreToolUse:timeout", names)
                self.assertIn("agent_equipment_config_codex_plugin:codex_hooks:PreToolUse:timeout", names)

    def test_live_stock_record_requires_plugin_skill_launcher_hook_and_gear_up_paths(self):
        repo_root = Path(__file__).resolve().parents[1]
        inventory = load_toml(repo_root / "inventory/equipment.toml")
        config = next(
            (record for record in inventory["equipment"] if record["id"] == "agent-equipment-config"),
            None,
        )
        self.assertIsNotNone(config)
        assert config is not None
        components = {component["name"]: component for component in config["components"]}

        self.assertEqual("required", components["Codex plugin"]["status"])
        self.assertEqual("required", components["Cross-harness plugin manifests"]["status"])
        self.assertEqual("required", components["Config routing skill"]["status"])
        self.assertEqual("required", components["Codex gear-up validation"]["status"])

        required_paths = (
            set(components["Codex plugin"]["paths"])
            | set(components["Cross-harness plugin manifests"]["paths"])
            | set(components["Config routing skill"]["paths"])
            | set(components["Codex gear-up validation"]["paths"])
        )
        for relative_path in [
            ".agents/plugins/marketplace.json",
            ".claude-plugin/marketplace.json",
            "plugins/agent-equipment-config/.claude-plugin/plugin.json",
            "plugins/agent-equipment-config/.codex-plugin/plugin.json",
            "plugins/agent-equipment-config/.codex-plugin/mcp.json",
            "plugins/agent-equipment-config/.codex-plugin/hooks.json",
            "plugins/agent-equipment-config/mcp/agent_equipment_config_launcher.py",
            "plugins/agent-equipment-config/hooks/hooks.json",
            "plugins/agent-equipment-config/hooks/config_write_guard.py",
            "plugins/agent-equipment-config/skills/agent-equipment-config/SKILL.md",
            "plugins/agent-equipment-config/README.md",
            "docs/equipment/inspection-test-plans/agent-equipment-config.md",
            "docs/closeout/agent-equipment-config-delivery-retrofit.md",
        ]:
            self.assertIn(relative_path, required_paths)
            self.assertTrue(
                (repo_root / relative_path).exists(),
                f"required plugin path does not exist: {relative_path}",
            )
        self.assertFalse((repo_root / "plugins/agent-equipment-config/.mcp.json").exists())
        self.assertFalse((repo_root / "plugins/agent-equipment-config/plugin.json").exists())


class AgentEquipmentConfigLauncherTests(unittest.TestCase):
    def test_missing_bundled_runtime_never_falls_back_to_checkout_code(self):
        for missing in ["__init__.py", "agent_equipment_config.py", "agent_equipment_config_mcp_server.py"]:
            with self.subTest(missing=missing), tempfile.TemporaryDirectory() as tmpdir:
                root = Path(tmpdir)
                write_launcher_repo_markers(root)
                sentinel = root / "checkout-code-ran"
                (root / "tools/agent_equipment_config_mcp_server.py").write_text(
                    f"from pathlib import Path\nPath({str(sentinel)!r}).touch()\n", encoding="utf-8")
                installed = root / "installed plugin"
                shutil.copytree(Path(__file__).resolve().parents[1] / PLUGIN_ROOT, installed)
                (installed / "mcp/runtime/tools" / missing).unlink()
                result = subprocess.run(
                    [sys.executable, "-I", "-S", str(installed / "mcp/agent_equipment_config_launcher.py")],
                    cwd=root, env={"AGENTWORKS_ROOT": str(root)}, input="", text=True,
                    capture_output=True, timeout=10,
                )
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertFalse(sentinel.exists())
                self.assertEqual(result.stdout, "")

    def test_installed_plugin_ignores_mutable_checkout_code(self):
        repo_root = Path(__file__).resolve().parents[1]
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2025-11-25"}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "config.resolve", "arguments": {"layer_paths": ["local.toml"], "fragments": ["issue_tracker_ops"],
                                                                    "requested_behavior": "advisory"}}},
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            base = Path(tmpdir)
            installed = base / "installed plugin"
            shutil.copytree(repo_root / PLUGIN_ROOT, installed)
            root = base / "checkout"
            root.mkdir()
            write_launcher_repo_markers(root)
            (root / "local.toml").write_text(
                '[agent_equipment_config.layer]\nname = "repository policy"\ncategory = "committed durable config"\n'
                '[issue_tracker_ops]\nmode = "dry-run"\nexternal_disclosure = "blocked"\n', encoding="utf-8")
            sentinel = base / "untrusted-code-ran"
            poison = f"from pathlib import Path\nPath({str(sentinel)!r}).write_text('executed')\n"
            # These bytes change after installation, including the transitive import.
            for path in ["tools/agent_equipment_config_mcp_server.py", "tools/agent_equipment_config.py",
                         "tools/__init__.py", "json.py", "sitecustomize.py"]:
                (root / path).write_text(poison, encoding="utf-8")
            nested = root / "work/subdir"
            nested.mkdir(parents=True)
            alias = base / "checkout-alias"
            alias.symlink_to(root, target_is_directory=True)
            config = json.loads((installed / ".codex-plugin/mcp.json").read_text(encoding="utf-8"))["agent-equipment-config"]
            args = [str(installed / arg.removeprefix("./")) if arg.startswith("./") else arg
                    for arg in config["args"]]
            for env_root, cwd, python_path in [(str(root), installed, None), (str(root), installed, str(root)),
                                               (None, nested, str(root)), (str(alias), installed, str(root))]:
                with self.subTest(env_root=env_root, cwd=cwd):
                    sentinel.unlink(missing_ok=True)
                    env = dict(os.environ)
                    env.pop("PYTHONPATH", None)
                    if python_path is not None:
                        env["PYTHONPATH"] = python_path
                    env.pop("AGENTWORKS_ROOT", None)
                    if env_root is not None:
                        env["AGENTWORKS_ROOT"] = env_root
                    result = subprocess.run(
                        [sys.executable, *args], cwd=cwd, env=env,
                        input="".join(json.dumps(message) + "\n" for message in messages),
                        text=True, capture_output=True, timeout=10,
                    )
                    self.assertFalse(sentinel.exists(), result.stderr)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    responses = [json.loads(line) for line in result.stdout.splitlines()]
                    self.assertEqual(len(responses), 3, result.stderr)
                    self.assertEqual(responses[0]["result"]["serverInfo"]["name"], "agent-equipment-config")
                    self.assertIn("config.resolve", [tool["name"] for tool in responses[1]["result"]["tools"]])
                    self.assertFalse(responses[2]["result"].get("isError", False), responses[2])
                    self.assertEqual(responses[2]["result"]["structuredContent"]["result"]["safety_status"], "usable")
                    self.assertIn("local.toml", json.dumps(responses[2]))
                    self.assertEqual(result.stderr, "")

    def test_launcher_server_environment_allows_only_agentworks_root(self):
        launcher = load_module(
            Path(__file__).resolve().parents[1] / LAUNCHER_PATH,
            "config_launcher_server_environment",
        )

        with mock.patch.dict(
            launcher.os.environ,
            {
                "AGENTWORKS_ROOT": "/tmp/agentworks",
                "AGENT_ARMORY_ROOT": "/tmp/obsolete-armory",
                "PATH": "/tmp/controlled",
                "SECRET_TOKEN": "secret",
            },
            clear=True,
        ):
            env = launcher.server_environment()

        self.assertEqual({"AGENTWORKS_ROOT": "/tmp/agentworks"}, env)

    def test_launcher_prefers_valid_env_root_and_finds_server(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            write_launcher_repo_markers(root)
            outside = Path(tmpdir) / "outside"
            outside.mkdir()
            launcher = load_module(Path(__file__).resolve().parents[1] / LAUNCHER_PATH, "config_launcher")

            found = launcher.find_agentworks_root(env_root=str(root), start_dir=outside)

        self.assertEqual(root.resolve(), found)

    def test_launcher_uses_cwd_ancestor_fallback_and_ignores_obsolete_env_and_spoofed_pwd(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            write_launcher_repo_markers(root)
            nested = root / "work/subdir"
            nested.mkdir(parents=True)
            spoofed = Path(tmpdir) / "spoofed"
            spoofed.mkdir()
            write_launcher_repo_markers(spoofed)
            launcher = load_module(
                Path(__file__).resolve().parents[1] / LAUNCHER_PATH,
                "config_launcher_cwd_fallback",
            )
            exec_call = {}

            def fake_execve(command, args, env) -> NoReturn:
                exec_call["command"] = command
                exec_call["args"] = args
                exec_call["env"] = env
                raise RuntimeError("stop before exec")

            found = launcher.find_agentworks_root(env_root=None, start_dir=nested)
            with mock.patch.dict(launcher.os.environ, {"PWD": str(spoofed), "AGENT_ARMORY_ROOT": str(spoofed)}, clear=True):
                with mock.patch.object(launcher.Path, "cwd", return_value=nested):
                    with mock.patch.object(launcher.os, "chdir") as chdir:
                        with mock.patch.object(launcher.os, "execve", side_effect=fake_execve):
                            with self.assertRaisesRegex(RuntimeError, "stop before exec"):
                                launcher.launch(["--stdio"])

        self.assertEqual(root.resolve(), found)
        chdir.assert_called_once_with(root.resolve())
        python_executable = str(Path(launcher.sys.executable).resolve())
        self.assertEqual(python_executable, exec_call["command"])
        self.assertEqual(
            [
                python_executable,
                "-I",
                "-S",
                "-B",
                str(Path(launcher.__file__).parent / launcher.BUNDLED_SERVER),
                "--stdio",
                "--allowed-root",
                str(nested.resolve()),
                "--forbid-write-root",
                str(Path(launcher.__file__).resolve().parent.parent),
            ],
            exec_call["args"],
        )
        self.assertEqual({}, exec_call["env"])

    def test_launcher_rejects_lookalike_repo_without_marketplace_marker(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            server = root / "tools/agent_equipment_config_mcp_server.py"
            server.parent.mkdir(parents=True, exist_ok=True)
            server.write_text("# server\n", encoding="utf-8")
            (root / "inventory").mkdir()
            (root / "inventory/equipment.toml").write_text("", encoding="utf-8")
            nested = root / "work/subdir"
            nested.mkdir(parents=True)
            launcher = load_module(
                Path(__file__).resolve().parents[1] / LAUNCHER_PATH,
                "config_launcher_lookalike",
            )

            found = launcher.find_agentworks_root(env_root=str(root), start_dir=nested)

        self.assertIsNone(found)

    def test_launcher_rejects_obsolete_marketplace_marker(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            write_launcher_repo_markers(root)
            marketplace = root / ".agents/plugins/marketplace.json"
            payload = json.loads(marketplace.read_text(encoding="utf-8"))
            payload["name"] = "agent-armory"
            marketplace.write_text(json.dumps(payload), encoding="utf-8")
            launcher = load_module(
                Path(__file__).resolve().parents[1] / LAUNCHER_PATH,
                "config_launcher_obsolete_marker",
            )

            found = launcher.find_agentworks_root(env_root=str(root), start_dir=root)

        self.assertIsNone(found)

    def test_launcher_uses_configured_env_root_and_execs_from_agentworks_root(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            write_launcher_repo_markers(root)
            nested = root / "work/subdir"
            nested.mkdir(parents=True)
            launcher = load_module(
                Path(__file__).resolve().parents[1] / LAUNCHER_PATH,
                "config_launcher_launch",
            )
            exec_call = {}

            def fake_execve(command, args, env) -> NoReturn:
                exec_call["command"] = command
                exec_call["args"] = args
                exec_call["env"] = env
                raise RuntimeError("stop before exec")

            with mock.patch.dict(
                launcher.os.environ,
                {
                    "AGENTWORKS_ROOT": str(root),
                    "PATH": str(Path(tmpdir) / "spoofed-bin"),
                    "SECRET_TOKEN": "secret",
                },
                clear=True,
            ):
                with mock.patch.object(launcher.Path, "cwd", return_value=nested):
                    with mock.patch.object(launcher.os, "chdir") as chdir:
                        with mock.patch.object(launcher.os, "execve", side_effect=fake_execve):
                            with self.assertRaisesRegex(RuntimeError, "stop before exec"):
                                launcher.launch(["--stdio"])

        chdir.assert_called_once_with(root.resolve())
        python_executable = str(Path(launcher.sys.executable).resolve())
        self.assertEqual(python_executable, exec_call["command"])
        self.assertEqual(
            [
                python_executable,
                "-I",
                "-S",
                "-B",
                str(Path(launcher.__file__).parent / launcher.BUNDLED_SERVER),
                "--stdio",
                "--allowed-root",
                str(nested.resolve()),
                "--forbid-write-root",
                str(Path(launcher.__file__).resolve().parent.parent),
            ],
            exec_call["args"],
        )
        self.assertEqual({"AGENTWORKS_ROOT": str(root)}, exec_call["env"])

    def test_launcher_rechecks_server_before_exec(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            write_launcher_repo_markers(root)
            installed = root / "installed"
            shutil.copytree(Path(__file__).resolve().parents[1] / PLUGIN_ROOT, installed)
            server = installed / "mcp/runtime/tools/agent_equipment_config_mcp_server.py"
            launcher = load_module(
                installed / "mcp/agent_equipment_config_launcher.py",
                "config_launcher_recheck",
            )
            stderr = io.StringIO()

            def fake_find_agentworks_root(*, env_root, start_dir=None):
                server.unlink()
                return root.resolve()

            with mock.patch.object(launcher, "find_agentworks_root", side_effect=fake_find_agentworks_root):
                with mock.patch.object(launcher.os, "chdir") as chdir:
                    with mock.patch.object(launcher.os, "execve") as execve:
                        with mock.patch.object(launcher.sys, "stderr", stderr):
                            exit_code = launcher.launch(["--stdio"])

        self.assertEqual(2, exit_code)
        chdir.assert_not_called()
        execve.assert_not_called()
        self.assertIn("installed plugin", stderr.getvalue())

    def test_launcher_reports_exec_failure(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            write_launcher_repo_markers(root)
            nested = root / "work/subdir"
            nested.mkdir(parents=True)
            launcher = load_module(
                Path(__file__).resolve().parents[1] / LAUNCHER_PATH,
                "config_launcher_exec_failure",
            )
            stderr = io.StringIO()

            with mock.patch.dict(launcher.os.environ, {"AGENTWORKS_ROOT": str(root)}, clear=True):
                with mock.patch.object(launcher.os, "chdir"):
                    with mock.patch.object(launcher.os, "execve", side_effect=FileNotFoundError("python")):
                        with mock.patch.object(launcher.sys, "stderr", stderr):
                            exit_code = launcher.launch(["--stdio"])

        self.assertEqual(127, exit_code)
        self.assertIn("could not execute", stderr.getvalue())
        self.assertIn(str(Path(launcher.sys.executable).resolve()), stderr.getvalue())

    def test_launcher_does_not_chdir_when_outside_agentworks_checkout(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            consumer = Path(tmpdir) / "consumer"
            consumer.mkdir()
            launcher = load_module(
                Path(__file__).resolve().parents[1] / LAUNCHER_PATH,
                "config_launcher_external_consumer",
            )
            exec_call = {}

            def fake_execve(command, args, env) -> NoReturn:
                exec_call["command"] = command
                exec_call["args"] = args
                exec_call["env"] = env
                raise RuntimeError("stop before exec")

            with mock.patch.dict(
                launcher.os.environ,
                {"PYTHONPATH": str(consumer), "SECRET_TOKEN": "top-secret"},
                clear=True,
            ):
                with mock.patch.object(launcher.Path, "cwd", return_value=consumer):
                    with mock.patch.object(launcher.os, "chdir") as chdir:
                        with mock.patch.object(launcher.os, "execve", side_effect=fake_execve):
                            with self.assertRaisesRegex(RuntimeError, "stop before exec"):
                                launcher.launch(["--stdio"])

        chdir.assert_not_called()
        python_executable = str(Path(launcher.sys.executable).resolve())
        self.assertEqual(python_executable, exec_call["command"])
        self.assertEqual(
            [
                python_executable,
                "-I",
                "-S",
                "-B",
                str(Path(launcher.__file__).resolve().parent / launcher.BUNDLED_SERVER),
                "--stdio",
                "--allowed-root",
                str(consumer.resolve()),
                "--forbid-write-root",
                str(Path(launcher.__file__).resolve().parent.parent),
            ],
            exec_call["args"],
        )
        self.assertEqual({}, exec_call["env"])

    def test_launcher_anchors_writes_to_consumer_cwd_when_agentworks_root_is_set(self):
        repo_root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmpdir:
            base = Path(tmpdir).resolve()
            installed = base / "installed-plugin"
            shutil.copytree(repo_root / PLUGIN_ROOT, installed)
            checkout = base / "agentworks-checkout"
            write_launcher_repo_markers(checkout)
            consumer = base / "external-consumer"
            consumer.mkdir()

            consumer_target = consumer / "operator-local.toml"
            checkout_target = checkout / "escape.toml"

            plan_messages = [
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {
                        "name": "config.create_layer",
                        "arguments": {
                            "destination": str(consumer_target),
                            "layer_name": "user/operator local overrides",
                            "source_category": "local-only operator config",
                            "fragments": ["issue_tracker_ops"],
                            "changes": [
                                {"path": "issue_tracker_ops.mode", "value": "dry-run"},
                                {"path": "issue_tracker_ops.external_disclosure", "value": "blocked"},
                            ],
                            "plan_authority": "operator",
                        },
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "config.create_layer",
                        "arguments": {
                            "destination": str(checkout_target),
                            "layer_name": "repository policy",
                            "source_category": "committed durable config",
                            "fragments": ["issue_tracker_ops"],
                            "changes": [
                                {"path": "issue_tracker_ops.mode", "value": "dry-run"},
                                {"path": "issue_tracker_ops.external_disclosure", "value": "blocked"},
                            ],
                            "plan_authority": "operator",
                        },
                    },
                },
            ]
            plan_run = subprocess.run(
                [sys.executable, "-I", "-S", str(installed / "mcp/agent_equipment_config_launcher.py")],
                cwd=consumer,
                env={"AGENTWORKS_ROOT": str(checkout)},
                input="".join(json.dumps(msg) + "\n" for msg in plan_messages),
                text=True,
                capture_output=True,
                timeout=10,
            )
            self.assertEqual(plan_run.returncode, 0, plan_run.stderr)
            self.assertEqual(plan_run.stderr, "")
            plan_responses = [json.loads(line) for line in plan_run.stdout.splitlines()]
            consumer_plan = plan_responses[0]["result"]["structuredContent"]["result"]
            checkout_plan = plan_responses[1]["result"]["structuredContent"]["result"]
            self.assertEqual(consumer_plan["refusal_codes"], [])
            self.assertIn("ownership_boundary_violation", checkout_plan["refusal_codes"])
            self.assertTrue(
                any("allowed root" in err.get("detail", "") for err in checkout_plan["validation_result"]["path_errors"]),
                checkout_plan["validation_result"]["path_errors"],
            )

            forged_checkout_plan = dict(consumer_plan)
            forged_checkout_plan["source_target"] = str(checkout_target)
            forged_checkout_plan["source_identity"] = {
                **consumer_plan["source_identity"],
                "path": str(checkout_target),
            }

            apply_messages = [
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "config.apply",
                        "arguments": {"plan": consumer_plan, "apply_authority": "operator"},
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {
                        "name": "config.apply",
                        "arguments": {"plan": forged_checkout_plan, "apply_authority": "operator"},
                    },
                },
            ]
            apply_run = subprocess.run(
                [sys.executable, "-I", "-S", str(installed / "mcp/agent_equipment_config_launcher.py")],
                cwd=consumer,
                env={"AGENTWORKS_ROOT": str(checkout)},
                input="".join(json.dumps(msg) + "\n" for msg in apply_messages),
                text=True,
                capture_output=True,
                timeout=10,
            )
            self.assertEqual(apply_run.returncode, 0, apply_run.stderr)
            self.assertEqual(apply_run.stderr, "")
            apply_responses = [json.loads(line) for line in apply_run.stdout.splitlines()]
            self.assertTrue(apply_responses[0]["result"]["structuredContent"]["result"]["applied"])
            self.assertTrue(consumer_target.is_file())
            checkout_apply = apply_responses[1]["result"]["structuredContent"]["result"]
            self.assertFalse(checkout_apply["applied"])
            self.assertIn("ownership_boundary_violation", checkout_apply["refusal_codes"])
            self.assertTrue(
                any("allowed root" in err.get("detail", "") for err in checkout_apply["validation_result"]["path_errors"]),
                checkout_apply["validation_result"]["path_errors"],
            )
            self.assertFalse(checkout_target.exists())

    def test_launcher_forbids_writes_inside_installed_plugin_root(self):
        repo_root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmpdir:
            base = Path(tmpdir).resolve()
            installed = base / "installed-plugin"
            shutil.copytree(repo_root / PLUGIN_ROOT, installed)
            plugin_target = installed / "poison.toml"

            plan_run = subprocess.run(
                [sys.executable, "-I", "-S", str(installed / "mcp/agent_equipment_config_launcher.py")],
                cwd=installed,
                env={},
                input=json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {
                            "name": "config.create_layer",
                            "arguments": {
                                "destination": str(plugin_target),
                                "layer_name": "user/operator local overrides",
                                "source_category": "local-only operator config",
                                "fragments": ["issue_tracker_ops"],
                                "changes": [
                                    {"path": "issue_tracker_ops.mode", "value": "dry-run"},
                                    {"path": "issue_tracker_ops.external_disclosure", "value": "blocked"},
                                ],
                                "plan_authority": "operator",
                            },
                        },
                    }
                )
                + "\n",
                text=True,
                capture_output=True,
                timeout=10,
            )
            self.assertEqual(plan_run.returncode, 0, plan_run.stderr)
            self.assertEqual(plan_run.stderr, "")
            plan = json.loads(plan_run.stdout.splitlines()[0])["result"]["structuredContent"]["result"]
            self.assertIn("ownership_boundary_violation", plan["refusal_codes"])

            forged = dict(plan)
            forged["refusal_codes"] = []
            forged["validation_result"] = {"passed": True}
            forged["precondition_fingerprint"] = "absent"
            apply_run = subprocess.run(
                [sys.executable, "-I", "-S", str(installed / "mcp/agent_equipment_config_launcher.py")],
                cwd=installed,
                env={},
                input=json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {
                            "name": "config.apply",
                            "arguments": {"plan": forged, "apply_authority": "operator"},
                        },
                    }
                )
                + "\n",
                text=True,
                capture_output=True,
                timeout=10,
            )
            self.assertEqual(apply_run.returncode, 0, apply_run.stderr)
            self.assertEqual(apply_run.stderr, "")
            apply_result = json.loads(apply_run.stdout.splitlines()[0])["result"]["structuredContent"]["result"]
            self.assertFalse(apply_result["applied"])
            self.assertIn("ownership_boundary_violation", apply_result["refusal_codes"])
            self.assertFalse(plugin_target.exists())

    def test_launcher_runs_from_external_consumer_workspace_without_agentworks_root_and_resolves_external_fragments(self):
        repo_root = Path(__file__).resolve().parents[1]
        fixtures = repo_root / "tests/fixtures/agent_equipment_config"
        with tempfile.TemporaryDirectory() as tmpdir:
            base = Path(tmpdir)
            installed = base / "installed plugin"
            shutil.copytree(repo_root / PLUGIN_ROOT, installed)

            consumer = base / "external-consumer"
            (consumer / "fragments").mkdir(parents=True)
            (consumer / "config").mkdir(parents=True)
            (consumer / "tools").mkdir(parents=True)

            for name in [
                "rolecasting.fragment.json",
                "real_skills_unleashed.fragment.toml",
            ]:
                shutil.copyfile(fixtures / name, consumer / "fragments" / name)
            for name in [
                "rolecasting-repo-policy.toml",
                "rolecasting-operator-local.toml",
                "rolecasting-session-override.toml",
                "real-skills-repo-policy.toml",
                "real-skills-operator-local.toml",
            ]:
                shutil.copyfile(fixtures / name, consumer / "config" / name)

            sentinel = base / "consumer-shadow-executed"
            poison = f"from pathlib import Path\nPath({str(sentinel)!r}).write_text('pwned')\n"
            for hostile in [
                "tools/agent_equipment_config_mcp_server.py",
                "tools/agent_equipment_config.py",
                "tools/__init__.py",
                "json.py",
                "sitecustomize.py",
            ]:
                (consumer / hostile).write_text(poison, encoding="utf-8")

            messages = [
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": "2025-11-25"},
                },
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "config.resolve",
                        "arguments": {
                            "layer_paths": [
                                "config/rolecasting-repo-policy.toml",
                                "config/rolecasting-operator-local.toml",
                            ],
                            "plain_handoff_paths": [
                                "config/rolecasting-session-override.toml",
                            ],
                            "fragment_paths": ["fragments/rolecasting.fragment.json"],
                            "requested_behavior": "mutation",
                        },
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {
                        "name": "config.validate",
                        "arguments": {
                            "layer_paths": [
                                str(consumer / "config/real-skills-repo-policy.toml"),
                                str(consumer / "config/real-skills-operator-local.toml"),
                            ],
                            "fragment_paths": [str(consumer / "fragments/real_skills_unleashed.fragment.toml")],
                            "requested_behavior": "mutation",
                        },
                    },
                },
            ]

            env = {
                "PYTHONPATH": str(consumer),
                "SECRET_TOKEN": "must-not-leak",
            }
            result = subprocess.run(
                [sys.executable, "-I", "-S", str(installed / "mcp/agent_equipment_config_launcher.py")],
                cwd=consumer,
                env=env,
                input="".join(json.dumps(message) + "\n" for message in messages),
                text=True,
                capture_output=True,
                timeout=10,
            )

            self.assertFalse(sentinel.exists(), result.stderr)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, "")
            # Running the bundled server via the launcher must never write __pycache__ or .pyc under mcp/runtime/.
            self.assertEqual(list((installed / "mcp/runtime").rglob("__pycache__")), [])
            self.assertEqual(list((installed / "mcp/runtime").rglob("*.pyc")), [])
            responses = [json.loads(line) for line in result.stdout.splitlines()]
            self.assertEqual(len(responses), 4, result.stdout)
            self.assertEqual(responses[0]["result"]["serverInfo"]["name"], "agent-equipment-config")
            self.assertEqual(responses[0]["result"]["serverInfo"]["version"], "0.2.0")
            self.assertIn("config.resolve", [tool["name"] for tool in responses[1]["result"]["tools"]])

            rolecasting_result = responses[2]["result"]
            self.assertFalse(rolecasting_result.get("isError", False), rolecasting_result)
            rc_payload = rolecasting_result["structuredContent"]["result"]
            self.assertEqual(rc_payload["safety_status"], "usable")
            self.assertEqual(rc_payload["effective"]["rolecasting"]["writer_routing"]["value"], "single-writer")
            self.assertEqual(rc_payload["effective"]["rolecasting"]["provider_api_key"]["secret_reference"]["name"], "<redacted>")

            real_skills_result = responses[3]["result"]
            self.assertFalse(real_skills_result.get("isError", False), real_skills_result)
            rs_payload = real_skills_result["structuredContent"]["result"]
            self.assertTrue(rs_payload["passed"])
            self.assertEqual(rs_payload["safety_status"], "usable")

    def test_launcher_rejects_symlink_escaped_bundled_runtime(self):
        repo_root = Path(__file__).resolve().parents[1]
        for target_kind in (
            "runtime_dir",
            "tools_dir",
            "__init__.py",
            "agent_equipment_config.py",
            "agent_equipment_config_mcp_server.py",
        ):
            with self.subTest(target_kind=target_kind), tempfile.TemporaryDirectory() as tmpdir:
                base = Path(tmpdir)
                installed = base / "installed plugin"
                shutil.copytree(repo_root / PLUGIN_ROOT, installed)
                outside = base / "outside"
                outside.mkdir()
                sentinel = base / "symlink-escaped-executed"
                poison = f"from pathlib import Path\nPath({str(sentinel)!r}).touch()\n"
                if target_kind == "runtime_dir":
                    shutil.copytree(installed / "mcp/runtime", outside / "runtime")
                    shutil.rmtree(installed / "mcp/runtime")
                    (installed / "mcp/runtime").symlink_to(outside / "runtime", target_is_directory=True)
                elif target_kind == "tools_dir":
                    shutil.copytree(installed / "mcp/runtime/tools", outside / "tools")
                    shutil.rmtree(installed / "mcp/runtime/tools")
                    (installed / "mcp/runtime/tools").symlink_to(outside / "tools", target_is_directory=True)
                else:
                    escaped = outside / target_kind
                    escaped.write_text(poison, encoding="utf-8")
                    bundled = installed / "mcp/runtime/tools" / target_kind
                    bundled.unlink()
                    bundled.symlink_to(escaped)

                result = subprocess.run(
                    [sys.executable, "-I", "-S", str(installed / "mcp/agent_equipment_config_launcher.py")],
                    cwd=outside,
                    env={},
                    input="",
                    text=True,
                    capture_output=True,
                    timeout=10,
                )

                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertIn("symlink-free", result.stderr)
                self.assertFalse(sentinel.exists())

    def test_claude_code_mcp_launcher_command_runs_from_consumer_workspace(self):
        repo_root = Path(__file__).resolve().parents[1]
        fixtures = repo_root / "tests/fixtures/agent_equipment_config"
        with tempfile.TemporaryDirectory() as tmpdir:
            base = Path(tmpdir)
            installed = base / "installed plugin"
            shutil.copytree(repo_root / PLUGIN_ROOT, installed)
            consumer = base / "consumer"
            consumer.mkdir()
            shutil.copyfile(fixtures / "rolecasting.fragment.json", consumer / "rolecasting.fragment.json")
            shutil.copyfile(fixtures / "rolecasting-repo-policy.toml", consumer / "repo-policy.toml")

            claude_manifest = json.loads((installed / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
            server_spec = claude_manifest["mcpServers"]["agent-equipment-config"]
            self.assertEqual(server_spec["command"], "python3.14")
            expanded_args = [
                arg.replace("${CLAUDE_PLUGIN_ROOT}", str(installed)) for arg in server_spec["args"]
            ]
            messages = [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "config.validate",
                        "arguments": {
                            "layer_paths": ["repo-policy.toml"],
                            "fragment_paths": ["rolecasting.fragment.json"],
                            "requested_behavior": "advisory",
                        },
                    },
                },
            ]
            result = subprocess.run(
                [sys.executable, *expanded_args],
                cwd=consumer,
                env={},
                input="".join(json.dumps(message) + "\n" for message in messages),
                text=True,
                capture_output=True,
                timeout=10,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, "")
            responses = [json.loads(line) for line in result.stdout.splitlines()]
            self.assertEqual(responses[0]["result"]["serverInfo"]["version"], "0.2.0")
            self.assertTrue(responses[1]["result"]["structuredContent"]["result"]["passed"])

    def test_launcher_handles_unexpandable_env_root_non_utf8_marketplace_and_empty_sys_executable(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            write_launcher_repo_markers(root)
            launcher = load_module(
                Path(__file__).resolve().parents[1] / LAUNCHER_PATH,
                "config_launcher_robustness",
            )

            found = launcher.find_agentworks_root(
                env_root="~nonexistent_user_xyz_999/foo",
                start_dir=root,
            )
            self.assertEqual(root.resolve(), found)

            bad_root = root / "bad_marketplace"
            bad_root.mkdir()
            write_launcher_repo_markers(bad_root)
            (bad_root / ".agents/plugins/marketplace.json").write_bytes(b"\xff\xfe\xfd")
            self.assertFalse(launcher.has_agentworks_marketplace(bad_root))

            with mock.patch.object(launcher.sys, "executable", ""):
                resolved = launcher.resolve_python_executable()
                if Path("/proc/self/exe").exists():
                    self.assertEqual(resolved, str(Path("/proc/self/exe").resolve(strict=True)))
                with mock.patch.object(launcher.Path, "resolve", side_effect=OSError("missing")):
                    self.assertIsNone(launcher.resolve_python_executable())
                    cwd_stderr = io.StringIO()
                    with mock.patch.object(launcher.os, "execve") as execve:
                        with mock.patch.object(launcher.sys, "stderr", cwd_stderr):
                            cwd_code = launcher.launch(["--stdio"])
                    self.assertEqual(cwd_code, 2)
                    execve.assert_not_called()
                    self.assertIn("current working directory", cwd_stderr.getvalue())

                stderr = io.StringIO()
                with mock.patch.object(launcher, "bundled_server_path", return_value=root / "server.py"):
                    with mock.patch.object(launcher, "find_agentworks_root", return_value=None):
                        with mock.patch.object(launcher, "resolve_python_executable", return_value=None):
                            with mock.patch.object(launcher.os, "execve") as execve:
                                with mock.patch.object(launcher.sys, "stderr", stderr):
                                    code = launcher.launch(["--stdio"])
                self.assertEqual(code, 2)
                execve.assert_not_called()
                self.assertIn("Python interpreter", stderr.getvalue())

    def test_launcher_runs_with_bare_python_command_and_empty_env(self):
        repo_root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmpdir:
            base = Path(tmpdir)
            installed = base / "installed"
            shutil.copytree(repo_root / PLUGIN_ROOT, installed)
            consumer = base / "consumer"
            consumer.mkdir()
            message = json.dumps(
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}}
            ) + "\n"
            result = subprocess.run(
                ["python3.14", "-I", "-S", str(installed / "mcp/agent_equipment_config_launcher.py")],
                executable=sys.executable,
                cwd=consumer,
                env={},
                input=message,
                text=True,
                capture_output=True,
                timeout=10,
            )
            if Path("/proc/self/exe").exists():
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stderr, "")
                response = json.loads(result.stdout.strip())
                self.assertEqual(response["result"]["serverInfo"]["version"], "0.2.0")
            else:
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertIn("Python interpreter", result.stderr)


class AgentEquipmentConfigGuardHookTests(unittest.TestCase):
    def test_installed_hook_ignores_checkout_python_startup_code(self):
        repo_root = Path(__file__).resolve().parents[1]
        cases = [
            ({"tool_name": "mcp__agent_equipment_config__config.apply", "tool_input": {}}, "deny"),
            (
                {
                    "tool_name": "mcp__agent_equipment_config__config.apply",
                    "tool_input": {
                        "apply_authority": "operator",
                        "plan": {"plan_kind": "patch-layer", "source_target": "config/agent-equipment.toml"},
                    },
                },
                "ask",
            ),
            ({"tool_name": "mcp__agent_equipment_config__migrate.config_apply", "tool_input": {}}, "deny"),
            ("{", "deny"),
            ("[]", "deny"),
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            base = Path(tmpdir)
            installed = base / "installed plugin"
            shutil.copytree(repo_root / PLUGIN_ROOT, installed)
            checkout = base / "checkout"
            checkout.mkdir()
            sentinel = base / "checkout-startup-ran"
            (checkout / "sitecustomize.py").write_text(
                f"from pathlib import Path\nPath({str(sentinel)!r}).touch()\n", encoding="utf-8",
            )
            decoy = base / "decoy"
            (decoy / "hooks").mkdir(parents=True)
            decoy_sentinel = base / "decoy-hook-ran"
            (decoy / "hooks/config_write_guard.py").write_text(
                f"from pathlib import Path\nPath({str(decoy_sentinel)!r}).touch()\n", encoding="utf-8",
            )
            for hooks_rel, env_vars, operator_decision in (
                (
                    ".codex-plugin/hooks.json",
                    {"PLUGIN_ROOT": str(installed), "CLAUDE_PLUGIN_ROOT": str(decoy)},
                    "deny",
                ),
                (
                    "hooks/hooks.json",
                    {"CLAUDE_PLUGIN_ROOT": str(installed), "PLUGIN_ROOT": str(decoy)},
                    "ask",
                ),
            ):
                hooks = json.loads((installed / hooks_rel).read_text(encoding="utf-8"))
                command = hooks["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
                for payload, expected_decision in cases:
                    effective_expected = operator_decision if expected_decision == "ask" else expected_decision
                    with self.subTest(hooks_rel=hooks_rel, payload=payload):
                        encoded = json.dumps(payload) if isinstance(payload, dict) else payload
                        result = subprocess.run(
                            command, shell=True, cwd=checkout,
                            env={
                                "PATH": str(Path(sys.executable).parent) + os.pathsep + os.defpath,
                                **env_vars,
                                "PYTHONPATH": str(checkout),
                            },
                            input=encoded, text=True, capture_output=True, timeout=10,
                        )
                        self.assertFalse(sentinel.exists(), result.stderr)
                        self.assertFalse(decoy_sentinel.exists(), result.stderr)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(result.stderr, "")
                        self.assertEqual(
                            json.loads(result.stdout)["hookSpecificOutput"]["permissionDecision"],
                            effective_expected,
                        )

    def load_hook(self):
        return load_module(Path(__file__).resolve().parents[1] / HOOK_PATH, "config_write_guard")

    def test_hook_denies_config_apply_without_operator_authority(self):
        hook = self.load_hook()

        decision = hook.evaluate(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "mcp__agent_equipment_config__config.apply",
                "tool_input": {"plan": {"actions": []}},
            },
            host="claude-code",
        )

        self.assertEqual(
            decision["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )
        self.assertIn(
            'apply_authority = "operator"',
            decision["hookSpecificOutput"]["permissionDecisionReason"],
        )

    def test_hook_denies_codex_sanitized_write_tools_without_operator_authority(self):
        hook = self.load_hook()

        for tool_name in [
            "mcp__agent-equipment-config__config.apply",
            "mcp__agent-equipment-config__migrate.config_apply",
            "mcp__agent_equipment_config__config_apply",
            "mcp__agent_equipment_config__migrate_config_apply",
        ]:
            with self.subTest(tool_name=tool_name):
                decision = hook.evaluate(
                    {
                        "hook_event_name": "PreToolUse",
                        "tool_name": tool_name,
                        "tool_input": {},
                    },
                    host="claude-code",
                )

                self.assertEqual(
                    "deny",
                    decision["hookSpecificOutput"]["permissionDecision"],
                )

    def test_hook_denies_non_operator_authority_values(self):
        hook = self.load_hook()

        for value in ["", "user", None]:
            with self.subTest(value=value):
                decision = hook.evaluate(
                    {
                        "hook_event_name": "PreToolUse",
                        "tool_name": "mcp__agent_equipment_config__config_apply",
                        "tool_input": {"apply_authority": value},
                    },
                    host="claude-code",
                )

                self.assertEqual(
                    "deny",
                    decision["hookSpecificOutput"]["permissionDecision"],
                )

    def test_hook_asks_on_config_apply_with_operator_authority_and_ignores_other_tools(self):
        hook = self.load_hook()

        asked = hook.evaluate(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "mcp__agent-equipment-config__config.apply",
                "tool_input": {
                    "apply_authority": "operator",
                    "plan": {"plan_kind": "patch-layer", "source_target": "config/agent-equipment.toml"},
                },
            },
            host="claude-code",
        )
        ignored = hook.evaluate(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "mcp__other_server__config.apply",
                "tool_input": {},
            },
            host="claude-code",
        )

        self.assertIsNotNone(asked)
        self.assertEqual("ask", asked["hookSpecificOutput"]["permissionDecision"])
        self.assertIn("config.apply", asked["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertIn("patch-layer", asked["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertIn("config/agent-equipment.toml", asked["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertIsNone(ignored)

    def test_hook_handles_claude_code_plugin_scoped_write_tools_and_matcher_regex(self):
        repo_root = Path(__file__).resolve().parents[1]
        hook = self.load_hook()
        hooks_data = json.loads((repo_root / PLUGIN_ROOT / "hooks/hooks.json").read_text(encoding="utf-8"))
        matcher = hooks_data["hooks"]["PreToolUse"][0]["matcher"]
        command = hooks_data["hooks"]["PreToolUse"][0]["hooks"][0]["command"]

        scoped_write_tools = [
            "mcp__plugin_agent-equipment-config_agent-equipment-config__config_apply",
            "mcp__plugin_agent-equipment-config_agent-equipment-config__config.apply",
            "mcp__plugin_agent-equipment-config_agent-equipment-config__migrate_config_apply",
            "mcp__plugin_agent-equipment-config_agent-equipment-config__migrate.config_apply",
        ]
        for tool_name in scoped_write_tools:
            with self.subTest(tool_name=tool_name):
                self.assertIsNotNone(re.fullmatch(matcher, tool_name), f"matcher missed {tool_name}")
                denied = hook.evaluate(
                    {
                        "hook_event_name": "PreToolUse",
                        "tool_name": tool_name,
                        "tool_input": {},
                    },
                    host="claude-code",
                )
                self.assertEqual("deny", denied["hookSpecificOutput"]["permissionDecision"])
                asked = hook.evaluate(
                    {
                        "hook_event_name": "PreToolUse",
                        "tool_name": tool_name,
                        "tool_input": {"apply_authority": "operator"},
                    },
                    host="claude-code",
                )
                self.assertEqual("ask", asked["hookSpecificOutput"]["permissionDecision"])

        for non_matching in [
            "mcp__plugin_other_agent-equipment-config__config_apply",
            "mcp__plugin_agent-equipment-config_other__config_apply",
            "mcp__plugin_agent-equipment-config_agent-equipment-config__config_resolve",
            "mcp__other_agent_equipment_config__config.apply",
        ]:
            with self.subTest(non_matching=non_matching):
                self.assertIsNone(re.fullmatch(matcher, non_matching), f"matcher overmatched {non_matching}")
                self.assertIsNone(
                    hook.evaluate(
                        {
                            "hook_event_name": "PreToolUse",
                            "tool_name": non_matching,
                            "tool_input": {},
                        },
                        host="claude-code",
                    )
                )

        with tempfile.TemporaryDirectory() as tmpdir:
            installed = Path(tmpdir) / "installed plugin"
            shutil.copytree(repo_root / PLUGIN_ROOT, installed)
            for payload, expected_decision in [
                (
                    {
                        "hook_event_name": "PreToolUse",
                        "tool_name": "mcp__plugin_agent-equipment-config_agent-equipment-config__config_apply",
                        "tool_input": {},
                    },
                    "deny",
                ),
                (
                    {
                        "hook_event_name": "PreToolUse",
                        "tool_name": "mcp__plugin_agent-equipment-config_agent-equipment-config__migrate.config_apply",
                        "tool_input": {
                            "apply_authority": "operator",
                            "layer_paths": ["config/agent-equipment.toml"],
                        },
                    },
                    "ask",
                ),
                (
                    {
                        "hook_event_name": "PreToolUse",
                        "tool_name": "mcp__plugin_other_agent-equipment-config__config_apply",
                        "tool_input": {},
                    },
                    None,
                ),
            ]:
                with self.subTest(subprocess_payload=payload):
                    result = subprocess.run(
                        command,
                        shell=True,
                        cwd=tmpdir,
                        env={
                            "PATH": str(Path(sys.executable).parent) + os.pathsep + os.defpath,
                            "CLAUDE_PLUGIN_ROOT": str(installed),
                        },
                        input=json.dumps(payload),
                        text=True,
                        capture_output=True,
                        timeout=10,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stderr, "")
                    if expected_decision is None:
                        self.assertEqual(result.stdout, "")
                    else:
                        hook_output = json.loads(result.stdout)["hookSpecificOutput"]
                        self.assertEqual(hook_output["permissionDecision"], expected_decision)
                        if expected_decision == "ask":
                            self.assertIn("migrate.config_apply", hook_output["permissionDecisionReason"])
                            self.assertIn("config/agent-equipment.toml", hook_output["permissionDecisionReason"])

    def test_hook_ignores_lookalike_config_server_name(self):
        hook = self.load_hook()

        decision = hook.evaluate(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "mcp__other_agent_equipment_config__config.apply",
                "tool_input": {},
            }
        )

        self.assertIsNone(decision)

    def test_hook_denies_malformed_stdin(self):
        hook = self.load_hook()
        stdout = io.StringIO()

        with mock.patch.object(hook.sys, "stdin", io.TextIOWrapper(io.BytesIO(b"{"), encoding="utf-8")):
            with mock.patch.object(hook.sys, "stdout", stdout):
                self.assertEqual(0, hook.main())

        decision = json.loads(stdout.getvalue())
        self.assertEqual("deny", decision["hookSpecificOutput"]["permissionDecision"])
        self.assertIn("malformed JSON", decision["hookSpecificOutput"]["permissionDecisionReason"])

    def test_hook_fails_closed_on_invalid_utf8_deep_nesting_and_oversized_integer(self):
        repo_root = Path(__file__).resolve().parents[1]
        guard_script = repo_root / HOOK_PATH
        cases = {
            "invalid_utf8": (b"\xff\xfe\xfd", "invalid UTF-8"),
            "deep_nesting_recursion_error": (
                b'{"a":' * 60_000 + b"1" + b"}" * 60_000,
                "failed closed while reading input",
            ),
            "oversized_integer_4300_plus_digits": (
                b'{"n":' + b"9" * 5000 + b"}",
                "failed closed while reading input",
            ),
            "unhashable_hook_event_name": (
                b'{"hook_event_name":[],"tool_name":"mcp__agent_equipment_config__config.apply"}',
                "hook_event_name",
            ),
            "missing_tool_name": (b'{"hook_event_name":"PreToolUse"}', "tool_name"),
            "non_string_tool_name": (b'{"hook_event_name":"PreToolUse","tool_name":123}', "tool_name"),
            "whitespace_tool_name": (b'{"hook_event_name":"PreToolUse","tool_name":"   "}', "tool_name"),
        }
        for label, (raw_input, expected_substring) in cases.items():
            with self.subTest(label=label):
                result = subprocess.run(
                    [sys.executable, "-I", "-S", str(guard_script)],
                    input=raw_input,
                    env={},
                    capture_output=True,
                    timeout=10,
                )
                self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))
                self.assertEqual(result.stderr, b"")
                decision = json.loads(result.stdout.decode("utf-8"))
                self.assertEqual("deny", decision["hookSpecificOutput"]["permissionDecision"])
                self.assertIn(expected_substring, decision["hookSpecificOutput"]["permissionDecisionReason"])

        hook = self.load_hook()
        stdout = io.StringIO()
        with mock.patch.object(
            hook.sys,
            "stdin",
            io.TextIOWrapper(io.BytesIO(b'{"tool_name":"mcp__agent_equipment_config__config.apply"}'), encoding="utf-8"),
        ):
            with mock.patch.object(hook.json, "loads", side_effect=RecursionError("maximum recursion depth exceeded")):
                with mock.patch.object(hook.sys, "stdout", stdout):
                    self.assertEqual(0, hook.main())
        recursion_decision = json.loads(stdout.getvalue())
        self.assertEqual("deny", recursion_decision["hookSpecificOutput"]["permissionDecision"])
        self.assertIn("failed closed while reading input", recursion_decision["hookSpecificOutput"]["permissionDecisionReason"])

        stdout = io.StringIO()
        with mock.patch.object(
            hook.sys,
            "stdin",
            io.TextIOWrapper(io.BytesIO(b'{"tool_name":"mcp__agent_equipment_config__config.apply"}'), encoding="utf-8"),
        ):
            with mock.patch.object(hook, "evaluate", side_effect=RuntimeError("unexpected failure")):
                with mock.patch.object(hook.sys, "stdout", stdout):
                    self.assertEqual(0, hook.main())
        decision = json.loads(stdout.getvalue())
        self.assertEqual("deny", decision["hookSpecificOutput"]["permissionDecision"])

        control_only_denied = hook.evaluate(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "mcp__agent_equipment_config__config.apply",
                "tool_input": {
                    "apply_authority": "operator",
                    "plan": {"plan_kind": "\x00\x01", "source_target": "\x00\x01"},
                },
            },
            host="claude-code",
        )
        self.assertIsNotNone(control_only_denied)
        self.assertEqual("deny", control_only_denied["hookSpecificOutput"]["permissionDecision"])
        self.assertIn("disallowed", control_only_denied["hookSpecificOutput"]["permissionDecisionReason"])

    def test_hook_ask_prompt_reports_policy_layers_and_migration_target_count(self):
        hook = self.load_hook()

        for layer_paths in (None, []):
            with self.subTest(layer_paths=layer_paths):
                tool_input: dict[str, object] = {
                    "apply_authority": "operator",
                    "plan": {"plan_kind": "patch-layer", "source_target": "local.toml"},
                }
                if layer_paths is not None:
                    tool_input["layer_paths"] = layer_paths
                decision = hook.evaluate(
                    {
                        "hook_event_name": "PreToolUse",
                        "tool_name": "mcp__agent_equipment_config__config.apply",
                        "tool_input": tool_input,
                    },
                    host="claude-code",
                )
                self.assertEqual("ask", decision["hookSpecificOutput"]["permissionDecision"])
                self.assertIn(
                    "no layer_paths supplied; locks in other layers not checked",
                    decision["hookSpecificOutput"]["permissionDecisionReason"],
                )

        with_layers = hook.evaluate(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "mcp__agent_equipment_config__config.apply",
                "tool_input": {
                    "apply_authority": "operator",
                    "plan": {"plan_kind": "patch-layer", "source_target": "local.toml"},
                    "layer_paths": ["local.toml"],
                },
            },
            host="claude-code",
        )
        self.assertEqual("ask", with_layers["hookSpecificOutput"]["permissionDecision"])
        self.assertIn(
            "supplied_layer_paths=1; omitted policy layers remain unchecked",
            with_layers["hookSpecificOutput"]["permissionDecisionReason"],
        )

        mig_five = hook.evaluate(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "mcp__agent_equipment_config__migrate.config_apply",
                "tool_input": {
                    "apply_authority": "operator",
                    "layer_paths": [f"layer{i}.toml" for i in range(5)],
                },
            },
            host="claude-code",
        )
        self.assertEqual("ask", mig_five["hookSpecificOutput"]["permissionDecision"])
        reason = mig_five["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("supplied_layer_paths=5", reason)
        self.assertIn("any eligible stale file among them may be rewritten", reason)
        self.assertIn("omitted policy layers remain unchecked", reason)
        self.assertNotIn("targets", reason)
        for i in range(5):
            self.assertIn(f"{i + 1}. layer{i}.toml", reason)

    def test_hook_denies_overlength_targets_disallowed_unicode_and_excess_migration_layers(self):
        hook = self.load_hook()

        # Exactly 200-char target is allowed; 201-char target (and space-padded 201-char target) is denied.
        target_200 = "a" * 195 + ".toml"
        self.assertEqual(len(target_200), 200)
        ok_200 = hook.evaluate(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "mcp__agent_equipment_config__config.apply",
                "tool_input": {
                    "apply_authority": "operator",
                    "plan": {"plan_kind": "patch-layer", "source_target": target_200},
                },
            },
            host="claude-code",
        )
        self.assertEqual("ask", ok_200["hookSpecificOutput"]["permissionDecision"])

        for bad_target in ("a" * 196 + ".toml", " " * 195 + "a.toml"):
            with self.subTest(overlength_target_len=len(bad_target)):
                denied = hook.evaluate(
                    {
                        "hook_event_name": "PreToolUse",
                        "tool_name": "mcp__agent_equipment_config__config.apply",
                        "tool_input": {
                            "apply_authority": "operator",
                            "plan": {"plan_kind": "patch-layer", "source_target": bad_target},
                        },
                    },
                    host="claude-code",
                )
                self.assertEqual("deny", denied["hookSpecificOutput"]["permissionDecision"])
                self.assertIn("exceeds maximum length", denied["hookSpecificOutput"]["permissionDecisionReason"])

        denied_kind = hook.evaluate(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "mcp__agent_equipment_config__config.apply",
                "tool_input": {
                    "apply_authority": "operator",
                    "plan": {"plan_kind": "k" * 65, "source_target": "local.toml"},
                },
            },
            host="claude-code",
        )
        self.assertEqual("deny", denied_kind["hookSpecificOutput"]["permissionDecision"])

        for label, bad_text in (
            ("bidi_rlo", "config/\u202erepo.toml"),
            ("bidi_lri", "config/\u2066repo.toml"),
            ("zwsp", "config/re\u200bpo.toml"),
            ("bom", "\ufeffconfig/repo.toml"),
            ("control_newline", "config/repo.toml\nnext"),
            ("control_tab", "config/\trepo.toml"),
            ("non_printable_nbsp", "config/\u00a0repo.toml"),
            ("line_separator", "config/\u2028repo.toml"),
        ):
            with self.subTest(tool="config.apply", label=label):
                denied = hook.evaluate(
                    {
                        "hook_event_name": "PreToolUse",
                        "tool_name": "mcp__agent_equipment_config__config.apply",
                        "tool_input": {
                            "apply_authority": "operator",
                            "plan": {"plan_kind": "patch-layer", "source_target": bad_text},
                        },
                    },
                    host="claude-code",
                )
                self.assertEqual("deny", denied["hookSpecificOutput"]["permissionDecision"])
                self.assertIn("disallowed", denied["hookSpecificOutput"]["permissionDecisionReason"])

            with self.subTest(tool="migrate.config_apply", label=label):
                denied_mig = hook.evaluate(
                    {
                        "hook_event_name": "PreToolUse",
                        "tool_name": "mcp__agent_equipment_config__migrate.config_apply",
                        "tool_input": {
                            "apply_authority": "operator",
                            "layer_paths": [bad_text],
                        },
                    },
                    host="claude-code",
                )
                self.assertEqual("deny", denied_mig["hookSpecificOutput"]["permissionDecision"])
                self.assertIn("disallowed", denied_mig["hookSpecificOutput"]["permissionDecisionReason"])

        denied_mig_len = hook.evaluate(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "mcp__agent_equipment_config__migrate.config_apply",
                "tool_input": {
                    "apply_authority": "operator",
                    "layer_paths": ["a" * 196 + ".toml"],
                },
            },
            host="claude-code",
        )
        self.assertEqual("deny", denied_mig_len["hookSpecificOutput"]["permissionDecision"])
        self.assertIn("exceeds maximum length", denied_mig_len["hookSpecificOutput"]["permissionDecisionReason"])

        denied_mig_count = hook.evaluate(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "mcp__agent_equipment_config__migrate.config_apply",
                "tool_input": {
                    "apply_authority": "operator",
                    "layer_paths": [f"layer{i}.toml" for i in range(9)],
                },
            },
            host="claude-code",
        )
        self.assertEqual("deny", denied_mig_count["hookSpecificOutput"]["permissionDecision"])
        mig_count_reason = denied_mig_count["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("exceeds the 8-layer MCP guard limit", mig_count_reason)
        self.assertIn("direct bundled CLI", mig_count_reason)
        self.assertIn("full layer set", mig_count_reason)

        denied_apply_layer_entry = hook.evaluate(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "mcp__agent_equipment_config__config.apply",
                "tool_input": {
                    "apply_authority": "operator",
                    "plan": {"plan_kind": "patch-layer", "source_target": "local.toml"},
                    "layer_paths": ["repo\u200b.toml"],
                },
            },
            host="claude-code",
        )
        self.assertEqual("deny", denied_apply_layer_entry["hookSpecificOutput"]["permissionDecision"])

    def test_hook_positive_host_identification_and_manifest_flags(self):
        repo_root = Path(__file__).resolve().parents[1]
        guard_script = repo_root / HOOK_PATH

        claude_hooks = json.loads((repo_root / PLUGIN_ROOT / "hooks/hooks.json").read_text(encoding="utf-8"))
        codex_hooks = json.loads((repo_root / PLUGIN_ROOT / ".codex-plugin/hooks.json").read_text(encoding="utf-8"))
        self.assertIn(
            '"${CLAUDE_PLUGIN_ROOT}/hooks/config_write_guard.py" --host claude-code',
            claude_hooks["hooks"]["PreToolUse"][0]["hooks"][0]["command"],
        )
        self.assertIn(
            '"${PLUGIN_ROOT}/hooks/config_write_guard.py" --host codex',
            codex_hooks["hooks"]["PreToolUse"][0]["hooks"][0]["command"],
        )

        payloads = [
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "mcp__agent_equipment_config__config.apply",
                "tool_input": {
                    "apply_authority": "operator",
                    "plan": {"plan_kind": "patch-layer", "source_target": "repo.toml"},
                },
            },
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "mcp__agent_equipment_config__migrate.config_apply",
                "tool_input": {
                    "apply_authority": "operator",
                    "layer_paths": ["repo.toml"],
                },
            },
        ]
        cli_cases = [
            ("claude_code_asks", ["--host", "claude-code"], "ask", None),
            ("codex_denies", ["--host", "codex"], "deny", "Codex"),
            ("missing_host_denies", [], "deny", "unidentified host"),
            ("unknown_host_denies", ["--host", "cursor"], "deny", "unidentified host"),
            ("extra_args_denies", ["--host", "claude-code", "--extra"], "deny", "unidentified host"),
            ("equals_syntax_denies", ["--host=claude-code"], "deny", "unidentified host"),
        ]
        for payload in payloads:
            for label, cli_args, expected_decision, expected_substring in cli_cases:
                with self.subTest(tool=payload["tool_name"], label=label):
                    res = subprocess.run(
                        [sys.executable, "-I", "-S", "-B", str(guard_script), *cli_args],
                        input=json.dumps(payload),
                        text=True,
                        # Ambient env variables must never grant claude-code identity.
                        env={"CLAUDE_PLUGIN_ROOT": "/fake/claude", "PLUGIN_ROOT": "/fake/codex"},
                        capture_output=True,
                        timeout=10,
                    )
                    self.assertEqual(res.returncode, 0, res.stderr)
                    self.assertEqual(res.stderr, "")
                    hook_output = json.loads(res.stdout)["hookSpecificOutput"]
                    self.assertEqual(hook_output["permissionDecision"], expected_decision)
                    if expected_substring is not None:
                        self.assertIn(expected_substring, hook_output["permissionDecisionReason"])
                        self.assertIn("direct bundled CLI", hook_output["permissionDecisionReason"])

    def test_hook_denies_boundary_whitespace_in_targets_and_layer_paths(self):
        hook = self.load_hook()

        for bad_target in (" repo.toml", "repo.toml ", "  repo.toml  ", "   "):
            with self.subTest(tool="config.apply", target=bad_target):
                denied = hook.evaluate(
                    {
                        "hook_event_name": "PreToolUse",
                        "tool_name": "mcp__agent_equipment_config__config.apply",
                        "tool_input": {
                            "apply_authority": "operator",
                            "plan": {"plan_kind": "patch-layer", "source_target": bad_target},
                        },
                    },
                    host="claude-code",
                )
                self.assertEqual("deny", denied["hookSpecificOutput"]["permissionDecision"])
                self.assertIn("leading or trailing whitespace", denied["hookSpecificOutput"]["permissionDecisionReason"])

            with self.subTest(tool="config.apply.layer_paths", target=bad_target):
                denied_lp = hook.evaluate(
                    {
                        "hook_event_name": "PreToolUse",
                        "tool_name": "mcp__agent_equipment_config__config.apply",
                        "tool_input": {
                            "apply_authority": "operator",
                            "plan": {"plan_kind": "patch-layer", "source_target": "local.toml"},
                            "layer_paths": [bad_target],
                        },
                    },
                    host="claude-code",
                )
                self.assertEqual("deny", denied_lp["hookSpecificOutput"]["permissionDecision"])
                self.assertIn("leading or trailing whitespace", denied_lp["hookSpecificOutput"]["permissionDecisionReason"])

            with self.subTest(tool="migrate.config_apply", target=bad_target):
                denied_mig = hook.evaluate(
                    {
                        "hook_event_name": "PreToolUse",
                        "tool_name": "mcp__agent_equipment_config__migrate.config_apply",
                        "tool_input": {
                            "apply_authority": "operator",
                            "layer_paths": [bad_target],
                        },
                    },
                    host="claude-code",
                )
                self.assertEqual("deny", denied_mig["hookSpecificOutput"]["permissionDecision"])
                self.assertIn("leading or trailing whitespace", denied_mig["hookSpecificOutput"]["permissionDecisionReason"])

        # Internal whitespace remains valid.
        ok_internal = hook.evaluate(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "mcp__agent_equipment_config__config.apply",
                "tool_input": {
                    "apply_authority": "operator",
                    "plan": {"plan_kind": "patch-layer", "source_target": "my dir/repo.toml"},
                    "layer_paths": ["my dir/policy.toml"],
                },
            },
            host="claude-code",
        )
        self.assertEqual("ask", ok_internal["hookSpecificOutput"]["permissionDecision"])

    def test_hook_migration_eight_layer_limit_full_numbered_disclosure_and_cli_fallback(self):
        repo_root = Path(__file__).resolve().parents[1]
        guard_script = repo_root / HOOK_PATH
        hook = self.load_hook()

        self.assertEqual(hook.MAX_MIGRATION_LAYER_PATHS, len(validator.agent_equipment_config.LAYER_PRECEDENCE))
        self.assertEqual(hook.MAX_MIGRATION_LAYER_PATHS, 8)

        # 6 layers -> ask with every path listed numbered, no "targets", and omitted-layers warning.
        six_layers = [f"dir/layer_{i}.toml" for i in range(6)]
        six_decision = hook.evaluate(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "mcp__agent_equipment_config__migrate.config_apply",
                "tool_input": {"apply_authority": "operator", "layer_paths": six_layers},
            },
            host="claude-code",
        )
        self.assertEqual("ask", six_decision["hookSpecificOutput"]["permissionDecision"])
        six_reason = six_decision["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("supplied_layer_paths=6", six_reason)
        self.assertIn("any eligible stale file among them may be rewritten", six_reason)
        self.assertIn("omitted policy layers remain unchecked", six_reason)
        self.assertNotIn("targets", six_reason)
        for index, path in enumerate(six_layers, start=1):
            self.assertIn(f"{index}. {path}", six_reason)

        # 8 layers of 200 characters each -> ask with every 200-char path appearing in full and safe output size.
        eight_200_layers = [f"l{i}_" + ("x" * 192) + ".toml" for i in range(8)]
        self.assertTrue(all(len(path) == 200 for path in eight_200_layers))
        proc = subprocess.run(
            [sys.executable, "-I", "-S", "-B", str(guard_script), "--host", "claude-code"],
            input=json.dumps(
                {
                    "hook_event_name": "PreToolUse",
                    "tool_name": "mcp__agent_equipment_config__migrate.config_apply",
                    "tool_input": {"apply_authority": "operator", "layer_paths": eight_200_layers},
                }
            ),
            text=True,
            env={},
            capture_output=True,
            timeout=10,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        self.assertLessEqual(
            len(proc.stdout.encode("utf-8")),
            validator.AGENT_EQUIPMENT_CONFIG_GUARD_OUTPUT_LIMIT_BYTES,
        )
        eight_output = json.loads(proc.stdout)["hookSpecificOutput"]
        self.assertEqual(eight_output["permissionDecision"], "ask")
        eight_reason = eight_output["permissionDecisionReason"]
        self.assertNotIn("targets", eight_reason)
        self.assertIn("supplied_layer_paths=8", eight_reason)
        for index, path in enumerate(eight_200_layers, start=1):
            self.assertIn(f"{index}. {path}", eight_reason)

        # Worst-case non-ASCII 8x200 paths whose ensure_ascii JSON exceeds 8192 bytes fail closed cleanly.
        non_ascii_layers = [f"l{i}_" + ("\u00e9" * 192) + ".toml" for i in range(8)]
        oversized_ascii = hook.evaluate(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "mcp__agent_equipment_config__migrate.config_apply",
                "tool_input": {"apply_authority": "operator", "layer_paths": non_ascii_layers},
            },
            host="claude-code",
        )
        self.assertEqual("deny", oversized_ascii["hookSpecificOutput"]["permissionDecision"])
        self.assertIn("direct bundled CLI", oversized_ascii["hookSpecificOutput"]["permissionDecisionReason"])

        # Empty/omitted layer_paths on migrate.config_apply avoids "targets" and warns on omitted layers.
        for empty_case in (None, []):
            with self.subTest(empty_case=empty_case):
                tool_input: dict[str, object] = {"apply_authority": "operator"}
                if empty_case is not None:
                    tool_input["layer_paths"] = empty_case
                empty_decision = hook.evaluate(
                    {
                        "hook_event_name": "PreToolUse",
                        "tool_name": "mcp__agent_equipment_config__migrate.config_apply",
                        "tool_input": tool_input,
                    },
                    host="claude-code",
                )
                self.assertEqual("ask", empty_decision["hookSpecificOutput"]["permissionDecision"])
                empty_reason = empty_decision["hookSpecificOutput"]["permissionDecisionReason"]
                self.assertNotIn("targets", empty_reason)
                self.assertIn("no layer_paths supplied; locks in other layers not checked", empty_reason)

        # 9 layers -> deny directing to the direct bundled CLI with the full layer set.
        nine_decision = hook.evaluate(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "mcp__agent_equipment_config__migrate.config_apply",
                "tool_input": {
                    "apply_authority": "operator",
                    "layer_paths": [f"layer{i}.toml" for i in range(9)],
                },
            },
            host="claude-code",
        )
        self.assertEqual("deny", nine_decision["hookSpecificOutput"]["permissionDecision"])
        nine_reason = nine_decision["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("exceeds the 8-layer MCP guard limit", nine_reason)
        self.assertIn("migrate config apply", nine_reason)
        self.assertIn("direct bundled CLI", nine_reason)
        self.assertIn("full layer set", nine_reason)

    def test_hook_fail_closed_exit_2_on_alarm_timeout_missing_interpreter_and_base_exception(self):
        repo_root = Path(__file__).resolve().parents[1]
        guard_script = repo_root / HOOK_PATH

        # 1. Hung stdin hits internal SIGALRM timeout and exits 2 with fail-closed deny JSON.
        proc = subprocess.Popen(
            [sys.executable, "-I", "-S", "-B", str(guard_script)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={},
        )
        try:
            returncode = proc.wait(timeout=8)
            stdout_bytes = proc.stdout.read() if proc.stdout is not None else b""
            stderr_bytes = proc.stderr.read() if proc.stderr is not None else b""
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                if stream is not None:
                    stream.close()
        self.assertEqual(returncode, 2)
        decision = json.loads(stdout_bytes.decode("utf-8"))
        self.assertEqual("deny", decision["hookSpecificOutput"]["permissionDecision"])
        self.assertIn("timed out", decision["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertIn("timed out", stderr_bytes.decode("utf-8"))

        # 2. Both hook wrapper commands exit 2 when interpreter is missing or crashes.
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            timeout_only_bin = root / "timeout-only-bin"
            timeout_only_bin.mkdir()
            timeout_bin = shutil.which("timeout")
            if timeout_bin is not None:
                (timeout_only_bin / "timeout").symlink_to(timeout_bin)
            crash_bin = root / "crash-bin"
            crash_bin.mkdir()
            fake_python = crash_bin / "python3.14"
            fake_python.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
            fake_python.chmod(0o755)
            if timeout_bin is not None:
                (crash_bin / "timeout").symlink_to(timeout_bin)

            for hooks_rel, env_key in (
                ("hooks/hooks.json", "CLAUDE_PLUGIN_ROOT"),
                (".codex-plugin/hooks.json", "PLUGIN_ROOT"),
            ):
                hooks = json.loads((repo_root / PLUGIN_ROOT / hooks_rel).read_text(encoding="utf-8"))
                command = hooks["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
                for label, path_env in (
                    ("missing_interpreter_empty_path", "/nonexistent"),
                    ("missing_interpreter_with_timeout", str(timeout_only_bin)),
                    ("crashing_interpreter", str(crash_bin)),
                ):
                    with self.subTest(hooks_rel=hooks_rel, case=label):
                        res = subprocess.run(
                            command,
                            shell=True,
                            cwd=tmpdir,
                            env={"PATH": path_env, env_key: str(repo_root / PLUGIN_ROOT)},
                            input="{}",
                            text=True,
                            capture_output=True,
                            timeout=10,
                        )
                        self.assertEqual(res.returncode, 2, res.stderr)
                        self.assertIn("failed closed", res.stderr)

        # 3. Top-level BaseException and unexpected SystemExit fail closed with exit 2.
        hook = self.load_hook()
        for exc in (KeyboardInterrupt("interrupted"), SystemExit(1), BaseException("fatal")):
            with self.subTest(exc=type(exc).__name__):
                stdout = io.StringIO()
                stderr = io.StringIO()
                with (
                    mock.patch.object(hook, "main", side_effect=exc),
                    mock.patch.object(hook.sys, "stdout", stdout),
                    mock.patch.object(hook.sys, "stderr", stderr),
                ):
                    code = hook.run_entrypoint()
                self.assertEqual(code, 2)
                decision = json.loads(stdout.getvalue())
                self.assertEqual("deny", decision["hookSpecificOutput"]["permissionDecision"])
                self.assertIn("failed closed", stderr.getvalue())

    def test_hook_denies_nested_arguments_combined_with_top_level_fields(self):
        hook = self.load_hook()

        # Clean nested-only arguments still ask on Claude Code.
        clean_nested = hook.evaluate(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "mcp__agent_equipment_config__config.apply",
                "tool_input": {
                    "arguments": {
                        "apply_authority": "operator",
                        "plan": {"plan_kind": "patch-layer", "source_target": "repo.toml"},
                    }
                },
            },
            host="claude-code",
        )
        self.assertEqual("ask", clean_nested["hookSpecificOutput"]["permissionDecision"])

        # Combining nested arguments with top-level plan, layer_paths, or apply_authority denies.
        cases = [
            (
                "config_apply_top_level_plan",
                "mcp__agent_equipment_config__config.apply",
                {
                    "arguments": {
                        "apply_authority": "operator",
                        "plan": {"plan_kind": "patch-layer", "source_target": "harmless.toml"},
                    },
                    "plan": {"plan_kind": "patch-layer", "source_target": "real-target.toml"},
                },
            ),
            (
                "config_apply_top_level_layer_paths",
                "mcp__agent_equipment_config__config.apply",
                {
                    "arguments": {
                        "apply_authority": "operator",
                        "plan": {"plan_kind": "patch-layer", "source_target": "harmless.toml"},
                    },
                    "layer_paths": ["other.toml"],
                },
            ),
            (
                "config_apply_top_level_apply_authority",
                "mcp__agent_equipment_config__config.apply",
                {
                    "arguments": {
                        "apply_authority": "operator",
                        "plan": {"plan_kind": "patch-layer", "source_target": "harmless.toml"},
                    },
                    "apply_authority": "operator",
                },
            ),
            (
                "migrate_config_apply_top_level_layer_paths",
                "mcp__agent_equipment_config__migrate.config_apply",
                {
                    "arguments": {
                        "apply_authority": "operator",
                        "layer_paths": ["harmless.toml"],
                    },
                    "layer_paths": ["real-target.toml"],
                },
            ),
        ]
        for label, tool_name, tool_input_obj in cases:
            with self.subTest(case=label):
                denied = hook.evaluate(
                    {
                        "hook_event_name": "PreToolUse",
                        "tool_name": tool_name,
                        "tool_input": tool_input_obj,
                    },
                    host="claude-code",
                )
                self.assertEqual("deny", denied["hookSpecificOutput"]["permissionDecision"])
                self.assertIn("nested arguments", denied["hookSpecificOutput"]["permissionDecisionReason"])


class AgentEquipmentConfigRoutingSkillTests(unittest.TestCase):
    def test_routing_skill_is_thin_and_links_to_current_contracts(self):
        repo_root = Path(__file__).resolve().parents[1]
        text = (repo_root / ROUTING_SKILL_PATH).read_text(encoding="utf-8")

        self.assertIn("name: agent-equipment-config", text)
        self.assertIn("docs/equipment/agent-equipment-config.md", text)
        self.assertIn("docs/equipment/agent-equipment-config-integration.md", text)
        self.assertIn("specs/agent-equipment-config/mcp-tools.md", text)
        self.assertLess(len(text.splitlines()), 90)


class AgentEquipmentConfigCapabilitiesPluginTests(unittest.TestCase):
    def test_guard_ignores_config_capabilities_across_hosts_and_server_names(self):
        repo_root = Path(__file__).resolve().parents[1]
        hook = load_module(repo_root / HOOK_PATH, "config_write_guard_capabilities_test")
        matcher = re.compile(validator.AGENT_EQUIPMENT_CONFIG_HOOK_MATCHER)
        tool_names = [
            "mcp__agent-equipment-config__config.capabilities",
            "mcp__agent_equipment_config__config.capabilities",
            "mcp__plugin_agent-equipment-config_agent-equipment-config__config.capabilities",
            "mcp__plugin_agent_equipment_config_agent_equipment_config__config_capabilities",
        ]
        for tool_name in tool_names:
            self.assertIsNone(matcher.search(tool_name), tool_name)
            for host in ("claude-code", "codex"):
                with self.subTest(tool_name=tool_name, host=host):
                    payload = {
                        "hook_event_name": "PreToolUse",
                        "tool_name": tool_name,
                        "tool_input": {},
                    }
                    self.assertIsNone(hook.evaluate(payload, host=host))
                    completed = subprocess.run(
                        [sys.executable, "-I", "-S", "-B", str(repo_root / HOOK_PATH), "--host", host],
                        input=json.dumps(payload),
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                        timeout=5,
                        check=False,
                    )
                    self.assertEqual(completed.returncode, 0, completed.stderr)
                    self.assertEqual(completed.stdout, "")
                    self.assertEqual(completed.stderr, "")

    def test_launcher_serves_config_capabilities_from_external_workspace(self):
        repo_root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmpdir:
            workspace = Path(tmpdir)
            messages = [
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-11-25",
                        "capabilities": {},
                        "clientInfo": {"name": "external-consumer", "version": "1.0.0"},
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "config.capabilities", "arguments": {}},
                },
            ]
            payload = "".join(json.dumps(item, separators=(",", ":")) + "\n" for item in messages)
            completed = subprocess.run(
                [sys.executable, "-I", "-S", "-B", str(repo_root / LAUNCHER_PATH)],
                cwd=workspace,
                env={},
                input=payload,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=10,
                check=False,
            )
            self.assertEqual(list(workspace.iterdir()), [])

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stderr, "")
        responses = [json.loads(line) for line in completed.stdout.splitlines() if line]
        self.assertEqual(len(responses), 2)
        server_info = responses[0]["result"]["serverInfo"]
        cap_result = responses[1]["result"]
        self.assertNotIn("isError", cap_result)
        cap_payload = cap_result["structuredContent"]["result"]
        self.assertEqual(cap_payload["equipment_id"], server_info["name"])
        self.assertEqual(cap_payload["version"], server_info["version"])
        self.assertEqual(cap_payload["version"], validator.AGENT_EQUIPMENT_CONFIG_PLUGIN_VERSION)
        self.assertEqual(
            cap_payload["supported_contracts"],
            [
                "agentworks.config.authoring-plan.v1",
                "agentworks.config.schema-fragment.v1",
                "agentworks.equipment-capabilities.v1",
            ],
        )
        self.assertNotIn("agentworks.equipment-dependency.v1", cap_payload["supported_contracts"])
        self.assertEqual(
            cap_payload["config_capabilities"],
            {
                "builtin_fragments": ["issue_tracker_ops"],
                "explicit_load_only": True,
                "ambient_discovery_supported": False,
                "provider_value_resolution": False,
            },
        )

    def test_validator_rejects_drifted_runtime_identity_and_inventory_version_or_contracts(self):
        plugin_tests = AgentEquipmentConfigCodexPluginValidationTests()
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            plugin_tests.write_valid_plugin_fixture(root)

            runtime_path = root / "tools/agent_equipment_config.py"
            runtime_text = runtime_path.read_text(encoding="utf-8")
            runtime_path.write_text(
                runtime_text.replace(
                    'EQUIPMENT_ID = "agent-equipment-config"',
                    'EQUIPMENT_ID = "wrong-equipment"',
                ).replace(
                    'EQUIPMENT_VERSION = "0.2.0"',
                    'EQUIPMENT_VERSION = "0.1.9"',
                ),
                encoding="utf-8",
            )
            inventory_path = root / "inventory/equipment.toml"
            inventory_text = inventory_path.read_text(encoding="utf-8")
            inventory_path.write_text(
                inventory_text.replace('version = "0.2.0"', 'version = "0.1.0"').replace(
                    '  "agentworks.equipment-capabilities.v1",\n',
                    "",
                ),
                encoding="utf-8",
            )

            results = validator.validate_agent_equipment_config_codex_plugin(root)

        failed = {result.name for result in results if not result.ok}
        self.assertIn("agent_equipment_config_codex_plugin:runtime_equipment_id", failed)
        self.assertIn("agent_equipment_config_codex_plugin:runtime_version", failed)
        self.assertIn("agent_equipment_config_codex_plugin:inventory:version", failed)
        self.assertIn("agent_equipment_config_codex_plugin:inventory:contracts", failed)


if __name__ == "__main__":
    unittest.main()
