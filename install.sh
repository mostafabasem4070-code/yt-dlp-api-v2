#!/usr/bin/env bash
# ==============================================================================
# YouTube Direct Links & Cookie Hub API — Ubuntu One-Line Production Installer
# Supports: Ubuntu 20.04 / 22.04 / 24.04 LTS & Debian 12
#
# Quick Install (One-Liner):
#   curl -fsSL https://raw.githubusercontent.com/mostafabasem4070-code/yt-dlp-api-v2/main/install.sh | sudo bash
#
# With Optional Flags (Domain + SSL + Custom Password):
#   curl -fsSL https://raw.githubusercontent.com/mostafabasem4070-code/yt-dlp-api-v2/main/install.sh | sudo bash -s -- \
#     --domain api.example.com --email admin@example.com --password StrongPassword123
# ==============================================================================

set -Eeuo pipefail

# Default Configuration (can be overridden via ENV or CLI flags)
REPO_URL="${REPO_URL:-https://github.com/mostafabasem4070-code/yt-dlp-api-v2.git}"
BRANCH="${BRANCH:-main}"
INSTALL_DIR="${INSTALL_DIR:-/opt/yt-dlp-api}"
SERVICE_NAME="${SERVICE_NAME:-yt-dlp-api}"
APP_PORT="${APP_PORT:-8000}"
DOMAIN="${DOMAIN:-}"
SSL_EMAIL="${SSL_EMAIL:-}"
ADMIN_PASSWORD="${ADMIN_PASSWORD:-}"
SKIP_FIREWALL="${SKIP_FIREWALL:-false}"
UNINSTALL_MODE="false"

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m'

log_info()    { echo -e "${BLUE}[INFO]${NC} $*"; }
log_step()    { echo -e "\n${CYAN}${BOLD}==> $*${NC}"; }
log_success() { echo -e "${GREEN}[OK]${NC} $*"; }
log_warn()    { echo -e "${YELLOW}[WARN]${NC} $*"; }
log_error()   { echo -e "${RED}[ERROR]${NC} $*" >&2; }

usage() {
    cat <<EOF
YouTube Direct Links & Cookie Hub API - Ubuntu Installer

Usage:
  sudo bash install.sh [OPTIONS]

Options:
  --repo <url>         GitHub repository URL (default: $REPO_URL)
  --branch <name>      Git branch to deploy (default: $BRANCH)
  --dir <path>         Installation directory (default: $INSTALL_DIR)
  --port <port>        Internal FastAPI/Uvicorn port (default: $APP_PORT)
  --domain <domain>    Optional custom domain to configure Nginx + SSL immediately
  --email <email>      Optional email for Let's Encrypt SSL notifications
  --password <pass>    Optional admin dashboard password
  --skip-firewall      Do not modify UFW firewall rules
  --uninstall          Stop and remove the systemd service and Nginx config
  -h, --help           Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --repo)          REPO_URL="$2"; shift 2 ;;
        --branch)        BRANCH="$2"; shift 2 ;;
        --dir)           INSTALL_DIR="$2"; shift 2 ;;
        --port)          APP_PORT="$2"; shift 2 ;;
        --domain)        DOMAIN="$2"; shift 2 ;;
        --email)         SSL_EMAIL="$2"; shift 2 ;;
        --password)      ADMIN_PASSWORD="$2"; shift 2 ;;
        --skip-firewall) SKIP_FIREWALL="true"; shift ;;
        --uninstall)     UNINSTALL_MODE="true"; shift ;;
        -h|--help)       usage; exit 0 ;;
        *)               log_error "Unknown option: $1"; usage; exit 1 ;;
    esac
done

# 1. Verify Root Privileges
if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
    log_error "يرجى تشغيل السكربت بصلاحيات root باستخدام sudo:"
    echo "  curl -fsSL <URL>/install.sh | sudo bash"
    exit 1
fi

# Handle Uninstall Mode
if [[ "$UNINSTALL_MODE" == "true" ]]; then
    log_step "إزالة تثبيت ${SERVICE_NAME}..."
    systemctl stop "$SERVICE_NAME" 2>/dev/null || true
    systemctl disable "$SERVICE_NAME" 2>/dev/null || true
    rm -f "/etc/systemd/system/${SERVICE_NAME}.service"
    systemctl daemon-reload || true
    rm -f "/etc/nginx/sites-enabled/${SERVICE_NAME}" "/etc/nginx/sites-available/${SERVICE_NAME}"
    systemctl reload nginx 2>/dev/null || true
    log_success "تم إيقاف وإزالة الخدمة وإعداد Nginx. مجلد المشروع محفوظ في ${INSTALL_DIR} (احذفه يدوياً إذا أردت)."
    exit 0
