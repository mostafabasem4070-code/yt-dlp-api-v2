# 🚀 نظام استخراج الروابط المباشرة لليوتيوب (YouTube Direct Links & Cookie Hub API)

واجهة برمجية (RESTful API) متطورة وسريعة مبنية بلغة Python و FastAPI ومكتبة `yt-dlp`، صُممت للعمل بكفاءة عالية على **خوادم Ubuntu VPS** (مع إدارة كاملة للدومين و Nginx وشهادات SSL من لوحة التحكم) أو على **Railway / Docker**، وتتيح لمنصتك (مثل Laravel) إرسال رابط فيديو يوتيوب والحصول على ملف `JSON` منظم يحتوي على تفاصيل الفيديو وروابط البث والتحميل المباشرة المؤقتة لجميع الجودات (بما في ذلك البث المقسم `10MB Chunks` ودمج الفيديوهات الفائقة 1080p و 4K لحظياً عبر FFmpeg).

---

## ⚡ التثبيت بسطر واحد على أي سيرفر Ubuntu (One-Line Installer)

انسخ السطر التالي والصقه مباشرة في طرفية أي سيرفر **Ubuntu (20.04 / 22.04 / 24.04 LTS)** أو **Debian 12** لتثبيت كل شيء تلقائياً بالكامل (**Python + FFmpeg + Node.js 20 LTS + Deno + Playwright Chromium + Nginx + Certbot SSL + UFW Firewall + Systemd Service**):

```bash
curl -fsSL https://raw.githubusercontent.com/mostafabasem4070-code/yt-dlp-api-v2/main/install.sh | sudo bash
```

> **ملاحظة مهمة بعد رفع المشروع على GitHub:** استبدل `mostafabasem4070-code/yt-dlp-api-v2` باسم حسابك واسم المستودع الخاص بك على GitHub (مع التأكد من تحديث نفس الرابط في `REPO_URL` داخل ملف `install.sh` أو تمريره عبر `--repo`).

### خيارات متقدمة لأمر التثبيت (اختياري)

يمكنك أيضاً تمرير **الدومين والبريد الإلكتروني وكلمة مرور الإدارة** مباشرة داخل سطر التثبيت ليتم ربط الدومين وإصدار شهادة SSL فورياً أثناء التثبيت:

```bash
curl -fsSL https://raw.githubusercontent.com/mostafabasem4070-code/yt-dlp-api-v2/main/install.sh | sudo bash -s -- \
  --repo https://github.com/mostafabasem4070-code/yt-dlp-api-v2.git \
  --domain api.myacademy.com \
  --email admin@myacademy.com \
  --password YourStrongPassword123
```

أو يمكنك التثبيت بالسطر الواحد فقط بدون خيارات، ثم فتح لوحة التحكم على `http://SERVER_IP/dashboard` والانتقال إلى تبويب **«السيرفر والدومين و SSL»** لربط الدومين وإصدار شهادة SSL بضغطة زر!

