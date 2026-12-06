import os
import sys
import time
import json
import shutil
import logging
import asyncio
import threading
import subprocess
import importlib
import importlib.metadata
import urllib.request
from contextlib import contextmanager
from typing import Dict, Any, Optional

from security_manager import get_writable_data_dir

logger = logging.getLogger("updater_service")
_RW_COND = threading.Condition()
_ACTIVE_EXTRACTIONS = 0
_RELOAD_PENDING = False


@contextmanager
def ytdlp_execution_guard():
    """حارس تزامن (Reader Lock) يسمح بتشغيل الاستخراجات بالتوازي ويمنع تعارض تفريغ sys.modules أثناء الاستخراج."""
    global _ACTIVE_EXTRACTIONS
    with _RW_COND:
        while _RELOAD_PENDING:
            _RW_COND.wait(timeout=5.0)
            break
        _ACTIVE_EXTRACTIONS += 1
    try:
        yield
    finally:
        with _RW_COND:
            _ACTIVE_EXTRACTIONS = max(0, _ACTIVE_EXTRACTIONS - 1)
            if _ACTIVE_EXTRACTIONS == 0:
                _RW_COND.notify_all()

# حالة التحديثات في الذاكرة
_UPDATE_STATE: Dict[str, Any] = {
    "auto_update_enabled": True,
    "last_check_timestamp": None,
    "last_update_status": "initialized",
    "last_update_message": "جاهز للفحص التلقائي",
}

# كاش لإصدار PyPI لتجنب عمل طلب شبكي مع كل فتح للوحة التحكم
_PYPI_CACHE: Dict[str, Any] = {
    "version": None,
    "fetched_at": 0.0
}
_PYPI_CACHE_TTL = 1800.0  # 30 دقيقة


def get_current_ytdlp_version() -> str:
    """إرجاع إصدار yt-dlp المثبت حالياً."""
    try:
        import yt_dlp.version
        return str(yt_dlp.version.__version__)
    except Exception as e:
        logger.error(f"Failed to get yt-dlp version: {e}")
        return "unknown"


def get_latest_pypi_version(force_refresh: bool = False) -> Optional[str]:
    """الاستعلام عن أحدث إصدار متاح لـ yt-dlp على مستودع PyPI الرسمي (مع كاش 30 دقيقة)."""
    now = time.time()
    if not force_refresh and _PYPI_CACHE["version"] and (now - _PYPI_CACHE["fetched_at"]) < _PYPI_CACHE_TTL:
        return _PYPI_CACHE["version"]

    try:
        url = "https://pypi.org/pypi/yt-dlp/json"
        req = urllib.request.Request(url, headers={"User-Agent": "YouTube-API-Updater/1.6"})
        with urllib.request.urlopen(req, timeout=5) as response:
            data = json.loads(response.read().decode("utf-8"))
            ver = str(data.get("info", {}).get("version", ""))
            if ver:
                _PYPI_CACHE["version"] = ver
                _PYPI_CACHE["fetched_at"] = now
            return ver
    except Exception as e:
        logger.warning(f"Could not fetch latest yt-dlp version from PyPI: {e}")
        return _PYPI_CACHE.get("version")


def _parse_version_tuple(v_str: Optional[str]):
    if not v_str:
        return ()
    try:
        clean = v_str.replace("v", "").strip()
        parts = []
        for x in clean.split("."):
            digits = "".join(ch for ch in x if ch.isdigit())
            parts.append(int(digits) if digits else 0)
        return tuple(parts)
    except Exception:
        return ()


def _are_companion_packages_installed() -> bool:
    """التحقق من تثبيت حزمتي yt-dlp-ejs و bgutil-ytdlp-pot-provider المرافقتين."""
    for pkg in ("yt-dlp-ejs", "bgutil-ytdlp-pot-provider"):
        try:
            importlib.metadata.version(pkg)
        except Exception:
            return False
    return True


def _purge_ejs_disk_cache() -> None:
    """تنظيف كاش سكريبتات التحدي القديم عند الترقية لمنع أي تعارض في الهاش."""
    try:
        data_dir = get_writable_data_dir()
        ejs_cache = os.path.join(data_dir, ".cache", "yt-dlp-ejs")
        if os.path.exists(ejs_cache):
            shutil.rmtree(ejs_cache, ignore_errors=True)
            os.makedirs(ejs_cache, exist_ok=True)
    except Exception as e:
        logger.debug(f"Could not purge EJS disk cache: {e}")


