# مهام 002 — محرك الوكيل الموحّد

المواصفة: [`spec.md`](spec.md) · الخطة: [`plan.md`](plan.md) · بروتوكول التنفيذ: `CLAUDE.md` (*Spec-Kit Execution Protocol*)

**الصيغة:** كل مهمة قسم `## المهمة N — العنوان`، وبنودها أسطر `- [ ] T0xx …` في أول السطر. ما عدا ذلك ملاحظات لا بنود.
**بوابة كل مهمة (بعد طقمها المستهدف):**

- `.venv/bin/python -W ignore -m unittest tests.test_chat tests.test_providers tests.test_archive`
- `bash tests/run_tests.sh`

كل الاختبارات offline: لا شبكة خارجية، ولا أمر طرفية حقيقي (`ProjectTools.run_command` مستبدلة بمسجِّل)، ولا مساس بالمنفذ 4321.

| # | المهمة | تعتمد على | البنود |
|---|---|---|---|
| 1 | استخراج نواة `agent/` | — | T001–T008 |
| 2 | أوضاع الوكيل | 1 | T010–T016 |
| 3 | نقاط الاسترجاع | 1، 2 | T020–T027 |
| 4 | فاصل `<think>` | 1 | T030–T034 |
| 5 | محلّل Spec-Kit وخدمته | 1 | T040–T046 |
| 6 | جسر تنفيذ Spec-Kit | 2، 3، 5 | T050–T057 |
| 7 | الواجهة | 2، 3، 6 | T060–T066 |
| 8 | التكامل والإغلاق | الكل | T070–T076 |

---

## المهمة 1 — استخراج نواة `agent/` (نقل بحت بلا تغيير سلوك)

**الهدف:** حلقة الأدوات وتنسيق أدوات الكتابة وبوابة الموافقة وحارس Claude CLI تخرج من `chat_module.py` إلى حزمة `agent/`، والسلوك مطابق حرفياً.
**المرجع:** الركيزة 1 (FR-101…104، AC-1.1…1.4) · `plan.md` §2 و §3 («فخاخ معروفة في النقل»).
**الملفات:** جديد `agent/__init__.py` · `agent/approvals.py` · `agent/executor.py` · `agent/loop.py` · `agent/anthropic_loop.py` · `agent/cli_gate.py` · `tests/test_agent.py` — معدَّل `chat_module.py` (أغلفة رفيعة) — محذوف `providers/agent.py`.
**معايير القبول:**
- كل الاختبارات القائمة تنجح **دون تعديل أي ملف اختبار قائم**.
- `chat_module.py` ≤ 2,600 سطر.
- `agent/` لا تستورد `chat_module` ولا `server`، و `providers/` لا تستورد `agent/` (اختبار آلي).
- لا ميزة جديدة ولا تغيير في أي نص أو حدث أو ترتيب.

**التحقق:**

- `.venv/bin/python -W ignore -m unittest tests.test_agent tests.test_chat tests.test_providers tests.test_archive`
- `test "$(wc -l < chat_module.py)" -le 2600 && ! test -e providers/agent.py`
- `bash tests/run_tests.sh`

