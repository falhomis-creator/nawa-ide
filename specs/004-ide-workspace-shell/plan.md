# خطة 004 — هيكل مساحة العمل

المواصفة: [`spec.md`](spec.md) · المهام: [`tasks.md`](tasks.md)

## 1. المبادئ

1. **إعادة استعمال الحراس لا إعادة كتابتها:** كل مسار يمر على `ProjectTools.resolve` / `resolve_write` و `is_sensitive` القائمة. `workspace/` تضيف ما ليس موجوداً (الشجرة، التعارض، البحث المنظَّم، Git المنظَّم، PTY) فقط.
2. **حزمة طرفية:** `workspace/` لا تعرف المحادثات ولا الوكيل. ما يحتاجه الوكيل منها (`@terminal`) يُحقن في `server.py`.
3. **نقل لا يفرض اعتماداً:** مدير الطرفية لا يعرف HTTP؛ النقلان (WebSocket و SSE) غلافان رفيعان في `routes.py`.
4. **الخلفية أولاً:** الجولة 1 تسلّم كل الواجهات البرمجية مختبرةً، فتُبنى واجهة React في الجولة 2 فوق عقد ثابت.
5. **بجانب القائم:** لا ملف في `static/` يتغير سلوكه؛ التغيير الوحيد فيه تفعيل `</>` (الجولة 2).

## 2. هيكل الحزم

```
workspace/
  __init__.py      وصف الحزمة و class Workspace (يجمع الأجزاء على قائمة جذور واحدة)
  roots.py         WorkspaceError · Roots (الجذور المسموحة، resolve، tools، حارس الحلقة)
  files.py         tree · read · write (تعارض، ذرّي) · create · rename · delete
  search.py        محرّك rg ومحرّك قياسي بشكل واحد، والحدود
  git.py           status · diff · log · branches · stage · unstage · discard · commit
  terminal.py      Session (PTY) · Manager (الحدود، المخزن الحلقي، الاشتراك، الكنس) · نص الإشارة
  guard.py         فحص نطاق websocket · مخزن التذاكر
  routes.py        /api/workspace/* · WebSocket و SSE للطرفية · (الجولة 2) /ide/
web/               (الجولة 2) Vite + React + TypeScript ← web/dist/
tests/
  test_workspace.py   الجذور، الملفات، البحث، Git، المسارات
  test_terminal.py    PTY، المدير، الحراسة، النقلان، @terminal
```

معدَّل: `project_tools.py` (معامل `on_output`، إضافة بحتة) · `agent/mentions.py` (النوع `terminal`) · `agent/speckit_run.py` و `agent/routes.py` (بث التحقق) · `server.py` (تركيب المسارات، حقن مصدر الطرفية، فحص نطاق `websocket` في الحارس) · `requirements.txt` و `start.sh` (مكتبة WebSocket، خطوة غير قاتلة) · `tests/run_tests.sh`.

### أثر الحجم المتوقع

- `chat_module.py`: بلا تغيير متوقع (2,488).
- `server.py`: +10 إلى +15 سطراً (تركيب، حقن، فرع `websocket` في الحارس).
- `project_tools.py`: +10 أسطر تقريباً.

## 3. نقاط الربط (الأغلفة الرفيعة)

```python
# server.py
from workspace import routes as workspace_routes
_ws_router = workspace_routes.build_router(roots=<قائمة Spec-Kit نفسها>, loop_running=<الفحص القائم>, port=PORT,
                                           reap=not os.environ.get("CLAUDE_HUB_DATA"))
app.include_router(_ws_router)
_chat_router.chat.mentions.terminals = _ws_router.workspace.terminals      # @terminal: حقن، لا استيراد
```

`LocalGuard.__call__` يكسب فرعاً لنطاق `websocket`: `Host` محلي و `Origin` حاضر ومن أصول اللوحة، وإلا `websocket.close` قبل القبول (يراه العميل `403`).

