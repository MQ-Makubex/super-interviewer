"""Dual-workspace local JSON storage engine with zero external dependencies."""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
PRIVATE_DIR = ROOT_DIR / "private"
EXAMPLES_DIR = ROOT_DIR / "examples"

_LOCK_GUARD = threading.Lock()
_PATH_LOCKS: dict[str, threading.RLock] = {}


def _get_path_lock(path: Path) -> threading.RLock:
    key = str(path.resolve())
    with _LOCK_GUARD:
        lock = _PATH_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _PATH_LOCKS[key] = lock
        return lock

PERSONAL_FILE = PRIVATE_DIR / "personal_workspace.json"
DEMO_FILE = EXAMPLES_DIR / "demo_workspace.json"
PROVIDER_CONFIG_FILE = PRIVATE_DIR / "provider_config.json"

LEVEL_LABELS = {
    0: "未摸底",
    1: "模糊印象",
    2: "提示能顺",
    3: "逻辑已通",
    4: "可上场",
    5: "抗压王牌",
}

DEFAULT_PROVIDER_CONFIG: dict[str, Any] = {
    "default_provider": "auto",
    "openai_compat": {
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "qwen2.5:14b",
        "api_key": "",
    },
}


_PRIVATE_WS_RE = re.compile(r"^ws_[A-Za-z0-9_-]{1,40}$")


def available_workspaces() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if PERSONAL_FILE.exists():
        items.append(
            {
                "id": "personal",
                "label": "个人实战库（private · Git 已隔离）",
                "is_private": True,
            }
        )
    if PRIVATE_DIR.exists():
        for ws_file in sorted(PRIVATE_DIR.glob("ws_*.json")):
            stem = ws_file.stem
            if not _PRIVATE_WS_RE.match(stem):
                continue
            title = stem
            try:
                meta = json.loads(ws_file.read_text(encoding="utf-8"))
                title = str(meta.get("title") or stem).strip()
            except (OSError, json.JSONDecodeError):
                pass
            items.append(
                {
                    "id": stem,
                    "label": f"{title}（private · 独立实战库）",
                    "is_private": True,
                }
            )
    if DEMO_FILE.exists():
        items.append(
            {
                "id": "demo",
                "label": "开源示例库（FlashMall / VisionEdge Demo）",
                "is_private": False,
            }
        )
    return items


def resolve_workspace_path(workspace_id: str | None = None) -> tuple[str, Path]:
    ws_id = str(workspace_id or "").strip()
    if ws_id == "demo" and DEMO_FILE.exists():
        return "demo", DEMO_FILE
    if ws_id == "personal":
        return "personal", PERSONAL_FILE
    if _PRIVATE_WS_RE.match(ws_id):
        return ws_id, PRIVATE_DIR / f"{ws_id}.json"
    if PERSONAL_FILE.exists():
        return "personal", PERSONAL_FILE
    return "demo", DEMO_FILE


def ensure_writable_private_workspace_id(
    requested_id: str | None = None,
    new_title: str = "",
) -> str:
    """Guarantee cold-start onboarding NEVER pollutes `demo` or overwrites an existing workspace."""
    req = str(requested_id or "").strip()
    if req in ("", "demo", "new"):
        if not PERSONAL_FILE.exists():
            return "personal"
        slug = re.sub(r"[^a-z0-9]+", "_", new_title.lower()).strip("_")[:18]
        stamp = datetime.now().strftime("%m%d_%H%M%S")
        return f"ws_{slug}_{stamp}" if slug else f"ws_{stamp}"
    if req == "personal" or _PRIVATE_WS_RE.match(req):
        return req
    stamp = datetime.now().strftime("%m%d_%H%M%S")
    return f"ws_{stamp}"