- [x] T001 إنشاء `agent/__init__.py` و `agent/approvals.py`: نقل `_await_approval` ومنطق `approve_tool` وثوابت `APPROVAL_*`، والمهلة وسيط يُمرَّر وقت الاستدعاء
- [x] T002 إنشاء `agent/executor.py`: نقل `_project_tools` و `_exec_tool_calls` و `_run_write_tool` ونصوص `TOOLS_NOTE*` و `TOOL_LIMIT_NOTE`
- [x] T003 إنشاء `agent/loop.py` بنقل `providers/agent.py::run_turn` كما هو، ثم حذف `providers/agent.py` وتحديث مستورده
- [x] T004 إنشاء `agent/anthropic_loop.py`: نقل `_run_api` و `_api_round`، والعميل يصل وسيطاً من `Chat._client_for` (تبقى `Chat._client` نقطة حقن الاختبارات)
- [x] T005 إنشاء `agent/cli_gate.py`: نقل `_cli_plan` و `_cli_permission`، مع بقاء `Chat._cli_permission` غلافاً بالتوقيع نفسه
- [x] T006 أغلفة رفيعة في `chat_module.py` وإعادة تصدير الأسماء التي تستعملها الاختبارات (`APPROVAL_TIMEOUT_S` و `APPROVAL_REJECTED` و `READ_TOOLS` و `EXEC_TOOLS`)
- [x] T007 إنشاء `tests/test_agent.py`: فحص اتجاه الاستيرادات، واختبار مباشر للمنفّذ والموافقة بـ `Job` وهمي ومسجِّل أوامر
- [x] T008 بوابة التحقق كاملة وقياس الحجم، وتسجيل الأعداد في تقرير المهمة

## المهمة 2 — أوضاع الوكيل (`ask` / `plan` / `agent` / `debug`)

**الهدف:** لكل وضع أدواته وصلاحيته وتعليمته، بالطريقة نفسها على Anthropic API و OpenAI-compat و Gemini و Claude CLI؛ وغياب الحقل = السلوك الحالي حرفياً.
**المرجع:** الركيزة 2 (FR-201…206، AC-2.1…2.5) · القرارات OD-002.1 و .3 و .4 · `plan.md` §3 و §5.1 و §5.2.
**الملفات:** جديد `agent/modes.py` · `agent/routes.py` — معدَّل `chat_module.py` (`_turn_opts`، `_check_workspace`، `cli_argv`، `DEFAULT_SETTINGS`) · `agent/executor.py` · `agent/cli_gate.py` · `server.py` (تركيب المسار) · `tests/test_agent.py`.
**معايير القبول:**
- مصفوفة 4 أوضاع × 4 مزوّدين: الأدوات المرسلة والصلاحية الفعلية كما في جدول المواصفة.
- بلا `agent_mode`: جسم الطلب للمزوّد و argv لـ CLI مطابقان لما قبل المهمة.
- `debug` + `auto`: تعديل الملف يفتح بطاقة موافقة، والأمر العادي يُنفَّذ.
- وضع مجهول ⇒ 400 بلا حفظ رسالة. لا رفع تلقائي إلى `auto` في أي حالة.

**التحقق:**

- `.venv/bin/python -W ignore -m unittest tests.test_agent`
- `.venv/bin/python -W ignore -m unittest tests.test_chat tests.test_providers tests.test_archive`
- `bash tests/run_tests.sh`

- [x] T010 إنشاء `agent/modes.py`: ملفات الأوضاع الأربعة و `resolve(agent_mode, permission)` وأدوات الوضع وتعليمته و `cli_flags`
- [x] T011 قبول `agent_mode` في الإرسال وإعادة المحاولة، وحفظه في `workspace_json` والإعدادات و `meta` الرد وحدث `start`
- [x] T012 تطبيق الوضع على مزوّدي HTTP: تعريفات الأدوات المرسلة وتعليمة النظام لحلقة Anthropic وحلقة المحوّلات
- [x] T013 دفاع ثانٍ في `agent/executor.py`: أداة خارج ملف الوضع ⇒ نتيجة خطأ، وقاعدة `debug` (تعديل الملفات بموافقة دائماً)
- [x] T014 تطبيق الوضع على Claude CLI: أعلام `--tools` من `cli_flags`، وقاعدة `debug` في `agent/cli_gate.py`
- [x] T015 مسار `GET /api/agent/config` في `agent/routes.py` وتركيبه في `server.py` (استيراد + `include_router`)
- [x] T016 اختبارات المصفوفة والتوافق الخلفي والحفظ والاستئناف وإعادة المحاولة، ثم بوابة التحقق كاملة