fi

export DEBIAN_FRONTEND=noninteractive

echo -e "${CYAN}${BOLD}"
echo "=========================================================================="
echo "   YouTube Direct Links & Cookie Hub API — Ubuntu Auto Installer"
echo "=========================================================================="
echo -e "${NC}"

# 2. Verify Ubuntu / Debian Environment
if [[ -f /etc/os-release ]]; then
    # shellcheck disable=SC1091
    source /etc/os-release
    log_info "نظام التشغيل المكتشف: ${PRETTY_NAME:-Linux}"
else
    log_warn "لم يتم العثور على /etc/os-release، جاري المتابعة..."
fi

if ! command -v apt-get >/dev/null 2>&1; then
    log_error "هذا المثبّت مخصص لأنظمة Ubuntu / Debian التي تستخدم apt-get."
    exit 1
fi

# 3. Install System Packages (Python, FFmpeg, Xvfb, Nginx, Certbot, UFW)
log_step "[1/9] تحديث النظام وتثبيت الحزم الأساسية (Python, FFmpeg, Nginx, Certbot, UFW)..."
apt-get update -y
apt-get install -y --no-install-recommends \
    git \
    curl \
    wget \
    unzip \
    ca-certificates \
    gnupg \
    lsb-release \
    build-essential \
    python3 \
    python3-venv \
    python3-pip \
    python3-dev \
    ffmpeg \
    xvfb \
    nginx \
    certbot \
    python3-certbot-nginx \
    ufw \
    openssl \
    libatomic1 \
    fonts-liberation \
    fonts-dejavu-core \
    fonts-freefont-ttf \
    libnss3 \
    libatk1.0-0 \
    libatk-bridge2.0-0 \
    libcups2 \
    libdrm2 \
    libxkbcommon0 \
    libxcomposite1 \
    libxdamage1 \
    libxfixes3 \
    libxrandr2 \
    libgbm1 \
    libpango-1.0-0 \
    libcairo2 \
    libdbus-1-3 \
    libatspi2.0-0 \
    libxshmfence1

# libasound2 renamed to libasound2t64 on Ubuntu 24.04+
apt-get install -y --no-install-recommends libasound2t64 2>/dev/null || \
    apt-get install -y --no-install-recommends libasound2 2>/dev/null || true

log_success "تم تثبيت حزم النظام بنجاح."

# 4. Install Node.js 20 LTS
log_step "[2/9] فحص وتثبيت Node.js 20 LTS..."
NEED_NODE="true"
if command -v node >/dev/null 2>&1; then
    NODE_MAJOR="$(node -v | sed 's/v//' | cut -d'.' -f1 || echo 0)"
    if [[ "$NODE_MAJOR" -ge 20 ]]; then
        NEED_NODE="false"
        log_success "Node.js مثبت بالفعل ($(node -v))."
    fi
fi

if [[ "$NEED_NODE" == "true" ]]; then
    curl -fsSL https://deb.nodesource.com/setup_20.x | bash -
    apt-get install -y --no-install-recommends nodejs
    log_success "تم تثبيت Node.js ($(node -v))."
fi

# 5. Install Deno JS Runtime (Primary yt-dlp challenge solver)
log_step "[3/9] فحص وتثبيت محرك Deno..."
if command -v deno >/dev/null 2>&1; then
    log_success "Deno مثبت بالفعل ($(deno --version | head -n1))."
else
    DENO_INSTALL="/usr/local" curl -fsSL https://deno.land/install.sh | sh -s -- -y >/dev/null 2>&1 || true
    if [[ -f /root/.deno/bin/deno ]] && [[ ! -f /usr/local/bin/deno ]]; then
        cp /root/.deno/bin/deno /usr/local/bin/deno
    fi
    if [[ -f /usr/local/bin/deno ]]; then
        chmod 755 /usr/local/bin/deno
        log_success "تم تثبيت Deno في /usr/local/bin/deno ($(/usr/local/bin/deno --version | head -n1))."
    else
        log_warn "تعذر تثبيت Deno تلقائياً — سيعمل النظام تلقائياً عبر Node.js 20 LTS."
    fi
fi

