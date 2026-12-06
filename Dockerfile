# استخدام صورة بايثون رسمية مستقرة (Debian 12 Bookworm LTS) لضمان توافق كافة مكتبات النظام
FROM python:3.11-slim-bookworm

# منع بايثون من كتابة ملفات pyc، وضمان إخراج السجلات فوراً، وتوحيد مسار متصفح Playwright لجميع المستخدمين
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    XDG_CACHE_HOME=/app/.cache

# تثبيت الأدوات الأساسية ومكتبة ffmpeg وخادم الشاشة الافتراضية Xvfb والخطوط العربية ومكتبات Chromium و libatomic1 (اللازمة لـ playwright/driver/node)
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    ffmpeg \
    ca-certificates \
    gnupg \
    xvfb \
    libatomic1 \
    fonts-liberation \
    fonts-dejavu-core \
    fonts-freefont-ttf \
    libnss3 \
    libnspr4 \
    libglib2.0-0 \
    libatk1.0-0 \
    libatk-bridge2.0-0 \
    libcups2 \
    libdrm2 \
    libxkbcommon0 \
    libx11-6 \
    libx11-xcb1 \
    libxcb1 \
    libxext6 \
    libxcursor1 \
    libxi6 \
    libxtst6 \
    libxrender1 \
    libxcomposite1 \
    libxdamage1 \
    libxfixes3 \
    libxrandr2 \
    libgbm1 \
    libasound2 \
    libpango-1.0-0 \
    libcairo2 \
    libdbus-1-3 \
    libatspi2.0-0 \
    libxshmfence1 \
    libexpat1 \
    libfontconfig1 \
    && rm -rf /var/lib/apt/lists/*

# تثبيت Node.js 20 LTS الحديث (اللازم لـ yt-dlp لدعم --permission وحل تحديات n-challenge)
RUN curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

# تثبيت Deno (المحرك الافتراضي والمفضل رسمياً من yt-dlp لحل تحديات التشفير والبوت)
COPY --from=denoland/deno:bin /deno /usr/local/bin/deno
RUN chmod 755 /usr/local/bin/deno

# تثبيت محرك توليد PO Token المحلي السريع (bgutil-pot) لدعم تجاوز SABR وحظر البوت تلقائياً
RUN ARCH="$(uname -m)" \
    && if [ "$ARCH" = "aarch64" ] || [ "$ARCH" = "arm64" ]; then ASSET="bgutil-pot-linux-aarch64"; else ASSET="bgutil-pot-linux-x86_64"; fi \
    && curl -fsSL "https://github.com/jim60105/bgutil-ytdlp-pot-provider-rs/releases/latest/download/${ASSET}" -o /usr/local/bin/bgutil-pot \
    && chmod 755 /usr/local/bin/bgutil-pot || true

WORKDIR /app

# تثبيت مكتبات بايثون أولاً للاستفادة من Docker Cache
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade -r requirements.txt

# تثبيت متصفح Chromium وتوابعه النظامية في المسار الموحد /ms-playwright مع منح صلاحيات القراءة والتشغيل لأي مستخدم في الحاوية
RUN mkdir -p /ms-playwright \
    && playwright install chromium \
    && playwright install-deps chromium \
    && rm -rf /var/lib/apt/lists/* \
    && chmod -R 777 /ms-playwright

# نسخ كود المشروع بالكامل وضبط الصلاحيات لدعم بيئات Hostless.cloud / Railway / Docker
COPY . .
RUN chmod -R 777 /app

# منفذ التشغيل الافتراضي (المنصات السحابية تمرر متغير PORT تلقائياً)
ENV PORT=8000
EXPOSE ${PORT}

# تشغيل خادم Uvicorn وربطه بالمنفذ المخصص مع دعم البروكسي العكسي
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*'"]