def load_workspace(workspace_id: str | None = None) -> dict[str, Any]:
    resolved_id, path = resolve_workspace_path(workspace_id)
    if not path.exists():
        data: dict[str, Any] = {
            "version": 1,
            "workspace_id": resolved_id,
            "title": "Super Interviewer Workspace",
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "sessions_count": 0,
            "repo_path": "",
            "resume_summary": "",
            "target_jd": "",
            "evidence_map_summary": {},
            "honesty_rules": [],
            "nodes": [],
            "jd_sprints": [],
            "blind_spots": [],
            "mock_exams": [],
        }
        return data
    data = json.loads(path.read_text(encoding="utf-8"))
    data.setdefault("workspace_id", resolved_id)
    data.setdefault("sessions_count", 0)
    data.setdefault("repo_path", "")
    data.setdefault("resume_summary", "")
    data.setdefault("target_jd", "")
    data.setdefault("evidence_map_summary", {})
    data.setdefault("honesty_rules", [])
    data.setdefault("nodes", [])
    data.setdefault("jd_sprints", [])
    data.setdefault("blind_spots", [])
    data.setdefault("mock_exams", [])
    data.setdefault("applied_sync_ids", [])
    for node in data["nodes"]:
        _ensure_node_defaults(node)
    return data


def _ensure_node_defaults(node: dict[str, Any]) -> None:
    node.setdefault("level", 0)
    node.setdefault("anchors", [])
    node.setdefault("doc_path", "")
    node.setdefault("opening_question", f"先用两句话讲讲「{node.get('title', '')}」解决的核心问题？")
    node.setdefault("last_practiced_at", None)
    node.setdefault("next_review_at", None)
    node.setdefault("notes", "")
    node.setdefault("sandbox_type", "split_penny")
    node.setdefault("sandbox_config", {})
    node.setdefault("sandbox_spec", {})
    node.setdefault("tier_zone", "grounded")
    node.setdefault("pinned_review", False)
    node.setdefault("evidence_contract", "")
    node.setdefault("escalation_ladder", [])
    node.setdefault("backfill_pack", {})
    node.setdefault("ladder_step", 0)
    node.setdefault("topic_overview", "")
    node.setdefault("my_topic_reflection", "")
    node.setdefault("sub_questions", [])
    if isinstance(node.get("sub_questions"), list) and node["sub_questions"]:
        valid_qids: list[str] = []
        has_explicit_core = any(
            isinstance(sq, dict) and "is_core" in sq for sq in node["sub_questions"]
        )
        for idx, sq in enumerate(node["sub_questions"], start=1):
            if not isinstance(sq, dict):
                continue
            sq.setdefault("qid", f"{node.get('id', 'N')}-Q{idx:02d}")
            sq.setdefault("title", f"子题 {idx}")
            sq.setdefault("question", sq.get("title", ""))
            sq.setdefault("my_reflection", "")
            sq.setdefault("reference_answer", "")
            sq.setdefault("oral_script", "")
            sq.setdefault("forged_from_my_words", "")
            sq.setdefault("last_flaw_diagnosis", "")
            sq.setdefault("live_code_evidence", [])
            sq.setdefault("source_anchors", [])
            sq["is_core"] = bool(sq.get("is_core", False)) if has_explicit_core else (idx <= 2)
            sq["practiced"] = bool(sq.get("practiced", False))
            sq["unlocked"] = bool(sq.get("unlocked", False) or sq["practiced"])
            sq.setdefault("best_score", None)
            valid_qids.append(str(sq["qid"]))
        if not node.get("active_qid") or str(node.get("active_qid")) not in valid_qids:
            node["active_qid"] = valid_qids[0] if valid_qids else ""
        if not str(node.get("opening_question") or "").strip():
            active_sq = get_active_sub_question(node)
            if active_sq:
                node["opening_question"] = str(active_sq.get("question") or "")
    else:
        node.setdefault("active_qid", "")
    node.setdefault("before_answer", "")
    node.setdefault("before_score", None)
    node.setdefault("after_score", None)
    node.setdefault("after_skeleton", [])
    node.setdefault("stuck_turns", 0)
    node.setdefault(
        "rubric",
        {
            "principle_ok": False,
            "evidence_ok": False,
            "fallback_ok": False,
            "honesty_ok": True,
        },
    )
    node.setdefault("history", [])


def get_active_sub_question(node: dict[str, Any]) -> dict[str, Any] | None:
    sub_qs = node.get("sub_questions") or []
    if not sub_qs:
        return None
    active_qid = str(node.get("active_qid") or "")
    for sq in sub_qs:
        if str(sq.get("qid") or "") == active_qid:
            return sq
    return sub_qs[0]


