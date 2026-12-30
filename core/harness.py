"""Dual-role Socratic interview harness V0.2 (Prober + Shadow Judge).

Upgrades for 100x question sharpness & +1 tier stretch coaching:
- Q2: Pre-compiled 4-tier escalation ladder (L1 Boundary -> L2 Math -> L3 Fault -> L4 10x).
- Q3: 12-pattern anti-buzzword interceptor injecting mandatory drill-down traps.
- Q5: Pragmatic +1 tier stretch framing & backfill teaching mode (`teach_backfill`).
- Q6: 4 switchable interviewer persona lenses (`architect`, `high_qps`, `ai_lead`, `cto_roi`).
- Q7: Generate-Critique-Select 3-to-1 question sharpness gate filtering weak prompts.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from core.code_reader import fetch_jit_code_evidence
from core.providers import call_structured_json
from core.storage import LEVEL_LABELS, get_active_sub_question, get_node, load_workspace, save_workspace

REVEAL_TRIGGERS = ("不理解", "直接点透", "提示", "不会", "卡住了", "跳过", "过")

PERSONA_LENSES: dict[str, dict[str, str]] = {
    "architect": {
        "label": "稳健外企架构师（边界/合规/可测）",
        "prompt": "你是注重工程质量、测试边界、合规许可与可回滚交付的稳健架构师；追问聚焦职责拆分、数据一致性不变量与灰度回滚。",
    },
    "high_qps": {
        "label": "高并发一线主管（锁/SLO/慢SQL）",
        "prompt": "你是天天扛线上大促的后端技术主管；专门盯并发竞态、锁过期、连接池打满、慢 SQL 索引与 P99 尾延迟。",
    },
    "ai_lead": {
        "label": "AI 落地负责人（显存/脏标/工具鉴权）",
        "prompt": "你是务实的工业/企业 AI 工程负责人；专门追问显存预算、单图延迟、脏标签归因、误报漏检取舍及 Tool Calling 零信任鉴权。",
    },
    "cto_roi": {
        "label": "CTO 终面（成本账/业务ROI/取舍）",
        "prompt": "你是看重投入产出比的技术总监/CTO；不抠背诵细节，专问『为什么花这笔算力/人力做这个』『不这么干损失多少』『什么时候该重构或止损』。",
    },
}

BUZZWORD_TRAPS: list[tuple[str, tuple[str, ...], str]] = [
    ("分布式锁", ("过期", "续期", "watchdog", "fencing", "红锁", "redis挂"), "你提了『分布式锁』——追问：锁过期业务没跑完怎么防两个线程同时改数据？"),
    ("幂等", ("唯一", "主键", "流水", "token", "idempotency", "状态条件"), "你提了『幂等』——别空喊名词，具体靠哪张表的哪个唯一约束或键拦截重放？"),
    ("双删", ("失败", "重试", "canal", "binlog", "ttl", "异步"), "你提了『延迟双删』——追问：第二次删除失败或主从延迟超了延迟时间怎么办？"),
    ("最终一致", ("对账", "补偿", "outbox", "dlq", "死信", "扫描"), "你提了『最终一致』——追问：万一消息真丢了，靠哪个任务多久发现并修平？"),
    ("高可用", ("单点", "副本", "切换", "演练", "slo", "探针"), "你提了『高可用』——追问：当前最薄弱的单点组件挂了，RTO/RPO 实际是多少？"),
    ("熔断", ("阈值", "半开", "降级", "隔离", "超时"), "你提了『熔断』——追问：触发熔断后用户看到什么兜底结果？怎么判断恢复放量？"),
    ("分库分表", ("路由", "分片键", "跨分片", "行数", "归档", "扩容"), "你提了『分库分表』——追问：按单表多大才真的必须拆？拆完跨商家/跨时间查怎么办？"),
    ("消息队列", ("ack", "confirm", "积压", "乱序", "死信", "重投"), "你提了『消息队列』——追问：消费端重投、乱序或积压暴增 10 倍时怎么稳住？"),
    ("缓存", ("穿透", "击穿", "雪崩", "权威", "漂移", "驱逐"), "你提了『缓存』——追问：缓存与 DB 谁是权威数据源？缓存突然失效或漂移怎么恢复？"),
    ("大模型", ("幻觉", "拒答", "超时", "429", "评估", "成本", "token"), "你提了『大模型/Agent』——追问：模型胡编、429 限流或烧穿预算时怎么硬兜底？"),
    ("准确率", ("测试集", "未见", "误报", "漏检", "清洗", "基线"), "你提了『准确率』——追问：是在未见留出集上测的吗？误报率压低牺牲了多少漏检？"),
    ("状态机", ("where", "条件更新", "非法跃迁", "并发", "乐观锁"), "你提了『状态机』——追问：怎么在 SQL/代码层严禁跳状态或旧快照回退覆写？"),
]

TURN_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "ack": {"type": "string"},
        "candidate_questions": {"type": "array", "items": {"type": "string"}},
        "next_question": {"type": "string"},
        "reveal_explanation": {"type": "string"},
        "rubric": {
            "type": "object",
            "properties": {
                "principle_ok": {"type": "boolean"},
                "evidence_ok": {"type": "boolean"},
                "fallback_ok": {"type": "boolean"},
                "honesty_ok": {"type": "boolean"},
            },
            "required": ["principle_ok", "evidence_ok", "fallback_ok", "honesty_ok"],
            "additionalProperties": False,
        },
        "honesty_warning": {"type": "string"},
        "blind_spot_detected": {"type": "string"},
        "flaw_diagnosis": {"type": "string"},
        "your_voice_oral_script": {"type": "string"},
        "after_skeleton": {"type": "array", "items": {"type": "string"}},
        "estimated_score": {"type": "integer"},
    },
    "required": [
        "ack",
        "candidate_questions",
        "next_question",
        "reveal_explanation",
        "rubric",
        "honesty_warning",
        "blind_spot_detected",
        "flaw_diagnosis",
        "your_voice_oral_script",
        "after_skeleton",
        "estimated_score",
    ],
    "additionalProperties": False,
}

SYSTEM_PROMPT = """你同时扮演两个内部角色：
1) 前台追问官（Prober）：严格遵守苏格拉底教学法，每次只抛 1 个极简、具体、带场景锚点的短问（≤ 50 字），绝不堆砌多问、绝不问『请介绍一下XX原理』这种通用八股废题。
2) 后台影子判卷官（Shadow Judge）：冷酷核查四项硬清单——
   - principle_ok：是否说透了业务问题与核心机制（不是背虚词）
   - evidence_ok：是否锚定了真实类名、表结构、代码行号或量化指标
   - fallback_ok：是否说清了并发/异常/失败/尾差/溢出兜底与方案代价
   - honesty_ok：区分两档——
     * 严厉拦截『跨两级无根基悬空造假』（如离谱假数字且毫无机制支撑）→ honesty_ok=false，并在 honesty_warning 给出安全的 +1 级替代口径。
     * 明确允许并支持『+1 级适度包装』（节点为 stretch_plus_one 时）：只要候选人补齐了合理的监控指标、异常踩坑闭环与符合工业常识的量级数字，honesty_ok=true！

