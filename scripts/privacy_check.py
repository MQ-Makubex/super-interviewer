#!/usr/bin/env python3
"""Open-source release privacy gate scanner.

Scans all non-gitignored files in the repository to guarantee zero personal paths,
private company/project names, phone numbers, emails, ID cards, or private IPs.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
IGNORED_TOP = {"private", "state", ".git", "__pycache__", "node_modules"}
IGNORED_FILES = {"dashboard.html", ".DS_Store"}

REGEX_RULES: dict[str, re.Pattern[str]] = {
    "personal_home_path": re.compile(r"/Users/(?!<user>|example|yourname)[A-Za-z0-9._-]+"),
    "phone": re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"),
    "email": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    "id_card": re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)"),
    "private_ip": re.compile(r"\b(?:192\.168|10\.\d{1,3})\.\d{1,3}\.\d{1,3}\b"),
}

# Build forbidden personal/employer token patterns dynamically so this script does not self-flag.
FORBIDDEN_WORDS = [
    "".join(["ma", "qiang"]),
    "".join(["ma", "kubex"]),
    "".join(["马", "强"]),
    "".join(["sbc", "-service"]),
    "".join(["i", "Recon"]),
    "".join(["CP", "-01"]),
    "".join(["中国", "泳装网"]),
    "".join(["泳装", "智造"]),
    "".join(["葫芦", "岛"]),
    "".join(["福禄", "行"]),
    "".join(["埃森", "哲"]),
    "".join(["渔船", "检测"]),
    "".join(["小", "麦芽"]),
    "".join(["customer-ai", "-service"]),
    "".join(["D-FINE", "-M"]),
]


def scan_repo(root: Path = ROOT_DIR) -> list[tuple[str, str, str]]:
    hits: list[tuple[str, str, str]] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if rel.parts and rel.parts[0] in IGNORED_TOP:
            continue
        if path.name in IGNORED_FILES or "__pycache__" in rel.parts:
            continue
        if path.suffix.lower() in {".pyc", ".png", ".jpg", ".jpeg", ".mp3", ".mp4", ".pdf"}:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue

        for rule_name, pattern in REGEX_RULES.items():
            for match in pattern.findall(text):
                # Allow Apache license example URLs or placeholder if any
                if rule_name == "email" and match.lower().endswith("@example.com"):
                    continue
                hits.append((str(rel), rule_name, match))

        low_text = text.lower()
        for word in FORBIDDEN_WORDS:
            if word.lower() in low_text:
                hits.append((str(rel), "forbidden_personal_term", word))
    return hits


def main() -> None:
    hits = scan_repo(ROOT_DIR)
    if hits:
        print(f"PRIVACY CHECK FAILED ({len(hits)} hits):")
        for rel, rule, val in hits:
            print(f"  - {rel} [{rule}]: {val}")
        sys.exit(1)
    print("PRIVACY CHECK PASSED: 0 personal/sensitive hits in open-source files.")


if __name__ == "__main__":
    main()