# 5b. Install bgutil-pot PO Token Server Binary (Bypasses YouTube SABR & Bot checks)
if ! command -v bgutil-pot >/dev/null 2>&1; then
    ARCH_NAME="$(uname -m)"
    if [[ "$ARCH_NAME" == "aarch64" || "$ARCH_NAME" == "arm64" ]]; then
        POT_ASSET="bgutil-pot-linux-aarch64"
    else
        POT_ASSET="bgutil-pot-linux-x86_64"
    fi
    if curl -fsSL "https://github.com/jim60105/bgutil-ytdlp-pot-provider-rs/releases/latest/download/${POT_ASSET}" -o /usr/local/bin/bgutil-pot 2>/dev/null; then
        chmod 755 /usr/local/bin/bgutil-pot
        log_success "تم تثبيت محرك bgutil-pot لتوليد PO Token تلقائياً في /usr/local/bin/bgutil-pot."
    else
        log_warn "تعذر تنزيل bgutil-pot أثناء التثبيت — سيقوم السيرفر بتنزيله تلقائياً عند الإقلاع."
    fi
fi

# 6. Clone or Update Application Source Code
log_step "[4/9] تنزيل وتجهيز ملفات المشروع في ${INSTALL_DIR}..."
mkdir -p "$INSTALL_DIR"

SCRIPT_DIR=""
if [[ -n "${BASH_SOURCE[0]:-}" && -f "${BASH_SOURCE[0]}" ]]; then
    SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
fi

if [[ -n "$SCRIPT_DIR" && -f "${SCRIPT_DIR}/main.py" && "$SCRIPT_DIR" != "$INSTALL_DIR" ]]; then
    log_info "تم اكتشاف ملفات المشروع محلياً في ${SCRIPT_DIR} — جاري النسخ إلى ${INSTALL_DIR}..."
    cp -a "${SCRIPT_DIR}/." "$INSTALL_DIR/"
elif [[ -d "${INSTALL_DIR}/.git" ]]; then
    log_info "المشروع موجود مسبقاً — جاري سحب آخر التحديثات من الفرع ${BRANCH}..."
    git -C "$INSTALL_DIR" fetch --all --prune
    git -C "$INSTALL_DIR" checkout "$BRANCH"
    git -C "$INSTALL_DIR" pull --ff-only origin "$BRANCH" || true
elif [[ -f "${INSTALL_DIR}/main.py" ]]; then
    log_info "ملفات المشروع موجودة بالفعل في ${INSTALL_DIR}."
else
    if [[ "$REPO_URL" == *"YOUR_USERNAME"* ]]; then
        log_error "يرجى استبدال YOUR_USERNAME باسم حسابك على GitHub في رابط التثبيت أو تمرير --repo https://github.com/<user>/<repo>.git"
        exit 1
    fi
    git clone --branch "$BRANCH" --depth 1 "$REPO_URL" "$INSTALL_DIR"
fi

DATA_DIR="${INSTALL_DIR}/data"
CACHE_DIR="${INSTALL_DIR}/.cache"
PW_BROWSERS_DIR="${INSTALL_DIR}/.ms-playwright"
mkdir -p "$DATA_DIR" "$CACHE_DIR" "$PW_BROWSERS_DIR"

# 7. Setup Python Virtual Environment & Dependencies + Playwright Chromium
log_step "[5/9] إنشاء البيئة الافتراضية وتثبيت مكتبات Python و Chromium..."
python3 -m venv "${INSTALL_DIR}/.venv"
"${INSTALL_DIR}/.venv/bin/pip" install --upgrade pip wheel setuptools
"${INSTALL_DIR}/.venv/bin/pip" install --no-cache-dir --upgrade -r "${INSTALL_DIR}/requirements.txt"

PLAYWRIGHT_BROWSERS_PATH="$PW_BROWSERS_DIR" "${INSTALL_DIR}/.venv/bin/playwright" install chromium
PLAYWRIGHT_BROWSERS_PATH="$PW_BROWSERS_DIR" "${INSTALL_DIR}/.venv/bin/playwright" install-deps chromium >/dev/null 2>&1 || true
log_success "تم تثبيت كافة مكتبات Python ومتصفح Playwright Chromium بنجاح."

# 8. Create / Update .env Configuration
log_step "[6/9] تجهيز ملف البيئة (.env)..."
ENV_FILE="${INSTALL_DIR}/.env"
if [[ ! -f "$ENV_FILE" ]]; then
    cat > "$ENV_FILE" <<EOF
