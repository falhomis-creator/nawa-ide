# الخطة التقنية — 002 محرك الوكيل الموحّد

المواصفة: [`spec.md`](spec.md) · المهام: [`tasks.md`](tasks.md)

## 1. المبادئ

1. **النقل قبل التغيير:** المهمة 1 نقل بحت. لا ميزة جديدة تُبنى قبل أن تنجح كل الاختبارات القائمة على الكود المنقول.
2. **اتجاه اعتماد واحد:**

   ```
   server.py ──► chat_module.py ──► agent/ ──► providers/ ──► (stdlib)
                                      └──────► project_tools.py
   ```
   `agent/` لا تعرف `chat_module` ولا `server`: ما تحتاجه منهما يصلها وسيطاً (`job`، دوال، إعدادات).
3. **`Job` يبقى في `chat_module.py`:** `agent/` تتعامل معه بالواجهة فقط (`emit`، `on_tool_result`، `cancel`، `perm` …).
4. **كل جديد إضافي:** حقول اختيارية، أحداث جديدة، مفاتيح جديدة في `meta`. لا يُعاد تسمية أو حذف شيء قائم.
5. **لا ترحيل قاعدة بيانات:** الوضع في `workspace_json`، ومرجع النقطة في `meta_json`، والنقاط ملفات تحت `data/`.

## 2. هيكل الحزمة

| الملف | المسؤولية | المصدر | المهمة |
|---|---|---|---|
| `agent/__init__.py` | وصف الحزمة وسطحها العام | جديد | 1 |
| `agent/approvals.py` | انتظار قرار المالك وحسمه، وثوابت `APPROVAL_*` | `Chat._await_approval` (L2186)، `approve_tool` (L2216) | 1 |
| `agent/executor.py` | `ProjectTools` للدور، تنفيذ استدعاءات جولة، تنسيق أدوات الكتابة، نصوص `TOOLS_NOTE*` | `_project_tools` (L2109)، `_exec_tool_calls` (L2117)، `_run_write_tool` (L2148) | 1 |
| `agent/loop.py` | حلقة الأدوات للمحوّلات | `providers/agent.py` (يُحذف) | 1 |
| `agent/anthropic_loop.py` | حلقة Anthropic Messages (الكاش، بصمة البادئة، إعادة توقيع التفكير) | `_run_api` (L1985)، `_api_round` (L2230) | 1 |
| `agent/cli_gate.py` | حارس Claude CLI: `can_use_tool` ⇒ خطة ⇒ موافقة | `_cli_plan` (L1869)، `_cli_permission` (L1916) | 1 |
| `agent/modes.py` | ملفات الأوضاع، `resolve()`، أدوات الوضع، التعليمة، أعلام CLI | جديد | 2 |
| `agent/checkpoints.py` | المخزن، الالتقاط، الختم، الفرق، الاسترجاع، الاحتفاظ | جديد | 3 |
| `providers/think_split.py` | آلة حالة خالصة لفصل `<think>` | جديد | 4 |
| `agent/speckit.py` | الاكتشاف، محلّل `tasks.md`، قراءة الوثائق، التقدّم | جديد | 5 |
| `agent/speckit_run.py` | تركيب السياق، بدء الدور، سطر النتيجة، التعليم، التحقق | جديد | 6 |
| `agent/turn_context.py` | خطّاف سياق الدور: نص ملحق لكل المزوّدين، وسوم في `meta` وحدث `start`، ومسارات محمية في الدور | جديد | 6 |
| `agent/routes.py` | `/api/agent/*` و `/api/speckit/*` و `/agent-ui.js` و `/speckit-ui.js` | جديد | 2، 3، 5، 6، 7 |

### أثر الحجم المتوقع على `chat_module.py`

| البند | الأسطر |
|---|---|
| الحالي | 2,837 |
| يخرج في المهمة 1 (`_run_api` 98 + `_api_round` 35 + تنفيذ الأدوات والموافقة 147 + حارس CLI 78 + ثوابت ≈20) | −378 |
| يعود كأغلفة رفيعة وإعادة تصدير | +60 تقريباً |
| **بعد المهمة 1** | **≈ 2,520 (الحد: ≤ 2,600)** |
| خطّافات المهام 2 و 3 و 6 (وضع، لقطة، `turn_context`) | ≤ +50 |
| **عند الإغلاق** | **≤ 2,650** |

