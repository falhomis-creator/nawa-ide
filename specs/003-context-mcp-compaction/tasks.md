# مهام 003 — السياق و MCP والضغط ومرآة Claude

المواصفة: [`spec.md`](spec.md) · الخطة: [`plan.md`](plan.md) · بروتوكول التنفيذ: `CLAUDE.md` (*Spec-Kit Execution Protocol*)

**الصيغة:** كل مهمة قسم `## المهمة N — العنوان`، وبنودها أسطر `- [ ] T0xx …` في أول السطر. ما عدا ذلك ملاحظات لا بنود.
**بوابة كل مهمة (بعد طقمها المستهدف):** الطقوم المستهدفة المذكورة في قسمها؛ والبوابة الكاملة `bash tests/run_tests.sh` **تسلسلياً مرة واحدة عند نهاية كل جولة**.

كل الاختبارات offline: لا شبكة خارجية، ولا أمر طرفية حقيقي (`ProjectTools.run_command` مستبدلة بمسجِّل)، ولا مساس بـ `data/` الحي ولا بالمنفذ 4321.

| # | المهمة | الجولة | تعتمد على | البنود |
|---|---|---|---|---|
| 1 | خريطة المستودع الخفيفة (Repo Map) | 1 | — | T001–T006 |
| 2 | محرك الإشارات (`@mentions`) على `turn_context` | 1 | 1 | T010–T018 |
| 3 | الواجهة: إكمال `@` وشرائح الإشارات | 1 | 2 | T020–T025 |
| 4 | توحيد حلقتي الأدوات | 2 | — | T030–T035 |
| 5 | عدّاد السياق والضغط (Auto-Compaction) | 2 | 4 | T040–T047 |
| 6 | OpenAI Responses API | 2 | — | T050–T055 |
| 7 | عميل MCP الموحّد وبوابته | 2 | 4 | T060–T068 |
| 8 | استيراد Claude Desktop وواجهة Connectors | 3 | 7 | T070–T075 |
| 9 | المرآة المحلية: جلسات Code ومجلد التصدير والذاكرة | 3 | — | T080–T087 |
| 10 | نقطة المزامنة، إضافة المتصفح، والإغلاق | 3 | 9 | T090–T098 |

---

## المهمة 1 — خريطة المستودع الخفيفة (Repo Map)

**الهدف:** فهرس ملفات ورموز لجذر المشروع بالمكتبة القياسية وحدها، مخبأ بـ `mtime`، يحترم `.gitignore` والملفات الحساسة، ويُخرَج نصاً ضمن ميزانية محارف صارمة.
**المرجع:** الركيزة 1 (FR-111…113، AC-1.6 و 1.7) · القرارات OD-003.5 و .6 · `plan.md` §4.1.
**الملفات:** جديد `agent/repomap.py` · `tests/test_context.py` — معدَّل `agent/routes.py` (مسار `GET /api/agent/repomap`) · `agent/__init__.py` (وصف الحزمة) · `tests/run_tests.sh` (إضافة الطقم إلى `s_nawa_python`).
**معايير القبول:**
- بايثون بـ `ast` (أصناف، توابع، دوال بتواقيعها) مع سقوط آمن عند خطأ الصياغة؛ JS/TS وملفات الإعداد والوثائق بتعابير نمطية.
- لا يُسرد ملف حساس ولا ما يتجاهله `.gitignore` ولا مجلد تخطٍّ، ولا يُتبع رابط رمزي.
- تعديل ملف واحد يعيد تحليله وحده؛ حذف ملف يزيله.
- النص المُخرَج ≤ الميزانية دائماً، بأعلى مستوى تفصيل يسعه الحد.
- الجذر في المسار من قائمة المجلدات المحفوظة فقط (409 لغيره).

**التحقق:**

- `.venv/bin/python -W ignore -m unittest tests.test_context`
- `.venv/bin/python -W ignore -m unittest tests.test_agent tests.test_speckit`

