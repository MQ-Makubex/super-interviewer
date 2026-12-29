"""Automated verification suite for Super Interviewer V0.1."""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core import harness, ingestor, providers, storage  # noqa: E402
import server  # noqa: E402

_pc_spec = importlib.util.spec_from_file_location(
    "local_privacy_check", str(ROOT_DIR / "scripts" / "privacy_check.py")
)
privacy_check = importlib.util.module_from_spec(_pc_spec)
assert _pc_spec and _pc_spec.loader
_pc_spec.loader.exec_module(privacy_check)


class TestProviderBridge(unittest.TestCase):
    def test_detect_providers_finds_mock_and_returns_schema(self) -> None:
        info = providers.detect_providers()
        ids = {p["id"] for p in info["providers"]}
        self.assertIn("agy-cli", ids)
        self.assertIn("claude-cli", ids)
        self.assertIn("codex-cli", ids)
        self.assertIn("cursor-cli", ids)
        self.assertIn("mock", ids)
        self.assertTrue(info["default_provider"])
        agy = next(p for p in info["providers"] if p["id"] == "agy-cli")
        self.assertIn("antigravity.google/cli/install.sh", agy["install_cmd"])

    def test_agy_and_cursor_commands_and_env(self) -> None:
        self.assertEqual(
            providers.build_agy_command("agy", "hi"),
            ["agy", "-p", "hi", "--output-format", "json"],
        )
        self.assertEqual(
            providers.build_cursor_command("cursor-agent", "hi"),
            ["cursor-agent", "-p", "--mode", "ask", "--output-format", "json", "hi"],
        )
        env = providers._build_cli_env()
        self.assertNotIn("CLAUDECODE", env)

    def test_claude_error_envelope_raises_friendly_message(self) -> None:
        raw = json.dumps(
            {
                "type": "result",
                "is_error": True,
                "result": "Failed to authenticate. API Error: 403 on open.bigmodel.cn",
            }
        )
        with self.assertRaises(providers.ProviderError) as ctx:
            providers.extract_json_object(raw)
        self.assertIn("403", str(ctx.exception))

    def test_ping_mock_endpoint(self) -> None:
        st, body = server.dispatch_api("POST", "/api/providers/ping", {}, {"provider_id": "mock"})
        self.assertEqual(st, 200)
        self.assertTrue(body["ok"])

    def test_claude_command_preserves_subscription_auth(self) -> None:
        cmd = providers.build_claude_command(
            "claude", "hello", "sys", harness.TURN_RESPONSE_SCHEMA
        )
        self.assertNotIn("--bare", cmd)
        self.assertIn("--json-schema", cmd)
        self.assertIn("--no-session-persistence", cmd)
        self.assertEqual(cmd[cmd.index("--output-format") + 1], "json")

    def test_codex_command_uses_output_schema_and_stdin(self) -> None:
        cmd = providers.build_codex_command("codex", "/tmp/s.json", "/tmp/o.json")
        self.assertIn("exec", cmd)
        self.assertIn("--ignore-user-config", cmd)
        self.assertIn("--ephemeral", cmd)
        self.assertIn("--output-schema", cmd)
        self.assertEqual(cmd[-1], "-")

    def test_turn_schema_strict_for_codex(self) -> None:
        def check_obj(schema: dict) -> None:
            if schema.get("type") == "object":
                self.assertIs(schema.get("additionalProperties"), False)
                self.assertEqual(
                    set(schema.get("required", [])),
                    set(schema.get("properties", {}).keys()),
                )
                for sub in schema.get("properties", {}).values():
                    check_obj(sub)
            elif schema.get("type") == "array" and isinstance(schema.get("items"), dict):
                check_obj(schema["items"])

        check_obj(harness.TURN_RESPONSE_SCHEMA)
        check_obj(ingestor.GENERATED_NODES_SCHEMA)

    def test_extract_json_object_from_claude_envelope(self) -> None:
        raw = json.dumps(
            {
                "type": "result",
                "structured_output": {"ack": "ok", "estimated_score": 80},
            }
        )
        self.assertEqual(providers.extract_json_object(raw)["estimated_score"], 80)

        fenced = "```json\n{\"ack\": \"hi\", \"estimated_score\": 66}\n```"
        self.assertEqual(providers.extract_json_object(fenced)["ack"], "hi")


