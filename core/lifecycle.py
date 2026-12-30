"""V0.4 Lifecycle Harvester: Year-Round Brag Doc & Post-Interview 3m Debrief.

1. Brag Milestone Harvester:
   Reads recent local Git commits/diffs (read-only, secret-filtered, PII-redacted)
   + a candidate's 30s raw story, freezes it into a grounded Attack Zone card,
   and exports an Obsidian-ready Markdown note.
2. Post-Interview 3-Minute Debrief:
   Ingests a real company name + stumbled questions, matches real local repo code
   via JIT reader, forges an immediate 30s remedy oral script, stars the questions
   in SQLite, and pins a `🔥 回马枪` node to the top of the skill tree.
"""

from __future__ import annotations

import json
import re
import subprocess
from datetime import date
from pathlib import Path
from typing import Any

from core import code_reader, db, ingestor, prep_importer
from core.ingestor import is_sensitive_filename
from core.providers import call_structured_json
from core.storage import (
    _ensure_node_defaults,
    ensure_writable_private_workspace_id,
    load_workspace,
    save_workspace,
)

BRAG_CAPTURE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "anchors": {"type": "array", "items": {"type": "string"}},
        "claim_vs_evidence": {"type": "string"},
        "diagnostic_question": {"type": "string"},
        "oral_script": {"type": "string"},
        "follow_up_hooks": {"type": "array", "items": {"type": "string"}},
        "metrics": {"type": "array", "items": {"type": "string"}},
        "incident_script": {"type": "string"},
        "rollback_plan": {"type": "string"},
    },
    "required": [
        "title",
        "anchors",
        "claim_vs_evidence",
        "diagnostic_question",
        "oral_script",
        "follow_up_hooks",
        "metrics",
        "incident_script",
        "rollback_plan",
    ],
    "additionalProperties": False,
}

DEBRIEF_INGEST_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "question": {"type": "string"},
                    "flaw_diagnosis": {"type": "string"},
                    "remedy_oral_script": {"type": "string"},
                    "anchors": {"type": "array", "items": {"type": "string"}},
                    "follow_up_hooks": {"type": "array", "items": {"type": "string"}},
                },
                "required": [
                    "title",
                    "question",
                    "flaw_diagnosis",
                    "remedy_oral_script",
                    "anchors",
                    "follow_up_hooks",
                ],
                "additionalProperties": False,
            },
        }
    },
    "required": ["items"],
    "additionalProperties": False,
}


def _filter_sensitive_diff(diff_text: str) -> str:
    """Strip diff sections belonging to sensitive files before any model sees them."""
    chunks = re.split(r"(?=^diff --git )", diff_text, flags=re.M)
    safe: list[str] = []
    for ch in chunks:
        if ch.startswith("diff --git "):
            m = re.match(r"^diff --git a/(\S+) b/(\S+)", ch)
            if m and (is_sensitive_filename(Path(m.group(1)).name) or is_sensitive_filename(Path(m.group(2)).name)):
                continue
        safe.append(ch)
    return "".join(safe)