### فخاخ معروفة في النقل (من الاختبارات القائمة)

- `tests/test_chat.py:1492` يضع `cm.APPROVAL_TIMEOUT_S = 0.4` وقت التشغيل ⇒ غلاف `Chat._await_approval` يمرّر `timeout=APPROVAL_TIMEOUT_S` من `chat_module` عند كل استدعاء.
- 8 اختبارات تستبدل `self.chat._client` بدالة بلا وسائط ⇒ `agent/anthropic_loop.py` يستلم العميل وسيطاً من `Chat._client_for(job)`.
- `tests/test_chat.py:1829` يستدعي `self.chat._cli_permission(job, req)` مباشرة ⇒ يبقى غلافاً بالتوقيع نفسه.
- `cm.APPROVAL_REJECTED`، `cm.READ_TOOLS`، `cm.EXEC_TOOLS`، `cm.message_cost`، `cm.Job` تبقى قابلة للاستيراد من `chat_module`.
- `tests/test_providers.py` يستبدل `ProjectTools.run_command` على الصنف ⇒ المنفّذ يستدعيها عبر الكائن، لا عبر مرجع محفوظ.

## 3. نقاط الربط (الأغلفة الرفيعة)

| الموضع في `chat_module.py` | ما يُضاف | المهمة |
|---|---|---|
| `_turn_opts` | `agent.modes.resolve(agent_mode, ws["permission"])` ⇒ الصلاحية الفعلية والملف؛ `job.agent_mode` | 2 |
| `_check_workspace` / `_workspace` | قبول `agent_mode` وحفظه في `workspace_json` | 2 |
| بناء تعليمة النظام (API والمحوّلات وملف سياق CLI) | إلحاق `profile.system_note` | 2 |
| `cli_argv` | `agent.modes.cli_flags(profile, perm)` بدل التفريع المحلي | 2 |
| `agent/executor.run_write_tool` قبل `tools.apply(plan)` | `checkpoints.before_write(job, tools, plan)` | 3 |
| `agent/cli_gate.permission` قبل `allow` لأدوات التعديل | `checkpoints.before_cli_edit(job, name, inp)` | 3 |
| `_finish` | `checkpoints.finalize(job)` ⇒ `meta["checkpoint"]` | 3 |
| `start_turn` | وسيط داخلي `turn_context` (ليس من جسم HTTP العام) يُلحق بسياق الدور ويُحفظ في `meta` رسالة المستخدم | 6 |
| `DEFAULT_SETTINGS` / `save_settings` | `agent_mode`، `checkpoints`، `checkpoint_keep`، `speckit_context_budget` | 2، 3، 6 |

`server.py`: سطرا استيراد + `app.include_router(agent_routes.build_router(...))`، مع تمرير `list_projects` و `loop_running` كدوال (قراءة فقط من `find_loop` / `loop_lock_held` القائمتين).

## 4. التخزين

لا تغيير في مخطط SQLite.

```
data/checkpoints/                       # gitignored مع data/
  <ws>/                                 # ws = sha256(realpath(root))[:16]
    workspace.json                      # {"root": "...", "created_at": "..."}
    index.json                          # قائمة مختصرة للنقاط (تُعاد كتابتها ذرّياً تحت قفل)
    cp/<id>.json                        # manifest
    blobs/<aa>/<sha256>                 # محتوى خام، معنون بمحتواه (بلا تكرار)، 0600
```

**Manifest**

```json
{
  "id": "cp_20261222T201501_ab12cd",
  "kind": "auto | pre-restore | manual",
  "status": "open | final",
  "root": "/mnt/c/project", "ws": "9f2c…",
  "conversation": "<uuid>", "message_id": "<asst id>",
  "agent_mode": "agent", "provider": "openai", "account": "openai:x", "model": "…",
  "created_at": "…", "finalized_at": "…",
  "label": "", "restored_from": null,
  "files": [{"path": "src/a.py", "existed": true, "sha": "…", "size": 123, "mode": 420, "after_sha": "…"}],
  "commands": [{"command": "npm test", "at": "…"}]
}
```

