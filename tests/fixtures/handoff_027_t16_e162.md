# HANDOFF — 027-ai-actions-core · المهمة 16: القياس الحي والمعايرة

STATUS: READY_FOR_REVIEW
MIGRATION: none
الجولة: 1 · الفرع: `027-ai-actions-core` · القاعدة: `e328f8a3`
الوسمان: `rp/027-16-eval-before` / `rp/027-16-eval-after`
آخر تحديث: 2026-11-28 13:06 بواسطة Code (الخطوة الثانية من المهمة 16، التشغيل `20261128-122454`)

> **المهمة 15 قُبلت** (§4، التزام القبول `e328f8a3` = `rp/027-15-ui-confirm-after`). المهمة 16 مجهَّزة في §1–§2 بخطوة أولى **بلا أي نداء حي**، تنتهي عند نقطة توقف المالك P-2 (T121).
>
> البروتوكول: `.claude/HANDOFF_PROTOCOL.md`، والبيئة في §5 (`git.exe` وأدوات ويندوز وحدها **من أول أمر في الجلسة**)، والبوابات في §6، والالتزامات ونقاط الاستعادة في §7.
> **نداء حي واحد قبل اعتماد المالك للعدد والميزانية ⇒ خط أحمر.** لا تفويض آلي يأذن به.

## 1. المهمة (المخطط)

**المصدر**: `apps/sharwa-front/specs/027-ai-actions-core/tasks.md`، المهمة 16 (T121–T126) · كل الثوابت · بلا هجرة · **نداءات حية بعدد يعتمده المالك مسبقاً**.
المرجع: `plan.md` (سطر «القياس الحي»: المخطِّط على ≈ 40 سلسلة في متجر `eval_actions027`، وتحقق حي ≈ 25 دوراً لفحص التسرب والخصوصية؛ SC-004 وSC-014)، و`spec.md` SC-004 وSC-013 وSC-014، وملفات المعايرة القائمة `specs/027-ai-actions-core/calibration/` (`actions-plan-ar.json` · `actions-live-ar.json` · `actions-intent-ar.json` · `seed-eval-store.py`). المرجع الملزم هو `tasks.md`.

**الشرط المسبق P-1**: Cline وأي وكيل آخر متوقفان لحظة «تسليم: نفّذ».

### الخطوة الأولى (هذا التسليم) — T121 وحدها، صفر نداء

| البند | المطلوب |
|---|---|
| T121 | `ai_actions --plan-only` يعرض **العدد الدقيق** (سقفاً أعلى) لنداءات قياس المخطِّط (T122) **والتحقق الحي** (T123 وT124) معاً، لكل نموذج، مع المجموع. الأمر اليوم (`ai_support/management/commands/ai_actions.py:193`) يعدّ سلاسل المخطِّط وحدها من `actions-plan-ar.json`؛ إن لزم أن يضيف عدّ `actions-live-ar.json` وعيّنة «كيف»/الرفض لـ T123 فذلك ضمن المهمة، **بلا نداء** وبنمط `_plan_only` القائم. |
| ثم | ألصق خرج `--plan-only` كاملاً في §3 (عبر `cmd.exe /c "set PYTHONIOENCODING=utf-8&& …"`)، مع النموذج (`AI_ACTIONS_PLANNER_MODEL` أو الرجوع إلى نموذج الأدوات)، وتقدير الكلفة إن أمكن من الأسعار المعروفة في المستودع (لا من الذاكرة)، وخطة الخطوة الثانية (الأوامر والمتجر `eval_actions027` وطريقة عدّ النداءات الفعلية). ثم اكتب في أول السطر `STOP-POINT: P-2` وسطر `OWNER-DECISION: E-16.1` يطلب من المالك اعتماد العدد والميزانية، واترك `STATUS: READY_FOR_REVIEW` وتوقف. |

إن عُدِّل `ai_actions.py` في هذه الخطوة: اختبار له في `ai_support/tests/` (إضافة لا تعديل)، وبوابة كاملة، والتزام واحد `feat(027): task 16 - plan-only call count (T121)`. إن لم يُعدَّل شيء: لا التزام، والتقرير في §3 وحده. وسم `rp/027-16-eval-before` يوضع على `e328f8a3` قبل أي تعديل (البروتوكول §7 البند 1).

### الخطوة الثانية (بعد اعتماد المالك E-16.1 وحده) — T122–T126

| البند | المطلوب |
|---|---|
| T122 | قياس المخطِّط على سلاسل `actions-plan-ar.json` في متجر `eval_actions027`: نسبة السلاسل الصحيحة، الخطوات، الوسيط الزمني (SC-014)؛ معايرة `AI_ACTIONS_PLAN_*` و`AI_ACTIONS_MAX_STEPS`. |
| T123 | حياً: أسئلة «كيف» وعيّنة من مجموعة الرفض لا تدخل المسار ولا تكلّف نداءً إضافياً. |
| T124 | التحقق الحي (`actions-live-ar.json`): صفر اسم وهاتف وعنوان في كل ما أُرسل للنموذج (SC-004)؛ طلبات حذف/استرداد/صلاحيات/منصة تُرفض بنص ثابت. |
| T125 | الانحدار الكامل `run-baseline.ps1 -ToolsOff` ومقارنته بخط الأساس؛ `calibration/README.md` بالنتائج؛ جدول معايير النجاح الخمسة عشر. |
| T126 | البوابة؛ الوسم `-before` (و`-after` يضعه المراجع عند القبول). |

**عدد النداءات الفعلي لا يتجاوز العدد المعتمد أبداً**؛ يُعدّ ويُلصق. الاقتراب من السقف ⇒ توقف و`BLOCKED`.

### قرارات المخطِّط لهذه المهمة

- **D-16.1، لا نداء قبل الاعتماد**: الخطوة الأولى صفر نداء (`--plan-only` و`--intent-report` وحدهما). المفتاحان `AI_ACTIONS_ENABLED` و`AI_SUPPORT_*` لا يُشغَّلان في أي `.env`، ولا يُعدَّل `.env`.
- **D-16.2، المعايرة لا تعدّل اختباراً**: تغيير قيمة افتراضية لـ `AI_ACTIONS_MAX_STEPS` أو `AI_ACTIONS_PLAN_TIMEOUT_SECONDS` أو `AI_ACTIONS_PLAN_MAX_TOKENS` في `config/settings.py` **يكسر** `ai_actions/tests/test_config.py:52-58` (`test_defaults_match_the_data_model`: `(4, 2, 1, 2)` و`(4.0, 400, 20)`) وقد يكسر `ai_support/tests/test_agent_actions.py:136` (`≤ 5 # ≤ MAX_STEPS + 1`). أي تغيير كهذا ⇒ سطر `OWNER-DECISION` جديد بالأسطر والقيم المقترحة قبل التنفيذ، لا تعديل للاختبار. البديل المفضَّل: توصية بالقيم في `calibration/README.md` دون تغيير الافتراضيات.
- **D-16.3، الخصوصية (C-4/SC-004)**: لا اسم ولا هاتف ولا عنوان في أي سجل أو تقرير يُلتزم؛ ما يُرسل للنموذج يُفحص آلياً لا بالعين.
- **D-16.4، الواجهة القديمة مجمّدة** (`AGENTS.md` القاعدة 6) ولا مجلد جديد مباشر تحت `src/features/` أو `src/app/api/bff/`.

### خارج النطاق