قائمة الجذور: دالة واحدة في `server.py` تعيد المشاريع المسجلة ثم مجلدات المحادثة، تُمرَّر لـ `agent_routes` و `workspace_routes` معاً (اليوم تُبنى داخل `agent/routes.py::sk_roots`؛ تبقى هناك، و `workspace` تأخذ نسختها من `server.py` بالمصدرين نفسيهما).

## 4. تصميم الركيزة 1

### 4.1 الجذور والملفات — المهمة 1

- `Roots(provider, loop_running)`: `allowed()` بمنطق `SpecKit.allowed` (مسار حقيقي، بلا تكرار، بلا `/`)؛ `resolve(root)` ⇒ `404` لغير المسموح؛ `tools(root)` ⇒ `ProjectTools`؛ `writable(r)` ⇒ `409` إن عملت الحلقة.
- `tree(root, path)`: `os.scandir` لمستوى واحد، بلا اتباع روابط. لكل مدخل: `name`، `path`، `type` (`dir` / `file` / `link`)، `size`، `mtime`، `locked` (`is_sensitive`)، `noisy` (مجلد ضجيج: يُسرد مطويّاً، وفتحه طلب صريح لمستواه وحده)، `ignored`. التجاهل بنداء واحد `git check-ignore --stdin -z` لمداخل المستوى (داخل مستودع فقط، بمهلة قصيرة؛ فشله ⇒ بلا أعلام). الترتيب: المجلدات ثم الملفات، أبجدياً بلا حساسية حالة. سقف 2,000 مدخل مع `truncated`.
- `read(root, path)`: `resolve(kind="file")`؛ حجم > 2MB أو بايت صفري في أول 8KB أو فشل UTF-8 ⇒ `{"editable": false, "reason": …}` بلا محتوى. وإلا `content`، `sha` (لبايتات الملف كما على القرص)، `mtime_ns`، `size`، `eol` (`lf` / `crlf` / `mixed`)، `mode`.
- `write(root, path, content, expect_sha, create, force)`: `resolve_write`؛ ملف قائم ⇒ يجب أن تطابق `expect_sha` بصمة القرص (أو `force`)، وإلا `409` مع `detail = {"conflict": true, "sha": …, "mtime_ns": …}`. الكتابة: ملف مؤقت في المجلد نفسه، `fsync`، `os.replace`، مع نسخ الأذونات. نهاية السطر: المحتوى يُكتب كما أُرسل (المحرر يحافظ عليها). حد 2MB.
- `create(root, path, kind)` · `rename(root, src, dst)` (كلا الطرفين عبر `resolve_write`؛ الهدف القائم ⇒ `409`) · `delete(root, path, recursive, confirm)` (بلا اتباع روابط؛ مجلد يحوي ملفاً حساساً أو `.git` ⇒ رفض).

### 4.2 البحث — المهمة 2

- مدخل واحد `search(root, query, regex, case, word, include, exclude, context, limit)` ⇒ `{"engine", "files": [{"path", "matches": [{"line", "col", "text", "ranges", "before", "after"}]}], "total", "truncated", "elapsed_ms"}`.
- `rg`: `rg --json --line-number --column --max-columns … --max-filesize 5M [-F] [-i|-s] [-w] [-C n] [-g …] -- <query> .` بـ argv، في الجذر، ببيئة Git النظيفة؛ القراءة سطراً سطراً مع قطع عند الحد أو المهلة (قتل مجموعة العمليات).
- القياسي: تعداد الملفات بـ `git ls-files -co --exclude-standard -z` داخل مستودع، أو مشي يتخطى مجلدات الضجيج؛ ترشيح بالأنماط (`fnmatch` على المسار النسبي)، تخطي الثنائي والأكبر من 5MB؛ تعبير `re` مترجَم مرة (نص حرفي ⇒ `re.escape`).
- في المحرّكين: كل مسار نتيجة يمر على `is_sensitive` قبل إدراجه؛ السطر يُقص عند 400 محرف مع إزاحة المواضع.

### 4.3 Git — المهمة 3

