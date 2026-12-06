import os
import sys
import time
import socket
import shutil
import platform
import stat
import logging
import subprocess
import urllib.request
from typing import Optional, Dict, Any, Tuple

from security_manager import get_writable_data_dir

logger = logging.getLogger("pot_provider_service")

DATA_DIR = get_writable_data_dir()
POT_BIN_DIR = os.path.join(DATA_DIR, "bin")
POT_HOST = "127.0.0.1"
POT_PORT = int(os.getenv("BGUTIL_POT_PORT", "4416"))

_pot_process: Optional[subprocess.Popen] = None


def is_pot_port_open(host: str = POT_HOST, port: int = POT_PORT, timeout: float = 0.8) -> bool:
    """التحقق السريع مما إذا كان خادم توليد PO Token يعمل ويستجيب على المنفذ المحلي."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _detect_bgutil_asset_name() -> Optional[str]:
    """تحديد اسم الملف التنفيذي الرسمي لـ bgutil-pot المناسب لنظام التشغيل والمعمارية."""
    sys_name = sys.platform.lower()
    machine = platform.machine().lower()

    is_arm = machine in ("aarch64", "arm64", "armv8l")
    is_x64 = machine in ("x86_64", "amd64", "x64")

    if sys_name.startswith("linux"):
        if is_arm:
            return "bgutil-pot-linux-aarch64"
        if is_x64:
            return "bgutil-pot-linux-x86_64"
    elif sys_name == "darwin":
        if is_arm:
            return "bgutil-pot-macos-aarch64"
        if is_x64:
            return "bgutil-pot-macos-x86_64"
    elif sys_name in ("win32", "cygwin"):
        if is_x64 or not is_arm:
            return "bgutil-pot-windows-x86_64.exe"
    return None


def find_or_download_bgutil_binary(allow_download: bool = True) -> Optional[str]:
    """
    البحث عن محرك bgutil-pot في النظام أو في مجلد البيانات،
    مع تنزيله تلقائياً عند الحاجة لضمان عمل PO Token حتى بدون إعادة التثبيت اليدوي.
    """
    exe_name = "bgutil-pot.exe" if sys.platform == "win32" else "bgutil-pot"

    sys_bin = shutil.which("bgutil-pot") or shutil.which(exe_name)
    if sys_bin and os.path.exists(sys_bin):
        return sys_bin

    local_bin = os.path.join(POT_BIN_DIR, exe_name)
    if os.path.exists(local_bin) and os.path.getsize(local_bin) > 100_000:
        return local_bin

    if not allow_download:
        return None

    asset_name = _detect_bgutil_asset_name()
    if not asset_name:
        logger.debug(f"No prebuilt bgutil-pot asset mapped for platform={sys.platform}/{platform.machine()}")
        return None

    download_url = f"https://github.com/jim60105/bgutil-ytdlp-pot-provider-rs/releases/latest/download/{asset_name}"
    try:
        os.makedirs(POT_BIN_DIR, exist_ok=True)
        tmp_path = local_bin + ".tmp"
        logger.info(f"Downloading PO Token engine ({asset_name}) from GitHub releases...")
        req = urllib.request.Request(
            download_url,
            headers={"User-Agent": "YouTube-API-POT-Bootstrap/2.0"}
        )
        with urllib.request.urlopen(req, timeout=45) as resp, open(tmp_path, "wb") as out:
            shutil.copyfileobj(resp, out)

        if os.path.getsize(tmp_path) < 100_000:
            os.remove(tmp_path)
            logger.warning("Downloaded bgutil-pot binary is unexpectedly small; aborting.")
            return None

        if sys.platform != "win32":
            st = os.stat(tmp_path)
            os.chmod(tmp_path, st.st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

        os.replace(tmp_path, local_bin)
        logger.info(f"Successfully installed bgutil-pot binary at {local_bin}")
        return local_bin
    except Exception as e:
        logger.warning(f"Could not auto-download bgutil-pot binary: {e}")
        return None


def start_pot_provider_daemon(allow_download: bool = True) -> Tuple[bool, str]:
    """تشغيل خادم توليد PO Token المحلي (127.0.0.1:4416) في الخلفية إن لم يكن نشطاً بالفعل."""
    global _pot_process

    if is_pot_port_open():
        return True, f"PO Token server already active on {POT_HOST}:{POT_PORT}"

    if _pot_process is not None and _pot_process.poll() is None:
        time.sleep(0.4)
        if is_pot_port_open():
            return True, f"PO Token daemon running (PID {_pot_process.pid})"

    bin_path = find_or_download_bgutil_binary(allow_download=allow_download)
    if not bin_path:
        return False, "bgutil-pot binary not available"

    try:
        cmd = [bin_path, "server", "--host", POT_HOST, "--port", str(POT_PORT)]
        popen_kwargs: Dict[str, Any] = {
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "stdin": subprocess.DEVNULL,
        }
        if sys.platform == "win32":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        else:
            popen_kwargs["start_new_session"] = True

        _pot_process = subprocess.Popen(cmd, **popen_kwargs)

        for _ in range(15):
            if is_pot_port_open():
                logger.info(f"Started bgutil-pot PO Token server on {POT_HOST}:{POT_PORT} (PID {_pot_process.pid})")
                return True, f"Started on {POT_HOST}:{POT_PORT}"
            if _pot_process.poll() is not None:
                break
            time.sleep(0.2)

        return False, "bgutil-pot process exited before binding port"
    except Exception as e:
        logger.warning(f"Failed to launch bgutil-pot server: {e}")
        return False, str(e)


def stop_pot_provider_daemon() -> None:
    """إيقاف عملية خادم PO Token المدارة عند إغلاق السيرفر."""
    global _pot_process
    if _pot_process is not None:
        try:
            if _pot_process.poll() is None:
                _pot_process.terminate()
                try:
                    _pot_process.wait(timeout=3)
                except Exception:
                    _pot_process.kill()
        except Exception:
            pass
        _pot_process = None


def get_pot_provider_status() -> Dict[str, Any]:
    """فحص حالة خادم PO Token والمكتبة الملحقة لمركز المراقبة."""
    port_open = is_pot_port_open()
    bin_path = find_or_download_bgutil_binary(allow_download=False)
    plugin_installed = False
    try:
        import importlib.metadata
        importlib.metadata.version("bgutil-ytdlp-pot-provider")
        plugin_installed = True
    except Exception:
        plugin_installed = False

    return {
        "active": port_open and plugin_installed,
        "port_open": port_open,
        "plugin_installed": plugin_installed,
        "binary_path": bin_path,
        "endpoint": f"http://{POT_HOST}:{POT_PORT}",
    }
