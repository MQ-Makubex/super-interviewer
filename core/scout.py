"""Two-step domain intelligence scout & SQLite bank graft engine (Q0 + Q5).

Step 1: Infer domain, current tier, +1 stretch tier, and sharp search queries
        from resume + read-only repo scan (with code-smell probes & git fixes).
Step 2: Retrieve fresh domain questions/postmortems via official CLI native
        web search (or ingest manually pasted notes with zero scraping),
        persist into SQLite (`core/db.py`), and graft them onto the candidate's
        real code/evidence as interactive drill nodes.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from core import db, ingestor, probes
from core.providers import ProviderError, call_structured_json
from core.storage import add_nodes_group, load_workspace

SCOUT_PROFILE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "domain": {"type": "string"},
        "current_tier": {"type": "string"},
        "stretch_tier": {"type": "string"},
        "search_queries": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "string"},
    },
    "required": ["domain", "current_tier", "stretch_tier", "search_queries", "summary"],
    "additionalProperties": False,
}

SCOUT_INTEL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "questions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "domain": {"type": "string"},
                    "tech_tags": {"type": "array", "items": {"type": "string"}},
                    "target_tier": {"type": "string"},
                    "question_stem": {"type": "string"},
                    "trap_point": {"type": "string"},
                    "production_cues": {"type": "array", "items": {"type": "string"}},
                },
                "required": [
                    "domain",
                    "tech_tags",
                    "target_tier",
                    "question_stem",
                    "trap_point",
                    "production_cues",
                ],
                "additionalProperties": False,
            },
        }
    },
    "required": ["questions"],
    "additionalProperties": False,
}

GRAFT_NODES_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "nodes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "anchors": {"type": "array", "items": {"type": "string"}},
                    "opening_question": {"type": "string"},
                    "tier_zone": {
                        "type": "string",
                        "enum": ["grounded", "stretch_plus_one", "overreach"],
                    },
                    "evidence_contract": {"type": "string"},
                    "escalation_ladder": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "tier": {"type": "string"},
                                "question": {"type": "string"},
                            },
                            "required": ["tier", "question"],
                            "additionalProperties": False,
                        },
                    },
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
                    "anchors",
                    "opening_question",
                    "tier_zone",
                    "evidence_contract",
                    "escalation_ladder",
                    "backfill_pack",
                ],
                "additionalProperties": False,
            },
        }
    },
    "required": ["nodes"],
    "additionalProperties": False,
}


def _heuristic_domain(text: str) -> str:
    low = text.lower()
    if any(k in low for k in ("yolo", "cv", "opencv", "pytorch", "cuda", "tensorrt", "onnx", "d-fine", "视觉", "验布", "检测")):
        return "工业视觉与边缘推理"
    if any(k in low for k in ("rag", "agent", "pgvector", "llm", "prompt", "langchain", "智能客服", "大模型")):
        return "企业级AI Agent与RAG"
    if any(k in low for k in ("order", "trade", "payment", "refund", "coupon", "电商", "支付", "对账", "订单", "清结算")):
        return "分布式电商与清结算"
    return "高并发Java微服务"


def preview_evidence(
    repo_path: str = "",
    resume_text: str = "",
    jd_text: str = "",
) -> dict[str, Any]:
    """Read-only Step 1 preview: scan repo structure, smells, git fixes, and infer domain."""
    repo_digest: dict[str, Any] | None = None
    smells: list[dict[str, Any]] = []
    git_fixes: list[dict[str, str]] = []

    if repo_path.strip():
        repo_digest = ingestor.scan_local_repo(repo_path.strip())
        smells = probes.scan_code_smells(repo_path.strip(), max_findings=12)
        git_fixes = probes.scan_git_fixes(repo_path.strip(), limit=8)

    corpus = " ".join(
        [
            resume_text,
            jd_text,
            repo_digest["repo_name"] if repo_digest else "",
            repo_digest["readme_excerpt"] if repo_digest else "",
            " ".join(f["path"] for f in (repo_digest or {}).get("core_files", [])),
            " ".join(s["rule_id"] for s in smells),
        ]
    )
    domain = _heuristic_domain(corpus)
    queries = [
        f"{domain} 高级 面试 深挖 追问 2025 2026",
        f"{domain} 生产事故 故障复盘 排查",
        f"{domain} 架构取舍 性能成本 面试题",
    ]
    return {
        "domain": domain,
        "current_tier": "Senior Engineer",
        "stretch_tier": "Tech Lead / Architect (+1级)",
        "search_queries": queries,
        "repo_digest": repo_digest,
        "smells": smells,
        "git_fixes": git_fixes,
    }


def _mock_scout_questions(profile: dict[str, Any]) -> list[dict[str, Any]]:
    domain = profile["domain"]
    return [
        {
            "domain": domain,
            "tech_tags": [domain, "生产排障", "边界取舍"],
            "target_tier": profile.get("stretch_tier", "Senior+"),
            "question_stem": f"在「{domain}」场景里，如果核心依赖突然抖动 10 倍延迟但没报错，你靠哪 3 个指标在 3 分钟内定位根因并止损？",
            "trap_point": "只会说『看日志/重启』，答不出 P99、队列深度、连接池打满与熔断降级联动。",
            "production_cues": ["指标：P95/P99、线程池队列水位、下游错误率", "踩坑：超时过大触发级联雪崩", "回滚：开关降级 + 限流保核心链路"],
        },
        {
            "domain": domain,
            "tech_tags": [domain, "幂等一致性", "+1级实战"],
            "target_tier": profile.get("stretch_tier", "Senior+"),
            "question_stem": f"针对「{domain}」核心状态变更，如果业务量明年翻 5 倍，你当前实现里哪一个环节会第一个爆？怎么提前灰度重构？",
            "trap_point": "泛谈『加机器/分库分表』，没有结合具体瓶颈指标和双写对账灰度方案。",
            "production_cues": ["指标：单表行数/TPS、CPU与显存峰值", "踩坑：直接停机迁数据或盲目上分布式事务", "回滚：影子流量压测 + 双写对账 + 一键切回开关"],
        },
    ]


def _default_ladder(title: str, anchor: str, fault_hook: str) -> list[dict[str, str]]:
    return [
        {"tier": "L1", "question": f"先讲业务边界：你在「{title}」里选当前方案（锚定 {anchor}），最核心放弃了什么替代方案？"},
        {"tier": "L2", "question": f"扣实现细节：{anchor} 的不变量或关键参数到底怎么定？写错了会出什么具体误差？"},
        {"tier": "L3", "question": f"注入故障：{fault_hook} 撞车发生时，你靠哪行护栏/补偿机制止损？"},
        {"tier": "L4", "question": "如果未来 12 个月流量/数据涨 10 倍，这里第一个扛不住的点是什么？你怎么灰度演进？"},
    ]


def _default_backfill(title: str, stretch_allowed: bool) -> dict[str, Any]:
    if not stretch_allowed:
        return {
            "framing": f"以当前真实已落地范围为边界陈述「{title}」，不额外拔高流量或角色。",
            "metrics": ["核心延迟/耗时基线", "错误率/误报率基线", "回归测试通过数"],
            "incident_script": "复盘自己真实踩过的一次本地/测试环境问题与定位路径。",
            "rollback_plan": "保留旧配置/旧权重/旧版本制品一键回退。",
        }
    return {
        "framing": f"允许 +1 级合理升级视角：把「{title}」按“端到端方案主导 + 准生产闭环”来讲（不虚构百亿流量）。",
        "metrics": ["核心链路 P95/P99 耗时与正常基线", "失败/异常率与告警阈值（如 >1% 触发）", "关键业务不变量日对账差异（目标=0）"],
        "incident_script": "准备 1 个符合工业常识的踩坑闭环：发布前影子/小流量观察到异常指标 → 定位根因 → 切回旧版止损 → 补回归门禁。",
        "rollback_plan": "特征开关灰度放量（5%→25%→100%），指标越线 2 分钟内自动或一键回滚。",
    }


def _mock_graft_nodes(
    profile: dict[str, Any],
    bank_questions: list[dict[str, Any]],
    allow_stretch: bool,
) -> list[dict[str, Any]]:
    smells = profile.get("smells") or []
    git_fixes = profile.get("git_fixes") or []
    nodes: list[dict[str, Any]] = []

    if smells:
        s0 = smells[0]
        nodes.append(
            {
                "title": f"源码软肋审讯：{s0['rule_id']} ({Path(s0['file']).name})",
                "anchors": [f"{s0['file']}:{s0['line']}", s0["rule_id"]],
                "opening_question": f"我扫到你代码 `{s0['file']}:{s0['line']}` 写了 `{s0['snippet'][:40]}`——{s0['interview_hook']} 面试官指着这行追问你怎么答？",
                "tier_zone": "grounded",
                "evidence_contract": f"源码实证 {s0['file']}:{s0['line']} ({s0['rule_id']})",
                "escalation_ladder": _default_ladder(s0["rule_id"], f"{s0['file']}:{s0['line']}", s0["interview_hook"]),
                "backfill_pack": _default_backfill(s0["rule_id"], False),
            }
        )

    if git_fixes:
        gf = git_fixes[0]
        nodes.append(
            {
                "title": f"排障考古：{gf['subject'][:26]}",
                "anchors": [f"commit {gf['commit']}", gf["date"]],
                "opening_question": f"看到你在 {gf['date']} 有条修复提交 `{gf['commit']} {gf['subject']}`——当时线上/测试现象怎么复现的？你排除了哪两个假根因？",
                "tier_zone": "grounded",
                "evidence_contract": f"Git 提交 {gf['commit']} ({gf['date']})",
                "escalation_ladder": _default_ladder("历史排障", f"commit {gf['commit']}", "同一类故障再次深夜复发"),
                "backfill_pack": _default_backfill("历史排障闭环", False),
            }
        )

    for idx, q in enumerate(bank_questions[:2]):
        is_stretch = allow_stretch and idx == 0
        zone = "stretch_plus_one" if is_stretch else "grounded"
        title_prefix = "+1级补课" if is_stretch else "行业真题嫁接"
        nodes.append(
            {
                "title": f"{title_prefix}：{q['question_stem'][:20]}…",
                "anchors": (q.get("tech_tags") or [q["domain"]])[:3] + [q["id"]],
                "opening_question": q["question_stem"],
                "tier_zone": zone,
                "evidence_contract": f"SQLite 母题 {q['id']} ({q['source_kind']})",
                "escalation_ladder": _default_ladder(q["domain"], ", ".join(q.get("tech_tags", [])[:2]) or "核心组件", q.get("trap_point") or "并发与失败边界"),
                "backfill_pack": _default_backfill(q["domain"], is_stretch),
            }
        )

    return nodes[:4]


def run_scout_pipeline(
    workspace_id: str | None,
    repo_path: str = "",
    resume_text: str = "",
    jd_text: str = "",
    provider_id: str = "mock",
    use_web_search: bool = True,
    allow_stretch: bool = True,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Full Q0+Q1+Q4+Q5 pipeline: scan -> infer -> web scout -> SQLite -> graft nodes."""
    target_db = db.init_db(workspace_id=workspace_id, db_path=db_path)
    profile = preview_evidence(repo_path=repo_path, resume_text=resume_text, jd_text=jd_text)

    if provider_id != "mock":
        try:
            inferred = call_structured_json(
                provider_id=provider_id,
                system_prompt="你是资深技术招聘情报官。基于简历、JD与代码扫描摘要，推断候选人细分行业、当前职级、+1级合理目标定位和 3 条高信噪比面经检索词（禁搜通用八股）。",
                user_prompt=(
                    f"简历摘要：{resume_text[:1800]}\n"
                    f"JD 摘要：{jd_text[:1200]}\n"
                    f"源码坏味道：{[s['rule_id'] + '@' + s['file'] for s in profile['smells'][:8]]}\n"
                    f"Git 排障：{profile['git_fixes'][:5]}"
                ),
                schema=SCOUT_PROFILE_SCHEMA,
                timeout_sec=60,
            )
            profile.update(
                {
                    "domain": inferred.get("domain") or profile["domain"],
                    "current_tier": inferred.get("current_tier") or profile["current_tier"],
                    "stretch_tier": inferred.get("stretch_tier") or profile["stretch_tier"],
                    "search_queries": inferred.get("search_queries") or profile["search_queries"],
                }
            )
        except ProviderError:
            pass

    # Step 2: web scout (or mock/fallback) -> persist to SQLite bank
    scouted_ids: list[str] = []
    web_used = False
    if provider_id == "mock":
        scout_items = _mock_scout_questions(profile)
        scouted_ids = db.upsert_questions(
            scout_items, source_kind="web_scout", workspace_id=workspace_id, db_path=target_db
        )
    elif use_web_search:
        try:
            res = call_structured_json(
                provider_id=provider_id,
                system_prompt=(
                    "你是行业面试情报侦察员。请搜索该细分领域近半年高频深水区面试真题与真实生产事故复盘"
                    "（严禁输出『HashMap原理』这类通用八股），提炼 4 道带『测谎点 trap_point』和『生产指标/回滚 cues』的母题。"
                ),
                user_prompt=f"目标行业：{profile['domain']}\n目标职级：{profile['stretch_tier']}\n检索词：{profile['search_queries']}",
                schema=SCOUT_INTEL_SCHEMA,
                timeout_sec=90,
                enable_web_search=True,
            )
            scouted_ids = db.upsert_questions(
                res.get("questions", [])[:6],
                source_kind="web_scout",
                workspace_id=workspace_id,
                db_path=target_db,
            )
            web_used = True
        except ProviderError:
            web_used = False

    # Pull non-blacklisted mother questions from SQLite (starred first)
    bank_questions = db.list_questions(
        workspace_id=workspace_id, domain=profile["domain"], limit=6, db_path=target_db
    )
    if not bank_questions:
        bank_questions = db.list_questions(workspace_id=workspace_id, limit=6, db_path=target_db)

    # Step 3: graft onto candidate's real code + smells + +1 stretch coaching pack
    if provider_id == "mock":
        raw_nodes = _mock_graft_nodes(profile, bank_questions, allow_stretch=allow_stretch)
    else:
        stretch_rule = (
            "允许将 1-2 个『有底座但缺大流量/全生产闭环』的节点标为 stretch_plus_one，并提供完整 backfill_pack（推荐+1级口径、3个监控指标与合理数值、踩坑剧本、灰度回滚）；绝不允许跨两级无依据造假。"
            if allow_stretch
            else "所有节点严格限定 grounded 实绩边界。"
        )
        res = call_structured_json(
            provider_id=provider_id,
            system_prompt=(
                "你是顶级技术面试命题官。将外部 SQLite 行业母题嫁接到候选人真实源码/坏味道/Git 排障历史之上，"
                "生成 4 个带 L1-L4 四阶追问树的锐利关卡。opening_question 必须是 45 字以内、具体场景化的单句刁钻提问。"
                f"\n{stretch_rule}"
            ),
            user_prompt=(
                f"行业与职级：{profile['domain']} ({profile['current_tier']} → {profile['stretch_tier']})\n"
                f"源码坏味道：{json.dumps(profile['smells'][:8], ensure_ascii=False)}\n"
                f"Git 排障：{json.dumps(profile['git_fixes'][:5], ensure_ascii=False)}\n"
                f"SQLite 行业母题：{json.dumps(bank_questions[:4], ensure_ascii=False)}\n"
                f"简历摘要：{resume_text[:1500]}"
            ),
            schema=GRAFT_NODES_SCHEMA,
            timeout_sec=110,
        )
        raw_nodes = res.get("nodes", [])[:5]

    prepared_nodes = [ingestor._attach_default_spec(n) for n in raw_nodes]
    created_ids = add_nodes_group(
        workspace_id=workspace_id,
        track="JD" if jd_text.strip() else "REPO",
        sprint_title=f"侦察建关：{profile['domain']}",
        raw_nodes=prepared_nodes,
    )
    for q in bank_questions[:4]:
        db.increment_hit(q["id"], workspace_id=workspace_id, db_path=target_db)

    return {
        "profile": {
            "domain": profile["domain"],
            "current_tier": profile["current_tier"],
            "stretch_tier": profile["stretch_tier"],
            "search_queries": profile["search_queries"],
            "smells_count": len(profile["smells"]),
            "git_fixes_count": len(profile["git_fixes"]),
            "web_used": web_used,
        },
        "smells": profile["smells"],
        "git_fixes": profile["git_fixes"],
        "scouted_question_ids": scouted_ids,
        "created_ids": created_ids,
        "bank_stats": db.get_bank_stats(workspace_id=workspace_id, db_path=target_db),
    }