class TestHarnessStateMachine(unittest.TestCase):
    def test_rubric_gating_and_oral_final_lv4(self) -> None:
        r1 = {"principle_ok": True, "evidence_ok": False, "fallback_ok": False, "honesty_ok": True}
        self.assertEqual(harness.compute_next_level(0, r1, False), 1)

        r2 = {"principle_ok": True, "evidence_ok": True, "fallback_ok": False, "honesty_ok": True}
        self.assertEqual(harness.compute_next_level(1, r2, False), 2)

        r3 = {"principle_ok": True, "evidence_ok": True, "fallback_ok": True, "honesty_ok": True}
        self.assertEqual(harness.compute_next_level(2, r3, False), 3)
        # Cannot jump straight from Lv.2 to Lv.4 in one turn without oral final gate
        self.assertEqual(harness.compute_next_level(2, r3, True), 3)
        # From Lv.3 with oral final unlocks Lv.4
        self.assertEqual(harness.compute_next_level(3, r3, True), 4)

        # Honesty violation blocks Lv.3
        r_bad = {"principle_ok": True, "evidence_ok": True, "fallback_ok": True, "honesty_ok": False}
        self.assertEqual(harness.compute_next_level(1, r_bad, False), 2)

    def test_escape_hatch_triggers(self) -> None:
        self.assertTrue(harness.should_force_reveal("不理解", False, 0))
        self.assertTrue(harness.should_force_reveal("随便答", True, 0))
        self.assertTrue(harness.should_force_reveal("还在想", False, 3))
        self.assertFalse(harness.should_force_reveal("正常回答一段较长内容", False, 1))


class TestIngestorAndPrivacy(unittest.TestCase):
    def test_repo_scanner_skips_secrets_and_private_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            (root / "src" / "OrderService.java").write_text(
                "public class OrderService {\n    public void createOrder() {}\n}\n" * 4,
                encoding="utf-8",
            )
            (root / ".env").write_text("API_KEY=SHOULD_NEVER_READ", encoding="utf-8")
            (root / "my_secret_token.py").write_text("SECRET=123", encoding="utf-8")
            (root / "private").mkdir()
            (root / "private" / "notes.py").write_text("PRIVATE=1", encoding="utf-8")

            digest = ingestor.scan_local_repo(str(root))
            paths = [f["path"] for f in digest["core_files"]]
            self.assertIn("src/OrderService.java", paths)
            self.assertFalse(any("secret" in p or ".env" in p or "private" in p for p in paths))

    def test_opensource_files_pass_privacy_gate(self) -> None:
        hits = privacy_check.scan_repo(ROOT_DIR)
        self.assertEqual(hits, [], f"Privacy hits found: {hits}")


class TestStorageAndApiDispatch(unittest.TestCase):
    def test_personal_workspace_migrated_and_demo_isolated(self) -> None:
        if storage.PERSONAL_FILE.exists():
            personal = storage.load_workspace("personal")
            b1 = storage.get_node(personal, "B1")
            self.assertIsNotNone(b1)
            self.assertEqual(b1["level"], 3)
            self.assertTrue(b1["before_answer"])
            self.assertGreaterEqual(len(personal["blind_spots"]), 2)

        demo = storage.load_workspace("demo")
        self.assertEqual(demo["workspace_id"], "demo")
        self.assertEqual(len(demo["nodes"]), 4)

    def test_http_api_smoke_roundtrip_on_temp_demo_copy(self) -> None:
        status, health = server.dispatch_api("GET", "/api/health", {})
        self.assertEqual(status, 200)
        self.assertTrue(health["ok"])

        status, prov = server.dispatch_api("GET", "/api/providers", {})
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(prov["providers"]), 4)

        orig_demo = storage.DEMO_FILE
        with tempfile.TemporaryDirectory() as tmp:
            temp_demo = Path(tmp) / "demo.json"
            temp_demo.write_text(orig_demo.read_text(encoding="utf-8"), encoding="utf-8")
            storage.DEMO_FILE = temp_demo
            try:
                st1, ws = server.dispatch_api("GET", "/api/workspace", {"id": ["demo"]})
                self.assertEqual(st1, 200)
                self.assertEqual(ws["workspace_id"], "demo")

                st2, turn = server.dispatch_api(
                    "POST",
                    "/api/drill/turn",
                    {},
                    {
                        "workspace_id": "demo",
                        "node_id": "DEMO-B1",
                        "answer": "CheckoutService 提交时拆成三张表，末项兜底尾差保证金额守恒。",
                        "provider_id": "mock",
                    },
                )
                self.assertEqual(st2, 200)
                self.assertGreaterEqual(turn["new_level"], 2)
                self.assertTrue(turn["node"]["before_answer"])
            finally:
                storage.DEMO_FILE = orig_demo


if __name__ == "__main__":
    unittest.main()