- المنفّذ: `tools.git_cmd()` ثم `[git, "-C", root, "-c", "core.quotepath=off", …]` بـ `subprocess.run` (argv، مهلة 30 ثانية للقراءة و 120 للالتزام، بيئة `_git_env`). لا صدفة.
- `status`: `git status --porcelain=v2 --branch -z` ⇒ `{"branch", "upstream", "ahead", "behind", "detached", "staged": […], "unstaged": […], "untracked": […], "conflicted": […]}`؛ كل مدخل `{"path", "status", "old_path"?}`. خارج مستودع ⇒ `{"repo": false}`.
- `diff(path, staged)`: النص الموحّد (مقصوص عند 400KB)، و `old` / `new` (حتى 2MB لكل طرف): المرحلي = `HEAD:path` مقابل `:path`، العامل = `:path` مقابل القرص. الحساس يرفض.
- `log(n ≤ 200, path?)` بصيغة مفصولة بـ `\x1f` · `branches` من `for-each-ref`.
- `stage(paths)` = `git add -- <paths>` · `unstage(paths)` = `git restore --staged -- <paths>` (مستودع بلا التزام: `git rm --cached`) · `discard(paths, confirm, untracked)` = `git restore --worktree -- <paths>` للمتتبَّع، وحذف غير المتتبَّع عبر `files.delete` بطلب صريح · `commit(message)` = `git commit -m <message>` (رسالة 1 إلى 5,000 محرف، ومرحلي غير فارغ).
- كل مسار كتابة يمر على `resolve_write` أولاً، و `--literal-pathspecs` يمنع تفسير المسار نمطاً.

### 4.4 الطرفية — المهمة 4

- `Session`: `pty.openpty()` ⇒ `Popen([python, "-I", "-S", "-c", TRAMPOLINE, shell, "-l"], stdin/stdout/stderr = slave, start_new_session=True, close_fds=True, cwd=root, env=scrubbed)`. القفّاز ينفّذ `TIOCSCTTY` على الواصف 0 ثم `os.execvp`. خيط قارئ واحد للجلسة يقرأ الواصف الرئيس ويغذّي المخزن الحلقي (`deque` من البايتات بسقف إجمالي) والمشتركين.
- `Manager`: `create(root, cols, rows, title)` · `list()` · `get(id)` · `write(id, data)` · `resize(id, cols, rows)` (`TIOCSWINSZ`) · `signal(id, name)` (لمجموعة عمليات الواجهة عبر `tcgetpgrp` ثم مجموعة الجلسة) · `close(id)` (`HUP` ثم `KILL` بعد مهلة) · `subscribe(id, callback) ⇒ (snapshot, unsubscribe)` · `sweep(now)` (الخمول والمنتهية) · `close_all()` عند الخروج.
- النقلان في `routes.py`: WebSocket (`accept` بعد `guard.check`، لقطة المخزن أولاً، مخرج بإطارات ثنائية، تحكم JSON نصي: `input` / `resize` / `signal`، وإطار ثنائي من العميل = إدخال). SSE: `GET …/stream` بأحداث `snapshot` / `output` (base64) / `exit`، مع `POST …/input|resize|signal`.
- `guard.py`: `Tickets` (قاموس `رمز ⇒ (جلسة، انتهاء)` بقفل؛ `issue` و `redeem` بمقارنة ثابتة الزمن وحذف عند أول استعمال) · `check_ws(scope, port, tickets, session_id)` ⇒ سبب الرفض أو `None`.
- كما نُفّذ: كل مسارات `/api/workspace/*` تحمل الاعتماد `only_local` (عميل محلي فقط، ولو رُبط الخادم على واجهة الشبكة). بث SSE يطلب التذكرة نفسها (`EventSource` لا يرسل ترويسات)، و `GET …/buffer` يطلب `X-Claude-Hub`. التذكرة تُستهلك آخر الفحوص فلا يحرقها طلب رُفض لأصله. الإغلاق يقتل كل عمليات جلسة الطرفية (من `/proc` بمعرّف الجلسة) لا مجموعة الصدفة وحدها.
- نص الإشارة: `Manager.mention(value, root, lines)` ⇒ `{"id", "title", "text", "lines", "truncated", "selection": bool}`؛ تنظيف ANSI/OSC بتعبير نمطي، معالجة `\r` و `\b` تقريبياً، وحجب أشكال المفاتيح المعروفة.

