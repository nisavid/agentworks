import ast
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import agent_equipment_config


FIXTURES = ROOT / "tests" / "fixtures" / "agent_equipment_config"
ROLECASTING_FRAGMENT = FIXTURES / "rolecasting.fragment.json"
ROLECASTING_REPO_POLICY = FIXTURES / "rolecasting-repo-policy.toml"
ROLECASTING_OPERATOR_LOCAL = FIXTURES / "rolecasting-operator-local.toml"
ROLECASTING_SESSION_OVERRIDE = FIXTURES / "rolecasting-session-override.toml"
REAL_SKILLS_FRAGMENT = FIXTURES / "real_skills_unleashed.fragment.toml"
REAL_SKILLS_REPO_POLICY = FIXTURES / "real-skills-repo-policy.toml"
REAL_SKILLS_OPERATOR_LOCAL = FIXTURES / "real-skills-operator-local.toml"
REAL_SKILLS_PLAIN_HANDOFF = FIXTURES / "real-skills-plain-handoff.toml"


class ExternalSchemaFragmentTests(unittest.TestCase):
    def write_file(self, root: Path, name: str, content: str) -> Path:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(content).lstrip(), encoding="utf-8")
        return path

    def write_json(self, root: Path, name: str, data: object) -> Path:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        return path

    def minimal_descriptor(self, **overrides: object) -> dict[str, object]:
        base: dict[str, object] = {
            "schema_version": agent_equipment_config.SCHEMA_FRAGMENT_SCHEMA_VERSION,
            "namespace": "custom_tool",
            "version": 1,
            "fields": {
                "mode": {"type": "string", "required": True, "enum": ["dry-run", "execute"]},
            },
        }
        base.update(overrides)
        return base

    def run_cli_json(self, argv: list[str], *, stdin_text: str | None = None) -> tuple[int, dict[str, object], str]:
        stdout = io.StringIO()
        stderr = io.StringIO()
        stdin = io.StringIO(stdin_text) if stdin_text is not None else None
        exit_code = agent_equipment_config.run(argv, stdout=stdout, stderr=stderr, stdin=stdin)
        payload = json.loads(stdout.getvalue()) if stdout.getvalue().strip() else {}
        return exit_code, payload, stderr.getvalue()

    # ------------------------------------------------------------------
    # Descriptor loading & closed-world security validation
    # ------------------------------------------------------------------

    def test_loads_valid_json_and_toml_descriptors_with_all_field_types(self):
        rolecasting = agent_equipment_config.load_schema_fragment(ROLECASTING_FRAGMENT)
        real_skills = agent_equipment_config.load_schema_fragment(REAL_SKILLS_FRAGMENT)

        self.assertEqual(rolecasting.namespace, "rolecasting")
        self.assertEqual(rolecasting.version, 2)
        self.assertTrue(rolecasting.fields["provider_api_key"].secret_reference)
        self.assertEqual(rolecasting.fields["legacy_writer_mode"].replacement, "writer_routing")
        self.assertEqual(len(rolecasting.migrations), 1)
        self.assertEqual(len(rolecasting.semantic_rules), 4)

        self.assertEqual(real_skills.namespace, "real_skills_unleashed")
        self.assertEqual(real_skills.version, 2)
        self.assertEqual(real_skills.fields["batch_limit"].type, "integer")
        self.assertEqual(real_skills.fields["batch_limit"].default, 10)
        self.assertEqual(real_skills.fields["risk_threshold"].type, "number")
        self.assertEqual(real_skills.fields["risk_threshold"].default, 0.5)
        self.assertEqual(real_skills.fields["confirm_external_writes"].type, "boolean")
        self.assertEqual(real_skills.fields["triage_tags"].type, "array")
        self.assertTrue(real_skills.fields["tracker_handle"].secret_reference)
        self.assertEqual(len(real_skills.migrations), 1)
        self.assertEqual(len(real_skills.semantic_rules), 2)

    def test_zero_code_execution_imports_and_calls_in_config_module(self):
        source = (ROOT / "tools" / "agent_equipment_config.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        forbidden_imports = {"importlib", "subprocess", "runpy", "ctypes"}
        forbidden_bare_calls = {"eval", "exec", "compile", "__import__"}
        forbidden_attr_calls = {"eval", "exec", "__import__", "import_module", "exec_module", "system", "popen"}

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertNotIn(alias.name.split(".", 1)[0], forbidden_imports)
            elif isinstance(node, ast.ImportFrom) and node.module:
                self.assertNotIn(node.module.split(".", 1)[0], forbidden_imports)
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name):
                    self.assertNotIn(node.func.id, forbidden_bare_calls)
                elif isinstance(node.func, ast.Attribute):
                    self.assertNotIn(node.func.attr, forbidden_attr_calls)
                    if node.func.attr == "compile":
                        self.assertIsInstance(node.func.value, ast.Name)
                        self.assertEqual(node.func.value.id, "re")

    def test_rejects_symlinks_and_non_regular_files(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            target = self.write_json(root, "real.json", self.minimal_descriptor())
            link = root / "link.json"
            os.symlink(target, link)
            broken = root / "broken.json"
            os.symlink(root / "missing.json", broken)
            directory = root / "dir.json"
            directory.mkdir()

            with self.assertRaisesRegex(agent_equipment_config.ConfigError, "must not be a symlink"):
                agent_equipment_config.load_schema_fragment(link)
            with self.assertRaisesRegex(agent_equipment_config.ConfigError, "must not be a symlink"):
                agent_equipment_config.load_schema_fragment(broken)
            with self.assertRaisesRegex(agent_equipment_config.ConfigError, "must be a regular file"):
                agent_equipment_config.load_schema_fragment(directory)

            if hasattr(os, "mkfifo"):
                fifo = root / "pipe.json"
                os.mkfifo(fifo)
                with self.assertRaisesRegex(agent_equipment_config.ConfigError, "must be a regular file"):
                    agent_equipment_config.load_schema_fragment(fifo)

    def test_rejects_unsupported_extensions_oversized_and_malformed_descriptors(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            py_file = self.write_file(root, "evil.py", "raise RuntimeError('should never execute')\n")
            bad_json = self.write_file(root, "bad.json", "{not valid json")
            dup_json = self.write_file(
                root,
                "dup.json",
                '{"schema_version":"agentworks.config.schema-fragment.v1","namespace":"a","namespace":"b","version":1,"fields":{}}',
            )
            nan_json = self.write_file(
                root,
                "nan.json",
                '{"schema_version":"agentworks.config.schema-fragment.v1","namespace":"a","version":1,"fields":{"x":{"type":"number","default":NaN}}}',
            )
            list_json = self.write_file(root, "list.json", "[]\n")
            bad_toml = self.write_file(root, "bad.toml", "schema_version = [unclosed\n")
            bad_utf8 = root / "bad_utf8.json"
            bad_utf8.write_bytes(b"\xff\xfe\xfd")
            oversized = root / "huge.json"
            oversized.write_bytes(b" " * (agent_equipment_config.MAX_SCHEMA_FRAGMENT_BYTES + 1))

            with self.assertRaisesRegex(agent_equipment_config.ConfigError, r"\.json or \.toml"):
                agent_equipment_config.load_schema_fragment(py_file)
            with self.assertRaisesRegex(agent_equipment_config.ConfigError, "could not parse JSON"):
                agent_equipment_config.load_schema_fragment(bad_json)
            with self.assertRaisesRegex(agent_equipment_config.ConfigError, "duplicate JSON object key"):
                agent_equipment_config.load_schema_fragment(dup_json)
            with self.assertRaisesRegex(agent_equipment_config.ConfigError, "non-standard JSON constant"):
                agent_equipment_config.load_schema_fragment(nan_json)
            with self.assertRaisesRegex(agent_equipment_config.ConfigError, "must be an object/table"):
                agent_equipment_config.load_schema_fragment(list_json)
            with self.assertRaisesRegex(agent_equipment_config.ConfigError, "could not parse TOML"):
                agent_equipment_config.load_schema_fragment(bad_toml)
            with self.assertRaisesRegex(agent_equipment_config.ConfigError, "valid UTF-8"):
                agent_equipment_config.load_schema_fragment(bad_utf8)
            with self.assertRaisesRegex(agent_equipment_config.ConfigError, "exceeds maximum size"):
                agent_equipment_config.load_schema_fragment(oversized)

    def test_rejects_reserved_builtin_duplicate_and_invalid_namespaces(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            reserved = self.write_json(root, "reserved.json", self.minimal_descriptor(namespace="agent_equipment_config"))
            builtin_collision = self.write_json(root, "builtin.json", self.minimal_descriptor(namespace="issue_tracker_ops"))
            invalid_ns = self.write_json(root, "invalid.json", self.minimal_descriptor(namespace="Bad-Name"))
            first = self.write_json(root, "first.json", self.minimal_descriptor(namespace="custom_alpha"))
            second = self.write_json(root, "second.json", self.minimal_descriptor(namespace="custom_alpha"))

            with self.assertRaisesRegex(agent_equipment_config.ConfigError, "reserved"):
                agent_equipment_config.load_schema_fragment(reserved)
            with self.assertRaisesRegex(agent_equipment_config.ConfigError, "built-in namespace"):
                agent_equipment_config.load_schema_fragment(builtin_collision)
            with self.assertRaisesRegex(agent_equipment_config.ConfigError, "lowercase identifier"):
                agent_equipment_config.load_schema_fragment(invalid_ns)
            with self.assertRaisesRegex(agent_equipment_config.ConfigError, "duplicate schema fragment namespace"):
                agent_equipment_config.load_schema_fragments([first, second])
            with self.assertRaisesRegex(agent_equipment_config.ConfigError, "duplicate schema fragment namespace"):
                agent_equipment_config.load_schema_fragments([first, first])

        # Also verify CLI and MCP reject built-in collision and duplicate external registration
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            builtin_collision = self.write_json(root, "builtin.json", self.minimal_descriptor(namespace="issue_tracker_ops"))
            first = self.write_json(root, "first.json", self.minimal_descriptor(namespace="dup_ns"))
            second = self.write_json(root, "second.json", self.minimal_descriptor(namespace="dup_ns"))

            code, _payload, err = self.run_cli_json(
                ["config", "resolve", "--issue-tracker-ops", "--schema-fragment", str(builtin_collision)]
            )
            self.assertEqual(code, 2)
            self.assertIn("built-in namespace", err)

            code, _payload, err = self.run_cli_json(
                ["config", "resolve", "--schema-fragment", str(first), "--schema-fragment", str(second)]
            )
            self.assertEqual(code, 2)
            self.assertIn("duplicate schema fragment namespace", err)

            mcp_res = agent_equipment_config.call_mcp_tool(
                "config.resolve",
                {"fragment_paths": [str(first), str(second)]},
            )
            self.assertTrue(mcp_res["isError"])
            self.assertIn("duplicate schema fragment namespace", mcp_res["content"][0]["text"])

    def test_rejects_unknown_keys_invalid_fields_direct_secrets_and_bad_rules(self):
        cases = [
            ("wrong schema_version", self.minimal_descriptor(schema_version="v0"), "schema_version must be"),
            ("unknown top-level key", self.minimal_descriptor(exec_hook="echo pwned"), "unknown key"),
            ("boolean version", self.minimal_descriptor(version=True), "positive integer"),
            ("zero version", self.minimal_descriptor(version=0), "positive integer"),
            (
                "unknown field key",
                self.minimal_descriptor(fields={"mode": {"type": "string", "validator_code": "1+1"}}),
                "unknown key",
            ),
            (
                "dotted field name",
                self.minimal_descriptor(fields={"bad.name": {"type": "string"}}),
                "invalid field name",
            ),
            (
                "unknown field type",
                self.minimal_descriptor(fields={"mode": {"type": "python_callable"}}),
                r"\.type must be one of",
            ),
            (
                "bool default for integer",
                self.minimal_descriptor(fields={"count": {"type": "integer", "default": True}}),
                "must match field type",
            ),
            (
                "default outside enum",
                self.minimal_descriptor(fields={"mode": {"type": "string", "enum": ["a"], "default": "b"}}),
                "declared enum values",
            ),
            (
                "replacement without deprecated",
                self.minimal_descriptor(
                    fields={"old": {"type": "string", "replacement": "new"}, "new": {"type": "string"}}
                ),
                "requires deprecated = true",
            ),
            (
                "unknown replacement",
                self.minimal_descriptor(
                    fields={"old": {"type": "string", "deprecated": True, "replacement": "missing"}}
                ),
                "unknown field",
            ),
            (
                "secret_reference on non-object",
                self.minimal_descriptor(fields={"handle": {"type": "string", "secret_reference": True}}),
                "requires type = 'object'",
            ),
            (
                "direct secret default on sensitive field",
                self.minimal_descriptor(fields={"api_token": {"type": "string", "default": "raw-secret-val"}}),
                "must not embed direct secret values",
            ),
            (
                "direct secret default inside secret_reference field",
                self.minimal_descriptor(
                    fields={
                        "provider_handle": {
                            "type": "object",
                            "secret_reference": True,
                            "default": {"kind": "env", "name": "H", "value": "leaked"},
                        }
                    }
                ),
                "must not embed direct secret values",
            ),
            (
                "migration from_version >= version",
                self.minimal_descriptor(
                    version=2,
                    migrations=[{"from_version": 2, "field_renames": {}, "note": "bad"}],
                ),
                "must be less than fragment version",
            ),
            (
                "migration unknown rename target",
                self.minimal_descriptor(
                    version=2,
                    migrations=[{"from_version": 1, "field_renames": {"old": "missing"}, "note": "bad"}],
                ),
                "is not declared in fields",
            ),
            (
                "unknown semantic rule kind",
                self.minimal_descriptor(
                    semantic_rules=[{"kind": "python_eval", "message": "nope"}]
                ),
                r"\.kind must be one of",
            ),
            (
                "semantic rule referencing unknown field",
                self.minimal_descriptor(
                    semantic_rules=[
                        {
                            "kind": "forbid_when",
                            "when": {"ghost": "x"},
                            "message": "bad",
                        }
                    ]
                ),
                "references unknown field",
            ),
            (
                "semantic rule comparing secret_reference value",
                self.minimal_descriptor(
                    fields={
                        "mode": {"type": "string"},
                        "provider_handle": {"type": "object", "secret_reference": True},
                    },
                    semantic_rules=[
                        {
                            "kind": "forbid_when",
                            "when": {"provider_handle": {"equals": {"kind": "env", "name": "X"}}},
                            "message": "no secret value probing",
                        }
                    ],
                ),
                "only support 'present' predicates",
            ),
            (
                "require_when missing assertions",
                self.minimal_descriptor(
                    semantic_rules=[{"kind": "require_when", "when": {"mode": "execute"}, "message": "bad"}]
                ),
                "must declare require_fields and/or require_values",
            ),
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            for idx, (label, descriptor, expected_regex) in enumerate(cases):
                with self.subTest(case=label):
                    path = self.write_json(root, f"case_{idx}.json", descriptor)
                    with self.assertRaisesRegex(agent_equipment_config.ConfigError, expected_regex):
                        agent_equipment_config.load_schema_fragment(path)

    # ------------------------------------------------------------------
    # Bounded declarative semantic_rules & secret_reference metadata
    # ------------------------------------------------------------------

    def test_declarative_semantic_rules_cover_all_four_kinds_and_mutation_gating(self):
        fragment = agent_equipment_config.load_schema_fragment(ROLECASTING_FRAGMENT)
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)

            # 1. require_when: delegated requires delegate_writer_model
            missing_delegate = self.write_file(
                root,
                "missing_delegate.toml",
                """
                [agent_equipment_config.layer]
                name = "repository policy"
                category = "committed durable config"

                [rolecasting]
                writer_routing = "delegated"
                default_model_tier = "reasoning"
                reasoning_effort = "medium"
                """,
            )
            res = agent_equipment_config.effective_config([missing_delegate], [fragment], requested_behavior="advisory")
            self.assertEqual(res["safety_status"], "unsafe")
            self.assertIn(
                "delegated writer_routing requires delegate_writer_model",
                [item["detail"] for item in res["diagnostics"]],
            )

            # 2. allowed_combinations: deep + low is disallowed
            bad_combo = self.write_file(
                root,
                "bad_combo.toml",
                """
                [agent_equipment_config.layer]
                name = "repository policy"
                category = "committed durable config"

                [rolecasting]
                writer_routing = "single-writer"
                default_model_tier = "deep"
                reasoning_effort = "low"
                """,
            )
            res = agent_equipment_config.effective_config([bad_combo], [fragment], requested_behavior="advisory")
            self.assertEqual(res["safety_status"], "unsafe")
            self.assertIn(
                "reasoning_effort is incompatible with default_model_tier",
                [item["detail"] for item in res["diagnostics"]],
            )

            # 3. mutually_exclusive: allow_implicit_fallback + require_explicit_handoff
            mutex = self.write_file(
                root,
                "mutex.toml",
                """
                [agent_equipment_config.layer]
                name = "repository policy"
                category = "committed durable config"

                [rolecasting]
                writer_routing = "single-writer"
                default_model_tier = "standard"
                reasoning_effort = "low"
                allow_implicit_fallback = true
                require_explicit_handoff = true
                """,
            )
            res = agent_equipment_config.effective_config([mutex], [fragment], requested_behavior="advisory")
            self.assertEqual(res["safety_status"], "unsafe")
            self.assertIn(
                "allow_implicit_fallback and require_explicit_handoff cannot both be enabled",
                [item["detail"] for item in res["diagnostics"]],
            )

            # 4. forbid_when (mutation-gated): allow_implicit_fallback=true allowed in advisory, blocked in mutation
            fallback_only = self.write_file(
                root,
                "fallback_only.toml",
                """
                [agent_equipment_config.layer]
                name = "repository policy"
                category = "committed durable config"

                [rolecasting]
                writer_routing = "single-writer"
                default_model_tier = "standard"
                reasoning_effort = "low"
                allow_implicit_fallback = true
                """,
            )
            advisory = agent_equipment_config.effective_config([fallback_only], [fragment], requested_behavior="advisory")
            mutation = agent_equipment_config.effective_config([fallback_only], [fragment], requested_behavior="mutation")
            self.assertEqual(advisory["safety_status"], "usable")
            self.assertEqual(mutation["safety_status"], "unsafe")
            self.assertEqual(mutation["enforcement_projection"]["classification"], "blocking")
            self.assertIn(
                "mutation-capable routing forbids allow_implicit_fallback",
                [item["detail"] for item in mutation["diagnostics"]],
            )

    def test_secret_reference_field_metadata_blocks_direct_secrets_on_non_keyword_names(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bad_layer = self.write_file(
                root,
                "direct_secret.toml",
                """
                [agent_equipment_config.layer]
                name = "repository policy"
                category = "committed durable config"

                [real_skills_unleashed]
                tracker_preflight = "required"
                workflow_mode = "interactive"
                tracker_handle = { kind = "env", name = "HANDLE_NAME", value = "super-secret-raw-value" }
                """,
            )

            code, payload, err = self.run_cli_json(
                [
                    "config",
                    "resolve",
                    "--layer",
                    str(bad_layer),
                    "--schema-fragment",
                    str(REAL_SKILLS_FRAGMENT),
                    "--requested-behavior",
                    "mutation",
                ]
            )

            self.assertEqual(code, 0, err)
            self.assertEqual(payload["safety_status"], "unsafe")
            self.assertIn("secret boundary violation", [d["kind"] for d in payload["diagnostics"]])
            rendered = json.dumps(payload)
            self.assertNotIn("super-secret-raw-value", rendered)
            self.assertNotIn("HANDLE_NAME", rendered)
            self.assertIn(agent_equipment_config.REDACTED, rendered)

            # Authoring proposal also refuses direct string on non-keyword secret_reference field and redacts it
            prop_code, prop_payload, _prop_err = self.run_cli_json(
                [
                    "config",
                    "propose",
                    "--schema-fragment",
                    str(REAL_SKILLS_FRAGMENT),
                    "--set",
                    "real_skills_unleashed.tracker_handle=raw-unwrapped-secret",
                ]
            )
            self.assertEqual(prop_code, 1)
            self.assertIn("secret_boundary_violation", prop_payload["refusal_codes"])
            self.assertNotIn("raw-unwrapped-secret", json.dumps(prop_payload))

    # ------------------------------------------------------------------
    # CLI & MCP parity across all 9 fragment-consuming operations
    # ------------------------------------------------------------------

    def test_mcp_tool_definitions_publish_fragment_paths_across_all_nine_tools(self):
        tools = {tool["name"]: tool for tool in agent_equipment_config.mcp_tool_definitions()}
        fragment_requiring = [
            "config.resolve",
            "config.validate",
            "config.propose",
            "config.patch",
            "config.create_layer",
            "onboard.config",
            "migrate.config_preview",
            "migrate.config_apply",
        ]
        for name in fragment_requiring:
            schema = tools[name]["inputSchema"]
            self.assertIn("fragment_paths", schema["properties"], name)
            self.assertIn("fragments", schema["properties"], name)
            self.assertEqual(
                schema.get("anyOf"),
                [{"required": ["fragments"]}, {"required": ["fragment_paths"]}],
                name,
            )

        # config.apply keeps required=["plan", "apply_authority"], adds optional layer_paths & fragment_paths, still excludes fragments/changes
        apply_schema = tools["config.apply"]["inputSchema"]
        self.assertEqual(apply_schema["required"], ["plan", "apply_authority"])
        self.assertIn("fragment_paths", apply_schema["properties"])
        self.assertIn("layer_paths", apply_schema["properties"])
        self.assertNotIn("fragments", apply_schema["properties"])
        self.assertNotIn("changes", apply_schema["properties"])

        # Rejects missing both fragments and fragment_paths
        missing_both = agent_equipment_config.call_mcp_tool("config.resolve", {})
        self.assertTrue(missing_both["isError"])
        self.assertIn("at least one of fragments or fragment_paths is required", missing_both["content"][0]["text"])

        # Rejects empty fragment_paths string item
        empty_item = agent_equipment_config.call_mcp_tool("config.resolve", {"fragment_paths": [""]})
        self.assertTrue(empty_item["isError"])
        self.assertIn("must be at least 1 character(s) long", empty_item["content"][0]["text"])

    def test_cli_and_mcp_parity_for_authoring_and_apply_with_external_fragments(self):
        with tempfile.TemporaryDirectory() as tmpdir, contextlib.chdir(tmpdir):
            root = Path(tmpdir)
            repo_layer = root / "repo.toml"
            shutil.copyfile(ROLECASTING_REPO_POLICY, repo_layer)

            # 1. config propose / config.propose
            cli_code, cli_prop, err = self.run_cli_json(
                [
                    "config",
                    "propose",
                    "--schema-fragment",
                    str(ROLECASTING_FRAGMENT),
                    "--set",
                    "rolecasting.writer_routing=delegated",
                    "--set",
                    "rolecasting.delegate_writer_model=worker-strong",
                ]
            )
            self.assertEqual(cli_code, 0, err)
            mcp_prop = agent_equipment_config.call_mcp_tool(
                "config.propose",
                {
                    "fragment_paths": [str(ROLECASTING_FRAGMENT)],
                    "changes": [
                        {"path": "rolecasting.delegate_writer_model", "value": "worker-strong"},
                        {"path": "rolecasting.writer_routing", "value": "delegated"},
                    ],
                },
            )
            self.assertFalse(mcp_prop.get("isError", False))
            self.assertEqual(cli_prop["affected_namespaces"], ["rolecasting"])
            self.assertEqual(mcp_prop["structuredContent"]["result"]["affected_namespaces"], ["rolecasting"])
            self.assertEqual(mcp_prop["structuredContent"]["result"]["refusal_codes"], [])

            # 2. config patch -> config apply (CLI)
            patch_code, patch_plan, err = self.run_cli_json(
                [
                    "config",
                    "patch",
                    "--layer",
                    str(repo_layer),
                    "--source-target",
                    str(repo_layer),
                    "--schema-fragment",
                    str(ROLECASTING_FRAGMENT),
                    "--set",
                    "rolecasting.writer_routing=delegated",
                    "--set",
                    "rolecasting.delegate_writer_model=worker-strong",
                    "--plan-authority",
                    "operator",
                ]
            )
            self.assertEqual(patch_code, 0, err)
            self.assertEqual(patch_plan["refusal_codes"], [])
            plan_file = self.write_json(root, "patch-plan.json", patch_plan)

            # 2a. Fail-closed CLI apply when --schema-fragment is omitted
            fail_code, fail_payload, _fail_err = self.run_cli_json(
                ["config", "apply", "--plan", str(plan_file), "--apply-authority", "operator"]
            )
            self.assertEqual(fail_code, 1)
            self.assertFalse(fail_payload["applied"])
            self.assertIn("validation_failed", fail_payload["refusal_codes"])
            self.assertIn("partial_write_blocked", fail_payload["refusal_codes"])
            self.assertEqual(repo_layer.read_text(encoding="utf-8"), ROLECASTING_REPO_POLICY.read_text(encoding="utf-8"))

            # 2b. Fail-closed CLI apply when wrong external fragment is supplied
            wrong_code, wrong_payload, _wrong_err = self.run_cli_json(
                [
                    "config",
                    "apply",
                    "--plan",
                    str(plan_file),
                    "--schema-fragment",
                    str(REAL_SKILLS_FRAGMENT),
                    "--apply-authority",
                    "operator",
                ]
            )
            self.assertEqual(wrong_code, 1)
            self.assertFalse(wrong_payload["applied"])
            self.assertIn("validation_failed", wrong_payload["refusal_codes"])

            # 2c. Fail-closed MCP config.apply when fragment_paths is omitted
            mcp_missing = agent_equipment_config.call_mcp_tool(
                "config.apply",
                {"plan": patch_plan, "apply_authority": "operator"},
            )
            self.assertFalse(mcp_missing.get("isError", False))
            self.assertFalse(mcp_missing["structuredContent"]["result"]["applied"])
            self.assertIn("validation_failed", mcp_missing["structuredContent"]["result"]["refusal_codes"])

            # 2d. Succeeds via CLI config apply with matching --schema-fragment
            ok_code, ok_payload, err = self.run_cli_json(
                [
                    "config",
                    "apply",
                    "--plan",
                    str(plan_file),
                    "--schema-fragment",
                    str(ROLECASTING_FRAGMENT),
                    "--apply-authority",
                    "operator",
                ]
            )
            self.assertEqual(ok_code, 0, err)
            self.assertTrue(ok_payload["applied"])
            updated = agent_equipment_config.load_toml(repo_layer)
            self.assertEqual(updated["rolecasting"]["writer_routing"], "delegated")
            self.assertEqual(updated["rolecasting"]["delegate_writer_model"], "worker-strong")

            # 3. config.create_layer -> config.apply via MCP with external + built-in namespaces combined
            new_layer = root / "created-local.toml"
            create_res = agent_equipment_config.call_mcp_tool(
                "config.create_layer",
                {
                    "destination": str(new_layer),
                    "layer_name": "user/operator local overrides",
                    "source_category": "local-only operator config",
                    "fragments": ["issue_tracker_ops"],
                    "fragment_paths": [str(REAL_SKILLS_FRAGMENT)],
                    "changes": [
                        {"path": "issue_tracker_ops.mode", "value": "dry-run"},
                        {"path": "issue_tracker_ops.external_disclosure", "value": "blocked"},
                        {"path": "real_skills_unleashed.tracker_preflight", "value": "required"},
                        {"path": "real_skills_unleashed.workflow_mode", "value": "interactive"},
                    ],
                    "plan_authority": "operator",
                },
            )
            self.assertFalse(create_res.get("isError", False))
            create_plan = create_res["structuredContent"]["result"]
            self.assertEqual(create_plan["refusal_codes"], [])

            # Missing fragment_paths fails closed even though issue_tracker_ops is built-in
            missing_ext_apply = agent_equipment_config.call_mcp_tool(
                "config.apply",
                {"plan": create_plan, "apply_authority": "operator"},
            )
            self.assertFalse(missing_ext_apply["structuredContent"]["result"]["applied"])
            self.assertFalse(new_layer.exists())

            # Supplying external fragment_paths succeeds and resolves built-in + external together
            apply_res = agent_equipment_config.call_mcp_tool(
                "config.apply",
                {
                    "plan": create_plan,
                    "apply_authority": "operator",
                    "fragment_paths": [str(REAL_SKILLS_FRAGMENT)],
                },
            )
            self.assertFalse(apply_res.get("isError", False))
            self.assertTrue(apply_res["structuredContent"]["result"]["applied"])
            self.assertTrue(new_layer.exists())
            created_doc = agent_equipment_config.load_toml(new_layer)
            self.assertEqual(created_doc["agent_equipment_config"]["fragment_versions"]["issue_tracker_ops"], 3)
            self.assertEqual(created_doc["agent_equipment_config"]["fragment_versions"]["real_skills_unleashed"], 2)
            self.assertEqual(created_doc["real_skills_unleashed"]["workflow_mode"], "interactive")

    def test_cli_and_mcp_migration_preview_and_apply_for_external_fragment(self):
        with tempfile.TemporaryDirectory() as tmpdir, contextlib.chdir(tmpdir):
            root = Path(tmpdir)
            stale_layer = self.write_file(
                root,
                "stale-real-skills.toml",
                """
                [agent_equipment_config.layer]
                name = "repository policy"
                category = "committed durable config"
                trusted = true

                [agent_equipment_config.fragment_versions]
                real_skills_unleashed = 1

                [real_skills_unleashed]
                preflight_mode = "required"
                workflow_mode = "interactive"
                """,
            )

            # CLI migrate config preview
            prev_code, prev_payload, err = self.run_cli_json(
                [
                    "migrate",
                    "config",
                    "preview",
                    "--layer",
                    str(stale_layer),
                    "--schema-fragment",
                    str(REAL_SKILLS_FRAGMENT),
                ]
            )
            self.assertEqual(prev_code, 0, err)
            self.assertEqual(prev_payload["mode"], "dry-run")
            self.assertFalse(prev_payload["applied"])
            self.assertEqual(len(prev_payload["applications"]), 1)
            self.assertEqual(prev_payload["applications"][0]["namespace"], "real_skills_unleashed")
            self.assertEqual(prev_payload["applications"][0]["from_version"], 1)
            self.assertEqual(prev_payload["applications"][0]["to_version"], 2)

            # MCP migrate.config_preview parity
            mcp_prev = agent_equipment_config.call_mcp_tool(
                "migrate.config_preview",
                {"layer_paths": [str(stale_layer)], "fragment_paths": [str(REAL_SKILLS_FRAGMENT)]},
            )
            self.assertFalse(mcp_prev.get("isError", False))
            self.assertEqual(mcp_prev["structuredContent"]["result"]["mode"], "dry-run")
            self.assertEqual(len(mcp_prev["structuredContent"]["result"]["applications"]), 1)

            # MCP migrate.config_apply writes migrated file
            mcp_apply = agent_equipment_config.call_mcp_tool(
                "migrate.config_apply",
                {
                    "layer_paths": [str(stale_layer)],
                    "fragment_paths": [str(REAL_SKILLS_FRAGMENT)],
                    "apply_authority": "operator",
                },
            )
            self.assertFalse(mcp_apply.get("isError", False))
            self.assertTrue(mcp_apply["structuredContent"]["result"]["applied"])
            migrated = agent_equipment_config.load_toml(stale_layer)
            self.assertEqual(migrated["agent_equipment_config"]["fragment_versions"]["real_skills_unleashed"], 2)
            self.assertEqual(migrated["real_skills_unleashed"]["tracker_preflight"], "required")
            self.assertNotIn("preflight_mode", migrated["real_skills_unleashed"])

            # Validate after migration passes via CLI
            val_code, val_payload, err = self.run_cli_json(
                [
                    "config",
                    "validate",
                    "--layer",
                    str(stale_layer),
                    "--schema-fragment",
                    str(REAL_SKILLS_FRAGMENT),
                ]
            )
            self.assertEqual(val_code, 0, err)
            self.assertTrue(val_payload["passed"])
            self.assertEqual(val_payload["safety_status"], "usable")

    # ------------------------------------------------------------------
    # Multi-layer E2E & realistic consumer-contract proof fixtures
    # ------------------------------------------------------------------

    def test_provingkit_rolecasting_multilayer_policy_lock_and_fail_closed_absence(self):
        # 1. Valid 3-layer stack: committed repo policy + local operator overrides + session handoff
        code, resolved, err = self.run_cli_json(
            [
                "config",
                "resolve",
                "--layer",
                str(ROLECASTING_REPO_POLICY),
                "--layer",
                str(ROLECASTING_OPERATOR_LOCAL),
                "--plain-handoff",
                str(ROLECASTING_SESSION_OVERRIDE),
                "--schema-fragment",
                str(ROLECASTING_FRAGMENT),
                "--requested-behavior",
                "mutation",
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(resolved["safety_status"], "usable")
        self.assertEqual(resolved["effective"]["rolecasting"]["writer_routing"]["value"], "single-writer")
        self.assertEqual(resolved["effective"]["rolecasting"]["default_model_tier"]["value"], "deep")
        self.assertEqual(resolved["effective"]["rolecasting"]["default_model_tier"]["layer"], "user/operator local overrides")
        self.assertEqual(resolved["effective"]["rolecasting"]["reasoning_effort"]["layer"], "session overrides")
        # Secret reference metadata preserved & name redacted in CLI output
        provider_key = resolved["effective"]["rolecasting"]["provider_api_key"]["secret_reference"]
        self.assertEqual(provider_key["kind"], "env")
        self.assertEqual(provider_key["name"], agent_equipment_config.REDACTED)
        self.assertEqual(provider_key["resolution_status"], "unresolved")
        self.assertNotIn("ROLECASTING_PROVIDER_KEY_HANDLE", json.dumps(resolved))

        # 2. Policy Authority lock prevents session override from weakening writer_routing
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            override_attempt = self.write_file(
                root,
                "attempt.toml",
                """
                [rolecasting]
                writer_routing = "delegated"
                delegate_writer_model = "unapproved-worker"
                """,
            )
            val_code, val_payload, _val_err = self.run_cli_json(
                [
                    "config",
                    "validate",
                    "--layer",
                    str(ROLECASTING_REPO_POLICY),
                    "--layer",
                    str(ROLECASTING_OPERATOR_LOCAL),
                    "--plain-handoff",
                    str(override_attempt),
                    "--schema-fragment",
                    str(ROLECASTING_FRAGMENT),
                    "--requested-behavior",
                    "mutation",
                ]
            )
            self.assertEqual(val_code, 1)
            self.assertFalse(val_payload["passed"])
            self.assertEqual(val_payload["safety_status"], "conflicted")
            self.assertEqual(val_payload["enforcement_projection"]["classification"], "blocking")
            self.assertIn("blocked override", [d["kind"] for d in val_payload["diagnostics"]])

        # 3. Fail-closed absence behavior when shared Config is absent or incomplete
        absent_mcp = agent_equipment_config.call_mcp_tool(
            "onboard.config",
            {"fragment_paths": [str(ROLECASTING_FRAGMENT)], "shared_config_present": False},
        )
        self.assertFalse(absent_mcp.get("isError", False))
        absent_result = absent_mcp["structuredContent"]["result"]
        self.assertEqual(absent_result["onboarding_status"], "missing_shared_config")
        self.assertEqual(absent_result["handoff_behavior"]["mutation_capable_behavior"], "blocked")

        rolecasting_frag = agent_equipment_config.load_schema_fragment(ROLECASTING_FRAGMENT)
        consumer_absent = agent_equipment_config.evaluate_consumer_config(
            [],
            [rolecasting_frag],
            equipment="rolecasting",
            requested_behavior="mutation",
        )
        self.assertEqual(consumer_absent["effective_config"]["safety_status"], "incomplete")
        self.assertEqual(consumer_absent["consumer_action_decision"]["state"], "blocking")
        self.assertEqual(consumer_absent["consumer_action_decision"]["fallback"], "advisory dry-run")

    def test_real_skills_unleashed_multilayer_mutation_gate_and_clean_absent_fallback(self):
        # 1. Valid 3-layer stack via MCP config.validate + config.resolve
        val_mcp = agent_equipment_config.call_mcp_tool(
            "config.validate",
            {
                "layer_paths": [str(REAL_SKILLS_REPO_POLICY), str(REAL_SKILLS_OPERATOR_LOCAL)],
                "fragment_paths": [str(REAL_SKILLS_FRAGMENT)],
                "requested_behavior": "mutation",
                "include_effective_config": True,
            },
        )
        self.assertFalse(val_mcp.get("isError", False))
        val_result = val_mcp["structuredContent"]["result"]
        self.assertTrue(val_result["passed"])
        self.assertEqual(val_result["safety_status"], "usable")
        eff = val_result["effective_config"]["effective"]["real_skills_unleashed"]
        self.assertEqual(eff["tracker_preflight"]["value"], "required")
        self.assertEqual(eff["workflow_mode"]["value"], "interactive")
        self.assertEqual(eff["batch_limit"]["value"], 5)
        self.assertEqual(eff["risk_threshold"]["value"], 0.25)
        self.assertEqual(eff["triage_tags"]["value"], ["triage", "preflight"])
        self.assertEqual(eff["tracker_handle"]["secret_reference"]["name"], agent_equipment_config.REDACTED)
        self.assertNotIn("TRACKER_PREFLIGHT_SECRET_HANDLE", json.dumps(val_result))

        # 2. Autonomous mutation gate: passes when tracker_handle secret reference is present, fails closed when absent
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            autonomous_handoff = self.write_file(
                root,
                "autonomous.toml",
                """
                [real_skills_unleashed]
                workflow_mode = "autonomous"
                """,
            )
            # With operator local layer (provides tracker_handle secret reference) -> usable!
            with_handle = agent_equipment_config.call_mcp_tool(
                "config.validate",
                {
                    "layer_paths": [str(REAL_SKILLS_REPO_POLICY), str(REAL_SKILLS_OPERATOR_LOCAL)],
                    "plain_handoff_paths": [str(autonomous_handoff)],
                    "fragment_paths": [str(REAL_SKILLS_FRAGMENT)],
                    "requested_behavior": "mutation",
                },
            )
            self.assertTrue(with_handle["structuredContent"]["result"]["passed"])

            # Without operator local layer (missing tracker_handle) -> blocked for mutation, usable for advisory!
            without_handle_mut = agent_equipment_config.call_mcp_tool(
                "config.validate",
                {
                    "layer_paths": [str(REAL_SKILLS_REPO_POLICY)],
                    "plain_handoff_paths": [str(autonomous_handoff)],
                    "fragment_paths": [str(REAL_SKILLS_FRAGMENT)],
                    "requested_behavior": "mutation",
                },
            )
            self.assertFalse(without_handle_mut["structuredContent"]["result"]["passed"])
            self.assertEqual(without_handle_mut["structuredContent"]["result"]["safety_status"], "unsafe")

            without_handle_adv = agent_equipment_config.call_mcp_tool(
                "config.validate",
                {
                    "layer_paths": [str(REAL_SKILLS_REPO_POLICY)],
                    "plain_handoff_paths": [str(autonomous_handoff)],
                    "fragment_paths": [str(REAL_SKILLS_FRAGMENT)],
                    "requested_behavior": "advisory",
                },
            )
            self.assertTrue(without_handle_adv["structuredContent"]["result"]["passed"])

        # 3. Clean absent-Config fallback: onboard --shared-config-missing + plain handoff promotion
        onboard_code, onboard_payload, err = self.run_cli_json(
            [
                "onboard",
                "config",
                "--schema-fragment",
                str(REAL_SKILLS_FRAGMENT),
                "--shared-config-missing",
            ]
        )
        self.assertEqual(onboard_code, 0, err)
        self.assertEqual(onboard_payload["onboarding_status"], "missing_shared_config")
        self.assertEqual(onboard_payload["handoff_behavior"]["plain_handoff"], "required")
        self.assertEqual(onboard_payload["handoff_behavior"]["mutation_capable_behavior"], "blocked")

        # Plain handoff alone evaluates cleanly for advisory dry-run
        real_skills_frag = agent_equipment_config.load_schema_fragment(REAL_SKILLS_FRAGMENT)
        consumer_handoff = agent_equipment_config.evaluate_consumer_config(
            [],
            [real_skills_frag],
            equipment="real_skills_unleashed",
            requested_behavior="advisory",
            plain_handoff_paths=[REAL_SKILLS_PLAIN_HANDOFF],
        )
        self.assertEqual(consumer_handoff["effective_config"]["safety_status"], "usable")
        self.assertEqual(consumer_handoff["consumer_action_decision"]["state"], "advisory")
        self.assertEqual(
            consumer_handoff["effective_config"]["effective"]["real_skills_unleashed"]["preferred_tracker"]["layer"],
            "session overrides",
        )

    def test_config_apply_refuses_mismatched_version_and_symlink_fragment_and_supports_cli_stdin(self):
        with tempfile.TemporaryDirectory() as tmpdir, contextlib.chdir(tmpdir):
            root = Path(tmpdir)
            frag_v1 = self.write_json(root, "ext_v1.json", self.minimal_descriptor(namespace="ext_ns", version=1))
            frag_v2 = self.write_json(root, "ext_v2.json", self.minimal_descriptor(namespace="ext_ns", version=2))
            symlink_frag = root / "symlink.json"
            os.symlink(frag_v1, symlink_frag)
            dest = root / "ext-local.toml"

            # Generate create-layer plan with v1 fragment via CLI
            create_code, create_plan, err = self.run_cli_json(
                [
                    "create-layer",
                    "--destination",
                    str(dest),
                    "--layer-name",
                    "user/operator local overrides",
                    "--source-category",
                    "local-only operator config",
                    "--schema-fragment",
                    str(frag_v1),
                    "--set",
                    "ext_ns.mode=dry-run",
                    "--plan-authority",
                    "operator",
                ]
            )
            self.assertEqual(create_code, 0, err)
            self.assertEqual(create_plan["refusal_codes"], [])

            # Version mismatch at apply time fails closed (v2 != v1 in create_payload)
            mismatch_mcp = agent_equipment_config.call_mcp_tool(
                "config.apply",
                {
                    "plan": create_plan,
                    "apply_authority": "operator",
                    "fragment_paths": [str(frag_v2)],
                },
            )
            self.assertFalse(mismatch_mcp.get("isError", False))
            self.assertFalse(mismatch_mcp["structuredContent"]["result"]["applied"])
            self.assertIn("validation_failed", mismatch_mcp["structuredContent"]["result"]["refusal_codes"])
            self.assertFalse(dest.exists())

            # Symlink fragment path fails closed with tool error and writes nothing
            symlink_mcp = agent_equipment_config.call_mcp_tool(
                "config.apply",
                {
                    "plan": create_plan,
                    "apply_authority": "operator",
                    "fragment_paths": [str(symlink_frag)],
                },
            )
            self.assertTrue(symlink_mcp["isError"])
            self.assertIn(agent_equipment_config.MCP_FRAGMENT_LOAD_ERROR, symlink_mcp["content"][0]["text"])
            self.assertNotIn("symlink", symlink_mcp["content"][0]["text"])
            self.assertFalse(dest.exists())

            # Stdin apply with matching v1 fragment succeeds
            apply_code, apply_payload, err = self.run_cli_json(
                [
                    "config",
                    "apply",
                    "--plan",
                    "-",
                    "--schema-fragment",
                    str(frag_v1),
                    "--apply-authority",
                    "operator",
                ],
                stdin_text=json.dumps(create_plan),
            )
            self.assertEqual(apply_code, 0, err)
            self.assertTrue(apply_payload["applied"])
            self.assertTrue(dest.exists())
            self.assertEqual(agent_equipment_config.load_toml(dest)["ext_ns"]["mode"], "dry-run")

    def test_composes_builtin_external_declarative_and_python_callable_fragments_together(self):
        called: list[str] = []

        def custom_validator(values: dict[str, object], requested_behavior: str) -> list[agent_equipment_config.Diagnostic]:
            called.append(f"{requested_behavior}:{values.get('flag')}")
            return []

        python_fragment = agent_equipment_config.SchemaFragment(
            namespace="py_consumer",
            version=1,
            fields={"flag": agent_equipment_config.FieldSpec(type="boolean", default=True)},
            semantic_validators=(custom_validator,),
        )
        rolecasting_frag = agent_equipment_config.load_schema_fragment(ROLECASTING_FRAGMENT)
        real_skills_frag = agent_equipment_config.load_schema_fragment(REAL_SKILLS_FRAGMENT)
        builtin_frag = agent_equipment_config.issue_tracker_ops_fragment()

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            combined_layer = self.write_file(
                root,
                "combined.toml",
                """
                [agent_equipment_config.layer]
                name = "repository policy"
                category = "committed durable config"
                trusted = true

                [issue_tracker_ops]
                mode = "dry-run"
                external_disclosure = "blocked"

                [rolecasting]
                writer_routing = "single-writer"
                default_model_tier = "reasoning"
                reasoning_effort = "medium"

                [real_skills_unleashed]
                tracker_preflight = "required"
                workflow_mode = "interactive"

                [py_consumer]
                flag = true
                """,
            )
            effective = agent_equipment_config.effective_config(
                [combined_layer],
                [builtin_frag, rolecasting_frag, real_skills_frag, python_fragment],
                requested_behavior="advisory",
            )
            self.assertEqual(effective["safety_status"], "usable")
            self.assertEqual(called, ["advisory:True"])
            self.assertEqual(
                sorted(effective["effective"].keys()),
                ["issue_tracker_ops", "py_consumer", "real_skills_unleashed", "rolecasting"],
            )

            # Also verify CLI combining --issue-tracker-ops + two --schema-fragment paths (JSON + TOML)
            code, cli_payload, err = self.run_cli_json(
                [
                    "config",
                    "resolve",
                    "--layer",
                    str(combined_layer),
                    "--issue-tracker-ops",
                    "--schema-fragment",
                    str(ROLECASTING_FRAGMENT),
                    "--schema-fragment",
                    str(REAL_SKILLS_FRAGMENT),
                    "--requested-behavior",
                    "advisory",
                ]
            )
            self.assertEqual(code, 0, err)
            self.assertEqual(cli_payload["safety_status"], "usable")
            self.assertEqual(
                sorted(cli_payload["effective"].keys()),
                ["issue_tracker_ops", "real_skills_unleashed", "rolecasting"],
            )

    def test_rejects_deeply_nested_json_and_toml_without_recursion_error(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            deep_toml_array = root / "deep_array.toml"
            deep_toml_array.write_text(f"x = {'[' * 1500}1{']' * 1500}\n", encoding="utf-8")
            deep_toml_table = root / "deep_table.toml"
            deep_toml_table.write_text(f"x = {'{a=' * 1500}1{'}' * 1500}\n", encoding="utf-8")
            deep_json_array = root / "deep_array.json"
            deep_json_array.write_text(f"{'[' * 100_000}1{']' * 100_000}", encoding="utf-8")
            self.assertLessEqual(
                deep_json_array.stat().st_size,
                agent_equipment_config.MAX_SCHEMA_FRAGMENT_BYTES,
            )

            for label, bad_path in (
                ("toml_array", deep_toml_array),
                ("toml_inline_table", deep_toml_table),
                ("json_array", deep_json_array),
            ):
                with self.subTest(case=label):
                    with self.assertRaisesRegex(agent_equipment_config.ConfigError, "maximum nesting depth"):
                        agent_equipment_config.load_schema_fragment(bad_path)

                    code, _payload, err = self.run_cli_json(
                        ["config", "resolve", "--schema-fragment", str(bad_path)]
                    )
                    self.assertEqual(code, 2)
                    self.assertIn("maximum nesting depth", err)

                    mcp_res = agent_equipment_config.call_mcp_tool(
                        "config.resolve",
                        {"fragment_paths": [str(bad_path)]},
                    )
                    self.assertTrue(mcp_res["isError"])
                    self.assertIn(agent_equipment_config.MCP_FRAGMENT_LOAD_ERROR, mcp_res["content"][0]["text"])
                    self.assertNotIn("maximum nesting depth", mcp_res["content"][0]["text"])

            # Braces/brackets inside TOML comments and literal/multiline strings must not false-positive
            brackets = "[" * 80
            braces = "{" * 80
            valid_toml_with_brackets = self.write_file(
                root,
                "valid_brackets.toml",
                f"""
                # comment with {brackets} and {braces}
                schema_version = "agentworks.config.schema-fragment.v1"
                namespace = "bracket_safe"
                version = 1
                description = \"\"\"multiline with {brackets} and {braces}\"\"\"

                [fields.note]
                type = "string"
                description = 'literal with {braces} and {brackets}'
                default = '''literal multi with {brackets}'''
                """,
            )
            loaded = agent_equipment_config.load_schema_fragment(valid_toml_with_brackets)
            self.assertEqual(loaded.namespace, "bracket_safe")

    def test_secret_reference_isolation_in_plain_values_declarative_rules_and_defaults(self):
        real_skills = agent_equipment_config.load_schema_fragment(REAL_SKILLS_FRAGMENT)
        seen_in_effective: list[object] = []
        seen_in_layer_diag: list[object] = []

        def spy_effective(values: dict[str, object], requested_behavior: str) -> list[agent_equipment_config.Diagnostic]:
            _ = requested_behavior
            seen_in_effective.append(values.get("tracker_handle"))
            return []

        def spy_layer(values: dict[str, object], requested_behavior: str) -> list[agent_equipment_config.Diagnostic]:
            _ = requested_behavior
            seen_in_layer_diag.append(values.get("tracker_handle"))
            return []

        watched_eff = agent_equipment_config.SchemaFragment(
            namespace=real_skills.namespace,
            version=real_skills.version,
            fields=real_skills.fields,
            semantic_validators=(spy_effective,),
            migrations=real_skills.migrations,
            semantic_rules=real_skills.semantic_rules,
        )
        watched_layer = agent_equipment_config.SchemaFragment(
            namespace=real_skills.namespace,
            version=real_skills.version,
            fields=real_skills.fields,
            semantic_validators=(spy_layer,),
            migrations=real_skills.migrations,
            semantic_rules=real_skills.semantic_rules,
        )

        # (a) Raw string and raw dict in tracker_handle with autonomous mode must emit BOTH
        # secret boundary violation AND semantic conflict in both effective_config and
        # layer_validation_diagnostics, and pass None to Python semantic_validators.
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            raw_string_layer = self.write_file(
                root,
                "raw_str.toml",
                """
                [agent_equipment_config.layer]
                name = "repository policy"
                category = "committed durable config"
                trusted = true

                [real_skills_unleashed]
                tracker_preflight = "required"
                workflow_mode = "autonomous"
                tracker_handle = "raw-unwrapped-secret"
                """,
            )
            raw_dict_layer = self.write_file(
                root,
                "raw_dict.toml",
                """
                [agent_equipment_config.layer]
                name = "repository policy"
                category = "committed durable config"
                trusted = true

                [real_skills_unleashed]
                tracker_preflight = "required"
                workflow_mode = "autonomous"
                tracker_handle = { raw = "unwrapped-secret" }
                """,
            )

            for label, path in (("raw_string", raw_string_layer), ("raw_dict", raw_dict_layer)):
                with self.subTest(case=label):
                    seen_in_effective.clear()
                    seen_in_layer_diag.clear()
                    eff = agent_equipment_config.effective_config([path], [watched_eff], requested_behavior="mutation")
                    eff_kinds = {item["kind"] for item in eff["diagnostics"]}
                    self.assertIn("secret boundary violation", eff_kinds)
                    self.assertIn("semantic conflict", eff_kinds)
                    self.assertEqual(seen_in_effective, [None])

                    loaded_layer = agent_equipment_config.load_layers([path])[0]
                    layer_diags = agent_equipment_config.layer_validation_diagnostics(
                        loaded_layer,
                        [watched_layer],
                        requested_behavior="mutation",
                    )
                    layer_kinds = {item.kind for item in layer_diags}
                    self.assertIn("secret boundary violation", layer_kinds)
                    self.assertIn("semantic conflict", layer_kinds)
                    self.assertEqual(seen_in_layer_diag, [None])

        # (b) secret_reference=True field with a valid default ref: plain_values is None
        # and declarative require_fields sees is_present == True in both paths.
        default_seen_eff: list[object] = []
        default_seen_layer: list[object] = []
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            default_ref_desc = self.write_json(
                root,
                "default_ref.json",
                {
                    "schema_version": agent_equipment_config.SCHEMA_FRAGMENT_SCHEMA_VERSION,
                    "namespace": "default_ref_ns",
                    "version": 1,
                    "fields": {
                        "mode": {"type": "string", "required": True, "enum": ["execute"]},
                        "provider_handle": {
                            "type": "object",
                            "secret_reference": True,
                            "default": {"kind": "env", "name": "DEFAULT_PROVIDER_HANDLE", "scope": "host"},
                        },
                    },
                    "semantic_rules": [
                        {
                            "id": "need-handle",
                            "kind": "require_when",
                            "when": {"mode": "execute"},
                            "require_fields": ["provider_handle"],
                            "message": "provider_handle required",
                        }
                    ],
                },
            )
            loaded_frag = agent_equipment_config.load_schema_fragment(default_ref_desc)
            frag_eff = agent_equipment_config.SchemaFragment(
                namespace=loaded_frag.namespace,
                version=loaded_frag.version,
                fields=loaded_frag.fields,
                semantic_validators=(lambda vals, _b: (default_seen_eff.append(vals.get("provider_handle")) or []),),
                semantic_rules=loaded_frag.semantic_rules,
            )
            frag_layer = agent_equipment_config.SchemaFragment(
                namespace=loaded_frag.namespace,
                version=loaded_frag.version,
                fields=loaded_frag.fields,
                semantic_validators=(lambda vals, _b: (default_seen_layer.append(vals.get("provider_handle")) or []),),
                semantic_rules=loaded_frag.semantic_rules,
            )
            omitted_handle_layer = self.write_file(
                root,
                "omitted.toml",
                """
                [agent_equipment_config.layer]
                name = "repository policy"
                category = "committed durable config"
                trusted = true

                [default_ref_ns]
                mode = "execute"
                """,
            )
            eff = agent_equipment_config.effective_config(
                [omitted_handle_layer],
                [frag_eff],
                requested_behavior="mutation",
            )
            self.assertEqual(eff["safety_status"], "usable")
            self.assertEqual(default_seen_eff, [None])
            self.assertEqual(
                eff["effective"]["default_ref_ns"]["provider_handle"]["secret_reference"]["kind"],
                "env",
            )

            loaded_layer = agent_equipment_config.load_layers([omitted_handle_layer])[0]
            layer_diags = agent_equipment_config.layer_validation_diagnostics(
                loaded_layer,
                [frag_layer],
                requested_behavior="mutation",
            )
            self.assertEqual(layer_diags, [])
            self.assertEqual(default_seen_layer, [None])

    def test_rejects_sensitive_object_fields_without_secret_reference_flag_across_descriptor_surfaces(self):
        extra_key_payload = {"kind": "env", "name": "HANDLE", "extra": "leaked"}
        valid_ref_payload = {"kind": "env", "name": "HANDLE"}
        cases: list[tuple[str, dict[str, object], str]] = []
        for field_name in ("api_token", "secret_bundle"):
            cases.extend(
                [
                    (
                        f"{field_name} default extra-key payload",
                        self.minimal_descriptor(
                            fields={field_name: {"type": "object", "default": extra_key_payload}}
                        ),
                        "must not embed direct secret values",
                    ),
                    (
                        f"{field_name} enum forbidden on sensitive object",
                        self.minimal_descriptor(
                            fields={field_name: {"type": "object", "enum": [valid_ref_payload]}}
                        ),
                        "enum is not allowed on secret_reference fields",
                    ),
                    (
                        f"{field_name} when value predicate forbidden",
                        self.minimal_descriptor(
                            fields={
                                "mode": {"type": "string"},
                                field_name: {"type": "object"},
                            },
                            semantic_rules=[
                                {
                                    "kind": "forbid_when",
                                    "when": {field_name: {"equals": extra_key_payload}},
                                    "message": "no secret value predicate",
                                }
                            ],
                        ),
                        "only support 'present' predicates",
                    ),
                    (
                        f"{field_name} require_values value predicate forbidden",
                        self.minimal_descriptor(
                            fields={
                                "mode": {"type": "string"},
                                field_name: {"type": "object"},
                            },
                            semantic_rules=[
                                {
                                    "kind": "require_when",
                                    "when": {"mode": "execute"},
                                    "require_values": {field_name: {"equals": extra_key_payload}},
                                    "message": "no secret require_values predicate",
                                }
                            ],
                        ),
                        "only support 'present' predicates",
                    ),
                    (
                        f"{field_name} allowed_combinations forbidden",
                        self.minimal_descriptor(
                            fields={
                                "mode": {"type": "string"},
                                field_name: {"type": "object"},
                            },
                            semantic_rules=[
                                {
                                    "kind": "allowed_combinations",
                                    "fields": ["mode", field_name],
                                    "combinations": [{"mode": "execute", field_name: extra_key_payload}],
                                    "message": "no secret combo",
                                }
                            ],
                        ),
                        "cannot reference secret_reference field",
                    ),
                ]
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            for idx, (label, descriptor, expected_regex) in enumerate(cases):
                with self.subTest(case=label):
                    path = self.write_json(root, f"sens_{idx}.json", descriptor)
                    with self.assertRaisesRegex(agent_equipment_config.ConfigError, expected_regex):
                        agent_equipment_config.load_schema_fragment(path)

    def test_fragment_version_downgrade_fails_closed_across_resolve_validate_and_apply(self):
        with tempfile.TemporaryDirectory() as tmpdir, contextlib.chdir(tmpdir):
            root = Path(tmpdir)
            frag_v1 = self.write_json(root, "rolecasting_v1.json", self.minimal_descriptor(namespace="ext_ver", version=1))
            frag_v2 = self.write_json(root, "rolecasting_v2.json", self.minimal_descriptor(namespace="ext_ver", version=2))
            layer = self.write_file(
                root,
                "v2-layer.toml",
                """
                [agent_equipment_config.layer]
                name = "repository policy"
                category = "committed durable config"
                trusted = true

                [agent_equipment_config.fragment_versions]
                ext_ver = 2

                [ext_ver]
                mode = "dry-run"
                """,
            )
            original_text = layer.read_text(encoding="utf-8")

            # 1. effective_config reports conflicted with schema conflict
            loaded_v1 = agent_equipment_config.load_schema_fragment(frag_v1)
            eff = agent_equipment_config.effective_config([layer], [loaded_v1], requested_behavior="advisory")
            self.assertEqual(eff["safety_status"], "conflicted")
            self.assertIn(
                "source version 2 is newer than schema version 1",
                [item["detail"] for item in eff["diagnostics"]],
            )

            # 2. config validate fails with exit code 1 and conflicted status
            val_code, val_payload, _val_err = self.run_cli_json(
                [
                    "config",
                    "validate",
                    "--layer",
                    str(layer),
                    "--schema-fragment",
                    str(frag_v1),
                ]
            )
            self.assertEqual(val_code, 1)
            self.assertFalse(val_payload["passed"])
            self.assertEqual(val_payload["safety_status"], "conflicted")

            # 3. config patch (created with v2) -> config apply / config.apply with downgraded v1 fails closed
            patch_code, patch_plan, err = self.run_cli_json(
                [
                    "config",
                    "patch",
                    "--layer",
                    str(layer),
                    "--source-target",
                    str(layer),
                    "--schema-fragment",
                    str(frag_v2),
                    "--set",
                    "ext_ver.mode=execute",
                    "--plan-authority",
                    "operator",
                ]
            )
            self.assertEqual(patch_code, 0, err)
            self.assertEqual(patch_plan["refusal_codes"], [])
            plan_file = self.write_json(root, "v2-patch-plan.json", patch_plan)

            cli_apply_code, cli_apply_payload, _cli_err = self.run_cli_json(
                [
                    "config",
                    "apply",
                    "--plan",
                    str(plan_file),
                    "--schema-fragment",
                    str(frag_v1),
                    "--apply-authority",
                    "operator",
                ]
            )
            self.assertEqual(cli_apply_code, 1)
            self.assertFalse(cli_apply_payload["applied"])
            self.assertIn("safety_status_blocking", cli_apply_payload["refusal_codes"])
            self.assertEqual(layer.read_text(encoding="utf-8"), original_text)

            mcp_apply = agent_equipment_config.call_mcp_tool(
                "config.apply",
                {
                    "plan": patch_plan,
                    "apply_authority": "operator",
                    "fragment_paths": [str(frag_v1)],
                },
            )
            self.assertFalse(mcp_apply.get("isError", False))
            self.assertFalse(mcp_apply["structuredContent"]["result"]["applied"])
            self.assertIn("safety_status_blocking", mcp_apply["structuredContent"]["result"]["refusal_codes"])
            self.assertEqual(layer.read_text(encoding="utf-8"), original_text)

    def test_rejects_nul_byte_in_schema_fragment_path(self):
        bad_path = Path("bad\x00path.json")
        with self.assertRaisesRegex(agent_equipment_config.ConfigError, "NUL"):
            agent_equipment_config.load_schema_fragment(bad_path)

        code, _payload, err = self.run_cli_json(
            ["config", "resolve", "--schema-fragment", "bad\x00path.json"]
        )
        self.assertEqual(code, 2)
        self.assertIn("NUL", err)

        mcp_res = agent_equipment_config.call_mcp_tool(
            "config.resolve",
            {"fragment_paths": ["bad\x00path.json"]},
        )
        self.assertTrue(mcp_res["isError"])
        self.assertIn(agent_equipment_config.MCP_FRAGMENT_LOAD_ERROR, mcp_res["content"][0]["text"])
        self.assertNotIn("NUL", mcp_res["content"][0]["text"])

    def test_config_patch_and_apply_succeed_when_layer_carries_deprecated_field(self):
        with tempfile.TemporaryDirectory() as tmpdir, contextlib.chdir(tmpdir):
            root = Path(tmpdir)
            layer = self.write_file(
                root,
                "deprecated-rolecasting.toml",
                """
                [agent_equipment_config.layer]
                name = "repository policy"
                category = "committed durable config"
                trusted = true

                [agent_equipment_config.fragment_versions]
                rolecasting = 2

                [rolecasting]
                writer_routing = "single-writer"
                default_model_tier = "reasoning"
                reasoning_effort = "medium"
                legacy_writer_mode = "single-writer"
                """,
            )

            patch_code, patch_plan, err = self.run_cli_json(
                [
                    "config",
                    "patch",
                    "--layer",
                    str(layer),
                    "--source-target",
                    str(layer),
                    "--schema-fragment",
                    str(ROLECASTING_FRAGMENT),
                    "--set",
                    "rolecasting.reasoning_effort=high",
                    "--plan-authority",
                    "operator",
                ]
            )
            self.assertEqual(patch_code, 0, err)
            self.assertEqual(patch_plan["refusal_codes"], [])
            self.assertTrue(patch_plan["validation_result"]["passed"])
            self.assertIn("deprecated field", patch_plan["validation_result"]["planned_source_diagnostic_kinds"])

            apply_code, apply_payload, apply_err = self.run_cli_json(
                [
                    "config",
                    "apply",
                    "--plan",
                    "-",
                    "--schema-fragment",
                    str(ROLECASTING_FRAGMENT),
                    "--apply-authority",
                    "operator",
                ],
                stdin_text=json.dumps(patch_plan),
            )
            self.assertEqual(apply_code, 0, apply_err)
            self.assertTrue(apply_payload["applied"])
            updated = agent_equipment_config.load_toml(layer)
            self.assertEqual(updated["rolecasting"]["reasoning_effort"], "high")
            self.assertEqual(updated["rolecasting"]["legacy_writer_mode"], "single-writer")

    def test_mcp_validate_schema_value_rejects_unsupported_any_of_branch(self):
        schema = {
            "type": "object",
            "properties": {"a": {"type": "string"}},
            "anyOf": [{"required": ["a"], "type": "object"}],
        }
        with self.assertRaisesRegex(agent_equipment_config.ConfigError, "unsupported anyOf branch schema"):
            agent_equipment_config.mcp_validate_schema_value(
                schema,
                {"a": "ok"},
                "arguments",
                tool_name="custom.tool",
            )

    def test_large_json_integer_default_for_number_field_and_over_limit_digits(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            huge_int = int("9" * 400)
            number_frag = self.write_json(
                root,
                "large_num.json",
                self.minimal_descriptor(
                    namespace="big_num_ns",
                    fields={"limit": {"type": "number", "default": huge_int}},
                ),
            )
            loaded = agent_equipment_config.load_schema_fragment(number_frag)
            self.assertEqual(loaded.fields["limit"].default, huge_int)

            # 5,000-digit integer trips CPython int_max_str_digits cleanly as ConfigError / exit 2 / isError=True
            over_limit_json = self.write_file(
                root,
                "over_limit_int.json",
                '{"schema_version":"agentworks.config.schema-fragment.v1","namespace":"huge_int_ns","version":1,"fields":{"limit":{"type":"number","default":'
                + ("9" * 5000)
                + "}}}",
            )
            self.assertLessEqual(
                over_limit_json.stat().st_size,
                agent_equipment_config.MAX_SCHEMA_FRAGMENT_BYTES,
            )
            with self.assertRaisesRegex(agent_equipment_config.ConfigError, "invalid JSON schema fragment"):
                agent_equipment_config.load_schema_fragment(over_limit_json)

            code, _payload, err = self.run_cli_json(
                ["config", "resolve", "--schema-fragment", str(over_limit_json)]
            )
            self.assertEqual(code, 2)
            self.assertIn("invalid JSON schema fragment", err)

            mcp_res = agent_equipment_config.call_mcp_tool(
                "config.resolve",
                {"fragment_paths": [str(over_limit_json)]},
            )
            self.assertTrue(mcp_res["isError"])
            self.assertIn(agent_equipment_config.MCP_FRAGMENT_LOAD_ERROR, mcp_res["content"][0]["text"])

    def test_rejects_oversized_decimal_and_hex_toml_integers(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            huge_decimal_toml = self.write_file(
                root,
                "huge_decimal.toml",
                f"""
                schema_version = "agentworks.config.schema-fragment.v1"
                namespace = "huge_toml_dec"
                version = 1

                [fields.limit]
                type = "integer"
                default = {'9' * 5000}
                """,
            )
            huge_hex_default_toml = self.write_file(
                root,
                "huge_hex_default.toml",
                f"""
                schema_version = "agentworks.config.schema-fragment.v1"
                namespace = "huge_toml_hex_default"
                version = 1

                [fields.limit]
                type = "integer"
                default = 0x{'f' * 4000}
                """,
            )
            huge_hex_version_toml = self.write_file(
                root,
                "huge_hex_version.toml",
                f"""
                schema_version = "agentworks.config.schema-fragment.v1"
                namespace = "huge_toml_hex_version"
                version = 0x{'f' * 4000}

                [fields.mode]
                type = "string"
                """,
            )
            cases = [
                ("toml_decimal_5000", huge_decimal_toml, "invalid TOML schema fragment"),
                ("toml_hex_default_4000", huge_hex_default_toml, "integer exceeds maximum digit limit"),
                ("toml_hex_version_4000", huge_hex_version_toml, "integer exceeds maximum digit limit"),
            ]
            for label, path, expected_msg in cases:
                with self.subTest(case=label):
                    with self.assertRaisesRegex(agent_equipment_config.ConfigError, expected_msg):
                        agent_equipment_config.load_schema_fragment(path)

                    code, _payload, err = self.run_cli_json(
                        ["config", "resolve", "--schema-fragment", str(path)]
                    )
                    self.assertEqual(code, 2)
                    self.assertIn(expected_msg, err)

                    mcp_res = agent_equipment_config.call_mcp_tool(
                        "config.resolve",
                        {"fragment_paths": [str(path)]},
                    )
                    self.assertTrue(mcp_res["isError"])
                    self.assertIn(agent_equipment_config.MCP_FRAGMENT_LOAD_ERROR, mcp_res["content"][0]["text"])

    def test_rejects_migration_rename_chains(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            chained = self.write_json(
                root,
                "chained.json",
                self.minimal_descriptor(
                    namespace="chain_ns",
                    version=2,
                    fields={
                        "b": {"type": "string"},
                        "c": {"type": "string"},
                    },
                    migrations=[
                        {
                            "from_version": 1,
                            "field_renames": {"a": "b", "b": "c"},
                            "note": "invalid chained rename",
                        }
                    ],
                ),
            )
            with self.assertRaisesRegex(agent_equipment_config.ConfigError, "cannot chain renames"):
                agent_equipment_config.load_schema_fragment(chained)

    def test_rejects_object_and_array_migration_field_renames(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            object_rename = self.write_json(
                root,
                "object_rename.json",
                self.minimal_descriptor(
                    namespace="obj_mig_ns",
                    version=2,
                    fields={
                        "mode": {"type": "string", "required": True},
                        "new_handle": {"type": "object", "secret_reference": True},
                    },
                    migrations=[
                        {
                            "from_version": 1,
                            "field_renames": {"old_handle": "new_handle"},
                            "note": "unsupported object table rename",
                        }
                    ],
                ),
            )
            array_rename = self.write_json(
                root,
                "array_rename.json",
                self.minimal_descriptor(
                    namespace="arr_mig_ns",
                    version=2,
                    fields={
                        "mode": {"type": "string", "required": True},
                        "new_items": {"type": "array"},
                    },
                    migrations=[
                        {
                            "from_version": 1,
                            "field_renames": {"old_items": "new_items"},
                            "note": "unsupported array rename",
                        }
                    ],
                ),
            )
            for label, path in (("object", object_rename), ("array", array_rename)):
                with self.subTest(case=label):
                    with self.assertRaisesRegex(
                        agent_equipment_config.ConfigError,
                        "declarative migrations only support scalar field renames",
                    ):
                        agent_equipment_config.load_schema_fragment(path)

                    code, _payload, err = self.run_cli_json(
                        ["migrate", "config", "preview", "--schema-fragment", str(path)]
                    )
                    self.assertEqual(code, 2)
                    self.assertIn("only support scalar field renames", err)

                    mcp_res = agent_equipment_config.call_mcp_tool(
                        "migrate.config_preview",
                        {"layer_paths": [], "fragment_paths": [str(path)]},
                    )
                    self.assertTrue(mcp_res["isError"])
                    self.assertIn(agent_equipment_config.MCP_FRAGMENT_LOAD_ERROR, mcp_res["content"][0]["text"])

    def test_config_apply_requires_all_reviewed_effective_namespaces(self):
        with tempfile.TemporaryDirectory() as tmpdir, contextlib.chdir(tmpdir):
            root = Path(tmpdir)
            combined_layer = self.write_file(
                root,
                "combined-policy.toml",
                """
                [agent_equipment_config.layer]
                name = "repository policy"
                category = "committed durable config"
                trusted = true

                [agent_equipment_config.fragment_versions]
                rolecasting = 2
                real_skills_unleashed = 2

                [rolecasting]
                writer_routing = "single-writer"
                default_model_tier = "reasoning"
                reasoning_effort = "medium"

                [real_skills_unleashed]
                tracker_preflight = "required"
                workflow_mode = "interactive"
                """,
            )
            original_text = combined_layer.read_text(encoding="utf-8")

            # Plan reviewed with BOTH rolecasting and real_skills_unleashed, patching only rolecasting
            patch_code, patch_plan, err = self.run_cli_json(
                [
                    "config",
                    "patch",
                    "--layer",
                    str(combined_layer),
                    "--source-target",
                    str(combined_layer),
                    "--schema-fragment",
                    str(ROLECASTING_FRAGMENT),
                    "--schema-fragment",
                    str(REAL_SKILLS_FRAGMENT),
                    "--set",
                    "rolecasting.reasoning_effort=high",
                    "--plan-authority",
                    "operator",
                ]
            )
            self.assertEqual(patch_code, 0, err)
            self.assertEqual(patch_plan["refusal_codes"], [])

            # Applying with ONLY rolecasting must fail closed because real_skills_unleashed was part of reviewed effective config
            cli_fail_code, cli_fail_payload, _cli_err = self.run_cli_json(
                [
                    "config",
                    "apply",
                    "--plan",
                    "-",
                    "--schema-fragment",
                    str(ROLECASTING_FRAGMENT),
                    "--apply-authority",
                    "operator",
                ],
                stdin_text=json.dumps(patch_plan),
            )
            self.assertEqual(cli_fail_code, 1)
            self.assertFalse(cli_fail_payload["applied"])
            self.assertIn("validation_failed", cli_fail_payload["refusal_codes"])
            self.assertEqual(combined_layer.read_text(encoding="utf-8"), original_text)

            mcp_fail = agent_equipment_config.call_mcp_tool(
                "config.apply",
                {
                    "plan": patch_plan,
                    "apply_authority": "operator",
                    "fragment_paths": [str(ROLECASTING_FRAGMENT)],
                },
            )
            self.assertFalse(mcp_fail.get("isError", False))
            self.assertFalse(mcp_fail["structuredContent"]["result"]["applied"])
            self.assertIn("validation_failed", mcp_fail["structuredContent"]["result"]["refusal_codes"])
            self.assertEqual(combined_layer.read_text(encoding="utf-8"), original_text)

            # Applying with BOTH fragments succeeds
            mcp_ok = agent_equipment_config.call_mcp_tool(
                "config.apply",
                {
                    "plan": patch_plan,
                    "apply_authority": "operator",
                    "fragment_paths": [str(ROLECASTING_FRAGMENT), str(REAL_SKILLS_FRAGMENT)],
                },
            )
            self.assertFalse(mcp_ok.get("isError", False))
            self.assertTrue(mcp_ok["structuredContent"]["result"]["applied"])
            self.assertEqual(
                agent_equipment_config.load_toml(combined_layer)["rolecasting"]["reasoning_effort"],
                "high",
            )

    def test_mcp_fragment_paths_errors_do_not_leak_arbitrary_file_keys_or_os_errors(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            docker_like = self.write_json(root, "docker-config.json", {"auths": {}, "credsStore": "pass"})
            missing_file = root / "does-not-exist.json"

            non_fragment_res = agent_equipment_config.call_mcp_tool(
                "config.resolve",
                {"fragment_paths": [str(docker_like)]},
            )
            self.assertTrue(non_fragment_res["isError"])
            rendered_non_fragment = json.dumps(non_fragment_res)
            self.assertIn(agent_equipment_config.MCP_FRAGMENT_LOAD_ERROR, rendered_non_fragment)
            self.assertNotIn("auths", rendered_non_fragment)
            self.assertNotIn("credsStore", rendered_non_fragment)

            missing_res = agent_equipment_config.call_mcp_tool(
                "config.resolve",
                {"fragment_paths": [str(missing_file)]},
            )
            self.assertTrue(missing_res["isError"])
            rendered_missing = json.dumps(missing_res)
            self.assertIn(agent_equipment_config.MCP_FRAGMENT_LOAD_ERROR, rendered_missing)
            self.assertNotIn("No such file", rendered_missing)
            self.assertNotIn("does-not-exist.json", rendered_missing)


if __name__ == "__main__":
    unittest.main()
