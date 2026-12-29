"""Read-only local repository evidence scanner & 48h JD sprint generator.

Explicitly skips secrets, `.env*`, private keys, `.git`, build outputs, and
`private/` directories so candidate credentials never enter model prompts.
"""

from __future__ import annotations

import fnmatch
import os
import re
from pathlib import Path
from typing import Any

from core.providers import call_structured_json
from core.storage import add_nodes_group, load_workspace

IGNORED_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "dist",
    "build",
    "target",
    "__pycache__",
    "private",
    ".ssh",
    ".idea",
    ".vscode",
    "coverage",
    ".next",
}

SENSITIVE_FILE_PATTERNS = (
    ".env*",
    "*secret*",
    "*token*",
    "*credential*",
    "*password*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "id_rsa*",
    "id_ed25519*",
    "*.keystore",
)

SOURCE_EXTENSIONS = {".java", ".py", ".ts", ".tsx", ".js", ".go", ".rs", ".kt", ".sql", ".yml", ".yaml"}
MANIFEST_FILES = {"pom.xml", "build.gradle", "package.json", "pyproject.toml", "go.mod", "Cargo.toml"}

GENERATED_NODES_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "nodes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "anchors": {"type": "array", "items": {"type": "string"}},
                    "opening_question": {"type": "string"},
                    "sandbox_type": {
                        "type": "string",
                        "enum": ["split_penny", "race_timeline", "gpu_precision", "funnel_vote"],
                    },
                },
                "required": ["title", "anchors", "opening_question", "sandbox_type"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["nodes"],
    "additionalProperties": False,
}


def is_sensitive_filename(name: str) -> bool:
    low = name.lower()
    return any(fnmatch.fnmatch(low, pat) for pat in SENSITIVE_FILE_PATTERNS)


def _extract_signatures(path: Path) -> list[str]:
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")[:8000]
    except OSError:
        return []
    sigs: list[str] = []
    for line in text.splitlines():
        s = line.strip()
        if re.match(r"^(?:public\s+)?(?:class|interface|record|enum)\s+\w+", s):
            sigs.append(s.split("{")[0].strip()[:80])
        elif re.match(r"^(?:async\s+)?def\s+\w+\(", s):
            sigs.append(s.rstrip(":")[:80])
        elif re.match(r"^(?:export\s+)?(?:async\s+)?function\s+\w+\(", s):
            sigs.append(s.split("{")[0].strip()[:80])
        if len(sigs) >= 6:
            break
    return sigs


def scan_local_repo(repo_path: str, max_files: int = 120) -> dict[str, Any]:
    root = Path(repo_path).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise ValueError(f"目录不存在或不是文件夹：{repo_path}")

    readme_excerpt = ""
    manifests: list[str] = []
    source_files: list[tuple[int, Path]] = []
    top_dirs: list[str] = []

    for child in sorted(root.iterdir()):
        if child.is_dir() and child.name not in IGNORED_DIRS:
            top_dirs.append(child.name)

    visited = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in sorted(dirnames) if d not in IGNORED_DIRS]
        for fname in sorted(filenames):
            if is_sensitive_filename(fname):
                continue
            fpath = Path(dirpath) / fname
            if fname.lower() == "readme.md" and not readme_excerpt:
                try:
                    readme_excerpt = fpath.read_text(encoding="utf-8", errors="ignore")[:1200]
                except OSError:
                    pass
            if fname in MANIFEST_FILES and fname not in manifests:
                manifests.append(str(fpath.relative_to(root)))
            if fpath.suffix.lower() in SOURCE_EXTENSIONS:
                try:
                    size = fpath.stat().st_size
                except OSError:
                    continue
                if 80 <= size <= 200_000:
                    source_files.append((size, fpath))
            visited += 1
            if visited >= max_files * 5:
                break
        if visited >= max_files * 5:
            break

    source_files.sort(key=lambda item: item[0], reverse=True)
    core_files = []
    for _, fpath in source_files[:8]:
        core_files.append(
            {
                "path": str(fpath.relative_to(root)),
                "signatures": _extract_signatures(fpath),
            }
        )

    return {
        "repo_name": root.name,
        "top_dirs": top_dirs[:15],
        "manifests": manifests[:8],
        "readme_excerpt": readme_excerpt,
        "core_files": core_files,
        "scanned_count": visited,
    }


def _mock_repo_nodes(digest: dict[str, Any]) -> list[dict[str, Any]]:
    name = digest["repo_name"]
    first_file = digest["core_files"][0]["path"] if digest["core_files"] else "core module"
    second_file = digest["core_files"][1]["path"] if len(digest["core_files"]) > 1 else first_file
    return [
        {
            "title": f"{name} 核心主链路与模块边界",
            "anchors": [first_file, ", ".join(digest["top_dirs"][:2]) or "核心目录"],
            "opening_question": f"先用两句话讲清楚：{name} 的核心请求从入口到 {first_file} 是怎么流转、为什么这么拆边界？",
            "sandbox_type": "race_timeline",
        },
        {
            "title": f"{name} 失败重试与异常兜底",
            "anchors": [second_file, "幂等与边界"],
            "opening_question": f"如果 {second_file} 这一步超时或返回脏数据，系统怎么防重复副作用和脏状态？",
            "sandbox_type": "split_penny",
        },
    ]


