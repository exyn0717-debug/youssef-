# Deployment — ENG YOUSSEF 3.0

## النشر على GitHub Pages — **منشور** (2026-11-03)

- الرابط: **https://exyn0717-debug.github.io/youssef-/**
- واجهة المحاضرة: `lecture.html?lecture=esd217-concept`،
  واختبار مراجعة العربية: `lecture.html?lecture=arb112-review`،
  والملف الأصلي: `content/library/arb112-review.html`.
- `has_pages: true`، و`build_type: workflow`، وآخر تشغيل لسير العمل `✓ success`
  («Configure Pages → Upload static site → Deploy → Reported success!»).
- **إعداد مطلوب مرة واحدة من صاحب المستودع (تم):** في
  https://github.com/exyn0717-debug/youssef-/settings/pages اختر
  **Build and deployment → Source: `GitHub Actions`**. إنشاء موقع Pages يحتاج صلاحية
  Admin ولا يملكها توكن التكامل ولا `GITHUB_TOKEN`، فلا تستخدم `enablement: true`
  في `configure-pages` (يفشل دائمًا بـ `Resource not accessible by integration`).
- سير العمل `.github/workflows/pages.yml` يعمل عند كل push إلى
  `main` أو يدويًا (`workflow_dispatch`)، ويرفع مجلد المستودع كاملًا
  كصفحات ثابتة عبر `upload-pages-artifact` + `deploy-pages`. إن لم يكن Pages مُفعّلًا،
  يتخطى النشر ويكتب رسالة واضحة بدل أن يفشل.
- السير لا يصرّح بـ `environment: github-pages`: سياسة الفروع الافتراضية لتلك البيئة تسمح
  بـ `main` فقط، ولا يملك توكن التكامل صلاحية تعديلها. النشر يتم مباشرة عبر
  `actions/deploy-pages` بصلاحية `pages: write`، فينشر الفرع الحالي بلا بوابة إضافية.
- الملف `.nojekyll` يمنع معالجة Jekyll، فتُقدَّم ملفات `content/` و`vendor/` و`assets/` كما هي.
- كل المسارات نسبية، فالموقع يعمل تحت `/youssef-/` بدون تعديل. النسخة الثابتة لا تحتاج
  خادم Python: الحسابات والمزامنة معطّلة تلقائيًا (`__STATIC_WEB__`)، والمساعد يعمل بمفتاح الطالب من متصفحه.
- ملاحظة CDN: قد يبقى الرد القديم `There isn't a GitHub Pages site here` مخزّنًا مؤقتًا
  للمسار المجرّد `/youssef-/` لبضع دقائق بعد أول نشر؛ `/?v=1` أو `index.html?v=1` يعمل فورًا.
- **تم (2026-11-04):** صار `branches: [main]`، فأي push إلى `main` يعيد النشر تلقائيًا؛
  و`workflow_dispatch` من `main` يبقى متاحًا للتحديث اليدوي.

## نسخة الخادم مع Google OAuth (FastAPI)

هذا القسم يجهّز **نشر خادم منفصل**؛ لا يعني أن الخادم أصبح منشورًا. نسخة GitHub Pages الثابتة تبقى كما هي ولا تستطيع وحدها تنفيذ OAuth.

### ما الذي أضيف؟

- `app/main.py`: نقاط `/api/bootstrap` و`/api/student/*` والملفات والمحتوى.
- `app/auth.py`: تدفق Google OpenID Connect عبر Authlib، مع `state` و`nonce` وتحقق من البريد المؤكد.
- `app/db.py`: SQLite للتقدّم الخاص بكل مستخدم، مع `revision` لمنع overwrite عند تعارض المزامنة.
- الواجهة الحالية في `app.js` تستخدم زرًا حقيقيًا إلى `/api/auth/google` فقط عند تشغيل نسخة الخادم. نسخة `index.html` الثابتة لا تحصل على هذا الزر.
- ملف `data/method.sqlite3` ومفاتيح البيئة مستثنى من Git؛ لا تضع `GOOGLE_CLIENT_SECRET` أو `METHOD_SESSION_SECRET` في الكود.

