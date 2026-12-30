"""SQLite-backed domain question bank engine (zero external dependencies).

Stores reusable high-signal interview mother questions and production incident
traps discovered via web scout, manual paste, code probes, or curated seeds.
Personal databases live strictly under gitignored `private/`.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from core.storage import EXAMPLES_DIR, PRIVATE_DIR

SEED_FILE = EXAMPLES_DIR / "seed_questions.json"
PERSONAL_DB = PRIVATE_DIR / "interviewer.db"
DEMO_DB = PRIVATE_DIR / "demo_interviewer.db"
_INITIALIZED_DBS: set[str] = set()


def resolve_db_path(workspace_id: str | None = None, db_path: Path | None = None) -> Path:
    if db_path is not None:
        return Path(db_path)
    if workspace_id == "demo":
        return DEMO_DB
    return PERSONAL_DB


def make_question_id(domain: str, question_stem: str) -> str:
    norm = f"{domain.strip().lower()}::{' '.join(question_stem.strip().lower().split())}"
    return "q_" + hashlib.sha1(norm.encode("utf-8")).hexdigest()[:12]


def _connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
    except sqlite3.Error:
        pass
    return conn


def init_db(
    workspace_id: str | None = None,
    db_path: Path | None = None,
    load_seeds: bool = True,
) -> Path:
    target = resolve_db_path(workspace_id, db_path)
    cache_key = f"{target.resolve()}::{int(load_seeds)}"
    if cache_key in _INITIALIZED_DBS and target.is_file():
        return target
    with _connect(target) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS domain_questions (
                id TEXT PRIMARY KEY,
                domain TEXT NOT NULL,
                tech_tags TEXT NOT NULL DEFAULT '[]',
                target_tier TEXT NOT NULL DEFAULT 'Senior+',
                source_kind TEXT NOT NULL DEFAULT 'seed',
                question_stem TEXT NOT NULL,
                trap_point TEXT NOT NULL DEFAULT '',
                production_cues TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'active',
                hit_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_dq_domain_status ON domain_questions(domain, status)"
        )
        conn.commit()

    if load_seeds and SEED_FILE.exists():
        try:
            seeds = json.loads(SEED_FILE.read_text(encoding="utf-8"))
            if isinstance(seeds, list):
                upsert_questions(seeds, source_kind="seed", workspace_id=workspace_id, db_path=target)
        except (OSError, json.JSONDecodeError):
            pass
    _INITIALIZED_DBS.add(cache_key)
    return target


def upsert_questions(
    items: list[dict[str, Any]],
    source_kind: str = "web_scout",
    workspace_id: str | None = None,
    db_path: Path | None = None,
) -> list[str]:
    target = resolve_db_path(workspace_id, db_path)
    if not target.exists():
        init_db(workspace_id=workspace_id, db_path=target, load_seeds=False)
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    inserted_ids: list[str] = []

    with _connect(target) as conn:
        for item in items:
            stem = str(item.get("question_stem") or "").strip()
            domain = str(item.get("domain") or "通用后端与AI架构").strip()
            if not stem:
                continue
            qid = str(item.get("id") or make_question_id(domain, stem))
            tags = [str(t).strip() for t in (item.get("tech_tags") or []) if str(t).strip()]
            cues = [str(c).strip() for c in (item.get("production_cues") or []) if str(c).strip()]
            tier = str(item.get("target_tier") or "Senior+").strip()
            trap = str(item.get("trap_point") or "").strip()
            sk = str(item.get("source_kind") or source_kind).strip()

            cur = conn.execute(
                """
                INSERT OR IGNORE INTO domain_questions
                (id, domain, tech_tags, target_tier, source_kind, question_stem, trap_point, production_cues, status, hit_count, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', 0, ?)
                """,
                (
                    qid,
                    domain,
                    json.dumps(tags, ensure_ascii=False),
                    tier,
                    sk,
                    stem,
                    trap,
                    json.dumps(cues, ensure_ascii=False),
                    now,
                ),
            )
            if cur.rowcount > 0:
                inserted_ids.append(qid)
        conn.commit()
    return inserted_ids


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "domain": row["domain"],
        "tech_tags": json.loads(row["tech_tags"] or "[]"),
        "target_tier": row["target_tier"],
        "source_kind": row["source_kind"],
        "question_stem": row["question_stem"],
        "trap_point": row["trap_point"],
        "production_cues": json.loads(row["production_cues"] or "[]"),
        "status": row["status"],
        "hit_count": int(row["hit_count"] or 0),
        "created_at": row["created_at"],
    }


def list_questions(
    workspace_id: str | None = None,
    domain: str = "",
    status: str = "",
    limit: int = 100,
    db_path: Path | None = None,
) -> list[dict[str, Any]]:
    target = init_db(workspace_id=workspace_id, db_path=db_path)
    clauses: list[str] = []
    params: list[Any] = []
    if domain.strip():
        clauses.append("domain = ?")
        params.append(domain.strip())
    if status.strip():
        clauses.append("status = ?")
        params.append(status.strip())
    else:
        clauses.append("status != 'blacklisted'")

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = (
        f"SELECT * FROM domain_questions {where} "
        "ORDER BY CASE status WHEN 'starred' THEN 0 WHEN 'active' THEN 1 ELSE 2 END, "
        "hit_count DESC, created_at DESC LIMIT ?"
    )
    params.append(max(1, min(500, int(limit))))
    with _connect(target) as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_row_to_dict(r) for r in rows]


def get_question(
    qid: str,
    workspace_id: str | None = None,
    db_path: Path | None = None,
) -> dict[str, Any] | None:
    target = init_db(workspace_id=workspace_id, db_path=db_path)
    with _connect(target) as conn:
        row = conn.execute("SELECT * FROM domain_questions WHERE id = ?", (qid,)).fetchone()
    return _row_to_dict(row) if row else None


def update_question_status(
    qid: str,
    status: str,
    workspace_id: str | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    if status not in ("active", "starred", "blacklisted"):
        raise ValueError(f"非法状态：{status}（仅支持 active / starred / blacklisted）")
    target = init_db(workspace_id=workspace_id, db_path=db_path)
    with _connect(target) as conn:
        cur = conn.execute(
            "UPDATE domain_questions SET status = ? WHERE id = ?", (status, qid)
        )
        conn.commit()
        if cur.rowcount == 0:
            raise KeyError(f"未找到母题：{qid}")
        row = conn.execute("SELECT * FROM domain_questions WHERE id = ?", (qid,)).fetchone()
    return _row_to_dict(row)


def increment_hit(
    qid: str,
    workspace_id: str | None = None,
    db_path: Path | None = None,
) -> None:
    target = init_db(workspace_id=workspace_id, db_path=db_path)
    with _connect(target) as conn:
        conn.execute(
            "UPDATE domain_questions SET hit_count = hit_count + 1 WHERE id = ?", (qid,)
        )
        conn.commit()


def get_bank_stats(
    workspace_id: str | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    target = init_db(workspace_id=workspace_id, db_path=db_path)
    with _connect(target) as conn:
        rows = conn.execute(
            "SELECT domain, status, COUNT(*) AS cnt FROM domain_questions GROUP BY domain, status"
        ).fetchall()
    domains: dict[str, int] = {}
    totals = {"active": 0, "starred": 0, "blacklisted": 0, "usable": 0}
    for r in rows:
        st = str(r["status"])
        cnt = int(r["cnt"])
        if st in totals:
            totals[st] += cnt
        if st != "blacklisted":
            domains[str(r["domain"])] = domains.get(str(r["domain"]), 0) + cnt
            totals["usable"] += cnt
    return {
        "domains": [{"name": k, "count": v} for k, v in sorted(domains.items(), key=lambda x: -x[1])],
        "totals": totals,
    }