def select_node_question(
    workspace_id: str | None,
    node_id: str,
    qid: str,
    reset_chat: bool = False,
) -> dict[str, Any]:
    data = load_workspace(workspace_id)
    node = get_node(data, node_id)
    if node is None:
        raise KeyError(f"未找到节点: {node_id}")
    sub_qs = node.get("sub_questions") or []
    target_idx = -1
    target_sq: dict[str, Any] | None = None
    for idx, sq in enumerate(sub_qs, start=1):
        if str(sq.get("qid") or "") == qid:
            target_idx = idx
            target_sq = sq
            break
    if target_sq is None:
        raise KeyError(f"节点 {node_id} 下未找到子题: {qid}")

    node["active_qid"] = str(target_sq["qid"])
    node["opening_question"] = str(target_sq.get("question") or target_sq.get("title") or "")
    node["stuck_turns"] = 0
    if reset_chat:
        node["history"] = []
    elif node.get("history"):
        node["history"].append(
            {
                "role": "interviewer",
                "ack": f"🎯 已切换至本关第 {target_idx}/{len(sub_qs)} 题：{target_sq.get('title', '')}",
                "next_question": node["opening_question"],
                "reveal_explanation": "",
                "score": None,
            }
        )
    save_workspace(data["workspace_id"], data)
    return {"workspace_id": data["workspace_id"], "node": node}


def save_node_reflection(
    workspace_id: str | None,
    node_id: str,
    my_topic_reflection: str | None = None,
    qid: str | None = None,
    my_reflection: str | None = None,
) -> dict[str, Any]:
    data = load_workspace(workspace_id)
    node = get_node(data, node_id)
    if node is None:
        raise KeyError(f"未找到节点: {node_id}")
    if my_topic_reflection is not None:
        node["my_topic_reflection"] = str(my_topic_reflection)
    if my_reflection is not None:
        sub_qs = node.get("sub_questions") or []
        target_qid = str(qid or node.get("active_qid") or "")
        for sq in sub_qs:
            if str(sq.get("qid") or "") == target_qid:
                sq["my_reflection"] = str(my_reflection)
                break
    save_workspace(data["workspace_id"], data)
    return {"workspace_id": data["workspace_id"], "node": node}


def read_node_manual(workspace_id: str | None, node_id: str) -> dict[str, Any]:
    from core.prep_importer import redact_pii

    data = load_workspace(workspace_id)
    node = get_node(data, node_id)
    if node is None:
        raise KeyError(f"未找到节点: {node_id}")
    doc_path = str(node.get("doc_path") or "").strip()
    if not doc_path:
        raise ValueError("该关卡暂未关联本地复盘手册")
    resolved = Path(doc_path).resolve()
    raw_str = str(resolved)
    blocked_markers = ("_敏感", ".ssh", ".aws", ".env", "id_rsa", "credentials")
    if any(m in raw_str for m in blocked_markers):
        raise ValueError("安全策略拦截：禁止读取敏感路径")
    if resolved.suffix.lower() != ".md" or not resolved.is_file():
        raise ValueError(f"手册文件不存在或非 Markdown：{resolved.name}")
    content = redact_pii(resolved.read_text(encoding="utf-8", errors="ignore"))
    return {
        "node_id": node["id"],
        "title": node["title"],
        "doc_path": resolved.name,
        "content": content,
    }


def save_workspace(workspace_id: str | None, data: dict[str, Any]) -> Path:
    resolved_id, path = resolve_workspace_path(workspace_id or data.get("workspace_id"))
    lock = _get_path_lock(path)
    with lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        data["workspace_id"] = resolved_id
        data["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
        if resolved_id != "demo" and path.is_file():
            bak_path = path.with_name(path.name + ".bak")
            try:
                shutil.copy2(str(path), str(bak_path))
            except OSError:
                pass
        payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        tmp_name = ""
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=str(path.parent),
                prefix=".tmp_",
                suffix=".json",
                delete=False,
            ) as tmp:
                tmp_name = tmp.name
                tmp.write(payload)
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(tmp_name, str(path))
            tmp_name = ""
        finally:
            if tmp_name and os.path.exists(tmp_name):
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
    return path


