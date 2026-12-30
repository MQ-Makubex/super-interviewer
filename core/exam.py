"""V0.4 30-Minute Blind Mock Exam & Instant 1-Page Pre-Interview Cheat Sheet.

- Blind Mock Exam: hides module labels/rubrics/hints, jumps across zones,
  interrupts weak/buzzword answers with a follow-up, and produces a stark
  `Strong Hire / Hire / Weak Hire / No Hire` Bar Raiser verdict sheet.
- 1-Page Cheat Sheet: <10ms deterministic compilation (zero LLM wait) of
  redlines + blind spots + forged 30s scripts & hard metrics as Obsidian MD.
"""

from __future__ import annotations

import json
import re
import time
from datetime import date, datetime
from typing import Any

from core import code_reader, prep_importer
from core.harness import PERSONA_LENSES, detect_buzzword_traps
from core.providers import call_structured_json
from core.storage import (
    get_active_sub_question,
    get_node,
    load_workspace,
    save_workspace,
)

# Keep demo mock exams in memory so tracked `examples/demo_workspace.json` is never mutated.
_EPHEMERAL_EXAMS: dict[str, dict[str, Any]] = {}

EXAM_TURN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "interviewer_reply": {"type": "string"},
        "follow_up_question": {"type": "string"},
        "score": {"type": "integer"},
        "passed_bar": {"type": "boolean"},
        "hire_signal": {"type": "string"},
        "kill_shot": {"type": "string"},
    },
    "required": [
        "interviewer_reply",
        "follow_up_question",
        "score",
        "passed_bar",
        "hire_signal",
        "kill_shot",
    ],
    "additionalProperties": False,
}

EXAM_VERDICT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "decision": {
            "type": "string",
            "enum": ["Strong Hire", "Hire", "Weak Hire", "No Hire"],
        },
        "overall_score": {"type": "integer"},
        "summary": {"type": "string"},
        "hire_signals": {"type": "array", "items": {"type": "string"}},
        "kill_shots": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "decision",
        "overall_score",
        "summary",
        "hire_signals",
        "kill_shots",
    ],
    "additionalProperties": False,
}


def _select_exam_queue(nodes: list[dict[str, Any]], max_zones: int = 5) -> list[str]:
    def sort_key(n: dict[str, Any]) -> tuple[int, int]:
        return (0 if n.get("pinned_review") else 1, int(n.get("level") or 0))

    risk = sorted([n for n in nodes if n.get("tier_zone") == "defensibility_risk"], key=sort_key)
    stretch = sorted([n for n in nodes if n.get("tier_zone") == "stretch_plus_one"], key=sort_key)
    grounded = sorted([n for n in nodes if n.get("tier_zone") not in ("defensibility_risk", "stretch_plus_one")], key=sort_key)

    picked: list[str] = []
    for bucket, cap in ((risk, 2), (stretch, 2), (grounded, max_zones)):
        for n in bucket:
            if len(picked) >= max_zones:
                return picked
            if n["id"] not in picked and sum(1 for x in bucket if x["id"] in picked) < cap:
                picked.append(n["id"])
    for n in nodes:
        if len(picked) >= max_zones:
            break
        if n["id"] not in picked:
            picked.append(n["id"])
    return picked


def _question_text(node: dict[str, Any], lang: str) -> str:
    sq = get_active_sub_question(node)
    raw = str((sq or {}).get("question") or node.get("opening_question") or node.get("title") or "").strip()
    if lang == "en":
        title = str(node.get("title") or "your core system")
        return f"Tell me briefly about {title}. What was the biggest failure risk, and how did you protect it? (Short plain English is totally fine.)"
    return raw


def _save_exam_record(ws: dict[str, Any], exam: dict[str, Any]) -> None:
    ws_id = ws.get("workspace_id") or "demo"
    if ws_id == "demo":
        _EPHEMERAL_EXAMS[exam["exam_id"]] = exam
        return
    exams = [e for e in (ws.get("mock_exams") or []) if e.get("exam_id") != exam["exam_id"]]
    exams.append(exam)
    ws["mock_exams"] = exams[-10:]
    save_workspace(ws_id, ws)


