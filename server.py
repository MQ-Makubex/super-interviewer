#!/usr/bin/env python3
"""Super Interviewer V0.1 — Zero-dependency local HTTP server.

Start with:
    python3 server.py
Then open:
    http://127.0.0.1:8765
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import sys
import traceback
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.harness import run_drill_turn  # noqa: E402
from core.ingestor import generate_jd_sprint, ingest_local_repo  # noqa: E402
from core.providers import ProviderError, detect_providers, ping_provider  # noqa: E402
from core.storage import (  # noqa: E402
    available_workspaces,
    load_workspace,
    save_provider_config,
)

WEB_DIR = ROOT_DIR / "web"


def dispatch_api(method: str, path: str, query: dict[str, list[str]], body: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
    """Pure request dispatcher used by both HTTP handler and automated tests."""
    body = body or {}
    try:
        if method == "GET" and path == "/api/health":
            return HTTPStatus.OK, {"ok": True, "version": "0.1.0"}

        if method == "GET" and path == "/api/providers":
            return HTTPStatus.OK, detect_providers()

        if method == "POST" and path == "/api/providers/config":
            save_provider_config(body)
            return HTTPStatus.OK, detect_providers()

        if method == "POST" and path == "/api/providers/ping":
            pid = str(body.get("provider_id") or "").strip()
            if not pid:
                return HTTPStatus.BAD_REQUEST, {"error": "缺少 provider_id"}
            return HTTPStatus.OK, ping_provider(pid)

        if method == "GET" and path == "/api/workspaces":
            return HTTPStatus.OK, {"workspaces": available_workspaces()}

        if method == "GET" and path == "/api/workspace":
            ws_id = (query.get("id") or [None])[0]
            data = load_workspace(ws_id)
            return HTTPStatus.OK, data

        if method == "POST" and path == "/api/drill/turn":
            ws_id = body.get("workspace_id")
            node_id = str(body.get("node_id") or "").strip()
            if not node_id:
                return HTTPStatus.BAD_REQUEST, {"error": "缺少 node_id"}
            result = run_drill_turn(
                workspace_id=ws_id,
                node_id=node_id,
                user_answer=str(body.get("answer") or ""),
                provider_id=str(body.get("provider_id") or "mock"),
                explicit_reveal=bool(body.get("explicit_reveal", False)),
                is_oral_final=bool(body.get("is_oral_final", False)),
            )
            return HTTPStatus.OK, result

        if method == "POST" and path == "/api/ingest/repo":
            repo_path = str(body.get("repo_path") or "").strip()
            if not repo_path:
                return HTTPStatus.BAD_REQUEST, {"error": "请输入本地代码库路径"}
            res = ingest_local_repo(
                workspace_id=body.get("workspace_id"),
                repo_path=repo_path,
                provider_id=str(body.get("provider_id") or "mock"),
            )
            return HTTPStatus.OK, res

        if method == "POST" and path == "/api/ingest/jd":
            company_title = str(body.get("company_title") or "").strip()
            jd_text = str(body.get("jd_text") or "").strip()
            if not company_title or not jd_text:
                return HTTPStatus.BAD_REQUEST, {"error": "请填写目标公司/岗位名称与 JD 核心要求"}
            res = generate_jd_sprint(
                workspace_id=body.get("workspace_id"),
                company_title=company_title,
                jd_text=jd_text,
                provider_id=str(body.get("provider_id") or "mock"),
            )
            return HTTPStatus.OK, res

        return HTTPStatus.NOT_FOUND, {"error": f"未知接口: {method} {path}"}
    except KeyError as exc:
        return HTTPStatus.NOT_FOUND, {"error": str(exc)}
    except ValueError as exc:
        return HTTPStatus.BAD_REQUEST, {"error": str(exc)}
    except ProviderError as exc:
        return HTTPStatus.BAD_GATEWAY, {"error": str(exc)}
    except Exception as exc:  # pragma: no cover - defensive runtime guard
        return HTTPStatus.INTERNAL_SERVER_ERROR, {
            "error": f"服务内部错误: {exc}",
            "detail": traceback.format_exc(limit=3),
        }


class SuperInterviewerHandler(BaseHTTPRequestHandler):
    server_version = "SuperInterviewer/0.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        print(f"[http] {self.address_string()} - {fmt % args}")

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _serve_static(self, rel_path: str) -> None:
        target = (WEB_DIR / rel_path.lstrip("/")).resolve()
        if target == WEB_DIR.resolve() or not str(target).startswith(str(WEB_DIR.resolve())):
            target = WEB_DIR / "index.html"
        if not target.exists() or target.is_dir():
            target = WEB_DIR / "index.html"
        ctype, _ = mimetypes.guess_type(str(target))
        raw = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", f"{ctype or 'text/html'}; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/"):
            status, payload = dispatch_api("GET", parsed.path, parse_qs(parsed.query))
            self._send_json(status, payload)
            return
        self._serve_static("index.html" if parsed.path == "/" else parsed.path)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        raw_body = self.rfile.read(length) if length > 0 else b"{}"
        try:
            body = json.loads(raw_body.decode("utf-8")) if raw_body else {}
        except json.JSONDecodeError:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "请求体不是合法 JSON"})
            return
        status, payload = dispatch_api("POST", parsed.path, parse_qs(parsed.query), body)
        self._send_json(status, payload)


def main() -> None:
    parser = argparse.ArgumentParser(description="Start Super Interviewer local Web studio")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765)")
    args = parser.parse_args()

    prov = detect_providers()
    avail = [p["id"] for p in prov["providers"] if p["available"]]
    ws_list = [w["id"] for w in available_workspaces()]

    print("==========================================================")
    print("  Super Interviewer V0.1 (Local-First Open-Source Agent)")
    print(f"  URL       : http://{args.host}:{args.port}")
    print(f"  Workspaces: {', '.join(ws_list)}")
    print(f"  Providers : {', '.join(avail)} (default: {prov['default_provider']})")
    print("==========================================================")

    httpd = ThreadingHTTPServer((args.host, args.port), SuperInterviewerHandler)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped cleanly.")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
