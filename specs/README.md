# فهرس المواصفات وخارطة الطريق — Nawa IDE

كل عمل على Nawa IDE يمر عبر مواصفة (Spec-Kit Lite). بروتوكول التنفيذ في [`CLAUDE.md`](../CLAUDE.md) (قسم *Spec-Kit Execution Protocol*).

## المواصفات

| المواصفة | الحالة | الفرع | المحتوى |
|---|---|---|---|
| [`001-unified-providers`](001-unified-providers/SUMMARY.md) | **مغلقة** | `feat/nawa-phase1` | حزمة `providers/`: أي حساب وأي موديل (Claude CLI بحسابات معزولة، Anthropic API، OpenAI-compatible، Gemini) بحلقة أدوات وموافقات واحدة. |
| [`002-unified-agent-engine`](002-unified-agent-engine/spec.md) | **قيد التنفيذ** (القرارات معتمدة · المهام 1–4 من 8 منجزة) | `002-unified-agent-engine` | استخراج نواة `agent/` من `chat_module.py` · أوضاع الوكيل (`ask` / `plan` / `agent` / `debug`) · نقاط الاسترجاع (Checkpoints) · فاصل `<think>` · ميزة Spec-Kit داخل الـ IDE. |
| `003-context-mcp-compaction` | مخططة | — | `@mentions` (`@file` / `@folder` / `@git` / `@terminal` / `@archive`) · MCP Client موحّد يمر على بوابة الموافقة · Auto-Compaction · Repo Map · توحيد حلقتي الأدوات · OpenAI Responses API. |
| `004-ide-workspace-shell` | مخططة | — | واجهة Vite + React: Monaco (تبويبات، Diff Editor، Ctrl+K)، شجرة الملفات، بحث ripgrep، لوحة Git، طرفية PTY عبر `xterm.js`. |
| `005-scale-desktop` | فكرة | — | `tree-sitter` Repo Map موسّع، وصول آمن عبر LAN/WireGuard، مُغلِّف سطح مكتب خفيف. |

## حدود 002 و 003 (ولماذا)

- **002 = «كيف يُنفَّذ الدور بأمان»:** من يملك حلقة الأدوات، وما المسموح في كل وضع، وكيف يُتراجع عن التعديل، وكيف تُشغَّل مهمة مواصفة بنقرة.
- **003 = «ماذا يرى النموذج»:** مصادر السياق (`@mentions`، MCP، Repo Map) وضغطه (Compaction).
- نقطتان عدّلتُ فيهما الحد المقترح:
  1. **خطّاف حقن سياق الدور (`turn_context`) يُبنى في 002** لأن تشغيل مهمة Spec-Kit يحتاجه؛ و 003 يعيد استعماله لـ `@mentions` بدل بناء مسار ثانٍ.
  2. **توحيد حلقتي الأدوات (Anthropic والمحوّلات) مؤجَّل إلى 003:** في 002 تُنقلان كما هما (نقل بحت). التوحيد يمس كاش Anthropic وتوقيع التفكير، ومكانه الطبيعي مع Compaction لأن كليهما يعيد بناء تاريخ الرسائل.

## المرحَّل من 001 (غير منفَّذ بعد)

| البند | أين |
|---|---|
| فصل `<think>` من النص | 002 — المهمة 4 |
| تقليص `chat_module.py` | 002 — المهمة 1 |
| OpenAI Responses API (نماذج GPT الحديثة ترفض الأدوات مع التفكير على Chat Completions) | 003 |
| تجربة حيّة لكل مزوّد (لم يُستدعَ أي مزوّد حقيقي في الاختبارات) | يدوية، عند المالك |

## الاصطلاحات

- المجلد: `specs/NNN-<slug>/` وفيه `spec.md` و `plan.md` و `tasks.md` (و `SUMMARY.md` عند الإغلاق).
- المعرّفات: متطلبات `FR-xxx` · معايير قبول `AC-x.y` · حراس `G-xx` · قرارات مفتوحة `OD-NNN.x` · بنود المهام `T001…`.
- صيغة `tasks.md`: `## المهمة N — العنوان` ثم بنود `- [ ] T001 …` في أول السطر — وهي الصيغة التي يقرؤها `bin/handoff_tool.py` ومحلّل Spec-Kit المدمج.
