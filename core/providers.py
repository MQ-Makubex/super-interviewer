"""Official subscription-CLI & BYOK/Ollama provider bridge.

Strictly invokes official vendor CLIs (`agy -p`, `claude -p`, `codex exec`,
`cursor-agent -p`, `gemini -p`) so users can reuse their existing local CLI
login sessions safely without scraping cookies or reverse-engineering APIs.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from core.storage import load_provider_config

EXTRA_BIN_DIRS = [
    Path.home() / ".local" / "bin",
    Path.home() / ".n" / "bin",
    Path("/opt/homebrew/bin"),
    Path("/usr/local/bin"),
]

PING_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"ok": {"type": "boolean"}},
    "required": ["ok"],
    "additionalProperties": False,
}


class ProviderError(RuntimeError):
    """Raised when a model provider fails or returns invalid structured JSON."""


def _build_cli_env() -> dict[str, str]:
    """Ensure child CLI processes find node/binaries and avoid nested-session flags."""
    env = os.environ.copy()
    existing_parts = [p for p in env.get("PATH", "").split(os.pathsep) if p]
    prepend = [str(d) for d in EXTRA_BIN_DIRS if d.is_dir()]
    merged: list[str] = []
    for p in prepend + existing_parts:
        if p not in merged:
            merged.append(p)
    env["PATH"] = os.pathsep.join(merged)
    env.pop("CLAUDECODE", None)
    return env


def find_cli(name: str) -> str | None:
    env = _build_cli_env()
    found = shutil.which(name, path=env["PATH"])
    if found:
        return found
    for d in EXTRA_BIN_DIRS:
        candidate = d / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def _mask_home(path_str: str | None) -> str:
    if not path_str:
        return ""
    home = str(Path.home())
    if path_str.startswith(home):
        return "~" + path_str[len(home) :]
    return path_str


def detect_providers() -> dict[str, Any]:
    cfg = load_provider_config()
    agy_bin = find_cli("agy")
    claude_bin = find_cli("claude")
    codex_bin = find_cli("codex")
    cursor_bin = find_cli("cursor-agent")
    gemini_bin = find_cli("gemini")
    compat = cfg.get("openai_compat", {})
    has_compat = bool(compat.get("base_url") and compat.get("model"))

    providers = [
        {
            "id": "agy-cli",
            "label": "Antigravity 订阅 (agy -p)",
            "kind": "subscription-cli",
            "available": bool(agy_bin),
            "binary": _mask_home(agy_bin),
            "install_cmd": "curl -fsSL https://antigravity.google/cli/install.sh | bash",
            "hint": (
                "复用本机 Antigravity Google 账号登录态"
                if agy_bin
                else "本机已装桌面版，但未安装独立命令行 agy；安装后在终端运行一次 agy 完成 Google 登录即可"
            ),
        },
        {
            "id": "claude-cli",
            "label": "Claude Code 订阅 (claude -p)",
            "kind": "subscription-cli",
            "available": bool(claude_bin),
            "binary": _mask_home(claude_bin),
            "install_cmd": "",
            "hint": "复用本机已登录 Claude Code 会话（建议先点「⚡ 验活」测鉴权）" if claude_bin else "未检测到 claude CLI",
        },
        {
            "id": "codex-cli",
            "label": "Codex / ChatGPT 订阅 (codex exec)",
            "kind": "subscription-cli",
            "available": bool(codex_bin),
            "binary": _mask_home(codex_bin),
            "install_cmd": "",
            "hint": "复用本机已登录 ChatGPT Plus/Pro 会话" if codex_bin else "未检测到 codex CLI",
        },
        {
            "id": "cursor-cli",
            "label": "Cursor 订阅 (cursor-agent -p)",
            "kind": "subscription-cli",
            "available": bool(cursor_bin),
            "binary": _mask_home(cursor_bin),
            "install_cmd": "",
            "hint": "复用本机已登录 Cursor 只读 ask 模式" if cursor_bin else "未检测到 cursor-agent CLI",
        },
        {
            "id": "gemini-cli",
            "label": "Gemini CLI 订阅 (gemini -p)",
            "kind": "subscription-cli",
            "available": bool(gemini_bin),
            "binary": _mask_home(gemini_bin),
            "install_cmd": "",
            "hint": "复用本机已登录 Google AI 会话" if gemini_bin else "未检测到 gemini CLI",
        },
        {
            "id": "openai-compat",
            "label": f"Ollama / OpenAI 兼容 API ({compat.get('model', '未配置')})",
            "kind": "api",
            "available": has_compat,
            "binary": compat.get("base_url", ""),
            "install_cmd": "",
            "hint": "支持本地免费 Ollama 或任意兼容 Key",
        },
        {
            "id": "mock",
            "label": "离线演示引擎 (Zero-Cost Mock)",
            "kind": "offline",
            "available": True,
            "binary": "built-in",
            "install_cmd": "",
            "hint": "无需联网或登录，用于零成本体验完整交互闭环",
        },
    ]

    default_id = cfg.get("default_provider", "auto")
    available_ids = {p["id"] for p in providers if p["available"]}
    if default_id == "auto" or default_id not in available_ids:
        for preferred in ("agy-cli", "codex-cli", "claude-cli", "cursor-cli", "gemini-cli", "mock"):
            if preferred in available_ids:
                default_id = preferred
                break

    return {
        "default_provider": default_id,
        "providers": providers,
        "openai_compat": {
            "base_url": compat.get("base_url", "http://127.0.0.1:11434/v1"),
            "model": compat.get("model", "qwen2.5:14b"),
            "has_api_key": bool(compat.get("api_key")),
        },
    }


def _friendly_claude_error(raw_output: str, returncode: int) -> str:
    text = (raw_output or "").strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict) and parsed.get("result"):
            text = str(parsed["result"])
    except json.JSONDecodeError:
        pass
    low = text.lower()
    if "403" in low or "failed to authenticate" in low:
        if "bigmodel" in low:
            return (
                "本机 claude 当前配置的接口（open.bigmodel.cn）返回 403 鉴权失败；"
                "请检查 ANTHROPIC_BASE_URL/API Key 或重新登录 claude，或切换到 Codex / Antigravity / Cursor / 离线演示引擎"
            )
        return f"Claude Code 鉴权失败（403）：{text[:180]}。请重新登录 claude 或切换其他通道"
    return f"Claude Code 调用失败（exit {returncode}）：{text[:220]}"


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Robustly extract the final JSON object from CLI stdout/wrapper JSON."""
    text = (raw_text or "").strip()
    if not text:
        raise ProviderError("模型返回为空，无法解析 JSON")

    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            if parsed.get("is_error") is True:
                raise ProviderError(_friendly_claude_error(text, 1))
            if isinstance(parsed.get("structured_output"), dict):
                return parsed["structured_output"]
            if "result" in parsed and isinstance(parsed["result"], str):
                inner = _try_parse_json_block(parsed["result"])
                if inner is not None:
                    return inner
            if "response" in parsed and isinstance(parsed["response"], str):
                inner = _try_parse_json_block(parsed["response"])
                if inner is not None:
                    return inner
            return parsed
    except json.JSONDecodeError:
        pass

    inner = _try_parse_json_block(text)
    if inner is not None:
        return inner

    raise ProviderError(f"无法从模型输出中提取 JSON 对象（片段：{text[:180]}）")


