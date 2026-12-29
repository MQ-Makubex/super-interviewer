"""Dual-role Socratic interview harness (Prober + Shadow Judge).

Deterministic Python guardrails enforce:
- Capturing the user's first raw answer as the `Before` snapshot.
- Max 3 stuck turns before forcing a concise visual reveal (escape hatch).
- Shadow Judge rubric gating so LLMs cannot inflate mastery levels.
- Explicit oral/60s final pass required to unlock Lv.4 (Interview Ready).
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from core.providers import call_structured_json
from core.storage import LEVEL_LABELS, get_node, load_workspace, save_workspace

REVEAL_TRIGGERS = ("不理解", "直接点透", "提示", "不会", "卡住了", "跳过", "过")

TURN_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "ack": {"type": "string"},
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
        "after_skeleton": {
            "type": "array",
            "items": {"type": "string"},
        },
        "estimated_score": {"type": "integer"},
    },
    "required": [
        "ack",
        "next_question",
        "reveal_explanation",
        "rubric",
        "honesty_warning",
        "blind_spot_detected",
        "after_skeleton",
        "estimated_score",
    ],
    "additionalProperties": False,
}

SYSTEM_PROMPT = """你同时扮演两个内部角色：
1) 前台追问官（Prober）：严格遵守苏格拉底教学法，每次只抛 1 个极简具象短问，不堆砌多问、不甩长篇标准答案。说大白话、直接坦诚。
2) 后台影子判卷官（Shadow Judge）：冷酷核查四项硬清单——
   - principle_ok：是否说透了业务问题与核心机制（不是背虚词）
   - evidence_ok：是否锚定了真实类名、表结构或量化指标
   - fallback_ok：是否说清了并发/异常/失败/尾差/溢出兜底与方案代价
   - honesty_ok：是否严守“线上生产已验收 vs 离线原型/设计建议”诚实边界

