#!/usr/bin/env python3
"""CLI helper for the interview-intel-scout skill."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core import db, scout  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser(description="Interview Intel Scout CLI")
    p.add_argument("--workspace", default=None)
    sub = p.add_subparsers(dest="cmd", required=True)

    p_prev = sub.add_parser("preview", help="Scan repo smells + git fixes and infer domain")
    p_prev.add_argument("--repo", default="")
    p_prev.add_argument("--resume", default="")
    p_prev.add_argument("--jd", default="")

    p_paste = sub.add_parser("paste", help="Ingest pasted interview notes into SQLite")
    p_paste.add_argument("--domain", default="")
    p_paste.add_argument("--text", required=True)
    p_paste.add_argument("--provider", default="mock")
    p_paste.add_argument("--graft", action="store_true")

    sub.add_parser("stats", help="Show SQLite domain question bank stats")

    args = p.parse_args()
    if args.cmd == "preview":
        out = scout.preview_evidence(args.repo, args.resume, args.jd)
    elif args.cmd == "paste":
        out = scout.ingest_pasted_notes(
            workspace_id=args.workspace,
            raw_notes=args.text,
            domain=args.domain,
            provider_id=args.provider,
            graft_to_workspace=args.graft,
        )
    else:
        out = db.get_bank_stats(workspace_id=args.workspace)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