- [x] T001 إنشاء `agent/repomap.py`: المشي بـ `os.scandir` مع مجلدات التخطي والملفات الحساسة وسقوف العدد والعمق والحجم، بلا تتبع روابط رمزية
- [x] T002 مطابق `.gitignore` بالمكتبة القياسية: الجذر والمجلدات الفرعية، التعليقات، النفي، المجلد فقط، المثبّت، و `**`
- [x] T003 مستخرجات الرموز: بايثون بـ `ast` (مع سقوط نمطي)، JS/TS، JSON و TOML/INI و YAML و Markdown والصدفة
- [x] T004 الكاش في الذاكرة لكل جذر (`mtime_ns` + الحجم، `ttl`، سقف عدد الجذور) وعدّاد التحليل
- [x] T005 الإخراج بميزانية (`render`: أربعة مستويات تفصيل وتضييق بمسار) والبحث للإكمال (`suggest`)
- [x] T006 مسار `GET /api/agent/repomap` والاختبارات (`tests/test_context.py`: الرموز، التجاهل، الحساس، الكاش، الميزانية، المسار) وربط الطقم في البوابة

## المهمة 2 — محرك الإشارات (`@mentions`) على `turn_context`

**الهدف:** حل `@file` و `@folder` و `@git` و `@archive` و `@spec` و `@map` على الخادم وإلحاقها بسياق الدور عبر خطّاف `agent/turn_context.py` القائم، على كل المزوّدين، ضمن ميزانية.
**المرجع:** الركيزة 1 (FR-101…110، AC-1.1…1.5) · القرارات OD-003.1 … .4 · `plan.md` §3 و §4.2.
**الملفات:** جديد `agent/mentions.py` — معدَّل `agent/turn_context.py` (دمج سياقين) · `agent/routes.py` (`POST /api/agent/mentions/resolve` و `GET /api/agent/mentions/suggest`) · `chat_module.py` (ربط رفيع في `__init__` و `start_turn` و `DEFAULT_SETTINGS`) · `tests/test_context.py`.
**معايير القبول:**
- الإشارة تصل نص سياق المزوّدين الأربعة في أول طلب للدور، ولا تصل الدور التالي.
- ملف حساس، مسار خارج الجذر، رابط رمزي إلى حساس: لا محرف من محتواها في أي طلب، والدور يكتمل، والوسم يحمل الخطأ.
- نص الإشارات ≤ `mention_budget` دائماً، وكل اقتطاع معلَّم.
- إعادة المحاولة تعيد اللقطة المحفوظة نفسها.
- رسالة بلا إشارات: لا `turn_context` ولا تغيير في جسم الطلب.
- `chat_module.py` ≤ 2,600 سطر (الاختبار القائم).

**التحقق:**

- `.venv/bin/python -W ignore -m unittest tests.test_context`
- `.venv/bin/python -W ignore -m unittest tests.test_agent tests.test_speckit tests.test_e2e tests.test_chat`
- `test "$(wc -l < chat_module.py)" -le 2600`

- [x] T010 إنشاء `agent/mentions.py`: محلّل `@kind:value` (اقتباس، نطاق أسطر، نزع الترقيم الذيلي، تجاهل النوع المجهول) ودمج الحقل المنظّم `mentions` بلا تكرار وبسقف 20
- [x] T011 حالّ `@file` (نطاق أسطر، أسطر مرقّمة، فحوص `ProjectTools.resolve` والحجم والثنائي) وحالّ `@folder` (شجرة + رؤوس الملفات المفتاحية + مخطط الرموز)
- [x] T012 حالّ `@git` عبر `git_readonly` (حالة، فرق، مرحلي، سجل) وحالّ `@map` عبر `agent/repomap.py`
- [x] T013 حالّ `@archive` (محادثة بمعرّفها، أو بحث في المحادثات والذاكرة) وحالّ `@spec` عبر `agent/speckit.py`
- [x] T014 الميزانية بملء الماء، علامات الاقتطاع، شكل النص الملحق (وسوم `mention` وتنبيه «بيانات لا تعليمات»)، ووسم `mentions`
- [x] T015 `turn_context.merge` ثم ربط `Resolver.attach` في `Chat.start_turn` وإعدادا `mention_budget` و `repomap_budget`
- [x] T016 مسارا `POST /api/agent/mentions/resolve` (معاينة بلا محتوى) و `GET /api/agent/mentions/suggest` (ملفات، مجلدات، مواصفات، محادثات)
- [x] T017 اختبارات الوحدة: المحلّل، كل حالّ، الحراس (حساس، خارج الجذر، رابط رمزي، ثنائي)، الميزانية
- [x] T018 اختبارات عبر `Chat` على المزوّدين الأربعة الوهميين: الوصول، عدم الدوام، إعادة المحاولة، التوافق الخلفي، الدمج مع سياق Spec-Kit