- الكتابة ذرّية وبصلاحية `0600` عبر `providers.store` (`write_private_json`، `FileLock`).
- المسارات نسبية إلى الجذر؛ كل قراءة وكتابة على القرص تعيد المرور على `ProjectTools.resolve_write`.
- الاحتفاظ: عند إنشاء نقطة تُحذف الأقدم بعد الحد، ثم blobs التي لم يعد يشير إليها manifest.
- **في `meta_json` للرد:** `"agent_mode": "agent"` و `"checkpoint": {"id": "...", "files": 2, "commands": 1}`.
- **في `workspace_json`:** `{"root", "env", "permission", "agent_mode"}`.
- **في `meta_json` لرسالة المستخدم (أدوار Spec-Kit):** `"turn_context": {"text": "...", "checkpoint": true, "protect": ["<tasks.md>", "HANDOFF.md", ".claude/"], "speckit": {"root", "spec", "task", "task_line", "title", "items", "task_items", "tasks_path", "tasks_sha", "truncated"}}` — منه يُعاد بناء السياق في إعادة المحاولة والاستئناف؛ وفي رد المساعد `"speckit": {..., "result": {"done": [...], "pending": [...], "verify": "pass" | "fail" | "skipped" | null, "unknown": [...], "line": "..."}}` (`result` = `null` إن لم يكتب النموذج سطر `SPECKIT-RESULT`).

## 5. عقد REST

كل طلب يغيّر شيئاً يحمل ترويسة `X-Claude-Hub` كبقية اللوحة (`LocalGuard`). الأخطاء `{"detail": "<نص عربي>"}`.

### 5.1 إضافات على مسارات المحادثة القائمة (اختيارية)

| المسار | الإضافة |
|---|---|
| `POST /api/chat/conversations/{uid}/messages` و `/retry` | `agent_mode`: `ask` \| `plan` \| `agent` \| `debug` |
| `PATCH /api/chat/conversations/{uid}` | `workspace.agent_mode` |
| `PUT /api/chat/settings` | `agent_mode` (افتراضي `""`) · `checkpoints` (افتراضي `true`) · `checkpoint_keep` (100) · `speckit_context_budget` (24000) |
| `GET /api/chat/config` | بلا تغيير في المفاتيح القائمة |

### 5.2 `/api/agent/*`

| المسار | الوصف | الرد |
|---|---|---|
| `GET /agent-ui.js` · `GET /speckit-ui.js` | ملفا الواجهة | JavaScript |
| `GET /api/agent/config` | الأوضاع وقواعدها | `{modes: [{id, label, description, tools, permission: {ceiling, floor, edits}}], default, checkpoints: {enabled, keep}}` |
| `GET /api/agent/checkpoints?conversation=&root=&limit=` | قائمة النقاط | `{items: [{id, kind, created_at, conversation, message_id, root, label, files, commands, restored_from}]}` |
| `GET /api/agent/checkpoints/{id}` | نقطة واحدة مع حالة كل ملف الآن | manifest + `files[].status` |
| `GET /api/agent/checkpoints/{id}/diff?path=` | الفرق بين النقطة والقرص | `{files: [{path, status, diff, plus, minus, binary, truncated}]}` |
| `POST /api/agent/checkpoints/{id}/restore` | الجسم `{paths?, dry_run?}` | `{restored, deleted, recreated, skipped: [{path, reason}], safety_checkpoint}` — 409 أثناء توليد جارٍ على الجذر |
| `DELETE /api/agent/checkpoints/{id}` | حذف نقطة | `{deleted: true}` |

### 5.3 `/api/speckit/*`