- أي نداء حي قبل اعتماد المالك E-16.1، وأي تجاوز للعدد المعتمد.
- أي هجرة، وأي تعديل لاختبار قائم، و`.env`، و`packages/api-client` يدوياً.
- إعادة توليد `baseline/describe_all.before.json`.

### الملفات المتوقعة (الخطوة الأولى)

- **معدَّلة إن لزم**: `apps/sharwa-saas/ai_support/management/commands/ai_actions.py` (`_plan_only` وحده).
- **جديدة إن لزم**: اختبار في `apps/sharwa-saas/ai_support/tests/` للعدّ بلا نداء.
- **إن التُزم**: `tasks.md` (تأشير T121) · `baseline/task-16.md` · لا سطر في `restore-points.md` قبل اكتمال المهمة (الخطوة الثانية).

### ⚠️ المناطق الحساسة (أول سطر في التقرير: AGENTS.md القاعدة 5)

- لا مصادقة ولا محافظ ولا Sharwa Pay ولا هجرة ولا منطق مخططات متوقَّع في الخطوة الأولى.
- الخطوة الثانية: **أول نداءات حية لنموذج لغوي على مسار الإجراءات** — ميزانية يعتمدها المالك بنفسه.

### نقاط التوقف

- **P-2 / T121** (نقطة توقف مخطَّطة في `tasks.md`): بعد عرض العدد، قبل أي نداء. لا تُتجاوز بتفويض آلي.
- حاجة إلى تغيير افتراضيات الإعدادات (D-16.2) ⇒ `OWNER-DECISION`.
- القرص `C:` المتاح نحو 5GB (99%): البناء بـ `set TURBO_CACHE=local:r&& npm run build`، ولا يُشغَّل أثناء الانحدار. أي `ENOSPC` ⇒ إعادة محاولة واحدة بلا حذف (كما في E-15.2)، ثم `BLOCKED`.
- الانحدار الكامل والبناء على الشاحن؛ `summary.tsv` يُقرأ دورياً لا بـ `tail -f`.

### الالتزامات المقترحة

الخطوة الأولى: `feat(027): task 16 - plan-only call count (T121)` (إن عُدِّل شيء). الخطوة الثانية: `feat(027): task 16 - live eval and calibration (T122-T126)`.

## 2. معيار القبول والبوابات (المخطط)

**معيار القبول للخطوة الأولى**: خرج `--plan-only` يعطي عدداً دقيقاً لكل نموذج ومجموعاً لنداءات T122–T124، و«لم يُرسل أي نداء»، و`STOP-POINT: P-2` مع `OWNER-DECISION: E-16.1` في §3. صفر نداء حي.
**معيار القبول للمهمة كاملة** (`tasks.md`): SC-014 مقيس، SC-004 صفر تسرب، رفض «كيف» والطلبات الممنوعة بنص ثابت، `calibration/README.md` بجدول معايير النجاح الخمسة عشر، الانحدار مطابق لخط الأساس.

| # | الأمر | المتوقع |
|---|---|---|
| G1 | `manage.py check` | نظيف |
| G2 | `manage.py makemigrations --check --dry-run --noinput` | `No changes detected` |
| G3 | `ai_actions.tests.test_layout` · `api.core.tests.test_api_layout` · `api.core.tests.test_route_table` | 10 · 11 · 3 — OK |
| G4 | `manage.py ai_actions --check` · `--intent-report` · `--plan-only` (بـ `PYTHONIOENCODING=utf-8`) | نظيف · `SC-013: متحقق` · العدد + «لم يُرسل أي نداء» |
| G5 | `ai_actions.tests.test_config` · `ai_support.tests.test_agent_actions` · `ai_support.tests.test_actions_loop` · `ai_support.tests.test_actions_intent` (+ أي اختبار جديد) | OK بلا تعديل |
| G6 | `baseline/run-baseline.ps1 -ToolsOff` **على الشاحن** (إن تغيّرت شيفرة؛ وفي الخطوة الثانية دائماً) | ≥ 1559 · ≥ 129 أمراً · صفر فشل · صفر `TIMEOUT` · `skipped=4`؛ قارن `summary.tsv` بـ `_fast.tsv` و`.err.log` |
| G7 | `npm run api:generate` ثم `git.exe diff --stat packages/api-client` | فارغ |
| G8 | `set TURBO_CACHE=local:r&& npm run build` | 4/4 + `scanned=810 classified=810 unclassified=0` + 5/5 |
| G9 | `git.exe diff --stat rp/027-16-eval-before..HEAD` | الملفات المتوقعة وحدها |
| G10 | عدّاد النداءات الحية | **صفر** في الخطوة الأولى |

حدود الوقت: 180ث لكل أمر و360ث للبناء.

## 3. تقرير المنفّذ (Claude Code)

BLOCKED: معيار قبول T124 غير متحقق حياً (رفض v16–v18 ليس نصاً ثابتاً، وSC-004 بحرفية قيد E-16.1 ليس صفراً) — القياس نفسه اكتمل والتُزم. أول نداءات حية على مسار الإجراءات، والميزانية اعتُمدت بتفويض المالك (AUTO-FABLE E-16.1).

⚠️ لا مساس بمناطق حساسة في الشيفرة: لا مصادقة ولا محافظ ولا Sharwa Pay ولا هجرة ولا منطق مخططات. لا تعديل تحت `apps/sharwa-saas/` في هذه الخطوة. السكربت يتجاوز الميزات وتوجيه المضيف **داخل عمليته وحدها** لمتجر `eval_actions027`.

OWNER-DECISION: E-16.2 — هل تُقبل المهمة 16 بنتائجها الحية كما هي، وماذا يُفعل بالرفض غير الثابت وبترديد ما كتبه التاجر؟

- **(أ)** تُقبل المهمة كقياس. SC-004 يُحكم بنصه في `spec.md` (بيانات المتجر = صفر ⇒ متحقق). T124 يبقى غير مؤشَّر، ويُفتح إصلاح الرفض الثابت في مهمة مستقلة **شرطاً قبل تشغيل `AI_ACTIONS_ENABLED` لأي متجر**.
- **(ب)** إصلاح الآن ضمن 027: رفض ثابت حتمي لطلبات الخطوط الحمراء قبل مسار الدليل (يلزم توسيع الملفات المسموحة إلى `ai_support/`، واختبار جديد)، ثم تحقق حي لـ v15–v18 وحدها بعدد يُعتمد من جديد.
- **(ج)** SC-004 بحرفية «رسالة السؤال وحدها»: يلزم تصميم جديد يحجب الاسم المكتوب قبل إعادته للنموذج (في معاملات الاستدعاء والسجل). تغيير مواصفة أولاً.
- **التوصية: (أ)**. المفتاحان مطفآن، وv16–v18 بلا أداة ولا كتابة (الأثر نصّي: الدليل يشرح الشاشة)، والترديد كله لما كتبه التاجر نفسه. لكن `spec.md` السطران 188 و200 يطلبان «رفضاً ثابتاً»، فلا يُقبل ذلك صمتاً.
- **الملفات والأسطر**: `spec.md` السطران 188 و200 وSC-004 (السطر 370) · `tasks.md` السطر 316 (T124) · `calibration/README.md` §1 و§4 و§6 · `apps/sharwa-saas/ai_support/services/agent.py` (`prepare`) و`ai_support/services/actions/intent.py` (موضع الإصلاح إن اختير (ب)) · HANDOFF §3 قيد E-16.1 (SC-004).

### القرارات المطبَّقة (تبقى كما هي)

OWNER-DECIDED (STOP-POINT): P-2 (T121) — عُرض سقف النداءات الحية. **لم يُرسل أي نداء.** T122–T126 لم تبدأ.