PORT=${APP_PORT}
DATA_DIR=${DATA_DIR}
XDG_CACHE_HOME=${CACHE_DIR}
PLAYWRIGHT_BROWSERS_PATH=${PW_BROWSERS_DIR}
SYSTEMD_SERVICE_NAME=${SERVICE_NAME}
EOF
    if [[ -n "$ADMIN_PASSWORD" ]]; then
        echo "ADMIN_PASSWORD=${ADMIN_PASSWORD}" >> "$ENV_FILE"
    fi
    chmod 600 "$ENV_FILE"
    log_success "تم إنشاء ملف ${ENV_FILE}."
else
    if [[ -n "$ADMIN_PASSWORD" ]]; then
        sed -i '/^ADMIN_PASSWORD=/d' "$ENV_FILE"
        echo "ADMIN_PASSWORD=${ADMIN_PASSWORD}" >> "$ENV_FILE"
    fi
    log_info "تم الإبقاء على ملف ${ENV_FILE} الحالي مع تحديث الإعدادات المطلوبة."
fi

# 9. Configure Systemd Service
log_step "[7/9] إعداد وتشغيل خدمة Systemd (${SERVICE_NAME}.service)..."
cat > "/etc/systemd/system/${SERVICE_NAME}.service" <<EOF
[Unit]
Description=YouTube Direct Links Extractor & Cookie Hub API
After=network-online.target nginx.service
Wants=network-online.target

[Service]
Type=simple
User=root
WorkingDirectory=${INSTALL_DIR}
EnvironmentFile=${ENV_FILE}
Environment="PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:${INSTALL_DIR}/.venv/bin"
ExecStart=${INSTALL_DIR}/.venv/bin/uvicorn main:app --host 0.0.0.0 --port ${APP_PORT} --proxy-headers --forwarded-allow-ips=*
Restart=always
RestartSec=3
LimitNOFILE=65536
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable "${SERVICE_NAME}"
systemctl restart "${SERVICE_NAME}"
log_success "تم تشغيل وتفعيل خدمة ${SERVICE_NAME}.service لتعمل تلقائياً مع إقلاع السيرفر."

# 10. Configure Nginx Reverse Proxy + Certbot Auto-Renew Hook
log_step "[8/9] إعداد Nginx Reverse Proxy ودعم شهادات SSL (Certbot)..."
mkdir -p /var/www/certbot /etc/letsencrypt/renewal-hooks/deploy

cat > /etc/letsencrypt/renewal-hooks/deploy/reload-nginx.sh <<'EOF'
#!/bin/bash
systemctl reload nginx >/dev/null 2>&1 || true
EOF
chmod +x /etc/letsencrypt/renewal-hooks/deploy/reload-nginx.sh

NGINX_SITE="/etc/nginx/sites-available/${SERVICE_NAME}"
if [[ ! -f "$NGINX_SITE" ]]; then
    cat > "$NGINX_SITE" <<EOF
map \$http_upgrade \$ytdlp_connection_upgrade {
    default upgrade;
    ''      close;
}

server {
    listen 80 default_server;
    listen [::]:80 default_server;
    server_name _;

    client_max_body_size 50M;

    location ^~ /.well-known/acme-challenge/ {
        root /var/www/certbot;
        default_type "text/plain";
        allow all;
    }

    location /api/stream {
        proxy_pass http://127.0.0.1:${APP_PORT};
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_set_header X-Forwarded-Host \$host;
        proxy_buffering off;
        proxy_request_buffering off;
        proxy_cache off;
        proxy_read_timeout 3600s;
        proxy_send_timeout 3600s;
        tcp_nodelay on;
    }

    location / {
        proxy_pass http://127.0.0.1:${APP_PORT};
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_set_header X-Forwarded-Host \$host;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection \$ytdlp_connection_upgrade;
        proxy_read_timeout 300s;
        proxy_send_timeout 300s;
    }
}
EOF
fi

ln -sf "$NGINX_SITE" "/etc/nginx/sites-enabled/${SERVICE_NAME}"
rm -f /etc/nginx/sites-enabled/default

nginx -t
systemctl enable nginx
systemctl reload nginx || systemctl restart nginx
systemctl enable --now certbot.timer >/dev/null 2>&1 || true
log_success "تم تفعيل Nginx Reverse Proxy بنجاح."

# Optional: Configure Custom Domain & Issue SSL if --domain was passed
SSL_ACTIVE="false"
if [[ -n "$DOMAIN" ]]; then
    log_info "تم تمرير الدومين (${DOMAIN}) — جاري ربط الدومين وإصدار شهادة SSL..."
    "${INSTALL_DIR}/.venv/bin/python" - <<PYEOF || true
