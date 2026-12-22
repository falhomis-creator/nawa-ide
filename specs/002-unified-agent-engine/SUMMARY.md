# 002 — محرك الوكيل الموحّد (سجل إغلاق)

- **الحالة:** مغلقة (2026-12-23) · **الفرع:** `002-unified-agent-engine` · **الأساس:** `feat/nawa-phase1` @ `ac34169`
- **الالتزامات:** `7d0dc98..` التزام الإغلاق (10 التزامات: وثيقتان، ثم التزام لكل مهمة)

| الالتزام | المهمة | المحتوى |
|---|---|---|
| `7d0dc98` · `92aa01b` | — | بروتوكول Spec-Kit Lite وفهرس المواصفات، ثم `spec.md` و `plan.md` و `tasks.md` لـ 002 |
| `de68b24` | 1 | استخراج نواة `agent/` من `chat_module.py` (نقل بحت) |
| `6262d47` | 2 | أوضاع الوكيل `ask` / `plan` / `agent` / `debug` |
| `6b7eed9` | 3 | نقاط الاسترجاع: التقاط، فرق، استرجاع قابل للتراجع |
| `73a0252` | 4 | فاصل `<think>` لمحوّل OpenAI-compat |
| `51ed3b8` | 5 | اكتشاف Spec-Kit ومحلّل `tasks.md` (قراءة فقط) |
| `b829723` | 6 | جسر التنفيذ: السياق، التشغيل، التعليم، التحقق |
| `ec097c3` | 7 | الواجهة بهوية Warm Minimalist: ثلاثة أعمدة، الأوضاع، النقاط، بطاقة `Progress` |
| التزام الإغلاق | 8 | اختبارات التكامل الشامل، ربط الطقوم في البوابة، هذا السجل |

## ما أُنجز (الركائز الخمس)

1. **نواة `agent/`:** حلقتا الأدوات والمنفّذ والموافقات وحارس Claude CLI خرجت من `chat_module.py` إلى حزمة مستقلة لا تستورد `chat_module` ولا `server`. `chat_module.py`: 2,837 ← **2,467** سطراً مع كل ما أُضيف بعدها (الحد 2,650). `server.py`: 1,952 ← **1,956** (+4).
2. **أوضاع الوكيل:** لكل وضع أدواته وسقف صلاحيته وتعليمته، بالطريقة نفسها على المزوّدين الأربعة. الوضع **يضيّق** الصلاحية ولا يرفعها إلى `auto` أبداً؛ وغياب الوضع = السلوك السابق حرفياً. `debug` يطلب موافقة على كل تعديل ملف حتى في `auto`.
3. **نقاط الاسترجاع:** لقطة لكل ملف قبل أول تعديل له في الدور (أدوات HTTP وحارس CLI)، فشلها يمنع التعديل (fail-closed). فرق بين النقطة والقرص، واسترجاع بمعاينة (`dry_run`) يحفظ أولاً «نقطة أمان» فيمكن التراجع عنه. الاسترجاع يمر على فحوص جذر المشروع والملفات الحساسة نفسها.
4. **فاصل `<think>`:** وسم في بداية نص محوّل OpenAI-compat يصير كتلة تفكير مطويّة ولا يُعاد إرساله للنموذج؛ إعداد لكل حساب (`think_tags`: `auto` / `off`) بمفتاح في نموذج الحساب.
5. **Spec-Kit داخل Nawa IDE:** اكتشاف `specs/NNN-slug/` حتى ثلاثة مستويات داخل المشاريع المسجلة والمجلدات المحفوظة فقط؛ محلّل للصيغة العربية (ومنها `16-ب`) والإنجليزية مطابق لمحلّل `bin/handoff_tool.py` (289 رأساً في 32 مواصفة حقيقية، 0 اختلاف). تشغيل أي مهمة بنقرة على أي حساب وموديل بسياق مضغوط داخل ميزانية؛ النموذج **يقترح** البنود المنجزة والمالك يؤكد التعليم (بايت واحد لكل بند، بنقطة استرجاع)؛ والتحقق يشغّل الأمر المكتوب في `tasks.md` وحده عبر `classify_command`. لا تُقرأ ولا تُكتب حالة handoff ولا أقفالها، واللوحة للقراءة فقط أثناء عمل حلقته.

**الواجهة (المهمة 7):** هوية Claude Desktop Warm Minimalist — رموز سمة في `static/index.html` (فاتح دافئ افتراضي + داكن بزر يُحفظ) تتبعها أصناف Tailwind القائمة؛ ثلاثة أعمدة (شريط جانبي بالمبدّل «محادثة · الأرشيف · المشاريع» والمشاريع ومحادثاتها وبطاقة الحساب · بطاقة `Progress` و `Used in this session` · المحادثة)؛ مربّع إدخال عائم وتحته منتقي الموديل والجهد ومنتقي الوضع الواحد مع `Auto`؛ الأدوات سطر واحد بعدّاد حي؛ شارة النقطة ونافذة الفرق والاسترجاع بإشعار «تراجع».

## المعمارية

اتجاه الاعتماد: `server.py → chat_module.py → agent/ → providers/`، و `agent/ → project_tools.py` (يفرضه `tests/test_e2e.py`).

