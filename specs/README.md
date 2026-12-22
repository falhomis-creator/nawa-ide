# فهرس المواصفات وخارطة الطريق — Nawa IDE

كل عمل على Nawa IDE يمر عبر مواصفة (Spec-Kit Lite). بروتوكول التنفيذ في [`CLAUDE.md`](../CLAUDE.md) (قسم *Spec-Kit Execution Protocol*).

## المواصفات

| المواصفة | الحالة | الفرع | المحتوى |
|---|---|---|---|
| [`001-unified-providers`](001-unified-providers/SUMMARY.md) | **مغلقة** | `feat/nawa-phase1` | حزمة `providers/`: أي حساب وأي موديل (Claude CLI بحسابات معزولة، Anthropic API، OpenAI-compatible، Gemini) بحلقة أدوات وموافقات واحدة. |
| [`002-unified-agent-engine`](002-unified-agent-engine/SUMMARY.md) | **مغلقة** | `002-unified-agent-engine` | حزمة `agent/`: نواة الوكيل المستخرجة من `chat_module.py` · أوضاع الوكيل (`ask` / `plan` / `agent` / `debug`) · نقاط الاسترجاع (Checkpoints) · فاصل `<think>` · Spec-Kit داخل الـ IDE (تشغيل مهمة بنقرة) · واجهة الأعمدة الثلاثة بهوية Warm Minimalist. |
| [`003-context-mcp-compaction`](003-context-mcp-compaction/spec.md) | **قيد التنفيذ** (3 جولات، 10 مهام) | `003-context-mcp-compaction` | `@mentions` (`@file` / `@folder` / `@git` / `@archive` / `@spec` / `@map`) وخريطة مستودع خفيفة على خطّاف `turn_context` · توحيد حلقتي الأدوات · عدّاد السياق و Auto-Compaction · OpenAI Responses API · عميل MCP موحّد (`mcp_client/`) يمر على بوابة الموافقة مع استيراد خوادم Claude Desktop · مرآة Claude (`sync/`): جلسات Code المحلية، مجلد التصدير والذاكرة السحابية، ونقطة مزامنة مع إضافة متصفح. |
| `004-ide-workspace-shell` | مخططة | — | واجهة Vite + React: Monaco (تبويبات، Diff Editor، Ctrl+K)، شجرة الملفات، بحث ripgrep، لوحة Git، طرفية PTY عبر `xterm.js`.، ومعها `@terminal` وبث مخرجات أمر التحقق (مرحَّلان من 003). |
| `005-scale-desktop` | فكرة | — | `tree-sitter` Repo Map موسّع، وصول آمن عبر LAN/WireGuard، مُغلِّف سطح مكتب خفيف. |

## حدود 002 و 003 (ولماذا)

- **002 = «كيف يُنفَّذ الدور بأمان»:** من يملك حلقة الأدوات، وما المسموح في كل وضع، وكيف يُتراجع عن التعديل، وكيف تُشغَّل مهمة مواصفة بنقرة.
- **003 = «ماذا يرى النموذج»:** مصادر السياق (`@mentions`، MCP، Repo Map) وضغطه (Compaction).
- نقطتان عدّلتُ فيهما الحد المقترح:
  1. **خطّاف حقن سياق الدور (`turn_context`) يُبنى في 002** لأن تشغيل مهمة Spec-Kit يحتاجه؛ و 003 يعيد استعماله لـ `@mentions` بدل بناء مسار ثانٍ.
  2. **توحيد حلقتي الأدوات (Anthropic والمحوّلات) مؤجَّل إلى 003:** في 002 تُنقلان كما هما (نقل بحت). التوحيد يمس كاش Anthropic وتوقيع التفكير، ومكانه الطبيعي مع Compaction لأن كليهما يعيد بناء تاريخ الرسائل.

## المرحَّل إلى 003 وما بعدها (غير منفَّذ بعد)

| البند | أين |
|---|---|
| ~~فصل `<think>` من النص~~ · ~~تقليص `chat_module.py`~~ (من 001) | أُنجزا في 002 (المهمتان 4 و 1) |
| توحيد حلقتي الأدوات (`agent/loop.py` و `agent/anthropic_loop.py`) | 003 — مع Compaction |
| `@mentions` على خطّاف `agent/turn_context.py` (بُني في 002 لتشغيل مهام Spec-Kit) | 003 |
| بث مخرجات أمر التحقق وإيقافه (اليوم داخل الطلب بمهلة 30 دقيقة) · `@terminal` | 004 مع الطرفية (`OD-003.17`) |
| ترجمة إنجليزية كاملة للواجهة (LTR يقلب الهيكل فقط) · فحص بصري آلي للواجهة | 004 |
| بقية مؤجَّل 002 | `002-unified-agent-engine/spec.md` §8 (B-1 … B-16) |
| OpenAI Responses API (نماذج GPT الحديثة ترفض الأدوات مع التفكير على Chat Completions) | 003 |
| تجربة حيّة لكل مزوّد (لم يُستدعَ أي مزوّد حقيقي في الاختبارات) | يدوية، عند المالك |

## الاصطلاحات

- المجلد: `specs/NNN-<slug>/` وفيه `spec.md` و `plan.md` و `tasks.md` (و `SUMMARY.md` عند الإغلاق).
- المعرّفات: متطلبات `FR-xxx` · معايير قبول `AC-x.y` · حراس `G-xx` · قرارات مفتوحة `OD-NNN.x` · بنود المهام `T001…`.
- صيغة `tasks.md`: `## المهمة N — العنوان` ثم بنود `- [ ] T001 …` في أول السطر — وهي الصيغة التي يقرؤها `bin/handoff_tool.py` ومحلّل Spec-Kit المدمج.