| المسار | الوصف | الرد |
|---|---|---|
| `GET /api/speckit/roots` | الجذور المسموحة | `{roots: [{root, label, source, has_specs, handoff_running}]}` |
| `GET /api/speckit/specs?root=` | مواصفات الجذر | `{root, containers, specs: [{id, title, dir, files: {spec, plan, tasks}, progress: {done, total, tasks_done, tasks_total}, next}]}` |
| `GET /api/speckit/spec?root=&spec=` | تحليل كامل | `{id, dir, sha, tasks: [{key, number, suffix, title, kind, line, done, total, verify, files, items: [{id, text, done, line, markers}]}], warnings}` |
| `GET /api/speckit/doc?root=&spec=&name=` | `name` = `spec` \| `plan` \| `tasks` | `{name, path, text, sha, mtime, truncated}` |
| `POST /api/speckit/context` | معاينة السياق بلا بدء دور. الجسم `{root, spec, task, items?}` (`items` الافتراضي: بنود المهمة غير المنجزة) | `{text, chars, truncated, cuts, verify, budget, task: {key, title, line}, items}` |
| `POST /api/speckit/run` | الجسم `{root, spec, task, items?, conversation?, project?, provider?, account?, model?, effort?, env?, permission?}` — `permission` = `ask` (الافتراضي) أو `auto`؛ الوضع `agent` دائماً | `{conversation_uuid, user_message_id, assistant_message_id, speckit}` — الصفحة تتابع البث من `/live` القائم |
| `POST /api/speckit/mark` | الجسم `{root, spec, items: [{id \| line, done}], expect_sha}` — معرّف مكرر يُحدَّد بسطره | `{progress, next, sha, checkpoint_id, changed: [{ref, line, done}]}` (`checkpoint_id` = `null` إن لم يتغير شيء) |
| `POST /api/speckit/verify` | الجسم `{root, spec, task, index, confirm?, command?, env?}` — `command` يُقارَن بما في الملف ولا يُنفَّذ | `{command, ok, exit_code, output, info, duration_ms, clipped, task, index}` أو 409 `{needs_confirm, reason, command}` |

رموز الخطأ: 400 مدخل غير صالح · 403 أمر تحقق محظور · 404 جذر أو مواصفة أو مهمة أو بند غير موجود · 409 حلقة handoff جارية، توليد جارٍ، `expect_sha` قديم، رأس أو معرّف مكرر، مجلد ليس في المحفوظات، أو تأكيد مطلوب.

## 6. عقد SSE (أحداث `Job`)

كلها إضافية؛ الأحداث القائمة لا تتغير.

| الحدث | الحقول | متى |
|---|---|---|
| `start` (قائم) | يُضاف `agent_mode` و `permission` (الفعلية) و `speckit` إن وُجد | بداية الدور |
| `checkpoint_created` | `checkpoint_id`، `root`، `created_at` | قبل أول تعديل ملف |
| `checkpoint_file` | `checkpoint_id`، `path`، `existed` | أول لمسة لكل ملف |
| `done` (قائم) | الرسالة تحمل `meta.checkpoint` و `meta.agent_mode` و `meta.speckit.result` | نهاية الدور |

## 7. الواجهة

**المرجع البصري الرسمي: Claude Desktop Warm Minimalist** (مثبَّت في `CLAUDE.md`): فاتح دافئ افتراضياً مع داكن بزر يُحفظ في `localStorage`، ثلاثة أعمدة، ومربّع إدخال عائم.

| الملف | المحتوى | الكائن العام |
|---|---|---|
| `static/index.html` | **رموز السمة** في `:root` و `[data-theme="dark"]` (الألوان الدلالية + ثلاثيات RGB)، وربط ألوان Tailwind (`slate` وأسر الحالات) بها فتتبع الأصناف القائمة السمتين بلا إعادة كتابة؛ `NawaTheme` (قبل الرسم، بلا وميض)؛ المبدّل العلوي؛ `NawaNav` (محادثة · الأرشيف · المشاريع، وآخر لوحة تُحفظ) | `window.NawaTheme` · `window.NawaNav` |
| `static/chat.js` | الهيكل: الشريط الجانبي (~260px: المبدّل، المشاريع وبداخلها محادثاتها، بطاقة الحساب) · بطاقة `Progress` (~300px) · عمود المحادثة (شريط علوي هادئ، ردود بلا فقاعات، رسائل المستخدم الطويلة تُطوى، الأدوات سطر واحد بعدّاد حي) · مربّع الإدخال العائم والسطر الهادئ تحته. منطق البث والحفظ لم يتغير | `window.HubChat` (`open` · `close` · `isOpen`) |
| `static/agent.js` (يُخدم على `/agent-ui.js`) | منتقي الوضع الواحد ومفتاح `Auto`؛ شارة النقطة على الرد؛ قسم `Used in this session` (الأدوات، النقاط)؛ نافذة الفرق؛ الاسترجاع بمعاينة وتأكيد وإشعار «تراجع» | `window.HubAgent` |
| `static/speckit.js` (يُخدم على `/speckit-ui.js`) | بطاقة `Progress`: الجذر ← المواصفة ← المهمة، شريط التقدّم، الخط الزمني للبنود، الوثائق، معاينة السياق، التشغيل، التعليم بتأكيد، التحقق، وزر إضافة المجلد | `window.HubSpecKit` |
| `static/providers.js` | مفتاح `think_tags` في نموذج تعديل حساب OpenAI-compat | `window.HubProviders` |