### 4.5 `@terminal` وبث التحقق — المهمة 5

- `agent/mentions.py`: `KINDS` يكسب `terminal`؛ المحلّل يقبل `@terminal` و `@terminal:<قيمة>`؛ الحل عبر `self.terminals` (مصدر محقون، `None` ⇒ بند خطأ «الطرفية غير متاحة»). لا يحتاج جذراً. الاقتراحات: قائمة الجلسات الحية.
- `ProjectTools.run_command(command, timeout, on_output=None)`: القارئ الداخلي ينادي `on_output(نص)` بمفكّك UTF-8 تزايدي (بعد نزع علامة PID).
- `agent/speckit_run.py`: `_verify_prepare(body)` (الفحوص القائمة كما هي) يستعمله `verify` و `verify_start`؛ `VerifyJob` (أحداث، إشارة إيقاف، نتيجة) في سجل محدود (آخر 20) · `verify_start` ⇒ `{"job"}` · `verify_events(job, after)` · `verify_stop(job)`.
- المسارات: `POST /api/speckit/verify/start` · `GET /api/speckit/verify/{job}/stream` (SSE: `output` ثم `done` بالنتيجة) · `POST /api/speckit/verify/{job}/stop`.

- كما نُفّذ (المهمة 5): نص الإشارة في وحدة خالصة `workspace/termtext.py`؛ المدير يكشف `mention` و `suggestions` و `select` (المسار `POST …/terminals/{id}/selection`). `static/context.js` كسب النوع `terminal` لأن عقد الواجهة يطابق أنواع الخادم. سجل مهام التحقق يحفظ آخر 20 مهمة، وبثّ كل مهمة بسقف 2 مليون محرف؛ نتيجة الإيقاف بمفاتيح المسار المتزامن نفسها ومعها `stopped`.

## 5. تصميم الركيزة 2 (الجولة 2)

- `web/`: `package.json` · `vite.config.ts` (`base: "/ide/"`، وكيل تطوير إلى اللوحة) · `src/main.tsx` · `src/app/` (التخطيط والحالة) · `src/panels/` (Tree · Search · Git · Terminal) · `src/editor/` (Monaco، التبويبات، الفروق، `Ctrl+K`) · `src/api/` (عميل واحد يضيف `X-Claude-Hub`) · `src/i18n/{ar,en}.ts` · `src/theme/tokens.css` (الرموز نفسها).
- Monaco من الحزمة مع عمّاله عبر Vite (`?worker`)؛ لا CDN. تقسيم الحزم: المحرر والطرفية تُحمَّلان عند الحاجة.
- الخدمة: `workspace/routes.py` يخدم `web/dist/` على `/ide/` (ملفات ثابتة بمسارات مطهَّرة، و `index.html` لأي مسار داخلي)، أو صفحة إرشاد إن غاب البناء.
- السمة والاتجاه واللغة من `localStorage` بالمفاتيح القائمة (`nawa.theme`، `nawa.dir`) ومفتاح جديد `nawa.lang`.
- `</>` في `static/chat.js`: يصير رابطاً إلى `/ide/` (مع الجذر الحالي)؛ يُحدَّث عقده في `test_ui.py` و `smoke.js`.

**كما بُني (الجولة 2):**

