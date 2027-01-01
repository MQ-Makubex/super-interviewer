"""Automated verification suite for Super Interviewer V0.2."""

from __future__ import annotations

import http.client
import importlib.util
import json
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core import code_reader, db, exam, harness, ingestor, lifecycle, onboarding, prep_importer, probes, providers, scout, storage, tls  # noqa: E402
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
            onboarding.EVIDENCE_MAP_SCHEMA,
            lifecycle.BRAG_CAPTURE_SCHEMA,
            lifecycle.DEBRIEF_INGEST_SCHEMA,
            exam.EXAM_TURN_SCHEMA,
            exam.EXAM_VERDICT_SCHEMA,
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


class TestMultiQuestionAndManualEngine(unittest.TestCase):
    def test_redact_pii_and_markdown_parser(self) -> None:
        fake_phone = "".join(["138", "0013", "8000"])
        fake_email = "".join(["dev", "@", "corp", ".cn"])
        fake_ip = ".".join(["192", "168", "1", "9"])
        redacted = prep_importer.redact_pii(f"tel={fake_phone} mail={fake_email} ip={fake_ip}")
        self.assertNotIn(fake_phone, redacted)
        self.assertNotIn(fake_email, redacted)
        self.assertNotIn(fake_ip, redacted)

        sample_md = (
            "## 三、核心问答\n"
            "### Q1. 为什么拆成订单与支付两个服务？\n"
            "订单管履约，支付管真实资金结果，通过 `PaymentLog` 与状态机保持最终一致。\n\n"
            "### Q2. 用户支付成功但回调迟到怎么办？\n"
            "落流水后自动原路退款并进对账队列，禁止直接丢弃。\n"
        )
        qs = prep_importer.extract_questions_from_markdown(sample_md, "DEMO")
        self.assertEqual(len(qs), 2)
        self.assertEqual(qs[0]["qid"], "DEMO-Q01")
        self.assertIn("PaymentLog", qs[0]["reference_answer"])
        self.assertIn("原路退款", qs[1]["reference_answer"])

    def test_select_reflection_drill_and_manual_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            temp_demo = tmp_dir / "demo.json"
            orig_demo = storage.DEMO_FILE
            temp_md = tmp_dir / "safe_manual.md"
            temp_md.write_text("# 架构手册\n\n联系方式 10086\n", encoding="utf-8")

            demo_data = json.loads(orig_demo.read_text(encoding="utf-8"))
            demo_data["nodes"][0]["doc_path"] = str(temp_md)
            temp_demo.write_text(json.dumps(demo_data, ensure_ascii=False), encoding="utf-8")
            storage.DEMO_FILE = temp_demo
            try:
                # Verify demo initial tiering & closed-book lock
                demo_b1_init = json.loads(temp_demo.read_text(encoding="utf-8"))["nodes"][0]
                self.assertEqual(sum(1 for q in demo_b1_init["sub_questions"] if q.get("is_core")), 2)
                self.assertEqual(sum(1 for q in demo_b1_init["sub_questions"] if not q.get("is_core")), 1)
                self.assertFalse(demo_b1_init["sub_questions"][1].get("unlocked"))

                # Select sub-question 2
                st, sel = server.dispatch_api(
                    "POST",
                    "/api/node/select_question",
                    {},
                    {"workspace_id": "demo", "node_id": "DEMO-B1", "qid": "DEMO-B1-Q02"},
                )
                self.assertEqual(st, 200)
                self.assertEqual(sel["node"]["active_qid"], "DEMO-B1-Q02")

                # Explicit reveal unlocks oral_script & puts it first in reveal_explanation
                st_rev, rev = server.dispatch_api(
                    "POST",
                    "/api/drill/turn",
                    {},
                    {
                        "workspace_id": "demo",
                        "node_id": "DEMO-B1",
                        "sub_qid": "DEMO-B1-Q02",
                        "answer": "",
                        "explicit_reveal": True,
                        "provider_id": "mock",
                    },
                )
                self.assertEqual(st_rev, 200)
                self.assertIn("30秒上场人话版", rev["turn"]["reveal_explanation"])
                sq2_rev = next(q for q in rev["node"]["sub_questions"] if q["qid"] == "DEMO-B1-Q02")
                self.assertTrue(sq2_rev["unlocked"])
                self.assertFalse(sq2_rev["practiced"])

                # Save reflection
                st, ref = server.dispatch_api(
                    "POST",
                    "/api/node/reflection",
                    {},
                    {
                        "workspace_id": "demo",
                        "node_id": "DEMO-B1",
                        "qid": "DEMO-B1-Q02",
                        "my_reflection": "尾差兜在最后一项 OrderItem。",
                    },
                )
                self.assertEqual(st, 200)
                sq2 = next(q for q in ref["node"]["sub_questions"] if q["qid"] == "DEMO-B1-Q02")
                self.assertEqual(sq2["my_reflection"], "尾差兜在最后一项 OrderItem。")

                # Drill turn marks sub-question practiced & records best_score
                st, turn = server.dispatch_api(
                    "POST",
                    "/api/drill/turn",
                    {},
                    {
                        "workspace_id": "demo",
                        "node_id": "DEMO-B1",
                        "sub_qid": "DEMO-B1-Q02",
                        "answer": "前 N-1 项按比例舍入，最后一项用总优惠减已分摊兜底，确保 DiscountAllocator 总账守恒。",
                        "provider_id": "mock",
                    },
                )
                self.assertEqual(st, 200)
                sq2_after = next(q for q in turn["node"]["sub_questions"] if q["qid"] == "DEMO-B1-Q02")
                self.assertTrue(sq2_after["practiced"])
                self.assertGreater(sq2_after["best_score"], 0)

                # Safe manual read succeeds
                st, man = server.dispatch_api(
                    "GET",
                    "/api/node/manual",
                    {"workspace_id": ["demo"], "node_id": ["DEMO-B1"]},
                )
                self.assertEqual(st, 200)
                self.assertIn("架构手册", man["content"])

                # Sensitive path rejected
                demo_data["nodes"][0]["doc_path"] = str(tmp_dir / ".env")
                (tmp_dir / ".env").write_text("SECRET=1", encoding="utf-8")
                temp_demo.write_text(json.dumps(demo_data, ensure_ascii=False), encoding="utf-8")
                st_bad, _ = server.dispatch_api(
                    "GET",
                    "/api/node/manual",
                    {"workspace_id": ["demo"], "node_id": ["DEMO-B1"]},
                )
                self.assertEqual(st_bad, 400)
            finally:
                storage.DEMO_FILE = orig_demo