硬性规则：
- 若 force_reveal 为 true，必须在 reveal_explanation 用 3-4 行大白话彻底点透（拒绝抽象术语），并给出 after_skeleton（3条精炼通关锚点），然后在 next_question 只问 1 句超简单的验证复述题。
- 若 force_reveal 为 false，reveal_explanation 必须为空字符串 ""，只给一句话肯定/纠偏（ack）+ 一句点穴反问（next_question）。
- 若候选人踩到诚实红线（把离线验证/原型说成线上流量），honesty_ok 置 false 并在 honesty_warning 明确写出纠偏。
- 若暴露出明显概念偏差或关键漏项，用一句话写入 blind_spot_detected；否则为空字符串 ""。
- estimated_score 为 0 到 100 的整数，真实克制，不讨好放水。"""


def compute_next_level(
    prev_level: int,
    rubric: dict[str, bool],
    is_oral_final: bool,
) -> int:
    core_passed = sum(
        1
        for k in ("principle_ok", "evidence_ok", "fallback_ok")
        if bool(rubric.get(k))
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
) -> dict[str, Any]:
    """Deterministic zero-cost offline evaluator for demo and smoke testing."""
    prev_rubric = node.get("rubric") or {}
    text = user_answer.strip()
    anchors = node.get("anchors") or []

    # Check if user touched any anchor words or reasonable technical reasoning
    anchor_hit = any(a.lower().split()[0] in text.lower() for a in anchors if a)
    length_ok = len(text) >= 24

    if is_oral_final and len(text) >= 20:
        return {
            "ack": "串讲节奏稳，业务痛点、真实依据和兜底思路都落到位了！（离线演示评估）",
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
            "after_skeleton": node.get("after_skeleton")
            or [
                f"1. 痛点与边界：{node['title']} 核心要守住业务不变量",
                f"2. 关键证据：带出 {' / '.join(anchors[:2]) or '核心类名与量化指标'}",
                "3. 兜底取舍：讲清并发/失败补偿和方案代价，守住诚实边界",
            ],
            "estimated_score": 86,
        }

    if force_reveal:
        return {
            "ack": "卡住很正常，切入逃生门给你用大白话直接点透（离线演示模式）。",
            "next_question": "用你自己的话回我 1 句：这里最容易翻车的那一个点是什么、靠什么兜住？",
            "reveal_explanation": (
                f"1. 先抓核心：{node['title']} 不是为了堆名词，而是守住业务底线。\n"
                f"2. 锚定证据：面的时候把 {'、'.join(anchors[:3]) or '核心实现与数据'} 带出来。\n"
                "3. 兜底铁律：别假设正常路径——主动补上并发冲突、除不尽尾差、失败重试或离线验证边界。"
            ),
            "rubric": {
                "principle_ok": bool(prev_rubric.get("principle_ok")),
                "evidence_ok": bool(prev_rubric.get("evidence_ok")),
                "fallback_ok": bool(prev_rubric.get("fallback_ok")),
                "honesty_ok": True,
            },
            "honesty_warning": "",
            "blind_spot_detected": f"在「{node['title']}」触发点透，需用大白话复述加固",
            "after_skeleton": [
                f"先讲痛点：{node['title']} 最怕出什么业务事故",
                f"再亮证据：直接报 {' / '.join(anchors[:2]) or '关键类或指标'}",
                "最后兜底：讲清异常恢复与真实上线边界",
            ],
            "estimated_score": max(35, int(node.get("after_score") or 35)),
        }

    p_ok = bool(prev_rubric.get("principle_ok")) or len(text) >= 8
    e_ok = bool(prev_rubric.get("evidence_ok")) or anchor_hit or len(text) >= 35
    f_ok = bool(prev_rubric.get("fallback_ok")) or any(
        kw in text for kw in ("兜底", "幂等", "补偿", "尾差", "回滚", "重试", "锁", "条件更新", "FP32", "阈值", "离线")
    )
    score = 30 + (20 if p_ok else 0) + (20 if e_ok else 0) + (18 if f_ok else 0)
    if p_ok and e_ok and f_ok:
        next_q = "三项逻辑都通了！点下方「🎙️ 60s 开口录音自测」或用 3-4 句大白话脱稿串讲一遍，直接点亮 Lv.4 可上场。"
        ack = "这下切中要害了（离线演示评估）。"
    elif not e_ok:
        next_q = f"方向对了，但面试官会觉得太虚——能把代码/数据锚点（比如 {anchors[0] if anchors else '真实指标或类名'}）塞进来再说 1 句吗？"
        ack = "思路大方向没毛病（离线演示评估）。"
    else:
        next_q = "接着追问 1 句：如果高并发撞车、消息丢了或指标跑偏了，你靠什么机制兜底？"
        ack = "证据意识挺稳（离线演示评估）。"

    return {
        "ack": ack,
        "next_question": next_q,
        "reveal_explanation": "",
        "rubric": {
            "principle_ok": p_ok,
            "evidence_ok": e_ok,
            "fallback_ok": f_ok,
            "honesty_ok": True,
        },
        "honesty_warning": "",
        "blind_spot_detected": "" if length_ok else f"回答偏短，需补齐「{node['title']}」的因果与证据链",
        "after_skeleton": [
            f"核心锚点：{' / '.join(anchors[:2]) or node['title']}",
            "失败兜底：把并发冲突 / 异常回滚 / 指标偏差讲明白",
            "诚实边界：生产已上线与离线验证分开说",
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
) -> dict[str, Any]:
    data = load_workspace(workspace_id)
    node = get_node(data, node_id)
    if node is None:
        raise KeyError(f"未找到节点: {node_id}")

    prev_level = int(node.get("level", 0))
    stuck_turns = int(node.get("stuck_turns", 0))
    force_reveal = should_force_reveal(user_answer, explicit_reveal, stuck_turns)

    honesty_rules = "\n".join(f"- {r}" for r in data.get("honesty_rules", []))
    history_tail = (node.get("history") or [])[-6:]
    user_prompt = (
        f"当前节点：[{node['id']}] {node['title']}\n"
        f"核心证据锚点：{', '.join(node.get('anchors', []))}\n"
        f"当前掌握度：Lv.{prev_level}/5（{LEVEL_LABELS.get(prev_level, '')}）\n"
        f"当前已点亮清单：{node.get('rubric')}\n"
        f"诚实边界红线：\n{honesty_rules or '- 如实区分线上已验收与离线原型'}\n"
        f"最近对话记录：{history_tail}\n"
        f"本次标记：force_reveal={force_reveal}, is_oral_final={is_oral_final}, stuck_turns={stuck_turns}\n"
        f"候选人本轮回答：{user_answer.strip() or '(用户点击了直接点透)'}"
    )

    if provider_id == "mock":
        result = _mock_evaluate(node, user_answer, force_reveal, is_oral_final)
    else:
        result = call_structured_json(
            provider_id=provider_id,
            system_prompt=SYSTEM_PROMPT,
            user_prompt=user_prompt,
            schema=TURN_RESPONSE_SCHEMA,
        )

    rubric = {
        "principle_ok": bool(result.get("rubric", {}).get("principle_ok")),
        "evidence_ok": bool(result.get("rubric", {}).get("evidence_ok")),
        "fallback_ok": bool(result.get("rubric", {}).get("fallback_ok")),
        "honesty_ok": bool(result.get("rubric", {}).get("honesty_ok", True)),
    }
    score = max(0, min(100, int(result.get("estimated_score") or 0)))

    # Lock Before snapshot on first non-reveal substantive attempt
    if not node.get("before_answer") and user_answer.strip() and not explicit_reveal:
        node["before_answer"] = user_answer.strip()
        node["before_score"] = score

    new_level = compute_next_level(prev_level, rubric, is_oral_final=is_oral_final)
    if new_level > prev_level:
        node["stuck_turns"] = 0
    elif not force_reveal:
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
                {
                    "node": node["id"],
                    "text": blind_spot,
                    "date": today.isoformat(),
                }
            )

    if user_answer.strip():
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
            "forced_reveal": force_reveal,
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
        "forced_reveal": force_reveal,
        "turn": {
            "ack": str(result.get("ack") or ""),
            "reveal_explanation": str(result.get("reveal_explanation") or ""),
            "next_question": str(result.get("next_question") or ""),
            "honesty_warning": str(result.get("honesty_warning") or ""),
            "blind_spot_detected": blind_spot,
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