## المهمة 3 — نقاط الاسترجاع (Checkpoints)

**الهدف:** لقطة تلقائية قبل أول تعديل ملف في الدور، وعرض الفرق، واسترجاع يمكن التراجع عنه — لكل المزوّدين.
**المرجع:** الركيزة 3 (FR-301…310، AC-3.1…3.9) · القرارات OD-002.5 و .6 و .7 · `plan.md` §4 و §5.2 و §6.
**الملفات:** جديد `agent/checkpoints.py` — معدَّل `agent/executor.py` · `agent/cli_gate.py` · `agent/routes.py` · `chat_module.py` (`_finish`، الإعدادات) · `tests/test_agent.py`.
**معايير القبول:**
- دور يعدّل ملفاً وينشئ آخر ⇒ نقطة واحدة بملفين؛ الاسترجاع يعيد الأول بايتاً ببايت ويحذف الثاني.
- استرجاع ثم استرجاع نقطة الأمان ⇒ القرص كما كان بعد الدور.
- فشل اللقطة ⇒ لا كتابة (fail-closed). رابط رمزي أو مسار حساس أو خارج الجذر ⇒ يُتخطى بسبب، ولا كتابة خارج الجذر.
- حدثا `checkpoint_created` و `checkpoint_file` يصلان أثناء الدور، و `meta.checkpoint` يُحفظ.
- دور بلا تعديلات ⇒ لا نقطة.

**التحقق:**

- `.venv/bin/python -W ignore -m unittest tests.test_agent`
- `.venv/bin/python -W ignore -m unittest tests.test_chat tests.test_providers tests.test_archive`
- `bash tests/run_tests.sh`

- [x] T020 إنشاء `agent/checkpoints.py`: المخزن تحت `data/checkpoints/` (manifest و blobs معنونة بالمحتوى وفهرس وقفل، كتابة ذرّية `0600`)
- [x] T021 الالتقاط التلقائي في `agent/executor.py` قبل `tools.apply`: حالة كل ملف أول مرة في الدور، و fail-closed عند تعذّر اللقطة
- [x] T022 الالتقاط لدور Claude CLI في `agent/cli_gate.py` قبل السماح لأدوات التعديل، وتسجيل الأوامر المنفَّذة في النقطة
- [x] T023 أحداث `checkpoint_created` و `checkpoint_file` على `Job`، وختم النقطة في `_finish` مع `after_sha` و `meta.checkpoint`
- [x] T024 حالة كل ملف وعرض الفرق unified diff بين النقطة والقرص (مع الملفات الثنائية والاقتطاع)
- [x] T025 الاسترجاع: نقطة أمان `pre-restore` أولاً، ثم استعادة وحذف وإعادة إنشاء، مع `paths` و `dry_run` وإعادة فحص sandbox لكل مسار
- [x] T026 مسارات `/api/agent/checkpoints*` (قائمة، تفصيل، فرق، استرجاع، حذف) مع 409 أثناء توليد جارٍ، وحد الاحتفاظ
- [x] T027 اختبارات النقاط على مزوّدي HTTP الوهميين و Claude CLI الوهمي (كل معايير AC-3)، ثم بوابة التحقق كاملة

## المهمة 4 — فاصل `<think>` للنماذج المتوافقة والمحلية

**الهدف:** تفكير النموذج المكتوب داخل النص يصير كتلة `thinking` أصلية، دون إفساد نص شرعي ولا التفكير الأصلي.
**المرجع:** الركيزة 4 (FR-401…406، AC-4.1…4.7) · القرار OD-002.8.
**الملفات:** جديد `providers/think_split.py` · `tests/test_think_split.py` — معدَّل `providers/openai_compat.py` · `providers/registry.py` (حقل `think_tags`).
**معايير القبول:**
- لكل تقسيم ممكن لنص قصير إلى إطارين وثلاثة: الكتل = نتيجة النص كاملاً.
- `<think>` داخل code fence أو في غير بداية الرد يبقى نصاً حرفياً.
- مع `reasoning_content` أصلي: الفاصل معطّل.
- استخراج الذاكرة من رد يبدأ بـ `<think>` ينجح. التفكير المفصول لا يُعاد إرساله في التاريخ.