## المهمة 3 — الواجهة: إكمال `@` وشرائح الإشارات

**الهدف:** إكمال تلقائي عند كتابة `@` في مربّع الإدخال العائم، وقائمة على زر `+` تضيف شرائح إشارة، بهوية Warm Minimalist.
**المرجع:** الركيزة 1 (FR-114، AC-1.8) · `plan.md` §4.3 · الحارس G-11.
**الملفات:** جديد `static/context.js` — معدَّل `static/chat.js` (جسر: `compose` و `sent` وقائمة `+`) · `static/index.html` (وسم السكربت) · `agent/routes.py` (`/context-ui.js`) · `tests/test_ui.py`.
**معايير القبول:**
- `@` يفتح قائمة الأنواع، ثم القيم من `GET /api/agent/mentions/suggest`؛ الأسهم و Enter و Tab و Esc تعمل، والاختيار يُدرج `@kind:value` في النص.
- `+` يعرض «رفع ملف…» (السلوك القائم كما هو) ثم أنواع الإشارات؛ الشريحة تعرض حجمها أو سبب تعذّرها من `POST /api/agent/mentions/resolve`.
- الإرسال يحمل `mentions` المنظّمة، وبلا شرائح لا يُضاف الحقل.
- لا لون صريح في `static/context.js`، ويعمل RTL و LTR بخصائص منطقية.

**التحقق:**

- `.venv/bin/python -W ignore -m unittest tests.test_ui`
- `node --check static/context.js && node --check static/chat.js`

- [x] T020 إنشاء `static/context.js` (`window.HubContext`): كشف رمز `@` عند المؤشر وقائمة الأنواع والقيم بلوحة المفاتيح والفأرة
- [x] T021 شرائح الإشارات في مربّع الإدخال: إضافة، حذف، معاينة الحجم والخطأ قبل الإرسال
- [x] T022 قائمة زر `+`: «رفع ملف…» ثم أنواع الإشارات، مع بقاء الرفع واللصق والسحب كما هي
- [x] T023 جسر `static/chat.js`: `compose(body)` قبل الإرسال و `sent()` بعده، وإضافة `HubContext` إلى قائمة الامتدادات
- [x] T024 خدمة الملف من `/context-ui.js` ووسم السكربت في `static/index.html`، وعرض شرائح الإشارات على رسالة المستخدم المرسلة
- [x] T025 اختبارات `tests/test_ui.py` (العقد، الخدمة، الحارس المحلي، خلو الألوان، الصياغة) ثم بوابة الجولة 1 كاملة

## المهمة 4 — توحيد حلقتي الأدوات

**الهدف:** نواة جولات واحدة بسائقين (المحوّلات و Anthropic) دون أي تغيير في أجسام الطلبات أو الأحداث أو النصوص.
**المرجع:** الركيزة 2 (FR-201 و 202، AC-2.1 و 2.2) · القرار OD-003.7 · `plan.md` §5.1.
**الملفات:** جديد `tests/test_loop.py` — معدَّل `agent/loop.py` · `agent/anthropic_loop.py` · `agent/__init__.py`.
**معايير القبول:**
- الاختبار الذهبي (أجسام الطلبات والأحداث لأدوار مرجعية) مطابق قبل التوحيد وبعده.
- كل اختبارات 001 و 002 تنجح دون تعديل.
- حلقة `while` للجولات في ملف واحد فقط.

**التحقق:**

- `.venv/bin/python -W ignore -m unittest tests.test_loop tests.test_agent`
- `.venv/bin/python -W ignore -m unittest tests.test_chat tests.test_providers tests.test_e2e`

- [x] T030 `tests/test_loop.py`: تسجيل ذهبي للحلقتين الحاليتين (أدوات، سقف الجولات، إيقاف، رفض، خطأ توقيع التفكير، استهلاك جزئي)
- [x] T031 نواة `run_rounds` في `agent/loop.py` وواجهة السائق (`round` · `extend` · `forbid_tools` · ترجمة الأخطاء)
- [x] T032 سائق المحوّلات، و `loop.run_turn` غلافاً بالتوقيع الحالي
- [x] T033 سائق Anthropic: بصمة البادئة، إعادة المحاولة عند خطأ التوقيع، البديل الخادمي، `tool_choice`؛ و `anthropic_loop.run_turn` غلافاً
- [x] T034 إعادة تشغيل الاختبار الذهبي وكل الطقوم القائمة بلا تعديل
- [x] T035 تحديث وصف الحزمة وخريطة الكود

