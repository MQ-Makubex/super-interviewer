"""Zero-dependency local Root CA & SAN TLS certificate manager (OpenSSL CLI)."""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import time
from pathlib import Path
from typing import Any

from core.storage import PRIVATE_DIR

DEFAULT_CERTS_DIR = PRIVATE_DIR / "certs"
CA_CERT_NAME = "si-root-ca.crt"
CA_KEY_NAME = "si-root-ca.key"
SERVER_CERT_NAME = "server.crt"
SERVER_KEY_NAME = "server.key"
META_NAME = "cert_meta.json"

_DNS_LABEL_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")


def _find_openssl() -> str:
    found = shutil.which("openssl")
    if found:
        return found
    for fallback in ("/usr/bin/openssl", "/opt/homebrew/bin/openssl", "/usr/local/bin/openssl"):
        if os.path.isfile(fallback):
            return fallback
    raise RuntimeError("未找到 openssl 命令，无法生成本地 HTTPS 证书。")


_SKIP_IP_PREFIXES = ("127.", "169.254.", "198.18.", "198.19.")
_PHYS_IFACE_PREFIXES = ("en", "eth", "wlan", "wlp")


def detect_all_lan_ips() -> list[str]:
    """Return physical Wi-Fi/Ethernet IPv4 addresses, excluding loopback & VPN/TUN proxy ranges."""
    found: list[str] = []

    def _add(addr: str) -> None:
        clean = str(addr or "").strip()
        if not clean or clean.startswith(_SKIP_IP_PREFIXES):
            return
        parts = clean.split(".")
        if len(parts) == 4 and all(p.isdigit() for p in parts) and clean not in found:
            found.append(clean)

    ifconfig_bin = shutil.which("ifconfig") or "/sbin/ifconfig"
    if os.path.isfile(ifconfig_bin):
        try:
            proc = subprocess.run(
                [ifconfig_bin],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                universal_newlines=True,
                timeout=3,
            )
            cur_iface = ""
            for line in (proc.stdout or "").splitlines():
                m = re.match(r"^([A-Za-z0-9._-]+):", line)
                if m:
                    cur_iface = m.group(1)
                elif cur_iface.startswith(_PHYS_IFACE_PREFIXES) and "inet " in line:
                    tokens = line.strip().split()
                    if len(tokens) >= 2 and tokens[0] == "inet":
                        _add(tokens[1])
        except (OSError, subprocess.SubprocessError):
            pass

    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect(("198.51.100.1", 80))
            _add(sock.getsockname()[0])
        finally:
            sock.close()
    except OSError:
        pass

    return found


def _collect_sans(
    extra_dns: list[str] | None = None,
    extra_ips: list[str] | None = None,
) -> tuple[list[str], list[str]]:
    dns_set: set[str] = {"localhost"}
    ip_set: set[str] = {"127.0.0.1"}

    raw_host = socket.gethostname().strip().rstrip(".")
    if raw_host:
        if raw_host.endswith(".local"):
            dns_set.add(raw_host)
            short = raw_host[:-6]
            if _DNS_LABEL_RE.match(short):
                dns_set.add(short)
        else:
            dns_set.add(f"{raw_host}.local")
            if _DNS_LABEL_RE.match(raw_host):
                dns_set.add(raw_host)

    for ip in detect_all_lan_ips():
        ip_set.add(ip)

    for d in extra_dns or []:
        clean = str(d or "").strip().rstrip(".")
        if clean:
            dns_set.add(clean)
    for ip in extra_ips or []:
        clean = str(ip or "").strip()
        if clean:
            ip_set.add(clean)

    return sorted(dns_set), sorted(ip_set)


def _run_openssl(args: list[str]) -> None:
    cmd = [_find_openssl()] + args
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"OpenSSL 命令失败: {err[:400]}")


def _chmod_private(path: Path, mode: int = 0o600) -> None:
    try:
        os.chmod(str(path), mode)
    except OSError:
        pass