- الاعتماديات مثبَّتة: `react` / `react-dom` 19.3.1 · `monaco-editor` 0.52.2 · `@xterm/xterm` 6.0.0 · `@xterm/addon-fit` 0.11.0 · `vite` 7.3.1 · `typescript` 5.9.3. JSX عبر esbuild (`react-jsx`) بلا إضافة React. الخدمة الثابتة في وحدة مستقلة `workspace/webui.py`، ومساراها `/ide` و `/ide/{path}` في `routes.py`.
- الحالة: مخزن خارجي صغير (`src/app/store.ts` مع `useSyncExternalStore`) بلا مكتبة. المناطق في `src/app/registry.tsx` كلها `lazy`: الحزمة الأولى ≈ 258 KB (82 KB مضغوطة)، Monaco ≈ 3.3 MB يُجلب عند أول تبويب، الطرفية ≈ 337 KB عند فتح الدرج. البناء كله ≈ 5.2 MB.
- المحرر: نسخة Monaco واحدة لكل تبويبات الملفات (تبديل النموذج وحفظ حالة العرض)؛ `buffers.ts` يحمل بصمة كل ملف ويرسلها عند الحفظ؛ التعارض ⇒ نافذة «مقارنة · إعادة التحميل · الكتابة فوقه»، والمقارنة تبويب فرق يبقى فيه نصّ المالك قابلاً للتحرير.
- محرر الفروق لثلاثة مصادر: Git (`/api/workspace/git/diff` بطرفيه)، نقاط الاسترجاع (`GET /api/agent/checkpoints/{id}/diff?contents=1` — خيار جديد يضيف الطرفين نصاً)، والتعارض.
- الطرفية: تذكرة لكل اتصال، WebSocket أولاً، وبديل SSE + `POST` إن غاب أو فشلت الترقية؛ إعادة الاتصال تعيد الرسم من مخزن الجلسة؛ عروض الدرج تبقى مركَّبة بعد فتحها فلا يقطع إخفاؤها جلسة ولا تحققاً جارياً.
- «أرسل إلى المحادثة»: يودع التحديد (`…/selection`) ثم يفتح `/?compose=@terminal:<id>[:sel]`؛ الواجهة القائمة تضع النص في مربع الرسالة دون إرساله (`HubChat.compose` و `NawaNav.compose`) وتنظّف العنوان.
- لوحة التحقق: تختار المواصفة والمهمة وأمرها من `tasks.md` كما يقرؤه الخادم (لا حقل أمر حر)، وتبثّ `…/verify/start|stream|stop`.
- التثبيت على رابط بطيء: القفل حُلّ من `registry/<name>/<version>`، والأرشيفات نُزّلت بـ `curl` قابل للاستئناف مع فحص `sha512` ثم `npm cache add` و `npm ci --offline`؛ `bin/build_ide.sh` يستعمل `npm ci --prefer-offline --ignore-scripts` مع `--dns-result-order=ipv4first`.

## 6. تصميم `Ctrl+K` (الجولة 3)

- `agent/inline_edit.py`: `propose(chat, body)` ⇒ بث نص البديل: تعليمة نظام ثابتة («أعد النص البديل وحده»)، والتحديد مع سياق محدود قبله وبعده، عبر محوّل الحساب المختار بلا أدوات (المسار الذي يستعمله ملخِّص الضغط). `apply(chat, body)`: يتحقق أن بصمة الملف لم تتغير، يلتقط نقطة استرجاع عبر `checkpoints.Store`، ثم يكتب عبر `ProjectTools`.

**كما بُني (الجولة 3):**