## المهمة 5 — عدّاد السياق والضغط (Auto-Compaction)

**الهدف:** مؤشر حي لاستعمال السياق، وضغط يدوي وتلقائي يلخّص الأدوار الأقدم دون إتلاف التاريخ، مع تراجع بنقرة.
**المرجع:** الركيزة 2 (FR-203…207، AC-2.3 و 2.4) · القرارات OD-003.8 و .18 · `plan.md` §5.2 · الحارس G-09.
**الملفات:** جديد `agent/compaction.py` · `tests/test_compaction.py` — معدَّل `agent/routes.py` · `chat_module.py` (ربط رفيع) · `static/context.js` · `static/chat.js`.
**معايير القبول:**
- بعد الضغط: عدد صفوف `messages` لم يتغير، والطلب التالي يحمل الملخّص ثم الأدوار الحديثة.
- التلقائي مرة واحدة عند العتبة، ولا يحدث تحتها ولا في جلسة CLI.
- التراجع يعيد التاريخ كاملاً.

**التحقق:**

- `.venv/bin/python -W ignore -m unittest tests.test_compaction`
- `.venv/bin/python -W ignore -m unittest tests.test_chat tests.test_agent tests.test_archive`

- [x] T040 جدول `conversation_compactions` (إضافة بحتة) ومخزنه
- [x] T041 العدّاد: نافذة كل موديل، الاستهلاك الفعلي أو التقدير، ومسار `GET /api/agent/context`
- [x] T042 التلخيص عبر موديل المحادثة أو `compact_model`، مع إبقاء آخر الأدوار حرفياً
- [x] T043 `view`: بناء التاريخ المضغوط في `Chat.api_messages` (ربط رفيع)
- [x] T044 الضغط اليدوي (`/compact` والمسار) والتراجع
- [x] T045 الضغط التلقائي قبل الدور عند العتبة وأحداثه
- [x] T046 الواجهة: مؤشر السياق وزر الضغط وفاصل «ضُغط ما سبق» في المحادثة
- [x] T047 الاختبارات على المزوّدين الوهميين

## المهمة 6 — OpenAI Responses API

**الهدف:** محوّل Responses لنماذج التفكير الحديثة يجمع التفكير ونداءات الأدوات، مع بقاء Chat Completions كما هو لبقية المزوّدين.
**المرجع:** الركيزة 2 (FR-208 و 209، AC-2.5) · القرار OD-003.9 · `plan.md` §5.3.
**الملفات:** جديد `providers/openai_responses.py` — معدَّل `providers/registry.py` · `providers/base.py` (حقل `api`) · `providers/presets.py` · `static/providers.js` · `tests/fake_providers.py` · `tests/test_providers.py`.
**معايير القبول:**
- حساب OpenAI بـ `auto` يرسل إلى `/responses` بأدوات مع مستوى تفكير.
- DeepSeek و GLM و Groq و OpenRouter و Ollama: الجسم نفسه إلى `/chat/completions`.
- عناصر التفكير تُعاد في الجولة التالية ولا تُعرض نصاً.

**التحقق:**

- `.venv/bin/python -W ignore -m unittest tests.test_providers tests.test_think_split`
- `.venv/bin/python -W ignore -m unittest tests.test_chat tests.test_agent`

- [x] T050 مراجعة عقد Responses API على الوثائق الرسمية وتثبيته في `plan.md` §5.3
- [x] T051 `providers/openai_responses.py`: تحويل الرسائل والأدوات إلى عناصر `input` والدوال
- [x] T052 قراءة البث إلى كتل `text` و `thinking` و `tool_use` وإعادة عناصر التفكير المشفّرة
- [x] T053 حقل الحساب `api` واختيار المحوّل في `Registry.adapter`
- [x] T054 مفتاح الواجهة في نموذج الحساب
- [x] T055 خادم وهمي لـ `/responses` والاختبارات ومصفوفة التوافق الخلفي

## المهمة 7 — عميل MCP الموحّد وبوابته