def _try_parse_json_block(text: str) -> dict[str, Any] | None:
    stripped = text.strip()
    try:
        val = json.loads(stripped)
        if isinstance(val, dict):
            return val
    except json.JSONDecodeError:
        pass

    fence_match = re.search(r"```(?:json)?\s*(\{[\s\S]*\})\s*```", stripped)
    if fence_match:
        try:
            val = json.loads(fence_match.group(1))
            if isinstance(val, dict):
                return val
        except json.JSONDecodeError:
            pass

    start = stripped.find("{")
    end = stripped.rfind("}")
    if start != -1 and end > start:
        try:
            val = json.loads(stripped[start : end + 1])
            if isinstance(val, dict):
                return val
        except json.JSONDecodeError:
            pass
    return None


def build_agy_command(agy_bin: str, prompt: str) -> list[str]:
    """Build official non-interactive `agy -p` command preserving Google auth."""
    return [agy_bin, "-p", prompt, "--output-format", "json"]


def build_claude_command(
    claude_bin: str,
    prompt: str,
    system_prompt: str,
    schema: dict[str, Any],
    enable_web_search: bool = False,
) -> list[str]:
    """Build official non-interactive `claude -p` command preserving subscription auth.

    Deliberately does NOT pass `--bare` so local OAuth/keychain subscription sessions remain active.
    When `enable_web_search=True`, allows read-only `WebSearch,WebFetch` tools only.
    """
    cmd = [
        claude_bin,
        "-p",
        prompt,
        "--system-prompt",
        system_prompt,
    ]
    if enable_web_search:
        cmd.extend(["--tools", "WebSearch,WebFetch", "--allowedTools", "WebSearch,WebFetch"])
    else:
        cmd.extend(["--tools", ""])
    cmd.extend(
        [
            "--no-session-persistence",
            "--output-format",
            "json",
            "--json-schema",
            json.dumps(schema, ensure_ascii=False),
        ]
    )
    return cmd


