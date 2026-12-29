"""Automated verification suite for Super Interviewer V0.2."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core import db, harness, ingestor, probes, providers, scout, storage  # noqa: E402
import server  # noqa: E402

_pc_spec = importlib.util.spec_from_file_location(
    "local_privacy_check", str(ROOT_DIR / "scripts" / "privacy_check.py")
)
privacy_check = importlib.util.module_from_spec(_pc_spec)
assert _pc_spec and _pc_spec.loader
_pc_spec.loader.exec_module(privacy_check)


def assert_strict_codex_schema(tc: unittest.TestCase, schema: dict) -> None:
    if schema.get("type") == "object":
        tc.assertIs(schema.get("additionalProperties"), False)
        tc.assertEqual(
            set(schema.get("required", [])),
            set(schema.get("properties", {}).keys()),
        )
        for sub in schema.get("properties", {}).values():
            assert_strict_codex_schema(tc, sub)
    elif schema.get("type") == "array" and isinstance(schema.get("items"), dict):
        assert_strict_codex_schema(tc, schema["items"])


class TestProviderBridge(unittest.TestCase):
    def test_detect_providers_finds_mock_and_returns_schema(self) -> None:
        info = providers.detect_providers()
        ids = {p["id"] for p in info["providers"]}
        for expected in ("agy-cli", "claude-cli", "codex-cli", "cursor-cli", "mock"):
            self.assertIn(expected, ids)
        agy = next(p for p in info["providers"] if p["id"] == "agy-cli")
        self.assertIn("antigravity.google/cli/install.sh", agy["install_cmd"])

    def test_web_search_flags_and_env(self) -> None:
        codex_ws = providers.build_codex_command("codex", "/tmp/s.json", "/tmp/o.json", enable_web_search=True)
        self.assertEqual(codex_ws[:3], ["codex", "--search", "exec"])
        self.assertIn("--ignore-user-config", codex_ws)

        claude_ws = providers.build_claude_command("claude", "hi", "sys", harness.TURN_RESPONSE_SCHEMA, enable_web_search=True)
        self.assertNotIn("--bare", claude_ws)
        self.assertIn("WebSearch,WebFetch", claude_ws)

        env = providers._build_cli_env()
        self.assertNotIn("CLAUDECODE", env)

    def test_all_json_schemas_strict_for_codex(self) -> None:
        for sc in (
            providers.PING_SCHEMA,
            harness.TURN_RESPONSE_SCHEMA,
            ingestor.GENERATED_NODES_SCHEMA,
            scout.SCOUT_PROFILE_SCHEMA,
            scout.SCOUT_INTEL_SCHEMA,
            scout.GRAFT_NODES_SCHEMA,
        ):
            assert_strict_codex_schema(self, sc)

    def test_claude_error_envelope_and_ping_mock(self) -> None:
        raw = json.dumps({"type": "result", "is_error": True, "result": "Failed to authenticate 403 bigmodel"})
        with self.assertRaises(providers.ProviderError) as ctx:
            providers.extract_json_object(raw)
        self.assertIn("403", str(ctx.exception))
        st, body = server.dispatch_api("POST", "/api/providers/ping", {}, {"provider_id": "mock"})
        self.assertEqual(st, 200)
        self.assertTrue(body["ok"])


class TestSqliteBank(unittest.TestCase):
    def test_seed_dedup_star_and_blacklist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dbp = Path(tmp) / "test.db"
            db.init_db(db_path=dbp)
            stats1 = db.get_bank_stats(db_path=dbp)
            self.assertGreaterEqual(stats1["totals"]["usable"], 16)

            # Re-init should dedup seeds cleanly
            db.init_db(db_path=dbp)
            stats2 = db.get_bank_stats(db_path=dbp)
            self.assertEqual(stats1["totals"]["usable"], stats2["totals"]["usable"])

            q = db.list_questions(db_path=dbp, limit=1)[0]
            db.update_question_status(q["id"], "starred", db_path=dbp)
            self.assertEqual(db.list_questions(db_path=dbp, limit=1)[0]["id"], q["id"])

            db.update_question_status(q["id"], "blacklisted", db_path=dbp)
            usable_ids = {x["id"] for x in db.list_questions(db_path=dbp, limit=50)}
            self.assertNotIn(q["id"], usable_ids)


class TestProbesAndScout(unittest.TestCase):
    def test_code_smell_and_git_fix_probes_skip_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src"
            src.mkdir()
            (src / "PayService.java").write_text(
                """
                public class PayService {
                    @Transactional
                    public void handle() {
                        Double price = 10.5;
                        restTemplate.postForObject("http://x", null, String.class);
                        order.setOrderStatus("PAID");
                    }
                    public void callback() {
                        try { doWork(); } catch (Exception e) { log.error("err"); }
                    }
                }
                """,
                encoding="utf-8",
            )
            (root / ".env").write_text("SECRET=123", encoding="utf-8")
            smells = probes.scan_code_smells(str(root))
            rule_ids = {s["rule_id"] for s in smells}
            self.assertIn("TX_REMOTE_CALL", rule_ids)
            self.assertIn("FLOAT_MONEY", rule_ids)
            self.assertIn("UNCONDITIONAL_STATUS_SET", rule_ids)
            self.assertIn("WEBHOOK_NO_IDEMPOTENCY", rule_ids)
            self.assertFalse(any(".env" in s["file"] for s in smells))

            # Init temp git repo with a fix commit
            subprocess.run(["git", "init"], cwd=tmp, capture_output=True, check=True)
            subprocess.run(["git", "config", "user.name", "t"], cwd=tmp, capture_output=True, check=True)
            subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=tmp, capture_output=True, check=True)
            subprocess.run(["git", "add", "."], cwd=tmp, capture_output=True, check=True)
            subprocess.run(["git", "commit", "-m", "hotfix: payment timeout race"], cwd=tmp, capture_output=True, check=True)
            fixes = probes.scan_git_fixes(str(root))
            self.assertEqual(len(fixes), 1)
            self.assertIn("timeout", fixes[0]["subject"])

    def test_scout_pipeline_and_paste_on_temp_workspace(self) -> None:
        orig_demo = storage.DEMO_FILE
        with tempfile.TemporaryDirectory() as tmp:
            temp_demo = Path(tmp) / "demo.json"
            temp_demo.write_text(orig_demo.read_text(encoding="utf-8"), encoding="utf-8")
            temp_db = Path(tmp) / "bank.db"
            storage.DEMO_FILE = temp_demo
            try:
                res = scout.run_scout_pipeline(
                    workspace_id="demo",
                    resume_text="熟悉高并发 Java 订单支付与 RabbitMQ",
                    provider_id="mock",
                    allow_stretch=True,
                    db_path=temp_db,
                )
                self.assertGreaterEqual(len(res["created_ids"]), 2)
                self.assertGreaterEqual(len(res["scouted_question_ids"]), 1)

                pasted = scout.ingest_pasted_notes(
                    workspace_id="demo",
                    raw_notes="1. 支付回调与取消并发撞车怎么处理？\n2. 大模型 429 怎么降级？",
                    domain="分布式电商与清结算",
                    provider_id="mock",
                    graft_to_workspace=True,
                    db_path=temp_db,
                )
                self.assertEqual(len(pasted["inserted_ids"]), 2)
                self.assertEqual(len(pasted["created_node_ids"]), 2)
            finally:
                storage.DEMO_FILE = orig_demo


class TestHarnessV02(unittest.TestCase):
    def test_buzzword_interceptor_and_sharpness_gate(self) -> None:
        traps = harness.detect_buzzword_traps("我加了个分布式锁来保证系统高可用")
        words = {t["buzzword"] for t in traps}
        self.assertIn("分布式锁", words)
        self.assertIn("高可用", words)

        # Concrete answer should not trigger buzzword trap
        clean = harness.detect_buzzword_traps("用分布式锁配合 watchdog 续期和 fencing token 防过期并发写")
        self.assertEqual(clean, [])

        picked = harness.select_sharpest_question(
            "请介绍一下 Redis 缓存原理？",
            ["如果缓存突然失效且并发打穿 DB，你靠什么保护？"],
        )
        self.assertIn("失效", picked)

    def test_teach_backfill_and_personas(self) -> None:
        self.assertEqual(len(harness.list_personas()), 4)
        orig_demo = storage.DEMO_FILE
        with tempfile.TemporaryDirectory() as tmp:
            temp_demo = Path(tmp) / "demo.json"
            temp_demo.write_text(orig_demo.read_text(encoding="utf-8"), encoding="utf-8")
            storage.DEMO_FILE = temp_demo
            try:
                res = harness.run_drill_turn(
                    workspace_id="demo",
                    node_id="DEMO-B2",
                    user_answer="",
                    provider_id="mock",
                    teach_backfill=True,
                    persona="high_qps",
                )
                self.assertIn("补课", res["turn"]["ack"])
                self.assertTrue(res["turn"]["reveal_explanation"])
                self.assertTrue(res["turn"]["rubric"]["honesty_ok"])
            finally:
                storage.DEMO_FILE = orig_demo


class TestPrivacyAndPersonalIsolation(unittest.TestCase):
    def test_opensource_files_pass_privacy_gate(self) -> None:
        hits = privacy_check.scan_repo(ROOT_DIR)
        self.assertEqual(hits, [], f"Privacy hits found: {hits}")

    def test_personal_workspace_intact(self) -> None:
        if storage.PERSONAL_FILE.exists():
            ws = storage.load_workspace("personal")
            b1 = storage.get_node(ws, "B1")
            a6 = storage.get_node(ws, "A6")
            self.assertEqual(b1["level"], 3)
            self.assertEqual(len(b1["escalation_ladder"]), 4)
            self.assertEqual(a6["tier_zone"], "stretch_plus_one")


if __name__ == "__main__":
    unittest.main()
