"""Generic Markdown interview manual & dialogue importer (zero external deps)."""

from __future__ import annotations

import re
from typing import Any

# Redaction patterns for privacy safety
_PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_ID_CARD_RE = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")
_PRIVATE_IP_RE = re.compile(r"\b(?:192\.168|10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b")
_TOKEN_RE = re.compile(r"\b(?:sk|ghp|gho|xox[baprs])-[A-Za-z0-9_-]{16,}\b")
_BACKTICK_RE = re.compile(r"`([A-Za-z_][A-Za-z0-9_.():/-]{2,48})`")

# Heading patterns for Q&A extraction
_Q_HEADING_RE = re.compile(
    r"^(#{2,3})\s+"
    r"(?:"
    r"Q0*(\d+)[.:：\s·、\\-]*"
    r"|([AB]\d+)[.:：\s·、\\-]*"
    r"|0*(\d{1,2})\\?\.\s+"
    r"|0*(\d{1,2})\s+"
    r"|(\d+\.\d+)\s+"
    r"|第\s*(\d+)\s*题[.:：\s]*"
    r"|面试官[：:]\s*"
    r")"
    r"(.+)$"
)

_NUMBERED_BOLD_RE = re.compile(r"^(\d{1,2})\.\s+\*\*(.+?)\*\*[：:：\s]*(.*)$")
_FAULT_DRILL_RE = re.compile(r"^\*\*题\s*([A-Z0-9]+)[：:]\s*(.+?)\*\*\s*$")

_SKIP_HEADING_KEYWORDS = (
    "目录",
    "快速导航",
    "阅读顺序",
    "完整资料交付",
    "下一阶段",
    "下个相邻场景",
    "推荐的练习",
    "总结",
    "核心架构师思想",
    "核心认知",
    "风险矩阵",
    "工程验收",
    "复盘模板",
    "必须避免",
    "已核实",
    "源码证据",
    "建议改造",
    "业务背景",
    "真实调用链",
    "价格不变量",
    "流水线",
    "总体架构的改造",
    "面试官将重点评估",
    "十道问题背后的",
    "十道面试题",
    "递进式高质量",
    "架构师面试",
    "核心面试题",
    "综合面试题",
    "模拟面试",
    "项目总体架构",
    "场景 ",
    "Turn ",
    "👤 用户",
    "🤖 ChatGPT",
    "已纠正",
    "我建议你怎样",
    "可以直接使用的",
    "最重要的问题",
    "部署架构应该",
    "微服务之间怎样",
    "组织成面试官",
    "我认为你当前",
    "整个项目的复盘",
    "一、",
    "二、",
    "三、",
    "四、",
    "五、",
    "六、",
    "七、",
    "八、",
    "九、",
    "十、",
)


def redact_pii(text: str) -> str:
    """Redact phones, emails, ID cards, private IPs, and secret tokens."""
    if not text:
        return ""
    out = _TOKEN_RE.sub("[REDACTED_TOKEN]", text)
    out = _ID_CARD_RE.sub("[REDACTED_ID]", out)
    out = _EMAIL_RE.sub("[REDACTED_EMAIL]", out)
    out = _PHONE_RE.sub("[REDACTED_PHONE]", out)
    out = _PRIVATE_IP_RE.sub("[REDACTED_IP]", out)
    return out


def _clean_title(raw: str) -> str:
    t = raw.strip()
    t = t.replace("\\.", ".").replace("\\+", "+")
    t = re.sub(r"\*\*([^*]+)\*\*", r"\1", t)
    t = re.sub(r"`([^`]+)`", r"\1", t)
    t = re.sub(r"\s+", " ", t).strip(" ：:；;。")
    return t[:110]


def _extract_anchors(text: str, limit: int = 8) -> list[str]:
    seen: list[str] = []
    for m in _BACKTICK_RE.findall(text):
        tok = m.strip()
        if tok.lower() in {"true", "false", "null", "none", "get", "post", "put", "delete", "main"}:
            continue
        if len(tok) < 3 or tok in seen:
            continue
        seen.append(tok)
        if len(seen) >= limit:
            break
    return seen