**الهدف:** حزمة `mcp_client/` (stdio و Streamable HTTP / SSE) وأدواتها على كل المزوّدين عبر المنفّذ وبوابة الموافقة والأوضاع نفسها.
**المرجع:** الركيزة 3 (FR-301…307، AC-3.1…3.4 و 3.6) · القرارات OD-003.10 و .11 · `plan.md` §6 · الحارسان G-05 و G-06.
**الملفات:** جديد `mcp_client/` (`__init__.py` · `protocol.py` · `stdio.py` · `http.py` · `registry.py` · `store.py`) · `agent/mcp_tools.py` · `tests/fake_mcp_server.py` · `tests/test_mcp.py` — معدَّل `agent/executor.py` · `agent/modes.py` · `agent/cli_gate.py` · `chat_module.py` (ربط رفيع).
**معايير القبول:**
- الاكتشاف والنداء على النقلين، ومنهما رد SSE.
- أداة مغيِّرة: بطاقة في `ask`، والرفض لا ينفّذ، وغير معرَّفة في وضعي `ask` و `plan`.
- الأسماء نفسها في طلبات المزوّدين الأربعة؛ لا سر في الإعداد ولا في رد أو حدث.
- خادم معلّق: مهلة ثم خطأ أداة، والدور يكمل.

**التحقق:**

- `.venv/bin/python -W ignore -m unittest tests.test_mcp`
- `.venv/bin/python -W ignore -m unittest tests.test_agent tests.test_chat tests.test_providers tests.test_e2e`

- [x] T060 `mcp_client/protocol.py`: JSON-RPC، `initialize`، `tools/list`، `tools/call`، المهلات
- [x] T061 نقل stdio (عملية بلا صدفة، بيئة دنيا، إنهاء نظيف)
- [x] T062 نقل Streamable HTTP مع SSE والتوافق مع النقل القديم
- [x] T063 المخزن (`data/mcp-servers.json` + الأسرار) والسجل (جلسات، كاش الأدوات)
- [x] T064 `agent/mcp_tools.py`: التسمية `mcp__server__tool`، التعريفات حسب الوضع والصلاحية، التصنيف
- [x] T065 التنفيذ من `agent/executor.py` عبر بوابة الموافقة، وأحداث الأدوات
- [x] T066 ربط المزوّدين: Anthropic والمحوّلات، و `--mcp-config` وحارس CLI
- [x] T067 خادما MCP الوهميان (stdio و HTTP) والاختبارات
- [x] T068 اختبار الأسرار والحدود واتجاه الاعتماد

## المهمة 8 — استيراد Claude Desktop وواجهة Connectors

**الهدف:** اكتشاف خوادم Claude Desktop واستيرادها بنقرة (قراءة فقط)، وإدارة الخوادم وعرضها في `Used in this session → Connectors`.
**المرجع:** الركيزة 3 (FR-308 و 309، AC-3.5) · القرار OD-003.12 · `plan.md` §6 · الحارس G-07.
**الملفات:** جديد `mcp_client/desktop.py` · `mcp_client/routes.py` · `static/connectors.js` — معدَّل `server.py` (تركيب المسار) · `static/chat.js` · `static/index.html` · `tests/test_mcp.py` · `tests/test_ui.py`.
**معايير القبول:**
- ملف Claude Desktop لا يتغير بايتاً؛ القيم السرية لا تظهر في المعاينة.
- المستورد معطّل حتى التفعيل.
- القسم يعرض الخوادم الفعّالة والأدوات المستعملة.

**التحقق:**

- `.venv/bin/python -W ignore -m unittest tests.test_mcp tests.test_ui`
- `node --check static/connectors.js`

- [x] T070 `mcp_client/desktop.py`: المسارات المرشّحة (WSL وويندوز ومسار المالك) والقراءة والمعاينة المقنّعة
- [x] T071 الاستيراد: نقل الأسرار إلى `secrets.json`، بيئة ويندوز، معطّل افتراضياً
- [x] T072 مسارات `/api/mcp/*` وتركيبها في `server.py`
- [x] T073 `static/connectors.js`: قسم Connectors ونافذة الإدارة
- [x] T074 اختبارات الاستيراد وعدم الكتابة والواجهة
- [x] T075 توثيق الاستعمال في `SUMMARY.md` المرحلي

## المهمة 9 — المرآة المحلية: جلسات Code ومجلد التصدير والذاكرة