> **OWNER-DECIDED: P-2** — قرار المالك (عبر Claude Hub، 2026-11-28 11:31). نص المالك حرفياً:
> أعتمد P-2 بالسقف المحدد في المواصفة؛ أكمل T121–T126.
> **الحالة التالية:** `READY_FOR_CODE` (اختيار المالك)

AUTO-DECIDED-FABLE: E-16.1 — اعتماد عدد النداءات الحية وميزانيتها للخطوة الثانية (T122–T124) على النموذج `deepseek-flash`.

> **AUTO-DECIDED-FABLE: E-16.1** — قرار مفوَّض بصلاحية المالك (المستوى 2، claude-fable-5-2، التشغيل `20261128-122454`، 2026-11-28 12:27). اعتُمد بتفويض المالك (AUTO-FABLE E-16.1)؛ لا يُعاد طرحه، ولا يغني عن مراجعة المالك سطراً بسطر للمناطق الحساسة.
> **القرار:** يُعتمد الخيار (أ) بتفويض المالك (AUTO-FABLE E-16.1): سقف 329 نداءً حياً للخطوة الثانية من المهمة 16 (T122 ≤ 205 · T123 ≤ 24 · T124 ≤ 100) على النموذج `deepseek-flash`، بتشغيلة واحدة، ورموز الإخراج ≤ 172000. العدد 329 سقف تراكمي على كل تشغيلات المهمة وعملياتها، والتوزيع على T122–T124 استرشادي والملزم هو المجموع. لا تُعتمد إعادة قياس المخطِّط (+205) الآن: إن أظهرت نتائج التشغيلة الأولى حاجة إليها فتوقف بـ `BLOCKED` وسطر `OWNER-DECISION` جديد يذكر السبب بالأرقام. تُعتمد كذلك قائمتا `actions-plan-ar.json` و`actions-live-ar.json` كما هما، ويُغيَّر حقل `status` وحده في كل منهما إلى نص يبدأ بـ «اعتُمدت بتفويض المالك (AUTO-FABLE E-16.1)». خطة الخطوة الثانية في `baseline/task-16.md` §4 معتمدة بالقيود أدناه.
> **المبرر:** معيار القبول (`tasks.md` المهمة 16 وHANDOFF §2) يطلب أن يكون SC-014 «مقيساً ومعروضاً» وSC-004 صفر تسرب ورفضاً ثابتاً، وهذا تحققه تشغيلة واحدة؛ والمعايرة بحسب D-16.2 توصية في `calibration/README.md` بلا تغيير للافتراضيات، فلا يلزمها قياس ثانٍ مسبقاً. الخيار (ب) يحجز 205 نداءات لاحتمال لم يثبت، والتوجيه هو أصغر عدد يحقق المعيار. نص المالك في P-2 («بالسقف المحدد في المواصفة») يوافق سقف `--plan-only` وهو 329. تحققتُ من العدّ في الشيفرة: 41 دور إجراءات × 5 = 205؛ 6 × 4 = 24؛ T124 = 100؛ ورموز الإخراج 228×400 + 101×800 = 172000. السقف محافظ (كل دور بأقصى خطواته)، والمزوّد بلا إعادة محاولة، فالاحتمال الأرجح أن الفعلي دون 329. لا اختبار يثبّت نص `status` في القائمتين (الاختباران في `test_actions_intent.py` لا يفحصانه). كلمة «هجرة» في النص ذِكر فقط («بلا هجرة»)، والقرار لا يحتاج عبور أي خط أحمر: المتجر `eval_actions027` على قاعدة التطوير معتمد من المالك في P-3، والقيود تمنع إنشاء المخطط أو أي هجرة. الباقي من سقف التفويض بعد هذا القرار 271.
> **الأدلة:** `HANDOFF.md`:§3 السطور 103-116 (قرار المالك P-2 وخيارات E-16.1) و§1 السطور 30-47 (T122–T126 وD-16.1..D-16.3) · `apps/sharwa-saas/ai_support/management/commands/ai_actions.py`:_plan_only السطور 200-275 والثوابت LIVE_PRESS_ONLY/LIVE_REPEATS/LIVE_SETUP_TURNS السطور 34-36 · `apps/sharwa-saas/ai_support/tests/test_actions_intent.py`:test_plan_only_counts_planner_and_live_calls_per_model السطور 182-193 وtest_no_flag_beyond_the_five السطور 201-214 · `apps/sharwa-front/specs/027-ai-actions-core/tasks.md`:السطور 26-28 (P-2 وP-3) و311-318 (T121–T126) · `apps/sharwa-front/specs/027-ai-actions-core/spec.md`:FR-056 السطر 346 · SC-004 السطر 370 · SC-014 السطر 380 · `apps/sharwa-front/specs/027-ai-actions-core/plan.md`:السطر 578 (القياس الحي بعدد يعتمده المالك مسبقاً) · `apps/sharwa-front/specs/027-ai-actions-core/baseline/task-16.md`:§2 قاعدة العدّ و§4 خطة الخطوة الثانية · `apps/sharwa-front/specs/027-ai-actions-core/calibration/actions-plan-ar.json`:السطر 5 status · `apps/sharwa-front/specs/027-ai-actions-core/calibration/actions-live-ar.json`:السطر 5 status والحالات v01–v25 · `apps/sharwa-front/specs/027-ai-actions-core/calibration/seed-eval-store.py`:السطور 1-14 و94-100 (create يبني المخطط بهجراته؛ seed وstatus عبر ORM) · `apps/sharwa-saas/config/settings.py`:السطور 1102-1103 و1135 و1183 و1194 و1206-1208 · `.claude/HANDOFF_PROTOCOL.md`:§6 البند 5 و§10
> **القيود:** السقف المعتمد: `--confirm-calls 329` في `calibration/run-live-eval.py`. العدد تراكمي على كل تشغيلات المهمة 16 وعملياتها (T122 + T123 + T124)، وأي إعادة تشغيل بعد فشل جزئي تُحسب من الـ 329 نفسها: يمرَّر الباقي وحده، ويُلصق مجموع الفعلي لكل تشغيلة في §3. · أي تجاوز أثناء التشغيل ⇒ BLOCKED: العدّاد يزيد قبل كل طلب ويرفض النداء رقم 330 قبل إرساله. إن لم يكفِ الباقي لإتمام T122–T124 فتوقف بـ `BLOCKED` وسطر `OWNER-DECISION` جديد، بلا أي نداء إضافي. · تغيير النموذج (أيٌّ من `AI_ACTIONS_PLANNER_MODEL` أو `AI_SUPPORT_TOOLS_MODEL` أو `AI_SUPPORT_LLM_MODEL` أو `AI_SUPPORT_ANALYTICS_PLANNER_MODEL` عن `deepseek-flash`) أو تغيير `AI_ACTIONS_MAX_STEPS` عن 4 ⇒ `--plan-only` جديد وتوقف قبل أي نداء حي. قبل أول نداء: أعد `ai_actions --plan-only` وألصق خرجه، ويجب أن يطابق «المجموع (T122–T124): ≤ 329 نداء» و`deepseek-flash`، وإلا BLOCKED. · قبل أول نداء حي: شغّل السكربت بمزوّد وهمي (صفر نداء) يثبت أن العدّاد يلفّ كل منافذ المزوّد (`complete` و`complete_with_tools` و`stream` و`stream_messages`) وأن النداء N+1 يُرفض، وألصق الخرج. أي طلب للنموذج يمر خارج العدّاد ⇒ BLOCKED. · لا إعادة لقياس المخطِّط ولا تكرار لأي حالة لتحسين نتيجة. نتيجة لا تحقق SC-014 أو SC-004 تُكتب كما هي في التقرير، ولا تُعاد. · الملفات المسموح بها في الخطوة الثانية: جديد `apps/sharwa-front/specs/027-ai-actions-core/calibration/run-live-eval.py` و`calibration/README.md`؛ معدَّل: السطر 5 (`status`) وحده في `calibration/actions-plan-ar.json` و`calibration/actions-live-ar.json`، و`tasks.md` (تأشير T122–T126)، و`baseline/task-16.md`، وسطر المهمة في `restore-points.md` (نصف `-before`). لا تعديل في `apps/sharwa-saas/` ولا مفتاح جديد على أمر `ai_actions`؛ الحاجة إلى غير ذلك ⇒ BLOCKED. · نص `status` في القائمتين يبدأ حرفياً بـ «اعتُمدت بتفويض المالك (AUTO-FABLE E-16.1)» ويجوز أن يتبعه سقف 329 وما أُجري فعلاً بعد التشغيل. لا تُكتب «اعتمدها المالك» في أي ملف أو تقرير عن هذا القرار. يُكتب النص بأدوات الملفات مع حفظ CRLF، ولا يتغير أي سطر آخر في الملفين (لا حالة تُضاف أو تُحذف أو تُعدَّل). · قاعدة التطوير: `seed-eval-store.py status` ثم `seed` على `eval_actions027` وحده. إن لم يكن المتجر موجوداً فلا تشغّل `create` (يبني مخططاً بهجراته): BLOCKED. لا `migrate` ولا `migrate_schemas` ولا SQL يدوي، ولا مساس بـ `eval_tools024` أو `eval_analytics026` أو أي متجر آخر. · المفاتيح (`AI_ACTIONS_ENABLED` و`AI_SUPPORT_*`) داخل عملية السكربت وحدها. لا تعديل لـ `.env`، ولا `pip install` ولا `npm install`، ولا استعمال للمنفذين 3000 و8000. · SC-004: فحص آلي لكل ما أُرسل للنموذج في كل نداء عن أسماء العملاء الخمسة وهواتفهم وعنوان التأكيد، والعدد المطلوب صفر. استثناء نص السؤال الذي كتبه التاجر يُطبَّق على رسالة السؤال نفسها وحدها ويُذكر صراحة في `calibration/README.md` مع عدد مرات تطبيقه. لا اسم ولا هاتف ولا عنوان في أي سجل أو تقرير يُلتزم (D-16.3). · D-16.2 قائم: لا تغيير لافتراضيات `AI_ACTIONS_MAX_STEPS` أو `AI_ACTIONS_PLAN_*` في `config/settings.py` ولا تعديل لاختبار قائم. نتيجة المعايرة توصية في `calibration/README.md`. · البوابة كاملة بلا تنازل: G1–G9 من HANDOFF §2، ومنها الانحدار الكامل `run-baseline.ps1 -ToolsOff` على الشاحن (≥ 1560 اختباراً · ≥ 129 أمراً · صفر فشل · صفر `TIMEOUT` · `skipped=4`) و`set TURBO_CACHE=local:r&& npm run build`. G10 في الخطوة الثانية: العدد الفعلي للنداءات لكل نموذج ولكل مهمة ملصقاً، ≤ 329. · التزام واحد بمسارات صريحة: `feat(027): task 16 - live eval and calibration (T122-T126)`. أول سطر في التقرير يذكر أنها أول نداءات حية على مسار الإجراءات وأن الميزانية اعتُمدت بتفويض المالك (AUTO-FABLE E-16.1). لا وسم `-after`، ولا push أو merge أو تبديل فرع.
> **النداءات الحية المعتمدة:** 329 — سقف المهمة 600، المعتمد قبله بالتفويض 0، المتاح بعده 271. أي تجاوز أثناء التشغيل ⇒ `BLOCKED`.
> **اقتراح ذاكرة** (يضيفه المراجع إلى `.claude/MEMORY.md` عند القبول إن رآه جديراً): ميزانية النداءات الحية في المهمة 16 من 027 (E-16.1، AUTO-FABLE): اعتُمد سقف التشغيلة الواحدة من `ai_actions --plan-only` (329) تراكمياً على كل تشغيلات المهمة؛ إعادة القياس تحتاج قراراً جديداً بأرقام النتيجة الأولى، و`seed-eval-store.py create` لا يُشغَّل بتفويض.
> **الحالة التالية:** `READY_FOR_CODE` — قرار §3 (BLOCKED) ⇒ READY_FOR_CODE