def _mock_jd_nodes(company_title: str, jd_text: str) -> list[dict[str, Any]]:
    tokens = [w for w in re.split(r"[\s,，;；/、\n]+", jd_text) if len(w) >= 2][:4]
    tag = tokens[0] if tokens else "目标岗位要求"
    return [
        {
            "title": f"{company_title} · {tag} 经验迁移",
            "anchors": tokens[:3] or [company_title],
            "opening_question": f"对方 JD 强调「{tag}」，你过往最接近的真实项目证据是什么？遇到过什么真实坑？",
            "sandbox_type": "race_timeline",
        },
        {
            "title": f"{company_title} · 高压取舍与上线边界",
            "anchors": ["Trade-off", "诚实边界"],
            "opening_question": f"面「{company_title}」时，如果面试官追问你某个方案的代价和未上线边界，你怎么坦诚且专业地接住？",
            "sandbox_type": "funnel_vote",
        },
    ]


def _attach_default_spec(node: dict[str, Any]) -> dict[str, Any]:
    if not node.get("sandbox_spec"):
        anchors = node.get("anchors") or ["入口层", "核心服务", "持久化", "兜底恢复"]
        title = node.get("title") or "核心链路"
        node["sandbox_type"] = "fault_lab"
        node["sandbox_spec"] = {
            "kind": "fault_lab",
            "title": f"{title} · 故障注入实验台",
            "chain": [
                anchors[0] if len(anchors) > 0 else "请求入口",
                anchors[1] if len(anchors) > 1 else "核心处理",
                anchors[2] if len(anchors) > 2 else "状态落盘",
                "幂等/降级兜底",
            ],
            "faults": [
                {
                    "label": "高并发重复请求撞车",
                    "prompt": f"在「{title}」里，如果同一个请求在 20ms 内并发到达两次，你怎么防重复副作用？",
                    "naive": "无幂等键与状态条件检查，直接执行两次核心逻辑导致脏数据或重复扣减。",
                    "guarded": "入口唯一幂等键 + 关键写入带状态条件更新（影响行数=1 才继续），重放直接返回上次结果。",
                },
                {
                    "label": "下游超时或返回脏数据",
                    "prompt": f"如果「{title}」依赖的下游服务超时或返回脏字段，你怎么止损并保持数据可恢复？",
                    "naive": "异常被静默吞掉或无限重试打爆线程池，主链路雪崩且无对账线索。",
                    "guarded": "严格超时预算 + 有限退避 + 熔断降级，并将待核对任务写入异步补偿表等待重放。",
                },
            ],
        }
    return node


def ingest_local_repo(
    workspace_id: str | None,
    repo_path: str,
    provider_id: str = "mock",
) -> dict[str, Any]:
    digest = scan_local_repo(repo_path)
    if provider_id == "mock":
        nodes = _mock_repo_nodes(digest)
    else:
        system = (
            "你是资深架构师面试考官。根据给定的本地代码库只读摘要，"
            "生成 4 个直击真实源码类名与并发/异常处理弱点的苏格拉底闯关节点。"
            "sandbox_type 只能从 split_penny / race_timeline / gpu_precision / funnel_vote 中选最贴切的。"
        )
        prompt = f"代码库摘要：\n{digest}"
        res = call_structured_json(provider_id, system, prompt, GENERATED_NODES_SCHEMA)
        nodes = res.get("nodes", [])[:6]

    nodes = [_attach_default_spec(n) for n in nodes]
    created_ids = add_nodes_group(
        workspace_id=workspace_id,
        track="REPO",
        sprint_title=f"代码库取证：{digest['repo_name']}",
        raw_nodes=nodes,
    )
    return {"digest": digest, "created_ids": created_ids, "nodes": nodes}


def generate_jd_sprint(
    workspace_id: str | None,
    company_title: str,
    jd_text: str,
    provider_id: str = "mock",
) -> dict[str, Any]:
    ws = load_workspace(workspace_id)
    existing_titles = [f"[{n['id']}] {n['title']}" for n in ws.get("nodes", [])[:12]]
    if provider_id == "mock":
        nodes = _mock_jd_nodes(company_title, jd_text)
    else:
        system = (
            "你是 48 小时面试突击教练。读取目标 JD 和候选人已有项目节点，"
            "生成 4 个把 JD 要求映射到候选人真实经验（而非干背八股）的苏格拉底闯关节点。"
            "sandbox_type 只能从 split_penny / race_timeline / gpu_precision / funnel_vote 中选。"
        )
        prompt = (
            f"目标岗位：{company_title}\n"
            f"候选人已有真实节点：{existing_titles}\n"
            f"JD 要求：\n{jd_text[:3000]}"
        )
        res = call_structured_json(provider_id, system, prompt, GENERATED_NODES_SCHEMA)
        nodes = res.get("nodes", [])[:6]

    nodes = [_attach_default_spec(n) for n in nodes]
    created_ids = add_nodes_group(
        workspace_id=workspace_id,
        track="JD",
        sprint_title=f"JD 突击：{company_title}",
        raw_nodes=nodes,
    )
    return {"created_ids": created_ids, "nodes": nodes}