| الملف | الدور |
|---|---|
| `agent/executor.py` · `approvals.py` | تنفيذ نداءات الأدوات داخل جذر المشروع، وبطاقة الموافقة |
| `agent/loop.py` · `anthropic_loop.py` | حلقة الأدوات للمحوّلات، وحلقة Anthropic API (نُقلتا كما هما؛ توحيدهما في 003) |
| `agent/cli_gate.py` | حارس Claude CLI: طلبات الإذن عبر stdio إلى بطاقة الموافقة نفسها |
| `agent/modes.py` | ملفات الأوضاع، `resolve` (حصر الصلاحية)، أعلام CLI |
| `agent/checkpoints.py` | `Store` (التخزين، الفرق، الاسترجاع، الاحتفاظ) و `Recorder` (التقاط الدور) |
| `agent/turn_context.py` | خطّاف سياق الدور: نص يُلحق بالسياق، فرض النقطة، مسارات محمية، وسوم للحدث والحفظ — يعيد 003 استعماله لـ `@mentions` |
| `agent/speckit.py` · `speckit_run.py` | الاكتشاف والمحلّل (قراءة فقط)، ثم تركيب السياق والتشغيل والتعليم والتحقق |
| `agent/routes.py` | مسارات `/api/agent/*` و `/api/speckit/*` وملفا الواجهة |
| `providers/think_split.py` | آلة حالة تفصل `<think>` أثناء البث |
| `static/agent.js` · `speckit.js` | `window.HubAgent` و `window.HubSpecKit`؛ `static/chat.js` هيكل الأعمدة الثلاثة وجسر صغير إليهما |

**التخزين:** `data/checkpoints/<ws>/` (`index.json`، `cp/<id>.json`، `blobs/`؛ `0600`، خارج Git) · `conversations.workspace_json` يحمل `agent_mode` اختيارياً · `meta` الرد: `agent_mode` و `checkpoint` و `speckit.result` · `meta` رسالة المستخدم: `turn_context` · إعدادات جديدة: `agent_mode`، `checkpoints`، `checkpoint_keep`، `speckit_context_budget` · حقل حساب اختياري `think_tags`.

## المسارات المضافة

- **الوكيل:** `GET /api/agent/config` · `GET /api/agent/checkpoints` · `GET /api/agent/checkpoints/{id}` · `GET …/{id}/diff` · `POST …/{id}/restore` · `DELETE …/{id}`
- **Spec-Kit:** `GET /api/speckit/roots` · `GET /api/speckit/specs` · `GET /api/speckit/spec` · `GET /api/speckit/doc` · `POST /api/speckit/context` · `POST /api/speckit/run` · `POST /api/speckit/mark` · `POST /api/speckit/verify`
- **الواجهة:** `GET /agent-ui.js` · `GET /speckit-ui.js`
- **حقول اختيارية في مسارات قائمة:** `agent_mode` في الإرسال وإعادة المحاولة ومساحة عمل المحادثة؛ `think_tags` في `POST` و `PATCH /api/providers/accounts`. أحداث بث جديدة: `checkpoint_created` و `checkpoint_file`، و `agent_mode` في `start`.

## الاختبارات عند الإغلاق (كلها offline)

| الأمر | النتيجة |
|---|---|
| `python -m unittest tests.test_agent tests.test_think_split tests.test_speckit tests.test_ui tests.test_e2e tests.test_providers tests.test_chat tests.test_archive` | 266 نجحت، 0 فشلت |
| `bash tests/run_tests.sh` (تسلسلياً) | 196 نجحت، 0 فشلت |
| طقوم `server_v4*` و `tool_v3x` / `tool_v4*` | 141 نجحت، 0 فشلت (9 طقوم، ومنها `server_v3`) |
| فحص الدخان الاختياري `tests/ui/smoke.js` (jsdom، خارج البوابة) | 60 فحصاً، 0 أخطاء JavaScript |

الطقوم الجديدة: `test_agent` · `test_think_split` · `test_speckit` · `test_ui` · `test_e2e`، وكلها مربوطة في سيناريو `nawa-providers-and-chat` من `tests/run_tests.sh`. لم يُعدَّل أي اختبار كان قائماً قبل 002، ولم يُمس `bin/handoff_tool.py`.

## المؤجَّل والمعروف

التفصيل في `spec.md` §8 (B-1 … B-16). الأهم:

- **لم يُستدعَ أي مزوّد حقيقي، ولم تُفحص الواجهة بصرياً في متصفح:** الفحص ثابت (`tests/test_ui.py`) وفحص دخان jsdom؛ المعاينة البصرية (التباين، التخطيط على الشاشات الضيقة) يدوية عند المالك (B-14).
- **إلى 003:** توحيد حلقتي الأدوات، `@mentions` على خطّاف `turn_context`، MCP Client، Auto-Compaction، OpenAI Responses API، بث مخرجات أمر التحقق وإيقافه (B-8).
- حماية `tasks.md` و `HANDOFF.md` و `.claude/` في دور Spec-Kit تغطي أدوات التعديل لا أوامر الصدفة في `auto` (B-7) · آثار الأوامر على الملفات لا تُلتقط في النقاط (B-2) · تعديل يسمح به Claude Code بقاعدة `allow` في إعداداته لا يمر على اللوحة (B-3).
- LTR يقلب هيكل المحادثة والنصوص ما زالت عربية (B-13) · قائمة المواصفات على قرص ويندوز بطيئة نسبياً (B-10) · الأقسام العامة ذات checkboxes تُعرض وتُعلَّم ولا تُشغَّل (B-11).