**التحقق:**

- `.venv/bin/python -W ignore -m unittest tests.test_think_split tests.test_providers`
- `.venv/bin/python -W ignore -m unittest tests.test_chat tests.test_archive`
- `bash tests/run_tests.sh`

- [x] T030 إنشاء `providers/think_split.py`: آلة حالة خالصة تستقبل مقاطع نص وتعيد مقاطع `thinking` و `text` مع حجز بادئة الوسم المحتملة
- [x] T031 ربطها في بث `providers/openai_compat.py`: كتل وأحداث بالترتيب، وتعطيل تلقائي عند وصول تفكير أصلي
- [x] T032 تطبيقها على `complete()` غير المبثوث المستعمل في استخراج الذاكرة
- [x] T033 إعداد الحساب `think_tags` (`auto` أو `off`) في `providers/registry.py` كحقل اختياري لا يكسر الملف القائم
- [x] T034 إنشاء `tests/test_think_split.py` (كل التقسيمات، code fence، غير مغلق، فارغ، مسافات، أدوات بعد التفكير)، ثم بوابة التحقق كاملة

## المهمة 5 — محلّل Spec-Kit وخدمته (قراءة فقط)

**الهدف:** اكتشاف `specs/` في أي مشروع مسموح، وتحليل `spec.md` و `plan.md` و `tasks.md` بالصيغتين العربية والإنجليزية، مع تطابق مثبت مع محلّل handoff.
**المرجع:** الركيزة 5 (FR-501…508، AC-5.1…5.3 و 5.8) · القرار OD-002.11 · `plan.md` §5.3.
**الملفات:** جديد `agent/speckit.py` · `tests/test_speckit.py` · `tests/fixtures/speckit/` — معدَّل `agent/routes.py` · `server.py` (تمرير `list_projects` و `loop_running`).
**معايير القبول:**
- fixture عربية بصيغة Sharwa (فيها `16-ب` و CRLF وأسطر مزاحة) و fixture إنجليزية قياسية تُحلَّلان كما في المرجع.
- تطابق مع `bin/handoff_tool.py::tasks_progress_parse` لكل رأس عربي برقم غير مكرر.
- `specs/002-unified-agent-engine/tasks.md` نفسه: 8 مهام وكل بنودها بمعرّفات.
- جذر غير مسموح أو اسم مواصفة فيه `..` ⇒ رفض بلا قراءة. لا كتابة على القرص في هذه المهمة إطلاقاً.

**التحقق:**

- `.venv/bin/python -W ignore -m unittest tests.test_speckit`
- `.venv/bin/python -W ignore -m unittest tests.test_chat tests.test_providers tests.test_archive`
- `bash tests/run_tests.sh`

- [x] T040 إنشاء `agent/speckit.py`: الجذور المسموحة (المشاريع المسجلة والمجلدات المحفوظة) واكتشاف حاويات `specs/` حتى 3 مستويات بحدود
- [x] T041 محلّل `tasks.md` العربي: `## المهمة N` بالشرطة أو النقطتين، والفرعي `N-لاحقة` كمهمة مستقلة، وبنود `T…` بأرقام أسطرها
- [x] T042 محلّل الصيغة الإنجليزية (`## Task N` و `## Phase N`) والأقسام العامة ذات checkboxes، وعلامات `[P]` و `[US1]`
- [x] T043 استخراج أوامر التحقق والملفات من قسم المهمة، وحساب التقدّم و «المهمة التالية»، وتحذيرات الرؤوس المكررة
- [x] T044 قراءة `spec.md` و `plan.md` عبر `ProjectTools.resolve` بحد حجم وتسامح في الترميز، مع بصمة `sha` لكل وثيقة
- [x] T045 مسارات القراءة `GET /api/speckit/roots` و `/specs` و `/spec` و `/doc` في `agent/routes.py`
- [x] T046 fixtures واختبار التطابق مع `tasks_progress_parse` واختبارات الحالات الشاذة، ثم بوابة التحقق كاملة