def get_node(data: dict[str, Any], node_id: str) -> dict[str, Any] | None:
    target = node_id.strip().upper()
    for node in data.get("nodes", []):
        if str(node.get("id", "")).upper() == target:
            _ensure_node_defaults(node)
            return node
    return None


def update_node_level(
    workspace_id: str | None,
    node_id: str,
    level: int,
    note: str = "",
    blind_spot: str = "",
    review_days: int | None = None,
) -> dict[str, Any]:
    data = load_workspace(workspace_id)
    node = get_node(data, node_id)
    if node is None:
        raise KeyError(f"Node not found: {node_id}")

    today = date.today()
    lvl = max(0, min(5, int(level)))
    node["level"] = lvl
    node["last_practiced_at"] = today.isoformat()

    if review_days is not None:
        node["next_review_at"] = None if review_days <= 0 else (today + timedelta(days=review_days)).isoformat()
    elif lvl >= 4:
        node["next_review_at"] = (today + timedelta(days=3)).isoformat()
    elif lvl in (1, 2, 3):
        node["next_review_at"] = (today + timedelta(days=1)).isoformat()

    if note.strip():
        node["notes"] = note.strip()

    if blind_spot.strip():
        data.setdefault("blind_spots", []).append(
            {
                "node": node["id"],
                "text": blind_spot.strip(),
                "date": today.isoformat(),
            }
        )

    data["sessions_count"] = int(data.get("sessions_count", 0)) + 1
    save_workspace(data["workspace_id"], data)
    return node


def add_nodes_group(
    workspace_id: str | None,
    track: str,
    sprint_title: str,
    raw_nodes: list[dict[str, Any]],
) -> list[str]:
    data = load_workspace(workspace_id)
    prefix = "REPO" if track.upper() == "REPO" else "JD"
    existing = [n for n in data.get("nodes", []) if str(n.get("track", "")).upper() == prefix]
    start_idx = len(existing) + 1
    created_ids: list[str] = []
    today_str = date.today().isoformat()

    for idx, item in enumerate(raw_nodes, start=start_idx):
        nid = str(item.get("id") or f"{prefix}{idx}")
        node: dict[str, Any] = {
            "id": nid,
            "track": prefix,
            "title": str(item["title"]),
            "anchors": [str(a) for a in item.get("anchors", [])],
            "doc_path": str(item.get("doc_path", "")),
            "opening_question": str(
                item.get("opening_question")
                or f"针对「{item['title']}」，先说说你在项目里解决的核心问题与取舍？"
            ),
            "sandbox_type": str(item.get("sandbox_type") or "fault_lab"),
            "sandbox_config": dict(item.get("sandbox_config") or {}),
            "sandbox_spec": dict(item.get("sandbox_spec") or {}),
            "tier_zone": str(item.get("tier_zone") or "grounded"),
            "evidence_contract": str(item.get("evidence_contract") or ""),
            "escalation_ladder": [dict(x) if isinstance(x, dict) else {"tier": f"L{i+1}", "question": str(x)} for i, x in enumerate(item.get("escalation_ladder") or [])],
            "backfill_pack": dict(item.get("backfill_pack") or {}),
            "ladder_step": int(item.get("ladder_step") or 0),
            "level": 0,
            "last_practiced_at": None,
            "next_review_at": today_str,
            "notes": f"{sprint_title}",
        }
        _ensure_node_defaults(node)
        data["nodes"].append(node)
        created_ids.append(nid)

    data.setdefault("jd_sprints", []).append(
        {
            "title": sprint_title,
            "track": prefix,
            "created_at": today_str,
            "node_ids": created_ids,
        }
    )
    save_workspace(data["workspace_id"], data)
    return created_ids