def _load_exam_record(ws: dict[str, Any], exam_id: str) -> dict[str, Any] | None:
    if ws.get("workspace_id") == "demo" and exam_id in _EPHEMERAL_EXAMS:
        return _EPHEMERAL_EXAMS[exam_id]
    for e in ws.get("mock_exams") or []:
        if e.get("exam_id") == exam_id:
            return e
    return _EPHEMERAL_EXAMS.get(exam_id)


def start_mock_exam(
    workspace_id: str | None,
    duration_min: int = 30,
    lang: str = "zh",
    persona: str = "architect",
) -> dict[str, Any]:
    ws = load_workspace(workspace_id)
    nodes = ws.get("nodes") or []
    if not nodes:
        raise ValueError("当前工作区暂无可用战区，请先冷启动建库")

    lang_norm = "en" if str(lang or "zh").lower() == "en" else "zh"
    queue = _select_exam_queue(nodes, max_zones=5)
    first_node = get_node(ws, queue[0]) or nodes[0]
    opener_q = _question_text(first_node, lang_norm)
    intro = (
        "Hi, thanks for joining. We have 30 minutes. I will jump across a few parts of your work and dig in — no hints. First question: "
        if lang_norm == "en"
        else "好，我们直接开始 30 分钟全真盲测，不看题签、不给提示，我会随时跨模块打断追问。第一题："
    )
    exam: dict[str, Any] = {
        "exam_id": f"ex_{int(time.time() * 1000)}",
        "started_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "duration_sec": max(60, int(duration_min) * 60),
        "lang": lang_norm,
        "persona": persona if persona in PERSONA_LENSES else "architect",
        "status": "active",
        "queue": queue,
        "current_idx": 0,
        "followups_on_current": 0,
        "max_turns": 6,
        "turns": [{"role": "interviewer", "text": f"{intro}{opener_q}"}],
        "records": [],
        "verdict": None,
    }
    _save_exam_record(ws, exam)
    return {"workspace_id": ws["workspace_id"], "exam": exam}


def _mock_exam_eval(node: dict[str, Any], user_answer: str, buzz_traps: list[dict[str, str]], lang: str) -> dict[str, Any]:
    text = user_answer.strip()
    low = text.lower()
    anchors = node.get("anchors") or []
    has_proof = len(text) >= 40 or any(a.lower().split()[0].split(":")[0] in low for a in anchors if a) or any(
        k in low for k in ("sql", "redis", "lua", "mq", "p99", "p95", "%", "ms", "gb", "unique", "file", "唯一")
    )
    has_fallback = any(
        k in low for k in ("回滚", "告警", "重试", "兜底", "条件更新", "对账", "熔断", "限流", "retry", "rollback", "alert", "fallback", "timeout", "unique")
    )
    score = 35 + (22 if len(text) >= 20 else 0) + (18 if has_proof else 0) + (15 if has_fallback else 0)
    if buzz_traps:
        score = min(score, 62)
    passed = score >= 74 and not buzz_traps

    if lang == "en":
        fu = (
            f"Wait — you mentioned '{buzz_traps[0]['buzzword']}'. How exactly do you enforce that in code or SQL when it retries?"
            if buzz_traps
            else "Hold on. What happens when that dependency hangs for 5 seconds or fails right after you commit?"
        )
        return {
            "interviewer_reply": "Okay, I hear the high-level idea." if passed else "That sounds a bit high-level.",
            "follow_up_question": fu,
            "score": score,
            "passed_bar": passed,
            "hire_signal": f"Clear ownership & guardrails on {node['title']}" if passed else "",
            "kill_shot": "" if passed else f"Missing concrete guardrail/metric under probing ({node['title']})",
        }

    fu = (
        buzz_traps[0]["probe_question"]
        if buzz_traps
        else f"打断追问一句：真遇上并发撞车或下游超时 5 秒，你这一步靠什么硬护栏兜住、盯什么指标告警？"
    )
    return {
        "interviewer_reply": "行，这一块你的逻辑和兜底讲清楚了。" if passed else "打断一下，这句还是停在表面概念。",
        "follow_up_question": fu,
        "score": score,
        "passed_bar": passed,
        "hire_signal": f"在「{node['title']}」讲清了具体证据与故障兜底" if passed else "",
        "kill_shot": "" if passed else f"「{node['title']}」被追问时缺硬证据/具体失败兜底",
    }