## المهمة 6 — جسر تنفيذ Spec-Kit (تشغيل مهمة بنقرة على أي موديل)

**الهدف:** تشغيل مهمة من `tasks.md` كدور `agent` عادي عبر المحرك، بسياق مضغوط ونقطة استرجاع مفروضة وبوابات الموافقة نفسها، ثم تعليم البنود والتحقق.
**المرجع:** الركيزة 5 (FR-510…519، AC-5.4…5.7) · القرارات OD-002.9 و .10 و .12 · `plan.md` §3 و §4 و §5.3.
**الملفات:** جديد `agent/speckit_run.py` — معدَّل `agent/routes.py` · `chat_module.py` (`start_turn`: وسيط `turn_context`) · `agent/checkpoints.py` (فرض النقطة، نقطة يدوية) · `tests/test_speckit.py`.
**معايير القبول:**
- على المزوّدين الوهميين الأربعة: السياق وصل للنموذج، ونقطة أُنشئت قبل أول تعديل، وبطاقة الموافقة ظهرت في `ask`.
- تعليم بند يغيّر سطراً واحداً فقط، و `expect_sha` قديم ⇒ 409.
- أمر تحقق مرفوض لا يصل للمنفّذ، ومصعَّد بلا تأكيد لا يُنفَّذ؛ والأمر من الملف المحلَّل فقط.
- `HANDOFF.md` و `.claude/` في المشروع المؤقت بلا تغيير (بصمة قبل وبعد)، ومع حلقة «جارية» وهمية ⇒ 409.

**التحقق:**

- `.venv/bin/python -W ignore -m unittest tests.test_speckit tests.test_agent`
- `.venv/bin/python -W ignore -m unittest tests.test_chat tests.test_providers tests.test_archive`
- `bash tests/run_tests.sh`

- [x] T050 خطّاف `turn_context` في `start_turn`: يُلحق بسياق الدور لكل المزوّدين ويُحفظ في `meta` رسالة المستخدم لإعادة المحاولة والاستئناف
- [x] T051 تركيب السياق في `agent/speckit_run.py` (هوية، حراس، خلاصة، شريحة الخطة، قسم المهمة) ضمن ميزانية واقتطاع معلَّم، ومسار `POST /api/speckit/context`
- [x] T052 مسار `POST /api/speckit/run`: الفحوص، إنشاء أو استعمال المحادثة، دور بوضع `agent`، وفرض نقطة الاسترجاع
- [x] T053 تحليل سطر `SPECKIT-RESULT` من رد النموذج وحفظه في `meta.speckit.result`
- [x] T054 مسار `POST /api/speckit/mark`: تعديل دقيق للسطر يحفظ نهايات الأسطر، مع `expect_sha` ونقطة يدوية قبله
- [x] T055 مسار `POST /api/speckit/verify`: الأمر من الملف فقط، `classify_command` (رفض أو تأكيد)، وتنفيذ بمهلة عبر `ProjectTools.run_command`
- [x] T056 حماية handoff: رفض التشغيل والتعليم والتحقق أثناء حلقة جارية، ولا كتابة على `HANDOFF.md` أو `.claude/` في أي مسار
- [x] T057 اختبارات الجسر على المزوّدين الوهميين الأربعة بمسجِّل أوامر، ثم بوابة التحقق كاملة

## المهمة 7 — الواجهة: هوية Warm Minimalist بثلاثة أعمدة، الأوضاع والنقاط ولوحة Spec-Kit