def ingest_pasted_notes(
    workspace_id: str | None,
    raw_notes: str,
    domain: str = "",
    provider_id: str = "mock",
    graft_to_workspace: bool = False,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Legal, zero-scraping ingestion of user-pasted interview notes into SQLite."""
    text = raw_notes.strip()
    if not text:
        raise ValueError("请先粘贴外部面经或真题原文")
    target_db = db.init_db(workspace_id=workspace_id, db_path=db_path)
    inferred_domain = domain.strip() or _heuristic_domain(text)

    if provider_id == "mock":
        lines = [ln.strip(" -*•\t0123456789.、）)") for ln in text.splitlines() if len(ln.strip()) >= 8]
        items = [
            {
                "domain": inferred_domain,
                "tech_tags": [inferred_domain, "外部面经"],
                "target_tier": "Senior+",
                "question_stem": ln[:180],
                "trap_point": "需用具体类名、并发/失败兜底与合理量化指标支撑。",
                "production_cues": ["指标：耗时与错误率基线", "兜底：幂等重试与回滚方案"],
            }
            for ln in (lines[:6] or [text[:180]])
        ]
    else:
        res = call_structured_json(
            provider_id=provider_id,
            system_prompt="你是面经提炼官。从用户粘贴的原始面经中过滤寒暄废话，提炼出 1-8 道高含金量深水区母题（带测谎点 trap_point 与生产指标/兜底 cues）。",
            user_prompt=f"默认行业：{inferred_domain}\n面经原文：\n{text[:4000]}",
            schema=SCOUT_INTEL_SCHEMA,
            timeout_sec=75,
        )
        items = res.get("questions", [])[:8]

    inserted_ids = db.upsert_questions(
        items, source_kind="manual_paste", workspace_id=workspace_id, db_path=target_db
    )
    created_node_ids: list[str] = []
    if graft_to_workspace and items:
        raw_nodes = []
        for it in items[:3]:
            raw_nodes.append(
                ingestor._attach_default_spec(
                    {
                        "title": f"真题：{it['question_stem'][:22]}",
                        "anchors": (it.get("tech_tags") or [inferred_domain])[:3],
                        "opening_question": it["question_stem"],
                        "tier_zone": "stretch_plus_one",
                        "evidence_contract": f"手动导入面经 ({inferred_domain})",
                        "escalation_ladder": _default_ladder(inferred_domain, it["question_stem"][:14], it.get("trap_point", "失败边界")),
                        "backfill_pack": _default_backfill(it["question_stem"][:16], True),
                    }
                )
            )
        created_node_ids = add_nodes_group(
            workspace_id=workspace_id,
            track="JD",
            sprint_title=f"面经导入：{inferred_domain}",
            raw_nodes=raw_nodes,
        )
    return {
        "inserted_ids": inserted_ids,
        "parsed_count": len(items),
        "created_node_ids": created_node_ids,
        "bank_stats": db.get_bank_stats(workspace_id=workspace_id, db_path=target_db),
    }


def graft_question_to_workspace(
    workspace_id: str | None,
    qid: str,
    allow_stretch: bool = True,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Turn a single SQLite mother question into a live drill node."""
    q = db.get_question(qid, workspace_id=workspace_id, db_path=db_path)
    if q is None:
        raise KeyError(f"未找到母题：{qid}")
    db.increment_hit(qid, workspace_id=workspace_id, db_path=db_path)
    ws = load_workspace(workspace_id)
    node = ingestor._attach_default_spec(
        {
            "title": f"母题：{q['question_stem'][:20]}…",
            "anchors": (q.get("tech_tags") or [q["domain"]])[:3] + [q["id"]],
            "opening_question": q["question_stem"],
            "tier_zone": "stretch_plus_one" if allow_stretch else "grounded",
            "evidence_contract": f"SQLite 母题 {q['id']} ({q['source_kind']})",
            "escalation_ladder": _default_ladder(q["domain"], ", ".join(q.get("tech_tags", [])[:2]) or q["domain"], q.get("trap_point") or "并发与失败边界"),
            "backfill_pack": {
                "framing": f"关联自身项目经验 + 补齐「{q['domain']}」生产级视角（目标：{q['target_tier']}）。",
                "metrics": q.get("production_cues") or _default_backfill(q["domain"], True)["metrics"],
                "incident_script": f"围绕核心测谎点准备排障剧本：{q.get('trap_point') or '异常指标触发后定位并止损'}",
                "rollback_plan": "保留旧版本/旧权重与开关降级方案，越线 2 分钟内一键回退。",
            },
        }
    )
    created_ids = add_nodes_group(
        workspace_id=workspace_id,
        track="JD",
        sprint_title=f"题库嫁接：{q['domain']}",
        raw_nodes=[node],
    )
    return {"created_ids": created_ids, "node_count": len(ws.get("nodes", [])) + len(created_ids)}