def preview_recent_git(repo_path: str, commit_ref: str = "", limit: int = 8) -> dict[str, Any]:
    """Safely read recent Git commits and a PII-redacted diff stat/excerpt."""
    raw = str(repo_path or "").strip()
    if not raw:
        raise ValueError("请先填本地 Git 仓库路径")
    root = Path(raw).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise ValueError(f"目录不存在：{raw}")

    commits: list[dict[str, str]] = []
    try:
        log_res = subprocess.run(
            ["git", "-C", str(root), "log", f"-n{max(1, min(20, limit))}", "--pretty=format:%h|%ad|%s", "--date=short"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=5,
            check=False,
        )
        if log_res.returncode == 0:
            for line in log_res.stdout.splitlines():
                parts = line.split("|", 2)
                if len(parts) == 3:
                    commits.append(
                        {
                            "hash": parts[0].strip(),
                            "date": parts[1].strip(),
                            "subject": prep_importer.redact_pii(parts[2].strip()),
                        }
                    )
    except (OSError, subprocess.SubprocessError):
        commits = []

    selected_ref = str(commit_ref or "").strip()
    if not re.match(r"^[A-Za-z0-9._^~/-]{1,40}$", selected_ref):
        selected_ref = commits[0]["hash"] if commits else ""

    diff_excerpt = ""
    changed_files: list[str] = []
    if selected_ref:
        try:
            show_res = subprocess.run(
                ["git", "-C", str(root), "show", "--stat", "--unified=2", selected_ref],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=6,
                check=False,
            )
            if show_res.returncode == 0:
                cleaned = _filter_sensitive_diff(show_res.stdout)
                for m in re.findall(r"^diff --git a/\S+ b/(\S+)", cleaned, re.M):
                    if not is_sensitive_filename(Path(m).name) and m not in changed_files:
                        changed_files.append(m)
                diff_excerpt = prep_importer.redact_pii(cleaned)[:2800]
        except (OSError, subprocess.SubprocessError):
            diff_excerpt = ""

    return {
        "repo_name": root.name,
        "commits": commits,
        "selected_ref": selected_ref,
        "changed_files": changed_files[:10],
        "diff_excerpt": diff_excerpt,
    }


def _mock_brag(
    git_info: dict[str, Any],
    raw_story: str,
    lang: str,
) -> dict[str, Any]:
    ref = git_info.get("selected_ref") or "milestone"
    files = git_info.get("changed_files") or []
    head_file = files[0] if files else (git_info.get("repo_name") or "core-module")
    story_short = raw_story.strip()[:70] or f"完成了 {head_file} 的关键交付与风险治理"
    if lang == "en":
        return {
            "title": f"Brag: {Path(head_file).name} ({ref})",
            "anchors": ([f"commit {ref}"] + [f"{f}:1" for f in files[:2]])[:4],
            "claim_vs_evidence": f"Shipped in {ref}: {story_short}",
            "diagnostic_question": f"Walk me through your commit {ref} ({Path(head_file).name}): what broke and why this fix?",
            "oral_script": (
                f"In {ref}, we fixed a real risk around {Path(head_file).name}: {story_short}. "
                "Instead of a risky rewrite, I kept the diff small and added explicit checks and tests. "
                "If metrics spike after rollout, we can roll back in under 2 minutes."
            ),
            "follow_up_hooks": [
                "What alternative fix did you reject and why?",
                "How did you prove zero regressions before shipping?",
                "What alert tells you first if this issue comes back?",
            ],
            "metrics": ["Regression tests pass 100%", "Error rate alert < 1%", "Rollback time < 2 min"],
            "incident_script": f"Reproduced issue -> scoped fix in {ref} -> verified with regression tests.",
            "rollback_plan": f"Revert {ref} or toggle the feature flag off immediately.",
        }
    return {
        "title": f"战功：{Path(head_file).name} ({ref})",
        "anchors": ([f"commit {ref}"] + [f"{f}:1" for f in files[:2]])[:4],
        "claim_vs_evidence": f"真实提交 {ref} 实证：{story_short}",
        "diagnostic_question": f"讲讲你这次提交 {ref}（{Path(head_file).name}）：当时到底炸了啥、为什么选这个最小改动？",
        "oral_script": (
            f"这次在 {ref} 里我解决的核心问题是：{story_short}。"
            f"我没有推倒重写，而是钉死 {Path(head_file).name} 做了最小范围修复并补齐回归验证。"
            "上线后盯错误率和 P99 耗时，真有异常直接回滚这次提交止损。"
        ),
        "follow_up_hooks": [
            "当时你排除了哪两个假根因或更重的替代方案？",
            "这次改动怎么证明没有引入回归副作用？",
            "下次同类问题如果发生在深夜大促，靠什么指标提前告警？",
        ],
        "metrics": ["回归测试通过率 100%", "关联接口/任务 P95 耗时基线", "异常越线 2 分钟可回滚"],
        "incident_script": f"现象复现 → 锁定 {Path(head_file).name} 根因 → 最小提交 {ref} 修复 → 验收留档。",
        "rollback_plan": f"保留旧制品/配置，异常时直接 revert {ref} 或关开关回退。",
    }


def _next_prefixed_id(nodes: list[dict[str, Any]], prefix: str) -> str:
    pat = re.compile(rf"^{re.escape(prefix)}-(\d+)$")
    max_num = 0
    for n in nodes:
        m = pat.match(str(n.get("id") or ""))
        if m:
            max_num = max(max_num, int(m.group(1)))
    return f"{prefix}-{max_num + 1:02d}"


def capture_brag_milestone(
    workspace_id: str | None,
    repo_path: str = "",
    commit_ref: str = "",
    raw_story: str = "",
    provider_id: str = "mock",
    lang: str = "zh",
) -> dict[str, Any]:
    """Freeze a completed project/commit + 30s story into a future interview Attack Zone."""
    story = prep_importer.redact_pii(str(raw_story or "").strip())
    if not story and not str(repo_path or "").strip():
        raise ValueError("请填写你的 30 秒战功口述，或提供本地 Git 仓库路径")

    clean_repo = prep_importer.redact_pii(str(repo_path or "").strip())
    git_info: dict[str, Any] = {"repo_name": "", "commits": [], "selected_ref": "", "changed_files": [], "diff_excerpt": ""}
    if clean_repo:
        try:
            git_info = preview_recent_git(clean_repo, commit_ref=commit_ref)
        except ValueError:
            pass

    target_ws_id = ensure_writable_private_workspace_id(workspace_id, "brag")
    ws = load_workspace(target_ws_id)
    code_ctx = code_reader.fetch_jit_code_evidence(
        clean_repo or str(ws.get("repo_path") or ""),
        [f"{f}:1" for f in git_info.get("changed_files", [])[:2]],
        query_hint=story,
        max_snippets=2,
    )
    lang_norm = "en" if str(lang or "zh").lower() == "en" else "zh"

    if provider_id == "mock":
        pack = _mock_brag(git_info, story, lang_norm)
    else:
        lang_hint = (
            "所有文本使用 Simple Spoken Engineering English（主动语态短句、常见词）。"
            if lang_norm == "en"
            else "所有文本使用大白话资深工程师实战中文，严禁 AI 公文腔。"
        )
        pack = call_structured_json(
            provider_id=provider_id,
            system_prompt=(
                "你是工程师职业战功归档官（Brag Doc Harvester）。"
                "把候选人刚做完的项目/提交与 30 秒随手记冻成一张未来面试高杀伤力战区卡。"
                f"\n{lang_hint}"
            ),
            user_prompt=(
                f"提交：{git_info.get('selected_ref')} | 变更文件：{git_info.get('changed_files')}\n"
                f"Diff 摘要：\n{git_info.get('diff_excerpt', '')[:2000]}\n"
                f"候选人 30 秒口述：{story[:1500]}"
            ),
            schema=BRAG_CAPTURE_SCHEMA,
            timeout_sec=75,
        )

    nid = _next_prefixed_id(ws.get("nodes") or [], "BRAG")
    anchors = [str(a) for a in (pack.get("anchors") or []) if str(a).strip()][:6]
    hooks = [str(h) for h in (pack.get("follow_up_hooks") or []) if str(h).strip()][:4]
    sub_qs = [
        {
            "qid": f"{nid}-Q01",
            "title": str(pack["title"]),
            "question": str(pack["diagnostic_question"]),
            "is_core": True,
            "unlocked": False,
            "practiced": False,
            "best_score": None,
            "my_reflection": story,
            "reference_answer": str(pack["claim_vs_evidence"]),
            "oral_script": str(pack["oral_script"]),
            "forged_from_my_words": "",
            "last_flaw_diagnosis": "",
            "live_code_evidence": code_ctx,
            "source_anchors": anchors,
        }
    ]
    for idx, hk in enumerate(hooks, start=2):
        sub_qs.append(
            {
                "qid": f"{nid}-Q{idx:02d}",
                "title": hk[:46],
                "question": hk,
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
                "source_anchors": anchors[:3],
            }
        )

    node: dict[str, Any] = {
        "id": nid,
        "track": "REPO",
        "title": str(pack["title"]),
        "anchors": anchors,
        "doc_path": "",
        "opening_question": str(pack["diagnostic_question"]),
        "active_qid": f"{nid}-Q01",
        "sub_questions": sub_qs,
        "topic_overview": str(pack["claim_vs_evidence"]),
        "my_topic_reflection": story,
        "tier_zone": "grounded",
        "pinned_review": False,
        "evidence_contract": f"Brag Doc · {git_info.get('selected_ref') or date.today().isoformat()}",
        "escalation_ladder": [
            {"tier": f"L{i+1}", "question": q}
            for i, q in enumerate(([pack["diagnostic_question"]] + hooks)[:4])
        ],
        "backfill_pack": {
            "framing": str(pack["claim_vs_evidence"]),
            "metrics": [str(m) for m in (pack.get("metrics") or [])[:4]],
            "incident_script": str(pack["incident_script"]),
            "rollback_plan": str(pack["rollback_plan"]),
        },
        "sandbox_type": "fault_lab",
    }
    node = ingestor._attach_default_spec(node)
    _ensure_node_defaults(node)
    ws.setdefault("nodes", []).insert(0, node)
    save_workspace(target_ws_id, ws)

    today_str = date.today().isoformat()
    metrics_md = "\n".join(f"- {m}" for m in (pack.get("metrics") or []))
    hooks_md = "\n".join(f"- {h}" for h in hooks)
    obsidian_md = prep_importer.redact_pii(
        f"---\n"
        f"date: {today_str}\n"
        f"node_id: {nid}\n"
        f"commit: {git_info.get('selected_ref') or 'N/A'}\n"
        f"tags: [interview-ammo, brag-doc]\n"
        f"---\n\n"
        f"# {pack['title']}\n\n"
        f"关联：[[Super-Interviewer]]\n\n"
        f"## 1. 证据锚点\n{pack['claim_vs_evidence']}\n\n"
        f"## 2. 原始 30 秒口述\n{story or '（基于 Git diff 提取）'}\n\n"
        f"## 3. 30 秒上场人话版\n> {pack['oral_script']}\n\n"
        f"## 4. 关键指标与回滚\n{metrics_md}\n- 回滚：{pack['rollback_plan']}\n\n"
        f"## 5. 面试官可能追问\n{hooks_md}\n"
    )

    return {
        "workspace_id": target_ws_id,
        "node": node,
        "obsidian_markdown": obsidian_md,
        "workspace_title": ws.get("title", target_ws_id),
    }


def _mock_debrief(company_tag: str, raw_debrief: str, code_ctx: list[dict[str, Any]], lang: str) -> list[dict[str, Any]]:
    lines = [ln.strip(" -*•\t0123456789.、）)") for ln in raw_debrief.splitlines() if len(ln.strip()) >= 6]
    picked = lines[:3] if lines else [raw_debrief.strip()[:120]]
    code_ref = f"{code_ctx[0]['file']}:{code_ctx[0]['start_line']}" if code_ctx else "核心实现"
    items: list[dict[str, Any]] = []
    for ln in picked:
        if lang == "en":
            items.append(
                {
                    "title": f"{company_tag or 'Real'} · {ln[:34]}",
                    "question": ln[:120],
                    "flaw_diagnosis": "Freezed under pressure without naming the exact guardrail, metric, or rollback path.",
                    "remedy_oral_script": (
                        f"Direct answer first: we solved this around {code_ref}. "
                        "To stop bad state or double work, we use an explicit atomic check and unique key. "
                        "If latency or errors spike, we alert right away and roll back via a feature switch."
                    ),
                    "anchors": [company_tag or "RealInterview", code_ref],
                    "follow_up_hooks": [
                        "What failed in production or staging when you first shipped it?",
                        "What alert tells you this broke before users complain?",
                    ],
                }
            )
        else:
            items.append(
                {
                    "title": f"{company_tag or '真机'} · {ln[:22]}",
                    "question": ln[:120],
                    "flaw_diagnosis": "真机追问时缺具体护栏/指标收口，导致听起来像只做过顺风路径。",
                    "remedy_oral_script": (
                        f"下次再被问到「{ln[:28]}」，直接按三句回："
                        f"① 先说最怕的业务事故；② 点出落地在 {code_ref} 的硬护栏（唯一约束/条件更新/熔断阈值）；"
                        "③ 收口讲告警指标和 2 分钟开关回滚方案。"
                    ),
                    "anchors": [company_tag or "真机复盘", code_ref],
                    "follow_up_hooks": [
                        "如果面试官顺着再问『并发撞车/下游超时怎么办』怎么接？",
                        "这里有没有哪部分是离线验证还没上全量流量的？",
                    ],
                }
            )
    return items


def ingest_post_interview_debrief(
    workspace_id: str | None,
    company_tag: str = "",
    raw_debrief: str = "",
    provider_id: str = "mock",
    lang: str = "zh",
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Turn a 3-minute post-interview stumble dump into a pinned `🔥 回马枪` node."""
    clean_text = prep_importer.redact_pii(str(raw_debrief or "").strip())
    if not clean_text:
        raise ValueError("请写下刚才真机面试里卡壳的问题或追问")
    clean_company = prep_importer.redact_pii(str(company_tag or "真机复盘").strip())[:24]

    target_ws_id = ensure_writable_private_workspace_id(workspace_id, "debrief")
    ws = load_workspace(target_ws_id)
    code_ctx = code_reader.fetch_jit_code_evidence(
        str(ws.get("repo_path") or ""),
        [],
        query_hint=clean_text,
        max_snippets=2,
    )
    lang_norm = "en" if str(lang or "zh").lower() == "en" else "zh"

    if provider_id == "mock":
        items = _mock_debrief(clean_company, clean_text, code_ctx, lang_norm)
    else:
        code_txt = "\n".join(f"[{s['file']}:{s['start_line']}]\n{s['snippet'][:500]}" for s in code_ctx)
        lang_hint = (
            "所有 remedy_oral_script 用 Simple Spoken Engineering English（主动语态短句）。"
            if lang_norm == "en"
            else "所有 remedy_oral_script 用去 AI 腔的 30 秒口语大白话。"
        )
        res = call_structured_json(
            provider_id=provider_id,
            system_prompt=(
                "你是面试战后 3 分钟急诊教练。从候选人刚面完的碎碎念里提炼 1-3 个最致命的卡壳点，"
                "给出『一句话破绽诊断』和『下次遇到怎么接的 30 秒补救人话版』。"
                f"\n{lang_hint}"
            ),
            user_prompt=(
                f"目标公司/轮次：{clean_company}\n"
                f"卡壳复盘原文：{clean_text[:2500]}\n"
                f"关联本地源码：{code_txt[:1500]}"
            ),
            schema=DEBRIEF_INGEST_SCHEMA,
            timeout_sec=75,
        )
        items = list(res.get("items") or [])[:3]

    if not items:
        items = _mock_debrief(clean_company, clean_text, code_ctx, lang_norm)

    # Persist into SQLite & star them so they surface first in future scouts
    target_db = db.init_db(workspace_id=target_ws_id, db_path=db_path)
    q_payload = [
        {
            "domain": f"真机复盘:{clean_company}",
            "tech_tags": (it.get("anchors") or [clean_company])[:4],
            "target_tier": "Real Interview",
            "question_stem": it["question"],
            "trap_point": it["flaw_diagnosis"],
            "production_cues": [it["remedy_oral_script"][:140]],
        }
        for it in items
    ]
    inserted_ids = db.upsert_questions(q_payload, source_kind="post_interview", workspace_id=target_ws_id, db_path=target_db)
    target_qids = inserted_ids or [
        db.make_question_id(p["domain"], p["question_stem"]) for p in q_payload
    ]
    starred_qids: list[str] = []
    for qid in target_qids:
        try:
            db.update_question_status(qid, "starred", workspace_id=target_ws_id, db_path=target_db)
            starred_qids.append(qid)
        except KeyError:
            pass

    nid = _next_prefixed_id(ws.get("nodes") or [], "REV")
    today_str = date.today().isoformat()
    sub_qs = []
    all_anchors: list[str] = [clean_company]
    for idx, it in enumerate(items, start=1):
        for a in it.get("anchors") or []:
            if a not in all_anchors:
                all_anchors.append(str(a))
        sub_qs.append(
            {
                "qid": f"{nid}-Q{idx:02d}",
                "title": str(it["title"]),
                "question": str(it["question"]),
                "is_core": True,
                "unlocked": True,  # Just stumbled in a real interview -> show remedy immediately
                "practiced": False,
                "best_score": None,
                "my_reflection": f"[{clean_company} 复盘] {clean_text[:200]}",
                "reference_answer": f"破绽诊断：{it['flaw_diagnosis']}\n\n下次补救话术：{it['remedy_oral_script']}",
                "oral_script": str(it["remedy_oral_script"]),
                "forged_from_my_words": str(it["remedy_oral_script"]),
                "last_flaw_diagnosis": str(it["flaw_diagnosis"]),
                "live_code_evidence": code_ctx if idx == 1 else [],
                "source_anchors": [str(a) for a in (it.get("anchors") or [])][:5],
            }
        )

    node: dict[str, Any] = {
        "id": nid,
        "track": "JD",
        "title": f"🔥 {clean_company} · 真机补救 ({len(items)}题)",
        "anchors": all_anchors[:6],
        "doc_path": "",
        "opening_question": str(items[0]["question"]),
        "active_qid": f"{nid}-Q01",
        "sub_questions": sub_qs,
        "topic_overview": f"来自 {clean_company} 真机面试复盘（{today_str}），已置顶进回马枪队首。",
        "my_topic_reflection": clean_text[:600],
        "tier_zone": "defensibility_risk",
        "pinned_review": True,
        "next_review_at": today_str,
        "evidence_contract": f"真机复盘 · {clean_company} ({today_str})",
        "escalation_ladder": [
            {"tier": f"L{i+1}", "question": str(it["question"])[:80]}
            for i, it in enumerate(items[:4])
        ],
        "backfill_pack": {
            "framing": f"针对 {clean_company} 失分点的 30 秒止损重答包。",
            "metrics": ["下次遇到同类追问 15 秒内抛出硬锚点", "主动补齐异常/回滚收口"],
            "incident_script": str(items[0]["flaw_diagnosis"]),
            "rollback_plan": "明日早起神圣窗闭卷重说一遍并点亮 Lv.4。",
        },
        "sandbox_type": "fault_lab",
    }
    node = ingestor._attach_default_spec(node)
    _ensure_node_defaults(node)
    ws.setdefault("nodes", []).insert(0, node)
    for it in items:
        ws.setdefault("blind_spots", []).append(
            {"node": nid, "text": f"[{clean_company}] {it['flaw_diagnosis'][:90]}", "date": today_str}
        )
    save_workspace(target_ws_id, ws)

    return {
        "workspace_id": target_ws_id,
        "node": node,
        "starred_qids": starred_qids,
        "workspace_title": ws.get("title", target_ws_id),
    }
