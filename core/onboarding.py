"""V0.3 Optimal Cold-Start Engine: Claim-Evidence-Gap Audit.

Replaces bloated upfront 200-question textbook pre-generation with the Bar-Raiser
& retrieval-practice optimal loop:
  1. Cross-audit Resume Claims vs Local Repo Deep Code (smells, git fixes, real
     method snippets) vs Target JD vs Domain SQLite/Web traps.
  2. Emit 5-8 Attack Zones (`grounded` / `stretch_plus_one` / `defensibility_risk`).
  3. Zero upfront essay answers — store 1 sharp diagnostic mother question +
     3-4 follow-up hooks + real code evidence per zone, inside an isolated
     `private/` workspace (never polluting `examples/demo_workspace.json`).
  4. Optionally mount user-supplied Markdown notes/chats into a dedicated node.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from core import code_reader, db, ingestor, prep_importer, scout
from core.providers import ProviderError, call_structured_json
from core.storage import (
    _ensure_node_defaults,
    ensure_writable_private_workspace_id,
    save_workspace,
)

EVIDENCE_MAP_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "workspace_title": {"type": "string"},
        "domain": {"type": "string"},
        "summary": {"type": "string"},
        "zones": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "tier_zone": {
                        "type": "string",
                        "enum": ["grounded", "stretch_plus_one", "defensibility_risk"],
                    },
                    "claim_vs_evidence": {"type": "string"},
                    "anchors": {"type": "array", "items": {"type": "string"}},
                    "diagnostic_question": {"type": "string"},
                    "follow_up_hooks": {"type": "array", "items": {"type": "string"}},
                    "backfill_pack": {
                        "type": "object",
                        "properties": {
                            "framing": {"type": "string"},
                            "metrics": {"type": "array", "items": {"type": "string"}},
                            "incident_script": {"type": "string"},
                            "rollback_plan": {"type": "string"},
                        },
                        "required": ["framing", "metrics", "incident_script", "rollback_plan"],
                        "additionalProperties": False,
                    },
                },
                "required": [
                    "title",
                    "tier_zone",
                    "claim_vs_evidence",
                    "anchors",
                    "diagnostic_question",
                    "follow_up_hooks",
                    "backfill_pack",
                ],
                "additionalProperties": False,
            },
        },
    },
    "required": ["workspace_title", "domain", "summary", "zones"],
    "additionalProperties": False,
}


def _mock_zones(
    profile: dict[str, Any],
    resume_text: str,
    jd_text: str,
    bank_questions: list[dict[str, Any]],
) -> dict[str, Any]:
    domain = profile["domain"]
    smells = profile.get("smells") or []
    git_fixes = profile.get("git_fixes") or []
    core_files = (profile.get("repo_digest") or {}).get("core_files") or []
    zones: list[dict[str, Any]] = []

    # Zone 1: Defensibility Risk (code smell hit or JD gap)
    if smells:
        s0 = smells[0]
        anchor = f"{s0['file']}:{s0['line']}"
        zones.append(
            {
                "title": f"代码破绽审计：{s0['rule_id']} ({Path(s0['file']).name})",
                "tier_zone": "defensibility_risk",
                "claim_vs_evidence": f"简历强调稳定性/架构质量，但扫描命中 {anchor}：{s0['interview_hook']}",
                "anchors": [anchor, s0["rule_id"]],
                "diagnostic_question": f"指着你代码 {anchor} 这行：{s0['interview_hook']} 当场怎么接？",
                "follow_up_hooks": [
                    "为什么当时这样写而不是更严格的护栏？",
                    "高并发或下游超时 5 秒时，这段代码会炸成什么现象？",
                    "让你现在最小代价改造且不破坏线上兼容，先改哪一步？",
                    "上线后盯哪 2 个监控指标证明这次修复真生效？",
                ],
                "backfill_pack": scout._default_backfill(s0["rule_id"], False),
            }
        )
    else:
        zones.append(
            {
                "title": f"{domain} · 高频穿帮雷区排查",
                "tier_zone": "defensibility_risk",
                "claim_vs_evidence": "未提供本地代码或未检出明显坏味道：需重点核验线上稳定性承诺与真实边界。",
                "anchors": [domain, "异常兜底", "监控指标"],
                "diagnostic_question": f"在「{domain}」里，你最怕面试官追问哪一处设计取舍或未上线边界？",
                "follow_up_hooks": [
                    "这一块哪些已在真实流量跑过、哪些只是离线原型？",
                    "如果流量突然翻 5 倍，这里哪一环第一个挂？",
                    "出事故后怎么在 3 分钟内定位并一键回滚？",
                ],
                "backfill_pack": scout._default_backfill(domain, False),
            }
        )

    # Zone 2: Grounded Core Architecture from real repo file
    if core_files:
        cf = core_files[0]
        sym = (cf["signatures"][0].split("(")[0].split()[-1]) if cf.get("signatures") else Path(cf["path"]).stem
        zones.append(
            {
                "title": f"实绩验真：{Path(cf['path']).name} 主链路边界",
                "tier_zone": "grounded",
                "claim_vs_evidence": f"核验真实模块 {cf['path']} 的核心职责、替代方案与故障隔离。",
                "anchors": [f"{cf['path']}:1", sym],
                "diagnostic_question": f"用 30 秒讲透 {Path(cf['path']).name} 解决什么痛点、为什么没选更简单的做法？",
                "follow_up_hooks": [
                    f"如果把 {sym} 这一层删掉或合并，系统会立刻付出什么代价？",
                    "这里的输入脏数据、并发重试或超时怎么兜住？",
                    "未来规模涨 10 倍，这段逻辑第一个瓶颈在哪？",
                ],
                "backfill_pack": scout._default_backfill(Path(cf["path"]).stem, False),
            }
        )

    # Zone 3: Grounded Git Troubleshooting Archaeology
    if git_fixes:
        gf = git_fixes[0]
        zones.append(
            {
                "title": f"排障实绩：{gf['subject'][:26]}",
                "tier_zone": "grounded",
                "claim_vs_evidence": f"Git 真实修复记录 {gf['commit']} ({gf['date']})，证明亲手排过坑。",
                "anchors": [f"commit {gf['commit']}", gf["date"]],
                "diagnostic_question": f"看到修复提交 {gf['commit']}（{gf['subject'][:24]}）：当时怎么定位到真根因的？",
                "follow_up_hooks": [
                    "排查过程中你先怀疑并排除了哪两个假原因？",
                    "有没有加回归单测或监控告警防止这类 Bug 复发？",
                    "如果当时是深夜线上故障，你先止损还是先查根因？",
                ],
                "backfill_pack": scout._default_backfill("线上排障闭环", False),
            }
        )
    elif len(core_files) >= 2:
        cf2 = core_files[1]
        zones.append(
            {
                "title": f"实绩验真：{Path(cf2['path']).name} 失败兜底",
                "tier_zone": "grounded",
                "claim_vs_evidence": f"结合核心文件 {cf2['path']} 核验异常路径与可回滚性。",
                "anchors": [f"{cf2['path']}:1", Path(cf2["path"]).stem],
                "diagnostic_question": f"如果 {Path(cf2['path']).name} 依赖的外部服务突然慢 10 倍，你的代码怎么兜底？",
                "follow_up_hooks": [
                    "有没有超时、限流、熔断或降级开关？",
                    "重试会不会引发重复写入或双倍扣减？",
                    "怎么通过指标第一时间发现这里卡死了？",
                ],
                "backfill_pack": scout._default_backfill(Path(cf2["path"]).stem, False),
            }
        )

    # Zone 4 & 5: +1 Tier Stretch Gaps from SQLite / JD
    for idx, q in enumerate(bank_questions[:2]):
        zones.append(
            {
                "title": f"+1级缺口：{q['question_stem'][:22]}",
                "tier_zone": "stretch_plus_one",
                "claim_vs_evidence": (
                    f"对撞目标 JD 与「{domain}」高频深水区真题（来源：{q['source_kind']}），需补齐生产指标与回滚体感。"
                    + (f" JD 关键词：{jd_text[:40]}" if jd_text.strip() else "")
                ),
                "anchors": (q.get("tech_tags") or [domain])[:3] + [q["id"]],
                "diagnostic_question": q["question_stem"][:78],
                "follow_up_hooks": [
                    f"测谎点：{q.get('trap_point') or '不能只讲组件名词，要讲失败边界与补偿'}",
                    "上线时你具体盯哪 2-3 个量化指标与告警阈值？",
                    "真出事故怎么在 2 分钟内灰度回滚止损？",
                ],
                "backfill_pack": {
                    "framing": f"以自身项目经验为底盘，向「{domain}」+1 级架构视角延伸，不虚构百亿流量。",
                    "metrics": q.get("production_cues") or scout._default_backfill(domain, True)["metrics"],
                    "incident_script": q.get("trap_point") or "小流量异常指标触发 → 定位根因 → 回滚止损 → 补门禁。",
                    "rollback_plan": "开关灰度放量（5%→25%→100%），越线 2 分钟一键回退。",
                },
            }
        )

    return {
        "workspace_title": f"{domain} · 攻防战区库",
        "domain": domain,
        "summary": (
            f"已完成 Claim–Evidence–Gap 审计：共生成 {len(zones)} 个高价值攻防战区"
            f"（不预生成 200 道废题与 AI 公文稿），首战直接闪电摸底，答过 1 轮再基于你的原话锻造 30 秒人话版。"
        ),
        "zones": zones,
    }


def _zone_track(tier_zone: str) -> str:
    if tier_zone == "defensibility_risk":
        return "REPO"
    if tier_zone == "stretch_plus_one":
        return "JD"
    return "B"


def build_coldstart_workspace(
    workspace_id: str | None = None,
    create_new: bool = True,
    workspace_title: str = "",
    repo_path: str = "",
    resume_text: str = "",
    jd_text: str = "",
    notes_markdown: str = "",
    provider_id: str = "mock",
    use_web_search: bool = True,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Build a clean, isolated private workspace via Claim-Evidence-Gap Audit."""
    clean_repo = prep_importer.redact_pii(str(repo_path or "").strip())
    clean_resume = prep_importer.redact_pii(str(resume_text or "").strip())
    clean_jd = prep_importer.redact_pii(str(jd_text or "").strip())
    clean_notes = prep_importer.redact_pii(str(notes_markdown or "").strip())

    target_ws_id = ensure_writable_private_workspace_id(
        "new" if create_new else workspace_id,
        new_title=workspace_title or "custom",
    )
    target_db = db.init_db(workspace_id=target_ws_id, db_path=db_path)

    # Step A: Fast local read-only evidence gathering (smells + git fixes + core files + domain)
    profile = scout.preview_evidence(repo_path=clean_repo, resume_text=clean_resume, jd_text=clean_jd)
    seed_code_ctx = code_reader.fetch_jit_code_evidence(
        clean_repo,
        [f"{s['file']}:{s['line']}" for s in (profile.get("smells") or [])[:2]]
        + [f"{cf['path']}:1" for cf in ((profile.get("repo_digest") or {}).get("core_files") or [])[:1]],
        max_snippets=2,
    )

    # Optional native CLI web scout into SQLite
    web_used = False
    if provider_id != "mock" and use_web_search:
        try:
            intel = call_structured_json(
                provider_id=provider_id,
                system_prompt=(
                    "你是行业面试情报侦察员。搜索该细分赛道近半年高频深水区面试真题与真实事故复盘"
                    "（禁止通用八股），提炼 4 道带测谎点 trap_point 和生产指标 cues 的母题。"
                ),
                user_prompt=(
                    f"行业：{profile['domain']}\n"
                    f"检索词：{profile['search_queries']}\n"
                    f"JD 摘要：{clean_jd[:800]}"
                ),
                schema=scout.SCOUT_INTEL_SCHEMA,
                timeout_sec=90,
                enable_web_search=True,
            )
            db.upsert_questions(
                intel.get("questions", [])[:6],
                source_kind="web_scout",
                workspace_id=target_ws_id,
                db_path=target_db,
            )
            web_used = True
        except ProviderError:
            web_used = False

    bank_questions = db.list_questions(
        workspace_id=target_ws_id,
        domain=profile["domain"],
        limit=6,
        db_path=target_db,
    )
    if not bank_questions:
        bank_questions = db.list_questions(workspace_id=target_ws_id, limit=6, db_path=target_db)

    # Step B: Synthesize 5-7 Attack Zones (NO pre-written essay bloat!)
    if provider_id == "mock":
        audit = _mock_zones(profile, clean_resume, clean_jd, bank_questions)
    else:
        code_digest_txt = "\n".join(
            f"[{s['file']}:{s['start_line']}-{s['end_line']}]\n{s['snippet'][:500]}"
            for s in seed_code_ctx
        )
        audit = call_structured_json(
            provider_id=provider_id,
            system_prompt=(
                "你是大厂 Bar Raiser 面试审计官。请把候选人的『简历主张』与『真实本地源码/坏味道/Git修复历史』"
                "以及『目标 JD / 行业深水区真题』做残酷对撞（Claim-Evidence-Gap Audit），输出 5-7 个攻防战区。\n"
                "硬约束：\n"
                "1) 必须覆盖三类战区：grounded（实绩验真）、stretch_plus_one（+1级缺口补课）、defensibility_risk（穿帮雷区）。\n"
                "2) anchors 尽可能绑定真实 `file:line` 或类名/方法名。\n"
                "3) diagnostic_question 必须是 50 字以内的单句刁钻诊断问（禁止『请介绍一下』等八股）。\n"
                "4) follow_up_hooks 给 3-4 条递进追问弹药（为什么不选替代方案 / 哪行代码会炸 / 事故复盘 / 10倍瓶颈）。\n"
                "5) 严禁预写长篇参考答案——答案将在候选人闭卷开口后再基于其原话实时锻造！"
            ),
            user_prompt=(
                f"推断行业：{profile['domain']}\n"
                f"简历主张：\n{clean_resume[:2000]}\n"
                f"目标 JD：\n{clean_jd[:1400]}\n"
                f"源码坏味道：{json.dumps((profile.get('smells') or [])[:8], ensure_ascii=False)}\n"
                f"Git 排障历史：{json.dumps((profile.get('git_fixes') or [])[:5], ensure_ascii=False)}\n"
                f"真实源码片段：\n{code_digest_txt[:2000]}\n"
                f"行业真题母库：{json.dumps(bank_questions[:4], ensure_ascii=False)}"
            ),
            schema=EVIDENCE_MAP_SCHEMA,
            timeout_sec=110,
        )

    final_title = workspace_title.strip() or str(audit.get("workspace_title") or f"{profile['domain']} 攻防实战库")
    zones = list(audit.get("zones") or [])[:8]
    nodes: list[dict[str, Any]] = []

    for idx, z in enumerate(zones, start=1):
        nid = f"Z{idx:02d}"
        tier_zone = str(z.get("tier_zone") or "grounded")
        if tier_zone not in ("grounded", "stretch_plus_one", "defensibility_risk"):
            tier_zone = "grounded"
        anchors = [str(a).strip() for a in (z.get("anchors") or []) if str(a).strip()]
        diag_q = str(z.get("diagnostic_question") or f"说说「{z.get('title', nid)}」最核心的取舍与兜底？").strip()
        hooks = [str(h).strip() for h in (z.get("follow_up_hooks") or []) if str(h).strip()][:5]

        # Pre-attach real JIT code evidence for this zone (read-only, redacted)
        zone_code = code_reader.fetch_jit_code_evidence(clean_repo, anchors, query_hint=str(z.get("title") or ""), max_snippets=2)

        sub_qs: list[dict[str, Any]] = [
            {
                "qid": f"{nid}-Q01",
                "title": str(z.get("title") or diag_q[:32]),
                "question": diag_q,
                "is_core": True,
                "unlocked": False,
                "practiced": False,
                "best_score": None,
                "my_reflection": "",
                "reference_answer": "",
                "oral_script": "",
                "forged_from_my_words": "",
                "last_flaw_diagnosis": "",
                "live_code_evidence": zone_code,
                "source_anchors": anchors[:6],
            }
        ]
        for h_idx, hook in enumerate(hooks, start=2):
            sub_qs.append(
                {
                    "qid": f"{nid}-Q{h_idx:02d}",
                    "title": hook[:46],
                    "question": hook,
                    "is_core": False,
                    "unlocked": False,
                    "practiced": False,
                    "best_score": None,
                    "my_reflection": "",
                    "reference_answer": "",
                    "oral_script": "",
                    "forged_from_my_words": "",
                    "last_flaw_diagnosis": "",
                    "live_code_evidence": [],
                    "source_anchors": anchors[:4],
                }
            )

        ladder = [
            {"tier": f"L{i+1}", "question": q}
            for i, q in enumerate(([diag_q] + hooks)[:4])
        ]
        raw_node: dict[str, Any] = {
            "id": nid,
            "track": _zone_track(tier_zone),
            "title": str(z.get("title") or f"战区 {idx}"),
            "anchors": anchors[:6],
            "doc_path": "",
            "opening_question": diag_q,
            "active_qid": f"{nid}-Q01",
            "sub_questions": sub_qs,
            "topic_overview": str(z.get("claim_vs_evidence") or ""),
            "my_topic_reflection": "",
            "tier_zone": tier_zone,
            "evidence_contract": str(z.get("claim_vs_evidence") or ""),
            "escalation_ladder": ladder,
            "backfill_pack": dict(z.get("backfill_pack") or scout._default_backfill(str(z.get("title") or ""), tier_zone == "stretch_plus_one")),
            "sandbox_type": "fault_lab",
        }
        raw_node = ingestor._attach_default_spec(raw_node)
        _ensure_node_defaults(raw_node)
        nodes.append(raw_node)

    # Step C: Optional Markdown Notes Mount (for users with prior ChatGPT/Claude notes)
    notes_imported = 0
    if clean_notes:
        parsed_qs = prep_importer.extract_questions_from_markdown(clean_notes, "NOTE")
        if parsed_qs:
            notes_imported = len(parsed_qs)
            for idx_q, pq in enumerate(parsed_qs):
                pq["is_core"] = idx_q < 2
                pq["unlocked"] = False
                pq["oral_script"] = ""
                pq["forged_from_my_words"] = ""
                pq["last_flaw_diagnosis"] = ""
                pq["live_code_evidence"] = []
            note_node: dict[str, Any] = {
                "id": f"Z{len(nodes) + 1:02d}",
                "track": "JD",
                "title": f"挂载历史笔记（{notes_imported} 题）",
                "anchors": ["历史面经笔记"],
                "opening_question": parsed_qs[0]["question"],
                "active_qid": parsed_qs[0]["qid"],
                "sub_questions": parsed_qs,
                "topic_overview": "来自冷启动挂载的个人历史 Markdown 面经/AI 对话。",
                "tier_zone": "grounded",
                "evidence_contract": "用户挂载历史笔记",
                "escalation_ladder": [{"tier": f"L{i+1}", "question": q["question"][:80]} for i, q in enumerate(parsed_qs[:4])],
                "backfill_pack": scout._default_backfill("历史笔记复习", False),
                "sandbox_type": "fault_lab",
            }
            note_node = ingestor._attach_default_spec(note_node)
            _ensure_node_defaults(note_node)
            nodes.append(note_node)

    # Step D: Persist isolated private workspace
    zone_counts = {
        "grounded": sum(1 for n in nodes if n.get("tier_zone") == "grounded"),
        "stretch_plus_one": sum(1 for n in nodes if n.get("tier_zone") == "stretch_plus_one"),
        "defensibility_risk": sum(1 for n in nodes if n.get("tier_zone") == "defensibility_risk"),
    }
    evidence_summary = {
        "domain": str(audit.get("domain") or profile["domain"]),
        "summary": str(audit.get("summary") or ""),
        "zone_counts": zone_counts,
        "smells_found": len(profile.get("smells") or []),
        "git_fixes_found": len(profile.get("git_fixes") or []),
        "code_snippets_loaded": len(seed_code_ctx),
        "notes_imported": notes_imported,
        "web_used": web_used,
    }

    ws_data: dict[str, Any] = {
        "version": 3,
        "workspace_id": target_ws_id,
        "title": final_title,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "sessions_count": 0,
        "repo_path": clean_repo,
        "resume_summary": clean_resume[:3000],
        "target_jd": clean_jd[:2000],
        "evidence_map_summary": evidence_summary,
        "honesty_rules": [
            "严格区分『线上真实流量验证』『离线原型验证』与『+1级合理演进设计』。",
            "答完闭卷第一枪后再看破绽诊断与基于你原话锻造的 30 秒人话版。",
        ],
        "nodes": nodes,
        "jd_sprints": [],
        "blind_spots": [],
    }
    save_workspace(target_ws_id, ws_data)

    return {
        "workspace_id": target_ws_id,
        "workspace": ws_data,
        "summary": evidence_summary,
    }