def build_codex_command(
    codex_bin: str,
    schema_path: str,
    output_path: str,
    enable_web_search: bool = False,
) -> list[str]:
    """Build official non-interactive `codex exec` command reading prompt from stdin.

    Passes `--ignore-user-config` so stale custom model overrides in config.toml
    do not break ChatGPT subscription auth stored in CODEX_HOME.
    When `enable_web_search=True`, places top-level `--search` before `exec`.
    """
    cmd = [codex_bin]
    if enable_web_search:
        cmd.append("--search")
    cmd.extend(
        [
            "exec",
            "--ignore-user-config",
            "--skip-git-repo-check",
            "--ephemeral",
            "--output-schema",
            schema_path,
            "-o",
            output_path,
            "-",
        ]
    )
    return cmd


def build_cursor_command(cursor_bin: str, prompt: str) -> list[str]:
    """Build official read-only `cursor-agent -p --mode ask` command."""
    return [
        cursor_bin,
        "-p",
        "--mode",
        "ask",
        "--output-format",
        "json",
        prompt,
    ]


def _run_subprocess(
    cmd: list[str],
    timeout_sec: int,
    stdin_text: str | None = None,
) -> subprocess.CompletedProcess:
    env = _build_cli_env()
    try:
        if stdin_text is not None:
            return subprocess.run(
                cmd,
                input=stdin_text,
                capture_output=True,
                text=True,
                timeout=timeout_sec,
                env=env,
            )
        return subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            env=env,
        )
    except subprocess.TimeoutExpired as exc:
        raise ProviderError(
            f"CLI 调用超时（>{timeout_sec}s），可能是当前环境无法连外网或 CLI 等待登录；"
            "请先确认本机终端能直接跑通该 CLI，或切换至离线演示引擎"
        ) from exc