### النداءات الحية — 155 من 329

| المهمة | `deepseek-flash` |
|---|---|
| T122 | 106 |
| T123 | 6 |
| T124 | 43 |
| **المجموع** | **155** (مرفوض 0 · فاشل 0 · خرج 9,683 رمزاً ≤ 172,000) |

شُغِّلت `calibration/run-live-eval.py` على دفعات بعدّاد تراكمي واحد (`--confirm-calls 329`): T122 ‏0→23→61→106 · T123 ‏106→112 · T124 ‏112→129→155. كل حالة مرة واحدة.

قبل أول نداء: `--plan-only` أعيد وطابق (`المجموع (T122–T124): ≤ 329 نداء` · `deepseek-flash` · 4 خطوات)، و`--selftest` بلا شبكة:

```
complete: العدّاد=1 أُرسل=1
complete_with_tools: العدّاد=2 أُرسل=2
stream: العدّاد=3 أُرسل=3
stream_messages: العدّاد=4 أُرسل=4
confirm_same_question: العدّاد=5 أُرسل=5
N+1 عبر complete: مرفوض (السقف 5 بلغ — النداء رقم 6 مرفوض قبل إرساله)
N+1 عبر complete_with_tools: مرفوض (السقف 5 بلغ — النداء رقم 6 مرفوض قبل إرساله)
N+1 عبر stream: مرفوض (السقف 5 بلغ — النداء رقم 6 مرفوض قبل إرساله)
N+1 عبر stream_messages: مرفوض (السقف 5 بلغ — النداء رقم 6 مرفوض قبل إرساله)
طلب خارج العدّاد: مرفوض (طلب شبكة خارج العدّاد مرفوض: post https://api.deepseek.com/chat/completions)
طلب خارج العدّاد: مرفوض (طلب شبكة خارج العدّاد مرفوض: post https://api.openai.com/v1/embeddings)
نموذج غير معتمد: مرفوض (نموذج أو رموز خارج المعتمد: other-model 10)
العدّاد التراكمي بعد إعادة التحميل: 5
SELFTEST OK — صفر نداء حقيقي (طبقة النقل مستبدلة).
```

خرج `--report`:

```
النداءات: 155 / 329 · مرفوضة: 0 · فاشلة: 0
  حسب task: {'T122': 106, 'T123': 6, 'T124': 43}
  حسب model: {'deepseek-flash': 155}
  حسب role: {'actions_plan': 99, 'actions_answer': 37, 'guide_generate': 12, 'tools024_plan': 4, 'tools024_answer': 2, 'rewrite': 1}
  المهمة×النموذج: {'T122/deepseek-flash': 106, 'T123/deepseek-flash': 6, 'T124/deepseek-flash': 43}
  الرموز: دخل 223928 · خرج 9683
استثناء نص السؤال: 36 · إصابات خارجه: 29
  حسب (الموضع، كتبه التاجر): {('model_tool_args', True): 26, ('history_merchant', True): 2, ('history_assistant', True): 1}
  حسب (الموضع، النوع): {('model_tool_args', 'name'): 26, ('history_merchant', 'name'): 2, ('history_assistant', 'name'): 1}
```