- المساران: `POST /api/agent/inline-edit` (بث SSE: `start` ثم `delta {text}` ثم `done {replacement, start_line, end_line, sha}` أو `error`) و `POST /api/agent/inline-edit/apply` (`{root, path, expect_sha, start_line, end_line, replacement}` ⇒ `{sha, content, checkpoint_id}`). كلاهما خلف `LocalGuard` (`X-Claude-Hub`).
- التحديد أسطر كاملة (السطر تحت المؤشر إن لم يُحدَّد شيء)، بعدّ المحرر للأسطر (`\r\n` و `\r` و `\n` فقط). الحدود: تعليمة 2,000 محرف · تحديد 400 سطر أو 24,000 محرف · سياق 60 سطراً (6,000 محرف) قبله وبعده · ملف حتى 2MB.
- `prepare` يفحص كل شيء قبل أي نداء لمزوّد: الجذر من قائمة Spec-Kit نفسها، حلقة handoff (`409`)، `ProjectTools.resolve_write` (خارج الجذر، الروابط الرمزية، `.git/`، الملفات الحساسة ⇒ `403`)، البصمة (`409`)، ثم الحساب والموديل كما يختارهما دور جديد في المحادثة. رفض الحراس خطأ HTTP عادي قبل بدء البث.
- النداء واحد بلا أدوات: Claude CLI عبر المسار ذي النداء الواحد (`--tools ""`، يعيد الرد دفعة واحدة)، Anthropic API عبر `messages.stream`، والباقون عبر `adapter.stream` بلا `tools`. سياج Markdown الذي يلف الرد يُنزع (ولا يُبث سطره الأول أصلاً). قطع الاتصال أو «رفض» يلغي نداء المزوّد.
- `apply`: الحراس والبصمة ⇒ توليد جارٍ على المجلد (`409`) ⇒ `checkpoints.Store.manual` ⇒ `ProjectTools.apply` (يعيد فحص المسار والبصمة لحظة الكتابة) ⇒ `seal`. فشل النقطة يمنع الكتابة، وفشل الكتابة يحذف النقطة الفارغة. نهايات أسطر الملف (`CRLF`) وسطره الأخير بلا نهاية تبقى كما كانت.
- الواجهة (`web/src/editor/InlineEdit.tsx`): `Ctrl+K` يفتح مربّع التعليمة في منطقة عرض فوق التحديد، والمحرر للقراءة فقط ما دام مفتوحاً. أثناء البث: الأسطر المحددة ملوّنة والنص الوارد تحتها؛ عند الاكتمال: فرق أسطر (LCS) يلوّن ما يُحذف ويضع ما يُضاف تحته. «قبول» يطلب `apply` ثم يأخذ المحرر ما كتبه الخادم وبصمته (عبر مكدّس التراجع)، و«رفض» / `Esc` يزيل المعاينة فقط. الملف غير المحفوظ يُحفظ أولاً بالحفظ المفحوص نفسه.
- المسارات في `agent/routes.py`: `POST /api/agent/inline-edit` (SSE) · `POST /api/agent/inline-edit/apply`.
- **التقسية (المهمة 10):** في `tests/test_e2e.py` صنف أساس واحد `IdeBase` يركّب مسارات `workspace/` و `agent/` في تطبيق واحد على مستودع Git مؤقت (كما يفعل `server.py`، مع حقن `@terminal`)، وعليه `WorkspaceJourney` (ملف واحد: فتح ← حفظ بالبصمة ← بحث ← ترحيل والتزام ← طرفية تعرضه ← `@terminal` في دور ← `Ctrl+K` ← نقطة ← استرجاع) و `SecurityMatrix` (ثمانية مسارات عدائية × أربعة عشر مساراً، حارس اللوحة على كل مسارات IDE معدودة آلياً من `server.app`، التذاكر، حراس Git وحلقة handoff). الطرفيات في الاختبارات عمليات Python صغيرة، والحمولات كلها غير مؤذية حتى لو قُبلت.
- **فحص البناء:** `test_workspace.IdeBuild` يخدم `web/dist` الحقيقي ملفاً ملفاً قراءةً فقط (النوع، التخزين، البصمة في الاسم، لا قطعة مطلوبة وغير مبنية، لا مسار من القرص ولا خرائط مصدر، وميزانية حجم). `test_ui.IdeBuildCheck` يشغّل `tsc --noEmit` من `web/node_modules` مباشرة (لا `npm`، فلا شبكة) ويتأكد أن الحزمة تحوي كل مفاتيح القاموسين. كلها تُتخطّى حيث لا بناء أو لا حزم.
- **الحدود:** `Boundaries` يفحص أحجام `workspace/` و `agent/inline_edit.py` (حتى 600 سطر للملف) وملفات `web/src` (حتى 450)، وأن `server.py` يركّب فقط (خمسة أسطر تذكر `workspace`)، وأن البناء والحزم خارج Git، وقاعدة ثابتة: لا اختبار يستورد `server` قبل ضبط مجلد البيانات المؤقت (صنف من `ChatBase` أو نداء `chat_env()` قبله).
- **الرسائل باللغتين:** عقد واحد في `test_ui.IdeShell`: لا مفتاح بلا استعمال، لا قيمة فارغة، المتغيرات نفسها في اللغتين، ولكل لوحة حالتها الفارغة ورسالة تعذّر الاتصال. رسائل الخادم عربية (B-17).

