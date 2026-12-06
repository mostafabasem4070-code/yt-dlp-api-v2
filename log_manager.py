import logging
from collections import deque
from datetime import datetime
from typing import List, Dict, Any, Optional

# تخزين آخر 500 رسالة لوج في الذاكرة للوصول إليها عبر لوحة التحكم
_LOG_BUFFER = deque(maxlen=500)

class InMemoryLogHandler(logging.Handler):
    def emit(self, record):
        try:
            # استخراج الرسالة بدون تكرار الترويسات
            try:
                raw_msg = record.getMessage()
            except Exception:
                raw_msg = str(record.msg)
            
            entry = {
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "level": record.levelname,
                "logger": record.name,
                "message": raw_msg
            }
            _LOG_BUFFER.append(entry)
        except Exception:
            self.handleError(record)

# إعداد الـ Handler العام
memory_handler = InMemoryLogHandler()
memory_handler.setLevel(logging.INFO)

def setup_logging_capture():
    """ربط مستمع السجلات بجميع المحركات والخوادم دون تكرار الرسائل في الذاكرة."""
    root_logger = logging.getLogger()
    if memory_handler not in root_logger.handlers:
        root_logger.addHandler(memory_handler)
    root_logger.setLevel(logging.INFO)

    # ضبط مستوى اللوجرز الفرعية مع الاعتماد على التمرير للـ root لتفادي التكرار،
    # وإضافة الـ handler مباشرة فقط للوجرز التي تعطّل propagate (مثل uvicorn)
    loggers_to_configure = [
        "uvicorn",
        "uvicorn.access",
        "uvicorn.error",
        "fastapi",
        "main",
        "youtube_service",
        "stream_service",
        "security_manager",
        "cookie_manager",
        "health_monitor",
        "updater_service",
        "server_manager",
        "pot_provider_service",
        "yt-dlp",
    ]
    for name in loggers_to_configure:
        l = logging.getLogger(name)
        l.setLevel(logging.INFO)
        if not l.propagate and memory_handler not in l.handlers:
            l.addHandler(memory_handler)

# تفعيل الربط فوراً عند الاستيراد
setup_logging_capture()

_ytdlp_std_logger = logging.getLogger("yt-dlp")


class YtDlpLogger:
    """مستمع خاص لسجلات yt-dlp لتسجيل كل ما يحدث في الفحص الداخلي دون تكرار."""
    def __init__(self):
        self.saw_ejs_hash_mismatch = False

    def debug(self, msg: str):
        if not msg.startswith('[debug]'):
            _LOG_BUFFER.append({
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "level": "DEBUG",
                "logger": "yt-dlp",
                "message": msg
            })

    def info(self, msg: str):
        _ytdlp_std_logger.info(msg)

    def warning(self, msg: str):
        if "hash mismatch on challenge solver" in msg.lower():
            self.saw_ejs_hash_mismatch = True
        _ytdlp_std_logger.warning(msg)

    def error(self, msg: str):
        _ytdlp_std_logger.error(msg)

def get_recent_logs(limit: int = 150, level: Optional[str] = None, search: Optional[str] = None) -> List[Dict[str, Any]]:
    """الحصول على السجلات الأخيرة مع خيارات الفلترة المتقدمة"""
    logs = list(_LOG_BUFFER)
    if level and level.upper() != "ALL":
        target = level.upper()
        logs = [l for l in logs if l.get("level") == target]
    if search:
        s = search.lower()
        logs = [l for l in logs if s in l.get("message", "").lower() or s in l.get("logger", "").lower()]
    
    if limit > 0:
        logs = logs[-limit:]
    return logs

def clear_logs():
    """مسح الذاكرة المؤقتة للسجلات"""
    _LOG_BUFFER.clear()
    _LOG_BUFFER.append({
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "level": "INFO",
        "logger": "system",
        "message": "تم تفريغ سجل العمليات بنجاح."
    })
