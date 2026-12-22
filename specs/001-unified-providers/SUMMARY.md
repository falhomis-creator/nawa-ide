# 001 — المزوّدون والحسابات الموحّدة (سجل إغلاق)

- **الحالة:** مغلقة · **الفرع:** `feat/nawa-phase1` · **الأساس:** الوسم `v1-pre-nawa` (`69e3e24`)
- **الالتزامات:** `34e83d2..ac34169` (6 التزامات)

| الالتزام | المحتوى |
|---|---|
| `34e83d2` | إصلاح اختبارين كانا يثبّتان عدد مهام ملف حي + سباق توقيت في اختبار الاستئناف |
| `3114be2` | حزمة `providers/` |
| `0b145dd` | ربط المحادثة: أي حساب وأي موديل عبر حلقة الأدوات المشتركة |
| `b8e2dde` | الواجهة: مدير الحسابات، منتقي الحساب، هوية Nawa IDE |
| `c07d2c2` | اختبارات offline بخوادم مزوّدين وهمية + ربطها في `run_tests.sh` |
| `ac34169` | `CLAUDE.md` |

## ما أُنجز

- **أي حساب:** حسابات Claude CLI متعددة ومعزولة (`CLAUDE_CONFIG_DIR` لكل حساب، ولا `--resume` بين حسابين)، Anthropic API (المفتاح القديم + حسابات إضافية)، أي واجهة OpenAI-compatible بمحوّل واحد وإعدادات مسبقة (OpenAI، DeepSeek، Z.ai/GLM، OpenRouter، Groq، Ollama، Custom)، و Gemini مباشرة.
- **حلقة أدوات واحدة لمزوّدي HTTP:** `ProjectTools` نفسها (جذر المشروع، `is_sensitive`، `classify_command`) وبطاقة الموافقة نفسها. Claude CLI يبقى بأدواته وحارسه.
- **الصيغة الداخلية:** كتل Anthropic كما تُحفظ في `messages.content_json`؛ كل محوّل يترجم منها وإليها ويبث إلى أحداث `Job` نفسها.
- **تبديل تلقائي عند بلوغ الحد:** مطفأ افتراضياً، لحساب على الخدمة نفسها فقط، وقبل أن يبدأ الرد.

## المعمارية

| الملف | الدور |
|---|---|
| `providers/base.py` | الأنواع: `Account`، `TurnRequest`، `RoundResult`، `Adapter`، `ProviderError`، `canonical_only` |
| `providers/transport.py` | HTTP و SSE بمكتبة Python القياسية: إلغاء فوري، إعادة محاولة محدودة، تصنيف الأخطاء |
| `providers/store.py` · `registry.py` | التخزين (كتابة ذرّية `0600`) وسجل الحسابات الموحّد وفحص الحساب وقائمة النماذج |
| `providers/openai_compat.py` · `gemini_api.py` · `anthropic_api.py` | المحوّلات |
| `providers/agent.py` | حلقة الأدوات للمحوّلات (تنتقل إلى `agent/loop.py` في 002) |
| `providers/router.py` · `routes.py` · `presets.py` | البديل عند الحد، مسارات REST، الإعدادات المسبقة |

**التخزين:** `data/provider-accounts.json` (بلا مفاتيح) · المفاتيح في `data/secrets.json` وحده (`0600`) ولا يُعاد منها إلا آخر 4 أحرف · `data/accounts.json` يُقرأ ولا يُكتب · عمودان جديدان في `conversations`: `account` و `cli_account`.

## المسارات المضافة

`GET /api/providers` · `POST /api/providers/accounts` · `PATCH|DELETE /api/providers/accounts/{ref}` · `DELETE …/{ref}/key` · `POST …/{ref}/check` · `GET …/{ref}/models` · `POST …/{ref}/models/refresh` · `GET /api/chat/usage/accounts` · `GET /providers-ui.js`
وحقول اختيارية في مسارات المحادثة: `account` و `model` في الإرسال وإعادة المحاولة والاستخراج.

## الاختبارات عند الإغلاق (كلها offline)

| الأمر | النتيجة |
|---|---|
| `python -m unittest tests.test_providers tests.test_chat tests.test_archive` | 138 نجحت، 0 فشلت |
| `bash tests/run_tests.sh` (41 سيناريو) | 191 نجحت، 0 فشلت |
| بقية طقوم `server_v4*` و `tool_v3x` / `tool_v4*` | 134 نجحت، 0 فشلت |

## المؤجَّل والمعروف

- **لم يُستدعَ أي مزوّد حقيقي:** السلوك موثَّق من وثائق المزوّدين وخوادم وهمية فقط.
- OpenAI Responses API ← 003. على Chat Completions يُطفأ التفكير مع الأدوات في نماذج GPT الحديثة بإشعار ظاهر.
- فصل `<think>` ← 002 (المهمة 4).
- `chat_module.py` كبر إلى 2,837 سطراً بسبب الربط ← 002 (المهمة 1).
- أسماء النماذج المختصرة (`opus` …) بقيت كما هي.