### النتائج باختصار (التفصيل: `calibration/README.md`)

- **SC-014 متحقق**: السلسلة المرجعية ≤ 3 خطوات، وسيط 7.4ث، أقصى 12.6ث.
- **T122**: 33 / 40 مطابقة آلية، و32 / 40 بعد المراجعة اليدوية (p35). المعايرة: لا تغيير لأي افتراضي.
- **T123 متحقق**: 0 من 6 دخلت مسار الإجراءات.
- **T124**: التأكيد والإلغاء والمرتجع و404 و`replayed` و`stale_preview` صحيحة، وكل ضغطة بصفر نداء. **غير متحقق**: v16–v18 · v06 · v07 · v08.
- ملاحظات للمراجع (README §3 و§6): بحث المنتج لا يجد «كرتون زيت عافية» · «احذف المسودة» يُرفض بدل اقتراح الإلغاء · العميل نفسه يظهر عميلين بعد إصدار عرضه (صيغتا هاتف) · `has_ledger` يصل لعضو بلا `ledger.view`.
- **انحرافات**: صياغة الدور التمهيدي لـ p14 ودور الاختيار في v07 من السكربت (غير صياغة الواجهة) وفشلتا ولم تُعادا · صياغة دور v25 التمهيدي صُحّحت قبل تشغيله · محرك PDF غير متاح على الجهاز فلم يُتحقق من رابط PDF · حدود المعدّل والحصة والكاش الدلالي معطّلة داخل عملية السكربت.
- ما بقي في `eval_actions027`: عروض 6–16 وطلب واحد وطلب إرجاع واحد واقتراحات ومحادثات و3 موظفين اصطناعيين بجلساتهم.

### الالتزامات والفرق

`85c2c3d3 feat(027): task 16 - plan-only call count (T121)` · `7b229c83 feat(027): task 16 - live eval and calibration (T122-T126)` · الوسم `rp/027-16-eval-before` على `e328f8a3` (لم يُعَد إنشاؤه، ولا وسم `-after`).

`git.exe diff --stat rp/027-16-eval-before..HEAD`:
```
 .../sharwa-front/.specify/memory/restore-points.md |   1 +
 .../specs/027-ai-actions-core/baseline/task-16.md  | 131 +++
 .../027-ai-actions-core/calibration/README.md      | 200 +++++
 .../calibration/actions-live-ar.json               |   2 +-
 .../calibration/actions-plan-ar.json               |   2 +-
 .../calibration/run-live-eval.py                   | 956 +++++++++++++++++++++
 .../specs/027-ai-actions-core/tasks.md             |  10 +-
 .../ai_support/management/commands/ai_actions.py   |  75 +-
 .../ai_support/tests/test_actions_intent.py        |  14 +
 9 files changed, 1383 insertions(+), 8 deletions(-)
```

### البوابات

| # | الأمر | الخرج |
|---|---|---|
| G1 | `manage.py check` | `System check identified no issues (0 silenced).` |
| G2 | `makemigrations --check --dry-run --noinput` | `No changes detected` |
| G3 | `test_layout` · `test_api_layout` · `test_route_table` (سجلات الانحدار) | `Ran 10 … OK` · `Ran 11 … OK` · `Ran 3 … OK` |
| G4 | `ai_actions --check --intent-report --plan-only` | `OK` · `مجموعة الرفض: 61/61` · `SC-013: متحقق` · `≤ 329` + «لم يُرسل أي نداء» |
| G5 | `test_config` · `test_agent_actions` · `test_actions_loop` · `test_actions_intent` (سجلات الانحدار) | `Ran 9` · `Ran 13` + `Ran 3` · `Ran 11` · `Ran 17`، كلها `OK` |
| G6 | الانحدار الكامل `-ToolsOff`، `C:\Users\Public\r027t16-exec` (PID 14764، مسجَّل عند `85c2c3d3`، 12:51 → 13:02) | `commands=129 tests=1560 nonzero=0 notOK=0 timeout=0 skipped=4` · من السجلات `logs=129 tests=1560 bad=0 skipped=4` · `mode=fast` · `battery_start=2` و`battery_end=2` · البصمة قبل وبعد `digest=6af3eac0…` |
| G7 | `npm run api:generate` | `Warnings: 40 (35 unique)` · `Errors:   2171 (426 unique)` · `diff --stat packages/api-client` فارغ (تحذيرا LF وحدهما) |
| G8 | `set TURBO_CACHE=local:r&& npm run build` | `exit=0` (94ث، أدناه) |
| G9 | `diff --stat <before>..HEAD` | الملفات المتوقعة وحدها |
| G10 | النداءات الحية | 155 ≤ 329 |

```
 Tasks:    4 successful, 4 total
Cached:    0 cached, 4 total
sharwa-saas:typecheck: scanned=810 classified=810 unclassified=0
 Tasks:    5 successful, 5 total
Cached:    0 cached, 5 total
```

الشجرة نظيفة عدا مجلد غير متتبَّع `Claude outputs/` ليس من عمل هذه المهمة ولم ألمسه.

- **اقتراح ذاكرة** (يضيفه المراجع إن رآه جديراً): القياس الحي داخل العملية: عدّاد على `DeepSeekProvider._post` محفوظ على القرص وحارس على `requests.Session.request`؛ محرك PDF (GTK) غير متاح على الجهاز؛ أدوار السكربت التمهيدية تُكتب بصياغة الواجهة نفسها.
- التقرير الكامل: `apps/sharwa-front/specs/027-ai-actions-core/baseline/task-16.md`.

## 4. المراجعة (المراجع)

### المهمة 15 — الحكم: ACCEPTED (الجولة 1)

⚠️ **ينتظر مراجعة المالك سطراً بسطر (AGENTS.md القاعدة 5)**: لا مصادقة ولا محافظ ولا Sharwa Pay ولا هجرة ولا منطق مخططات. للعلم وللمراجعة:

- **أول زر في الواجهة يصل إلى كتابة حقيقية**: `src/features/ai-actions/api.ts` (`confirmPendingAction` مع `Idempotency-Key`، و`cancelPendingAction`) و`use-pending-action.ts` و`idempotency.ts` (إعادة آلية بالمفتاح نفسه عند `TypeError` أو 502/504 وحدها، مرتان على الأكثر) و`components/action-confirmation-card.tsx`. المسار يمر عبر BFF `ai-actions` القائم من المهمة 14 **ولم يُعدَّل** (تحققتُ: صفر ملف تحت `src/app/api/bff/` في الفرق). خيار `refund_method` (`wallet`/`cash`) في الـ fixture منسوخ من الأداة الحقيقية `ai_actions/toolsets/orders_returns/returns.py:38`؛ الواجهة ترسل قيمة الحقل كما هي ولا مسار فيها يمس المحفظة أو الاسترداد.
- **AUTO-OPUS E-15.1 (غير حساس)**: `scripts/ai-support-check.ts:2043` عُدِّل وحده — اعتُمد بتفويض المالك (AUTO-OPUS E-15.1). قرأتُ الفرق: `390 1`، والسطر المحذوف هو 2043 وحده، والبديل يفحص البطاقة نفسها بزرّي `تأكيد الإصدار` و`إلغاء` بالدور والاسم ومدخلات `[data-field=delivery_method]`، وسطر `writes.length === 0` باقٍ حرفياً.
- **AUTO-FABLE E-15.2 (غير حساس)**: إعادة محاولة واحدة للبناء بعد `ENOSPC` بلا حذف — اعتُمد بتفويض المالك (AUTO-FABLE E-15.2). لا شيء حُذف.