def call_structured_json(
    provider_id: str,
    system_prompt: str,
    user_prompt: str,
    schema: dict[str, Any],
    timeout_sec: int = 120,
    enable_web_search: bool = False,
) -> dict[str, Any]:
    web_hint = (
        "\n\n【联网侦察要求】请先使用你的内置联网搜索能力查询该细分行业近半年深水区面经与生产故障复盘，再输出严格 JSON。"
        if enable_web_search
        else ""
    )
    if provider_id == "agy-cli":
        agy_bin = find_cli("agy")
        if not agy_bin:
            raise ProviderError(
                "本机尚未安装 Antigravity CLI（agy）。请在终端执行："
                "curl -fsSL https://antigravity.google/cli/install.sh | bash "
                "，然后运行一次 agy 完成 Google 账号登录"
            )
        full_prompt = (
            f"{system_prompt}\n\n{user_prompt}{web_hint}\n\n"
            f"请严格只输出符合以下 JSON Schema 的单个 JSON 对象，不要附加解释：\n"
            f"{json.dumps(schema, ensure_ascii=False)}"
        )
        proc = _run_subprocess(build_agy_command(agy_bin, full_prompt), timeout_sec)
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()
            raise ProviderError(f"Antigravity CLI 调用失败（exit {proc.returncode}）：{err[:240]}")
        return extract_json_object(proc.stdout)

    if provider_id == "claude-cli":
        claude_bin = find_cli("claude")
        if not claude_bin:
            raise ProviderError("未检测到本机 claude CLI，请先安装并登录 Claude Code")
        cmd = build_claude_command(
            claude_bin,
            user_prompt + web_hint,
            system_prompt,
            schema,
            enable_web_search=enable_web_search,
        )
        proc = _run_subprocess(cmd, timeout_sec)
        if proc.returncode != 0:
            raise ProviderError(_friendly_claude_error(proc.stderr or proc.stdout, proc.returncode))
        return extract_json_object(proc.stdout)

    if provider_id == "codex-cli":
        codex_bin = find_cli("codex")
        if not codex_bin:
            raise ProviderError("未检测到本机 codex CLI，请先安装并登录 Codex CLI")
        with tempfile.TemporaryDirectory() as tmp:
            schema_file = str(Path(tmp) / "schema.json")
            out_file = str(Path(tmp) / "out.json")
            Path(schema_file).write_text(
                json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            cmd = build_codex_command(
                codex_bin,
                schema_file,
                out_file,
                enable_web_search=enable_web_search,
            )
            stdin_payload = f"{system_prompt}\n\n{user_prompt}{web_hint}"
            proc = _run_subprocess(cmd, timeout_sec, stdin_text=stdin_payload)
            if proc.returncode != 0:
                err = (proc.stderr or proc.stdout or "").strip()
                raise ProviderError(f"Codex CLI 调用失败（exit {proc.returncode}）：{err[-320:]}")
            if Path(out_file).exists():
                return extract_json_object(Path(out_file).read_text(encoding="utf-8"))
            return extract_json_object(proc.stdout)

    if provider_id == "cursor-cli":
        cursor_bin = find_cli("cursor-agent")
        if not cursor_bin:
            raise ProviderError("未检测到本机 cursor-agent CLI")
        full_prompt = (
            f"{system_prompt}\n\n{user_prompt}{web_hint}\n\n"
            f"请严格只输出符合以下 JSON Schema 的单个 JSON 对象，不要附加解释：\n"
            f"{json.dumps(schema, ensure_ascii=False)}"
        )
        proc = _run_subprocess(build_cursor_command(cursor_bin, full_prompt), timeout_sec)
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()
            raise ProviderError(f"Cursor CLI 调用失败（exit {proc.returncode}）：{err[:240]}")
        return extract_json_object(proc.stdout)

    if provider_id == "gemini-cli":
        gemini_bin = find_cli("gemini")
        if not gemini_bin:
            raise ProviderError("未检测到本机 gemini CLI，请先安装并登录 Gemini CLI")
        full_prompt = (
            f"{system_prompt}\n\n{user_prompt}{web_hint}\n\n"
            f"请严格只输出符合以下 JSON Schema 的 JSON 对象，不要附加解释：\n"
            f"{json.dumps(schema, ensure_ascii=False)}"
        )
        proc = _run_subprocess([gemini_bin, "-p", full_prompt], timeout_sec)
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()
            raise ProviderError(f"Gemini CLI 调用失败（exit {proc.returncode}）：{err[:240]}")
        return extract_json_object(proc.stdout)

    if provider_id == "openai-compat":
        cfg = load_provider_config().get("openai_compat", {})
        base_url = str(cfg.get("base_url", "")).rstrip("/")
        model = str(cfg.get("model", "")).strip()
        api_key = str(cfg.get("api_key", "")).strip()
        if not base_url or not model:
            raise ProviderError("请先在设置里填好 Ollama / OpenAI 兼容接口的 Base URL 与模型名")
        url = f"{base_url}/chat/completions"
        payload = {
            "model": model,
            "temperature": 0.3,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": f"{system_prompt}\n\n严格只返回符合以下 JSON Schema 的单个 JSON 对象：\n"
                    f"{json.dumps(schema, ensure_ascii=False)}",
                },
                {"role": "user", "content": user_prompt},
            ],
        }
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="ignore")[:220]
            raise ProviderError(f"API 请求失败（HTTP {exc.code}）：{detail}") from exc
        except urllib.error.URLError as exc:
            raise ProviderError(f"无法连接模型端点 {base_url}：{exc.reason}") from exc
        content = body["choices"][0]["message"]["content"]
        return extract_json_object(content)

    raise ProviderError(f"不支持的模型通道：{provider_id}")


def ping_provider(provider_id: str, timeout_sec: int = 15) -> dict[str, Any]:
    """Send a minimal structured JSON probe to verify real connectivity and auth."""
    if provider_id == "mock":
        return {"ok": True, "provider_id": "mock", "message": "离线演示引擎就绪（零成本）"}
    res = call_structured_json(
        provider_id=provider_id,
        system_prompt="Return ONLY JSON matching the schema.",
        user_prompt='Reply with {"ok": true}',
        schema=PING_SCHEMA,
        timeout_sec=timeout_sec,
    )
    ok = bool(res.get("ok"))
    return {
        "ok": ok,
        "provider_id": provider_id,
        "message": f"{provider_id} 实测连通并鉴权通过！" if ok else f"{provider_id} 返回异常：{res}",
    }
