import io
import json
import select
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).parents[1]
SERVER = ROOT / "tools" / "agent_equipment_config_mcp_server.py"
sys.path.insert(0, str(ROOT))

from tools import agent_equipment_config, agent_equipment_config_mcp_server


class AgentEquipmentConfigMcpServerTests(unittest.TestCase):
    def run_server_raw(
        self,
        payload: str,
        *,
        cwd: Path = ROOT,
        extra_args: list[str] | None = None,
    ) -> tuple[list[dict[str, object]], str, int]:
        process = subprocess.Popen(
            [sys.executable, str(SERVER), *(extra_args or [])],
            cwd=cwd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        stdout, stderr = process.communicate(payload, timeout=10)
        responses = [json.loads(line) for line in stdout.splitlines() if line]
        return responses, stderr, process.returncode

    def run_server(
        self,
        messages: list[dict[str, object]],
        *,
        cwd: Path = ROOT,
        extra_args: list[str] | None = None,
    ) -> tuple[list[dict[str, object]], str, int]:
        payload = "".join(json.dumps(message, separators=(",", ":")) + "\n" for message in messages)
        return self.run_server_raw(payload, cwd=cwd, extra_args=extra_args)

    def test_server_initializes_and_lists_config_tools(self):
        responses, stderr, returncode = self.run_server(
            [
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-11-25",
                        "capabilities": {},
                        "clientInfo": {"name": "agentworks-test", "version": "0"},
                    },
                },
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            ]
        )

        self.assertEqual(returncode, 0, stderr)
        self.assertEqual(len(responses), 2, stderr)
        initialize = responses[0]
        self.assertEqual(initialize["id"], 1)
        self.assertEqual(initialize["result"]["protocolVersion"], "2025-11-25")
        self.assertEqual(initialize["result"]["capabilities"], {"tools": {"listChanged": False}})
        self.assertEqual(initialize["result"]["serverInfo"]["name"], "agent-equipment-config")

        tools = responses[1]
        self.assertEqual(tools["id"], 2)
        self.assertEqual(
            sorted(tool["name"] for tool in tools["result"]["tools"]),
            [
                "config.apply",
                "config.capabilities",
                "config.create_layer",
                "config.diff",
                "config.patch",
                "config.propose",
                "config.resolve",
                "config.validate",
                "migrate.config_apply",
                "migrate.config_preview",
                "onboard.config",
            ],
        )
        self.assertEqual(stderr, "")

    @unittest.skipUnless(sys.platform != "win32", "select is not supported on Windows pipes")
    def test_server_writes_responses_before_stdin_eof(self):
        process = subprocess.Popen(
            [sys.executable, str(SERVER)],
            cwd=ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            assert process.stdin is not None
            assert process.stdout is not None
            process.stdin.write(
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/list",
                        "params": {},
                    },
                    separators=(",", ":"),
                )
                + "\n"
            )
            process.stdin.flush()

            ready, _, _ = select.select([process.stdout], [], [], 1)
            self.assertTrue(ready, "server did not write a response while stdin remained open")
            response = json.loads(process.stdout.readline())
            self.assertEqual(response["id"], 1)
            self.assertIn("tools", response["result"])
        finally:
            process.terminate()
            _, stderr = process.communicate(timeout=10)
        self.assertEqual(stderr, "")

    def test_server_lists_local_write_classification(self):
        responses, stderr, returncode = self.run_server(
            [{"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}]
        )

        self.assertEqual(returncode, 0, stderr)
        tools = {tool["name"]: tool for tool in responses[0]["result"]["tools"]}
        self.assertFalse(tools["config.apply"]["annotations"]["readOnlyHint"])
        self.assertTrue(tools["config.apply"]["annotations"]["destructiveHint"])
        self.assertEqual(
            tools["config.apply"]["x-agentworks"]["approval_requirements"],
            ["explicit operator or host approval before mutation-capable call"],
        )
        self.assertEqual(
            tools["config.apply"]["x-agentworks"]["auth_source"],
            "caller intent marker apply_authority plus operator confirmation",
        )
        self.assertFalse(tools["migrate.config_apply"]["annotations"]["readOnlyHint"])
        self.assertTrue(tools["migrate.config_apply"]["annotations"]["destructiveHint"])
        self.assertEqual(
            tools["migrate.config_apply"]["x-agentworks"]["approval_requirements"],
            ["explicit operator or host approval before mutation-capable call"],
        )
        self.assertEqual(
            tools["migrate.config_apply"]["x-agentworks"]["auth_source"],
            "caller intent marker apply_authority plus operator confirmation",
        )
        self.assertEqual(stderr, "")

    def test_server_calls_read_only_config_tool(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            layer = root / "repo.toml"
            layer.write_text(
                textwrap.dedent(
                    """
                    [agent_equipment_config.layer]
                    name = "repository policy"
                    category = "committed durable config"

                    [issue_tracker_ops]
                    mode = "dry-run"
                    external_disclosure = "blocked"
                    """
                ).lstrip(),
                encoding="utf-8",
            )

            responses, stderr, returncode = self.run_server(
                [
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {
                            "name": "config.resolve",
                            "arguments": {
                                "layer_paths": [str(layer)],
                                "fragments": ["issue_tracker_ops"],
                                "requested_behavior": "advisory",
                            },
                        },
                    }
                ]
            )

        self.assertEqual(returncode, 0, stderr)
        self.assertEqual(len(responses), 1, stderr)
        response = responses[0]
        self.assertEqual(response["id"], 1)
        result = response["result"]
        self.assertNotIn("isError", result)
        self.assertEqual(result["structuredContent"]["tool"], "config.resolve")
        self.assertEqual(result["structuredContent"]["read_write_classification"], "read-only")
        self.assertEqual(result["structuredContent"]["result"]["safety_status"], "usable")
        self.assertEqual(stderr, "")

    def test_server_returns_result_level_tool_errors(self):
        responses, stderr, returncode = self.run_server(
            [
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "config.resolve", "arguments": {"fragments": [], "unexpected": True}},
                }
            ]
        )

        self.assertEqual(returncode, 0, stderr)
        response = responses[0]
        self.assertNotIn("error", response)
        result = response["result"]
        self.assertTrue(result["isError"])
        self.assertEqual(result["structuredContent"]["tool"], "config.resolve")
        self.assertEqual(result["structuredContent"]["read_write_classification"], "read-only")
        self.assertIn("unknown argument(s) for config.resolve", result["content"][0]["text"])
        self.assertEqual(stderr, "")

    def test_server_rejects_unsupported_protocol_version(self):
        responses, stderr, returncode = self.run_server(
            [
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": "1999-01-01", "capabilities": {}},
                }
            ]
        )

        self.assertEqual(returncode, 0, stderr)
        error = responses[0]["error"]
        self.assertEqual(error["code"], -32602)
        self.assertEqual(error["data"]["requestedProtocolVersion"], "1999-01-01")
        self.assertEqual(error["data"]["supportedProtocolVersions"], ["2025-11-25", "2025-06-18"])
        self.assertEqual(stderr, "")

    def test_server_reports_parse_errors_without_stderr_logs(self):
        responses, stderr, returncode = self.run_server_raw("{not json}\n")

        self.assertEqual(returncode, 0, stderr)
        self.assertEqual(responses[0]["id"], None)
        self.assertEqual(responses[0]["error"]["code"], -32700)
        self.assertEqual(stderr, "")

    def test_server_reports_invalid_request_for_missing_method(self):
        responses, stderr, returncode = self.run_server([{"jsonrpc": "2.0", "id": 1, "params": {}}])

        self.assertEqual(returncode, 0, stderr)
        self.assertEqual(responses[0]["id"], 1)
        self.assertEqual(responses[0]["error"]["code"], -32600)
        self.assertEqual(stderr, "")

    def test_server_ignores_unknown_notifications_without_id(self):
        responses, stderr, returncode = self.run_server_raw(
            '{"jsonrpc":"2.0","method":"notifications/unknown","params":{}}\n'
        )

        self.assertEqual(returncode, 0, stderr)
        self.assertEqual(responses, [])
        self.assertEqual(stderr, "")

    def test_server_ignores_known_notifications_without_id(self):
        responses, stderr, returncode = self.run_server(
            [
                {
                    "jsonrpc": "2.0",
                    "method": "initialize",
                    "params": {"protocolVersion": "2025-11-25", "capabilities": {}},
                },
                {"jsonrpc": "2.0", "method": "tools/list", "params": {}},
                {
                    "jsonrpc": "2.0",
                    "method": "tools/call",
                    "params": {"name": "config.resolve", "arguments": {}},
                },
            ]
        )

        self.assertEqual(returncode, 0, stderr)
        self.assertEqual(responses, [])
        self.assertEqual(stderr, "")

    def test_server_replies_to_request_shaped_initialized_method(self):
        responses, stderr, returncode = self.run_server(
            [{"jsonrpc": "2.0", "id": 1, "method": "notifications/initialized", "params": {}}]
        )

        self.assertEqual(returncode, 0, stderr)
        self.assertEqual(responses[0]["id"], 1)
        self.assertEqual(responses[0]["error"]["code"], -32601)
        self.assertEqual(stderr, "")

    def test_server_returns_jsonrpc_error_for_unexpected_tool_exceptions(self):
        with mock.patch.object(
            agent_equipment_config_mcp_server.agent_equipment_config,
            "call_mcp_tool",
            side_effect=RuntimeError("unexpected runtime failure"),
        ):
            response = agent_equipment_config_mcp_server.handle_request(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "config.resolve", "arguments": {}},
                }
            )

        assert response is not None
        self.assertEqual(response["id"], 1)
        self.assertNotIn("error", response)
        self.assertTrue(response["result"]["isError"])
        self.assertEqual(response["result"]["content"][0]["text"], "internal error while calling Config tool")

    def test_server_returns_jsonrpc_error_for_unexpected_tool_list_exceptions(self):
        with mock.patch.object(
            agent_equipment_config_mcp_server.agent_equipment_config,
            "mcp_tool_definitions",
            side_effect=RuntimeError("unexpected runtime failure"),
        ):
            response = agent_equipment_config_mcp_server.handle_request(
                {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
            )

        assert response is not None
        self.assertEqual(response["id"], 1)
        self.assertEqual(response["error"]["code"], -32603)
        self.assertEqual(response["error"]["message"], "internal error while listing Config tools")

    def test_server_lists_and_resolves_external_schema_fragment_over_stdio(self):
        fixture_dir = ROOT / "tests" / "fixtures" / "agent_equipment_config"
        fragment_path = fixture_dir / "rolecasting.fragment.json"
        repo_policy = fixture_dir / "rolecasting-repo-policy.toml"
        operator_local = fixture_dir / "rolecasting-operator-local.toml"

        responses, stderr, returncode = self.run_server(
            [
                {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "config.resolve",
                        "arguments": {
                            "layer_paths": [str(repo_policy), str(operator_local)],
                            "fragment_paths": [str(fragment_path)],
                            "requested_behavior": "mutation",
                        },
                    },
                },
            ]
        )

        self.assertEqual(returncode, 0, stderr)
        self.assertEqual(stderr, "")
        tools = {tool["name"]: tool for tool in responses[0]["result"]["tools"]}
        self.assertIn("fragment_paths", tools["config.resolve"]["inputSchema"]["properties"])
        self.assertIn("fragment_paths", tools["config.apply"]["inputSchema"]["properties"])

        resolve_result = responses[1]["result"]
        self.assertNotIn("isError", resolve_result)
        payload = resolve_result["structuredContent"]["result"]
        self.assertEqual(payload["safety_status"], "usable")
        self.assertEqual(payload["effective"]["rolecasting"]["writer_routing"]["value"], "single-writer")
        self.assertEqual(payload["effective"]["rolecasting"]["default_model_tier"]["value"], "deep")
        self.assertEqual(payload["effective"]["rolecasting"]["provider_api_key"]["secret_reference"]["name"], "<redacted>")

    def test_server_applies_external_schema_fragment_plan_over_stdio(self):
        fixture_dir = ROOT / "tests" / "fixtures" / "agent_equipment_config"
        fragment_path = fixture_dir / "rolecasting.fragment.json"
        with tempfile.TemporaryDirectory() as tmpdir:
            workspace = Path(tmpdir)
            destination = workspace / "operator-local.toml"
            responses, stderr, returncode = self.run_server(
                [
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {
                            "name": "config.create_layer",
                            "arguments": {
                                "destination": str(destination),
                                "layer_name": "user/operator local overrides",
                                "source_category": "local-only operator config",
                                "fragment_paths": [str(fragment_path)],
                                "changes": [
                                    {"path": "rolecasting.writer_routing", "value": "single-writer"},
                                    {"path": "rolecasting.default_model_tier", "value": "reasoning"},
                                    {"path": "rolecasting.reasoning_effort", "value": "medium"},
                                ],
                                "plan_authority": "operator",
                            },
                        },
                    }
                ],
                cwd=workspace,
            )
            self.assertEqual(returncode, 0, stderr)
            self.assertEqual(stderr, "")
            plan = responses[0]["result"]["structuredContent"]["result"]
            self.assertEqual(plan["refusal_codes"], [])

            # Server anchored to ROOT must refuse applying into workspace outside its cwd.
            outside_responses, outside_stderr, outside_code = self.run_server(
                [
                    {
                        "jsonrpc": "2.0",
                        "id": 99,
                        "method": "tools/call",
                        "params": {
                            "name": "config.apply",
                            "arguments": {
                                "plan": plan,
                                "apply_authority": "operator",
                                "fragment_paths": [str(fragment_path)],
                            },
                        },
                    }
                ],
                cwd=ROOT,
            )
            self.assertEqual(outside_code, 0, outside_stderr)
            outside_payload = outside_responses[0]["result"]["structuredContent"]["result"]
            self.assertFalse(outside_payload["applied"])
            self.assertIn("ownership_boundary_violation", outside_payload["refusal_codes"])
            self.assertFalse(destination.exists())

            apply_responses, apply_stderr, apply_code = self.run_server(
                [
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {
                            "name": "config.apply",
                            "arguments": {
                                "plan": plan,
                                "apply_authority": "operator",
                                "fragment_paths": [str(fragment_path)],
                            },
                        },
                    }
                ],
                cwd=workspace,
            )
            self.assertEqual(apply_code, 0, apply_stderr)
            self.assertEqual(apply_stderr, "")
            apply_result = apply_responses[0]["result"]
            self.assertNotIn("isError", apply_result)
            self.assertTrue(apply_result["structuredContent"]["result"]["applied"])
            self.assertTrue(destination.exists())

    def test_server_survives_oversized_hex_toml_schema_fragment(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            huge_hex_default = root / "huge_hex_default.toml"
            huge_hex_default.write_text(
                textwrap.dedent(
                    f"""
                    schema_version = "agentworks.config.schema-fragment.v1"
                    namespace = "huge_hex_stdio"
                    version = 1

                    [fields.limit]
                    type = "integer"
                    default = 0x{"f" * 4000}
                    """
                ).lstrip(),
                encoding="utf-8",
            )
            huge_hex_version = root / "huge_hex_version.toml"
            huge_hex_version.write_text(
                textwrap.dedent(
                    f"""
                    schema_version = "agentworks.config.schema-fragment.v1"
                    namespace = "huge_hex_ver_stdio"
                    version = 0x{"f" * 4000}

                    [fields.mode]
                    type = "string"
                    """
                ).lstrip(),
                encoding="utf-8",
            )

            responses, stderr, returncode = self.run_server(
                [
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {
                            "name": "config.resolve",
                            "arguments": {"fragment_paths": [str(huge_hex_default)]},
                        },
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {
                            "name": "config.resolve",
                            "arguments": {"fragment_paths": [str(huge_hex_version)]},
                        },
                    },
                    {"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}},
                ]
            )

        self.assertEqual(returncode, 0, stderr)
        self.assertEqual(stderr, "")
        self.assertEqual(len(responses), 3)
        for idx in (0, 1):
            result = responses[idx]["result"]
            self.assertTrue(result["isError"])
            self.assertIn("schema fragment validation failed: invalid schema fragment", result["content"][0]["text"])
        self.assertIn("tools", responses[2]["result"])

    def test_server_enforces_cli_allowed_root_and_forbid_write_root(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            base = Path(tmpdir).resolve()
            consumer_dir = base / "consumer"
            other_dir = base / "other"
            plugin_dir = consumer_dir / "installed-plugin"
            consumer_dir.mkdir()
            other_dir.mkdir()
            plugin_dir.mkdir()

            read_only_layer = other_dir / "readonly.toml"
            read_only_layer.write_text(
                textwrap.dedent(
                    """
                    [agent_equipment_config.layer]
                    name = "repository policy"
                    category = "committed durable config"

                    [issue_tracker_ops]
                    mode = "dry-run"
                    external_disclosure = "blocked"
                    """
                ).lstrip(),
                encoding="utf-8",
            )

            allowed_dest = consumer_dir / "allowed.toml"
            outside_dest = other_dir / "outside.toml"
            plugin_dest = plugin_dir / "inside-plugin.toml"
            extra_args = [
                "--allowed-root",
                str(consumer_dir),
                "--forbid-write-root",
                str(plugin_dir),
            ]

            responses, stderr, returncode = self.run_server(
                [
                    {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {
                            "name": "config.resolve",
                            "arguments": {
                                "layer_paths": [str(read_only_layer)],
                                "fragments": ["issue_tracker_ops"],
                                "requested_behavior": "advisory",
                            },
                        },
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {
                            "name": "config.create_layer",
                            "arguments": {
                                "destination": str(allowed_dest),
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
                    {
                        "jsonrpc": "2.0",
                        "id": 4,
                        "method": "tools/call",
                        "params": {
                            "name": "config.create_layer",
                            "arguments": {
                                "destination": str(outside_dest),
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
                    {
                        "jsonrpc": "2.0",
                        "id": 5,
                        "method": "tools/call",
                        "params": {
                            "name": "config.create_layer",
                            "arguments": {
                                "destination": str(plugin_dest),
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
                ],
                cwd=other_dir,
                extra_args=extra_args,
            )

            self.assertEqual(returncode, 0, stderr)
            self.assertEqual(stderr, "")
            tools = {tool["name"]: tool for tool in responses[0]["result"]["tools"]}
            for name in ("config.apply", "config.create_layer", "config.patch", "migrate.config_apply"):
                self.assertNotIn("allowed_root", tools[name]["inputSchema"]["properties"])
                self.assertNotIn("forbidden_write_roots", tools[name]["inputSchema"]["properties"])

            self.assertEqual(responses[1]["result"]["structuredContent"]["result"]["safety_status"], "usable")
            allowed_plan = responses[2]["result"]["structuredContent"]["result"]
            self.assertEqual(allowed_plan["refusal_codes"], [])

            outside_create = responses[3]["result"]["structuredContent"]["result"]
            self.assertIn("ownership_boundary_violation", outside_create["refusal_codes"])
            self.assertTrue(
                any("allowed root" in err.get("detail", "") for err in outside_create["validation_result"]["path_errors"]),
                outside_create["validation_result"]["path_errors"],
            )

            plugin_create = responses[4]["result"]["structuredContent"]["result"]
            self.assertIn("ownership_boundary_violation", plugin_create["refusal_codes"])
            self.assertTrue(
                any("forbidden root" in err.get("detail", "") for err in plugin_create["validation_result"]["path_errors"]),
                plugin_create["validation_result"]["path_errors"],
            )

            outside_plan = dict(allowed_plan)
            outside_plan["source_target"] = str(outside_dest)
            outside_plan["source_identity"] = {
                **allowed_plan["source_identity"],
                "path": str(outside_dest),
            }
            plugin_plan = dict(allowed_plan)
            plugin_plan["source_target"] = str(plugin_dest)
            plugin_plan["source_identity"] = {
                **allowed_plan["source_identity"],
                "path": str(plugin_dest),
            }

            apply_responses, apply_stderr, apply_code = self.run_server(
                [
                    {
                        "jsonrpc": "2.0",
                        "id": 10,
                        "method": "tools/call",
                        "params": {
                            "name": "config.apply",
                            "arguments": {"plan": allowed_plan, "apply_authority": "operator"},
                        },
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 11,
                        "method": "tools/call",
                        "params": {
                            "name": "config.apply",
                            "arguments": {"plan": outside_plan, "apply_authority": "operator"},
                        },
                    },
                    {
                        "jsonrpc": "2.0",
                        "id": 12,
                        "method": "tools/call",
                        "params": {
                            "name": "config.apply",
                            "arguments": {"plan": plugin_plan, "apply_authority": "operator"},
                        },
                    },
                ],
                cwd=other_dir,
                extra_args=extra_args,
            )

            self.assertEqual(apply_code, 0, apply_stderr)
            self.assertEqual(apply_stderr, "")
            self.assertTrue(apply_responses[0]["result"]["structuredContent"]["result"]["applied"])
            self.assertTrue(allowed_dest.is_file())

            outside_result = apply_responses[1]["result"]["structuredContent"]["result"]
            self.assertFalse(outside_result["applied"])
            self.assertIn("ownership_boundary_violation", outside_result["refusal_codes"])
            self.assertTrue(
                any("allowed root" in err.get("detail", "") for err in outside_result["validation_result"]["path_errors"]),
                outside_result["validation_result"]["path_errors"],
            )
            self.assertFalse(outside_dest.exists())

            plugin_result = apply_responses[2]["result"]["structuredContent"]["result"]
            self.assertFalse(plugin_result["applied"])
            self.assertIn("ownership_boundary_violation", plugin_result["refusal_codes"])
            self.assertTrue(
                any("forbidden root" in err.get("detail", "") for err in plugin_result["validation_result"]["path_errors"]),
                plugin_result["validation_result"]["path_errors"],
            )
            self.assertFalse(plugin_dest.exists())

    def test_serve_stdio_materializes_forbidden_write_roots_generator_across_requests(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            base = Path(tmpdir).resolve()
            plugin_dir = base / "installed-plugin"
            plugin_dir.mkdir()
            allowed_dest = base / "allowed.toml"
            plugin_dest = plugin_dir / "blocked.toml"
            messages = [
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {
                        "name": "config.create_layer",
                        "arguments": {
                            "destination": str(allowed_dest),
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
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "config.create_layer",
                        "arguments": {
                            "destination": str(plugin_dest),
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
            stdin = io.StringIO("".join(json.dumps(m, separators=(",", ":")) + "\n" for m in messages))
            stdout = io.StringIO()
            code = agent_equipment_config_mcp_server.serve_stdio(
                stdin=stdin,
                stdout=stdout,
                allowed_root=base,
                forbidden_write_roots=(p for p in [plugin_dir]),
            )

        self.assertEqual(code, 0)
        responses = [json.loads(line) for line in stdout.getvalue().splitlines() if line]
        self.assertEqual(len(responses), 2)
        self.assertEqual(responses[0]["result"]["structuredContent"]["result"]["refusal_codes"], [])
        second = responses[1]["result"]["structuredContent"]["result"]
        self.assertIn("ownership_boundary_violation", second["refusal_codes"])
        self.assertTrue(
            any("forbidden root" in err.get("detail", "") for err in second["validation_result"]["path_errors"]),
            second["validation_result"]["path_errors"],
        )

    def test_server_rejects_empty_or_whitespace_root_flags(self):
        for flag_args, expected_flag in [
            (["--allowed-root", ""], "--allowed-root"),
            (["--allowed-root", "   "], "--allowed-root"),
            (["--forbid-write-root", ""], "--forbid-write-root"),
            (["--forbid-write-root", "   "], "--forbid-write-root"),
        ]:
            with self.subTest(flag_args=flag_args):
                responses, stderr, returncode = self.run_server(
                    [{"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}],
                    extra_args=flag_args,
                )
                self.assertEqual(returncode, 2)
                self.assertEqual(responses, [])
                self.assertIn(expected_flag, stderr)

    def test_server_refuses_write_calls_when_allowed_root_swapped_before_call(self):
        for swap_mode in ("symlink_to_decoy", "replaced_directory"):
            with self.subTest(swap_mode=swap_mode), tempfile.TemporaryDirectory() as tmpdir:
                base = Path(tmpdir).resolve()
                root = base / "workspace"
                root.mkdir()
                moved_root = base / "moved-workspace"
                decoy_root = base / "decoy"
                decoy_root.mkdir()

                repo_text = (
                    '[agent_equipment_config.layer]\n'
                    'name = "repository policy"\n'
                    'category = "committed durable config"\n\n'
                    '[issue_tracker_ops]\n'
                    'mode = "dry-run"\n'
                    'external_disclosure = "blocked"\n'
                )
                stale_text = (
                    '[agent_equipment_config.layer]\n'
                    'name = "repository policy"\n'
                    'category = "committed durable config"\n\n'
                    '[agent_equipment_config.fragment_versions]\n'
                    'issue_tracker_ops = 1\n\n'
                    '[issue_tracker_ops]\n'
                    'operation_mode = "dry-run"\n'
                    'external_disclosure = "blocked"\n'
                )
                repo_file = root / "repo.toml"
                repo_file.write_text(repo_text, encoding="utf-8")
                stale_file = root / "stale.toml"
                stale_file.write_text(stale_text, encoding="utf-8")
                create_dest = root / "created.toml"

                decoy_repo_text = (
                    '[agent_equipment_config.layer]\n'
                    'name = "repository policy"\n'
                    'category = "committed durable config"\n\n'
                    '[issue_tracker_ops]\n'
                    'mode = "execute"\n'
                    'external_disclosure = "allowed"\n'
                )
                decoy_repo = decoy_root / "repo.toml"
                decoy_repo.write_text(decoy_repo_text, encoding="utf-8")
                decoy_stale = decoy_root / "stale.toml"
                decoy_stale.write_text(stale_text, encoding="utf-8")

                fragment = agent_equipment_config.issue_tracker_ops_fragment()
                patch_plan = agent_equipment_config.config_patch_plan(
                    [repo_file],
                    [fragment],
                    source_target=repo_file,
                    changes=[
                        {"path": "issue_tracker_ops.mode", "value": "execute"},
                        {"path": "issue_tracker_ops.external_disclosure", "value": "allowed"},
                    ],
                    plan_authority="operator",
                    allowed_root=root,
                )
                self.assertEqual(patch_plan["refusal_codes"], [])
                create_plan = agent_equipment_config.create_layer_plan(
                    [],
                    [fragment],
                    destination=create_dest,
                    layer_name="repository policy",
                    source_category="committed durable config",
                    changes=[
                        {"path": "issue_tracker_ops.mode", "value": "dry-run"},
                        {"path": "issue_tracker_ops.external_disclosure", "value": "blocked"},
                    ],
                    plan_authority="operator",
                    allowed_root=root,
                )
                self.assertEqual(create_plan["refusal_codes"], [])

                def request_stream():
                    yield json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": 1,
                            "method": "initialize",
                            "params": {"protocolVersion": "2025-11-25"},
                        },
                        separators=(",", ":"),
                    ) + "\n"
                    # Swap the workspace root AFTER server startup (while a confirmation prompt would be on screen)
                    # and BEFORE any write call arrives.
                    root.rename(moved_root)
                    if swap_mode == "symlink_to_decoy":
                        root.symlink_to(decoy_root)
                    else:
                        root.mkdir()
                        (root / "repo.toml").write_text(repo_text, encoding="utf-8")
                        (root / "stale.toml").write_text(stale_text, encoding="utf-8")
                    yield json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": 2,
                            "method": "tools/call",
                            "params": {
                                "name": "config.apply",
                                "arguments": {"plan": patch_plan, "apply_authority": "operator"},
                            },
                        },
                        separators=(",", ":"),
                    ) + "\n"
                    yield json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": 3,
                            "method": "tools/call",
                            "params": {
                                "name": "config.apply",
                                "arguments": {"plan": create_plan, "apply_authority": "operator"},
                            },
                        },
                        separators=(",", ":"),
                    ) + "\n"
                    yield json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": 4,
                            "method": "tools/call",
                            "params": {
                                "name": "config.create_layer",
                                "arguments": {
                                    "layer_paths": [str(repo_file)],
                                    "destination": str(create_dest),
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
                        separators=(",", ":"),
                    ) + "\n"
                    yield json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": 5,
                            "method": "tools/call",
                            "params": {
                                "name": "config.patch",
                                "arguments": {
                                    "layer_paths": [str(repo_file)],
                                    "source_target": str(repo_file),
                                    "fragments": ["issue_tracker_ops"],
                                    "changes": [
                                        {"path": "issue_tracker_ops.mode", "value": "execute"},
                                        {"path": "issue_tracker_ops.external_disclosure", "value": "allowed"},
                                    ],
                                    "plan_authority": "operator",
                                },
                            },
                        },
                        separators=(",", ":"),
                    ) + "\n"
                    yield json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": 6,
                            "method": "tools/call",
                            "params": {
                                "name": "migrate.config_apply",
                                "arguments": {
                                    "layer_paths": [str(stale_file)],
                                    "fragments": ["issue_tracker_ops"],
                                    "apply_authority": "operator",
                                },
                            },
                        },
                        separators=(",", ":"),
                    ) + "\n"

                stdout = io.StringIO()
                with mock.patch.object(
                    agent_equipment_config,
                    "load_layers",
                    side_effect=AssertionError("load_layers must not run after root identity changed"),
                ) as load_layers_mock:
                    code = agent_equipment_config_mcp_server.serve_stdio(
                        stdin=request_stream(),
                        stdout=stdout,
                        allowed_root=root,
                    )
                self.assertEqual(code, 0)
                load_layers_mock.assert_not_called()
                responses = [json.loads(line) for line in stdout.getvalue().splitlines() if line]
                self.assertEqual(len(responses), 6)

                # 1. Patch apply refused.
                patch_result = responses[1]["result"]["structuredContent"]["result"]
                self.assertFalse(patch_result["applied"])
                self.assertIn("ownership_boundary_violation", patch_result["refusal_codes"])
                self.assertTrue(
                    any(
                        "changed device or inode" in err.get("detail", "")
                        for err in patch_result["validation_result"]["path_errors"]
                    ),
                    patch_result["validation_result"]["path_errors"],
                )
                self.assertEqual((moved_root / "repo.toml").read_text(encoding="utf-8"), repo_text)
                self.assertEqual(decoy_repo.read_text(encoding="utf-8"), decoy_repo_text)
                if swap_mode == "replaced_directory":
                    self.assertEqual((root / "repo.toml").read_text(encoding="utf-8"), repo_text)

                # 2. Create-layer apply refused.
                create_apply_result = responses[2]["result"]["structuredContent"]["result"]
                self.assertFalse(create_apply_result["applied"])
                self.assertIn("ownership_boundary_violation", create_apply_result["refusal_codes"])
                self.assertTrue(
                    any(
                        "changed device or inode" in err.get("detail", "")
                        for err in create_apply_result["validation_result"]["path_errors"]
                    ),
                    create_apply_result["validation_result"]["path_errors"],
                )
                self.assertFalse((moved_root / "created.toml").exists())
                self.assertFalse((decoy_root / "created.toml").exists())
                self.assertFalse((root / "created.toml").exists())

                # 3. Create-layer plan refused with root-identity error (load_layers not called).
                create_plan_resp = responses[3]["result"]
                self.assertTrue(create_plan_resp.get("isError"), create_plan_resp)
                self.assertIn("changed device or inode", create_plan_resp["content"][0]["text"])
                self.assertNotIn("execute", json.dumps(create_plan_resp))

                # 4. Patch plan refused with root-identity error (load_layers not called).
                patch_plan_resp = responses[4]["result"]
                self.assertTrue(patch_plan_resp.get("isError"), patch_plan_resp)
                self.assertIn("changed device or inode", patch_plan_resp["content"][0]["text"])
                self.assertNotIn("execute", json.dumps(patch_plan_resp))

                # 5. Migrate apply refused without touching swapped root or decoy.
                migrate_resp = responses[5]["result"]
                self.assertTrue(migrate_resp.get("isError"), migrate_resp)
                self.assertIn("changed device or inode", migrate_resp["content"][0]["text"])
                self.assertEqual((moved_root / "stale.toml").read_text(encoding="utf-8"), stale_text)
                self.assertEqual(decoy_stale.read_text(encoding="utf-8"), stale_text)
                if swap_mode == "replaced_directory":
                    self.assertEqual((root / "stale.toml").read_text(encoding="utf-8"), stale_text)

        # Also verify fail-closed refusal when allowed_root is missing at startup and created afterward.
        with self.subTest(swap_mode="missing_at_startup"), tempfile.TemporaryDirectory() as tmpdir:
            base = Path(tmpdir).resolve()
            missing_root = base / "not-yet-created"
            stale_text = (
                '[agent_equipment_config.layer]\n'
                'name = "repository policy"\n'
                'category = "committed durable config"\n\n'
                '[agent_equipment_config.fragment_versions]\n'
                'issue_tracker_ops = 1\n\n'
                '[issue_tracker_ops]\n'
                'operation_mode = "dry-run"\n'
                'external_disclosure = "blocked"\n'
            )
            fragment = agent_equipment_config.issue_tracker_ops_fragment()

            def missing_root_stream():
                missing_root.mkdir()
                create_dest = missing_root / "created.toml"
                stale_file = missing_root / "stale.toml"
                stale_file.write_text(stale_text, encoding="utf-8")
                create_plan = agent_equipment_config.create_layer_plan(
                    [],
                    [fragment],
                    destination=create_dest,
                    layer_name="repository policy",
                    source_category="committed durable config",
                    changes=[
                        {"path": "issue_tracker_ops.mode", "value": "dry-run"},
                        {"path": "issue_tracker_ops.external_disclosure", "value": "blocked"},
                    ],
                    plan_authority="operator",
                    allowed_root=missing_root,
                )
                self.assertEqual(create_plan["refusal_codes"], [])
                yield json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {
                            "name": "config.create_layer",
                            "arguments": {
                                "destination": str(missing_root / "new.toml"),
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
                    separators=(",", ":"),
                ) + "\n"
                yield json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {
                            "name": "config.apply",
                            "arguments": {
                                "plan": create_plan,
                                "apply_authority": "operator",
                            },
                        },
                    },
                    separators=(",", ":"),
                ) + "\n"
                yield json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {
                            "name": "migrate.config_apply",
                            "arguments": {
                                "layer_paths": [str(stale_file)],
                                "fragments": ["issue_tracker_ops"],
                                "apply_authority": "operator",
                            },
                        },
                    },
                    separators=(",", ":"),
                ) + "\n"

            stdout = io.StringIO()
            code = agent_equipment_config_mcp_server.serve_stdio(
                stdin=missing_root_stream(),
                stdout=stdout,
                allowed_root=missing_root,
            )
            self.assertEqual(code, 0)
            responses = [json.loads(line) for line in stdout.getvalue().splitlines() if line]
            self.assertEqual(len(responses), 3)
            for idx, tool_name in enumerate(("config.create_layer", "config.apply", "migrate.config_apply")):
                with self.subTest(missing_at_startup_tool=tool_name):
                    self.assertTrue(responses[idx]["result"].get("isError"), responses[idx])
                    self.assertIn("not accessible", responses[idx]["result"]["content"][0]["text"])
            self.assertFalse((missing_root / "created.toml").exists())
            self.assertEqual((missing_root / "stale.toml").read_text(encoding="utf-8"), stale_text)

    def test_server_calls_config_capabilities_matching_initialize_server_info(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            missing_root = Path(tmpdir) / "nonexistent-write-root"
            responses, stderr, returncode = self.run_server(
                [
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {
                            "protocolVersion": "2025-11-25",
                            "capabilities": {},
                            "clientInfo": {"name": "agentworks-test", "version": "0"},
                        },
                    },
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {"name": "config.capabilities", "arguments": {}},
                    },
                ],
                extra_args=["--allowed-root", str(missing_root)],
            )

        self.assertEqual(returncode, 0, stderr)
        self.assertEqual(stderr, "")
        self.assertEqual(len(responses), 3)
        server_info = responses[0]["result"]["serverInfo"]
        tools = {tool["name"]: tool for tool in responses[1]["result"]["tools"]}
        cap_tool = tools["config.capabilities"]
        self.assertTrue(cap_tool["annotations"]["readOnlyHint"])
        self.assertFalse(cap_tool["annotations"]["openWorldHint"])
        self.assertNotIn("destructiveHint", cap_tool["annotations"])

        call_result = responses[2]["result"]
        self.assertNotIn("isError", call_result)
        structured = call_result["structuredContent"]
        self.assertEqual(structured["tool"], "config.capabilities")
        self.assertEqual(structured["cli_operation"], "config capabilities")
        self.assertEqual(structured["read_write_classification"], "read-only")
        payload = structured["result"]
        self.assertEqual(payload["equipment_id"], server_info["name"])
        self.assertEqual(payload["version"], server_info["version"])
        self.assertEqual(payload["supported_operations"]["mcp"], sorted(tools))
        self.assertEqual(
            payload["supported_contracts"],
            [
                "agentworks.config.authoring-plan.v1",
                "agentworks.config.schema-fragment.v1",
                "agentworks.equipment-capabilities.v1",
            ],
        )
        self.assertNotIn("agentworks.equipment-dependency.v1", payload["supported_contracts"])
        self.assertEqual(
            payload["config_capabilities"],
            {
                "builtin_fragments": ["issue_tracker_ops"],
                "explicit_load_only": True,
                "ambient_discovery_supported": False,
                "provider_value_resolution": False,
            },
        )

    def test_server_rejects_unexpected_arguments_for_config_capabilities(self):
        responses, stderr, returncode = self.run_server(
            [
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "config.capabilities", "arguments": {"extra": 1}},
                }
            ]
        )

        self.assertEqual(returncode, 0, stderr)
        self.assertEqual(stderr, "")
        result = responses[0]["result"]
        self.assertTrue(result["isError"])
        self.assertIn("unknown argument(s) for config.capabilities", result["content"][0]["text"])