**الهدف:** واجهة هادئة RTL/LTR تكشف القدرات الثلاث بهوية **Claude Desktop Warm Minimalist** (المرجع البصري الرسمي، مثبَّت في `CLAUDE.md`): فاتح دافئ افتراضياً مع داكن بزر، وثلاثة أعمدة (الشريط الجانبي · بطاقة `Progress` · المحادثة) ومربّع إدخال عائم.
**المرجع:** FR-520 و FR-521 · القرارات OD-002.2 و OD-002.9 و OD-002.10 · `plan.md` §7 · المؤجَّلان B-5 و B-9.
**النطاق (وسّعه المالك في الجولة 4):** إعادة بناء هيكل `static/chat.js` بمتغيرات CSS — فيسقط معيار «≤ 40 سطراً في `chat.js`» السابق. المنطق الجديد كله في `static/agent.js` و `static/speckit.js`، و `chat.js` يناديهما عبر جسر صغير (`init` · `modes` · `conversation` · `event` · `badges`).
**الملفات:** جديد `static/agent.js` · `static/speckit.js` · `tests/test_ui.py` · `tests/ui/smoke.js` — معدَّل `static/index.html` (رموز السمة وربط Tailwind بها، المبدّل العلوي، `NawaTheme` و `NawaNav`) · `static/chat.js` (الهيكل) · `static/providers.js` (مفتاح `think_tags`) · `static/archive.js` (ألوان السمة والمبدّل) · `agent/routes.py` (خدمة الملفين) · `CLAUDE.md`.
**معايير القبول:**
- الألوان كلها من رموز السمة: لا لون صريح في `chat.js` و `agent.js` و `speckit.js` و `providers.js`، وأصناف Tailwind القائمة (لوحة Handoff والأرشيف) تتبع السمتين بلا إعادة كتابة.
- منتقي الوضع الواحد (`محادثة · Ask · Plan · Agent · Debug` + `Auto`) يرسل `agent_mode`، والمحادثات القديمة تُعرض بالتحويل (off ← محادثة · read ← Ask · ask ← Agent · auto ← Agent + Auto) دون كتابة حتى يختار المالك.
- شارة النقطة تظهر على الرد أثناء البث؛ نافذة الفرق ثم معاينة (`dry_run`) ثم تأكيد ثم إشعار «تراجع عن الاسترجاع» بنقطة الأمان.
- بطاقة `Progress`: جذر ← مواصفة ← مهمة بخط زمني للبنود، تشغيل بنقرة بالحساب والموديل الحاليين، تعليم بتأكيد المالك، تحقق بتأكيد صريح للأمر المصعَّد، وزر إضافة المجلد (B-9).
- لا كسر: معرّفات لوحة Handoff والأرشيف ومدير الحسابات باقية، والاختبارات القائمة تمر، ولا يُمس الخادم الحي على 4321.

**التحقق:**

- `for f in static/*.js; do node --check "$f" || exit 1; done`
- `.venv/bin/python -W ignore -m unittest tests.test_ui tests.test_agent tests.test_speckit tests.test_chat tests.test_providers tests.test_archive`
- اختياري (خارج البوابة، يحتاج jsdom): `NODE_PATH=<node_modules> node tests/ui/smoke.js`