手术刀式改写（Surgical Your-Voice Forging）硬要求：
- flaw_diagnosis：用 1 句狠话指出候选人原话里最致命的漏洞/缺失证据/错位假设（若 >=82 分四灯全亮，直接说明为什么这版答案抗住了 Bar Raiser 审讯）。
- your_voice_oral_script：必须『基于候选人自己的原话和语气』改写出 80-160 字的 30 秒上场人话版！保留他说对的表达，修掉错误前提，把实时源码片段里的真实文件名/行号/类名或关键指标焊进去，结尾补 1 句故障兜底。严禁写成 AI 教科书公文腔！

Generate-Critique-Select 硬要求：
- 必须先在 candidate_questions 中起草 3 个不同切口的候选单句追问，再把最具体刁钻、最像真总监提问的那 1 句放入 next_question。
- 若 force_reveal 为 true 或 teach_backfill 为 true，必须在 reveal_explanation 用 3-5 行大白话彻底点透（若是 teach_backfill，重点讲清 +1 级包装必查的 3 个生产体感：监控指标、踩坑排查、灰度回滚），并在 after_skeleton 给出 3 条通关锚点。
- 否则 reveal_explanation 必须为空字符串 ""。
- estimated_score 为 0 到 100 的整数，真实克制，不讨好放水。"""


def list_personas() -> list[dict[str, str]]:
    return [{"id": k, "label": v["label"]} for k, v in PERSONA_LENSES.items()]


def detect_buzzword_traps(answer: str) -> list[dict[str, str]]:
    """Q3: Catch architectural buzzwords dropped without concrete guardrails."""
    text = (answer or "").strip()
    low = text.lower()
    triggered: list[dict[str, str]] = []
    for buzz, required_cues, probe_q in BUZZWORD_TRAPS:
        if buzz.lower() in low and not any(cue.lower() in low for cue in required_cues):
            triggered.append({"buzzword": buzz, "probe_question": probe_q})
    return triggered[:2]


def score_question_sharpness(q: str) -> int:
    """Q7: Deterministic rubric scoring a candidate interview question."""
    text = (q or "").strip()
    if not text:
        return -100
    score = 50
    # Reject vague textbook openers
    if re.search(r"(?:请介绍一下|谈谈你对|什么是|简述一下|你知道.+吗)", text):
        score -= 35
    # Penalize multi-question walls
    if text.count("？") + text.count("?") >= 3:
        score -= 25
    elif len(text) > 78:
        score -= 18
    # Penalize pure yes/no closed questions
    if re.search(r"(?:是不是|对不对|行不行|能不能)[^？?]*[？?]?$", text) and "为什么" not in text and "怎么" not in text:
        score -= 20
    # Reward concrete scenario triggers
    for kw in ("并发", "超时", "回滚", "宕机", "丢", "重投", "尾差", "溢出", "误报", "越权", "10倍", "5倍", "指标", "怎么", "哪行", "代价", "为什么"):
        if kw in text:
            score += 6
    if 16 <= len(text) <= 58:
        score += 12
    return score


def select_sharpest_question(primary: str, candidates: list[str] | None) -> str:
    """Q7: Pick the highest-scoring single question from model drafts."""
    pool = [primary.strip()] if (primary or "").strip() else []
    for c in candidates or []:
        cs = str(c).strip()
        if cs and cs not in pool:
            pool.append(cs)
    if not pool:
        return "接着追问 1 句：如果这一步并发撞车或下游超时，你靠什么机制兜住？"
    return max(pool, key=score_question_sharpness)


def compute_next_level(
    prev_level: int,
    rubric: dict[str, bool],
    is_oral_final: bool,
) -> int:
    core_passed = sum(
        1 for k in ("principle_ok", "evidence_ok", "fallback_ok") if bool(rubric.get(k))
    )
    honesty_ok = bool(rubric.get("honesty_ok", True))

    if core_passed <= 1:
        cap = 1
    elif core_passed == 2:
        cap = 2
    else:
        cap = 3 if honesty_ok else 2

    if is_oral_final and core_passed == 3 and honesty_ok and prev_level >= 3:
        return max(prev_level, 4)

    if core_passed == 3 and honesty_ok and prev_level >= 4:
        return prev_level

    return max(prev_level, cap) if prev_level < 3 else (min(prev_level, 3) if not honesty_ok else prev_level)


def should_force_reveal(user_answer: str, explicit_reveal: bool, stuck_turns: int) -> bool:
    if explicit_reveal:
        return True
    cleaned = user_answer.strip()
    if any(cleaned == t or (len(cleaned) <= 10 and t in cleaned) for t in REVEAL_TRIGGERS):
        return True
    return stuck_turns >= 3


def _mock_evaluate(
    node: dict[str, Any],
    user_answer: str,
    force_reveal: bool,
    is_oral_final: bool,
    teach_backfill: bool,
    buzz_traps: list[dict[str, str]],
    ladder_step: int,
    active_sq: dict[str, Any] | None = None,
    jit_snippets: list[dict[str, Any]] | None = None,
    lang: str = "zh",
) -> dict[str, Any]:
    """Deterministic zero-cost offline evaluator supporting Q2/Q3/Q5/Q7 & V0.3/V0.4."""
    prev_rubric = node.get("rubric") or {}
    text = user_answer.strip()
    anchors = node.get("anchors") or []
    ladder = node.get("escalation_ladder") or []
    pack = node.get("backfill_pack") or {}
    is_en = str(lang or "zh").lower() == "en"
    code_ref = (
        f"{jit_snippets[0]['file']}:{jit_snippets[0]['start_line']}"
        if jit_snippets
        else (anchors[0] if anchors else node["title"])
    )

    if is_en and not teach_backfill and not force_reveal:
        p_ok = bool(prev_rubric.get("principle_ok")) or len(text) >= 12
        e_ok = bool(prev_rubric.get("evidence_ok")) or any(
            k in text.lower() for k in ("sql", "redis", "lua", "mq", "lock", "p99", "p95", "ms", "%", "table", "unique", "file", "service")
        ) or any(a.lower().split()[0].split(":")[0] in text.lower() for a in anchors if a) or len(text) >= 48
        f_ok = bool(prev_rubric.get("fallback_ok")) or any(
            k in text.lower() for k in ("retry", "rollback", "alert", "idempoten", "fallback", "timeout", "unique", "condition", "circuit", "monitor", "reconcil", "兜底", "回滚", "幂等", "重试", "监控")
        )
        score = 32 + (20 if p_ok else 0) + (20 if e_ok else 0) + (18 if f_ok else 0)
        if p_ok and e_ok and f_ok and len(text) >= 40:
            score = max(score, 86)
        flaw_en = (
            f"Solid! You covered the problem, concrete proof ({code_ref}), and failure handling in plain English."
            if (p_ok and e_ok and f_ok and score >= 82)
            else (
                f"Good idea, but add concrete proof like {code_ref} or a real metric."
                if not e_ok
                else "Add what happens when it fails: timeout, duplicate request, or rollback."
            )
        )
        script_en = (
            f"To keep this safe, we guard {code_ref} with an explicit check and a unique key. "
            "If the downstream call times out or retries, we do not double-write. "
            "We watch P99 latency and error alerts, and roll back via a switch if needed."
        )
        next_en = (
            "Good answer. Now say it once more in 3 short sentences: what breaks, how we stop it, and what metric alerts you."
            if not (p_ok and e_ok and f_ok)
            else "Clear and direct! What breaks first if traffic grows 10x overnight?"
        )
        return {
            "ack": "Got it (offline Simple English mode — rough grammar is fine, logic comes first).",
            "candidate_questions": [next_en],
            "next_question": next_en,
            "reveal_explanation": "",
            "rubric": {
                "principle_ok": p_ok,
                "evidence_ok": e_ok,
                "fallback_ok": f_ok,
                "honesty_ok": True,
            },
            "honesty_warning": "",
            "blind_spot_detected": "" if len(text) >= 24 else f"EN answer too short on {node['title']}",
            "flaw_diagnosis": flaw_en,
            "your_voice_oral_script": script_en,
            "after_skeleton": [
                f"Problem first: what fails around {code_ref}",
                "Guardrail: unique key / conditional update / clear boundary",
                "Fallback: alert metric + safe retry or 2-min rollback",
            ],
            "estimated_score": min(92, score),
        }

    if is_en and force_reveal:
        return {
            "ack": "No worries — here is the simple spoken English version (offline mode).",
            "candidate_questions": ["Say back in 2 short sentences: what fails first and how do you protect it?"],
            "next_question": "Say back in 2 short sentences: what fails first and how do you protect it?",
            "reveal_explanation": (
                f"1. State the risk around {code_ref}.\n"
                "2. Show the concrete guard (unique key, conditional SQL update, or timeout).\n"
                "3. Close with your alert metric and rollback plan."
            ),
            "rubric": {
                "principle_ok": bool(prev_rubric.get("principle_ok")),
                "evidence_ok": bool(prev_rubric.get("evidence_ok")),
                "fallback_ok": bool(prev_rubric.get("fallback_ok")),
                "honesty_ok": True,
            },
            "honesty_warning": "",
            "blind_spot_detected": f"Revealed EN version on {node['title']}",
            "flaw_diagnosis": "Use short active sentences instead of translating long Chinese clauses.",
            "your_voice_oral_script": (
                f"We handle this right at {code_ref}. First we block invalid state changes with a clear guard. "
                "If a dependency fails, we stop retrying blindly, alert on error rate, and roll back cleanly."
            ),
            "after_skeleton": [
                f"Anchor: {code_ref}",
                "Guard: explicit check or atomic update",
                "Fallback: alert + safe rollback",
            ],
            "estimated_score": max(35, int(node.get("after_score") or 35)),
        }

    if teach_backfill:
        metrics = "；".join(pack.get("metrics") or ["P95 延迟基线", "错误率 >1% 告警", "关键状态日对账差异=0"])
        framing = pack.get("framing") or f"允许在「{node['title']}」上做 +1 级合理升级表达。"
        incident = pack.get("incident_script") or "准备 1 次小流量异常指标定位与回滚闭环。"
        rollback = pack.get("rollback_plan") or "特征开关灰度，越线 2 分钟一键回退。"
        return {
            "ack": "已进入「🟡 +1 级适度包装补课模式」：先教你填实这 30% 的生产体感，再测谎防穿帮。",
            "candidate_questions": [
                "用你自己的大白话回我：如果面试官突然问你上线时监控盯哪 2 个指标，你怎么接？",
                "简述一下这段包装方案里最核心的回滚动作。",
            ],
            "next_question": "用你自己的大白话回我：如果面试官突然问你上线时监控盯哪 2 个指标、越线怎么回滚，你怎么接？",
            "reveal_explanation": (
                f"1. 推荐 +1 级口径：{framing}\n"
                f"2. 必考监控与数字：{metrics}\n"
                f"3. 踩坑与回滚剧本：{incident} → {rollback}"
            ),
            "rubric": {
                "principle_ok": bool(prev_rubric.get("principle_ok")),
                "evidence_ok": bool(prev_rubric.get("evidence_ok")),
                "fallback_ok": bool(prev_rubric.get("fallback_ok")),
                "honesty_ok": True,
            },
            "honesty_warning": "",
            "blind_spot_detected": "",
            "flaw_diagnosis": "口径已补齐，接下来闭卷复述一遍监控指标与回滚动作即可固化。",
            "your_voice_oral_script": f"这块我按 {code_ref} 的底盘来扛：{framing[:50]} 线上盯 {metrics[:40]}，越线 2 分钟开关回滚。",
            "after_skeleton": [
                f"口径定位：{framing[:60]}",
                f"监控指标：{metrics[:60]}",
                f"回滚兜底：{rollback[:60]}",
            ],
            "estimated_score": max(45, int(node.get("after_score") or 45)),
        }

    if is_oral_final and len(text) >= 20:
        return {
            "ack": "串讲节奏稳，业务痛点、真实依据、监控兜底都落到位了！（离线演示评估）",
            "candidate_questions": ["恭喜本关达标可上场！可以切换下一关继续练。"],
            "next_question": "恭喜本关达标可上场！你可以切去右侧「蜕变战果卡」对比前后差距，或挑下一关继续练。",
            "reveal_explanation": "",
            "rubric": {
                "principle_ok": True,
                "evidence_ok": True,
                "fallback_ok": True,
                "honesty_ok": True,
            },
            "honesty_warning": "",
            "blind_spot_detected": "",
            "flaw_diagnosis": "逻辑、代码锚点与兜底三条线都落稳了，已达到可上场脱稿水平。",
            "your_voice_oral_script": (
                f"保留你的原话节奏：{text[:55]} —— 收口再钉一句：{code_ref} 兜底和监控告警越线回滚。"
            ),
            "after_skeleton": node.get("after_skeleton")
            or [
                f"1. 痛点与边界：{node['title']} 核心要守住业务不变量",
                f"2. 关键证据：带出 {' / '.join(anchors[:2]) or '核心类名与量化指标'}",
                "3. 兜底取舍：讲清并发/失败补偿、监控指标与回滚方案",
            ],
            "estimated_score": 88,
        }

    if force_reveal:
        ref_excerpt = ""
        if active_sq:
            oral_txt = str(active_sq.get("oral_script") or "").strip()
            raw_ref = str(active_sq.get("reference_answer") or "").strip().replace("\n\n", "\n")
            if oral_txt:
                ref_excerpt += f"\n\n🗣️ 30秒上场人话版：\n{oral_txt}"
            if raw_ref:
                ref_excerpt += f"\n\n📖 手册参考要点：\n{raw_ref[:360]}" + ("…" if len(raw_ref) > 360 else "")
        return {
            "ack": "卡住很正常，切入逃生门给你用大白话直接点透（离线演示模式）。",
            "candidate_questions": ["用你自己的话回我 1 句：这里最容易翻车的那一个点是什么、靠什么兜住？"],
            "next_question": "用你自己的话回我 1 句：这里最容易翻车的那一个点是什么、靠什么兜住？",
            "reveal_explanation": (
                f"1. 先抓核心：{node['title']} 不是为了堆名词，而是守住业务底线。\n"
                f"2. 锚定证据：面的时候把 {'、'.join(anchors[:3]) or '核心实现与数据'} 带出来。\n"
                "3. 兜底铁律：别只讲正常路径——主动补上并发冲突、异常重试、监控指标或回滚手段。"
                f"{ref_excerpt}"
            ),
            "rubric": {
                "principle_ok": bool(prev_rubric.get("principle_ok")),
                "evidence_ok": bool(prev_rubric.get("evidence_ok")),
                "fallback_ok": bool(prev_rubric.get("fallback_ok")),
                "honesty_ok": True,
            },
            "honesty_warning": "",
            "blind_spot_detected": f"在「{node['title']}」触发点透，需用大白话复述加固",
            "flaw_diagnosis": "本轮触发了点透，说明这里还没形成条件反射；先把下面 3 句大白话念顺再重答。",
            "your_voice_oral_script": (
                str((active_sq or {}).get("oral_script") or "").strip()
                or f"核心就三句：{node['title']} 先防最痛的事故；落实到代码/指标看 {code_ref}；出故障靠幂等重试 + 开关回滚兜住。"
            ),
            "after_skeleton": [
                f"先讲痛点：{node['title']} 最怕出什么业务事故",
                f"再亮证据：直接报 {' / '.join(anchors[:2]) or '关键类或指标'}",
                "最后兜底：讲清异常恢复与回滚预案",
            ],
            "estimated_score": max(35, int(node.get("after_score") or 35)),
        }

    if buzz_traps:
        trap = buzz_traps[0]
        return {
            "ack": f"抓到一个常见黑话「{trap['buzzword']}」，面试官听到这个词一定会继续往下捅。",
            "candidate_questions": [trap["probe_question"]],
            "next_question": trap["probe_question"],
            "reveal_explanation": "",
            "rubric": {
                "principle_ok": True,
                "evidence_ok": bool(prev_rubric.get("evidence_ok")),
                "fallback_ok": bool(prev_rubric.get("fallback_ok")),
                "honesty_ok": True,
            },
            "honesty_warning": "",
            "blind_spot_detected": f"提到「{trap['buzzword']}」但缺边界/失败兜底细节",
            "flaw_diagnosis": f"原话扔出了黑话「{trap['buzzword']}」，但没紧跟它失败了怎么办。",
            "your_voice_oral_script": f"沿着你说的「{text[:38]}」，后面别停，直接补一句：{trap['probe_question'][:42]} —— 落地靠 {code_ref} 与监控回滚兜底。",
            "after_skeleton": node.get("after_skeleton")
            or [f"提到「{trap['buzzword']}」时，必须紧跟它的失效场景与兜底动作"],
            "estimated_score": 55,
        }

    anchor_hit = any(a.lower().split()[0].split(":")[0] in text.lower() for a in anchors if a) or any(
        kw in text.lower() for kw in ("sql", "redis", "lua", "mq", "feign", "order", "trade", "py", "java", "line", "p95", "p99", "%", "ms", "gb")
    )
    p_ok = bool(prev_rubric.get("principle_ok")) or len(text) >= 12
    e_ok = bool(prev_rubric.get("evidence_ok")) or anchor_hit or len(text) >= 48
    f_ok = bool(prev_rubric.get("fallback_ok")) or any(
        kw in text for kw in ("兜底", "幂等", "补偿", "尾差", "回滚", "重试", "锁", "条件更新", "fp32", "阈值", "监控", "告警", "灰度", "熔断", "限流", "对账", "隔离", "降级")
    )
    score = 32 + (20 if p_ok else 0) + (20 if e_ok else 0) + (18 if f_ok else 0)
    if p_ok and e_ok and f_ok and len(text) >= 40:
        score = max(score, 86)

    if p_ok and e_ok and f_ok and score >= 82:
        flaw_diag = f"过关！原话兼顾了业务痛点、真实锚点（{code_ref}）与故障兜底，抗住了 Bar Raiser 首轮审讯。"
    elif not e_ok:
        flaw_diag = f"原话大方向没错，但缺硬证据——没点出 {code_ref} 或具体数字指标，面试官会觉得在背概念。"
    elif not f_ok:
        flaw_diag = "只讲了正常顺风路径，漏了并发撞车、下游超时或越线回滚怎么兜底。"
    else:
        flaw_diag = "开头略虚，建议第一句直接亮结论和最怕翻车的业务事故。"

    my_seed = text[:42].rstrip("，。； ") or "这块核心设计"
    forged_script = (
        f"沿用你原话的切口：『{my_seed}』——顺手把证据焊实到 {code_ref}，"
        "最后补一句：真遇并发撞车或下游超时，靠幂等/条件更新/开关回滚兜住并盯告警指标。"
    )

    ladder_q = ""
    if ladder and ladder_step < len(ladder):
        ladder_q = str(ladder[ladder_step].get("question") or "")

    if p_ok and e_ok and f_ok:
        next_q = "三项逻辑都通了！点下方「🎙️ 60s 开口录音」或用 3-4 句大白话脱稿串讲一遍，直接点亮 Lv.4 可上场。"
        ack = "这下切中要害了（离线演示评估）。"
    elif ladder_q:
        next_q = ladder_q
        ack = "方向靠谱，我们按阶梯再深挖一层（离线演示评估）。"
    elif not e_ok:
        next_q = f"方向对了，但面试官会觉得太虚——能把代码/数据锚点（比如 {anchors[0] if anchors else '真实指标或类名'}）塞进来再说 1 句吗？"
        ack = "思路大方向没毛病（离线演示评估）。"
    else:
        next_q = "接着追问 1 句：如果高并发撞车、消息丢了或指标跑偏了，你靠什么机制兜底？"
        ack = "证据意识挺稳（离线演示评估）。"

    return {
        "ack": ack,
        "candidate_questions": [next_q],
        "next_question": next_q,
        "reveal_explanation": "",
        "rubric": {
            "principle_ok": p_ok,
            "evidence_ok": e_ok,
            "fallback_ok": f_ok,
            "honesty_ok": True,
        },
        "honesty_warning": "",
        "blind_spot_detected": "" if len(text) >= 24 else f"回答偏短，需补齐「{node['title']}」的因果与证据链",
        "flaw_diagnosis": flaw_diag,
        "your_voice_oral_script": forged_script,
        "after_skeleton": [
            f"核心锚点：{' / '.join(anchors[:2]) or node['title']}",
            "失败兜底：把并发冲突 / 异常回滚 / 监控告警讲明白",
            "合理边界：实绩底盘扎实，+1 级包装细节可自圆其说",
        ],
        "estimated_score": min(92, score),
    }


def run_drill_turn(
    workspace_id: str | None,
    node_id: str,
    user_answer: str,
    provider_id: str = "mock",
    explicit_reveal: bool = False,
    is_oral_final: bool = False,
    teach_backfill: bool = False,
    persona: str = "architect",
    sub_qid: str = "",
    lang: str = "zh",
) -> dict[str, Any]:
    data = load_workspace(workspace_id)
    node = get_node(data, node_id)
    if node is None:
        raise KeyError(f"未找到节点: {node_id}")

    if sub_qid.strip():
        for sq in node.get("sub_questions") or []:
            if str(sq.get("qid") or "") == sub_qid.strip():
                node["active_qid"] = sub_qid.strip()
                node["opening_question"] = str(sq.get("question") or sq.get("title") or "")
                break
    active_sq = get_active_sub_question(node)
    sq_block = ""
    if active_sq:
        ref_digest = str(active_sq.get("reference_answer") or "").strip()[:700]
        oral_digest = str(active_sq.get("oral_script") or "").strip()[:320]
        branch_ammo = [
            str(q.get("title") or "")
            for q in (node.get("sub_questions") or [])
            if not q.get("is_core") and str(q.get("qid") or "") != str(active_sq.get("qid") or "")
        ][:6]
        sq_block = (
            f"\n当前正在拷问的具体子题：[{active_sq.get('qid')}] {active_sq.get('title')}"
            f"（{'必考母题' if active_sq.get('is_core') else '延伸追问'}）\n"
            f"子题原问：{active_sq.get('question')}\n"
            + (
                f"内部口语标杆参考（非 force_reveal 严禁剧透原文，用于抓漏洞）：{oral_digest}\n"
                if oral_digest
                else ""
            )
            + (
                f"内部判卷标准参考（严禁在非 force_reveal 时直接剧透原文，平时据此抓候选人漏掉的源码类名、边界和取舍；仅当 force_reveal=True 时将核心结论+实例浓缩进 reveal_explanation）：\n{ref_digest}\n"
                if ref_digest
                else ""
            )
            + (
                f"本关延伸追问弹药库（候选人答完主干后，优先从中挑最切中其漏洞的 1 个方向顺藤摸瓜追问）：{'；'.join(branch_ammo)}\n"
                if branch_ammo
                else ""
            )
        )

    # V0.3 JIT Deep Source Code Reader
    repo_path = str(node.get("repo_path") or data.get("repo_path") or "").strip()
    jit_anchors = list((active_sq.get("source_anchors") if active_sq else None) or []) + list(node.get("anchors") or [])
    jit_snippets = fetch_jit_code_evidence(repo_path, jit_anchors, query_hint=user_answer, max_snippets=2)
    if not jit_snippets and active_sq and active_sq.get("live_code_evidence"):
        jit_snippets = list(active_sq["live_code_evidence"])[:2]
    code_evidence_block = ""
    if jit_snippets:
        code_evidence_block = "\n🔬 实时读取的候选人本地真实源码片段（判卷与锻造 30秒人话版必须锚定其中的真实逻辑/行号）：\n" + "\n".join(
            f"--- {s['file']}:{s['start_line']}-{s['end_line']} ---\n{s['snippet'][:900]}"
            for s in jit_snippets
        ) + "\n"

    prev_level = int(node.get("level", 0))
    stuck_turns = int(node.get("stuck_turns", 0))
    ladder = node.get("escalation_ladder") or []
    ladder_step = int(node.get("ladder_step") or 0)
    force_reveal = should_force_reveal(user_answer, explicit_reveal, stuck_turns)
    is_first_blind_shot = (
        prev_level == 0
        and not bool((active_sq or {}).get("practiced"))
        and not force_reveal
        and not teach_backfill
        and bool(user_answer.strip())
    )

    persona_info = PERSONA_LENSES.get(persona) or PERSONA_LENSES["architect"]
    buzz_traps = detect_buzzword_traps(user_answer) if not (explicit_reveal or teach_backfill) else []
    tier_zone = str(node.get("tier_zone") or "grounded")
    backfill_pack = node.get("backfill_pack") or {}
    honesty_rules = "\n".join(f"- {r}" for r in data.get("honesty_rules", []))
    history_tail = (node.get("history") or [])[-6:]

    ladder_hint = ladder[ladder_step] if ladder and ladder_step < len(ladder) else None
    buzz_hint = (
        "\n".join(f"- 黑话「{t['buzzword']}」必追：{t['probe_question']}" for t in buzz_traps)
        if buzz_traps
        else "无"
    )

    lang_norm = "en" if str(lang or "zh").lower() == "en" else "zh"
    lang_block = (
        "\n🌍 语言档位：Simple English 外企技术口语档（硬要求）\n"
        "- ack、candidate_questions、next_question 必须用自然直接的欧美 Senior/Staff 工程师口语英文（next_question ≤ 35 words）。\n"
        "- 候选人可能使用塑料英语或中英夹杂，严禁因语法小错扣分，只判技术逻辑与证据！\n"
        "- your_voice_oral_script 必须用 Simple Spoken Engineering English 重写（3-4 个主动语态短句、常见 800 工程高频词如 prevent / guard / fall back / roll back，严禁 GRE/书面大词如 ameliorate / paradigm），把真实类名、file:line 与数字焊进去！\n"
        "- flaw_diagnosis 用极简英语或中英双语一句话点破硬伤。\n"
        if lang_norm == "en"
        else ""
    )

    user_prompt = (
        f"当前面试官人格透镜：{persona_info['label']} —— {persona_info['prompt']}\n"
        f"{lang_block}"
        f"当前节点：[{node['id']}] {node['title']}（档位：{tier_zone}）\n"
        f"证据契约：{node.get('evidence_contract') or '详见锚点'}\n"
        f"核心证据锚点：{', '.join(node.get('anchors', []))}\n"
        f"{sq_block}"
        f"{code_evidence_block}"
        f"当前掌握度：Lv.{prev_level}/5（{LEVEL_LABELS.get(prev_level, '')}），追问阶梯进度：{ladder_step + 1}/{max(1, len(ladder))}\n"
        f"建议下一阶梯切口：{ladder_hint or '自由深挖'}\n"
        f"+1级补课参考包：{backfill_pack}\n"
        f"反黑话拦截触发：\n{buzz_hint}\n"
        f"当前已点亮清单：{node.get('rubric')}\n"
        f"诚实/合理包装边界：\n{honesty_rules or '- 允许 +1 级适度包装但必须给出自洽监控/回滚细节，严禁无根基跨两级造假'}\n"
        f"最近对话记录：{history_tail}\n"
        f"本次标记：force_reveal={force_reveal}, teach_backfill={teach_backfill}, is_oral_final={is_oral_final}, stuck_turns={stuck_turns}\n"
        f"候选人本轮回答：{user_answer.strip() or ('(点击了 +1级补课教学)' if teach_backfill else '(点击了直接点透)')}"
    )

    if provider_id == "mock":
        result = _mock_evaluate(
            node,
            user_answer,
            force_reveal=force_reveal,
            is_oral_final=is_oral_final,
            teach_backfill=teach_backfill,
            buzz_traps=buzz_traps,
            ladder_step=ladder_step,
            active_sq=active_sq,
            jit_snippets=jit_snippets,
            lang=lang_norm,
        )
    else:
        result = call_structured_json(
            provider_id=provider_id,
            system_prompt=SYSTEM_PROMPT,
            user_prompt=user_prompt,
            schema=TURN_RESPONSE_SCHEMA,
        )

    # Q7: Generate-Critique-Select sharpness gate
    sharp_q = select_sharpest_question(
        str(result.get("next_question") or ""),
        result.get("candidate_questions") if isinstance(result.get("candidate_questions"), list) else [],
    )
    result["next_question"] = sharp_q

    rubric = {
        "principle_ok": bool(result.get("rubric", {}).get("principle_ok")),
        "evidence_ok": bool(result.get("rubric", {}).get("evidence_ok")),
        "fallback_ok": bool(result.get("rubric", {}).get("fallback_ok")),
        "honesty_ok": bool(result.get("rubric", {}).get("honesty_ok", True)),
    }
    score = max(0, min(100, int(result.get("estimated_score") or 0)))
    flaw_diagnosis = str(result.get("flaw_diagnosis") or "").strip()
    your_voice_oral = str(result.get("your_voice_oral_script") or "").strip()

    if active_sq:
        if user_answer.strip() or force_reveal or teach_backfill:
            active_sq["unlocked"] = True
            if flaw_diagnosis:
                active_sq["last_flaw_diagnosis"] = flaw_diagnosis
            if your_voice_oral:
                active_sq["forged_from_my_words"] = your_voice_oral
                if not str(active_sq.get("oral_script") or "").strip():
                    active_sq["oral_script"] = your_voice_oral
            if jit_snippets:
                active_sq["live_code_evidence"] = jit_snippets
        if user_answer.strip() and not explicit_reveal and not teach_backfill:
            active_sq["practiced"] = True
            prev_best = int(active_sq.get("best_score") or 0)
            active_sq["best_score"] = max(prev_best, score)

    if not node.get("before_answer") and user_answer.strip() and not explicit_reveal and not teach_backfill:
        node["before_answer"] = user_answer.strip()
        node["before_score"] = score

    fast_tracked = False
    if is_first_blind_shot and all(rubric.values()) and score >= 82:
        new_level = 4
        fast_tracked = True
        result["ack"] = f"⚡【闪电摸底·一击免修直通 Lv.4】{result.get('ack') or ''}".strip()
        result["next_question"] = "这关你已经稳稳抗住 Bar Raiser 首轮审讯，直接点顶部「⚡ 闪电摸底」跳下一关！"
    else:
        new_level = compute_next_level(prev_level, rubric, is_oral_final=is_oral_final)
    if new_level > prev_level:
        node["stuck_turns"] = 0
        if ladder:
            node["ladder_step"] = min(len(ladder) - 1, ladder_step + 1)
    elif not force_reveal and not teach_backfill:
        node["stuck_turns"] = stuck_turns + 1
    else:
        node["stuck_turns"] = 0

    today = date.today()
    node["level"] = new_level
    node["rubric"] = rubric
    node["last_practiced_at"] = today.isoformat()
    node["after_score"] = max(score, int(node.get("after_score") or 0)) if new_level >= prev_level else score
    if isinstance(result.get("after_skeleton"), list) and result["after_skeleton"]:
        node["after_skeleton"] = [str(s) for s in result["after_skeleton"][:4]]

    if new_level >= 4:
        node["next_review_at"] = (today + timedelta(days=3)).isoformat()
    elif new_level >= 1:
        node["next_review_at"] = (today + timedelta(days=1)).isoformat()

    blind_spot = str(result.get("blind_spot_detected") or "").strip()
    if blind_spot:
        existing_texts = {s.get("text") for s in data.get("blind_spots", [])}
        if blind_spot not in existing_texts:
            data.setdefault("blind_spots", []).append(
                {"node": node["id"], "text": blind_spot, "date": today.isoformat()}
            )

    if teach_backfill:
        node.setdefault("history", []).append(
            {"role": "user", "text": "（点击了「🎓 带我补齐 +1 级生产细节」）"}
        )
    elif user_answer.strip():
        node.setdefault("history", []).append(
            {"role": "user", "text": user_answer.strip(), "is_oral_final": is_oral_final}
        )
    else:
        node.setdefault("history", []).append({"role": "user", "text": "（点击了「💡 直接点透」）"})

    reply_text = str(result.get("ack") or "")
    if result.get("reveal_explanation"):
        reply_text = f"{reply_text}\n\n{result['reveal_explanation']}".strip()
    if result.get("next_question"):
        reply_text = f"{reply_text}\n\n{result['next_question']}".strip()

    node["history"].append(
        {
            "role": "interviewer",
            "text": reply_text,
            "ack": str(result.get("ack") or ""),
            "reveal_explanation": str(result.get("reveal_explanation") or ""),
            "next_question": str(result.get("next_question") or ""),
            "honesty_warning": str(result.get("honesty_warning") or ""),
            "score": score,
            "forced_reveal": force_reveal or teach_backfill,
            "buzzword_traps": [t["buzzword"] for t in buzz_traps],
            "persona": persona,
        }
    )

    data["sessions_count"] = int(data.get("sessions_count", 0)) + 1
    save_workspace(data["workspace_id"], data)

    return {
        "workspace_id": data["workspace_id"],
        "node": node,
        "prev_level": prev_level,
        "new_level": new_level,
        "leveled_up": new_level > prev_level,
        "fast_tracked": fast_tracked,
        "forced_reveal": force_reveal,
        "turn": {
            "ack": str(result.get("ack") or ""),
            "reveal_explanation": str(result.get("reveal_explanation") or ""),
            "next_question": str(result.get("next_question") or ""),
            "honesty_warning": str(result.get("honesty_warning") or ""),
            "blind_spot_detected": blind_spot,
            "flaw_diagnosis": flaw_diagnosis,
            "your_voice_oral_script": your_voice_oral,
            "live_code_evidence": jit_snippets,
            "buzzword_traps": [t["buzzword"] for t in buzz_traps],
            "rubric": rubric,
            "after_skeleton": node["after_skeleton"],
            "estimated_score": score,
        },
        "workspace_summary": {
            "sessions_count": data["sessions_count"],
            "ready_count": sum(1 for n in data["nodes"] if int(n.get("level", 0)) >= 4),
            "total_count": len(data["nodes"]),
            "blind_spots": data["blind_spots"][-12:],
        },
    }