def ensure_local_https_certs(
    extra_dns: list[str] | None = None,
    extra_ips: list[str] | None = None,
    certs_dir: Path | None = None,
) -> dict[str, Any]:
    """Ensure a persistent local Root CA and a 365-day SAN leaf server cert exist."""
    cdir = Path(certs_dir or DEFAULT_CERTS_DIR)
    cdir.mkdir(parents=True, exist_ok=True)
    _chmod_private(cdir, 0o700)

    ca_key = cdir / CA_KEY_NAME
    ca_cert = cdir / CA_CERT_NAME
    ca_srl = cdir / "si-root-ca.srl"
    srv_key = cdir / SERVER_KEY_NAME
    srv_cert = cdir / SERVER_CERT_NAME
    meta_file = cdir / META_NAME

    dns_list, ip_list = _collect_sans(extra_dns=extra_dns, extra_ips=extra_ips)
    sans = [f"DNS:{d}" for d in dns_list] + [f"IP:{i}" for i in ip_list]

    ca_created = False
    if not ca_key.is_file() or not ca_cert.is_file():
        ca_cnf = cdir / "_ca.cnf"
        ca_cnf.write_text(
            "\n".join(
                [
                    "[req]",
                    "distinguished_name = dn",
                    "x509_extensions = v3_ca",
                    "prompt = no",
                    "",
                    "[dn]",
                    "O = Super Interviewer Local-First",
                    "CN = Super Interviewer Local CA",
                    "",
                    "[v3_ca]",
                    "basicConstraints = critical, CA:TRUE",
                    "keyUsage = critical, digitalSignature, cRLSign, keyCertSign",
                    "subjectKeyIdentifier = hash",
                    "authorityKeyIdentifier = keyid:always,issuer",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        try:
            _run_openssl(
                [
                    "req",
                    "-x509",
                    "-newkey",
                    "rsa:2048",
                    "-nodes",
                    "-sha256",
                    "-days",
                    "3650",
                    "-keyout",
                    str(ca_key),
                    "-out",
                    str(ca_cert),
                    "-config",
                    str(ca_cnf),
                    "-extensions",
                    "v3_ca",
                ]
            )
            _chmod_private(ca_key, 0o600)
            ca_created = True
        finally:
            if ca_cnf.exists():
                ca_cnf.unlink()

    now_ts = int(time.time())
    reuse_leaf = False
    if not ca_created and srv_key.is_file() and srv_cert.is_file() and meta_file.is_file():
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            if meta.get("sans") == sans and int(meta.get("expires_ts") or 0) > now_ts + 30 * 86400:
                reuse_leaf = True
        except (OSError, json.JSONDecodeError, ValueError):
            reuse_leaf = False

    reissued = False
    if not reuse_leaf:
        csr_file = cdir / "_server.csr"
        ext_file = cdir / "_server.ext"
        primary_cn = dns_list[0]
        for cand in dns_list:
            if cand.endswith(".local"):
                primary_cn = cand
                break
        alt_lines = [f"DNS.{idx} = {name}" for idx, name in enumerate(dns_list, start=1)]
        alt_lines.extend([f"IP.{idx} = {addr}" for idx, addr in enumerate(ip_list, start=1)])
        ext_file.write_text(
            "\n".join(
                [
                    "[v3_req]",
                    "basicConstraints = CA:FALSE",
                    "keyUsage = critical, digitalSignature, keyEncipherment",
                    "extendedKeyUsage = serverAuth",
                    "subjectKeyIdentifier = hash",
                    "authorityKeyIdentifier = keyid,issuer",
                    "subjectAltName = @alt_names",
                    "",
                    "[alt_names]",
                ]
                + alt_lines
                + [""]
            ),
            encoding="utf-8",
        )
        try:
            _run_openssl(
                [
                    "req",
                    "-newkey",
                    "rsa:2048",
                    "-nodes",
                    "-keyout",
                    str(srv_key),
                    "-out",
                    str(csr_file),
                    "-subj",
                    f"/O=Super Interviewer Local-First/CN={primary_cn}",
                ]
            )
            _run_openssl(
                [
                    "x509",
                    "-req",
                    "-in",
                    str(csr_file),
                    "-CA",
                    str(ca_cert),
                    "-CAkey",
                    str(ca_key),
                    "-CAcreateserial",
                    "-CAserial",
                    str(ca_srl),
                    "-out",
                    str(srv_cert),
                    "-days",
                    "365",
                    "-sha256",
                    "-extfile",
                    str(ext_file),
                    "-extensions",
                    "v3_req",
                ]
            )
            _chmod_private(srv_key, 0o600)
            expires_ts = now_ts + 365 * 86400
            meta_file.write_text(
                json.dumps(
                    {
                        "sans": sans,
                        "issued_ts": now_ts,
                        "expires_ts": expires_ts,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            reissued = True
        finally:
            for tmp in (csr_file, ext_file):
                if tmp.exists():
                    tmp.unlink()

    return {
        "certs_dir": cdir,
        "ca_cert": ca_cert,
        "server_cert": srv_cert,
        "server_key": srv_key,
        "sans": sans,
        "ca_created": ca_created,
        "reissued": reissued,
    }


def build_ssl_context(server_cert: Path, server_key: Path) -> ssl.SSLContext:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    if hasattr(ssl, "TLSVersion"):
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(certfile=str(server_cert), keyfile=str(server_key))
    return ctx
