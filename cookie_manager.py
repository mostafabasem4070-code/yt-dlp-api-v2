import os
import json
import time
import uuid
import shutil
import base64
import hashlib
import logging
from datetime import datetime, timezone
from typing import List, Dict, Any, Tuple, Optional
from security_manager import get_writable_data_dir

logger = logging.getLogger("cookie_manager")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = get_writable_data_dir()

DEFAULT_COOKIES_FILE = os.path.join(DATA_DIR, "cookies.txt")
_env_cookies_file = os.getenv("COOKIES_FILE", DEFAULT_COOKIES_FILE)
# إذا كان مسار COOKIES_FILE الممرر يقع في مجلد للقراءة فقط، نستخدم المسار القابل للكتابة في DATA_DIR
if os.path.dirname(os.path.abspath(_env_cookies_file)) == os.path.abspath(BASE_DIR) and DATA_DIR != BASE_DIR:
    COOKIES_FILE = DEFAULT_COOKIES_FILE
else:
    COOKIES_FILE = _env_cookies_file
COOKIES_POOL_FILE = os.path.join(DATA_DIR, "cookies_pool.json")

# مؤشر التدوير الدوري (Round-Robin Index) لمسبح الكوكيز
_POOL_RR_INDEX = 0

# قائمة كوكيز المصادقة والتعريف الأساسية ليوتيوب
CRITICAL_AUTH_COOKIES = [
    "LOGIN_INFO",
    "__Secure-3PSID",
    "__Secure-1PSID",
    "__Secure-3PSIDTS",
    "__Secure-1PSIDTS",
    "SID",
    "HSID",
    "SSID",
    "SAPISID",
    "APISID",
    "__Secure-3PAPISID",
    "__Secure-1PAPISID",
]

IMPORTANT_SESSION_COOKIES = [
    "VISITOR_INFO1_LIVE",
    "PREF",
    "YSC",
    "SIDCC",
    "__Secure-3PSIDCC",
    "__Secure-1PSIDCC",
    "__Secure-YENID",
]

# كوكيز مؤقتة أو تتبعية لحظية لا تعبر عن مدة جلسة الحساب ويجب استثناؤها من حساب تاريخ انتهاء الجلسة
EPHEMERAL_COOKIES = {
    "GPS",  # كوكي موقع جغرافي مدته 30 دقيقة فقط وتحدثه يوتيوب تلقائياً
    "YSC",  # كوكي جلسة متصفح لحظي
}