def reload_ytdlp_runtime_modules() -> str:
    """
    إعادة تحميل شاملة وآمنة لجميع وحدات yt_dlp و yt_dlp_ejs و yt_dlp_plugins في الذاكرة
    لضمان تطابق هاش سكريبتات التحدي (EJS Hash) بنسبة 100% بعد التحديث الحي دون إعادة تشغيل السيرفر.
    """
    global _RELOAD_PENDING
    with _RW_COND:
        _RELOAD_PENDING = True
        deadline = time.time() + 10.0
        while _ACTIVE_EXTRACTIONS > 0 and time.time() < deadline:
            _RW_COND.wait(timeout=0.5)
        try:
            importlib.invalidate_caches()
            prefixes = ("yt_dlp", "yt_dlp_ejs", "yt_dlp_plugins")
            to_remove = [
                mod_name for mod_name in list(sys.modules.keys())
                if any(mod_name == p or mod_name.startswith(p + ".") for p in prefixes)
            ]
            for mod_name in to_remove:
                sys.modules.pop(mod_name, None)

            ytdlp_fresh = importlib.import_module("yt_dlp")
            ytdlp_ver_mod = importlib.import_module("yt_dlp.version")
            if "youtube_service" in sys.modules:
                setattr(sys.modules["youtube_service"], "yt_dlp", ytdlp_fresh)

            ver = str(getattr(ytdlp_ver_mod, "__version__", "unknown"))
            logger.info(f"Cleanly reloaded all yt_dlp + yt_dlp_ejs + plugins modules in memory (v{ver}).")
            return ver
        except Exception as e:
            logger.warning(f"Full module reload encountered warning: {e}")
            return get_current_ytdlp_version()
        finally:
            _RELOAD_PENDING = False
            _RW_COND.notify_all()


def run_ytdlp_upgrade(force: bool = False) -> Dict[str, Any]:
    """
    فحص وتحديث مكتبة yt-dlp وحزم حل التحديات (yt-dlp-ejs + bgutil-ytdlp-pot-provider)
    مع إعادة تحميل شاملة لكافة الوحدات الفرعية لمنع خطأ Hash mismatch.
    """
    current_ver = get_current_ytdlp_version()
    latest_pypi = get_latest_pypi_version(force_refresh=True)

    curr_tuple = _parse_version_tuple(current_ver)
    latest_tuple = _parse_version_tuple(latest_pypi)
    companions_ok = _are_companion_packages_installed()

    needs_update = force or (not companions_ok) or bool(latest_tuple and latest_tuple > curr_tuple)

    if not needs_update and latest_pypi:
        msg = f"مكتبة yt-dlp وحزم فك التشفير محدثة بالفعل إلى أحدث إصدار ({current_ver})."
        logger.info(msg)
        _UPDATE_STATE["last_check_timestamp"] = time.time()
        _UPDATE_STATE["last_update_status"] = "up_to_date"
        _UPDATE_STATE["last_update_message"] = msg
        return {
            "success": True,
            "updated": False,
            "current_version": current_ver,
            "latest_pypi_version": latest_pypi,
            "message": msg
        }

    logger.info(
        f"Initiating yt-dlp ecosystem sync (Current: {current_ver}, Latest: {latest_pypi or 'unknown'}, CompanionsOK: {companions_ok})..."
    )
    try:
        cmd = [
            sys.executable, "-m", "pip", "install", "--no-cache-dir", "--upgrade",
            "yt-dlp[default]", "yt-dlp-ejs", "bgutil-ytdlp-pot-provider"
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)

        if proc.returncode != 0:
            err_msg = f"فشل أمر التحديث: {proc.stderr[:200]}"
            logger.error(err_msg)
            return {
                "success": False,
                "updated": False,
                "current_version": current_ver,
                "error": err_msg,
                "message": err_msg
            }

        _purge_ejs_disk_cache()
        new_ver = reload_ytdlp_runtime_modules()

        try:
            from pot_provider_service import start_pot_provider_daemon
            start_pot_provider_daemon(allow_download=True)
        except Exception as e:
            logger.debug(f"POT daemon check after upgrade: {e}")

        try:
            from cookie_manager import reset_quarantined_cookies
            reset_quarantined_cookies()
        except Exception:
            pass

        _PYPI_CACHE["version"] = new_ver
        _PYPI_CACHE["fetched_at"] = time.time()

        success_msg = f"تم تحديث ومزامنة yt-dlp + EJS + POT بنجاح ({current_ver} -> {new_ver})!"
        logger.info(success_msg)
        _UPDATE_STATE["last_check_timestamp"] = time.time()
        _UPDATE_STATE["last_update_status"] = "success"
        _UPDATE_STATE["last_update_message"] = success_msg

        return {
            "success": True,
            "updated": True,
            "old_version": current_ver,
            "current_version": new_ver,
            "latest_pypi_version": latest_pypi or new_ver,
            "message": success_msg
        }

    except subprocess.TimeoutExpired:
        err_msg = "انتهت مهلة التحديث (تجاوزت 180 ثانية)."
        logger.error(err_msg)
        return {"success": False, "updated": False, "current_version": current_ver, "message": err_msg}
    except Exception as e:
        err_msg = f"خطأ أثناء التحديث: {str(e)}"
        logger.error(err_msg)
        return {"success": False, "updated": False, "current_version": current_ver, "message": err_msg}


