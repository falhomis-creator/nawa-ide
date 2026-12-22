# fixtures: Spec-Kit

مشاريع مصغّرة يقرؤها `tests/test_speckit.py` (قراءة فقط؛ اختبارات الكتابة تنسخها إلى مجلد مؤقت).

- `ar-sharwa/` — الصيغة العربية (Sharwa / handoff): `tasks.md` بنهايات CRLF، فيه `16-ب` وأسطر مزاحة ورأس بنقطتين. المرجع: `expected.json`.
- `en-standard/` — Spec-Kit الإنجليزي القياسي (`## Phase N` و `## Task N`، `[P]` و `[US1]`). المرجع: `expected.json`.
- `edge/` — حالات شاذة: رأس مكرر، بنود بلا معرّف، BOM وبايت غير UTF-8، ملف بلا رؤوس، مواصفة بوثيقة واحدة، مجلد فارغ.

`.gitattributes` هنا يمنع git من تغيير نهايات الأسطر والبايتات.