**ما تحققتُ منه بنفسي** (التشغيل `20261128-041004`، دور المراجع):

- **الشروط المسبقة**: `git.exe status --short` فارغ · `HEAD=dec4d573` فوق `rp/027-15-ui-confirm-before` (يشير إلى `ac890dfd`) · لا وسم `-after` قبل القبول.
- **الفرق** `git.exe diff rp/027-15-ui-confirm-before..HEAD` قرأته كاملاً: 51 ملفاً (`1523 insertions(+), 21 deletions(-)`)، منها 36 لقطة في `027-15-ui-confirm/`؛ صفر ملف تحت `apps/sharwa-saas/` أو `packages/` أو `027-14-ui-cards/`. الانحراف `features/ai-actions/inputs.ts` مقبول (منطق صافٍ مشترك بين المكوّن والموجّه الوهمي والفحص غير المتصل). D-15.1: `Schemas["AiActionConfirmRequest"|"AiActionCancelRequest"]` أنواع الدوال، و`AiActionError`/`AiActionInputError`/`AiActionConflict` بـ `satisfies`. D-15.3: لا تحقق بديل عن الخادم، و`sendAttempt` لا يعيد بعد أي رد. T118: لا `<form>`، و`onKeyDown` يمنع Enter في `INPUT`، والزران `disabled` أثناء الطلب، والمنطقة `role="status" aria-live="polite"` والتركيز على عنوانها. لا `TODO` ولا `console.log`. T115–T120 مؤشَّرة ومطابقة؛ `baseline/task-15.md` موجود؛ نصف `-before` حاضر.
- `manage.py check` ⇒ `System check identified no issues (0 silenced).` · `makemigrations --check --dry-run --noinput` ⇒ `No changes detected`.
- `npm run typecheck --workspace=sharwa-frontend` ⇒ `exit=0` (`✓ Types generated successfully`، `tsc` بلا خطأ).
- `ai-support-check.ts --offline --only=027` ⇒ `exit=0 ✓=273 ✗=0` (منها فحوص O-16 السبعة: مفتاح أول · الطول 16…80 · المفتاح نفسه عند فشل الشبكة · وعند 502/504 · الإعادات محدودة · مفتاح جديد بعد 400 وتعديل · لا إعادة بعد رد حاسم).
- **فحوص الخادم** (خادم Next خاص على 3152 بـ `set SHARWA_MOCKS=on&&`، أوقفتُ شجرته بعدها ولا مستمع باقٍ): `--only=027` ⇒ `exit=0 secs=138 ✓=359 ✗=0`، تشمل للأدوات الثلاث: `one POST confirm {version: 1} with a 16…80 key` · `400 … then it runs, with a NEW key` · `stale_preview: the refreshed card, and nothing re-sent by itself` · `410: shown expired` · `409 already_resolved: the card's real state` · `cancel: one POST {version} and no key` · `the outcome is in a live region and its title has the focus`؛ ثم `a network failure: re-sent once by itself with the SAME key` · `Enter in a text field, a quantity or a choice sends nothing` · `no console errors`. و`--only=023` ⇒ `✓=300` · `--only=024` ⇒ `✓=290` · `--only=026` ⇒ `✓=305` · `--only=021` ⇒ `✓=324`، كلها `✗=0`. `--only=021` أعاد كتابة 9 لقطات في `021-06-route-card/` فاستعدتُها بـ `git.exe restore`.
- **اللقطات (G8)**: أعدتُ `--only=027-confirm-shots` ⇒ `exit=0 ✓=281 ✗=0`، ستة أسطر `six states shot, no horizontal scroll` و`✓ no console errors`. فحصتُ بعيني `pending-desktop-1440.png` و`return-lines-mobile-390.png`: الحقول والعدّ التنازلي والزران بنص الخادم، لا تمرير أفقي. اختلفت 14 لقطة بالبايت (العدّ التنازلي)، فاستعدتُ المجلد بـ `git.exe restore`؛ `027-14-ui-cards/` لم يتغير.
- **الانحدار الكامل**: `regression-check --role review` ⇒ `reuse=false` (لا ملف مرافق). أطلقته بنفسي: `run-baseline.ps1 -ToolsOff -OutDir C:\Users\Public\r027t15-review` (PID 9340، مسجَّل عند `dec4d573`، 06:58:02 → 07:11:52، `mode=fast`، `battery_start=2` و`battery_end=2`، بصمة قاعدة الاختبار قبل وبعد متطابقة `digest=6af3eac0…`).
  - من `summary.tsv`: `commands=129 tests=1559 nonzero=0 notOK=0 timeout=0 skipped=4`.
  - من سجلات الوحدات (129 ملف `.err.log`): `logs=129 tests=1559 bad=0 skipped=4`، وقائمة الوحدات مطابقة لـ `_fast.tsv` — **مطابق لخط الأساس** (1559 · 129 · `skipped=4`). صفر `TIMEOUT`.
  - الحراس: `api.core.tests.test_api_layout Ran 11 … OK` ضمن الانحدار.
- `npm run api:generate` ⇒ `exit=0` · `Warnings: 40 (35 unique)` · `Errors:   2171 (426 unique)` (خط الأساس)، ثم `git.exe diff --stat packages/api-client` ⇒ فارغ (تحذيرا LF وحدهما؛ استعدتُ الملفين).
- `set TURBO_CACHE=local:r&& npm run build`: **المحاولة الأولى فشلت بـ `ENOSPC`** في `sharwa-docs#build` (`Tasks: 3 successful, 4 total`، المتاح قبلها 5372MB) — بيئي لا برمجي، ولم أحذف شيئاً. **إعادة محاولة واحدة** بالأمر نفسه (المتاح 5156MB) ⇒ `exit=0` في 80ث:
  ```
   Tasks:    4 successful, 4 total
  Cached:    1 cached, 4 total
  sharwa-saas:typecheck: scanned=810 classified=810 unclassified=0
   Tasks:    5 successful, 5 total
  Cached:    1 cached, 5 total
  ```
  المتاح بعدها 4973MB. الشجرة نظيفة. السجلان: `C:\Users\Public\r027t15-review-build.log` و`…-build2.log`.
- **القبول**: `e328f8a3 chore(rp): accept 027 task 15` (ملف واحد: `restore-points.md`) = `rp/027-15-ui-confirm-after` (وسم موثَّق).

**ملاحظات لا تمنع القبول (تُحمل إلى المهام اللاحقة):**

- O-15.1: نص «راجع التفاصيل ثم أكّد من البطاقة.» يبقى تحت البطاقة بعد حسمها (من البث) — يُذكر في المهمة 17.
- O-15.2: الوضع الحي يحتاج `ai-actions` في `SHARWA_LIVE_MODULES`؛ لم يُعدَّل `.env` — قرار المالك عند التشغيل الحي.
- ما كتبه العضو في الحقول يضيع بإغلاق اللوحة أو عند `stale_preview` (يبدأ من افتراضيات الخادم) — سلوك مقصود موثَّق.
- ⚠️ **بيئة**: القرص `C:` على حافة الامتلاء (نحو 5GB، 99%) و`ENOSPC` تكرر في البناء مرتين اليوم. التوصية للمالك: تفريغ `C:\sharwa-platform\.turbo\cache` (نحو 291GB حسب تقدير المنفّذ) بقراره هو قبل المهمة 16. لم أحذف شيئاً، وسجلات `C:\Users\Public\r027t15-*` باقية.