def load_provider_config() -> dict[str, Any]:
    if not PROVIDER_CONFIG_FILE.exists():
        return json.loads(json.dumps(DEFAULT_PROVIDER_CONFIG))
    try:
        cfg = json.loads(PROVIDER_CONFIG_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return json.loads(json.dumps(DEFAULT_PROVIDER_CONFIG))
    merged = json.loads(json.dumps(DEFAULT_PROVIDER_CONFIG))
    merged.update(cfg)
    if isinstance(cfg.get("openai_compat"), dict):
        merged["openai_compat"].update(cfg["openai_compat"])
    return merged


def save_provider_config(cfg: dict[str, Any]) -> None:
    PRIVATE_DIR.mkdir(parents=True, exist_ok=True)
    current = load_provider_config()
    if "default_provider" in cfg:
        current["default_provider"] = str(cfg["default_provider"])
    if isinstance(cfg.get("openai_compat"), dict):
        current["openai_compat"].update(cfg["openai_compat"])
    PROVIDER_CONFIG_FILE.write_text(
        json.dumps(current, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def merge_offline_sync_ops(
    workspace_id: str | None,
    ops: list[dict[str, Any]],
    provider_id: str = "mock",
) -> dict[str, Any]:
    """Idempotently merge queued offline/Direct-API mobile operations into a private workspace."""
    from core import lifecycle

    resolved_id, _ = resolve_workspace_path(workspace_id)
    if resolved_id == "demo":
        all_ids = [str(op.get("op_id") or "").strip() for op in (ops or []) if isinstance(op, dict)]
        return {
            "ok": False,
            "workspace_id": "demo",
            "applied_ids": [],
            "skipped_ids": [i for i in all_ids if i],
            "errors": [],
            "warning": "开源示例库 demo 为只读，请切到个人实战库后再同步离线记录。",
        }

    data = load_workspace(resolved_id)
    applied_existing = [str(x) for x in (data.get("applied_sync_ids") or []) if str(x).strip()]
    applied_set = set(applied_existing)
    applied_ids: list[str] = []
    skipped_ids: list[str] = []
    errors: list[str] = []
    dirty = False
    today = date.today()
    today_str = today.isoformat()

    for op in ops or []:
        if not isinstance(op, dict):
            continue
        op_id = str(op.get("op_id") or "").strip()
        if not op_id:
            errors.append("跳过缺少 op_id 的同步项")
            continue
        if op_id in applied_set:
            skipped_ids.append(op_id)
            continue

        op_type = str(op.get("type") or "").strip()
        try:
            if op_type == "drill_sync":
                node_id = str(op.get("node_id") or "").strip()
                node = get_node(data, node_id)
                if node is None:
                    errors.append(f"{op_id}: 未找到节点 {node_id}")
                    continue
                user_text = str(op.get("answer") or "").strip()
                if user_text:
                    node.setdefault("history", []).append(
                        {
                            "role": "user",
                            "text": user_text,
                            "is_oral_final": bool(op.get("is_oral_final", False)),
                            "offline_sync": True,
                        }
                    )
                interviewer_turn = op.get("turn")
                if isinstance(interviewer_turn, dict):
                    node.setdefault("history", []).append(
                        {
                            "role": "interviewer",
                            "ack": str(interviewer_turn.get("ack") or ""),
                            "next_question": str(interviewer_turn.get("next_question") or ""),
                            "reveal_explanation": str(interviewer_turn.get("reveal_explanation") or ""),
                            "honesty_warning": str(interviewer_turn.get("honesty_warning") or ""),
                            "buzzword_traps": list(interviewer_turn.get("buzzword_traps") or []),
                            "score": interviewer_turn.get("score"),
                            "offline_sync": True,
                        }
                    )
                new_level_raw = op.get("new_level")
                if new_level_raw is not None:
                    lvl = max(0, min(5, int(new_level_raw)))
                    node["level"] = max(int(node.get("level") or 0), lvl)
                rubric_in = op.get("rubric")
                if isinstance(rubric_in, dict):
                    rb = node.setdefault(
                        "rubric",
                        {
                            "principle_ok": False,
                            "evidence_ok": False,
                            "fallback_ok": False,
                            "honesty_ok": True,
                        },
                    )
                    for key in ("principle_ok", "evidence_ok", "fallback_ok"):
                        if key in rubric_in:
                            rb[key] = bool(rb.get(key) or rubric_in.get(key))
                    if "honesty_ok" in rubric_in:
                        rb["honesty_ok"] = bool(rubric_in.get("honesty_ok"))

                target_qid = str(op.get("sub_qid") or node.get("active_qid") or "").strip()
                sq = None
                for cand in node.get("sub_questions") or []:
                    if str(cand.get("qid") or "") == target_qid:
                        sq = cand
                        break
                if sq is None and node.get("sub_questions"):
                    sq = get_active_sub_question(node)
                if sq is not None:
                    sq["unlocked"] = True
                    sq["practiced"] = True
                    score_val = op.get("score")
                    if score_val is None and isinstance(interviewer_turn, dict):
                        score_val = interviewer_turn.get("score")
                    if isinstance(score_val, (int, float)):
                        old_best = sq.get("best_score")
                        new_best = int(round(score_val))
                        sq["best_score"] = new_best if old_best is None else max(int(old_best), new_best)
                    forged = str(op.get("forged_from_my_words") or "").strip()
                    if forged:
                        sq["forged_from_my_words"] = forged
                    flaw = str(op.get("last_flaw_diagnosis") or "").strip()
                    if flaw:
                        sq["last_flaw_diagnosis"] = flaw

                after_skel = op.get("after_skeleton")
                if isinstance(after_skel, list) and after_skel:
                    node["after_skeleton"] = [str(x) for x in after_skel[:6]]
                if op.get("score") is not None:
                    node["after_score"] = int(round(float(op["score"])))
                    if node.get("before_score") is None and user_text:
                        node["before_score"] = node["after_score"]
                        node["before_answer"] = user_text[:280]
                node["last_practiced_at"] = today_str
                node["next_review_at"] = (
                    today + timedelta(days=3 if int(node.get("level") or 0) >= 4 else 1)
                ).isoformat()
                data["sessions_count"] = int(data.get("sessions_count") or 0) + 1
                dirty = True

            elif op_type == "reflection":
                node_id = str(op.get("node_id") or "").strip()
                node = get_node(data, node_id)
                if node is None:
                    errors.append(f"{op_id}: 未找到节点 {node_id}")
                    continue
                if op.get("my_topic_reflection") is not None:
                    node["my_topic_reflection"] = str(op.get("my_topic_reflection"))
                if op.get("my_reflection") is not None:
                    target_qid = str(op.get("qid") or node.get("active_qid") or "")
                    for sq in node.get("sub_questions") or []:
                        if str(sq.get("qid") or "") == target_qid:
                            sq["my_reflection"] = str(op.get("my_reflection"))
                            break
                dirty = True

            elif op_type == "debrief":
                if dirty:
                    data["applied_sync_ids"] = (applied_existing + applied_ids)[-500:]
                    save_workspace(resolved_id, data)
                    dirty = False
                lifecycle.ingest_post_interview_debrief(
                    workspace_id=resolved_id,
                    company_tag=str(op.get("company_tag") or ""),
                    raw_debrief=str(op.get("raw_debrief") or ""),
                    provider_id=provider_id,
                    lang=str(op.get("lang") or "zh"),
                )
                data = load_workspace(resolved_id)
                applied_existing = [str(x) for x in (data.get("applied_sync_ids") or []) if str(x).strip()]

            elif op_type == "brag":
                if dirty:
                    data["applied_sync_ids"] = (applied_existing + applied_ids)[-500:]
                    save_workspace(resolved_id, data)
                    dirty = False
                lifecycle.capture_brag_milestone(
                    workspace_id=resolved_id,
                    repo_path="",
                    commit_ref="",
                    raw_story=str(op.get("raw_story") or ""),
                    provider_id=provider_id,
                    lang=str(op.get("lang") or "zh"),
                )
                data = load_workspace(resolved_id)
                applied_existing = [str(x) for x in (data.get("applied_sync_ids") or []) if str(x).strip()]

            else:
                errors.append(f"{op_id}: 不支持的同步类型 {op_type}")
                continue

            applied_ids.append(op_id)
            applied_set.add(op_id)
        except Exception as exc:
            errors.append(f"{op_id}: {exc}")

    merged_ids: list[str] = []
    seen_ids: set[str] = set()
    for item in applied_existing + applied_ids:
        if item and item not in seen_ids:
            merged_ids.append(item)
            seen_ids.add(item)
    data["applied_sync_ids"] = merged_ids[-500:]
    save_workspace(resolved_id, data)
    return {
        "ok": True,
        "workspace_id": resolved_id,
        "applied_ids": applied_ids,
        "skipped_ids": skipped_ids,
        "errors": errors,
        "workspace": data,
    }
