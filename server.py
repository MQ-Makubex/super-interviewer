#!/usr/bin/env python3
"""Super Interviewer V0.2 — Zero-dependency local HTTP server."""

from __future__ import annotations

import argparse
import json
import mimetypes
import socket
import ssl
import sys
import threading
import time
import traceback
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core import db, exam, lifecycle, onboarding, scout, tls  # noqa: E402
from core.harness import list_personas, run_drill_turn  # noqa: E402
from core.ingestor import generate_jd_sprint, ingest_local_repo  # noqa: E402
from core.providers import ProviderError, detect_providers, ping_provider  # noqa: E402
from core.storage import (  # noqa: E402
    available_workspaces,
    load_workspace,
    merge_offline_sync_ops,
    read_node_manual,
    save_node_reflection,
    save_provider_config,
    select_node_question,
)

WEB_DIR = ROOT_DIR / "web"
SERVER_HOST = "127.0.0.1"
SERVER_PORT = 8765
HTTPS_ENABLED = False
HTTPS_PORT = 8443
CA_CERT_PATH: Path | None = None
HTTPS_SERVER_REF: "HttpsThreadingServer | None" = None


class HttpsThreadingServer(ThreadingHTTPServer):
    """ThreadingHTTPServer wrapping sockets per worker thread with live SAN cert refresh."""

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_cls: type[BaseHTTPRequestHandler],
        ssl_context: ssl.SSLContext,
        current_sans: list[str] | None = None,
    ):
        self.ssl_context = ssl_context
        self.current_sans = set(current_sans or [])
        self._tls_lock = threading.Lock()
        self._last_san_check = time.monotonic()
        super().__init__(server_address, handler_cls)

    def finish_request(self, request: Any, client_address: Any) -> None:
        maybe_refresh_tls_context(self)
        try:
            tls_sock = self.ssl_context.wrap_socket(request, server_side=True)
        except (ssl.SSLError, OSError):
            try:
                request.close()
            except OSError:
                pass
            return
        try:
            self.RequestHandlerClass(tls_sock, client_address, self)
        finally:
            try:
                tls_sock.close()
            except OSError:
                pass


def maybe_refresh_tls_context(srv: HttpsThreadingServer | None, force: bool = False) -> bool:
    """Re-sign leaf cert (keeping same Root CA) if physical Wi-Fi IP changed."""
    if srv is None:
        return False
    now = time.monotonic()
    if not force and (now - srv._last_san_check) < 20.0:
        return False
    with srv._tls_lock:
        now = time.monotonic()
        if not force and (now - srv._last_san_check) < 20.0:
            return False
        srv._last_san_check = now
        cur_ips = tls.detect_all_lan_ips()
        missing = [ip for ip in cur_ips if f"IP:{ip}" not in srv.current_sans]
        if not missing:
            return False
        try:
            cert_info = tls.ensure_local_https_certs()
            new_ctx = tls.build_ssl_context(cert_info["server_cert"], cert_info["server_key"])
            srv.ssl_context = new_ctx
            srv.current_sans = set(cert_info.get("sans") or [])
            return True
        except Exception:
            return False


def detect_lan_info(
    host: str = SERVER_HOST,
    port: int = SERVER_PORT,
    https_enabled: bool = HTTPS_ENABLED,
    https_port: int = HTTPS_PORT,
) -> dict[str, Any]:
    """Return local LAN/mDNS HTTP & HTTPS URLs dynamically without writing private IPs to logs."""
    raw_host = socket.gethostname().strip()
    local_name = raw_host if raw_host.endswith(".local") else f"{raw_host}.local"
    mdns_url = f"http://{local_name}:{port}"
    https_mdns_url = f"https://{local_name}:{https_port}" if https_enabled else ""
    lan_ips = tls.detect_all_lan_ips()
    lan_urls = [f"http://{ip}:{port}" for ip in lan_ips]
    setup_lan_urls = [f"http://{ip}:{port}/setup" for ip in lan_ips]
    https_lan_urls = [f"https://{ip}:{https_port}" for ip in lan_ips] if https_enabled else []
    return {
        "bound_host": host,
        "port": port,
        "lan_enabled": host in ("0.0.0.0", "::", ""),
        "mdns_url": mdns_url,
        "lan_urls": lan_urls,
        "https_enabled": https_enabled,
        "https_port": https_port if https_enabled else None,
        "https_mdns_url": https_mdns_url,
        "https_lan_urls": https_lan_urls,
        "setup_url": f"{mdns_url}/setup",
        "setup_lan_urls": setup_lan_urls,
        "ca_url": f"{mdns_url}/ca.crt",
        "hint": "请确认手机与电脑连在同一个 Wi-Fi，且手机未开启全局 VPN/代理拦截局域网。",
    }


