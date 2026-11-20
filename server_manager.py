import os
import re
import ssl
import json
import time
import shutil
import socket
import platform
import logging
import subprocess
import urllib.request
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Tuple

from security_manager import get_writable_data_dir, get_security_settings, add_allowed_domain

logger = logging.getLogger("server_manager")

DATA_DIR = get_writable_data_dir()
SERVER_CONFIG_FILE = os.path.join(DATA_DIR, "server_config.json")

NGINX_SITE_NAME = "yt-dlp-api"
NGINX_SITES_AVAILABLE = f"/etc/nginx/sites-available/{NGINX_SITE_NAME}"
NGINX_SITES_ENABLED = f"/etc/nginx/sites-enabled/{NGINX_SITE_NAME}"
NGINX_DEFAULT_ENABLED = "/etc/nginx/sites-enabled/default"
CERTBOT_WEBROOT = "/var/www/certbot"
SYSTEMD_SERVICE_NAME = os.getenv("SYSTEMD_SERVICE_NAME", "yt-dlp-api")

# كاش خفيف للـ IP العام لتجنب طلبات الشبكة المتكررة في كل تحديث للوحة
_PUBLIC_IP_CACHE: Dict[str, Any] = {"ipv4": None, "ipv6": None, "ts": 0.0}
_PUBLIC_IP_TTL = 300.0  # 5 دقائق

DOMAIN_REGEX = re.compile(
    r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$"
)
EMAIL_REGEX = re.compile(
    r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,63}$"
)
IPV4_REGEX = re.compile(r"^(?:\d{1,3}\.){3}\d{1,3}$")


# ===================== CONFIG PERSISTENCE =====================

def _default_server_config() -> Dict[str, Any]:
    return {
        "domain": "",
        "email": "",
        "include_www": False,
        "force_https": True,
        "enable_hsts": False,
        "block_direct_ip": False,
        "ssl_enabled": False,
        "ssl_staging": False,
        "ssl_issued_at": None,
        "client_max_body_size": "50M",
        "proxy_read_timeout": 3600,
        "updated_at": int(time.time()),
    }


