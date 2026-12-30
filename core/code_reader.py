"""Read-only Just-in-Time (JIT) local source code context reader.

Fetches exact 30-45 line code windows around `file:line` or symbol anchors at
drill time so the interviewer probes real method bodies instead of shallow names.
Strictly skips secrets, private keys, `.env*`, and `private/` directories, and
redacts PII before returning snippets.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from core.ingestor import IGNORED_DIRS, SOURCE_EXTENSIONS, is_sensitive_filename
from core.prep_importer import redact_pii

_BLOCKED_PATH_MARKERS = ("_敏感", ".ssh", ".aws", ".env", "credentials", "id_rsa", "id_ed25519")
_FILE_LINE_RE = re.compile(r"^([A-Za-z0-9_./\\-]+\.[A-Za-z0-9]+):(\d+)$")
_SYMBOL_TOKEN_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]{3,42})\b")
_MAX_FILE_BYTES = 300_000


def _is_safe_source_file(repo_root: Path, target: Path) -> bool:
    try:
        resolved = target.resolve()
        root_resolved = repo_root.resolve()
    except OSError:
        return False
    if not str(resolved).startswith(str(root_resolved)):
        return False
    raw = str(resolved).lower()
    if any(m in raw for m in _BLOCKED_PATH_MARKERS):
        return False
    rel_parts = resolved.relative_to(root_resolved).parts
    if any(p in IGNORED_DIRS for p in rel_parts):
        return False
    if is_sensitive_filename(resolved.name):
        return False
    if resolved.suffix.lower() not in SOURCE_EXTENSIONS:
        return False
    try:
        return resolved.is_file() and 1 <= resolved.stat().st_size <= _MAX_FILE_BYTES
    except OSError:
        return False


def read_code_window(
    repo_root: Path,
    rel_file: str,
    center_line: int,
    half_window: int = 18,
) -> dict[str, Any] | None:
    """Safely read a numbered, PII-redacted code window around `center_line`."""
    clean_rel = str(rel_file or "").strip().lstrip("/\\")
    if not clean_rel or ".." in Path(clean_rel).parts:
        return None
    target = repo_root / clean_rel
    if not _is_safe_source_file(repo_root, target):
        return None
    try:
        lines = target.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return None
    if not lines:
        return None
    total = len(lines)
    center = max(1, min(total, int(center_line or 1)))
    start = max(1, center - half_window)
    end = min(total, center + half_window)
    numbered = [f"{ln:4d} | {lines[ln - 1]}" for ln in range(start, end + 1)]
    snippet = redact_pii("\n".join(numbered))
    if len(snippet) > 2200:
        snippet = snippet[:2200] + "\n... (truncated)"
    return {
        "file": str(target.resolve().relative_to(repo_root.resolve())),
        "start_line": start,
        "end_line": end,
        "snippet": snippet,
    }


def _find_symbol_hit(
    repo_root: Path,
    symbol: str,
    file_cache: list[Path],
) -> tuple[str, int] | None:
    sym_low = symbol.lower()
    # Prefer filename stem match first
    for fpath in file_cache:
        if fpath.stem.lower() == sym_low:
            rel = str(fpath.relative_to(repo_root))
            return rel, 18

    def_pat = re.compile(
        rf"\b(?:class|interface|record|enum|def|function)\s+{re.escape(symbol)}\b"
        rf"|\b{re.escape(symbol)}\s*\("
    )
    for fpath in file_cache:
        try:
            text = fpath.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if symbol not in text:
            continue
        lines = text.splitlines()
        for idx, line in enumerate(lines, start=1):
            if def_pat.search(line):
                rel = str(fpath.relative_to(repo_root))
                return rel, max(1, idx + 12)
        for idx, line in enumerate(lines, start=1):
            if symbol in line:
                rel = str(fpath.relative_to(repo_root))
                return rel, max(1, idx + 8)
    return None


def _collect_source_files(repo_root: Path, max_files: int = 250) -> list[Path]:
    files: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(repo_root):
        dirnames[:] = [d for d in sorted(dirnames) if d not in IGNORED_DIRS]
        for fname in sorted(filenames):
            if is_sensitive_filename(fname):
                continue
            fpath = Path(dirpath) / fname
            if _is_safe_source_file(repo_root, fpath):
                files.append(fpath)
                if len(files) >= max_files:
                    return files
    return files


def fetch_jit_code_evidence(
    repo_path: str,
    anchors: list[str] | None = None,
    query_hint: str = "",
    max_snippets: int = 2,
) -> list[dict[str, Any]]:
    """Extract up to `max_snippets` real code windows matching anchors or query symbols."""
    raw_repo = str(repo_path or "").strip()
    if not raw_repo:
        return []
    repo_root = Path(raw_repo).expanduser().resolve()
    if not repo_root.exists() or not repo_root.is_dir():
        return []

    results: list[dict[str, Any]] = []
    seen_files: set[str] = set()
    anchor_list = [str(a).strip() for a in (anchors or []) if str(a).strip()]

    # Pass 1: exact `file:line` anchors
    for a in anchor_list:
        m = _FILE_LINE_RE.match(a)
        if not m:
            continue
        win = read_code_window(repo_root, m.group(1), int(m.group(2)), half_window=18)
        if win and win["file"] not in seen_files:
            seen_files.add(win["file"])
            results.append(win)
            if len(results) >= max_snippets:
                return results

    # Pass 2: symbol / filename matches from anchors + query_hint (skip already-covered files)
    symbols: list[str] = []
    covered_stems = {Path(f).stem.lower() for f in seen_files}
    stop = {"self", "true", "false", "none", "null", "class", "return", "import", "http", "json", "redis", "mysql", "spring", "docker"}
    for source in anchor_list + ([query_hint] if query_hint else []):
        if _FILE_LINE_RE.match(source):
            continue
        for tok in _SYMBOL_TOKEN_RE.findall(source):
            if tok.lower() in stop or tok.lower() in covered_stems or tok in symbols:
                continue
            symbols.append(tok)
            if len(symbols) >= 12:
                break

    if not symbols:
        return results

    file_cache = _collect_source_files(repo_root, max_files=250)
    for sym in symbols:
        hit = _find_symbol_hit(repo_root, sym, file_cache)
        if not hit or hit[0] in seen_files:
            continue
        win = read_code_window(repo_root, hit[0], hit[1], half_window=18)
        if win and win["file"] not in seen_files:
            seen_files.add(win["file"])
            results.append(win)
            if len(results) >= max_snippets:
                return results

    return results