def dispatch_api(
    method: str,
    path: str,
    query: dict[str, list[str]],
    body: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any]]:
    """Pure request dispatcher used by both HTTP handler and automated tests."""
    body = body or {}
    try:
        if method == "GET" and path == "/api/health":
            return HTTPStatus.OK, {
                "ok": True,
                "version": "1.0.0",
                "https_enabled": HTTPS_ENABLED,
                "https_port": HTTPS_PORT if HTTPS_ENABLED else None,
            }

        if method == "POST" and path == "/api/sync/merge":
            ops = body.get("ops")
            if not isinstance(ops, list):
                return HTTPStatus.BAD_REQUEST, {"error": "ops 必须是数组"}
            res = merge_offline_sync_ops(
                workspace_id=body.get("workspace_id"),
                ops=ops,
                provider_id=str(body.get("provider_id") or "mock"),
            )
            return HTTPStatus.OK, res

        if method == "GET" and path == "/api/lan_info":
            if HTTPS_ENABLED:
                maybe_refresh_tls_context(HTTPS_SERVER_REF, force=True)
            return HTTPStatus.OK, detect_lan_info(SERVER_HOST, SERVER_PORT, HTTPS_ENABLED, HTTPS_PORT)

        if method == "GET" and path == "/api/personas":
            return HTTPStatus.OK, {"personas": list_personas()}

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
                teach_backfill=bool(body.get("teach_backfill", False)),
                persona=str(body.get("persona") or "architect"),
                sub_qid=str(body.get("sub_qid") or ""),
                lang=str(body.get("lang") or "zh"),
            )
            return HTTPStatus.OK, result

        # V0.4 Lifecycle: Brag Harvester & Post-Interview 3m Debrief
        if method == "POST" and path == "/api/brag/git_preview":
            res = lifecycle.preview_recent_git(
                repo_path=str(body.get("repo_path") or ""),
                commit_ref=str(body.get("commit_ref") or ""),
                limit=int(body.get("limit") or 8),
            )
            return HTTPStatus.OK, res

        if method == "POST" and path == "/api/brag/capture":
            res = lifecycle.capture_brag_milestone(
                workspace_id=body.get("workspace_id"),
                repo_path=str(body.get("repo_path") or ""),
                commit_ref=str(body.get("commit_ref") or ""),
                raw_story=str(body.get("raw_story") or ""),
                provider_id=str(body.get("provider_id") or "mock"),
                lang=str(body.get("lang") or "zh"),
            )
            return HTTPStatus.OK, res

        if method == "POST" and path == "/api/debrief/ingest":
            res = lifecycle.ingest_post_interview_debrief(
                workspace_id=body.get("workspace_id"),
                company_tag=str(body.get("company_tag") or ""),
                raw_debrief=str(body.get("raw_debrief") or ""),
                provider_id=str(body.get("provider_id") or "mock"),
                lang=str(body.get("lang") or "zh"),
            )
            return HTTPStatus.OK, res

        # V0.4 30m Blind Mock Exam & Instant 1-Page Cheat Sheet
        if method == "POST" and path == "/api/exam/start":
            res = exam.start_mock_exam(
                workspace_id=body.get("workspace_id"),
                duration_min=int(body.get("duration_min") or 30),
                lang=str(body.get("lang") or "zh"),
                persona=str(body.get("persona") or "architect"),
            )
            return HTTPStatus.OK, res

        if method == "POST" and path == "/api/exam/turn":
            exam_id = str(body.get("exam_id") or "").strip()
            if not exam_id:
                return HTTPStatus.BAD_REQUEST, {"error": "缺少 exam_id"}
            res = exam.submit_exam_turn(
                workspace_id=body.get("workspace_id"),
                exam_id=exam_id,
                user_answer=str(body.get("answer") or ""),
                provider_id=str(body.get("provider_id") or "mock"),
            )
            return HTTPStatus.OK, res

        if method == "POST" and path == "/api/exam/finish":
            exam_id = str(body.get("exam_id") or "").strip()
            if not exam_id:
                return HTTPStatus.BAD_REQUEST, {"error": "缺少 exam_id"}
            res = exam.finish_mock_exam(
                workspace_id=body.get("workspace_id"),
                exam_id=exam_id,
                provider_id=str(body.get("provider_id") or "mock"),
            )
            return HTTPStatus.OK, res

        if method == "GET" and path == "/api/workspace/cheatsheet":
            ws_id = (query.get("workspace_id") or [None])[0]
            lang = (query.get("lang") or ["zh"])[0]
            res = exam.build_cheatsheet(workspace_id=ws_id, lang=lang)
            return HTTPStatus.OK, res

        # Multi-question playlist, reflection & manual viewer
        if method == "POST" and path == "/api/node/select_question":
            node_id = str(body.get("node_id") or "").strip()
            qid = str(body.get("qid") or "").strip()
            if not node_id or not qid:
                return HTTPStatus.BAD_REQUEST, {"error": "缺少 node_id 或 qid"}
            res = select_node_question(
                workspace_id=body.get("workspace_id"),
                node_id=node_id,
                qid=qid,
                reset_chat=bool(body.get("reset_chat", False)),
            )
            return HTTPStatus.OK, res

        if method == "POST" and path == "/api/node/reflection":
            node_id = str(body.get("node_id") or "").strip()
            if not node_id:
                return HTTPStatus.BAD_REQUEST, {"error": "缺少 node_id"}
            res = save_node_reflection(
                workspace_id=body.get("workspace_id"),
                node_id=node_id,
                my_topic_reflection=body.get("my_topic_reflection"),
                qid=body.get("qid"),
                my_reflection=body.get("my_reflection"),
            )
            return HTTPStatus.OK, res

        if method == "GET" and path == "/api/node/manual":
            ws_id = (query.get("workspace_id") or [None])[0]
            node_id = (query.get("node_id") or [""])[0].strip()
            if not node_id:
                return HTTPStatus.BAD_REQUEST, {"error": "缺少 node_id"}
            res = read_node_manual(workspace_id=ws_id, node_id=node_id)
            return HTTPStatus.OK, res

        # V0.3 Optimal Cold-Start: Claim-Evidence-Gap Audit -> isolated private workspace
        if method == "POST" and path == "/api/onboarding/coldstart":
            res = onboarding.build_coldstart_workspace(
                workspace_id=body.get("workspace_id"),
                create_new=bool(body.get("create_new", True)),
                workspace_title=str(body.get("workspace_title") or ""),
                repo_path=str(body.get("repo_path") or ""),
                resume_text=str(body.get("resume_text") or ""),
                jd_text=str(body.get("jd_text") or ""),
                notes_markdown=str(body.get("notes_markdown") or ""),
                provider_id=str(body.get("provider_id") or "mock"),
                use_web_search=bool(body.get("use_web_search", True)),
            )
            return HTTPStatus.OK, res

        # Q0 + Q1 + Q4 + Q5: Two-step scout & evidence preview
        if method == "POST" and path == "/api/scout/preview":
            res = scout.preview_evidence(
                repo_path=str(body.get("repo_path") or ""),
                resume_text=str(body.get("resume_text") or ""),
                jd_text=str(body.get("jd_text") or ""),
            )
            return HTTPStatus.OK, res

        if method == "POST" and path == "/api/scout/run":
            res = scout.run_scout_pipeline(
                workspace_id=body.get("workspace_id"),
                repo_path=str(body.get("repo_path") or ""),
                resume_text=str(body.get("resume_text") or ""),
                jd_text=str(body.get("jd_text") or ""),
                provider_id=str(body.get("provider_id") or "mock"),
                use_web_search=bool(body.get("use_web_search", True)),
                allow_stretch=bool(body.get("allow_stretch", True)),
            )
            return HTTPStatus.OK, res

        # SQLite domain question bank
        if method == "GET" and path == "/api/bank/questions":
            ws_id = (query.get("workspace_id") or [None])[0]
            domain = (query.get("domain") or [""])[0]
            status = (query.get("status") or [""])[0]
            items = db.list_questions(workspace_id=ws_id, domain=domain, status=status, limit=120)
            stats = db.get_bank_stats(workspace_id=ws_id)
            return HTTPStatus.OK, {"questions": items, "stats": stats}

        if method == "POST" and path == "/api/bank/paste":
            res = scout.ingest_pasted_notes(
                workspace_id=body.get("workspace_id"),
                raw_notes=str(body.get("raw_notes") or ""),
                domain=str(body.get("domain") or ""),
                provider_id=str(body.get("provider_id") or "mock"),
                graft_to_workspace=bool(body.get("graft_to_workspace", False)),
            )
            return HTTPStatus.OK, res

        if method == "POST" and path == "/api/bank/status":
            qid = str(body.get("id") or "").strip()
            new_status = str(body.get("status") or "").strip()
            if not qid or not new_status:
                return HTTPStatus.BAD_REQUEST, {"error": "缺少 id 或 status"}
            updated = db.update_question_status(
                qid, new_status, workspace_id=body.get("workspace_id")
            )
            return HTTPStatus.OK, {
                "question": updated,
                "stats": db.get_bank_stats(workspace_id=body.get("workspace_id")),
            }

        if method == "POST" and path == "/api/bank/graft":
            qid = str(body.get("id") or "").strip()
            if not qid:
                return HTTPStatus.BAD_REQUEST, {"error": "缺少母题 id"}
            res = scout.graft_question_to_workspace(
                workspace_id=body.get("workspace_id"),
                qid=qid,
                allow_stretch=bool(body.get("allow_stretch", True)),
            )
            return HTTPStatus.OK, res

        # Legacy ingest endpoints kept for compatibility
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