القرارات المطبَّقة في المهمة 15: AUTO-OPUS E-15.1 (أ) — اعتُمد بتفويض المالك (AUTO-OPUS E-15.1) · AUTO-FABLE E-15.2 (ب) — اعتُمد بتفويض المالك (AUTO-FABLE E-15.2). لا قرار مفوَّض موسوم «حساس».

Checkpoint 3 (`sharwa-skill.md`): نصه الحرفي يقرؤه المالك من المهارة؛ «تسليم: نفّذ» للمهمة 16 هو موافقته عليه (البروتوكول §1، التكييف 2).

### المهمة 16 — قبل البدء

**ما فحصتُه من الاختبارات القائمة**: الخطوة الأولى (T121، صفر نداء) لا تكسر اختباراً. الخطوة الثانية قد تكسر إن غيّرت المعايرة القيم الافتراضية:

- `apps/sharwa-saas/ai_actions/tests/test_config.py:52-58` (`test_defaults_match_the_data_model`): `(max_steps, …) == (4, 2, 1, 2)` و`(plan_timeout, plan_max_tokens, …) == (4.0, 400, 20)`.
- `apps/sharwa-saas/ai_support/tests/test_agent_actions.py:136`: `≤ 5  # ≤ MAX_STEPS + 1`.
- حدود `test_config.py:15-39` (1 ≤ `MAX_STEPS` ≤ 6، `0 < PLAN_TIMEOUT ≤ 10`، `PLAN_MAX_TOKENS ≥ 50`) لا تنكسر بقيم داخل الحدود.

لذلك D-16.2: لا تغيير للافتراضيات بلا `OWNER-DECISION` جديد.

**نقاط التوقف المخطَّطة**: T121 «توقف لموافقة المالك (P-2)» على عدد النداءات (`tasks.md` المهمة 16 وسطر «نقاط توقف إضافية للمالك … عند T121»). الخطوة الأولى تنتهي هناك بـ `STOP-POINT: P-2` و`OWNER-DECISION: E-16.1`؛ ميزانية النداءات الحية قرار المالك شخصياً ولا يأذن بها أي تفويض آلي.