## 7. استراتيجية الاختبار (offline فقط)

- **`tests/test_workspace.py`:** مشروع مؤقت (ومستودع Git مؤقت حيث يلزم)، تطبيق FastAPI مستقل بالمسارات، ونداءات ASGI مباشرة. مصفوفة المسارات (عبور، مطلق، رابط رمزي، حساس، `.git`) على كل مسار ملفات و Git. المحرّكان على المشروع نفسه (`rg` يُتخطّى اختباره إن غاب، والبديل يُختبر دائماً، ومحرّك `rg` يُختبر أيضاً بسكربت وهمي يخرج JSON).
- **`tests/test_terminal.py`:** جلسات PTY تشغّل `python -u -c …` لا صدفة المالك (argv يُحقن في المدير للاختبار؛ المسارات لا تقبل argv من العميل). الحراسة بنطاقات ASGI مصنوعة يدوياً (`websocket` و `http`)، فلا تلزم مكتبة WebSocket؛ واختبار واحد من طرف إلى طرف على خادم uvicorn محلي بمنفذ عشوائي يُتخطّى إن غابت المكتبة.
- **`tests/test_context.py`:** `@terminal` على المزوّدين الأربعة بمصدر وهمي وبمدير حقيقي.
- **`tests/test_speckit.py`:** بث التحقق بعملية Python حقيقية (استبدال `command_argv`)، الإيقاف، وتطابق النتيجة مع المسار القائم.
- **`tests/test_ui.py` و `test_e2e.py`:** تركيب المسارات خلف الحارس، فرع `websocket` في الحارس، الحدود واتجاه الاعتماد، وربط الطقوم.
- البوابة الكاملة مرة واحدة تسلسلياً عند نهاية كل جولة.

## 8. تسلسل المهام والجولات

| الجولة | المهام | المخرج |
|---|---|---|
| 1 | 1 ← 2 ← 3 ← 4 ← 5 | كل واجهات `workspace/` و `@terminal` وبث التحقق، مختبرة |
| 2 | 6 ← 7 ← 8 | هيكل React على `/ide/` باللوحات والمحرر والطرفية |
| 3 | 9 ← 10 | `Ctrl+K`، التقسية، التكامل، الإغلاق |

## 9. المخاطر والتخفيف

| الخطر | التخفيف |
|---|---|
| مسار WebSocket يفتح الطرفية لصفحة ويب | طبقتا OD-004.10؛ `Origin` إلزامي لا اختياري؛ مصفوفة رفض في الاختبارات |
| عمليات PTY يتيمة بعد إغلاق الخادم أو التبويب | مجموعة عمليات لكل جلسة، `close_all` عند الخروج، كنس الخمول، وقتل بعد مهلة |
| `fork` داخل خادم متعدد الخيوط | لا `fork` من بايثون: `Popen` وقفّاز `exec` |
| غياب مكتبة WebSocket عند المالك | بديل SSE على المدير نفسه؛ خطوة التثبيت غير قاتلة |
| غياب `rg` | البديل القياسي بالشكل نفسه وباختبار تطابق |
| حجم Monaco وزمن البناء، وتعذّر `npm` | تحميل كسول وتقسيم الحزم؛ صفحة إرشاد إن غاب البناء؛ البناء خارج البوابة الإلزامية ويُفحص حين تتوفر `node_modules` |
| حذف أو `discard` بالخطأ | تأكيد صريح في العقد نفسه (`confirm: true`)، لا في الواجهة وحدها |
| تضخم `server.py` | تركيب وحقن وفرع حارس فقط؛ السقف يُفحص في `test_e2e.py` |