def load_server_config() -> Dict[str, Any]:
    """تحميل إعدادات السيرفر والدومين من ملف JSON الدائم."""
    defaults = _default_server_config()
    if os.path.exists(SERVER_CONFIG_FILE):
        try:
            with open(SERVER_CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                defaults.update(data)
        except Exception as e:
            logger.error(f"Failed to load server_config.json: {e}")
    return defaults


def save_server_config(cfg: Dict[str, Any]) -> bool:
    """حفظ إعدادات السيرفر والدومين في ملف JSON دائم."""
    cfg["updated_at"] = int(time.time())
    try:
        os.makedirs(os.path.dirname(SERVER_CONFIG_FILE), exist_ok=True)
        with open(SERVER_CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
        return True
    except Exception as e:
        logger.error(f"Failed to save server_config.json: {e}")
        return False


def get_configured_public_base_url() -> Optional[str]:
    """إرجاع رابط الدومين المفعّل على السيرفر إن وُجد (لاستخدامه في توليد روابط البث)."""
    cfg = load_server_config()
    domain = (cfg.get("domain") or "").strip().lower()
    if not domain or not DOMAIN_REGEX.match(domain):
        return None
    scheme = "https" if cfg.get("ssl_enabled") else "http"
    return f"{scheme}://{domain}"


# ===================== VALIDATION HELPERS =====================

def sanitize_domain(raw_domain: str) -> Tuple[bool, str, str]:
    """تنظيف والتحقق الصارم من صحة اسم الدومين لمنع أي أحرف خطرة أو غير صالحة."""
    if not raw_domain or not isinstance(raw_domain, str):
        return False, "", "يرجى إدخال اسم الدومين."

    cleaned = raw_domain.strip().lower()
    cleaned = re.sub(r"^https?://", "", cleaned)
    cleaned = cleaned.split("/")[0].split("?")[0].split("#")[0]
    cleaned = cleaned.split(":")[0].strip().rstrip(".")

    if not cleaned:
        return False, "", "اسم الدومين فارغ أو غير صالح."
    if IPV4_REGEX.match(cleaned) or cleaned in ("localhost", "127.0.0.1"):
        return False, "", "يرجى إدخال اسم دومين حقيقي (مثل api.example.com) وليس عنوان IP أو localhost."
    if len(cleaned) > 253 or not DOMAIN_REGEX.match(cleaned):
        return False, "", f"صيغة الدومين '{cleaned}' غير صالحة. مثال صحيح: api.myacademy.com"

    return True, cleaned, "دومين صالح."


def sanitize_email(raw_email: Optional[str]) -> Tuple[bool, str, str]:
    """التحقق من صحة البريد الإلكتروني الخاص بشهادات Let's Encrypt."""
    if not raw_email or not raw_email.strip():
        return True, "", "بدون بريد إلكتروني."
    cleaned = raw_email.strip()
    if len(cleaned) > 254 or not EMAIL_REGEX.match(cleaned):
        return False, "", f"صيغة البريد الإلكتروني '{cleaned}' غير صالحة."
    return True, cleaned, "بريد صالح."


# ===================== ENVIRONMENT & COMMAND HELPERS =====================

def is_linux_os() -> bool:
    return platform.system().lower() == "linux"


def is_running_in_docker() -> bool:
    if os.path.exists("/.dockerenv"):
        return True
    try:
        if os.path.exists("/proc/1/cgroup"):
            with open("/proc/1/cgroup", "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()
                if "docker" in content or "kubepods" in content or "containerd" in content:
                    return True
    except Exception:
        pass
    return bool(os.getenv("RAILWAY_ENVIRONMENT") or os.getenv("RAILWAY_PUBLIC_DOMAIN"))


def get_os_pretty_name() -> str:
    if is_linux_os() and os.path.exists("/etc/os-release"):
        try:
            with open("/etc/os-release", "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if line.startswith("PRETTY_NAME="):
                        return line.split("=", 1)[1].strip().strip('"')
        except Exception:
            pass
    return f"{platform.system()} {platform.release()}"


def is_root_user() -> bool:
    if not is_linux_os():
        return False
    try:
        return os.geteuid() == 0
    except AttributeError:
        return False


def can_run_privileged() -> Tuple[bool, str]:
    """التحقق من توفر صلاحيات root أو sudo بدون كلمة مرور لإدارة Nginx و Certbot."""
    if not is_linux_os():
        return False, "نظام التشغيل الحالي ليس Linux/Ubuntu."
    if is_root_user():
        return True, "root"
    if shutil.which("sudo"):
        try:
            proc = subprocess.run(
                ["sudo", "-n", "true"],
                capture_output=True,
                text=True,
                timeout=3,
            )
            if proc.returncode == 0:
                return True, "sudo"
        except Exception:
            pass
    return False, "لا توجد صلاحيات root أو sudo بدون كلمة مرور."


def _run_sys_cmd(
    cmd: List[str],
    privileged: bool = False,
    timeout: int = 30,
    input_text: Optional[str] = None,
) -> Tuple[bool, int, str, str]:
    """تشغيل أمر نظام بأمان (بدون shell=True) وإرجاع الحالة والمخرجات."""
    full_cmd = list(cmd)
    if privileged and is_linux_os() and not is_root_user():
        if shutil.which("sudo"):
            full_cmd = ["sudo", "-n"] + full_cmd

    try:
        proc = subprocess.run(
            full_cmd,
            input=input_text,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return (
            proc.returncode == 0,
            proc.returncode,
            (proc.stdout or "").strip(),
            (proc.stderr or "").strip(),
        )
    except subprocess.TimeoutExpired:
        return False, -1, "", f"انتهت مهلة تنفيذ الأمر بعد {timeout} ثانية."
    except FileNotFoundError:
        return False, -2, "", f"الأداة غير مثبتة: {cmd[0]}"
    except Exception as e:
        return False, -3, "", str(e)


def _write_privileged_file(path: str, content: str) -> Tuple[bool, str]:
    """كتابة ملف نظام (مثل إعدادات Nginx) سواء بصلاحية root مباشرة أو عبر sudo tee."""
    try:
        if is_root_user() or not is_linux_os():
            parent = os.path.dirname(path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(content)
            return True, "ok"

        ok, _, _, err = _run_sys_cmd(["tee", path], privileged=True, timeout=10, input_text=content)
        if ok:
            return True, "ok"
        return False, err or f"تعذر الكتابة في {path}"
    except Exception as e:
        return False, str(e)


def _read_privileged_file(path: str) -> Optional[str]:
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read()
    except PermissionError:
        ok, _, out, _ = _run_sys_cmd(["cat", path], privileged=True, timeout=5)
        return out if ok else None
    except Exception:
        return None


def get_app_port() -> int:
    try:
        return int(os.getenv("PORT", "8000"))
    except ValueError:
        return 8000


# ===================== PUBLIC IP & DNS DETECTION =====================

def get_public_ips(force_refresh: bool = False) -> Dict[str, Optional[str]]:
    """جلب عنوان الـ IPv4 و IPv6 العام للسيرفر مع كاش 5 دقائق."""
    now = time.time()
    if not force_refresh and (now - _PUBLIC_IP_CACHE["ts"]) < _PUBLIC_IP_TTL and _PUBLIC_IP_CACHE["ipv4"]:
        return {"ipv4": _PUBLIC_IP_CACHE["ipv4"], "ipv6": _PUBLIC_IP_CACHE["ipv6"]}

    ipv4 = None
    ipv6 = None

    for url in ("https://api.ipify.org", "https://ipv4.icanhazip.com", "https://ifconfig.me/ip"):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "yt-dlp-api-server-manager/1.0"})
            with urllib.request.urlopen(req, timeout=3) as resp:
                candidate = resp.read().decode("utf-8", errors="ignore").strip()
                if IPV4_REGEX.match(candidate):
                    ipv4 = candidate
                    break
        except Exception:
            continue

    for url in ("https://api6.ipify.org", "https://ipv6.icanhazip.com"):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "yt-dlp-api-server-manager/1.0"})
            with urllib.request.urlopen(req, timeout=2.5) as resp:
                candidate = resp.read().decode("utf-8", errors="ignore").strip()
                if ":" in candidate and len(candidate) <= 45:
                    ipv6 = candidate
                    break
        except Exception:
            continue

    _PUBLIC_IP_CACHE["ipv4"] = ipv4
    _PUBLIC_IP_CACHE["ipv6"] = ipv6
    _PUBLIC_IP_CACHE["ts"] = now
    return {"ipv4": ipv4, "ipv6": ipv6}


def check_domain_dns(raw_domain: str) -> Dict[str, Any]:
    """فحص توجيه سجلات DNS للدومين (A & AAAA) ومقارنتها بعنوان IP السيرفر."""
    valid, domain, msg = sanitize_domain(raw_domain)
    if not valid:
        return {
            "success": False,
            "valid_domain": False,
            "domain": raw_domain,
            "message": msg,
        }

    server_ips = get_public_ips()
    server_v4 = server_ips.get("ipv4")
    server_v6 = server_ips.get("ipv6")

    resolved_v4: List[str] = []
    resolved_v6: List[str] = []
    dns_error = None

    try:
        infos = socket.getaddrinfo(domain, None)
        for family, _, _, _, sockaddr in infos:
            ip = sockaddr[0]
            if family == socket.AF_INET and ip not in resolved_v4:
                resolved_v4.append(ip)
            elif family == socket.AF_INET6 and ip not in resolved_v6:
                resolved_v6.append(ip)
    except socket.gaierror as e:
        dns_error = str(e)
    except Exception as e:
        dns_error = str(e)

    v4_match = bool(server_v4 and server_v4 in resolved_v4)
    v6_match = bool(server_v6 and server_v6 in resolved_v6)
    points_to_server = v4_match or v6_match

    if dns_error or (not resolved_v4 and not resolved_v6):
        status = "unresolved"
        summary = (
            f"لم يتم العثور على سجل DNS للدومين ({domain}) بعد. "
            f"يرجى إضافة سجل A في لوحة الدومين يشير إلى IP السيرفر: {server_v4 or 'IP السيرفر'}."
        )
    elif points_to_server:
        status = "matched"
        summary = f"ممتاز! الدومين ({domain}) موجّه بشكل صحيح إلى هذا السيرفر وجاهز لإصدار شهادة SSL فوراً."
    else:
        status = "mismatch"
        summary = (
            f"تنبيه: الدومين ({domain}) يشير حالياً إلى ({', '.join(resolved_v4 or resolved_v6)}) "
            f"بينما IP هذا السيرفر هو ({server_v4 or 'غير معروف'}). "
            f"إذا كنت تستخدم Cloudflare Proxy، عطّل السحابة البرتقالية (اجعلها DNS Only) مؤقتاً أثناء إصدار شهادة SSL."
        )

    return {
        "success": True,
        "valid_domain": True,
        "domain": domain,
        "status": status,
        "points_to_server": points_to_server,
        "server_ipv4": server_v4,
        "server_ipv6": server_v6,
        "resolved_ipv4": resolved_v4,
        "resolved_ipv6": resolved_v6,
        "dns_error": dns_error,
        "message": summary,
    }


# ===================== SSL CERTIFICATE INSPECTION =====================

def _parse_openssl_date(date_str: str) -> Optional[datetime]:
    """تحويل صيغة تاريخ OpenSSL (مثل Nov 20 01:00:00 2026 GMT) إلى كائن datetime."""
    date_str = date_str.strip()
    for fmt in ("%b %d %H:%M:%S %Y %Z", "%b  %d %H:%M:%S %Y %Z"):
        try:
            dt = datetime.strptime(date_str, fmt)
            return dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def inspect_ssl_certificate(domain: str) -> Dict[str, Any]:
    """فحص شهادة SSL المحلية في Let's Encrypt أو عبر اتصال TLS حي واستخراج تفاصيل الصلاحية."""
    result: Dict[str, Any] = {
        "exists": False,
        "active": False,
        "domain": domain,
        "cert_path": f"/etc/letsencrypt/live/{domain}/fullchain.pem" if domain else None,
        "key_path": f"/etc/letsencrypt/live/{domain}/privkey.pem" if domain else None,
        "issuer": None,
        "subject": None,
        "valid_from": None,
        "valid_until": None,
        "days_remaining": None,
        "san_domains": [],
        "source": "none",
        "status": "none",
        "status_text": "لا توجد شهادة SSL مثبتة",
    }

    if not domain:
        return result

    cert_path = result["cert_path"]
    key_path = result["key_path"]

    # 1. الفحص المحلي المباشر لملف الشهادة على سيرفر Ubuntu
    if is_linux_os() and cert_path and key_path:
        has_cert = os.path.exists(cert_path)
        if not has_cert:
            ok_test, _, _, _ = _run_sys_cmd(["test", "-f", cert_path], privileged=True, timeout=4)
            has_cert = ok_test

        if has_cert and shutil.which("openssl"):
            ok, _, out, _ = _run_sys_cmd(
                [
                    "openssl", "x509", "-in", cert_path,
                    "-noout", "-subject", "-issuer", "-dates", "-ext", "subjectAltName",
                ],
                privileged=True,
                timeout=6,
            )
            if ok and out:
                result["exists"] = True
                result["active"] = True
                result["source"] = "local_letsencrypt"

                for line in out.splitlines():
                    s = line.strip()
                    if s.startswith("subject="):
                        result["subject"] = s.split("=", 1)[1].strip()
                    elif s.startswith("issuer="):
                        issuer_raw = s.split("=", 1)[1].strip()
                        cn_match = re.search(r"CN\s*=\s*([^,/]+)", issuer_raw)
                        o_match = re.search(r"O\s*=\s*([^,/]+)", issuer_raw)
                        if o_match and cn_match:
                            result["issuer"] = f"{o_match.group(1).strip()} ({cn_match.group(1).strip()})"
                        elif cn_match:
                            result["issuer"] = cn_match.group(1).strip()
                        else:
                            result["issuer"] = issuer_raw
                    elif s.startswith("notBefore="):
                        dt = _parse_openssl_date(s.split("=", 1)[1])
                        if dt:
                            result["valid_from"] = dt.strftime("%Y-%m-%d %H:%M UTC")
                    elif s.startswith("notAfter="):
                        dt = _parse_openssl_date(s.split("=", 1)[1])
                        if dt:
                            result["valid_until"] = dt.strftime("%Y-%m-%d %H:%M UTC")
                            delta = dt - datetime.now(timezone.utc)
                            result["days_remaining"] = max(0, delta.days)
                    elif "DNS:" in s:
                        sans = re.findall(r"DNS:([^,\s]+)", s)
                        result["san_domains"].extend(sans)

                days = result["days_remaining"]
                if days is not None:
                    if days <= 0:
                        result["status"] = "expired"
                        result["status_text"] = "الشهادة منتهية الصلاحية"
                        result["active"] = False
                    elif days <= 14:
                        result["status"] = "expiring_soon"
                        result["status_text"] = f"تنتهي قريباً ({days} يوم متبقي)"
                    else:
                        result["status"] = "valid"
                        result["status_text"] = f"صالحة ومؤمّنة ({days} يوم متبقي)"
                else:
                    result["status"] = "valid"
                    result["status_text"] = "شهادة SSL مثبتة ونشطة"
                return result

    # 2. فحص احتياطي عبر TLS Socket (مفيد عند وجود Cloudflare أو عند العرض من بيئة غير Linux)
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((domain, 443), timeout=3) as sock:
            with ctx.wrap_socket(sock, server_hostname=domain) as ssock:
                cert = ssock.getpeercert()
                if cert:
                    result["exists"] = True
                    result["active"] = True
                    result["source"] = "remote_tls"
                    issuer_dict = dict(x[0] for x in cert.get("issuer", []))
                    org = issuer_dict.get("organizationName", "")
                    cn = issuer_dict.get("commonName", "")
                    result["issuer"] = f"{org} ({cn})".strip(" ()") or "TLS Certificate"
                    if cert.get("notBefore"):
                        dt_start = _parse_openssl_date(cert["notBefore"])
                        if dt_start:
                            result["valid_from"] = dt_start.strftime("%Y-%m-%d %H:%M UTC")
                    if cert.get("notAfter"):
                        dt_end = _parse_openssl_date(cert["notAfter"])
                        if dt_end:
                            result["valid_until"] = dt_end.strftime("%Y-%m-%d %H:%M UTC")
                            days = max(0, (dt_end - datetime.now(timezone.utc)).days)
                            result["days_remaining"] = days
                            result["status"] = "valid" if days > 14 else ("expiring_soon" if days > 0 else "expired")
                            result["status_text"] = f"صالحة عبر HTTPS ({days} يوم متبقي)" if days > 0 else "منتهية"
                    result["san_domains"] = [v for k, v in cert.get("subjectAltName", []) if k == "DNS"]
    except Exception:
        pass

    return result


# ===================== NGINX CONFIG GENERATOR =====================

def generate_nginx_config(
    domain: str = "",
    app_port: Optional[int] = None,
    include_www: bool = False,
    ssl_enabled: bool = False,
    force_https: bool = True,
    enable_hsts: bool = False,
    block_direct_ip: bool = False,
    client_max_body_size: str = "50M",
    proxy_read_timeout: int = 3600,
) -> str:
    """
    توليد ملف إعداد Nginx احترافي ومُحسّن خصيصاً لمحرك YouTube API و Chunked Streaming و FFmpeg Muxing.
    """
    port = app_port or get_app_port()
    clean_domain = (domain or "").strip().lower()
    timeout_val = max(60, min(int(proxy_read_timeout or 3600), 7200))

    server_names = "_"
    if clean_domain:
        names = [clean_domain]
        if include_www and not clean_domain.startswith("www."):
            names.append(f"www.{clean_domain}")
        server_names = " ".join(names)

    proxy_location_block = f"""
    client_max_body_size {client_max_body_size};

    # دعم تحدي Let's Encrypt للتجديد التلقائي دون انقطاع
    location ^~ /.well-known/acme-challenge/ {{
        root {CERTBOT_WEBROOT};
        default_type "text/plain";
        allow all;
    }}

    # مسارات البث المباشر ودمج FFmpeg (تعطيل التخزين المؤقت للبروكسي لتجنب تأخير البث واستهلاك الرام)
    location /api/stream {{
        proxy_pass http://127.0.0.1:{port};
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-Host $host;
        proxy_buffering off;
        proxy_request_buffering off;
        proxy_cache off;
        proxy_read_timeout {timeout_val}s;
        proxy_send_timeout {timeout_val}s;
        proxy_connect_timeout 60s;
        tcp_nodelay on;
    }}

    # باقي نقاط نهاية الـ API ولوحة التحكم والـ WebSockets
    location / {{
        proxy_pass http://127.0.0.1:{port};
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-Host $host;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection $ytdlp_connection_upgrade;
        proxy_read_timeout 300s;
        proxy_send_timeout 300s;
        proxy_connect_timeout 60s;
    }}
""".rstrip()

    header_comment = (
        "# ==========================================================================\n"
        "# Auto-generated by YouTube Direct Links & Cookie Hub API (Server Manager)\n"
        f"# Domain: {clean_domain or 'IP / Default Server'} | Upstream: 127.0.0.1:{port}\n"
        "# ==========================================================================\n\n"
        "map $http_upgrade $ytdlp_connection_upgrade {\n"
        "    default upgrade;\n"
        "    ''      close;\n"
        "}\n\n"
    )

    blocks: List[str] = []

    # خيار منع الوصول المباشر عبر الـ IP عند تفعيل الدومين
    if clean_domain and block_direct_ip:
        blocks.append(
            "server {\n"
            "    listen 80 default_server;\n"
            "    listen [::]:80 default_server;\n"
            "    server_name _;\n"
            "    return 444;\n"
            "}\n"
        )

    cert_fullchain = f"/etc/letsencrypt/live/{clean_domain}/fullchain.pem"
    cert_privkey = f"/etc/letsencrypt/live/{clean_domain}/privkey.pem"

    if clean_domain and ssl_enabled:
        if force_https:
            blocks.append(
                "server {\n"
                "    listen 80;\n"
                "    listen [::]:80;\n"
                f"    server_name {server_names};\n\n"
                "    location ^~ /.well-known/acme-challenge/ {\n"
                f"        root {CERTBOT_WEBROOT};\n"
                '        default_type "text/plain";\n'
                "        allow all;\n"
                "    }\n\n"
                "    location / {\n"
                "        return 301 https://$host$request_uri;\n"
                "    }\n"
                "}\n"
            )
        else:
            blocks.append(
                "server {\n"
                "    listen 80;\n"
                "    listen [::]:80;\n"
                f"    server_name {server_names};\n"
                f"{proxy_location_block}\n"
                "}\n"
            )

        hsts_line = (
            '    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;\n'
            if enable_hsts
            else ""
        )

        blocks.append(
            "server {\n"
            "    listen 443 ssl http2;\n"
            "    listen [::]:443 ssl http2;\n"
            f"    server_name {server_names};\n\n"
            f"    ssl_certificate {cert_fullchain};\n"
            f"    ssl_certificate_key {cert_privkey};\n"
            "    ssl_protocols TLSv1.2 TLSv1.3;\n"
            "    ssl_prefer_server_ciphers off;\n"
            "    ssl_session_timeout 1d;\n"
            "    ssl_session_cache shared:YTDLP_SSL:10m;\n"
            "    ssl_session_tickets off;\n\n"
            '    add_header X-Content-Type-Options "nosniff" always;\n'
            '    add_header X-Frame-Options "SAMEORIGIN" always;\n'
            '    add_header Referrer-Policy "strict-origin-when-cross-origin" always;\n'
            f"{hsts_line}"
            f"{proxy_location_block}\n"
            "}\n"
        )
    else:
        listen_suffix = "" if clean_domain else " default_server"
        blocks.append(
            "server {\n"
            f"    listen 80{listen_suffix};\n"
            f"    listen [::]:80{listen_suffix};\n"
            f"    server_name {server_names};\n"
            f"{proxy_location_block}\n"
            "}\n"
        )

    return header_comment + "\n".join(blocks)


def _apply_nginx_config_on_host(config_content: str, disable_default_site: bool = False) -> Tuple[bool, str, List[str]]:
    """تطبيق ملف إعداد Nginx بأمان مع نسخة احتياطية واسترجاع تلقائي في حال فشل nginx -t."""
    logs: List[str] = []
    if not is_linux_os():
        return False, "تطبيق إعدادات Nginx التلقائي متاح فقط على خوادم Linux/Ubuntu.", logs

    priv_ok, priv_msg = can_run_privileged()
    if not priv_ok:
        return False, f"تحتاج الخدمة لصلاحيات root أو sudo: {priv_msg}", logs

    if not shutil.which("nginx"):
        return False, "خادم Nginx غير مثبت على هذا السيرفر. اضغط على 'تثبيت أدوات السيرفر (Nginx & Certbot)' أولاً.", logs

    # ضمان وجود مجلد webroot لشهادات Certbot
    _run_sys_cmd(["mkdir", "-p", CERTBOT_WEBROOT], privileged=True, timeout=5)

    # حفظ نسخة احتياطية من الإعداد السابق قبل التعديل
    previous_config = _read_privileged_file(NGINX_SITES_AVAILABLE)

    ok_write, write_err = _write_privileged_file(NGINX_SITES_AVAILABLE, config_content)
    if not ok_write:
        return False, f"فشل كتابة ملف إعداد Nginx: {write_err}", logs
    logs.append(f"[OK] تم كتابة ملف الإعداد: {NGINX_SITES_AVAILABLE}")

    # تفعيل الرابط الرمزي في sites-enabled
    ok_ln, _, _, ln_err = _run_sys_cmd(
        ["ln", "-sf", NGINX_SITES_AVAILABLE, NGINX_SITES_ENABLED],
        privileged=True,
        timeout=5,
    )
    if not ok_ln:
        return False, f"فشل تفعيل الموقع في Nginx: {ln_err}", logs
    logs.append(f"[OK] تم ربط الموقع في: {NGINX_SITES_ENABLED}")

    if disable_default_site and os.path.exists(NGINX_DEFAULT_ENABLED):
        _run_sys_cmd(["rm", "-f", NGINX_DEFAULT_ENABLED], privileged=True, timeout=5)
        logs.append("[OK] تم تعطيل موقع Nginx الافتراضي لتجنب تعارض المنفذ 80")

    # اختبار صحة إعدادات Nginx قبل إعادة التحميل
    ok_test, _, out_t, err_t = _run_sys_cmd(["nginx", "-t"], privileged=True, timeout=10)
    test_output = "\n".join(filter(None, [out_t, err_t]))
    if not ok_test:
        logs.append(f"[ERROR] فشل اختبار nginx -t:\n{test_output}")
        # استرجاع النسخة الاحتياطية فورياً
        if previous_config is not None:
            _write_privileged_file(NGINX_SITES_AVAILABLE, previous_config)
            logs.append("[ROLLBACK] تم استعادة إعداد Nginx السابق تلقائياً لضمان عدم تعطل السيرفر.")
        return False, f"فشل اختبار إعدادات Nginx (تم التراجع تلقائياً): {test_output}", logs

    logs.append(f"[OK] نجح اختبار nginx -t:\n{test_output}")

    # إعادة تحميل أو تشغيل Nginx
    ok_reload, _, _, reload_err = _run_sys_cmd(["systemctl", "reload", "nginx"], privileged=True, timeout=15)
    if not ok_reload:
        ok_restart, _, _, restart_err = _run_sys_cmd(["systemctl", "restart", "nginx"], privileged=True, timeout=15)
        if not ok_restart:
            return False, f"فشل إعادة تشغيل Nginx: {restart_err or reload_err}", logs
        logs.append("[OK] تم تشغيل خدمة Nginx بنجاح.")
    else:
        logs.append("[OK] تم إعادة تحميل Nginx بدون انقطاع (Zero-Downtime Reload).")

    return True, "تم تطبيق وتفعيل إعدادات Nginx بنجاح.", logs


# ===================== SERVICE & TOOL STATUS CHECKS =====================

def _check_systemd_unit(unit_name: str) -> Dict[str, Any]:
    if not is_linux_os() or not shutil.which("systemctl"):
        return {"available": False, "active": False, "enabled": False, "state": "unavailable"}

    ok_act, _, out_act, _ = _run_sys_cmd(["systemctl", "is-active", unit_name], timeout=4)
    ok_ena, _, out_ena, _ = _run_sys_cmd(["systemctl", "is-enabled", unit_name], timeout=4)
    state = (out_act or "inactive").strip()
    return {
        "available": True,
        "active": ok_act and state == "active",
        "enabled": ok_ena and (out_ena or "").strip() == "enabled",
        "state": state,
    }


def _check_nginx_status() -> Dict[str, Any]:
    nginx_bin = shutil.which("nginx")
    if not nginx_bin:
        return {
            "installed": False,
            "running": False,
            "version": None,
            "config_exists": False,
            "config_valid": None,
            "site_path": NGINX_SITES_AVAILABLE,
        }

    _, _, out_v, err_v = _run_sys_cmd([nginx_bin, "-v"], timeout=4)
    ver_raw = err_v or out_v
    ver = ver_raw.replace("nginx version:", "").strip() if ver_raw else "installed"

    unit = _check_systemd_unit("nginx")
    config_exists = os.path.exists(NGINX_SITES_AVAILABLE)
    config_valid = None
    if is_linux_os() and can_run_privileged()[0]:
        ok_t, _, _, _ = _run_sys_cmd(["nginx", "-t"], privileged=True, timeout=6)
        config_valid = ok_t

    return {
        "installed": True,
        "running": unit["active"],
        "state": unit["state"],
        "version": ver,
        "config_exists": config_exists,
        "config_enabled": os.path.exists(NGINX_SITES_ENABLED),
        "config_valid": config_valid,
        "site_path": NGINX_SITES_AVAILABLE,
    }


def _check_certbot_status() -> Dict[str, Any]:
    certbot_bin = shutil.which("certbot")
    if not certbot_bin:
        return {
            "installed": False,
            "version": None,
            "auto_renew_active": False,
        }

    _, _, out_v, err_v = _run_sys_cmd([certbot_bin, "--version"], timeout=5)
    ver = (out_v or err_v or "installed").splitlines()[0].strip()

    timer = _check_systemd_unit("certbot.timer")
    cron_exists = os.path.exists("/etc/cron.d/certbot")
    return {
        "installed": True,
        "version": ver,
        "auto_renew_active": timer["active"] or timer["enabled"] or cron_exists,
        "timer_state": timer["state"],
    }


def _check_ufw_status() -> Dict[str, Any]:
    ufw_bin = shutil.which("ufw")
    if not ufw_bin or not is_linux_os():
        return {"installed": False, "active": False, "raw": "", "rules": []}

    priv_ok, _ = can_run_privileged()
    if not priv_ok:
        return {"installed": True, "active": False, "raw": "يلزم صلاحيات root لقراءة حالة UFW", "rules": []}

    ok, _, out, err = _run_sys_cmd(["ufw", "status"], privileged=True, timeout=6)
    text = out or err or ""
    active = "status: active" in text.lower()
    rules = [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.lower().startswith(("status:", "to ", "--"))
    ]
    return {
        "installed": True,
        "active": active,
        "raw": text,
        "rules": rules[:25],
    }


# ===================== MAIN OVERVIEW REPORT =====================

def get_server_overview(force_ip_refresh: bool = False) -> Dict[str, Any]:
    """تقرير شامل لحالة السيرفر، نظام التشغيل، الدومين، Nginx، شهادة SSL، UFW، وخدمة Systemd."""
    cfg = load_server_config()
    ips = get_public_ips(force_refresh=force_ip_refresh)
    os_name = get_os_pretty_name()
    linux = is_linux_os()
    in_docker = is_running_in_docker()
    priv_ok, priv_mode = can_run_privileged()
    app_port = get_app_port()

    nginx = _check_nginx_status()
    certbot = _check_certbot_status()
    ufw = _check_ufw_status()
    systemd_app = _check_systemd_unit(SYSTEMD_SERVICE_NAME)

    domain = (cfg.get("domain") or "").strip().lower()
    ssl_info = inspect_ssl_certificate(domain) if domain else inspect_ssl_certificate("")

    # مزامنة حالة ssl_enabled تلقائياً إذا اكتشفت شهادة محلية نشطة
    if domain and ssl_info.get("source") == "local_letsencrypt" and ssl_info.get("active") and not cfg.get("ssl_enabled"):
        cfg["ssl_enabled"] = True
        save_server_config(cfg)

    ssl_active = bool(cfg.get("ssl_enabled") and ssl_info.get("active"))
    if domain:
        public_url = f"https://{domain}" if ssl_active else f"http://{domain}"
    elif ips.get("ipv4"):
        public_url = f"http://{ips['ipv4']}" if nginx.get("running") else f"http://{ips['ipv4']}:{app_port}"
    else:
        public_url = f"http://127.0.0.1:{app_port}"

    sec_settings = get_security_settings()
    api_key = sec_settings.get("api_key", "")

    can_manage_ubuntu = bool(linux and not in_docker and priv_ok)

    return {
        "environment": {
            "os": os_name,
            "platform": platform.system(),
            "is_linux": linux,
            "is_docker": in_docker,
            "is_root": is_root_user(),
            "can_manage_server": can_manage_ubuntu,
            "privilege_mode": priv_mode,
            "hostname": socket.gethostname(),
            "app_port": app_port,
            "install_dir": os.path.dirname(os.path.abspath(__file__)),
            "data_dir": DATA_DIR,
            "systemd_service_name": SYSTEMD_SERVICE_NAME,
        },
        "network": {
            "public_ipv4": ips.get("ipv4"),
            "public_ipv6": ips.get("ipv6"),
            "public_url": public_url,
            "dashboard_url": f"{public_url}/dashboard",
            "docs_url": f"{public_url}/docs",
        },
        "config": cfg,
        "ssl": ssl_info,
        "nginx": nginx,
        "certbot": certbot,
        "ufw": ufw,
        "systemd": systemd_app,
        "integration": {
            "laravel_env": f"YTDLP_API_URL={public_url}\nYTDLP_API_KEY={api_key}",
            "api_url": public_url,
            "api_key": api_key,
        },
    }


# ===================== DOMAIN & SSL OPERATIONS =====================

def configure_server_domain(
    domain: str,
    email: Optional[str] = None,
    include_www: bool = False,
    force_https: bool = True,
    enable_hsts: bool = False,
    block_direct_ip: bool = False,
    auto_whitelist_domain: bool = True,
    apply_nginx: bool = True,
) -> Dict[str, Any]:
    """حفظ إعدادات الدومين وتوليد/تطبيق ملف Nginx Reverse Proxy تلقائياً."""
    ok_d, clean_domain, msg_d = sanitize_domain(domain)
    if not ok_d:
        return {"success": False, "message": msg_d, "logs": []}

    ok_e, clean_email, msg_e = sanitize_email(email)
    if not ok_e:
        return {"success": False, "message": msg_e, "logs": []}

    logs: List[str] = []
    cfg = load_server_config()

    # التحقق هل توجد شهادة Let's Encrypt صالحة بالفعل لهذا الدومين
    cert_check = inspect_ssl_certificate(clean_domain)
    has_local_ssl = cert_check.get("source") == "local_letsencrypt" and cert_check.get("active")

    cfg["domain"] = clean_domain
    if clean_email:
        cfg["email"] = clean_email
    cfg["include_www"] = bool(include_www)
    cfg["force_https"] = bool(force_https)
    cfg["enable_hsts"] = bool(enable_hsts)
    cfg["block_direct_ip"] = bool(block_direct_ip)
    cfg["ssl_enabled"] = bool(has_local_ssl)

    save_server_config(cfg)
    logs.append(f"[OK] تم حفظ إعدادات الدومين ({clean_domain}) في server_config.json.")

    if auto_whitelist_domain:
        try:
            add_allowed_domain(clean_domain)
            if include_www and not clean_domain.startswith("www."):
                add_allowed_domain(f"www.{clean_domain}")
            logs.append(f"[OK] تم إضافة الدومين ({clean_domain}) لقائمة الدومينات المصرح لها.")
        except Exception as e:
            logs.append(f"[WARN] تعذر إضافة الدومين لقائمة الأمان: {e}")

    nginx_conf = generate_nginx_config(
        domain=clean_domain,
        include_www=include_www,
        ssl_enabled=has_local_ssl,
        force_https=force_https,
        enable_hsts=enable_hsts,
        block_direct_ip=block_direct_ip,
    )

    nginx_applied = False
    message = f"تم حفظ الدومين ({clean_domain}) وتجهيز إعداد Nginx."

    if apply_nginx:
        if is_linux_os() and not is_running_in_docker() and can_run_privileged()[0]:
            ok_ng, ng_msg, ng_logs = _apply_nginx_config_on_host(
                nginx_conf,
                disable_default_site=True,
            )
            logs.extend(ng_logs)
            nginx_applied = ok_ng
            if not ok_ng:
                return {
                    "success": False,
                    "message": ng_msg,
                    "domain": clean_domain,
                    "nginx_applied": False,
                    "nginx_config": nginx_conf,
                    "logs": logs,
                }
            message = f"تم ربط الدومين ({clean_domain}) وتفعيل Nginx Reverse Proxy بنجاح!"
        else:
            logs.append(
                "[INFO] لم يتم تعديل Nginx محلياً لأن البيئة الحالية ليست سيرفر Ubuntu بصلاحيات root. "
                "يمكنك نسخ ملف إعداد Nginx الجاهز أدناه أو تشغيل النظام على سيرفر Ubuntu."
            )

    return {
        "success": True,
        "message": message,
        "domain": clean_domain,
        "ssl_enabled": has_local_ssl,
        "nginx_applied": nginx_applied,
        "nginx_config": nginx_conf,
        "logs": logs,
        "overview": get_server_overview(),
    }


def remove_server_domain() -> Dict[str, Any]:
    """إزالة الدومين المخصص والعودة إلى وضع الوصول عبر عنوان الـ IP."""
    logs: List[str] = []
    cfg = load_server_config()
    old_domain = cfg.get("domain", "")

    cfg["domain"] = ""
    cfg["ssl_enabled"] = False
    cfg["include_www"] = False
    cfg["block_direct_ip"] = False
    save_server_config(cfg)
    logs.append(f"[OK] تم مسح إعدادات الدومين ({old_domain or 'لا يوجد'}) والعودة لوضع الـ IP.")

    nginx_conf = generate_nginx_config(domain="", ssl_enabled=False)
    if is_linux_os() and not is_running_in_docker() and can_run_privileged()[0] and shutil.which("nginx"):
        ok_ng, ng_msg, ng_logs = _apply_nginx_config_on_host(nginx_conf, disable_default_site=True)
        logs.extend(ng_logs)
        if not ok_ng:
            return {"success": False, "message": ng_msg, "logs": logs}

    return {
        "success": True,
        "message": "تم إلغاء ربط الدومين وإعادة توجيه السيرفر للعمل عبر الـ IP بنجاح.",
        "logs": logs,
        "overview": get_server_overview(),
    }


def _ensure_certbot_deploy_hook(logs: List[str]) -> None:
    """ضمان وجود سكربت إعادة تحميل Nginx تلقائياً بعد كل تجديد تلقائي لشهادة SSL."""
    hook_dir = "/etc/letsencrypt/renewal-hooks/deploy"
    hook_path = f"{hook_dir}/reload-nginx.sh"
    hook_content = "#!/bin/bash\nsystemctl reload nginx >/dev/null 2>&1 || true\n"
    _run_sys_cmd(["mkdir", "-p", hook_dir], privileged=True, timeout=5)
    ok_w, _ = _write_privileged_file(hook_path, hook_content)
    if ok_w:
        _run_sys_cmd(["chmod", "+x", hook_path], privileged=True, timeout=5)
        logs.append("[OK] تم تفعيل خطاف التجديد التلقائي (Auto-Renewal Deploy Hook) لـ Nginx.")


def issue_ssl_certificate(
    domain: Optional[str] = None,
    email: Optional[str] = None,
    include_www: Optional[bool] = None,
    force_https: Optional[bool] = None,
    enable_hsts: Optional[bool] = None,
    block_direct_ip: Optional[bool] = None,
    staging: bool = False,
) -> Dict[str, Any]:
    """
    إصدار شهادة SSL مجانية وموثّقة من Let's Encrypt عبر Certbot وتفعيل HTTPS على Nginx تلقائياً:
    1. التحقق من الدومين والبيئة (Ubuntu + Nginx + Certbot).
    2. تجهيز إعداد HTTP على Nginx مع مسار /.well-known/acme-challenge/.
    3. تشغيل certbot certonly --webroot لإصدار الشهادة.
    4. تحديث إعداد Nginx لتفعيل منفذ 443 + HTTP/2 + TLS 1.2/1.3 + تحويل HTTPS.
    5. تفعيل التجديد التلقائي (certbot.timer + deploy hook).
    """
    logs: List[str] = []
    cfg = load_server_config()

    target_domain = domain if domain is not None else cfg.get("domain", "")
    ok_d, clean_domain, msg_d = sanitize_domain(target_domain)
    if not ok_d:
        return {"success": False, "message": msg_d, "logs": logs}

    target_email = email if email is not None else cfg.get("email", "")
    ok_e, clean_email, msg_e = sanitize_email(target_email)
    if not ok_e:
        return {"success": False, "message": msg_e, "logs": logs}

    use_www = cfg.get("include_www", False) if include_www is None else bool(include_www)
    use_force_https = cfg.get("force_https", True) if force_https is None else bool(force_https)
    use_hsts = cfg.get("enable_hsts", False) if enable_hsts is None else bool(enable_hsts)
    use_block_ip = cfg.get("block_direct_ip", False) if block_direct_ip is None else bool(block_direct_ip)

    if not is_linux_os() or is_running_in_docker():
        return {
            "success": False,
            "message": "إصدار شهادات SSL عبر Certbot يعمل مباشرة عند التثبيت على سيرفر Ubuntu/Linux باستخدام أمر التثبيت الموحد.",
            "logs": ["[INFO] البيئة الحالية ليست سيرفر Ubuntu مباشر (Host)."],
        }

    priv_ok, priv_msg = can_run_privileged()
    if not priv_ok:
        return {"success": False, "message": f"يلزم صلاحيات root أو sudo لإصدار شهادة SSL: {priv_msg}", "logs": logs}

    if not shutil.which("nginx"):
        return {
            "success": False,
            "message": "خادم Nginx غير مثبت. اضغط على 'تثبيت أدوات السيرفر (Nginx & Certbot)' أولاً.",
            "logs": logs,
        }

    if not shutil.which("certbot"):
        return {
            "success": False,
            "message": "أداة Certbot غير مثبتة. اضغط على 'تثبيت أدوات السيرفر (Nginx & Certbot)' أولاً.",
            "logs": logs,
        }

    # الخطوة 1: تجهيز HTTP أولاً لضمان عمل مسار acme-challenge حتى لو لم توجد شهادة سابقة
    logs.append(f"[STEP 1/4] تجهيز خادم Nginx لاستقبال التحقق من الدومين ({clean_domain})...")
    http_conf = generate_nginx_config(
        domain=clean_domain,
        include_www=use_www,
        ssl_enabled=False,
        force_https=False,
        enable_hsts=False,
        block_direct_ip=use_block_ip,
    )
    ok_http, http_msg, http_logs = _apply_nginx_config_on_host(http_conf, disable_default_site=True)
    logs.extend(http_logs)
    if not ok_http:
        return {"success": False, "message": f"فشل تجهيز Nginx قبل إصدار الشهادة: {http_msg}", "logs": logs}

    # الخطوة 2: تشغيل Certbot عبر Webroot
    logs.append(f"[STEP 2/4] جاري طلب شهادة SSL من Let's Encrypt للدومين {clean_domain}...")
    certbot_cmd = [
        "certbot", "certonly",
        "--webroot",
        "-w", CERTBOT_WEBROOT,
        "-d", clean_domain,
        "--agree-tos",
        "--non-interactive",
        "--keep-until-expiring",
    ]
    if use_www and not clean_domain.startswith("www."):
        certbot_cmd.extend(["-d", f"www.{clean_domain}"])

    if clean_email:
        certbot_cmd.extend(["--email", clean_email])
    else:
        certbot_cmd.append("--register-unsafely-without-email")

    if staging:
        certbot_cmd.append("--staging")
        logs.append("[INFO] تم تفعيل وضع الاختبار (--staging) - الشهادة للتجربة فقط.")

    ok_cb, cb_code, cb_out, cb_err = _run_sys_cmd(certbot_cmd, privileged=True, timeout=180)
    if cb_out:
        logs.append(cb_out)
    if cb_err:
        logs.append(cb_err)

    if not ok_cb:
        hint = (
            "تأكد أن سجل DNS (A Record) للدومين يشير إلى IP هذا السيرفر، "
            "وأن المنفذ 80 مفتوح، وإذا كنت تستخدم Cloudflare اجعله DNS Only مؤقتاً."
        )
        return {
            "success": False,
            "message": f"فشل إصدار شهادة SSL (كود {cb_code}). {hint}",
            "logs": logs,
        }

    # الخطوة 3: تحديث Nginx ليعمل على HTTPS مع HTTP/2 و TLS الحديث
    logs.append("[STEP 3/4] تفعيل HTTPS و HTTP/2 في إعدادات Nginx...")
    https_conf = generate_nginx_config(
        domain=clean_domain,
        include_www=use_www,
        ssl_enabled=True,
        force_https=use_force_https,
        enable_hsts=use_hsts,
        block_direct_ip=use_block_ip,
    )
    ok_https, https_msg, https_logs = _apply_nginx_config_on_host(https_conf, disable_default_site=True)
    logs.extend(https_logs)
    if not ok_https:
        return {"success": False, "message": f"صدرت الشهادة لكن فشل تفعيل HTTPS في Nginx: {https_msg}", "logs": logs}

    # الخطوة 4: تفعيل التجديد التلقائي وحفظ الإعدادات
    logs.append("[STEP 4/4] تأكيد تفعيل التجديد التلقائي وحفظ الإعدادات...")
    _ensure_certbot_deploy_hook(logs)
    _run_sys_cmd(["systemctl", "enable", "--now", "certbot.timer"], privileged=True, timeout=10)

    cfg.update({
        "domain": clean_domain,
        "email": clean_email,
        "include_www": use_www,
        "force_https": use_force_https,
        "enable_hsts": use_hsts,
        "block_direct_ip": use_block_ip,
        "ssl_enabled": True,
        "ssl_staging": bool(staging),
        "ssl_issued_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    })
    save_server_config(cfg)

    try:
        add_allowed_domain(clean_domain)
    except Exception:
        pass

    return {
        "success": True,
        "message": f"تم إصدار شهادة SSL وتفعيل HTTPS بنجاح على https://{clean_domain} 🎉",
        "domain": clean_domain,
        "https_url": f"https://{clean_domain}",
        "logs": logs,
        "overview": get_server_overview(),
    }


def renew_ssl_certificates(force: bool = False) -> Dict[str, Any]:
    """تجديد شهادات SSL عبر Certbot وإعادة تحميل Nginx."""
    logs: List[str] = []
    if not is_linux_os() or is_running_in_docker():
        return {"success": False, "message": "تجديد الشهادات يعمل فقط على سيرفر Ubuntu/Linux.", "logs": logs}

    if not shutil.which("certbot"):
        return {"success": False, "message": "أداة Certbot غير مثبتة على السيرفر.", "logs": logs}

    cmd = ["certbot", "renew", "--non-interactive"]
    if force:
        cmd.append("--force-renewal")

    ok, code, out, err = _run_sys_cmd(cmd, privileged=True, timeout=180)
    if out:
        logs.append(out)
    if err:
        logs.append(err)

    if ok:
        _run_sys_cmd(["systemctl", "reload", "nginx"], privileged=True, timeout=15)
        logs.append("[OK] تم إعادة تحميل Nginx بعد التجديد.")
        return {
            "success": True,
            "message": "تم فحص/تجديد شهادة SSL بنجاح.",
            "logs": logs,
            "overview": get_server_overview(),
        }

    return {
        "success": False,
        "message": f"فشل تجديد شهادة SSL (كود {code}). راجع سجل المخرجات.",
        "logs": logs,
    }


# ===================== NGINX, UFW, SYSTEMD & PREREQUISITES =====================

def run_nginx_action(action: str) -> Dict[str, Any]:
    """تنفيذ أوامر إدارة Nginx (test / reload / restart / logs)."""
    action = (action or "").strip().lower()
    if action not in ("test", "reload", "restart", "logs"):
        return {"success": False, "message": "إجراء Nginx غير معروف.", "logs": []}

    if not is_linux_os() or is_running_in_docker():
        return {"success": False, "message": "التحكم في Nginx متاح فقط على سيرفر Ubuntu/Linux.", "logs": []}

    if not shutil.which("nginx"):
        return {"success": False, "message": "Nginx غير مثبت على السيرفر.", "logs": []}

    if action == "test":
        ok, _, out, err = _run_sys_cmd(["nginx", "-t"], privileged=True, timeout=10)
        text = "\n".join(filter(None, [out, err]))
        return {
            "success": ok,
            "message": "إعدادات Nginx سليمة 100% ✓" if ok else "يوجد خطأ في إعدادات Nginx!",
            "logs": [text or "no output"],
        }
    elif action == "reload":
        ok, _, out, err = _run_sys_cmd(["systemctl", "reload", "nginx"], privileged=True, timeout=15)
        return {
            "success": ok,
            "message": "تم إعادة تحميل Nginx بنجاح." if ok else f"فشل إعادة تحميل Nginx: {err}",
            "logs": [out or err or "systemctl reload nginx -> OK"],
        }
    elif action == "restart":
        ok, _, out, err = _run_sys_cmd(["systemctl", "restart", "nginx"], privileged=True, timeout=15)
        return {
            "success": ok,
            "message": "تم إعادة تشغيل Nginx بنجاح." if ok else f"فشل إعادة تشغيل Nginx: {err}",
            "logs": [out or err or "systemctl restart nginx -> OK"],
        }
    else:  # logs
        ok, _, out, err = _run_sys_cmd(["tail", "-n", "60", "/var/log/nginx/error.log"], privileged=True, timeout=8)
        return {
            "success": ok,
            "message": "تم جلب آخر 60 سطر من سجل أخطاء Nginx." if ok else f"تعذر قراءة السجل: {err}",
            "logs": [out or "سجل أخطاء Nginx فارغ حالياً."],
        }


def run_firewall_action(action: str) -> Dict[str, Any]:
    """إدارة الجدار الناري UFW بأمان تام (مع حماية منفذ SSH دائماً)."""
    action = (action or "").strip().lower()
    if action not in ("status", "setup_recommended", "close_direct_port", "open_direct_port"):
        return {"success": False, "message": "إجراء الجدار الناري غير معروف.", "logs": []}

    if not is_linux_os() or is_running_in_docker():
        return {"success": False, "message": "إدارة UFW متاحة فقط على سيرفر Ubuntu/Linux.", "logs": []}

    if not shutil.which("ufw"):
        return {"success": False, "message": "أداة UFW غير مثبتة على السيرفر.", "logs": []}

    logs: List[str] = []
    app_port = str(get_app_port())

    if action == "status":
        ufw = _check_ufw_status()
        return {"success": True, "message": "تم تحديث حالة الجدار الناري.", "logs": [ufw.get("raw", "")], "ufw": ufw}

    if action == "setup_recommended":
        # السماح بـ SSH أولاً دائماً لمنع فقدان الاتصال بالسيرفر
        for rule in (["ufw", "allow", "OpenSSH"], ["ufw", "allow", "22/tcp"], ["ufw", "allow", "80/tcp"], ["ufw", "allow", "443/tcp"]):
            ok, _, out, err = _run_sys_cmd(rule, privileged=True, timeout=10)
            logs.append(f"$ {' '.join(rule)} -> {out or err or ('OK' if ok else 'FAIL')}")
        ok_en, _, out_en, err_en = _run_sys_cmd(["ufw", "--force", "enable"], privileged=True, timeout=12)
        logs.append(f"$ ufw --force enable -> {out_en or err_en}")
        return {
            "success": ok_en,
            "message": "تم تأمين الجدار الناري وفتح المنافذ الأساسية (22, 80, 443) بنجاح." if ok_en else "فشل تفعيل UFW.",
            "logs": logs,
            "overview": get_server_overview(),
        }

    if action == "close_direct_port":
        ok, _, out, err = _run_sys_cmd(["ufw", "delete", "allow", f"{app_port}/tcp"], privileged=True, timeout=10)
        logs.append(f"$ ufw delete allow {app_port}/tcp -> {out or err}")
        ok2, _, out2, err2 = _run_sys_cmd(["ufw", "deny", f"{app_port}/tcp"], privileged=True, timeout=10)
        logs.append(f"$ ufw deny {app_port}/tcp -> {out2 or err2}")
        return {
            "success": ok2,
            "message": f"تم إغلاق الوصول الخارجي المباشر للمنفذ {app_port} (يمر الاتصال الآن عبر Nginx HTTPS فقط).",
            "logs": logs,
            "overview": get_server_overview(),
        }

    # open_direct_port
    ok, _, out, err = _run_sys_cmd(["ufw", "allow", f"{app_port}/tcp"], privileged=True, timeout=10)
    logs.append(f"$ ufw allow {app_port}/tcp -> {out or err}")
    return {
        "success": ok,
        "message": f"تم فتح المنفذ {app_port}/tcp في الجدار الناري." if ok else f"فشل فتح المنفذ: {err}",
        "logs": logs,
        "overview": get_server_overview(),
    }


def run_systemd_action(action: str) -> Dict[str, Any]:
    """فحص سجلات أو حالة خدمة systemd الخاصة بالتطبيق."""
    action = (action or "").strip().lower()
    if action not in ("status", "logs"):
        return {"success": False, "message": "إجراء خدمة النظام غير معروف.", "logs": []}

    if not is_linux_os() or is_running_in_docker():
        return {"success": False, "message": "أوامر Systemd متاحة فقط على سيرفر Ubuntu/Linux.", "logs": []}

    if action == "status":
        ok, _, out, err = _run_sys_cmd(
            ["systemctl", "status", SYSTEMD_SERVICE_NAME, "--no-pager", "-n", "20"],
            privileged=True,
            timeout=10,
        )
        return {
            "success": ok,
            "message": f"حالة خدمة {SYSTEMD_SERVICE_NAME}",
            "logs": [out or err or "الخدمة غير مسجلة في systemd."],
        }

    ok, _, out, err = _run_sys_cmd(
        ["journalctl", "-u", SYSTEMD_SERVICE_NAME, "-n", "80", "--no-pager"],
        privileged=True,
        timeout=10,
    )
    return {
        "success": ok,
        "message": f"آخر 80 سطر من سجلات خدمة {SYSTEMD_SERVICE_NAME}",
        "logs": [out or err or "لا توجد سجلات."],
    }


def install_server_prerequisites() -> Dict[str, Any]:
    """تثبيت Nginx و Certbot و UFW تلقائياً على سيرفر Ubuntu/Debian إذا كانت مفقودة."""
    logs: List[str] = []
    if not is_linux_os() or is_running_in_docker():
        return {
            "success": False,
            "message": "تثبيت أدوات السيرفر التلقائي يعمل فقط على سيرفر Ubuntu/Debian.",
            "logs": logs,
        }

    priv_ok, priv_msg = can_run_privileged()
    if not priv_ok:
        return {"success": False, "message": f"يلزم صلاحيات root أو sudo: {priv_msg}", "logs": logs}

    if not shutil.which("apt-get"):
        return {"success": False, "message": "مدير الحزم apt-get غير متوفر (التثبيت التلقائي يدعم Ubuntu/Debian).", "logs": logs}

    logs.append("[STEP 1/3] تحديث قائمة الحزم (apt-get update)...")
    ok_u, _, out_u, err_u = _run_sys_cmd(["apt-get", "update", "-y"], privileged=True, timeout=120)
    if not ok_u:
        logs.append(err_u or out_u)
        return {"success": False, "message": "فشل تحديث apt-get.", "logs": logs}

    logs.append("[STEP 2/3] تثبيت nginx و certbot و python3-certbot-nginx و ufw...")
    ok_i, _, out_i, err_i = _run_sys_cmd(
        ["apt-get", "install", "-y", "nginx", "certbot", "python3-certbot-nginx", "ufw"],
        privileged=True,
        timeout=240,
    )
    if out_i:
        logs.append(out_i[-2000:])
    if err_i:
        logs.append(err_i[-1000:])
    if not ok_i:
        return {"success": False, "message": "فشل تثبيت الحزم المطلوبة.", "logs": logs}

    logs.append("[STEP 3/3] تفعيل خدمة Nginx وتجهيز مجلد Certbot...")
    _run_sys_cmd(["mkdir", "-p", CERTBOT_WEBROOT], privileged=True, timeout=5)
    _run_sys_cmd(["systemctl", "enable", "--now", "nginx"], privileged=True, timeout=15)

    return {
        "success": True,
        "message": "تم تثبيت وتفعيل Nginx و Certbot و UFW بنجاح! يمكنك الآن ربط الدومين وإصدار شهادة SSL.",
        "logs": logs,
        "overview": get_server_overview(),
    }