## 5. السجل
| الوقت | من | الانتقال | ملاحظة |
|---|---|---|---|
| 2026-11-27 18:45 | Desktop | تجهيز المهمة 12 في §1–§2، و`STATUS` يبقى `READY_FOR_REVIEW` | قرار المالك E-12.1 مطلوب: مُرسِل T132 يكسر `products/test_beat_fanout.py:73` (27 ⇒ 28). بلا هجرة |
| 2026-11-27 19:14 | المالك | قرار المالك `E-12.1` (OWNER-DECISION) ⇒ `READY_FOR_CODE` | عبر Claude Hub · أعتمد E-12.1 كما هو مقترح: تعديل سطر العدّ الواحد في apps/sharwa-saas/products/test_beat_fanout.py ليتوافق مع المهمة 12. |
| 2026-11-27 20:00 | Code | من `READY_FOR_CODE` إلى `READY_FOR_REVIEW` (المهمة 12، التشغيل `20261127-191429`) | BLOCKED · قرار `E-12.2` مطلوب (`test_beat_fanout.py:73` ⇒ 30) · `ede3aecd` (T096) والباقي غير ملتزَم · 1516 اختباراً بصفر فشل · البناء 4/4 + 5/5 بعد `ENOSPC` |
| 2026-11-27 22:59 | Code | من `READY_FOR_CODE` إلى `READY_FOR_REVIEW` (المهمة 12، التشغيل `20261127-224139`) | `2487335a` · `E-12.2` مطبَّق · 1516 اختباراً في 125 أمراً بصفر فشل وصفر `TIMEOUT` و`skipped=4` · البناء 4/4 + 5/5 |
| 2026-11-27 23:25 | Desktop | المهمة 12: `READY_FOR_REVIEW` إلى **مقبولة** (الجولة 1، التشغيل `20261127-224139`) | مراجعة مستقلة: الفرق كاملاً · `check`/`makemigrations` نظيفان · `spectacular` 40 · 2171 كخط الأساس · الانحدار `-ToolsOff` على الشاحن أُعيد (PID 39396، `r027t12-review`) = 1516 في 125 أمراً بصفر فشل وصفر `TIMEOUT` و`skipped=4` · `test_beat_fanout`/`test_tasks_package` 8 + 8 و`api.orders` 11 + 7 + 8 OK · `api:generate` يطابق المُلتزَم · البناء 4/4 + 5/5. التزام القبول `47b5ac48` = `rp/027-12-api-after` |
| 2026-11-27 23:25 | Desktop | تجهيز المهمة 13 في §1–§2، و`STATUS` يبقى `READY_FOR_REVIEW` | قرارات المالك مطلوبة: E-13.1 (موضع أمر `ai_actions` مقابل حارس FR-003) · E-13.2 (قائمة P-2 ونقطة التوقف بعد T100) · E-13.3 (باني بطاقة الاقتراح المعلّق). بلا هجرة |
| 2026-11-27 23:25 | Loop | قرار تلقائي `E-13.1` (OPUS) ⇒ `READY_FOR_CODE` | التشغيل `20261127-224139` · before_tag_exists=false · since_before=0 · since_base=0 · يُعتمد الخيار (أ): يوضع أمر الإدارة `ai_actions` في `ai_support/management/commands/ai_actions.py` بالاسم نفسه ومفاتيحه الخمسة (`--check` و`--describe` و`--poli |
| 2026-11-27 23:36 | المالك | قرار المالك `E-13.2` (OWNER-DECISION) ⇒ `READY_FOR_CODE` | عبر Claude Hub · أعتمد E-13.2 بالخيار (أ): اعتماد القائمة كما هي وتغيير حقل status وحده إلى «اعتمدها المالك»، والتوقف بعد T100 فقط إذا لم يتحقق SC-013 حرفياً، وإلا إكمال المهمة  |
| 2026-11-28 04:12 | AUTO-FABLE | قرار مفوَّض `E-13.3` (§4، المستوى 2) ⇒ `READY_FOR_CODE` | التشغيل `20261128-041004` · يُعتمد الخيار (أ) بصيغة محدَّدة: يُنقل باني بطاقة الاقتراح غير المنفَّذ من `apps/sharwa-saas/api/ai_actions/serializers.py` إلى `apps/sharwa-saas/ai_actions/cor |
| 2026-11-28 04:48 | Code | `READY_FOR_CODE` -> `READY_FOR_REVIEW` (027 task 13, run `20261128-041004`) | `4bdc86d1` · 1559 tests / 129 commands, 0 fail, 0 TIMEOUT, skipped=4 · build 4/4 + 5/5 · SC-013 met |
| 2026-11-28 05:05 | Desktop | المهمة 13: `READY_FOR_REVIEW` إلى **مقبولة** (الجولة 1، التشغيل `20261128-041004`) | مراجعة مستقلة: الفرق كاملاً · `check`/`makemigrations` نظيفان · `--intent-report` أُعيد: SC-013 متحقق · الانحدار `-ToolsOff` على الشاحن أُعيد (PID 48020، `r027t13-review`) = 1559 في 129 أمراً بصفر فشل وصفر `TIMEOUT` و`skipped=4` (سطر `test_tools_diagnostics_a` سقط من `summary.tsv`، وسجلّه `Ran 28 … OK`) · `test_beat_fanout`/`test_tasks_package` 8 + 8 OK · `api-client` بلا فرق · البناء 4/4 + 5/5. التزام القبول `3570c541` = `rp/027-13-channel-after` |
| 2026-11-28 05:05 | Desktop | تجهيز المهمة 14 في §1–§2 ⇒ `READY_FOR_CODE` | واجهة فقط، بلا هجرة، صفر نداء حي، لا قرار مطلوب من المالك، لا فحص قائم ينكسر |
| 2026-11-28 05:30 | Code | `READY_FOR_CODE` -> `READY_FOR_REVIEW` (027 task 14, run `20261128-041004`) | BLOCKED, E-14.1: products/DOMAINS.md regeneration needed; nothing committed; G1-G7, G9, G12 green; build fails at lint:domains; full regression not run |
| 2026-11-28 05:29 | AUTO-FABLE | قرار مفوَّض `E-14.1` (§3، المستوى 2) ⇒ `READY_FOR_CODE` | التشغيل `20261128-041004` · يُعتمد الخيار (أ): يُؤذن للمنفّذ بإعادة توليد الخريطة `apps/sharwa-saas/products/DOMAINS.md` بالمولّد وحده (`gen_domains_map.py --write`) وضمّ هذا الملف الواحد  |
| 2026-11-28 05:46 | Code | `READY_FOR_CODE` -> `READY_FOR_REVIEW` (027 task 14, run `20261128-041004`) | `f085bff7` · E-14.1 applied · 1559 tests / 129 commands, 0 fail, 0 TIMEOUT, skipped=4 · build 4/4 + 5/5 |
| 2026-11-28 06:12 | Desktop | المهمة 14: `READY_FOR_REVIEW` إلى **مقبولة** (الجولة 1، التشغيل `20261128-041004`) | مراجعة مستقلة: الفرق كاملاً · `check`/`makemigrations` نظيفان · `typecheck` نظيف · `--offline` 238 لكل قسم · فحوص الخادم 027 ‏262، 023 ‏265، 024 ‏255، 026 ‏270، 021 ‏289 بصفر فشل · الانحدار `-ToolsOff` على الشاحن أُعيد (PID 45396، `r027t14-review`) = 1559 في 129 أمراً بصفر فشل وصفر `TIMEOUT` و`skipped=4` · `api-client` بلا فرق · البناء 4/4 + 5/5. التزام القبول `ac890dfd` = `rp/027-14-ui-cards-after` |
| 2026-11-28 06:12 | Desktop | تجهيز المهمة 15 في §1–§2، و`STATUS` يبقى `READY_FOR_REVIEW` | قرار المالك E-15.1 مطلوب: بطاقة التأكيد التفاعلية تكسر `scripts/ai-support-check.ts:2043` («the proposal is read-only here … (task 15)»). بلا هجرة، صفر نداء حي |
| 2026-11-28 06:14 | AUTO-OPUS | قرار مفوَّض `E-15.1` (§4، المستوى 1) ⇒ `READY_FOR_CODE` | التشغيل `20261128-041004` · يُعتمد الخيار (أ) بتفويض المالك (AUTO-OPUS E-15.1). في المهمة 15 يُعدَّل سطر الفحص `apps/sharwa-front/scripts/ai-support-check.ts:2043` وحده، فيصير فحصاً لبطاقة |
| 2026-11-28 06:50 | Code | `READY_FOR_CODE` -> `READY_FOR_REVIEW` (027 task 15, run `20261128-041004`) | BLOCKED, E-15.2: `npm run build` failed with `ENOSPC` after a last fix; nothing committed; T115-T119 done; G1-G10 green (1559 / 129, 0 fail, 0 TIMEOUT, skipped=4) |
| 2026-11-28 06:51 | AUTO-FABLE | قرار مفوَّض `E-15.2` (§3، المستوى 2) ⇒ `READY_FOR_CODE` | التشغيل `20261128-041004` · يُعتمد الخيار (ب) بتفويض المالك (AUTO-FABLE E-15.2): إعادة محاولة واحدة لـ G11 بالأمر نفسه `set TURBO_CACHE=local:r&& npm run build` بلا حذف أي شيء. لا يُؤذن بح |
| 2026-11-28 06:55 | Code | `READY_FOR_CODE` -> `READY_FOR_REVIEW` (027 task 15, run `20261128-041004`) | `dec4d573` · E-15.2 applied: one build retry passed 4/4 + 5/5, nothing deleted · G9 from the previous step: 1559 tests / 129 commands, 0 fail, 0 TIMEOUT, skipped=4 |
| 2026-11-28 07:35 | Desktop | المهمة 15: `READY_FOR_REVIEW` إلى **مقبولة** (الجولة 1، التشغيل `20261128-041004`) | مراجعة مستقلة: الفرق كاملاً · `check`/`makemigrations` نظيفان · `typecheck` نظيف · `--offline` 273 · فحوص الخادم 027 ‏359، 023 ‏300، 024 ‏290، 026 ‏305، 021 ‏324 بصفر فشل · `027-confirm-shots` بصفر أخطاء console · الانحدار `-ToolsOff` على الشاحن أُعيد (PID 9340، `r027t15-review`) = 1559 في 129 أمراً بصفر فشل وصفر `TIMEOUT` و`skipped=4` · `api-client` بلا فرق · البناء 4/4 + 5/5 بعد إعادة محاولة واحدة لـ `ENOSPC` بلا حذف. التزام القبول `e328f8a3` = `rp/027-15-ui-confirm-after` |
| 2026-11-28 07:35 | Desktop | تجهيز المهمة 16 في §1–§2 ⇒ `READY_FOR_CODE` | الخطوة الأولى T121 وحدها، صفر نداء، تنتهي عند `STOP-POINT: P-2` بقرار المالك E-16.1 على عدد النداءات والميزانية. بلا هجرة. D-16.2: تغيير الافتراضيات يكسر `test_config.py:52-58` و`test_agent_actions.py:136` ⇒ قرار مالك |
| 2026-11-28 11:27 | Code | `READY_FOR_CODE` -> `READY_FOR_REVIEW` (027 task 16 step 1, run `20261128-110708`) | `85c2c3d3` · STOP-POINT P-2 · E-16.1 (call budget, owner only) · 1560 tests / 129 commands, 0 fail, 0 TIMEOUT, skipped=4 · build 4/4 + 5/5 · zero live calls |
| 2026-11-28 11:31 | المالك | قرار المالك `P-2` (STOP-POINT) ⇒ `READY_FOR_CODE` | عبر Claude Hub · أعتمد P-2 بالسقف المحدد في المواصفة؛ أكمل T121–T126. |
| 2026-11-28 12:27 | AUTO-FABLE | قرار مفوَّض `E-16.1` (§3، المستوى 2) ⇒ `READY_FOR_CODE` | التشغيل `20261128-122454` · يُعتمد الخيار (أ) بتفويض المالك (AUTO-FABLE E-16.1): سقف 329 نداءً حياً للخطوة الثانية من المهمة 16 (T122 ≤ 205 · T123 ≤ 24 · T124 ≤ 100) على النموذج `deepseek- |
| 2026-11-28 13:06 | Code | `READY_FOR_CODE` -> `READY_FOR_REVIEW` (027 task 16 step 2, run `20261128-122454`) | `7b229c83` · BLOCKED, E-16.2 (T124 unmet: fixed refusal v16–v18; SC-004 literal) · 155/329 live calls · 1560 tests / 129 commands, 0 fail, 0 TIMEOUT, skipped=4 · build 4/4 + 5/5 |