def _is_non_question_heading(full_title: str) -> bool:
    for kw in _SKIP_HEADING_KEYWORDS:
        if kw in full_title:
            return True
    return False


def _make_item(prefix: str, idx: int, title: str, prompt: str, body: str) -> dict[str, Any]:
    clean_body = redact_pii(body.strip())
    clean_title = _clean_title(redact_pii(title))
    clean_prompt = _clean_title(redact_pii(prompt)) if prompt else clean_title
    # Ensure question reads naturally as a prompt
    if len(clean_prompt) < 10 and clean_body:
        first_line = clean_body.splitlines()[0].strip(" >-*")
        if len(first_line) >= 10:
            clean_prompt = first_line[:140]
    anchors = _extract_anchors(f"{clean_title}\n{clean_body}")
    return {
        "qid": f"{prefix}-Q{idx:02d}",
        "title": clean_title,
        "question": clean_prompt,
        "my_reflection": "",
        "reference_answer": clean_body,
        "source_anchors": anchors,
        "practiced": False,
        "best_score": None,
    }


def extract_questions_from_markdown(md_text: str, prefix: str = "Q") -> list[dict[str, Any]]:
    """Parse structured Q&A entries from interview prep Markdown manuals.

    Supports:
    - `### Q1 ...`, `### Q01 ...`, `### 01 ...`, `## 01\\. ...`, `### 5.1 ...`
    - `### A1. ...`, `### B1. ...`, `### 面试官：...`
    - Numbered bold items under Q&A sections (`1. **问题标题？** 答案...`)
    - Fault-drill blocks (`**题 A：...**`)
    """
    lines = redact_pii(md_text or "").splitlines()
    items: list[dict[str, Any]] = []
    in_code = False
    current_h2 = ""
    in_qa_list_section = False
    in_fault_section = False

    cur_title: str | None = None
    cur_level: int = 0
    cur_buf: list[str] = []
    cur_kind: str = ""

    def flush() -> None:
        nonlocal cur_title, cur_level, cur_buf, cur_kind
        if cur_title is not None:
            body = "\n".join(cur_buf).strip()
            body = re.sub(r"\n{3,}", "\n\n", body)
            if body or len(cur_title) >= 6:
                prompt = cur_title if ("?" in cur_title or "？" in cur_title or "怎么" in cur_title or "为何" in cur_title or "为什么" in cur_title or "如何" in cur_title or "什么" in cur_title) else f"面试官追问：{cur_title}"
                items.append(_make_item(prefix, len(items) + 1, cur_title, prompt, body))
        cur_title = None
        cur_level = 0
        cur_buf = []
        cur_kind = ""

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code = not in_code
            if cur_title is not None:
                cur_buf.append(line)
            continue

        if not in_code:
            # Check section boundary markers
            if re.match(r"^##\s+", line) and not _Q_HEADING_RE.match(line):
                flush()
                current_h2 = stripped
                in_qa_list_section = any(k in current_h2 for k in ("题纲", "核心问答", "必考题", "面试题", "阶段")) and not any(k in current_h2 for k in ("风险", "验收", "评分", "改进", "不变量"))
                in_fault_section = any(k in current_h2 for k in ("故障推演", "压测", "排障"))
                continue

            if re.match(r"^---+$", stripped) and cur_kind in ("numbered", "fault"):
                flush()
                continue

            # Check fault drill blocks: **题 A：...**
            fm = _FAULT_DRILL_RE.match(stripped)
            if fm and (in_fault_section or "题 " in stripped):
                flush()
                cur_title = f"故障推演 题{fm.group(1)}：{fm.group(2)}"
                cur_level = 4
                cur_kind = "fault"
                cur_buf = []
                continue

            # Check heading Q&A pattern
            hm = _Q_HEADING_RE.match(line)
            if hm:
                hashes = hm.group(1)
                level = len(hashes)
                raw_rest = hm.group(8).strip()
                is_q_explicit = bool(hm.group(2) or hm.group(3) or hm.group(7) or "面试官" in line)
                if is_q_explicit or not _is_non_question_heading(stripped):
                    # Filter out plain numbered non-question section headers like "## 01. 核心设计"
                    looks_like_q = (
                        is_q_explicit
                        or "?" in raw_rest
                        or "？" in raw_rest
                        or any(k in raw_rest for k in ("为什么", "为何", "怎么", "怎样", "如何", "什么", "是否", "能否", "区别", "关系", "保护", "扩展", "防", "拆分"))
                    )
                    if looks_like_q:
                        flush()
                        cur_title = raw_rest
                        cur_level = level
                        cur_kind = "heading"
                        cur_buf = []
                        continue

            # Stop collecting heading question on peer/higher heading
            if cur_kind == "heading" and re.match(r"^#{1,3}\s+", line):
                mh = re.match(r"^(#{1,3})\s+", line)
                if mh and len(mh.group(1)) <= cur_level:
                    # Only flush if it's a real structural heading (keep sub-headings like "### 解释：" inside the Q&A!)
                    is_sub_label = any(
                        stripped.startswith(p)
                        for p in (
                            "### 解释",
                            "### 原理",
                            "### 项目实例",
                            "### 项目例子",
                            "### 面试推荐回答",
                            "### 面试参考回答",
                            "### 参考回答",
                            "### 推荐回答",
                            "### 设计取舍",
                            "### 架构师",
                            "### 加分点",
                            "### 示例",
                        )
                    )
                    if not is_sub_label:
                        flush()
                        if re.match(r"^##\s+", line):
                            current_h2 = stripped
                            in_qa_list_section = any(k in current_h2 for k in ("题纲", "核心问答", "必考题", "面试题"))
                        continue

            # Numbered bold Q&A lists (used in TRADE-01 section 六)
            if in_qa_list_section and cur_kind in ("", "numbered"):
                nm = _NUMBERED_BOLD_RE.match(stripped)
                if nm:
                    cand_title = nm.group(2).strip()
                    cand_body = nm.group(3).strip()
                    # Avoid capturing metadata bullets
                    if cand_title not in ("考点", "骨架", "例子", "追问", "得分", "项目基础"):
                        flush()
                        cur_title = cand_title
                        cur_level = 5
                        cur_kind = "numbered"
                        cur_buf = [cand_body] if cand_body else []
                        continue

        if cur_title is not None:
            cur_buf.append(line)

    flush()
    return items


def extract_user_turns_from_transcript(md_text: str) -> list[dict[str, Any]]:
    """Parse `## Turn N / M ...` blocks from an exported ChatGPT Markdown transcript."""
    if not md_text:
        return []
    blocks = re.split(r"={40,}\s*\n## Turn\s+", redact_pii(md_text))
    turns: list[dict[str, Any]] = []
    for raw in blocks[1:]:
        lines = raw.splitlines()
        header = lines[0].strip()
        num_m = re.match(r"(\d+)", header)
        turn_num = int(num_m.group(1)) if num_m else len(turns) + 1
        user_m = re.search(r"### 👤 用户\s*(.*?)(?:\n\*\(思考了|\n### 🤖 ChatGPT)", raw, re.S)
        assistant_m = re.search(r"### 🤖 ChatGPT\s*(.*)$", raw, re.S)
        user_text = user_m.group(1).strip() if user_m else ""
        # Remove attachment noise lines
        user_text = re.sub(r"\[图片附件:[^\]]+\]", "", user_text).strip()
        assistant_text = assistant_m.group(1).strip() if assistant_m else ""
        turns.append(
            {
                "turn": turn_num,
                "header": header,
                "user": user_text,
                "assistant": assistant_text,
            }
        )
    return turns