- [x] T060 إنشاء `static/agent.js` (`window.HubAgent`): منتقي الوضع الواحد ومفتاح `Auto` المبنيان من `GET /api/agent/config`، بتحويل العرض للمحادثات القديمة
- [x] T061 شارة النقطة على الرد من أحداث `checkpoint_*`، وقسم `Used in this session` (الأدوات، الذاكرة، النقاط بعدّادها)
- [x] T062 نافذة الفرق والاسترجاع: معاينة ما سيتغير، تأكيد، ثم إشعار «تراجع عن الاسترجاع» بنقطة الأمان
- [x] T063 إنشاء `static/speckit.js` (`window.HubSpecKit`): بطاقة `Progress` — اختيار الجذر والمواصفة والمهمة، شريط التقدّم، والخط الزمني العمودي للبنود
- [x] T064 تدفق التشغيل في البطاقة: معاينة السياق، تشغيل بالحساب والموديل الحاليين، اقتراح البنود المنجزة والتعليم بتأكيد، التحقق، وزر إضافة المجلد (B-9)
- [x] T065 الهوية والهيكل: رموز السمة في `static/index.html` (فاتح دافئ + داكن) وربط Tailwind بها، الأعمدة الثلاثة ومربّع الإدخال العائم في `static/chat.js`، مفتاح `think_tags` (B-5)، وخدمة الملفين على `/agent-ui.js` و `/speckit-ui.js`
- [x] T066 فحص الواجهة بلا متصفح ولا خادم خلفي: `tests/test_ui.py` (ثابت + نهايات المسارات) وفحص الدخان الاختياري `tests/ui/smoke.js` (jsdom)، ثم الأطقم السريعة

## المهمة 8 — التكامل الشامل والإغلاق

**الهدف:** إثبات أن الركائز تعمل معاً من البداية للنهاية، وربط الطقوم الجديدة في البوابة الدائمة، وتوثيق الإغلاق.
**المرجع:** `spec.md` §7 · كل الحراس G-01…G-14.
**الملفات:** جديد `tests/test_e2e.py` · `specs/002-unified-agent-engine/SUMMARY.md` — معدَّل `tests/test_speckit.py` (فصل عُدّة الجسر `BridgeBase` لتُعاد استعمالها) · `tests/run_tests.sh` · `specs/README.md` · `CLAUDE.md`.
**معايير القبول:**
- اختبار واحد من البداية للنهاية: مشروع مؤقت فيه `specs/` ← تشغيل مهمة ← موافقة ← نقطة ← تحقق ← تعليم ← استرجاع ← تراجع.
- بلا الحقول الجديدة: كل مزوّد يتصرف كما قبل 002.
- `chat_module.py` ≤ 2,650 سطر، واتجاه الاعتماد مثبت، ولا سر في الفرق.
- كل الطقوم و `bash tests/run_tests.sh` بلا فشل واحد.

**التحقق:**

- `.venv/bin/python -W ignore -m unittest tests.test_e2e`
- `.venv/bin/python -W ignore -m unittest tests.test_agent tests.test_think_split tests.test_speckit tests.test_ui tests.test_e2e tests.test_chat tests.test_providers tests.test_archive`
- `test "$(wc -l < chat_module.py)" -le 2650`
- `bash tests/run_tests.sh`

- [x] T070 اختبار من البداية للنهاية على المزوّدين الوهميين الأربعة: تشغيل مهمة ثم موافقة ثم نقطة ثم تحقق ثم تعليم ثم استرجاع ثم تراجع، وفاصل `<think>` داخل دور بأدوات
- [x] T071 مصفوفة التراجع: بلا `agent_mode` ولا حقول جديدة، كل مزوّد يطابق سلوك ما قبل 002
- [x] T072 إضافة `test_agent` و `test_think_split` و `test_speckit` و `test_ui` و `test_e2e` إلى سيناريو `s_nawa_python` في `tests/run_tests.sh`
- [x] T073 فحص الحدود آلياً: حجم `chat_module.py` و `server.py`، اتجاه الاستيرادات، وخلو الفرق من الأسرار وملفات `data/`
- [x] T074 كتابة `specs/002-unified-agent-engine/SUMMARY.md` (ما أُنجز، المسارات، الاختبارات، المؤجَّل)
- [x] T075 تحديث `specs/README.md` (الحالة والمرحَّل إلى 003) وخريطة الكود في `CLAUDE.md`
- [x] T076 البوابة النهائية كاملة وتعليم كل البنود، والتزام الإغلاق على الفرع
