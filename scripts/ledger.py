#!/usr/bin/env python3
"""Super Interviewer CLI ledger (compatible with SKILL.md & dual workspaces)."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.storage import (  # noqa: E402
    LEVEL_LABELS,
    add_nodes_group,
    load_workspace,
    update_node_level,
)


def progress_bar(level: int) -> str:
    lvl = max(0, min(5, int(level)))
    return "▓" * lvl + "░" * (5 - lvl)


def cmd_status(args: argparse.Namespace) -> None:
    data = load_workspace(args.workspace)
    today_str = date.today().isoformat()
    nodes = data["nodes"]
    total = len(nodes)
    ready = sum(1 for n in nodes if int(n.get("level", 0)) >= 4)
    dues = [n for n in nodes if n.get("next_review_at") and n["next_review_at"] <= today_str]

    print(f"=== Super Interviewer · {data.get('title', data['workspace_id'])} ===")
    print(f"工作区：{data['workspace_id']} ｜ 更新于 {data.get('updated_at', '-')}")
    print(f"通关进度（Lv.4+ 可上场）：{ready} / {total} ｜ 到期回马枪：{len(dues)} ｜ 累计过招：{data.get('sessions_count', 0)} 次")
    print()

    for code, name in [
        ("B", "Track B｜后端与交易架构"),
        ("A", "Track A｜AI / 视觉工程"),
        ("REPO", "Track REPO｜本地代码库取证"),
        ("JD", "Track JD｜48h 突击考点"),
    ]:
        t_nodes = [n for n in nodes if n.get("track") == code]
        if not t_nodes:
            continue
        print(name)
        for n in t_nodes:
            lvl = int(n.get("level", 0))
            due_flag = " [到期复习!]" if (n.get("next_review_at") and n["next_review_at"] <= today_str) else ""
            print(f"  [{n['id']}] {progress_bar(lvl)} Lv.{lvl}/5 ({LEVEL_LABELS.get(lvl, lvl)}) {n['title']}{due_flag}")
        print()

    spots = data.get("blind_spots", [])[-3:]
    if spots:
        print("最近暴露的卡壳盲区：")
        for s in reversed(spots):
            print(f"  - [{s['node']}] {s['text']} ({s['date']})")


def cmd_update(args: argparse.Namespace) -> None:
    node = update_node_level(
        workspace_id=args.workspace,
        node_id=args.node,
        level=args.level,
        note=args.note,
        blind_spot=args.blind_spot,
        review_days=args.review_days,
    )
    lvl = int(node["level"])
    print(f"UPDATED [{node['id']}] {progress_bar(lvl)} Lv.{lvl}/5 ({LEVEL_LABELS[lvl]}) {node['title']}")
    if node.get("next_review_at"):
        print(f"下次回马枪：{node['next_review_at']}")


def cmd_add_jd(args: argparse.Namespace) -> None:
    items = json.loads(args.nodes_json)
    created = add_nodes_group(args.workspace, "JD", f"JD 突击：{args.title}", items)
    print(f"ADDED JD 突击「{args.title}」：{', '.join(created)}")


def main() -> None:
    p = argparse.ArgumentParser(description="Super Interviewer local progress ledger CLI")
    p.add_argument("--workspace", default=None, help="personal or demo (auto-detect if omitted)")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_status = sub.add_parser("status", help="Show mastery progress and due reviews")
    p_status.set_defaults(func=cmd_status)

    p_update = sub.add_parser("update", help="Update mastery level for a node")
    p_update.add_argument("--node", required=True)
    p_update.add_argument("--level", required=True, type=int)
    p_update.add_argument("--note", default="")
    p_update.add_argument("--blind-spot", default="")
    p_update.add_argument("--review-days", type=int, default=None)
    p_update.set_defaults(func=cmd_update)

    p_jd = sub.add_parser("add-jd", help="Add 48h JD sprint nodes")
    p_jd.add_argument("--title", required=True)
    p_jd.add_argument("--nodes-json", required=True)
    p_jd.set_defaults(func=cmd_add_jd)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