MAX_BODY_BYTES = 2 * 1024 * 1024


class SuperInterviewerHandler(BaseHTTPRequestHandler):
    server_version = "SuperInterviewer/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:
        print(f"[http] {self.address_string()} - {fmt % args}")

    def _send_bytes(
        self,
        status: int,
        raw: bytes,
        content_type: str,
        extra_headers: dict[str, str] | None = None,
        head_only: bool = False,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        if not head_only:
            self.wfile.write(raw)

    def _send_json(self, status: int, payload: dict[str, Any], head_only: bool = False) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(
            status,
            raw,
            "application/json; charset=utf-8",
            {"Cache-Control": "no-store"},
            head_only=head_only,
        )

    def _serve_static(self, rel_path: str, head_only: bool = False) -> None:
        target = (WEB_DIR / rel_path.lstrip("/")).resolve()
        if target == WEB_DIR.resolve() or not str(target).startswith(str(WEB_DIR.resolve())):
            target = WEB_DIR / "index.html"
        if not target.exists() or target.is_dir():
            target = WEB_DIR / "index.html"
        suffix = target.suffix.lower()
        mime_map = {
            ".webmanifest": "application/manifest+json; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".svg": "image/svg+xml",
            ".html": "text/html; charset=utf-8",
            ".json": "application/json; charset=utf-8",
        }
        if suffix in mime_map:
            content_type = mime_map[suffix]
        else:
            ctype, _ = mimetypes.guess_type(str(target))
            content_type = f"{ctype or 'text/html'}; charset=utf-8"
        raw = target.read_bytes()
        headers = {"Cache-Control": "no-store"}
        if target.name == "sw.js":
            headers = {"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"}
        self._send_bytes(HTTPStatus.OK, raw, content_type, headers, head_only=head_only)

    def _handle_get_or_head(self, head_only: bool = False) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/workspace/backup":
            query = parse_qs(parsed.query)
            ws_id = (query.get("id") or [None])[0]
            data = load_workspace(ws_id)
            safe_id = str(data.get("workspace_id") or "workspace").replace('"', "")
            raw = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
            self._send_bytes(
                HTTPStatus.OK,
                raw,
                "application/json; charset=utf-8",
                {
                    "Cache-Control": "no-store",
                    "Content-Disposition": f'attachment; filename="super-interviewer-{safe_id}-backup.json"',
                },
                head_only=head_only,
            )
            return
        if parsed.path.startswith("/api/"):
            status, payload = dispatch_api("GET", parsed.path, parse_qs(parsed.query))
            self._send_json(status, payload, head_only=head_only)
            return
        if parsed.path == "/ca.crt":
            ca_file = CA_CERT_PATH or (tls.DEFAULT_CERTS_DIR / tls.CA_CERT_NAME)
            if not ca_file.is_file():
                self._send_json(
                    HTTPStatus.NOT_FOUND,
                    {"error": "尚未生成本机 Root CA，请用 python3 server.py --lan --https 启动服务。"},
                    head_only=head_only,
                )
                return
            raw = ca_file.read_bytes()
            self._send_bytes(
                HTTPStatus.OK,
                raw,
                "application/x-x509-ca-cert",
                {
                    "Cache-Control": "no-store",
                    "Content-Disposition": 'attachment; filename="SuperInterviewer-Local-CA.crt"',
                },
                head_only=head_only,
            )
            return
        if parsed.path in ("/setup", "/setup/"):
            self._serve_static("setup.html", head_only=head_only)
            return
        if parsed.path in ("/", "/m", "/m/"):
            self._serve_static("index.html", head_only=head_only)
            return
        self._serve_static(parsed.path, head_only=head_only)

    def do_HEAD(self) -> None:  # noqa: N802
        self._handle_get_or_head(head_only=True)

    def do_GET(self) -> None:  # noqa: N802
        self._handle_get_or_head(head_only=False)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "非法 Content-Length"})
            return
        if length > MAX_BODY_BYTES:
            self._send_json(
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                {"error": "请求体超过 2MB 上限"},
            )
            return
        raw_body = self.rfile.read(length) if length > 0 else b"{}"
        try:
            body = json.loads(raw_body.decode("utf-8")) if raw_body else {}
        except json.JSONDecodeError:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "请求体不是合法 JSON"})
            return
        status, payload = dispatch_api("POST", parsed.path, parse_qs(parsed.query), body)
        self._send_json(status, payload)