def _ensure_youtube_domain_cookies(cookies: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    الحفاظ على سلامة نطاقات الكوكيز الأصلية دون تزوير أو نسخ كوكيز .google.com (مثل PSIDTS/SIDCC)
    فوق .youtube.com، لأن كوكيز الأمان الدوارة مرتبطة بنطاقها الأصلي ونسخها يبطل جلسة يوتيوب فوراً.
    """
    return cookies


def _file_has_cookie_entries(path: Optional[str]) -> bool:
    """التحقق الفعلي من أن ملف الكوكيز يحتوي على أسطر كوكيز حقيقية وليس مجرد ترويسات تعليق فارغة."""
    if not path or not os.path.exists(path):
        return False
    try:
        if os.path.getsize(path) <= 10:
            return False
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                s = line.strip()
                if not s:
                    continue
                if s.startswith("#HttpOnly_"):
                    return True
                if not s.startswith("#"):
                    return True
        return False
    except Exception:
        return False


def parse_raw_cookie_input(raw_text: str) -> Tuple[List[Dict[str, Any]], str]:
    """
    تحليل الإدخال النصي لأي صيغة كوكيز معروفة:
    - JSON (من إضافات المتصفح Cookie-Editor / EditThisCookie)
    - Netscape format (ملف cookies.txt القياسي حتى لو تم نسخه بمسافات بدل tabs)
    - Header Format (Cookie: SID=...; LOGIN_INFO=...)
    - Base64 encoded Netscape / JSON
    
    يعيد: (قائمة قواميس الكوكيز الموحدة, اسم الصيغة المكتشفة)
    """
    text = raw_text.strip()
    if not text:
        return [], "empty"

    # 1. فحص إذا كان النص مشفر بـ Base64
    if not text.startswith("[") and not text.startswith("{") and "\n" not in text and len(text) > 40:
        try:
            decoded = base64.b64decode(text).decode("utf-8", errors="ignore").strip()
            if decoded.startswith("[") or "# Netscape" in decoded or "\t" in decoded:
                parsed, fmt = parse_raw_cookie_input(decoded)
                if parsed:
                    return parsed, f"base64_{fmt}"
        except Exception:
            pass

    # 2. فحص صيغة JSON
    if (text.startswith("[") and text.endswith("]")) or (text.startswith("{") and text.endswith("}")):
        try:
            data = json.loads(text)
            if isinstance(data, dict):
                if "cookies" in data and isinstance(data["cookies"], list):
                    data = data["cookies"]
                else:
                    data = [data]
            if isinstance(data, list):
                cookies = []
                for item in data:
                    if not isinstance(item, dict):
                        continue
                    name = str(item.get("name") or "").strip()
                    val = str(item.get("value") or "").strip()
                    if not name:
                        continue

                    domain = str(item.get("domain") or ".youtube.com").strip()
                    path = str(item.get("path") or "/").strip()
                    secure = bool(item.get("secure", True))
                    http_only = bool(item.get("httpOnly") or item.get("httponly", False))

                    exp_val = item.get("expirationDate") or item.get("expires") or item.get("expiry") or 0
                    try:
                        exp = int(float(exp_val))
                    except (ValueError, TypeError):
                        exp = 0

                    cookies.append({
                        "domain": domain,
                        "flag": domain.startswith("."),
                        "path": path,
                        "secure": secure,
                        "expiration": exp,
                        "name": name,
                        "value": val,
                        "http_only": http_only
                    })
                if cookies:
                    return _ensure_youtube_domain_cookies(cookies), "json"
        except Exception as e:
            logger.debug(f"JSON parse attempt failed: {e}")

    # 3. فحص صيغة Netscape (تبدأ بـ # أو تحتوي على سطور tab-separated أو space-separated)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    netscape_cookies = []

    for line in lines:
        if line.startswith("# Netscape") or line.startswith("# HTTP Cookie"):
            continue
        
        http_only = False
        clean_line = line
        if clean_line.startswith("#HttpOnly_"):
            http_only = True
            clean_line = clean_line[len("#HttpOnly_"):]
        elif clean_line.startswith("#"):
            continue

        parts = clean_line.split("\t")
        if len(parts) < 7:
            parts = clean_line.split()

        if len(parts) >= 7:
            domain = parts[0]
            flag_str = parts[1].upper()
            flag = flag_str == "TRUE"
            path = parts[2]
            secure = parts[3].upper() == "TRUE"
            try:
                expiration = int(float(parts[4]))
            except ValueError:
                expiration = 0
            name = parts[5]
            value = parts[6] if len(parts) == 7 else " ".join(parts[6:])

            netscape_cookies.append({
                "domain": domain,
                "flag": flag,
                "path": path,
                "secure": secure,
                "expiration": expiration,
                "name": name,
                "value": value,
                "http_only": http_only
            })

    if netscape_cookies:
        return _ensure_youtube_domain_cookies(netscape_cookies), "netscape"

    # 4. فحص صيغة HTTP Header (Cookie: name=val; name2=val2)
    header_text = text
    if header_text.lower().startswith("cookie:"):
        header_text = header_text[7:].strip()
    
    if "=" in header_text and (";" in header_text or len(header_text.splitlines()) > 1):
        pairs = []
        for chunk in header_text.replace("\n", ";").split(";"):
            chunk = chunk.strip()
            if "=" in chunk:
                k, v = chunk.split("=", 1)
                k = k.strip()
                v = v.strip()
                if k:
                    pairs.append((k, v))
        if pairs:
            cookies = []
            default_exp = int(time.time()) + 180 * 86400  # 6 months ahead
            for name, val in pairs:
                cookies.append({
                    "domain": ".youtube.com",
                    "flag": True,
                    "path": "/",
                    "secure": True,
                    "expiration": default_exp,
                    "name": name,
                    "value": val,
                    "http_only": name in ["LOGIN_INFO", "HSID", "SSID", "__Secure-3PSID", "__Secure-1PSIDTS", "__Secure-3PSIDTS"]
                })
            return cookies, "header_string"

    return [], "unknown"


def convert_cookies_to_netscape(cookies: List[Dict[str, Any]]) -> str:
    """
    تحويل قائمة الكوكيز الموحدة إلى نص بتنسيق Netscape HTTP Cookie File القياسي المعتمد من yt-dlp.
    """
    lines = [
        "# Netscape HTTP Cookie File",
        "# http://curl.haxx.se/rfc/cookie_spec.html",
        "# Processed and verified by YouTube Direct Links Extractor",
        ""
    ]

    for c in cookies:
        prefix = "#HttpOnly_" if c.get("http_only") else ""
        domain = c.get("domain", ".youtube.com")
        flag = "TRUE" if (c.get("flag") or domain.startswith(".")) else "FALSE"
        path = c.get("path", "/")
        secure = "TRUE" if c.get("secure", True) else "FALSE"
        expiration = int(c.get("expiration", 0))
        name = c.get("name", "")
        value = c.get("value", "")

        line = f"{prefix}{domain}\t{flag}\t{path}\t{secure}\t{expiration}\t{name}\t{value}"
        lines.append(line)

    lines.append("")
    return "\n".join(lines)


def get_active_cookie_path() -> Optional[str]:
    """العثور على مسار ملف الكوكيز الحالي النشط إذا كان موجوداً ويحتوي على كوكيز فعلية."""
    if DATA_DIR != BASE_DIR and os.path.exists(DEFAULT_COOKIES_FILE):
        candidates = [COOKIES_FILE, DEFAULT_COOKIES_FILE]
    else:
        candidates = [
            COOKIES_FILE,
            DEFAULT_COOKIES_FILE,
            os.path.join(BASE_DIR, "cookies.txt"),
            os.path.join(os.getcwd(), "cookies.txt"),
        ]
    for path in candidates:
        if _file_has_cookie_entries(path):
            return os.path.abspath(path)
    return None


def read_active_cookies() -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """قراءة وتحليل الكوكيز النشطة الحالية من الملف على القرص."""
    cookie_path = get_active_cookie_path()
    if not cookie_path:
        return [], None
    try:
        with open(cookie_path, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
        cookies, _ = parse_raw_cookie_input(content)
        return cookies, cookie_path
    except Exception as e:
        logger.error(f"Error reading cookies from {cookie_path}: {e}")
        return [], cookie_path


def analyze_cookies_health(cookies: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    فحص شامل لحالة وصلاحية الكوكيز وتواريخ انتهائها ومفاتيح المصادقة.
    """
    if not cookies:
        return {
            "status": "missing",
            "message": "لا يوجد ملف كوكيز مسجل أو أنه فارغ.",
            "total_cookies": 0,
            "has_auth": False,
            "auth_cookies_found": [],
            "missing_critical_cookies": CRITICAL_AUTH_COOKIES,
            "earliest_expiry_readable": None,
            "is_expired": False,
            "days_until_expiry": 0.0,
            "expiry_human": "غير متوفرة",
            "items": []
        }

    now_ts = time.time()
    names_present = {c["name"] for c in cookies}
    auth_found = [c["name"] for c in cookies if c["name"] in CRITICAL_AUTH_COOKIES]
    missing_crit = [c for c in CRITICAL_AUTH_COOKIES if c not in names_present]

    auth_cookies = [
        c for c in cookies 
        if c["name"] in CRITICAL_AUTH_COOKIES and c.get("expiration", 0) > 0
    ]
    
    general_cookies = [
        c for c in cookies 
        if c["name"] not in EPHEMERAL_COOKIES and c.get("expiration", 0) > 0
    ]
    longer_general = [c for c in general_cookies if (c.get("expiration", 0) - now_ts) > 3600]
    if longer_general:
        general_cookies = longer_general

    target_pool = auth_cookies if auth_cookies else general_cookies

    future_exps = [c["expiration"] for c in target_pool if c["expiration"] > now_ts]
    all_target_exps = [c["expiration"] for c in target_pool]

    is_expired = False
    days_remaining = 0.0
    expiry_human = "غير محدد"
    earliest_readable = None

    if future_exps:
        min_target_exp = min(future_exps)
        max_target_exp = max(future_exps)
    elif all_target_exps:
        min_target_exp = min(all_target_exps)
        max_target_exp = max(all_target_exps)
        is_expired = True
    else:
        min_target_exp = 0
        max_target_exp = 0

    expiry_countdown = "غير محدد"
    urgency_level = "guest"
    remaining_days_int = 0
    remaining_hours_int = 0
    remaining_mins_int = 0

    if min_target_exp > 0:
        dt = datetime.fromtimestamp(min_target_exp, tz=timezone.utc)
        earliest_readable = dt.strftime("%Y-%m-%d %H:%M:%S UTC")
        diff_sec = min_target_exp - now_ts
        
        if diff_sec <= 0:
            is_expired = True
            days_remaining = 0.0
            expiry_human = "منتهية الصلاحية"
            expiry_countdown = "منتهية منذ فترة"
            urgency_level = "critical"
        else:
            days_remaining = round(diff_sec / 86400, 1)
            remaining_days_int = int(diff_sec // 86400)
            remaining_hours_int = int((diff_sec % 86400) // 3600)
            remaining_mins_int = int((diff_sec % 3600) // 60)

            if remaining_days_int > 0:
                expiry_countdown = f"{remaining_days_int} يوم و {remaining_hours_int} ساعة"
            elif remaining_hours_int > 0:
                expiry_countdown = f"{remaining_hours_int} ساعة و {remaining_mins_int} دقيقة"
            else:
                expiry_countdown = f"{max(1, remaining_mins_int)} دقيقة"

            if diff_sec >= 86400 * 2:
                expiry_human = f"{int(days_remaining)} يوم"
            elif diff_sec >= 86400:
                expiry_human = f"{days_remaining} يوم"
            elif diff_sec >= 3600:
                hours = round(diff_sec / 3600, 1)
                expiry_human = f"{hours} ساعة"
            else:
                minutes = max(1, int(diff_sec / 60))
                expiry_human = f"{minutes} دقيقة"

            if remaining_days_int <= 3:
                urgency_level = "critical"
            elif remaining_days_int <= 14:
                urgency_level = "warning"
            else:
                urgency_level = "good"
    else:
        expiry_human = "جلسة مؤقتة (Session)"
        expiry_countdown = "جلسة مؤقتة لا تنتهي برقم"
        urgency_level = "guest"

    has_login_info = "LOGIN_INFO" in names_present
    has_sid = any(k in names_present for k in [
        "__Secure-3PSID", "__Secure-1PSID", "SID", "SSID", "HSID",
        "SAPISID", "APISID", "__Secure-3PSIDTS", "__Secure-1PSIDTS",
        "__Secure-3PAPISID", "__Secure-1PAPISID"
    ])
    has_strong_auth = bool(has_login_info or (has_sid and len(auth_found) >= 2))
    has_any_auth = has_strong_auth or len(auth_found) > 0

    if min_target_exp == 0 and has_strong_auth:
        urgency_level = "good"

    if is_expired:
        status_code = "expired"
        status_msg = "انتهت صلاحية كوكيز تسجيل الدخول الأساسية. يلزم تجديدها لضمان استمرار العمل بكفاءة."
    elif not has_any_auth:
        status_code = "guest_only"
        status_msg = f"الكوكيز تعمل في وضع الزائر (بدون تسجيل دخول حساب). صالحة لمدة {expiry_human}."
    elif has_strong_auth or len(auth_found) >= 2:
        status_code = "valid"
        status_msg = f"الكوكيز صالحة ومسجلة الدخول بنجاح! تنتهي جلسة الحساب بعد {expiry_countdown} ({earliest_readable})."
    else:
        status_code = "partial"
        status_msg = f"الكوكيز مسجلة جزئياً. تنتهي جلسة الحساب بعد {expiry_countdown}."

    items = []
    for c in cookies:
        c_exp = c.get("expiration", 0)
        c_name = c.get("name", "")
        c_is_ephemeral = c_name in EPHEMERAL_COOKIES
        c_status = "active"
        item_diff = c_exp - now_ts if c_exp > 0 else 0
        item_days_rem = round(item_diff / 86400, 1) if item_diff > 0 else 0.0

        if c_exp > 0 and c_exp < now_ts:
            c_status = "session" if c_is_ephemeral else "expired"
        elif c_exp == 0:
            c_status = "session"

        if c_name in CRITICAL_AUTH_COOKIES:
            category = "مصادقة أساسية (Auth)"
            category_badge = "primary"
        elif c_name in IMPORTANT_SESSION_COOKIES:
            category = "جلسة وأمان (Session)"
            category_badge = "cyan"
        elif c_is_ephemeral:
            category = "مؤقتة وتتبع (Tracking)"
            category_badge = "muted"
        else:
            category = "عامة (General)"
            category_badge = "default"

        items.append({
            "name": c_name,
            "domain": c["domain"],
            "http_only": c.get("http_only", False),
            "secure": c.get("secure", True),
            "expiration": c_exp,
            "expiration_readable": datetime.fromtimestamp(c_exp, tz=timezone.utc).strftime("%Y-%m-%d %H:%M") if c_exp > 0 else "جلسة متصفح",
            "days_remaining": item_days_rem,
            "remaining_human": f"{int(item_days_rem)} يوم" if item_days_rem >= 2 else (f"{item_days_rem} يوم" if item_days_rem > 0 else ("منتهية" if c_exp > 0 else "مستمرة")),
            "is_auth": c_name in CRITICAL_AUTH_COOKIES,
            "is_ephemeral": c_is_ephemeral,
            "category": category,
            "category_badge": category_badge,
            "status": c_status
        })

    items.sort(key=lambda x: (not x["is_auth"], x["name"]))

    return {
        "status": status_code,
        "message": status_msg,
        "total_cookies": len(cookies),
        "has_auth": has_strong_auth,
        "auth_cookies_found": auth_found,
        "missing_critical_cookies": missing_crit,
        "earliest_expiry_readable": earliest_readable,
        "earliest_expiry_timestamp": min_target_exp,
        "latest_expiry_timestamp": max_target_exp,
        "is_expired": is_expired,
        "days_until_expiry": max(0.0, days_remaining),
        "days_int": remaining_days_int,
        "hours_int": remaining_hours_int,
        "mins_int": remaining_mins_int,
        "expiry_human": expiry_human,
        "expiry_countdown": expiry_countdown,
        "urgency": urgency_level,
        "items": items
    }


# ===================== MULTI-ACCOUNT COOKIE POOL & ROTATION =====================

def _load_cookie_pool_raw() -> List[Dict[str, Any]]:
    if os.path.exists(COOKIES_POOL_FILE):
        try:
            with open(COOKIES_POOL_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    return data
        except Exception as e:
            logger.error(f"Failed to load cookie pool: {e}")
    return []


def _save_cookie_pool_raw(pool: List[Dict[str, Any]]) -> bool:
    try:
        with open(COOKIES_POOL_FILE, "w", encoding="utf-8") as f:
            json.dump(pool, f, indent=2, ensure_ascii=False)
        return True
    except Exception as e:
        logger.error(f"Failed to save cookie pool: {e}")
        return False


def _compute_cookie_fingerprint(cookies: List[Dict[str, Any]]) -> str:
    """حساب بصمة فريدة لحساب الكوكيز لمنع تكرار نفس الحساب في المسبح."""
    for key_name in ("LOGIN_INFO", "__Secure-3PSID", "__Secure-1PSID", "SID", "SAPISID"):
        for c in cookies:
            if c.get("name") == key_name and c.get("value"):
                return hashlib.sha256(f"{key_name}:{c['value']}".encode("utf-8")).hexdigest()[:16]
    raw_concat = "|".join(sorted(f"{c.get('name')}={c.get('value')}" for c in cookies))
    return hashlib.sha256(raw_concat.encode("utf-8")).hexdigest()[:16]


def add_or_update_pool_entry(
    cookies: List[Dict[str, Any]],
    netscape_content: str,
    label: Optional[str] = None
) -> Dict[str, Any]:
    """إضافة أو تحديث حساب كوكيز في المسبح (Cookie Pool) لدعم التدوير التلقائي."""
    pool = _load_cookie_pool_raw()
    fp = _compute_cookie_fingerprint(cookies)
    health = analyze_cookies_health(cookies)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    is_authed = health.get("has_auth", False)

    # إذا كانت الجلسة الجديدة مسجلة الدخول فعلياً، نزيل أي جلسات زائر غير مسجلة قديمة من المسبح
    if is_authed:
        pool = [item for item in pool if item.get("has_auth", False) or item.get("fingerprint") == fp]

    existing = next((item for item in pool if item.get("fingerprint") == fp), None)
    if existing:
        existing["netscape_content"] = netscape_content
        existing["cookies_count"] = len(cookies)
        existing["has_auth"] = is_authed
        existing["updated_at"] = now_str
        existing["fail_count"] = 0
        existing["quarantined_until"] = 0
        existing["enabled"] = True
        if label:
            existing["label"] = label
        entry = existing
    else:
        entry_id = f"ck_{uuid.uuid4().hex[:8]}"
        entry_label = label or f"حساب يوتيوب #{len(pool) + 1} ({fp[:6]})"
        entry = {
            "id": entry_id,
            "label": entry_label,
            "fingerprint": fp,
            "cookies_count": len(cookies),
            "has_auth": is_authed,
            "added_at": now_str,
            "updated_at": now_str,
            "uses_count": 0,
            "fail_count": 0,
            "quarantined_until": 0,
            "last_error": "",
            "enabled": True,
            "netscape_content": netscape_content
        }
        pool.append(entry)

    _save_cookie_pool_raw(pool)
    return entry


def get_cookie_pool_summary() -> List[Dict[str, Any]]:
    """إرجاع قائمة كافة حسابات الكوكيز في المسبح مع حالتها الصحية الحالية."""
    pool = _load_cookie_pool_raw()
    now_ts = time.time()
    summary = []
    for item in pool:
        raw_ns = item.get("netscape_content", "")
        cookies, _ = parse_raw_cookie_input(raw_ns)
        health = analyze_cookies_health(cookies)
        q_until = float(item.get("quarantined_until") or 0)
        is_quarantined = q_until > now_ts
        quarantine_mins_left = max(1, int((q_until - now_ts) // 60)) if is_quarantined else 0
        summary.append({
            "id": item.get("id"),
            "label": item.get("label"),
            "fingerprint": item.get("fingerprint"),
            "cookies_count": len(cookies),
            "has_auth": health.get("has_auth", False),
            "status": "quarantined" if is_quarantined else health.get("status", "unknown"),
            "expiry_countdown": health.get("expiry_countdown", "--"),
            "days_until_expiry": health.get("days_until_expiry", 0),
            "is_expired": health.get("is_expired", False),
            "is_quarantined": is_quarantined,
            "quarantine_mins_left": quarantine_mins_left,
            "uses_count": item.get("uses_count", 0),
            "fail_count": item.get("fail_count", 0),
            "last_error": item.get("last_error", ""),
            "enabled": item.get("enabled", True),
            "updated_at": item.get("updated_at", "")
        })
    return summary


def remove_cookie_from_pool(cookie_id: str) -> bool:
    """حذف حساب كوكيز محدد من المسبح ومزامنة ملف الكوكيز الأساسي."""
    pool = _load_cookie_pool_raw()
    new_pool = [item for item in pool if item.get("id") != cookie_id]
    if len(new_pool) == len(pool):
        return False
    _save_cookie_pool_raw(new_pool)

    # مزامنة ملف الكوكيز الأساسي على القرص مع حالة المسبح بعد الحذف
    if not new_pool:
        clear_cookies_file(clear_pool=False)
    else:
        active_item = next((item for item in new_pool if item.get("enabled", True) and item.get("netscape_content")), new_pool[0])
        if active_item and active_item.get("netscape_content"):
            target_path = COOKIES_FILE or DEFAULT_COOKIES_FILE
            try:
                with open(target_path, "w", encoding="utf-8") as f:
                    f.write(active_item["netscape_content"])
            except Exception:
                pass
    return True


def activate_pool_cookie(cookie_id: str) -> bool:
    """تفعيل حساب كوكيز من المسبح وكتابته في ملف cookies.txt الأساسي."""
    pool = _load_cookie_pool_raw()
    target = next((item for item in pool if item.get("id") == cookie_id), None)
    if not target or not target.get("netscape_content"):
        return False
    target["enabled"] = True
    target["fail_count"] = 0
    target["quarantined_until"] = 0
    _save_cookie_pool_raw(pool)

    target_path = COOKIES_FILE or DEFAULT_COOKIES_FILE
    with open(target_path, "w", encoding="utf-8") as f:
        f.write(target["netscape_content"])
    return True


def get_rotated_cookie_content(exclude_ids: Optional[set] = None) -> Tuple[Optional[str], Optional[str]]:
    """
    اختيار أفضل حساب كوكيز نشط من المسبح بطريقة التناوب الذكي (Round-Robin) مع العزل المؤقت للكوكيز التالفة:
    يعيد (netscape_content, pool_entry_id).
    لا يتراجع لملف القرص إذا كانت الكوكيز الموجودة فيه معطلة أو معزولة في المسبح لمنع تكرار خطأ pool_id=disk.
    """
    global _POOL_RR_INDEX
    now_ts = time.time()
    excluded = exclude_ids or set()
    pool = _load_cookie_pool_raw()
    pool_dirty = False

    # إذا وُجد ملف كوكيز على القرص غير مسجل في المسبح بعد، نسجله تلقائياً ليخضع للتتبع والعزل الذكي
    cookie_path = get_active_cookie_path()
    if cookie_path:
        try:
            with open(cookie_path, "r", encoding="utf-8", errors="ignore") as f:
                raw_disk = f.read()
            disk_cookies, _ = parse_raw_cookie_input(raw_disk)
            if disk_cookies:
                disk_fp = _compute_cookie_fingerprint(disk_cookies)
                if not any(item.get("fingerprint") == disk_fp for item in pool):
                    disk_health = analyze_cookies_health(disk_cookies)
                    if not disk_health.get("is_expired", False) and disk_health.get("has_auth", False):
                        enrolled = add_or_update_pool_entry(
                            disk_cookies,
                            convert_cookies_to_netscape(disk_cookies),
                            label=f"جلسة القرص التلقائية ({disk_fp[:6]})"
                        )
                        pool = _load_cookie_pool_raw()
                        logger.info(f"Auto-enrolled disk cookie into pool (id={enrolled.get('id')})")
        except Exception:
            pass

    authed_entries = []
    fallback_entries = []
    for item in pool:
        item_id = item.get("id")
        if item_id in excluded:
            continue
        if not item.get("enabled", True):
            continue

        quarantined_until = float(item.get("quarantined_until") or 0)
        fail_count = int(item.get("fail_count") or 0)
        if quarantined_until > now_ts:
            continue

        # إذا انتهت فترة العزل المؤقت أو كان الحساب معزولاً قديماً بدون مؤقت، نمنحه فرصة فحص واحدة
        if fail_count >= 3:
            item["fail_count"] = 2
            item["quarantined_until"] = 0
            pool_dirty = True

        raw_ns = item.get("netscape_content", "")
        if not raw_ns:
            continue
        cookies, _ = parse_raw_cookie_input(raw_ns)
        health = analyze_cookies_health(cookies)
        if not health.get("is_expired", False) and len(cookies) > 0:
            enriched_ns = convert_cookies_to_netscape(cookies)
            item_copy = dict(item, netscape_content=enriched_ns)
            if health.get("has_auth", False):
                authed_entries.append(item_copy)
            else:
                fallback_entries.append(item_copy)

    if pool_dirty:
        _save_cookie_pool_raw(pool)

    healthy_entries = authed_entries if authed_entries else fallback_entries
    if healthy_entries:
        idx = _POOL_RR_INDEX % len(healthy_entries)
        _POOL_RR_INDEX = (_POOL_RR_INDEX + 1) % max(1, len(healthy_entries))
        chosen = healthy_entries[idx]
        return chosen.get("netscape_content"), chosen.get("id")

    return None, None


def persist_rotated_cookie_content(pool_id: Optional[str], updated_netscape: str) -> bool:
    """
    حفظ الكوكيز المحدّثة التي أعاد yt-dlp كتابتها في ملف cookiefile بعد تدوير يوتيوب
    لمفاتيح __Secure-1PSIDTS / __Secure-3PSIDTS / SIDCC، حتى لا تنتهي الجلسة بعد أول استخدام!
    """
    if not updated_netscape or len(updated_netscape.strip()) < 30:
        return False
    try:
        cookies, _ = parse_raw_cookie_input(updated_netscape)
        health = analyze_cookies_health(cookies)
        if not cookies or not health.get("has_auth", False) or health.get("is_expired", False):
            return False

        clean_ns = convert_cookies_to_netscape(cookies)

        if pool_id:
            pool = _load_cookie_pool_raw()
            target = next((item for item in pool if item.get("id") == pool_id), None)
            if target and target.get("netscape_content") != clean_ns:
                target["netscape_content"] = clean_ns
                target["cookies_count"] = len(cookies)
                target["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                _save_cookie_pool_raw(pool)

        target_path = COOKIES_FILE or DEFAULT_COOKIES_FILE
        if target_path:
            with open(target_path, "w", encoding="utf-8") as f:
                f.write(clean_ns)
        return True
    except Exception as e:
        logger.debug(f"Could not persist rotated cookies: {e}")
        return False


def report_cookie_usage(pool_id: Optional[str], success: bool, error_msg: str = ""):
    """تسجيل نتيجة استخدام الكوكيز لتحديث العدادات أو عزل الكوكيز التالفة مؤقتاً وإرسال تنبيه."""
    if not pool_id:
        return
    pool = _load_cookie_pool_raw()
    target = next((item for item in pool if item.get("id") == pool_id), None)
    if not target:
        return

    if success:
        target["uses_count"] = target.get("uses_count", 0) + 1
        target["fail_count"] = 0
        target["quarantined_until"] = 0
        target["last_error"] = ""
    else:
        err_lower = (error_msg or "").lower()
        is_hard_session_error = any(
            k in err_lower for k in ("the page needs to be reloaded", "sign in to confirm", "account has been terminated")
        )
        step = 2 if "the page needs to be reloaded" in err_lower else 1
        target["fail_count"] = int(target.get("fail_count") or 0) + step
        target["last_error"] = error_msg[:200]

        if target["fail_count"] >= 3 or is_hard_session_error and target["fail_count"] >= 2:
            cooldown_sec = 1800 if "the page needs to be reloaded" in err_lower else 900
            target["quarantined_until"] = int(time.time()) + cooldown_sec
            logger.warning(
                f"Quarantined cookie '{target.get('label')}' (id={pool_id}) for {cooldown_sec // 60}m due to: {error_msg[:120]}"
            )
            try:
                from security_manager import send_system_alert
                send_system_alert(
                    title="تنبيه عزل جلسة كوكيز تالفة (Cookie Pool)",
                    message=(
                        f"الحساب `{target.get('label')}` واجه رفضاً من يوتيوب وتم عزله مؤقتاً لمدة {cooldown_sec // 60} دقيقة لتجنب تعطيل الاستخراج.\n"
                        f"السبب: `{error_msg[:140]}`\n"
                        f"يُنصح بإعادة تسجيل الدخول لحساب يوتيوب عبر المتصفح المدمج أو تصدير كوكيز جديدة من نافذة متصفح خفي (Incognito)."
                    ),
                    level="warning"
                )
            except Exception:
                pass
    _save_cookie_pool_raw(pool)


def reset_quarantined_cookies() -> int:
    """إعادة تصفير العزل المؤقت لجميع الكوكيز (مفيد بعد تحديث محرك yt-dlp / EJS)."""
    pool = _load_cookie_pool_raw()
    reset_count = 0
    for item in pool:
        if item.get("fail_count", 0) > 0 or item.get("quarantined_until", 0) > 0:
            item["fail_count"] = 0
            item["quarantined_until"] = 0
            reset_count += 1
    if reset_count > 0:
        _save_cookie_pool_raw(pool)
    return reset_count


def save_cookies_content(raw_input: str, label: Optional[str] = None) -> Dict[str, Any]:
    """
    معالجة النص الوارد بأي صيغة وتحويله وتخزينه في cookies.txt ومسبح الكوكيز مباشرة.
    """
    cookies, detected_format = parse_raw_cookie_input(raw_input)
    if not cookies:
        raise ValueError(
            "لم يتم العثور على أي كوكيز صالحة في النص المدخل. "
            "تأكد من نسخ الكوكيز بصيغة JSON أو Netscape من إضافة Cookie-Editor أو EditThisCookie."
        )

    netscape_content = convert_cookies_to_netscape(cookies)

    target_path = COOKIES_FILE or DEFAULT_COOKIES_FILE
    os.makedirs(os.path.dirname(os.path.abspath(target_path)), exist_ok=True)

    with open(target_path, "w", encoding="utf-8") as f:
        f.write(netscape_content)

    # حفظ أيضاً في BASE_DIR/cookies.txt للتوافقية إذا كان DATA_DIR مختلفاً
    base_cookie = os.path.join(BASE_DIR, "cookies.txt")
    if os.path.abspath(target_path) != os.path.abspath(base_cookie):
        try:
            with open(base_cookie, "w", encoding="utf-8") as f:
                f.write(netscape_content)
        except Exception:
            pass

    # إضافة أو تحديث في مسبح الكوكيز (Cookie Pool)
    pool_entry = add_or_update_pool_entry(cookies, netscape_content, label=label)

    logger.info(f"Updated {len(cookies)} cookies to {target_path} (Format detected: {detected_format})")

    health = analyze_cookies_health(cookies)
    return {
        "status": "success",
        "detected_format": detected_format,
        "cookies_count": len(cookies),
        "file_path": target_path,
        "file_size_bytes": os.path.getsize(target_path),
        "pool_entry_id": pool_entry.get("id"),
        "health": health
    }


def clear_cookies_file(clear_pool: bool = True) -> bool:
    """مسح ملف الكوكيز تماماً للعودة الفورية لوضع الزائر."""
    primary_paths = {
        COOKIES_FILE,
        DEFAULT_COOKIES_FILE,
        os.path.join(DATA_DIR, "cookies_runtime.txt"),
    }
    optional_paths = {
        os.path.join(BASE_DIR, "cookies.txt"),
        os.path.join(BASE_DIR, "cookies_runtime.txt"),
        os.path.join(os.getcwd(), "cookies.txt"),
    } - primary_paths

    ok = True
    for p in primary_paths:
        if p:
            try:
                with open(p, "w", encoding="utf-8") as f:
                    f.write("")
                logger.info(f"Cleared cookies file at {p}")
            except Exception as e:
                logger.error(f"Error clearing cookies file {p}: {e}")
                ok = False

    for p in optional_paths:
        if p and os.path.exists(p):
            try:
                with open(p, "w", encoding="utf-8") as f:
                    f.write("")
            except Exception:
                pass

    if clear_pool:
        _save_cookie_pool_raw([])

    # مسح ملف تعريف المتصفح القديم (.browser_profile) حتى يفتح متصفح الدخول بحساب جديد نظيف عند إعادة التسجيل
    profile_dir = os.path.join(DATA_DIR, ".browser_profile")
    if os.path.exists(profile_dir):
        try:
            shutil.rmtree(profile_dir, ignore_errors=True)
            logger.info(f"Cleared saved browser profile at {profile_dir}")
        except Exception as e:
            logger.warning(f"Could not clear browser profile: {e}")

    return ok