**الجسر بين `chat.js` والملفين:** `chat.js` ينادي `init(bridge)` مرة، ثم `modes(host, ws)` عند كل رسم للضوابط، و `conversation(conv)` عند فتح محادثة، و `event(ev, live)` لكل حدث بث، و `badges(message)` عند رسم رد. الملفان لا يلمسان DOM المحادثة ولا يحفظان مساحة العمل بأنفسهما: تغيير الوضع يمر على `bridge.pick`، وفتح محادثة مهمة على `bridge.openConv`.

**مبادئ التصميم:** هادئ وبلا زحام؛ لا لون صريح خارج رموز السمة (يفرضه `tests/test_ui.py`)؛ لون واحد للتأكيد والخطوة النشطة (`#D97757`) وآخر للنشاط والانتظار (`#EAB308`)؛ حدود `1px` بلا ظلال ثقيلة؛ التخطيط بالخصائص المنطقية (`margin-inline`، `border-inline`، `ms-auto`) فيعمل RTL و LTR؛ الأسماء التقنية والمسارات والأوامر `dir="ltr"` داخل واجهة RTL؛ كل حالة فارغة أو معطّلة تذكر سببها؛ الاسترجاع يعرض ما سيتغير قبل التأكيد.

**تحويل المحادثات القديمة للعرض:** `off` ← «محادثة» · `read` ← Ask · `ask` ← Agent · `auto` ← Agent + Auto. لا يُكتب `agent_mode` حتى يغيّر المستخدم الاختيار (`toolBody` يرسله فقط إن كان محدداً).

## 8. استراتيجية الاختبار (offline فقط)

| الملف | يغطي |
|---|---|
| `tests/test_agent.py` | حدود الحزمة والاستيرادات، المنفّذ والموافقة بـ `Job` وهمي، الأوضاع (المصفوفة)، النقاط (التقاط، فرق، استرجاع، تراجع، sandbox، fail-closed، احتفاظ) |
| `tests/test_think_split.py` | آلة الحالة (كل التقسيمات)، الربط مع محوّل OpenAI-compat عبر خادم وهمي، `complete` |
| `tests/test_speckit.py` | الاكتشاف، المحلّل، التطابق مع `tasks_progress_parse`، المسارات، تركيب السياق، التشغيل، التعليم، التحقق، عدم المساس بـ handoff |
| `tests/test_ui.py` | الهوية (رموز السمة، خلو ملفات الواجهة من الألوان الصريحة)، الهيكل، عقود الواجهة مع `/api/agent/*` و `/api/speckit/*`، بقاء معرّفات اللوحات القائمة، خدمة ملفات الواجهة وحارسها، `node --check` |
| `tests/ui/smoke.js` (اختياري، خارج البوابة) | فحص دخان في jsdom بـ `fetch` وهمي: السمة، القائمة، الأوضاع، البث بالأدوات، النقاط، Spec-Kit، التنقل |
| `tests/fixtures/speckit/` | مشاريع مصغّرة: عربي بصيغة Sharwa (فيه `16-ب`، CRLF، أسطر مزاحة)، إنجليزي Spec-Kit قياسي، حالات شاذة |