### ماذا يثبّت الأمر الواحد تلقائياً؟
- ✅ تحديث النظام وتثبيت **Python 3 + Virtualenv** و **FFmpeg** و **Xvfb** وكافة مكتبات **Playwright Chromium**.
- ✅ تثبيت **Node.js 20 LTS** و **Deno** وتجهيز كاش فك تحديات يوتيوب (`challenge_solver_cache.json`).
- ✅ إنشاء وتفعيل خدمة النظام الخلفية **`yt-dlp-api.service`** عبر `systemd` لتعمل تلقائياً عند إعادة تشغيل السيرفر.
- ✅ تثبيت وإعداد **Nginx Reverse Proxy** على المنفذ `80` مع تعطيل `proxy_buffering` لمسارات البث المباشر `/api/stream` ودمج FFmpeg.
- ✅ تثبيت **Certbot (Let's Encrypt)** مع تفعيل التجديد التلقائي للشهادات (`certbot.timer` + Deploy Hook لإعادة تحميل Nginx).
- ✅ تأمين الجدار الناري **UFW** تلقائياً مع الحفاظ على منفذ `SSH (22)` وفتح `80` و `443`.

---

## 🌐 قسم إدارة السيرفر والدومين وشهادة SSL (جديد)

بعد تثبيت المشروع على سيرفر Ubuntu وفتح لوحة التحكم `/dashboard`، ستجد قسماً مخصصاً باسم **«السيرفر والدومين و SSL»** يتيح لك إدارة كل ما يتعلق بالسيرفر بصرياً بدون الحاجة لفتح SSH:

1. **ربط الدومين بدلاً من الـ IP**:
   - عرض عنوان الـ IPv4 و IPv6 العام للسيرفر مع زر نسخ فوري لإضافة سجل `A Record` في لوحة تحكم الدومين.
   - **أداة فحص الـ DNS المدمجة**: تتحقق قبل الإصدار من أن الدومين يشير بالفعل إلى IP السيرفر (وتنبّهك في حال تفعيل Cloudflare Proxy).
   - توليد وتطبيق ملف إعداد **Nginx Reverse Proxy** تلقائياً مع اختبار `nginx -t` واسترجاع تلقائي (Auto-Rollback) في حال وجود أي خطأ.
   - تحديث روابط البث المولّدة تلقائياً لتستخدم الدومين و `HTTPS` وتجهيز كود `.env` جاهز للنسخ لمنصة Laravel.
2. **إصدار وإدارة شهادات SSL المجانية (Let's Encrypt / Certbot)**:
   - إصدار شهادة SSL وتفعيل **HTTPS + HTTP/2 + TLS 1.2/1.3** بضغطة زر واحدة.
   - خيارات: إجبار التحويل `HTTP → HTTPS (301)`، تضمين نطاق `www`، تفعيل `HSTS`، وحظر الوصول المباشر عبر الـ IP.
   - عدّاد حي للأيام المتبقية في صلاحية الشهادة، وتجديد تلقائي دوري + زر تجديد يدوي فوري.
3. **أدوات إدارة Ubuntu (Nginx, UFW, Systemd)**:
   - فحص وإعادة تحميل وإعادة تشغيل Nginx وعرض سجل الأخطاء ومعاينة/نسخ ملف الإعداد مباشرة.
   - تأمين الجدار الناري **UFW** وفتح المنافذ الأساسية `(22, 80, 443)` أو إغلاق المنفذ المباشر `(8000)` لإجبار كل الاتصالات على المرور عبر HTTPS فقط.
   - عرض حالة خدمة `yt-dlp-api.service` وسجلات `journalctl` الحية.

---

## 📂 هيكل المشروع (Project Structure)

```text
├── install.sh             # سكربت التثبيت التلقائي بسطر واحد على سيرفرات Ubuntu/Debian
├── main.py                # خادم FastAPI، نقاط النهاية، توحيد الطلبات (SingleFlight)، ولوحة التحكم
├── server_manager.py      # إدارة سيرفر Ubuntu، ربط الدومين، Nginx، شهادات SSL، UFW و Systemd
├── stream_service.py      # محرك البث المقسم 10MB Chunks، حماية SSRF، ودمج FFmpeg اللحظي
├── health_monitor.py      # مركز مراقبة صحة وتشخيص كافة مكونات النظام والموارد الحية
├── updater_service.py     # خدمة التحديث التلقائي الدوري لـ yt-dlp وتنظيف قاعدة البيانات
├── youtube_service.py     # محرك الاستخراج المتعدد المراحل وحل التحديات البرمجية
├── cookie_manager.py      # مدير الكوكيز الذكي وتدوير الحسابات المتعددة (Cookie Pool)
├── google_auth_service.py # متصفح Playwright التفاعلي عن بُعد وتوليد PO Token تلقائياً
├── security_manager.py    # جدار حماية الدومينات، مفاتيح API، وإشعارات Telegram/Webhook
├── stats_manager.py       # محرك إحصائيات الاستخراج (SQLite WAL) مع التنظيف التلقائي
├── static/
│   ├── dashboard.html     # واجهة التحكم التفاعلية ومركز المراقبة الشامل
│   └── js/server.js       # واجهة إدارة السيرفر والدومين و SSL و Nginx و UFW
├── requirements.txt       # مكتبات بايثون المطلوبة
├── Dockerfile             # ملف تشغيل الحاوية لـ Railway / Docker (يشمل ffmpeg و Deno و Node 20 LTS)
└── railway.json           # إعدادات النشر على منصة Railway
```

---

## ✨ أبرز المميزات والتحسينات المعمارية

1. **تعدد استراتيجيات الاستخراج (5-Stage Smart Fallback)**:
   - يجرب الكوكيز النشطة (مع تدوير تلقائي من مسبح الكوكيز `Cookie Pool`)، ثم يتراجع تلقائياً إلى `tv_downgraded`، ثم `android_vr`، ثم `web_embedded`، ثم وضع الزائر القياسي بدون أي تأخير مصطنع.
2. **توحيد الطلبات المتزامنة (SingleFlight Request Deduplication)**:
   - إذا طلب عشرات الطلاب نفس الفيديو في نفس الثانية، يقوم السيرفر باستخراجه مرة واحدة فقط من يوتيوب ويوزع النتيجة على جميع الطلبات المتزامنة في أجزاء من الثانية.
3. **محرك البث السريع المحمي (`/api/stream` & `/api/stream/mux`)**:
   - تقطيع الطلبات إلى شرائح `10MB` لتجاوز خنق السرعة (`Throttling`) مع إعادة استخدام اتصالات الشبكة (`Connection Pooling`) وحماية صارمة ضد ثغرات `SSRF`.
   - دعم دمج مسارات الفيديو عالية الدقة (`1080p / 4K`) مع الصوت لحظياً عبر `/api/stream/mux` باستخدام `FFmpeg` بدون استهلاك مساحة تخزين.
4. **مسبح وتدوير الكوكيز (Multi-Account Cookie Pool)**:
   - إمكانية إضافة عدة حسابات كوكيز والتبديل التلقائي بينها عند انتهاء أو حظر أحد الحسابات.
5. **استخراج تلقائي لـ `PO Token` و `Visitor Data` + تنبيهات Telegram**:
   - توليد `visitor_data` و `po_token` تلقائياً عبر متصفح Chromium المدمج، مع إرسال تنبيهات فورية عبر Telegram أو Webhook عند اقتراب انتهاء الكوكيز.
6. **دعم التخزين الدائم (`DATA_DIR`)**:
   - إمكانية تحديد متغير البيئة `DATA_DIR=/data` لربطه بـ Railway Volume أو مجلد `/opt/yt-dlp-api/data` على Ubuntu لضمان عدم ضياع الكوكيز أو إعدادات السيرفر أو الإحصائيات عند إعادة النشر.

---

## 💻 طريقة التشغيل محلياً (Local Setup)

1. إنشاء وتفعيل البيئة الافتراضية:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\activate
   ```
2. تثبيت المتطلبات:
   ```bash
   pip install -r requirements.txt
   ```
3. تشغيل السيرفر:
   ```bash
   uvicorn main:app --reload --port 8000
   ```
4. فتح لوحة التحكم:
   - لوحة التحكم الشاملة: `http://127.0.0.1:8000/dashboard`
   - توثيق Swagger التفاعلي: `http://127.0.0.1:8000/docs`