### 1) إعداد Google Cloud Console

1. افتح [Google Cloud Console](https://console.cloud.google.com/) وأنشئ مشروعًا أو استخدم مشروعًا موجودًا.
2. في **APIs & Services → OAuth consent screen**، جهّز شاشة الموافقة وأضف scopes: `openid`, `email`, `profile`.
3. في **APIs & Services → Credentials → Create Credentials → OAuth client ID** اختر **Web application**.
4. أضف رابط Callback حرفيًا كما يأتي (بدون مسار زائد أو `?`):
   `https://study.example.com/api/auth/google/callback`
   استبدل `study.example.com` بنطاقك العام الفعلي.
5. انسخ Client ID وClient secret إلى بيئة الخادم فقط. لا ترسل السر إلى المتصفح ولا إلى المستودع.

### 2) متغيرات البيئة

انسخ `.env.example` إلى `.env` على الخادم وعدّل القيم. `run.py` يحمّل `.env` تلقائيًا، والمتغيرات المصدّرة لها الأولوية؛ ويمكن أيضًا استخدام `--env-file .env` مع Docker. الإنتاج يتطلب:

- `METHOD_ENV=production`
- `METHOD_PUBLIC_ORIGIN=https://نطاقك العام` (بدون مسار).
- `GOOGLE_REDIRECT_URI=https://نطاقك العام/api/auth/google/callback`.
- `GOOGLE_CLIENT_ID` و`GOOGLE_CLIENT_SECRET` من Google Console.
- `METHOD_SESSION_SECRET`: قيمة عشوائية طويلة وثابتة، على الأقل 32 حرفًا. أنشئها مثل:
  `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
- `METHOD_COOKIE_SECURE=1` و`METHOD_DATA_DIR=/srv/method-data` في Docker.
- إذا كان هناك reverse proxy، اضبط `METHOD_TRUSTED_PROXIES` على عنوانه وأن يمرر `X-Forwarded-Proto` و`Host`.

الخادم يرفض التشغيل في الإنتاج بدون مفتاح جلسة ثابت أو مع cookie غير آمن. الوضع `--dev` مخصص لاختبار HTTP المحلي فقط.

### 3) التشغيل المحلي والاختبار

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
export METHOD_ENV=development
export METHOD_SESSION_SECRET="$(python -c "import secrets; print(secrets.token_urlsafe(48))")"
export METHOD_DATA_DIR="$PWD/data"
python run.py --dev --host 0.0.0.0 --port 8000
```

لاختبار Google محليًا، سجّل رابط HTTPS عامًا في Google Console واستخدمه في `METHOD_PUBLIC_ORIGIN` و`GOOGLE_REDIRECT_URI`؛ لا تفترض أن رابط المعاينة المحلي مقبول لدى Google.

```bash
pytest -q
```

الاختبارات تستخدم مزوّد Google موحّدًا في الذاكرة؛ لا تحتاج بيانات حقيقية ولا تنشئ حسابًا فعليًا.

### 4) Docker والنشر

```bash
docker build -t eng-youssef .
docker run --env-file .env -p 8000:8000 \
  -v eng-youssef-data:/srv/method-data \
  eng-youssef
```

- انشر الصورة على مستضيف Docker يدعم HTTPS (مثل خادم VPS أو منصة container). GitHub Pages وحده لا يستضيف FastAPI.
- احتفظ بحجم `/srv/method-data` وخذ نسخًا احتياطية من `method.sqlite3`.
- بعد النشر افتح `/api/health` وتأكد أن `/api/bootstrap` يعيد `google_auth: true` و`password_auth: false`.
- جرّب الدخول من زر **متابعة بحساب Google** ثم تحقق من بقاء التقدّم بعد إعادة تحميل الصفحة وتسجيل الخروج/الدخول مرة أخرى.

### النسخة الثابتة

سير `.github/workflows/pages.yml` يستمر في نشر `index.html` و`app.js` وغيرها من الملفات الثابتة. لا حاجة إلى خادم Python لتصفح المحتوى والتدريب؛ الحسابات والمزامنة السحابية تتطلب النسخة الجديدة أعلاه.
