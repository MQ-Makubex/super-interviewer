"""Dual-workspace local JSON storage engine with zero external dependencies."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
PRIVATE_DIR = ROOT_DIR / "private"
EXAMPLES_DIR = ROOT_DIR / "examples"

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
    if workspace_id == "demo" and DEMO_FILE.exists():
        return "demo", DEMO_FILE
    if workspace_id == "personal" and PERSONAL_FILE.exists():
        return "personal", PERSONAL_FILE
    if PERSONAL_FILE.exists():
        return "personal", PERSONAL_FILE
    return "demo", DEMO_FILE


def load_workspace(workspace_id: str | None = None) -> dict[str, Any]:
    resolved_id, path = resolve_workspace_path(workspace_id)
    if not path.exists():
        data: dict[str, Any] = {
            "version": 1,
            "workspace_id": resolved_id,
            "title": "Super Interviewer Workspace",
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "sessions_count": 0,
            "honesty_rules": [],
            "nodes": [],
            "jd_sprints": [],
            "blind_spots": [],
        }
        return data
    data = json.loads(path.read_text(encoding="utf-8"))
    data.setdefault("workspace_id", resolved_id)
    data.setdefault("sessions_count", 0)
    data.setdefault("honesty_rules", [])
    data.setdefault("nodes", [])
    data.setdefault("jd_sprints", [])
    data.setdefault("blind_spots", [])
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
    node.setdefault("evidence_contract", "")
    node.setdefault("escalation_ladder", [])
    node.setdefault("backfill_pack", {})
    node.setdefault("ladder_step", 0)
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


def save_workspace(workspace_id: str | None, data: dict[str, Any]) -> Path:
    resolved_id, path = resolve_workspace_path(workspace_id or data.get("workspace_id"))
    path.parent.mkdir(parents=True, exist_ok=True)
    data["workspace_id"] = resolved_id
    data["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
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