def _mock_exam_verdict(records: list[dict[str, Any]], queue: list[str], lang: str) -> dict[str, Any]:
    if not records:
        return {
            "decision": "No Hire",
            "overall_score": 0,
            "summary": "No answers submitted." if lang == "en" else "尚未提交有效作答。",
            "hire_signals": [],
            "kill_shots": ["未完成任何轮次问答"] if lang != "en" else ["No responses recorded"],
            "prescription_node_ids": queue[:3],
        }
    avg = round(sum(int(r.get("score") or 0) for r in records) / len(records))
    hire_signals = [r["hire_signal"] for r in records if r.get("hire_signal")][:4]
    kill_shots = [r["kill_shot"] for r in records if r.get("kill_shot")][:4]
    if avg >= 85:
        decision = "Strong Hire"
    elif avg >= 74:
        decision = "Hire"
    elif avg >= 60:
        decision = "Weak Hire"
    else:
        decision = "No Hire"

    weak_ids: list[str] = []
    for r in sorted(records, key=lambda x: int(x.get("score") or 0)):
        if r.get("node_id") and int(r.get("score") or 0) < 78 and r["node_id"] not in weak_ids:
            weak_ids.append(r["node_id"])
    if not weak_ids:
        weak_ids = [r["node_id"] for r in records[:2] if r.get("node_id")]

    summary = (
        f"Average score {avg}/100 across {len(records)} blind turns. Focus next on the prescribed zones below."
        if lang == "en"
        else f"共盲测 {len(records)} 轮，均分 {avg}/100。优先回去打穿下面标出的短板战区。"
    )
    return {
        "decision": decision,
        "overall_score": avg,
        "summary": summary,
        "hire_signals": hire_signals or (["Basic structure present"] if lang == "en" else ["具备基础表达框架"]),
        "kill_shots": kill_shots or ([] if avg >= 80 else (["Needs sharper metrics and fallback proofs"] if lang == "en" else ["量化指标与失败兜底还需再压实"])),
        "prescription_node_ids": weak_ids[:3],
    }