def main() -> None:
    global SERVER_HOST, SERVER_PORT, HTTPS_ENABLED, HTTPS_PORT, CA_CERT_PATH, HTTPS_SERVER_REF
    parser = argparse.ArgumentParser(description="Start Super Interviewer local Web studio")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765)")
    parser.add_argument("--lan", action="store_true", help="Expose on local Wi-Fi (bind 0.0.0.0)")
    parser.add_argument("--https", action="store_true", help="Also start local HTTPS server with auto-managed Root CA")
    parser.add_argument("--https-port", type=int, default=8443, help="HTTPS bind port (default: 8443)")
    args = parser.parse_args()

    host = "0.0.0.0" if args.lan else args.host
    SERVER_HOST = host
    SERVER_PORT = args.port
    HTTPS_PORT = args.https_port

    https_server: HttpsThreadingServer | None = None
    if args.https:
        cert_info = tls.ensure_local_https_certs()
        CA_CERT_PATH = cert_info["ca_cert"]
        HTTPS_ENABLED = True
        ssl_ctx = tls.build_ssl_context(cert_info["server_cert"], cert_info["server_key"])
        https_server = HttpsThreadingServer(
            (host, args.https_port),
            SuperInterviewerHandler,
            ssl_context=ssl_ctx,
            current_sans=cert_info.get("sans"),
        )
        HTTPS_SERVER_REF = https_server
        threading.Thread(target=https_server.serve_forever, daemon=True).start()

    prov = detect_providers()
    avail = [p["id"] for p in prov["providers"] if p["available"]]
    ws_list = [w["id"] for w in available_workspaces()]
    stats = db.get_bank_stats(workspace_id=ws_list[0] if ws_list else "demo")
    lan_info = detect_lan_info(host, args.port, HTTPS_ENABLED, HTTPS_PORT)

    print("==========================================================")
    print("  Super Interviewer V1.0 (Unified Studio + Mobile PWA + Dual-Stack HTTPS)")
    print(f"  HTTP URL  : http://127.0.0.1:{args.port}")
    if HTTPS_ENABLED:
        print(f"  HTTPS URL : https://127.0.0.1:{args.https_port}/m")
    if lan_info["lan_enabled"]:
        print(f"  LAN (WiFi): {lan_info['mdns_url']}/m (click 📱 in UI for LAN IP)")
        if HTTPS_ENABLED:
            print(f"  HTTPS LAN : {lan_info['https_mdns_url']}/m (PWA + Mic unlocked)")
            print(f"  CA Setup  : {lan_info['setup_url']} (one-time 20s trust)")
    print(f"  Workspaces: {', '.join(ws_list)} | SQLite Bank: {stats['totals']['usable']} Qs")
    print(f"  Providers : {', '.join(avail)} (default: {prov['default_provider']})")
    print("==========================================================")

    httpd = ThreadingHTTPServer((host, args.port), SuperInterviewerHandler)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped cleanly.")
    finally:
        httpd.server_close()
        if https_server is not None:
            https_server.shutdown()
            https_server.server_close()


if __name__ == "__main__":
    main()