def _check_cookie_expiry_and_cleanup():
    """فحص دوري لصلاحية الكوكيز وإرسال تنبيه مبكر عبر Telegram/Webhook وتنظيف الإحصائيات القديمة."""
    try:
        from stats_manager import cleanup_old_stats
        cleanup_old_stats(retention_days=30)
    except Exception as e:
        logger.debug(f"Stats cleanup skipped: {e}")

    try:
        from cookie_manager import read_active_cookies, analyze_cookies_health
        from security_manager import send_system_alert
        cookies, _ = read_active_cookies()
        if cookies:
            health = analyze_cookies_health(cookies)
            if health.get("is_expired"):
                send_system_alert(
                    title="انتهت صلاحية كوكيز يوتيوب!",
                    message="ملف الكوكيز الأساسي على الخادم منتهي الصلاحية. يرجى تحديث الكوكيز عبر لوحة التحكم.",
                    level="critical"
                )
            elif health.get("has_auth") and 0 < health.get("days_until_expiry", 99) <= 3:
                send_system_alert(
                    title="قرب انتهاء صلاحية كوكيز يوتيوب",
                    message=f"تنتهي صلاحية جلسة كوكيز يوتيوب خلال {health.get('expiry_countdown')}. يوصى بتجديدها قريباً.",
                    level="warning"
                )
    except Exception as e:
        logger.debug(f"Cookie expiry check skipped: {e}")


async def background_auto_updater(interval_seconds: int = 43200):
    """
    مهمة خلفية تعمل بشكل دوري (كل 12 ساعة افتراضياً) لفحص وتحديث yt-dlp وحزم فك التشفير تلقائياً،
    وتشغيل محرك PO Token، بالإضافة إلى تنظيف قاعدة البيانات وفحص صلاحية الكوكيز.
    """
    logger.info("Background auto-updater & POT daemon supervisor started.")
    try:
        from pot_provider_service import start_pot_provider_daemon
        await asyncio.to_thread(start_pot_provider_daemon, True)
    except Exception as e:
        logger.debug(f"Initial POT daemon startup note: {e}")

    await asyncio.sleep(5)

    while True:
        try:
            logger.info("Executing scheduled automatic update & maintenance check...")
            res = await asyncio.to_thread(run_ytdlp_upgrade, False)
            try:
                from pot_provider_service import start_pot_provider_daemon
                await asyncio.to_thread(start_pot_provider_daemon, True)
            except Exception:
                pass
            await asyncio.to_thread(_check_cookie_expiry_and_cleanup)
            logger.info(f"Scheduled update check finished: {res.get('message')}")
        except Exception as e:
            logger.error(f"Error in background auto-updater: {e}")

        await asyncio.sleep(interval_seconds)


def get_updater_status() -> Dict[str, Any]:
    """إرجاع تقرير تشخيصي عن حالة التحديثات والإصدار الحالي والمتاح."""
    current_ver = get_current_ytdlp_version()
    latest_ver = get_latest_pypi_version(force_refresh=False)
    return {
        "auto_update_enabled": True,
        "current_ytdlp_version": current_ver,
        "latest_pypi_version": latest_ver or current_ver,
        "is_up_to_date": (_parse_version_tuple(latest_ver) <= _parse_version_tuple(current_ver)) if latest_ver else True,
        "schedule": "كل 12 ساعة تلقائياً",
        "last_status": _UPDATE_STATE.get("last_update_status"),
        "last_message": _UPDATE_STATE.get("last_update_message")
    }
