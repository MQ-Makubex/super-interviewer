"""Static code-smell probe (Q1) & read-only Git troubleshooting archaeology (Q4).

All scanners strictly reuse `ingestor.IGNORED_DIRS` and `is_sensitive_filename`
so secrets, `.env*`, keys, and `private/` directories are never inspected.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Any

from core.ingestor import IGNORED_DIRS, SOURCE_EXTENSIONS, is_sensitive_filename

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_IP_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")

_REMOTE_CALL_RE = re.compile(
    r"(?:Feign|RestTemplate|WebClient|rabbitTemplate|kafkaTemplate|AmqpSender|requests\.(?:get|post)|urllib\.request)",
    re.IGNORECASE,
)
_FLOAT_MONEY_RE = re.compile(
    r"\b(?:Double|double|Float|float)\s+\w*(?:price|amount|money|fee|balance|cost|discount|refund|commission|salary)\w*",
    re.IGNORECASE,
)
_RAW_STATUS_UPDATE_RE = re.compile(
    r"(?:setOrderStatus|setPayStatus|setStatus)\s*\(|UPDATE\s+\w+\s+SET\s+\w*status\w*\s*=",
    re.IGNORECASE,
)
_DEFAULT_POOL_RE = re.compile(
    r"CompletableFuture\.supplyAsync\s*\([^,)]+\)|Executors\.new(?:Cached|Fixed)ThreadPool\s*\(",
)
_AMP_FP16_RE = re.compile(r"\b(?:autocast|GradScaler|fp16|half\(\))\b", re.IGNORECASE)
_LISTENER_OR_CALLBACK_RE = re.compile(
    r"(?:@RabbitListener|@KafkaListener|def\s+\w*(?:callback|webhook)\w*|public\s+\w+\s+\w*(?:callback|notify|webhook)\w*\s*\()",
    re.IGNORECASE,
)
_AI_TOOL_RE = re.compile(
    r"(?:@Tool|tool_call|execute_tool|refund_order|cancel_order)",
    re.IGNORECASE,
)


def _redact_text(text: str) -> str:
    cleaned = _EMAIL_RE.sub("<email>", text)
    cleaned = _IP_RE.sub("<ip>", cleaned)
    return cleaned.strip()


def scan_code_smells(repo_path: str, max_findings: int = 16) -> list[dict[str, Any]]:
    """Scan local repository for 8 classic interview-worthy engineering smells."""
    root = Path(repo_path).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise ValueError(f"目录不存在或不是文件夹：{repo_path}")

    findings: list[dict[str, Any]] = []
    seen_rules_per_file: set[tuple[str, str]] = set()

    def push(rule_id: str, severity: str, rel: str, line_no: int, snippet: str, hook: str) -> None:
        key = (rel, rule_id)
        if key in seen_rules_per_file or len(findings) >= max_findings:
            return
        seen_rules_per_file.add(key)
        findings.append(
            {
                "rule_id": rule_id,
                "severity": severity,
                "file": rel,
                "line": line_no,
                "snippet": _redact_text(snippet)[:120],
                "interview_hook": hook,
            }
        )

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in sorted(dirnames) if d not in IGNORED_DIRS]
        for fname in sorted(filenames):
            if len(findings) >= max_findings:
                return findings
            if is_sensitive_filename(fname):
                continue
            low_name = fname.lower()
            if low_name == "probes.py" or low_name.startswith("test_") or "_test." in low_name or ".test." in low_name:
                continue
            fpath = Path(dirpath) / fname
            if fpath.suffix.lower() not in SOURCE_EXTENSIONS:
                continue
            try:
                size = fpath.stat().st_size
                if size < 40 or size > 180_000:
                    continue
                lines = fpath.read_text(encoding="utf-8", errors="ignore").splitlines()
            except OSError:
                continue

            rel = str(fpath.relative_to(root))
            tx_window = 0
            for idx, raw_line in enumerate(lines, start=1):
                line = raw_line.strip()
                if not line or line.startswith(("//", "#", "*")):
                    tx_window = max(0, tx_window - 1)
                    continue

                if "@Transactional" in line:
                    tx_window = 35
                elif tx_window > 0:
                    tx_window -= 1
                    if _REMOTE_CALL_RE.search(line):
                        push(
                            "TX_REMOTE_CALL",
                            "high",
                            rel,
                            idx,
                            line,
                            "事务注解内疑似存在远程调用或发 MQ：DB 回滚无法撤回外部副作用，且可能拉长事务持锁时间。",
                        )

                if _FLOAT_MONEY_RE.search(line):
                    push(
                        "FLOAT_MONEY",
                        "high",
                        rel,
                        idx,
                        line,
                        "金额/价格字段疑似使用浮点类型（Double/Float）：存在精度误差与分摊尾差风险。",
                    )

                if re.match(r"^(?:catch\s*\(|except\b)", line):
                    block = "\n".join(lines[idx : min(len(lines), idx + 5)])
                    if (
                        re.search(r"\bpass\b", block)
                        or ("log." in block.lower() and "throw" not in block and "raise" not in block)
                    ):
                        push(
                            "SWALLOWED_EXCEPTION",
                            "medium",
                            rel,
                            idx,
                            line,
                            "异常捕获块疑似仅打日志或 pass 未重抛：可能静默吞掉故障导致状态不一致。",
                        )

                if _RAW_STATUS_UPDATE_RE.search(line):
                    ctx = " ".join(lines[max(0, idx - 2) : min(len(lines), idx + 3)]).lower()
                    if "where" not in ctx or ("and" not in ctx and "version" not in ctx and "status =" not in ctx and "status=" not in ctx.replace("set status=", "")):
                        push(
                            "UNCONDITIONAL_STATUS_SET",
                            "high",
                            rel,
                            idx,
                            line,
                            "状态修改附近未见原状态/版本号条件守卫：并发回调与定时任务可能互相覆写。",
                        )

                if _DEFAULT_POOL_RE.search(line):
                    push(
                        "DEFAULT_POOL_ASYNC",
                        "medium",
                        rel,
                        idx,
                        line,
                        "疑似使用默认共享线程池或无界队列：下游变慢时容易拖垮全局并发或触发 OOM。",
                    )

                if _AMP_FP16_RE.search(line):
                    joined = "\n".join(lines[max(0, idx - 5) : min(len(lines), idx + 15)]).lower()
                    if "clip_grad" not in joined and "isfinite" not in joined and "fp32" not in joined:
                        push(
                            "AMP_FP16_RISK",
                            "medium",
                            rel,
                            idx,
                            line,
                            "检测到 FP16/GradScaler 逻辑且附近未见梯度裁剪或 NaN 检查：Turing 等架构易出现梯度上溢。",
                        )

                if _LISTENER_OR_CALLBACK_RE.search(line):
                    joined = "\n".join(lines[idx - 1 : min(len(lines), idx + 18)]).lower()
                    if not any(k in joined for k in ("idempoten", "setnx", "unique", "dedup", "幂等", "already")):
                        push(
                            "WEBHOOK_NO_IDEMPOTENCY",
                            "high",
                            rel,
                            idx,
                            line,
                            "消息消费/支付回调入口附近未见显式幂等键校验：重投时可能产生重复副作用。",
                        )

                if _AI_TOOL_RE.search(line):
                    joined = "\n".join(lines[max(0, idx - 3) : min(len(lines), idx + 16)]).lower()
                    if not any(k in joined for k in ("tenant", "auth", "policy", "confirm", "permission", "verify")):
                        push(
                            "UNAUTHED_TOOL_EXEC",
                            "high",
                            rel,
                            idx,
                            line,
                            "AI Tool 或高危写操作附近未见租户鉴权/人工确认门禁：警惕 Prompt 注入越权。",
                        )

    return findings


def scan_git_fixes(repo_path: str, limit: int = 10) -> list[dict[str, str]]:
    """Read-only git archaeology extracting bug-fix/hotfix commit subjects."""
    root = Path(repo_path).expanduser().resolve()
    if not (root / ".git").exists():
        return []
    try:
        proc = subprocess.run(
            [
                "git",
                "-C",
                str(root),
                "log",
                f"-n{max(1, min(30, int(limit)))}",
                "--pretty=format:%h|%ad|%s",
                "--date=short",
                "-i",
                "--grep=fix\\|hotfix\\|bug\\|revert\\|timeout\\|overflow\\|race\\|oom\\|deadlock",
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=6,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []

    if proc.returncode != 0 or not proc.stdout.strip():
        return []

    results: list[dict[str, str]] = []
    for line in proc.stdout.splitlines():
        parts = line.split("|", 2)
        if len(parts) != 3:
            continue
        results.append(
            {
                "commit": parts[0].strip(),
                "date": parts[1].strip(),
                "subject": _redact_text(parts[2])[:120],
            }
        )
    return results