def submit_exam_turn(
    workspace_id: str | None,
    exam_id: str,
    user_answer: str,
    provider_id: str = "mock",
) -> dict[str, Any]:
    ws = load_workspace(workspace_id)
    exam = _load_exam_record(ws, exam_id)
    if exam is None:
        raise KeyError(f"未找到模考场次: {exam_id}")
    if exam.get("status") == "finished":
        return {"workspace_id": ws["workspace_id"], "exam": exam}

    ans = str(user_answer or "").strip()
    if not ans:
        raise ValueError("请输入你的回答再发送")

    lang = str(exam.get("lang") or "zh")
    queue = exam.get("queue") or []
    cur_idx = int(exam.get("current_idx") or 0)
    cur_node = get_node(ws, queue[cur_idx]) if cur_idx < len(queue) else None
    if cur_node is None:
        return finish_mock_exam(workspace_id, exam_id, provider_id=provider_id)

    exam["turns"].append({"role": "user", "text": ans})
    buzz_traps = detect_buzzword_traps(ans)
    jit = code_reader.fetch_jit_code_evidence(str(ws.get("repo_path") or ""), cur_node.get("anchors") or [], query_hint=ans, max_snippets=1)

    if provider_id == "mock":
        ev = _mock_exam_eval(cur_node, ans, buzz_traps, lang)
    else:
        persona_info = PERSONA_LENSES.get(exam.get("persona", "architect")) or PERSONA_LENSES["architect"]
        lang_rule = (
            "Respond in direct Simple Spoken Engineering English (short sentences, active voice)."
            if lang == "en"
            else "用真实大厂技术总监冷静、简短、会中途打断的中文口吻追问。"
        )
        ev = call_structured_json(
            provider_id=provider_id,
            system_prompt=f"你是 {persona_info['label']}，正在做 30 分钟全真盲测模考。{lang_rule}",
            user_prompt=(
                f"当前暗题战区：{cur_node['title']} | 锚点：{cur_node.get('anchors')}\n"
                f"实时源码：{jit[0]['snippet'][:600] if jit else '无'}\n"
                f"反黑话触发：{buzz_traps}\n"
                f"候选人回答：{ans}"
            ),
            schema=EXAM_TURN_SCHEMA,
            timeout_sec=60,
        )

    score = max(0, min(100, int(ev.get("score") or 0)))
    passed_bar = bool(ev.get("passed_bar"))
    exam["records"].append(
        {
            "node_id": cur_node["id"],
            "node_title": cur_node["title"],
            "score": score,
            "hire_signal": str(ev.get("hire_signal") or "").strip(),
            "kill_shot": str(ev.get("kill_shot") or "").strip(),
        }
    )

    if len(exam["records"]) >= int(exam.get("max_turns") or 6) or (
        cur_idx >= len(queue) - 1 and (passed_bar or int(exam.get("followups_on_current") or 0) >= 1)
    ):
        _save_exam_record(ws, exam)
        return finish_mock_exam(ws["workspace_id"], exam_id, provider_id=provider_id)

    if (not passed_bar or buzz_traps) and int(exam.get("followups_on_current") or 0) == 0:
        exam["followups_on_current"] = 1
        reply = f"{ev.get('interviewer_reply', '')} {ev.get('follow_up_question', '')}".strip()
    else:
        next_idx = cur_idx + 1
        exam["current_idx"] = next_idx
        exam["followups_on_current"] = 0
        next_node = get_node(ws, queue[next_idx])
        next_q = _question_text(next_node, lang) if next_node else ""
        switch_prefix = (
            "Okay, let's switch gears completely: "
            if lang == "en"
            else "好，这一块我听明白了。我们突然切个场景："
        )
        reply = f"{ev.get('interviewer_reply', '')}\n\n{switch_prefix}{next_q}".strip()

    exam["turns"].append({"role": "interviewer", "text": reply})
    _save_exam_record(ws, exam)
    return {"workspace_id": ws["workspace_id"], "exam": exam}


def finish_mock_exam(
    workspace_id: str | None,
    exam_id: str,
    provider_id: str = "mock",
) -> dict[str, Any]:
    ws = load_workspace(workspace_id)
    exam = _load_exam_record(ws, exam_id)
    if exam is None:
        raise KeyError(f"未找到模考场次: {exam_id}")
    if exam.get("status") == "finished" and exam.get("verdict"):
        return {"workspace_id": ws["workspace_id"], "exam": exam}

    lang = str(exam.get("lang") or "zh")
    records = exam.get("records") or []
    queue = exam.get("queue") or []

    if provider_id == "mock" or not records:
        verdict = _mock_exam_verdict(records, queue, lang)
    else:
        raw_v = call_structured_json(
            provider_id=provider_id,
            system_prompt="你是 Bar Raiser 招聘委员会主席。基于各轮得分与破绽出具冷酷、诚实的录用结论（Strong Hire / Hire / Weak Hire / No Hire）。",
            user_prompt=f"语言：{lang}\n模考各轮记录：{json.dumps(records, ensure_ascii=False)}",
            schema=EXAM_VERDICT_SCHEMA,
            timeout_sec=60,
        )
        weak_ids = [r["node_id"] for r in sorted(records, key=lambda x: int(x.get("score") or 0)) if int(r.get("score") or 0) < 78][:3]
        verdict = dict(raw_v)
        verdict["prescription_node_ids"] = weak_ids or queue[:2]

    exam["status"] = "finished"
    exam["verdict"] = verdict
    if ws.get("workspace_id") != "demo":
        today_str = date.today().isoformat()
        for ks in verdict.get("kill_shots") or []:
            if ks and all(s.get("text") != ks for s in ws.get("blind_spots", [])):
                ws.setdefault("blind_spots", []).append({"node": "EXAM", "text": str(ks)[:120], "date": today_str})
    _save_exam_record(ws, exam)
    return {"workspace_id": ws["workspace_id"], "exam": exam}