class TestV03OptimalEngine(unittest.TestCase):
    def test_jit_code_reader_window_and_secret_block(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src"
            src.mkdir()
            sample = "\n".join([f"// line {i}" for i in range(1, 25)] + [
                "public class OrderGuard {",
                "    public boolean pay(String id) {",
                "        return true;",
                "    }",
                "}",
            ])
            (src / "OrderGuard.java").write_text(sample, encoding="utf-8")
            (root / ".env").write_text("API_KEY=secret_value", encoding="utf-8")

            hits = code_reader.fetch_jit_code_evidence(str(root), ["src/OrderGuard.java:26"])
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0]["file"], "src/OrderGuard.java")
            self.assertIn("OrderGuard", hits[0]["snippet"])

            sym_hits = code_reader.fetch_jit_code_evidence(str(root), ["OrderGuard"])
            self.assertEqual(len(sym_hits), 1)
            self.assertIn("public boolean pay", sym_hits[0]["snippet"])

            secret_hits = code_reader.fetch_jit_code_evidence(str(root), [".env:1"])
            self.assertEqual(secret_hits, [])

    def test_lan_info_endpoint(self) -> None:
        st, body = server.dispatch_api("GET", "/api/lan_info", {}, {})
        self.assertEqual(st, 200)
        self.assertIn(".local:", body["mdns_url"])
        self.assertIsInstance(body["lan_urls"], list)

    def test_coldstart_isolation_and_diagnostic_fast_track(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            repo = tmp_dir / "sample_repo"
            src = repo / "src"
            src.mkdir(parents=True)
            (src / "PayService.java").write_text(
                "public class PayService {\n"
                "  @Transactional\n"
                "  public void pay() {\n"
                "    restTemplate.postForObject(\"http://x\", null, String.class);\n"
                "  }\n"
                "}\n",
                encoding="utf-8",
            )
            fake_private = tmp_dir / "private"
            fake_private.mkdir()
            fake_demo = tmp_dir / "demo.json"
            orig_demo_text = storage.DEMO_FILE.read_text(encoding="utf-8")
            fake_demo.write_text(orig_demo_text, encoding="utf-8")

            orig_private = storage.PRIVATE_DIR
            orig_personal = storage.PERSONAL_FILE
            orig_demo = storage.DEMO_FILE
            storage.PRIVATE_DIR = fake_private
            storage.PERSONAL_FILE = fake_private / "personal_workspace.json"
            storage.DEMO_FILE = fake_demo
            try:
                st, res = server.dispatch_api(
                    "POST",
                    "/api/onboarding/coldstart",
                    {},
                    {
                        "workspace_id": "demo",
                        "create_new": True,
                        "workspace_title": "Test Coldstart",
                        "repo_path": str(repo),
                        "resume_text": "负责高并发电商支付与订单状态机架构",
                        "jd_text": "要求精通微服务容错、幂等与生产故障排障",
                        "notes_markdown": "### Q1. 为什么拆订单与支付？\n订单管履约，支付管真实资金。\n",
                        "provider_id": "mock",
                        "use_web_search": False,
                    },
                )
                self.assertEqual(st, 200)
                self.assertEqual(res["workspace_id"], "personal")
                self.assertEqual(fake_demo.read_text(encoding="utf-8"), orig_demo_text)
                zc = res["summary"]["zone_counts"]
                self.assertGreaterEqual(zc["defensibility_risk"], 1)
                self.assertGreaterEqual(zc["grounded"], 1)
                self.assertGreaterEqual(zc["stretch_plus_one"], 1)
                self.assertEqual(res["summary"]["notes_imported"], 1)

                first_node = res["workspace"]["nodes"][0]
                first_sq = first_node["sub_questions"][0]
                self.assertEqual(first_sq["forged_from_my_words"], "")
                self.assertTrue(first_sq["live_code_evidence"])

                # Strong first blind shot (no unguarded buzzwords!) triggers Diagnostic Fast-Track Lv.0 -> Lv.4!
                strong_answer = (
                    "核心问题是事务里调外部 RPC 会长期占死 DB 连接池且回滚收不回远程结果。"
                    "对应 PayService.java 这一行，我把远程调用摘出 @Transactional，改用 SQL 条件更新防旧状态覆写、订单流水表唯一约束拦重复请求，配补偿重试与 P99 失败告警兜底。"
                )
                st2, turn = server.dispatch_api(
                    "POST",
                    "/api/drill/turn",
                    {},
                    {
                        "workspace_id": res["workspace_id"],
                        "node_id": first_node["id"],
                        "sub_qid": first_sq["qid"],
                        "answer": strong_answer,
                        "provider_id": "mock",
                    },
                )
                self.assertEqual(st2, 200)
                self.assertTrue(turn["fast_tracked"])
                self.assertEqual(turn["new_level"], 4)
                self.assertTrue(turn["turn"]["flaw_diagnosis"])
                self.assertTrue(turn["turn"]["your_voice_oral_script"])
                sq_after = turn["node"]["sub_questions"][0]
                self.assertTrue(sq_after["unlocked"])
                self.assertTrue(sq_after["forged_from_my_words"])
                self.assertTrue(sq_after["live_code_evidence"])
            finally:
                storage.PRIVATE_DIR = orig_private
                storage.PERSONAL_FILE = orig_personal
                storage.DEMO_FILE = orig_demo


class TestV04LifecycleAndExam(unittest.TestCase):
    def test_brag_debrief_exam_en_and_cheatsheet(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            repo = tmp_dir / "repo"
            repo.mkdir()
            (repo / "Guard.java").write_text("public class Guard {\n  void check() {}\n}\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "init"], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "dev@example.com"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "Dev"], check=True)
            subprocess.run(["git", "-C", str(repo), "add", "Guard.java"], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "fix: prevent duplicate guard check"], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

            fake_private = tmp_dir / "private"
            fake_private.mkdir()
            fake_demo = tmp_dir / "demo.json"
            orig_demo_text = storage.DEMO_FILE.read_text(encoding="utf-8")
            fake_demo.write_text(orig_demo_text, encoding="utf-8")

            orig_private, orig_personal, orig_demo = storage.PRIVATE_DIR, storage.PERSONAL_FILE, storage.DEMO_FILE
            storage.PRIVATE_DIR = fake_private
            storage.PERSONAL_FILE = fake_private / "personal_workspace.json"
            storage.DEMO_FILE = fake_demo
            try:
                # 1. Brag Git preview + capture
                st_gp, gp = server.dispatch_api("POST", "/api/brag/git_preview", {}, {"repo_path": str(repo)})
                self.assertEqual(st_gp, 200)
                self.assertTrue(gp["commits"])

                st_br, br = server.dispatch_api(
                    "POST",
                    "/api/brag/capture",
                    {},
                    {
                        "workspace_id": "demo",
                        "repo_path": str(repo),
                        "commit_ref": gp["selected_ref"],
                        "raw_story": "修复了重复校验漏洞，错误率降到 0.5% 以下",
                        "provider_id": "mock",
                        "lang": "zh",
                    },
                )
                self.assertEqual(st_br, 200)
                self.assertEqual(br["workspace_id"], "personal")
                self.assertTrue(br["node"]["id"].startswith("BRAG-"))
                self.assertIn("tags: [interview-ammo, brag-doc]", br["obsidian_markdown"])
                self.assertIn("[[Super-Interviewer]]", br["obsidian_markdown"])

                # 2. Post-interview 3m debrief
                st_db, db_res = server.dispatch_api(
                    "POST",
                    "/api/debrief/ingest",
                    {},
                    {
                        "workspace_id": "personal",
                        "company_tag": "Acme Corp",
                        "raw_debrief": "Redis 扣库存成功 MySQL 回滚怎么修",
                        "provider_id": "mock",
                        "lang": "zh",
                    },
                )
                self.assertEqual(st_db, 200)
                self.assertTrue(db_res["node"]["pinned_review"])
                self.assertTrue(db_res["node"]["sub_questions"][0]["unlocked"])
                self.assertTrue(db_res["starred_qids"])

                # 3. Simple English drill mode
                st_en, en_res = server.dispatch_api(
                    "POST",
                    "/api/drill/turn",
                    {},
                    {
                        "workspace_id": "personal",
                        "node_id": br["node"]["id"],
                        "answer": "We use a unique key in SQL to avoid duplicate checks and alert if P99 spikes.",
                        "provider_id": "mock",
                        "lang": "en",
                    },
                )
                self.assertEqual(st_en, 200)
                self.assertIn("To keep this safe", en_res["turn"]["your_voice_oral_script"])

                # 4. 30m Blind Mock Exam on demo (must NOT mutate DEMO_FILE!)
                st_ex, ex = server.dispatch_api(
                    "POST",
                    "/api/exam/start",
                    {},
                    {"workspace_id": "demo", "duration_min": 30, "lang": "zh", "persona": "architect"},
                )
                self.assertEqual(st_ex, 200)
                eid = ex["exam"]["exam_id"]
                st_t, ex_t = server.dispatch_api(
                    "POST",
                    "/api/exam/turn",
                    {},
                    {"workspace_id": "demo", "exam_id": eid, "answer": "用 SQL 条件更新和唯一约束防并发重复，盯 P99 告警并配回滚开关。", "provider_id": "mock"},
                )
                self.assertEqual(st_t, 200)
                st_fin, ex_fin = server.dispatch_api(
                    "POST",
                    "/api/exam/finish",
                    {},
                    {"workspace_id": "demo", "exam_id": eid, "provider_id": "mock"},
                )
                self.assertEqual(st_fin, 200)
                self.assertIn(ex_fin["exam"]["verdict"]["decision"], ("Strong Hire", "Hire", "Weak Hire", "No Hire"))
                self.assertEqual(fake_demo.read_text(encoding="utf-8"), orig_demo_text)

                # 5. Instant 1-page cheat sheet
                st_cs, cs = server.dispatch_api(
                    "GET",
                    "/api/workspace/cheatsheet",
                    {"workspace_id": ["personal"], "lang": ["zh"]},
                )
                self.assertEqual(st_cs, 200)
                self.assertTrue(cs["redlines"])
                self.assertTrue(cs["pinned_remedies"])
                self.assertIn("tags: [interview-cheatsheet, emergency]", cs["markdown"])
            finally:
                storage.PRIVATE_DIR = orig_private
                storage.PERSONAL_FILE = orig_personal
                storage.DEMO_FILE = orig_demo


class TestMobilePwaAndOfflineSync(unittest.TestCase):
    def test_health_version_and_pwa_assets(self) -> None:
        st, body = server.dispatch_api("GET", "/api/health", {})
        self.assertEqual(st, 200)
        self.assertEqual(body["version"], "1.0.0")

        web_dir = ROOT_DIR / "web"
        for fname in ("styles.css", "app.js", "manifest.webmanifest", "icon.svg", "sw.js", "mobile_offline.js", "setup.html"):
            self.assertTrue((web_dir / fname).is_file(), f"Missing web asset: {fname}")

        manifest = json.loads((web_dir / "manifest.webmanifest").read_text(encoding="utf-8"))
        self.assertEqual(manifest.get("start_url"), "/m")
        self.assertEqual(manifest.get("display"), "standalone")

        sw_src = (web_dir / "sw.js").read_text(encoding="utf-8")
        self.assertIn("styles.css", sw_src)
        self.assertIn("app.js", sw_src)

        html = (web_dir / "index.html").read_text(encoding="utf-8")
        for needle in ("styles.css", "app.js", "manifest.webmanifest", "icon.svg", "mobile_offline.js", "cmdk-modal", "mobile-more-pane", "m-tabbar"):
            self.assertIn(needle, html)

    def test_sync_merge_idempotent_and_protects_demo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            orig_private = storage.PRIVATE_DIR
            orig_personal = storage.PERSONAL_FILE
            orig_demo = storage.DEMO_FILE
            try:
                fake_private = tmp_path / "private"
                fake_private.mkdir(parents=True, exist_ok=True)
                fake_personal = fake_private / "personal_workspace.json"
                fake_demo = tmp_path / "demo_workspace.json"
                demo_copy = json.loads(orig_demo.read_text(encoding="utf-8"))
                demo_copy["workspace_id"] = "demo"
                fake_demo.write_text(json.dumps(demo_copy, ensure_ascii=False), encoding="utf-8")
                orig_demo_text = fake_demo.read_text(encoding="utf-8")

                personal_copy = json.loads(orig_demo.read_text(encoding="utf-8"))
                personal_copy["workspace_id"] = "personal"
                fake_personal.write_text(json.dumps(personal_copy, ensure_ascii=False), encoding="utf-8")

                storage.PRIVATE_DIR = fake_private
                storage.PERSONAL_FILE = fake_personal
                storage.DEMO_FILE = fake_demo

                node_id = personal_copy["nodes"][0]["id"]
                ops = [
                    {
                        "op_id": "op_drill_01",
                        "type": "drill_sync",
                        "node_id": node_id,
                        "answer": "先扣总账再分摊，末项兜底尾差并加唯一幂等键。",
                        "new_level": 4,
                        "score": 88,
                        "rubric": {
                            "principle_ok": True,
                            "evidence_ok": True,
                            "fallback_ok": True,
                            "honesty_ok": True,
                        },
                        "forged_from_my_words": "我们用分摊尾差落末项加唯一幂等键守恒总账。",
                        "last_flaw_diagnosis": "初版没点出对账脚本兜底。",
                        "turn": {
                            "ack": "直接打穿！",
                            "next_question": "如果退款跨日怎么对账？",
                            "score": 88,
                        },
                    },
                    {
                        "op_id": "op_ref_01",
                        "type": "reflection",
                        "node_id": node_id,
                        "my_topic_reflection": "手机通勤想通了尾差兜底边界。",
                    },
                    {
                        "op_id": "op_deb_01",
                        "type": "debrief",
                        "company_tag": "外企一面",
                        "raw_debrief": "被追问缓存穿透和击穿怎么区分防住",
                    },
                    {
                        "op_id": "op_brag_01",
                        "type": "brag",
                        "raw_story": "把导出任务改异步分片，峰值内存从 4GB 降到 600MB。",
                    },
                ]

                # Guardrail: demo is strictly read-only
                st_demo, res_demo = server.dispatch_api(
                    "POST",
                    "/api/sync/merge",
                    {},
                    {"workspace_id": "demo", "ops": ops, "provider_id": "mock"},
                )
                self.assertEqual(st_demo, 200)
                self.assertFalse(res_demo["ok"])
                self.assertEqual(fake_demo.read_text(encoding="utf-8"), orig_demo_text)

                # First merge applies all 4 ops
                st_1, res_1 = server.dispatch_api(
                    "POST",
                    "/api/sync/merge",
                    {},
                    {"workspace_id": "personal", "ops": ops, "provider_id": "mock"},
                )
                self.assertEqual(st_1, 200)
                self.assertTrue(res_1["ok"])
                self.assertEqual(len(res_1["applied_ids"]), 4)
                self.assertEqual(res_1["skipped_ids"], [])
                self.assertEqual(res_1["errors"], [])

                merged = storage.load_workspace("personal")
                n0 = storage.get_node(merged, node_id)
                self.assertEqual(n0["level"], 4)
                self.assertEqual(n0["my_topic_reflection"], "手机通勤想通了尾差兜底边界。")
                self.assertTrue(any(n["id"].startswith("REV") for n in merged["nodes"]))
                self.assertTrue(any(n["id"].startswith("BRAG") for n in merged["nodes"]))
                node_count_after_first = len(merged["nodes"])

                # Second merge with identical op_ids is strictly idempotent
                st_2, res_2 = server.dispatch_api(
                    "POST",
                    "/api/sync/merge",
                    {},
                    {"workspace_id": "personal", "ops": ops, "provider_id": "mock"},
                )
                self.assertEqual(st_2, 200)
                self.assertEqual(res_2["applied_ids"], [])
                self.assertEqual(len(res_2["skipped_ids"]), 4)
                merged_2 = storage.load_workspace("personal")
                self.assertEqual(len(merged_2["nodes"]), node_count_after_first)
            finally:
                storage.PRIVATE_DIR = orig_private
                storage.PERSONAL_FILE = orig_personal
                storage.DEMO_FILE = orig_demo


class TestLocalHttpsTls(unittest.TestCase):
    def test_ca_leaf_generation_reuse_and_reissue(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cdir = Path(tmp) / "certs"
            first = tls.ensure_local_https_certs(extra_dns=["test.local"], certs_dir=cdir)
            self.assertTrue(first["ca_created"])
            self.assertTrue(first["reissued"])
            self.assertTrue(first["ca_cert"].is_file())
            self.assertTrue(first["server_cert"].is_file())
            self.assertTrue(first["server_key"].is_file())

            # Verify certificate chain with openssl CLI
            proc = subprocess.run(
                [tls._find_openssl(), "verify", "-CAfile", str(first["ca_cert"]), str(first["server_cert"])],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                universal_newlines=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)

            # Reuse leaf cert when SANs are unchanged
            ca_bytes_before = first["ca_cert"].read_bytes()
            second = tls.ensure_local_https_certs(extra_dns=["test.local"], certs_dir=cdir)
            self.assertFalse(second["ca_created"])
            self.assertFalse(second["reissued"])

            # Reissue leaf cert (keeping exact same Root CA) when SANs change
            third = tls.ensure_local_https_certs(extra_dns=["test.local", "extra.local"], certs_dir=cdir)
            self.assertFalse(third["ca_created"])
            self.assertTrue(third["reissued"])
            self.assertEqual(third["ca_cert"].read_bytes(), ca_bytes_before)

    def test_detect_all_lan_ips_filters_tun_and_loopback(self) -> None:
        ips = tls.detect_all_lan_ips()
        for ip in ips:
            self.assertFalse(ip.startswith("127."), f"Loopback leaked: {ip}")
            self.assertFalse(ip.startswith("169.254."), f"Link-local leaked: {ip}")
            self.assertFalse(ip.startswith("198.18."), f"TUN proxy leaked: {ip}")
            self.assertFalse(ip.startswith("198.19."), f"TUN proxy leaked: {ip}")
        with tempfile.TemporaryDirectory() as tmp:
            info = tls.ensure_local_https_certs(certs_dir=Path(tmp) / "certs")
            for ip in ips:
                self.assertIn(f"IP:{ip}", info["sans"])

    def test_live_https_server_serves_health(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cdir = Path(tmp) / "certs"
            cert_info = tls.ensure_local_https_certs(certs_dir=cdir)
            ssl_ctx = tls.build_ssl_context(cert_info["server_cert"], cert_info["server_key"])
            srv = server.HttpsThreadingServer(("127.0.0.1", 0), server.SuperInterviewerHandler, ssl_context=ssl_ctx)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                client_ctx = ssl.create_default_context(cafile=str(cert_info["ca_cert"]))
                conn = http.client.HTTPSConnection("127.0.0.1", port, context=client_ctx, timeout=5)
                try:
                    conn.request("GET", "/api/health")
                    resp = conn.getresponse()
                    self.assertEqual(resp.status, 200)
                    data = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(data["ok"])
                    self.assertEqual(data["version"], "1.0.0")
                finally:
                    conn.close()
            finally:
                srv.shutdown()
                srv.server_close()
                t.join(timeout=2)


class TestV1ProductionReliability(unittest.TestCase):
    def test_atomic_save_backup_and_concurrent_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            orig_private = storage.PRIVATE_DIR
            orig_personal = storage.PERSONAL_FILE
            orig_demo = storage.DEMO_FILE
            try:
                fake_private = tmp_path / "private"
                fake_private.mkdir(parents=True, exist_ok=True)
                fake_personal = fake_private / "personal_workspace.json"
                fake_demo = tmp_path / "demo_workspace.json"
                demo_copy = json.loads(orig_demo.read_text(encoding="utf-8"))
                fake_demo.write_text(json.dumps(demo_copy, ensure_ascii=False), encoding="utf-8")
                personal_copy = json.loads(orig_demo.read_text(encoding="utf-8"))
                personal_copy["workspace_id"] = "personal"
                fake_personal.write_text(json.dumps(personal_copy, ensure_ascii=False), encoding="utf-8")

                storage.PRIVATE_DIR = fake_private
                storage.PERSONAL_FILE = fake_personal
                storage.DEMO_FILE = fake_demo

                # First save creates rolling .bak
                personal_copy["sessions_count"] = 1
                storage.save_workspace("personal", personal_copy)
                bak_file = fake_personal.with_name(fake_personal.name + ".bak")
                self.assertTrue(bak_file.is_file())
                self.assertEqual(json.loads(bak_file.read_text(encoding="utf-8")).get("sessions_count", 0), 0)

                # Concurrent saves stay valid JSON with zero corruption
                errors: list[Exception] = []

                def worker(idx: int) -> None:
                    try:
                        ws = storage.load_workspace("personal")
                        ws["sessions_count"] = idx + 10
                        storage.save_workspace("personal", ws)
                    except Exception as exc:  # pragma: no cover
                        errors.append(exc)

                threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
                for th in threads:
                    th.start()
                for th in threads:
                    th.join(timeout=5)
                self.assertEqual(errors, [])
                final_ws = json.loads(fake_personal.read_text(encoding="utf-8"))
                self.assertGreaterEqual(final_ws["sessions_count"], 10)
            finally:
                storage.PRIVATE_DIR = orig_private
                storage.PERSONAL_FILE = orig_personal
                storage.DEMO_FILE = orig_demo

    def test_sqlite_wal_and_init_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_file = Path(tmp) / "wal_test.db"
            db.init_db(db_path=db_file, load_seeds=True)
            with db._connect(db_file) as conn:
                mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
                self.assertEqual(str(mode).lower(), "wal")
            # Second call hits cached init cleanly
            self.assertEqual(db.init_db(db_path=db_file, load_seeds=True), db_file)

    def test_head_styles_and_backup_endpoints(self) -> None:
        srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.SuperInterviewerHandler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                conn.request("HEAD", "/api/health")
                resp = conn.getresponse()
                self.assertEqual(resp.status, 200)
                resp.read()

                conn.request("GET", "/styles.css")
                resp2 = conn.getresponse()
                self.assertEqual(resp2.status, 200)
                self.assertIn("text/css", resp2.getheader("Content-Type") or "")
                resp2.read()

                conn.request("GET", "/api/workspace/backup?id=demo")
                resp3 = conn.getresponse()
                self.assertEqual(resp3.status, 200)
                self.assertIn("attachment", resp3.getheader("Content-Disposition") or "")
                payload = json.loads(resp3.read().decode("utf-8"))
                self.assertEqual(payload["workspace_id"], "demo")
            finally:
                conn.close()
        finally:
            srv.shutdown()
            srv.server_close()
            t.join(timeout=2)


class TestPrivacyAndPersonalIsolation(unittest.TestCase):
    def test_opensource_files_pass_privacy_gate(self) -> None:
        hits = privacy_check.scan_repo(ROOT_DIR)
        self.assertEqual(hits, [], f"Privacy hits found: {hits}")

    def test_personal_workspace_intact(self) -> None:
        if storage.PERSONAL_FILE.exists():
            ws = storage.load_workspace("personal")
            b01 = storage.get_node(ws, "B01")
            b02 = storage.get_node(ws, "B02")
            a01 = storage.get_node(ws, "A01")
            all_qs = [q for n in ws["nodes"] for q in (n.get("sub_questions") or [])]
            core_qs = [q for q in all_qs if q.get("is_core")]
            self.assertGreaterEqual(len(all_qs), 200)
            self.assertTrue(35 <= len(core_qs) <= 50, f"Unexpected core count: {len(core_qs)}")
            self.assertGreaterEqual(len(b01["sub_questions"]), 16)
            self.assertEqual(b02["level"], 3)
            self.assertEqual(len(b02["escalation_ladder"]), 4)
            self.assertGreaterEqual(len(b02["sub_questions"]), 13)
            self.assertEqual(a01["tier_zone"], "stretch_plus_one")
            b01_active = storage.get_active_sub_question(b01)
            self.assertFalse(b01_active["unlocked"])
            self.assertTrue(bool(b01_active["oral_script"].strip()))
            b02_active = storage.get_active_sub_question(b02)
            self.assertTrue(b02_active["unlocked"])
            self.assertTrue(bool(b02_active["oral_script"].strip()))


if __name__ == "__main__":
    unittest.main()