**الأدوات القائمة المعاد استعمالها:** `tests/fake_providers.py` (خوادم OpenAI-compat و Gemini على 127.0.0.1)، `tests/fake_claude_stream.py` (Claude CLI وهمي)، `FakeClient` من `tests/test_chat.py` (Anthropic)، ومساعدات `seed` / `wait_job` / `call` / `sse_events`.

**قواعد ثابتة**
- `ProjectTools.run_command` مستبدلة بمسجِّل في كل اختبار يصل إلى الأوامر: يُختبر القرار (سماح، رفض، تصعيد) لا التنفيذ.
- كل مشروع ومجلد `data` تحت مجلد مؤقت؛ الاختبار يتحقق أن `server.DATA_DIR` ليس `data/` الحقيقي.
- لا مفتاح حقيقي ولا عنوان خارجي في أي اختبار.
- اختبار تطابق المحلّل يستورد `tasks_progress_parse` من `bin/handoff_tool.py` للقراءة فقط.

**بوابة كل مهمة**
1. الطقم المستهدف للمهمة (مذكور في `tasks.md`).
2. `.venv/bin/python -W ignore -m unittest tests.test_chat tests.test_providers tests.test_archive`
3. `bash tests/run_tests.sh` (41 سيناريو؛ يجوز تشغيلها مجموعات متوازية بأسماء السيناريوهات).
4. `node --check` لكل ملف JS تغيّر.

## 9. تسلسل المهام والاعتماديات

```
1 استخراج agent/ ──► 2 الأوضاع ──► 3 النقاط ──┐
                                               ├──► 6 جسر Spec-Kit ──► 7 الواجهة ──► 8 التكامل والإغلاق
4 فاصل <think> (مستقلة بعد 1)                  │
5 محلّل Spec-Kit (مستقلة بعد 1) ───────────────┘
```

- المهمتان 4 و 5 لا تعتمدان على 2 و 3 ويمكن تقديمهما إن لزم.
- المهمة 6 تحتاج 2 (وضع `agent`) و 3 (فرض النقطة) و 5 (المحلّل).

## 10. المخاطر والتخفيف

| الخطر | التخفيف |
|---|---|
| النقل يغيّر سلوكاً خفياً (ترتيب أحداث، استهلاك، كاش Anthropic) | نقل بحت بلا إعادة صياغة؛ الاختبارات القائمة (63 + 35) بلا تعديل؛ مقارنة جسم الطلب قبل وبعد في اختبار |
| استيراد دائري بين `agent/` و `chat_module` | اختبار آلي للاستيرادات؛ كل ما تحتاجه `agent/` يُمرَّر وسيطاً |
| أحداث النقاط تكسر اختباراً يثبّت تسلسل أحداث | الأحداث لا تصدر إلا في دور يعدّل ملفاً؛ وأي اختبار يثبّت التسلسل يُحدَّث ليتسامح مع الإضافة ويُذكر في تقرير المهمة |
| كلفة اللقطة على `/mnt/c` (قرص ويندوز بطيء من WSL) | لقطة لكل ملف يُلمس فقط، لا للمجلد كله؛ blobs معنونة بالمحتوى |
| الاسترجاع يكتب فوق تغيير يدوي للمستخدم | نقطة أمان قبل كل استرجاع؛ الفرق يُعرض قبل التأكيد؛ حالة «تغيّر بعد الدور» ظاهرة (`after_sha`) |
| `<think>` يفسد نصاً شرعياً | بداية الرد فقط؛ يتعطل مع التفكير الأصلي؛ إعداد `off` لكل حساب |
| أمر تحقق خبيث في `tasks.md` لمستودع غير موثوق | الأمر يُعرض كاملاً قبل النقر؛ `classify_command` يرفض التخريبي؛ المصعَّد يطلب تأكيداً ثانياً |
| تعارض مع حلقة handoff جارية | فحص قراءة فقط للحلقة ⇒ 409 للتشغيل والتعليم والتحقق؛ لا كتابة تحت `.claude/` |
| تضخم السياق المحقون | ميزانية محارف قابلة للضبط، اقتطاع معلَّم، ومسارات الملفات ليقرأ النموذج الباقي بأدواته |