**الهدف:** مزامنة تزايدية لجلسات Claude Code المحلية، ومجلد تصدير مراقَب يشمل الذاكرة السحابية، وعرض الذاكرة بمصدرها.
**المرجع:** الركيزة 4 (FR-401…405 و 408، AC-4.1…4.3) · القرارات OD-003.13 و .14 · `plan.md` §7.
**الملفات:** جديد `sync/` (`__init__.py` · `claude_code.py` · `exports.py` · `state.py` · `routes.py`) · `static/sync.js` · `tests/test_sync.py` — معدَّل `archive_module.py` (أعمدة المصدر والحقن، إضافة بحتة) · `server.py` (تركيب) · `static/index.html`.
**معايير القبول:**
- المسح الثاني صفر إدراج؛ الإلحاق يدرج الجديد وحده؛ محادثات Nawa لا تتغير.
- سطر تالف لا يوقف المسح.
- ZIP يُستورد مرة ويُنقل إلى `done/`؛ الذاكرة السحابية بمصدرها ومفتاح حقنها.

**التحقق:**

- `.venv/bin/python -W ignore -m unittest tests.test_sync tests.test_archive`
- `.venv/bin/python -W ignore -m unittest tests.test_chat`

- [x] T080 جدول `sync_files` وعمود `source` وجدول `memory_sources` لمفتاح الحقن لكل مصدر (إضافة بحتة)
- [x] T081 `sync/claude_code.py`: قراءة JSONL من الإزاحة وتحويل الأسطر إلى رسائل ومشاريع
- [x] T082 مصادر المسح (WSL وويندوز الاختياري) والاستطلاع الدوري الاختياري
- [x] T083 `sync/exports.py`: مجلد `data/imports/` والبصمة والنقل إلى `done/`
- [x] T084 الذاكرة السحابية وتعليمات المشاريع في الاستيراد التفاضلي
- [x] T085 مسارات `/api/sync/*` وتركيبها
- [x] T086 `static/sync.js`: زر المزامنة والسحب والإفلات وقسم Memory بمصادره ومفاتيحه
- [x] T087 ملفات اصطناعية (JSONL و ZIP) والاختبارات

## المهمة 10 — نقطة المزامنة، إضافة المتصفح، والإغلاق

**الهدف:** نقطة مزامنة محلية محروسة، وإضافة Manifest V3 ترسل الصفحة المفتوحة بنقرة، ثم التكامل الشامل وسجل الإغلاق.
**المرجع:** الركيزة 4 (FR-406 و 407، AC-4.4…4.6) · القرارات OD-003.15 و .16 · `plan.md` §7 · الحراس G-05 و G-08.
**الملفات:** جديد `sync/endpoint.py` · `extensions/nawa-claude-sync/` (`manifest.json` · `background.js` · `content.js` · `popup.html` · `popup.js` · `options.html` · `options.js` · `README.md`) · `specs/003-context-mcp-compaction/SUMMARY.md` — معدَّل `sync/routes.py` · `server.py` (استثناء الحارس) · `tests/test_sync.py` · `tests/test_e2e.py` · `specs/README.md` · `CLAUDE.md`.
**معايير القبول:**
- مصفوفة الرفض: بلا رمز، رمز خاطئ، `Host` غير محلي، أصل ويب، حمولة كبيرة.
- الحمولة الصحيحة مرتين بلا تكرار.
- الإضافة بلا `cookies` ولا أصول خارجية ولا `fetch` لغير العنوان المحلي.
- كل الطقوم والبوابة الكاملة بلا فشل.

**التحقق:**

- `.venv/bin/python -W ignore -m unittest tests.test_sync tests.test_e2e`
- `test "$(wc -l < chat_module.py)" -le 2650`
- `bash tests/run_tests.sh`

- [x] T090 `sync/endpoint.py`: توليد الرمز وحفظه، فحص loopback و `Host` والرمز والأصل، وحد الحجم
- [x] T091 التطبيع والـ upsert (محادثة، مشروع، ذاكرة) بالمعرّف الطبيعي
- [x] T092 استثناء المسار في `LocalGuard` و CORS لأصل الإضافة وحده
- [x] T093 الإضافة: `manifest.json` وصفحتا النافذة والخيارات
- [x] T094 الإضافة: استخراج المحادثة والذاكرة من DOM والإرسال المحلي
- [x] T095 `README.md` للإضافة: التثبيت والإقران والحدود
- [x] T096 اختبارات المصفوفة والفحص الثابت للإضافة
- [x] T097 اختبار التكامل الشامل للركائز الأربع، وفحص الحدود والأسرار
- [x] T098 `SUMMARY.md` وتحديث `specs/README.md` و `CLAUDE.md`، والبوابة النهائية