def build_cheatsheet(workspace_id: str | None, lang: str = "zh") -> dict[str, Any]:
    """<10ms zero-LLM 1-page emergency pre-interview cheat sheet + Obsidian MD."""
    ws = load_workspace(workspace_id)
    nodes = ws.get("nodes") or []

    redlines: list[dict[str, Any]] = []
    for n in nodes:
        if n.get("tier_zone") == "defensibility_risk":
            sq = get_active_sub_question(n) or {}
            redlines.append(
                {
                    "node_id": n["id"],
                    "title": n["title"],
                    "anchors": (n.get("anchors") or [])[:4],
                    "safe_line": str(sq.get("forged_from_my_words") or sq.get("oral_script") or (n.get("backfill_pack") or {}).get("framing") or "")[:180],
                }
            )

    pinned_remedies = [
        {
            "node_id": n["id"],
            "title": n["title"],
            "line": str((get_active_sub_question(n) or {}).get("forged_from_my_words") or (get_active_sub_question(n) or {}).get("oral_script") or "")[:160],
        }
        for n in nodes
        if n.get("pinned_review")
    ]
    recent_spots = list(reversed(ws.get("blind_spots") or []))[:6]

    power_scripts: list[dict[str, Any]] = []
    for n in nodes:
        for sq in n.get("sub_questions") or []:
            script = str(sq.get("forged_from_my_words") or (sq.get("oral_script") if (sq.get("unlocked") or sq.get("practiced")) else "") or "").strip()
            if script:
                power_scripts.append(
                    {
                        "node_id": n["id"],
                        "title": str(sq.get("title") or n["title"]),
                        "script": script[:220],
                    }
                )
            if len(power_scripts) >= 8:
                break
        if len(power_scripts) >= 8:
            break

    # Extract concise hard numbers from workspace scripts/anchors
    blob = " ".join(
        [str(ps["script"]) for ps in power_scripts] + [" ".join(n.get("anchors") or []) for n in nodes]
    )
    metrics_hits: list[str] = []
    for m in re.findall(r"\b\d+(?:\.\d+)?(?:%|ms|s|GB|MB|万|亿|倍|QPS)\b", blob):
        if m not in metrics_hits:
            metrics_hits.append(m)
        if len(metrics_hits) >= 12:
            break

    today_str = date.today().isoformat()
    md_lines = [
        "---",
        f"date: {today_str}",
        f"workspace: {ws.get('workspace_id')}",
        "tags: [interview-cheatsheet, emergency]",
        "---",
        "",
        f"# 考前 15 分钟一页纸急救卡 · {ws.get('title', '')}",
        "",
        "关联：[[Super-Interviewer]]",
        "",
        "## 一、🔴 穿帮雷区与诚实护栏（先守底线不翻车）",
    ]
    for r in ws.get("honesty_rules") or []:
        md_lines.append(f"- {r}")
    for rl in redlines:
        md_lines.append(f"- **[{rl['node_id']}] {rl['title']}**：{rl['safe_line'] or '严守实绩边界'}")

    md_lines.extend(["", "## 二、🔥 回马枪与近期高频盲区"])
    for pr in pinned_remedies:
        md_lines.append(f"- **[{pr['node_id']}] {pr['title']}**：{pr['line']}")
    for sp in recent_spots:
        md_lines.append(f"- `[{sp.get('node', '')}]` {sp.get('text', '')}")

    md_lines.extend(["", "## 三、🗣️ 30 秒王牌金句 & 硬数字"])
    if metrics_hits:
        md_lines.append(f"- **核心硬数字**：{' · '.join(metrics_hits)}")
    for ps in power_scripts:
        md_lines.append(f"- **[{ps['node_id']}] {ps['title']}**：{ps['script']}")

    markdown = prep_importer.redact_pii("\n".join(md_lines) + "\n")
    return {
        "workspace_id": ws.get("workspace_id"),
        "title": ws.get("title", ""),
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "honesty_rules": ws.get("honesty_rules") or [],
        "redlines": redlines,
        "pinned_remedies": pinned_remedies,
        "recent_spots": recent_spots,
        "power_scripts": power_scripts,
        "hard_metrics": metrics_hits,
        "markdown": markdown,
    }