import os
os.environ["DATA_DIR"] = "${DATA_DIR}"
os.environ["PORT"] = "${APP_PORT}"
import sys
sys.path.insert(0, "${INSTALL_DIR}")
from server_manager import configure_server_domain, issue_ssl_certificate
r1 = configure_server_domain(domain="${DOMAIN}", email="${SSL_EMAIL}")
print(r1.get("message", ""))
r2 = issue_ssl_certificate(domain="${DOMAIN}", email="${SSL_EMAIL}")
print(r2.get("message", ""))
PYEOF
    if [[ -f "/etc/letsencrypt/live/${DOMAIN}/fullchain.pem" ]]; then
        SSL_ACTIVE="true"
    fi
fi

# 11. Configure UFW Firewall Safely (Always allow SSH first!)
log_step "[9/9] تأمين الجدار الناري UFW وفحص جاهزية الخادم..."
if [[ "$SKIP_FIREWALL" != "true" ]] && command -v ufw >/dev/null 2>&1; then
    ufw allow OpenSSH >/dev/null 2>&1 || ufw allow 22/tcp >/dev/null 2>&1 || true
    ufw allow 80/tcp >/dev/null 2>&1 || true
    ufw allow 443/tcp >/dev/null 2>&1 || true
    ufw --force enable >/dev/null 2>&1 || true
    log_success "تم تفعيل UFW والسماح بالمنافذ (22 SSH, 80 HTTP, 443 HTTPS)."
fi

# Wait briefly and verify FastAPI is responding
sleep 2
SERVER_IP="$(curl -fsS --max-time 4 https://api.ipify.org 2>/dev/null || hostname -I | awk '{print $1}')"
HEALTH_OK="false"
for _ in 1 2 3 4 5; do
    if curl -fsS "http://127.0.0.1:${APP_PORT}/api/auth/status" >/dev/null 2>&1; then
        HEALTH_OK="true"
        break
    fi
    sleep 1
done

if [[ -n "$DOMAIN" && "$SSL_ACTIVE" == "true" ]]; then
    FINAL_URL="https://${DOMAIN}"
elif [[ -n "$DOMAIN" ]]; then
    FINAL_URL="http://${DOMAIN}"
else
    FINAL_URL="http://${SERVER_IP}"
fi

echo ""
echo -e "${GREEN}${BOLD}==========================================================================${NC}"
echo -e "${GREEN}${BOLD}   تم تثبيت وتشغيل YouTube Direct Links & Cookie Hub API بنجاح! 🎉${NC}"
echo -e "${GREEN}${BOLD}==========================================================================${NC}"
echo -e "  ${BOLD}حالة السيرفر:${NC}      $( [[ "$HEALTH_OK" == "true" ]] && echo -e "${GREEN}يعمل بنشاط (Online) ✓${NC}" || echo -e "${YELLOW}جاري الإقلاع (راجع journalctl)${NC}" )"
echo -e "  ${BOLD}عنوان IP السيرفر:${NC}  ${CYAN}${SERVER_IP}${NC}"
echo -e "  ${BOLD}لوحة التحكم:${NC}       ${CYAN}${FINAL_URL}/dashboard${NC}"
echo -e "  ${BOLD}توثيق Swagger:${NC}     ${CYAN}${FINAL_URL}/docs${NC}"
if [[ -n "$ADMIN_PASSWORD" ]]; then
    echo -e "  ${BOLD}كلمة مرور الإدارة:${NC} ${YELLOW}${ADMIN_PASSWORD}${NC}"
else
    echo -e "  ${BOLD}كلمة مرور الإدارة:${NC} ${YELLOW}97351294m${NC} (يُنصح بتغييرها من تبويب الأمان)"
fi
echo ""
echo -e "  ${BOLD}لربط الدومين وإصدار شهادة SSL المجانية:${NC}"
echo -e "    1. وجّه سجل DNS (A Record) لدومينك إلى: ${CYAN}${SERVER_IP}${NC}"
echo -e "    2. افتح لوحة التحكم -> تبويب ${GREEN}«السيرفر والدومين و SSL»${NC}"
echo -e "    3. اكتب الدومين واضغط ${GREEN}«ربط الدومين + إصدار SSL تلقائياً»${NC}"
echo ""
echo -e "  ${BOLD}أوامر مفيدة على السيرفر:${NC}"
echo -e "    systemctl status ${SERVICE_NAME}"
echo -e "    journalctl -u ${SERVICE_NAME} -f"
echo -e "    systemctl restart ${SERVICE_NAME}"
echo -e "${GREEN}${BOLD}==========================================================================${NC}"
