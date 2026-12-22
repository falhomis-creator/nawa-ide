# HANDOFF — 028-sharwa-remote-mcp · مغلقة (`rp/028-closed`) — جاهزة لبدء 029

STATUS: IDLE
MIGRATION: none
الجولة: 1 · الفرع: `main` · القاعدة: `d2b361a1d12aac5cd212278d91568932c1ddaa1b`
الوسمان: `rp/028-19-premerge-after` / `rp/028-closed`
آخر تحديث: 2026-12-02 23:20 بواسطة Claude Desktop (المخطِّط، بقرار المالك) — 028 مغلقة ومدفوعة ⇒ `IDLE`، جاهزة لبدء 029

> **028 مغلقة بقرار المالك (2026-12-02).** مدموجة في `main` بـ PR #9 (`665a817d`)، والتزام الإغلاق `d2b361a1` (`docs(028): close spec 028 …`) وعليه `rp/028-closed`، والاثنان مدفوعان إلى `origin`.
> **لا مهمة مفتوحة.** 029 تبدأ من فرع جديد من `main` عند `d2b361a1`، ويكتب المخطِّط مهمتها الأولى هنا مكان هذا الرأس.

## بنود التحقق المؤجلة قبل التفعيل — `DEFERRED_PRE_ENABLEMENT` (قرار المالك 2026-12-02)

**الشرط**: لا يُفعَّل أي قفل من أقفال `sharwa_mcp` في بيئة التشغيل (`SHARWA_MCP_ENABLED=true`، أو `is_active_globally` للميزة، أو `TenantFeatureOverride` لمتجر حقيقي، أو `ActionPolicy.mcp_mode` غير `off` لمتجر حقيقي) قبل إتمام البنود الستة وكتابة أدلتها في `apps/sharwa-front/specs/028-sharwa-remote-mcp/baseline/pre-enablement.md`.

**سبب التأجيل**: كلها تحتاج مضيف `mcp.` يصل إلى Django عبر nginx أو بيئة حية؛ محلياً يعامل `src/proxy.ts` المضيف `mcp.` محجوزاً.

| # | البند | المطلوب | المرجع |
|---|---|---|---|
| 1 | T009 | لا متجر ولا نطاق باسم `mcp` في المخطط العام لقاعدة التشغيل؛ `sharwa_mcp --check` نظيف | `research.md` §3.4 |
| 2 | T093 | MCP Inspector: `tools/list` و`tools/call` لأداة قراءة | `baseline/task-9.md` §3 |
| 3 | T164 | MCP Inspector: قائمة `quickstart.md` للإصدارين | `baseline/task-17.md` §5.2 |
| 4 | T159 | تجربة I-4 (`_meta` في سياق النموذج)؛ الخيار الآمن حتى حسمها | `baseline/i4-experiment.md` |
| 5 | T165 | موصل Claude المخصص (الربط ≤ 90ث، ملخص، مسودة، اقتراح بتأكيد، تبديل متجر، إلغاء، `405` على `GET /mcp`) | `baseline/task-18.md` §4 |
| 6 | `eval_actions027` | أمر القراءة `READ ONLY` لـ SC-004 وSC-014 على متجر التقييم، بيد المالك | `baseline/task-17.md` §5.1 |

المصدر الملزم: `tasks.md` في المواصفة، القسم الأخير بالاسم نفسه، و`deploy/README.md` §5k.


## تفويض الحلقة — OD-8 (المالك، 2026-11-28؛ نصه الملزم في `tasks.md` «تفويض الحلقة»)

- المراجع في الحلقة يقبل ويستمر؛ كل `OWNER-DECISION` و`BLOCKED` ونقطة توقف غير هجرية يحسمها التفويض بمعرّف جديد.
- لا توقف إلا عند: خطأ قاتل، `push`/دمج، أو قرار خارجي للمالك وحده (P-5 لهجرة فيها `RunPython`/`RunSQL`؛ ما يمسّ متجراً حقيقياً؛ جلسة P-6).
- لا يتغير: الخطوط الحمراء، حارس الحلقة (لا كتابة ولا قراءة حية على `sharwa_db` خارج رمز الهجرة)، الانحدار الكامل والبوابات.

**ينتظر مراجعة المالك — قبل الدمج في `main`** (يتراكم؛ المراجعة سطراً بسطر لا توقف الحلقة):

1. **T009** — استعلام `mcp` على المخطط العام لقاعدة التطوير (OD-9.1): يشغّله المالك بيده (الأمر حرفياً في `research.md` §3.4)، والمطلوب قائمتان فارغتان؛ T009 يبقى `[ ]` حتى يلصق خرجه.
2. **OD-9.2 (قرار مفوَّض مُعلَّم حساس)** — مراجعة سطراً بسطر لما ينفّذه: `ai_actions/core/registry.py` و`core/executor.py` (**المهمة 7، نُفِّذ**)، فحص `Origin` والدفعات (**المهمة 8، نُفِّذ**)، مسار `switch_store` (المهمة 13)؛ ودين FR-001/FR-004/FR-070 الموثَّق (`baseline/task-1.md` §5).
3. **DEFERRED-OWNER (P-6)**: سلوك Claude الفعلي مع `405` على `GET` (بعد الحلقة).
4. **المهمة 2 (مقبولة)**: `config/settings.py` — `sharwa_mcp` في `SHARED_APPS` (إعداد `django-tenants`) وكتلة `SHARWA_MCP_*`.
5. **المهمة 3 (مقبولة)** — **مصادقة وهجرة**: نماذج OAuth الخمسة (`sharwa_mcp/models.py`)، ولوحة المنصة `sharwa_mcp/admin.py`، والهجرة `sharwa_mcp/0001_initial.py` على المخطط العام (طُبِّقت بتنازل المالك عن P-5 عبر مرشّح الحلقة، التشغيل `20261128-184503`).
6. **المهمة 4 (مقبولة)** — **مصادقة وSSRF**: `sharwa_mcp/oauth/{scopes,metadata,cimd,clients,register}.py` و`sharwa_mcp/http/{auth,views,urls}.py` ونقطة `POST /oauth/register`؛ وحماية SSRF في `cimd.py`؛ و**E-028.6 (قرار مفوَّض مُعلَّم حساس)**: تعديل `test_channel_off.py` السطرين 103 و108.
7. **المهمة 5 (مقبولة)** — **مصادقة ورموز**: `sharwa_mcp/oauth/{authorize,service,tokens,token_views}.py`، و`sharwa_mcp/http/urls.py`، و`sharwa_mcp/tasks.py` وأمر `sharwa_mcp --purge`، ومدخل `CELERY_BEAT_SCHEDULE` في `config/settings.py`؛ مع الملاحظات غير المانعة (أ)–(د) في سجل المراجعات.
8. **E-028.7 (قرار مفوَّض مُعلَّم حساس)** — اعتُمد بتفويض المالك (AUTO-FABLE E-028.7): السطر 105 من `sharwa_mcp/tests/test_metadata.py` (نُفِّذ في المهمة 5، وحذف `'/mcp'` في المهمة 8).
9. **المهمة 6 (مقبولة)** — **هجرتان**: `ai_actions/migrations/0003_action_policy_mcp_fields.py` و`billing/migrations/0021_seed_sharwa_mcp_feature.py` — اعتمدهما المالك نفسه؛ وتعديل `-ToolsOff` في `baseline/run-baseline.ps1`؛ و**واقعتان للمالك وحده**: تطبيق الهجرتين على `sharwa_db` عند 21:08 UTC قبل اعتماده، وتغيّر `.env` (`AI_ACTIONS_ENABLED=true`) عند 23:57:47.
10. **المهمة 7 (مقبولة)** — **المنفّذ والسياسة والسجل (OD-9.2، حساس)**: `ai_actions/core/executor.py` (`_policy_allows`، `_confirm_allows`، مسار `dry_run` بـ `_Simulated`، `record_connection_tool`)، `core/policy.py` (`carts`/`docs` قراءةً)، `core/registry.py` (`effects`، `extra_read_prefixes`)، `core/refs.py` (جدول التفويض وسقفه)، و**`purge_audit`** في `core/action_audit.py` (حذف دوري من دفتر `ActionAuditLog`، OD-5) واستدعاؤه في `products/tasks/ai_actions.py`؛ و**E-028.8 (قرار مفوَّض مُعلَّم حساس)** — اعتُمد بتفويض المالك (AUTO-FABLE E-028.8): تأكيدات `RESOURCES`/`open_cells` في `test_policy_v2.py` و`test_tools_policy.py`؛ مع E-028.1 وE-028.2 (معتمدان في الخطة).
11. **المهمة 8 (مقبولة)** — **مصادقة بالرمز وفحص `Origin` والدفعات (OD-9.2، حساس)**: `sharwa_mcp/http/auth.py` (`authenticate`: الرمز من `Authorization` وحدها ⇒ `tokens.verify_access` ⇒ مطابقة المورد عبر طلبات التفويض الباقية ⇒ المتجر مفعَّل وجاهز ⇒ الموظف قائم؛ و`require_scopes`)، `sharwa_mcp/adapter/actor.py` (قراءة `StaffMember` داخل `schema_context`)، `http/views.py` (ترتيب البوابات، `_origin_allowed`، `_batch`، السجل)، `http/jsonrpc.py`، `http/versions.py`، `http/limits.py`، وإعدادا `SHARWA_MCP_MAX_BATCH` و`SHARWA_MCP_ALLOWED_ORIGINS` في `config/settings.py` و`sharwa_mcp/config.py`؛ مع الملاحظات غير المانعة (أ)–(هـ) في §4.

12. **المهمة 9 (مقبولة)** — **مصادقة وعزل متاجر (حساس، E-028.9)**: `sharwa_mcp/adapter/call.py` (سلسلة التفويض ⇒ المتجر ⇒ العضو ⇒ `schema_context` ⇒ `ExecutionContext.build`، ونطاق كل نداء ⇒ `403`)، `adapter/stores.py` (حلّ `store` عبر `OAuthGrantStore` وإعادة التحقق من `MerchantAccountClient`)، `adapter/catalog.py` (اتحاد متاجر التفويض، OD-9.2 (أ))، `adapter/idempotency.py` و`budget.py`، و`sharwa_mcp --mint-dev-token` (إصدار رمز وصول، `DEBUG=True` وحده) في `management/commands/sharwa_mcp.py`.
13. **T093 — فحص MCP Inspector اليدوي (P-6)**: `DEFERRED-OWNER: P-6`؛ الخطوات حرفياً في `baseline/task-9.md` §3؛ T093 يبقى `[ ]`.
14. **المهمة 10 (مقبولة)** — **مصادقة وموافقة وإلغاء (حساس، E-028.10)**: `api/ai_actions/views/consent.py` (ربط الطلب بالمتجر بجلسة و`CSRF` و`Idempotency-Key`، حدّ المنح بصلاحيات العضو، `stores:linked` للمالك، حفظ الرد مشفَّراً للإعادة)، `views/connections.py` (ما يراه كل عضو و`revoke_grant`)، `views/policy.py` (المالك وحده، OD-3)، و**E-028.10 (قرار مفوَّض مُعلَّم حساس)**: سطرا `mock.patch` في `test_pending_api.py:211` و`test_isolation_api.py:151` وقيم `module` الثلاث في `route_table.json`.
15. **المهمة 11 (مقبولة — `SELF-ACCEPTED`، بلا مراجعة مستقلة، `--review sensitive`)** — واجهة فقط، بلا ملف إنتاج تحت `apps/sharwa-saas`: لم يقرأ فرقَها مراجعٌ مستقل، فمراجعة المالك هنا هي المراجعة الوحيدة: شاشة الموافقة `src/features/ai-actions/components/consent-screen.tsx` (`grantable` من الخادم وحده، `chosenScopes` لا يرسل نطاقاً غير ممنوح، `redirect_uri` يُفتح كما أعاده الخادم)، و`schemas.ts` (`connectTarget` ومنطق «اختر متجرك» المنقول من `connect.ts`)، و`sharwa_mcp/tests/test_claude_client_flow.py`، و**OWNER-DECIDED E-028.12** (`src/app/api/bff/ai-actions/[...path]/route.ts`: تصدير `PATCH`؛ `src/features/ai-support/domain-map.ts`: مدخلا `ai-actions` و`connect`)؛ ومفتوحان غير مانعين: (1) 12 خطأ `no-explicit-any` في `scripts/mcp-connect-check.ts`؛ (2) `connectTarget` يفتح `https://<host>/dashboard/connect/authorize?request=<id>` على أي نطاق يكتبه العضو، فيصل معرّف طلب التفويض إلى مضيف غير موثوق — يحتاج تحققاً من الخادم ويُحسم قبل الدمج (المهمة 17 أو P-6).
16. **المهمة 12 (مقبولة — مراجعة مستقلة، 2026-11-29 عند `f813aa90`)** — **بيانات عملاء و`config/settings.py`**: `sharwa_mcp/adapter/pii.py` (`mode_of`: السياسة **و**`pii:contact`؛ حجب سطور البطاقة المعرِّفة؛ الاسم في القوائم من جدول المراجع؛ رفض `include_contact` قبل المنفّذ؛ `hide` على النتيجة كلها)، وتطبيقه في `adapter/call.py` (`_translate`، `call_tool`)، و`sharwa_mcp/toolsets/reads.py` (`get_customer`: ما يُقرأ من تواصل ومتى، والهاتف = `customer_key`، و`STATUS_TEXT` جدول القناة)، و`adapter/registry.py` (`overlay_status_text()`)، و`_problems()` في `management/commands/sharwa_mcp.py` (`--check` وحده، لا مساس بـ `_mint`)، و`config/settings.py:1246` (`SHARWA_MCP_TOOLSET_MODULES`)؛ و**E-028.13 (قرار مفوَّض مُعلَّم حساس)** — اعتُمد بتفويض المالك (AUTO-OPUS E-028.13): الأسطر التسعة في `test_config.py:83` و`test_catalog.py:32,41,92,112` و`test_isolation.py:127` و`test_registry_overlay.py:51-52` و`test_no_llm.py:50`؛ و**E-028.14 (قرار مفوَّض، حساس في نصه)** — اعتُمد بتفويض المالك (AUTO-OPUS E-028.14): `test_call.py:37,290` (البطاقة بعد `pii.redact_card`)؛ و**E-028.15** — اعتُمد بتفويض المالك (AUTO-FABLE E-028.15): الخيار (ب)، نص حالة أدوات التراكب في جدول القناة لا في `ai_actions/core/links.py`؛ وملاحظات المراجع غير المانعة (أ)–(ج) في §4.
17. **المهمة 13 (مقبولة — مراجعة مستقلة، 2026-11-29 عند `4f5de76a`)** — **مسار `switch_store` (OD-9.2، حساس)**: `sharwa_mcp/adapter/connection.py` (الكتابة الوحيدة `OAuthGrant.default_tenant` في `public` داخل `transaction.atomic()` ولتفويض فعّال، البوابات على المتجر الهدف بترتيب FR-031 ⇒ `not_found`، سطر الدفتر عبر `executor.record_connection_tool`، و`fresh()` الذي يقرأ المتجر الافتراضي من القاعدة عند كل نداء بلا `store`)، وتوجيهها في `adapter/call.py` قبل سجل التراكب، وإدراجها في `adapter/catalog.py` (`_merged_order`)؛ و**E-028.16 (قرار مفوَّض مُعلَّم حساس)** — اعتُمد بتفويض المالك (AUTO-FABLE E-028.16): الحزمة `store` بـ `register_toolset` في `sharwa_mcp/toolsets/store.py` واستيراد الوحدات في `SharwaMcpConfig.ready()` (`sharwa_mcp/apps.py`)، ونطاقات `store:read|draft|confirm` في كتالوج OAuth، والسطر 66 في `ai_actions/tests/test_registry_v3.py`؛ و**E-028.17 (قرار مفوَّض مُعلَّم حساس)** — اعتُمد بتفويض المالك (AUTO-OPUS E-028.17): الأسطر العشرة في `test_config.py:83` و`test_catalog.py:38,41,48,67,92,112` و`test_isolation.py:127` و`test_registry_overlay.py:52` و`test_no_llm.py:50`؛ و`config/settings.py:1246`؛ مع ملاحظات المراجع غير المانعة (أ)–(هـ) في §4.
18. **المهمة 14 (مقبولة — مراجعة مستقلة، 2026-11-30 عند `39b6f526`)** — **بيانات العملاء وعزل الفروع و`config/settings.py`**: `sharwa_mcp/toolsets/reads.py` (`list_orders`/`get_order` بمرشّح D-16 `visible_orders`، `list_abandoned_carts` للمالك بلا ترقية، `list_low_stock` بكميات المواقع D-18، مؤشر `page` الموقَّع بـ `salted_hmac`)، و`sharwa_mcp/toolsets/docs.py`، و`config/settings.py:1246`؛ و**E-028.18 (قرار مفوَّض مُعلَّم حساس)** — اعتُمد بتفويض المالك (AUTO-FABLE E-028.18): الحزمتان `marketing` و`docs` في سجل الحزم العام ونطاقاتهما في كتالوج OAuth، وسطرا `test_registry_v3.py:66` و`test_config.py:83`؛ و**E-028.19 (قرار مفوَّض مُعلَّم حساس)** — اعتُمد بتفويض المالك (AUTO-FABLE E-028.19): الأسطر التسعة ومنها `api/ai_actions/tests/test_consent_api.py:380` و`test_claude_client_flow.py:203`؛ و**E-028.20** — اعتُمد بتفويض المالك (AUTO-FABLE E-028.20): `ai_support/services/retrieval.py` (مسار استرجاع مساعد الدعم، إضافة بحتة: `search_audience` و`SearchUnavailable` وسطر استيراد `EmbeddingUnavailable`) تستدعيها `docs.py` لبناء `search_docs_chunks` بجمهور التاجر وحده — **في الإنتاج تتصل `search_docs_chunks` بخدمة المتجهات المحلية `AI_SUPPORT_EMBEDDING_SERVICE_URL` (حلقة محلية `127.0.0.1:8765` افتراضياً)**، وتحت الاختبار المزوّد `fake` بلا شبكة؛ و**E-028.21** — اعتُمد بتفويض المالك (AUTO-OPUS E-028.21): الأسطر الأربعة `test_call.py:206` و`test_jsonrpc.py:151` و`test_versions.py:172` (`'no_such_tool'`) و`test_catalog.py:86`؛ مع ملاحظات المراجع غير المانعة (أ)–(هـ) في §4.
19. **المهمة 15 (مقبولة — مراجعة مستقلة، 2026-11-30 عند `a7051201`)** — **قراءة محفظة التاجر وSharwa Pay و`config/settings.py`**: `sharwa_mcp/toolsets/finance.py` (`get_balances` بـ `filter(pk=1)` بلا `MerchantWallet.load()`، `list_transactions` فوق `payments_service.list_transactions`، `list_settlements` بالحساب مقنَّعاً بلا `payout_destination`، `get_order_payment_status` بلا معرّف بوابة وبنطاق الفروع D-16)، و`config/settings.py:1246`؛ و**E-028.22 (قرار مفوَّض مُعلَّم حساس)** — اعتُمد بتفويض المالك (AUTO-FABLE E-028.22): الأسطر السبعة في `test_config.py:83` و`test_catalog.py:41,92,112` و`test_isolation.py:127` و`test_no_llm.py:50` و`test_registry_overlay.py:52`؛ و**E-028.23** — اعتُمد بتفويض المالك (AUTO-FABLE E-028.23): سقف استعلامات `tools/list` في `test_catalog.py:113` من `60` إلى `64` وحده (المقيس 62؛ رمز الميزة `merchantwallet` يضيف 4 استعلامات لكل سياق)؛ مع ملاحظات المراجع غير المانعة (أ)–(هـ) في §4.
20. **المهمة 16 (مقبولة — مراجعة مستقلة، 2026-11-30 عند `5bb04a3b`)** — **مسارات حساسة في `SENSITIVE_PATHS`**: `sharwa_mcp/http/views.py` (`_tools_list` و`_resources_list` و`_resources_read` و`_prompts_list` و`_prompts_get`)، و`sharwa_mcp/adapter/call.py` (`request_state`/`resumed_id`/`_resume`/`_input_required` وفرعا `call_tool`: إعادة الطلب بـ `requestState` تقرأ `PendingAction` نفسه بعد البوابات بلا منفّذ)، و`sharwa_mcp/adapter/catalog.py` (`has_card` و`_meta.ui`)، و`sharwa_mcp/http/versions.py:decorate` (`resultType` من النتيجة)، و`sharwa_mcp/ui/card.html` (لا `fetch` ولا نموذج، كل نص مُهرَّب، زر واحد عبر `ui/open-link`)؛ و**E-028.24** — اعتُمد بتفويض المالك (AUTO-FABLE E-028.24): الأسطر الثلاثة `test_jsonrpc.py:223` و`test_versions.py:81,168`؛ و**E-028.25** — اعتُمد بتفويض المالك (AUTO-OPUS E-028.25): الغلاف `ui/tests/test_card_node.py` (مع `--test-reporter=tap` زائداً على نص القيد)؛ و**انحراف للحسم**: العصر `2025-*` بلا بطاقة ولا `_meta.ui` خلافاً لنص `OD-9.2 (ب)` («دائماً للإصدارات `2025-*`»)، والاختبارات القائمة غير المستثناة تفرضه؛ مع ملاحظات المراجع غير المانعة (أ)–(هـ) في §4.
21. **المهمة 17 (مقبولة — مراجعة مستقلة، 2026-11-30 عند `7eda18d5`)** — اختبارات وقياس فقط، صفر ملف إنتاج. ينتظر المالك فيها ثلاثة أمور: (أ) **E-028.26** (اعتُمد بتفويض المالك، AUTO-FABLE E-028.26؛ غير مُعلَّم حساس): أمر القراءة على `eval_actions027` في `baseline/task-17.md` §5.1. يراجعه المالك سطراً بسطر قبل أن يشغّله بيده في P-6؛ هو `manage.py shell` على `sharwa_db` داخل معاملة `SET TRANSACTION READ ONLY` تتراجع في آخرها، ويستدعي `spec.run` لكل أداة قراءة. ودَينا SC-004/SC-014 على متجر التقييم ينتظران الأمر نفسه. (ب) **T164**: فحص MCP Inspector اليدوي (بجوار T093، E-028.27) بالخطوات في `baseline/task-17.md` §5.2. (ج) **DEFERRED-OWNER: P-6** لـ T165 (SC-015 ≤ 90ث) بنص `tasks.md:361`. الاختبارات الجديدة تمرّ على المصادقة (`test_oauth_e2e`) والعزل (`test_isolation_e2e`) وبيانات العملاء (`test_privacy_suite`) قراءةً عبر HTTP في قاعدة الاختبار وحدها. لا تعدّل كود إنتاج، لكنها صارت جزءاً دائماً من الانحدار، ومنها تأكيد زمني (`test_latency`: p95 ≤ 1.5ث/2ث).
22. **المهمة 18 (مقبولة — مراجعة مستقلة، 2026-11-30 عند `955db109`)** — وثائق في مسارين حساسين: §5k «Remote MCP server and OAuth 2.1» في `apps/sharwa-saas/deploy/README.md` (الأقفال الثلاثة، الهجرات الثلاث وأوامر عكسها، مضيف `mcp.` وصف `tenants.Domain` على `public`، كتلة `nginx` **مقترحة غير مطبَّقة**، عدم تسجيل `Authorization`، ترتيب التشغيل والتراجع)، و`sharwa-skill.md:41` (028 و**Next number: 029**)؛ وصفحة التاجر `apps/sharwa-docs/content/docs/merchant/14-apps-ai-support/connect-claude.mdx`، و`ADR-028-sharwa-remote-mcp.md`، و`PROJECT_SPEC.md`. `.env.example` و`AGENTS.md` و`.clinerules` لم تُلمس. يراجعها المالك قبل الدمج لأنها ما سيقرؤه المشغّل والتاجر؛ مع ملاحظات المراجع غير المانعة (أ)–(د) في §4.
23. **المهمة 19 (أُضيفت 2026-12-01، قبل الدمج — حساسة)** — **مسار OAuth العام**: النقطة الجديدة `GET /oauth/connect` في `sharwa_mcp/http/urls.py` ووحدتها، وتغيير `connectTarget` و`store-picker.tsx` و`connect/authorize/page.tsx`، وإعداد حدّها في `config/settings.py` و`sharwa_mcp/config.py`؛ وأي سطر اختبار قائم تغيّر (بملفه ورقمه، قبل وبعد). **مقبولة 2026-12-01** (مراجعة المخطِّط): ملاحظات (أ)–(ج) في §4، وأهمها (أ) مسار الربط محلياً قبل P-6.

## 0. أين نقف

| البند | القيمة |
|---|---|
| آخر التزام | `d2b361a1` — `docs(028): close spec 028 …` على `main` (فوق `665a817d` دمج PR #9) |
| آخر وسم | `rp/028-closed` على `d2b361a1` (و`rp/028-19-premerge-after` على `922e99e1`) |
| المهام | 19 من 19 مقبولة؛ **028 مغلقة — `IDLE`، جاهزة لبدء 029** |
| خط الأساس | **2155 اختباراً في 184 أمراً**، صفر فشل، صفر `TIMEOUT`، `skipped=4` — `C:\Users\Public\r028t19-exec` عند `e5bf7eb2` (شجرة `main` عند الدمج مطابقة لها حرفياً). البصمة `tables=218 rows=1770`؛ البناء 4/4 + 5/5 (`unclassified=0`)؛ الحرّاس 11 + 3 + 10 + 11 |
| النداءات الحية | صفر في كل 028، وصفر في المهمة 19 |
| البنود المفتوحة عمداً | T009، T093، T159، T164، T165 وأمر `eval_actions027` — `DEFERRED_PRE_ENABLEMENT` (القسم أعلى الملف) |
| `main` | `main` = `origin/main` = `d2b361a1`؛ 027 (PR #8) و028 (PR #9) مدموجتان |

## 1. المهمة (المخطط) — آخر مهمة: 19، مقبولة (تبقى هنا مرجعاً حتى تجهيز 029)

**المصدر**: هذا القسم، ويُنسخ إلى `apps/sharwa-front/specs/028-sharwa-remote-mcp/tasks.md` قسماً جديداً بعد قسم المهمة 18 وفاصله `---`، بعنوان `## المهمة 19 — إصلاح ما قبل الدمج ⚠️ (أضافها المالك 2026-12-01)`، وتحته سطر `حساس: نعم — مسار OAuth العام وتحويل معرّف طلب التفويض`، ثم البنود الستة T176–T181 بصيغة `- [ ] T1NN [USx|INFRA] …` المختصرة، ثم سطر **معيار القبول**. ويُضاف صف إلى جدول المهام في آخر الملف: `| 19 | إصلاح ما قبل الدمج | T176–T181 | — | — | `rp/028-19-premerge` |`. لا هجرة، صفر نداء حي.

**العيب الأساسي (البند 15 من القائمة أعلاه)**: `apps/sharwa-front/src/features/ai-actions/schemas.ts:363` (`connectTarget`) يقبل أي مضيف فيه نقطة على أنه `custom_domain`، ثم `store-picker.tsx:44` ينقل المتصفح إلى `https://<host>/dashboard/connect/authorize?request=<id>`. فمعرّف طلب التفويض `req_…` يصل إلى أي مضيف يكتبه العضو (`evil.com`). **الإصلاح: الخادم وحده يقرّر وجهة المعرّف.**

| البند | المطلوب |
|---|---|
| T176 | **نقطة `GET /oauth/connect?request=<id>&store=<input>`** على مضيف `mcp` في `sharwa_mcp/http/urls.py` (وحدة جديدة تحت `sharwa_mcp/oauth/`)، خلف `channel_gate` كنقاط OAuth الأخرى. تنقّل كامل للمتصفح، فلا CORS. الشروط بالترتيب: (1) `OAuthAuthorizationRequest` بالمعرّف قائم وحالته معلّقة ولم تنتهِ مدته، وإلا ⇒ مسار الخطأ القائم في `authorize.py` بلا أي إشارة لوجود المتجر؛ (2) `store` يُطبَّع في الخادم بقواعد `normalizeHost`/`connectTarget` نفسها، والاسم المجرد يُكمَّل بـ `TENANT_BASE_DOMAIN`؛ (3) مطابقة **تامة** على جدول `Domain` في المخطط العام، والمتجر غير `public` ومفعَّل وجاهز بفحص الجاهزية القائم (`http/auth.py` أو `adapter/stores.py`، لا فحص ثانٍ)؛ مضيف المنصة و`mcp` والأسماء المحجوزة مرفوضة. **وُجد** ⇒ `302` إلى `<scheme>://<domain المسجّل>[:port]/dashboard/connect/authorize?request=<id>`، المخطط والمنفذ بقاعدة `connect_url()` في `oauth/authorize.py` (من `SHARWA_MCP_ISSUER`) فيبقى التطوير المحلي على `31xx` يعمل. **لم يوجد أو غير جاهز** ⇒ `302` إلى `connect_url(public_id)` مع `&error=store_not_found`. حدّ معدل لكل IP بآلية `http/limits.py`، وإعداده `SHARWA_MCP_CONNECT_RATE_PER_MINUTE` في `config/settings.py` و`sharwa_mcp/config.py` (افتراضي 30). صفر كتابة في القاعدة. |
| T177 | **الواجهة**: `connectTarget` يبقى للتحقق المحلي من الصيغة ورسائله الفورية، لكن `url` يصير رابط `GET /oauth/connect` على مضيف `mcp` (من مصدر الإعداد القائم في الواجهة لمضيف `mcp`، لا ثابت جديد إن وُجد)، **لا رابط المتجر**. `store-picker.tsx` و`src/app/(marketing)/connect/authorize/page.tsx` يعرضان رسالة عربية لـ `error=store_not_found`. `rememberStore` كما هو. `connect.ts` إن بنى رابط المتجر يتبع المسار نفسه. |
| T178 | **اختبارات جديدة** `sharwa_mcp/tests/test_connect_route.py`: نطاق مخصص غير مسجّل (`evil.com`) ⇒ لا تحويل إليه، تحويل إلى المنصة مع `store_not_found`؛ فرعي لمتجر غير موجود ⇒ مثله؛ مضيف المنصة و`mcp` واسم محجوز ⇒ مرفوض؛ متجر مسجّل جاهز (فرعي ومخصص) ⇒ `302` إلى مضيفه المسجّل بالمعرّف؛ متجر غير جاهز أو معطّل ⇒ كغير الموجود؛ طلب منتهٍ أو مستهلك أو غير موجود ⇒ لا يُكشف وجود المتجر (الاستجابة نفسها لمتجر موجود وغير موجود)؛ القفل العام مطفأ ⇒ `channel_off`؛ تجاوز الحدّ ⇒ `429`؛ لا كتابة في القاعدة (عدّ الصفوف قبل وبعد). و`test_claude_client_flow.py` يمرّ بالمسار الجديد من البداية إلى الرمز. ويُضاف `sharwa_mcp.tests.test_connect_route` إلى `run-baseline.ps1`. |
| T179 | `apps/sharwa-front/scripts/mcp-connect-check.ts`: الأخطاء الـ12 `no-explicit-any` ⇒ 0 بأنواع حقيقية، لا `unknown` شامل ولا تعطيل للقاعدة. مخرج ESLint على الملف قبل وبعد في التقرير. ويتبع المسار الجديد إن كان يبني رابط المتجر. |
| T180 | `apps/sharwa-saas/deploy/README.md:427`: «checked in this order on every call, after the token» خطأ؛ `channel_gate` في `sharwa_mcp/http/views.py` يفحص `SHARWA_MCP_ENABLED` قبل الرمز لكل نقطة. تُصحَّح الجملة بترتيب الكود الفعلي مع موضع فحص كل قفل (`ملف:سطر` في `task-19.md`). ويُضاف إلى §5k سطر `GET /oauth/connect` وإعداد `SHARWA_MCP_CONNECT_RATE_PER_MINUTE`، والمتغير نفسه إلى `apps/sharwa-saas/.env.example` بقيمته الافتراضية. |
| T181 | `baseline/task-19.md` (الفرق، الحالات، مخرج ESLint، مراجع T180)، ونصف `-before` في `restore-points.md`، وتعليم T176–T181 `[x]` — **كلها في التزام المهمة نفسه قبل الانحدار الكامل** (انظر §2 البند 9). |

### النطاق والملفات المتوقعة

```
apps/sharwa-saas/sharwa_mcp/oauth/<وحدة جديدة>.py                              (T176، حساس)
apps/sharwa-saas/sharwa_mcp/http/urls.py                                        (سطر واحد — T176، حساس)
apps/sharwa-saas/sharwa_mcp/config.py · apps/sharwa-saas/config/settings.py     (إعداد الحدّ — T176، حساس)
apps/sharwa-saas/sharwa_mcp/tests/test_connect_route.py                         (جديد — T178)
apps/sharwa-saas/sharwa_mcp/tests/test_claude_client_flow.py                    (إن لزم — انظر الاستثناءات)
apps/sharwa-front/src/features/ai-actions/schemas.ts                            (T177)
apps/sharwa-front/src/features/ai-actions/components/store-picker.tsx           (T177)
apps/sharwa-front/src/app/(marketing)/connect/authorize/page.tsx                (T177)
apps/sharwa-front/src/features/ai-actions/connect.ts                            (إن لزم — T177)
apps/sharwa-front/scripts/mcp-connect-check.ts                                  (T179)
apps/sharwa-saas/deploy/README.md · apps/sharwa-saas/.env.example               (T180)
apps/sharwa-front/specs/028-sharwa-remote-mcp/baseline/run-baseline.ps1         (سطر الوحدة الجديدة — T178)
apps/sharwa-front/specs/028-sharwa-remote-mcp/{tasks.md,baseline/task-19.md}    (T181)
apps/sharwa-front/.specify/memory/restore-points.md                             (سطر واحد — T181)
```

أي ملف خارج القائمة ⇒ قرار نطاق بمعرّف جديد في §3 قبل الالتزام.

### خارج النطاق

P-6 كلها (T009، T093، T159، T164، T165، أمر `eval_actions027`) ووسم `rp/028-closed`. الدمج في `main` و`git push` وتبديل الفروع. أي هجرة أو تعديل نموذج. أي قراءة أو كتابة على `sharwa_db`. اختبار HNSW المتقطع (`test_semantic_query_model`) يبقى كما هو (029). كتلة `nginx` المقترحة.

### ⚠️ المناطق الحساسة

- مسار OAuth العام: الوحدة الجديدة و`urls.py` و`config/settings.py` في `.claude/SENSITIVE_PATHS`. السطر الأول من التقرير يسمّيها.
- **لا يتغيّر** شيء في `authorize`/`token`/`revoke`/`register`، ولا في `consent.py` (ربط الطلب بالمتجر بجلسة العضو)، ولا في `http/auth.py`. النقطة الجديدة تقرأ فقط.
- لا كشف لوجود متجر لمن لا يملك طلب تفويض حياً، ولا تحويل للمعرّف إلا إلى `Domain` مسجّل.

### الاستثناءات ونتيجة البحث في الاختبارات القائمة

- **E-028.28 (اعتمده المالك، 2026-12-01)**: يُسمح بتعديل أسطر في اختبارات قائمة **تفحص شكل الرابط القديم** الذي يبنيه `connectTarget` أو `connect.ts` (رابط المتجر المباشر)، أو خطوة الانتقال إلى المتجر في `test_claude_client_flow.py`، وحدها. كل سطر يُلصق في التقرير بملفه ورقمه، قبل وبعد. أي تعديل آخر في اختبار قائم ⇒ `BLOCKED` في §3 وتوقف.
- لم يجد المخطِّط ملف اختبار واجهة يستورد `connectTarget` (`src/**/*.test.*`)؛ المستهلك الوحيد `store-picker.tsx`. المنفّذ يعيد البحث ويذكر نتيجته.

### نقاط التوقف

لا نقطة توقف داخل المهمة. عند `READY_FOR_REVIEW` يراجع Claude Desktop (المخطِّط) الفرق؛ بعد القبول يضع المراجع `-after`، والدمج والدفع يجريهما المالك بيده بأوامر `git.exe` يجهّزها المراجع.

## 2. معيار القبول والبوابات (المخطط)

1. `git.exe status --short --branch` ⇒ `## 028-sharwa-remote-mcp` نظيفة قبل البدء وبعد الالتزام؛ `HEAD` قبل البدء = `c39916fd`، و`rp/028-19-premerge-before` معنون عليه.
2. `git.exe diff -M --stat rp/028-19-premerge-before..HEAD` لا يُظهر مساراً خارج «النطاق والملفات المتوقعة»؛ لا ملف تحت `migrations/`.
3. `manage.py check` ⇒ `System check identified no issues (0 silenced).`؛ `makemigrations --check --dry-run --noinput` ⇒ `No changes detected`.
4. `cmd.exe /c npm run api:generate` ثم `git.exe diff --stat packages/api-client` ⇒ فارغ (إن تغيّر: السبب في §3، لا يُلتزم بلا قرار).
5. ESLint على `scripts/mcp-connect-check.ts` ⇒ 0 أخطاء (المخرج قبل وبعد).
6. الوحدات بـ `-Labels`: `test_connect_route`، `test_claude_client_flow`، `test_oauth_e2e`، `test_isolation_e2e`، `test_metadata`، `test_channel_off`؛ ثم الحرّاس الأربعة بـ `-Only`.
7. **التزم** (بمسارات صريحة: `fix(028): task 19 - route the connect hand-off through the server (T176-T181)`)، ثم `cmd.exe /c npm run build` على الشاحن ≤ 360ث ⇒ `Tasks: 4 successful` + `unclassified=0` + `Tasks: 5 successful`، مسجَّل بـ `gate-register --kind build` عند `HEAD`.
8. الانحدار الكامل `run-baseline.ps1 -ToolsOff -OutDir C:\Users\Public\r028t19-exec` على الشاحن، مسجَّلاً بـ `regression-register --role exec` عند `HEAD`: **184 أمراً** (183 + `test_connect_route`)، صفر فشل، صفر `TIMEOUT`، والبصمة `tables=218 rows=1770` ثابتة؛ لا تسمية تختفي ولا عدّ ينقص عن `r028t18-exec`. الحرّاس 11 + 3 + 10 + 11. فشل اختبار HNSW وحده (`test_semantic_query_model`، متقطع ومعروف) ⇒ الانحدار **كاملاً** مرة واحدة عند `HEAD` نفسه، لا إعادة جزئية ولا تعديل.
9. **لا التزام بعد الانحدار.** علامات `[x]` و`task-19.md` ونصف `-before` في الالتزام نفسه (البند 7)؛ نتائج البناء والانحدار تُكتب في §3 من هذا الملف وحده (غير متتبَّع)، فلا يتغير `HEAD` ولا يلزم انحدار ثانٍ. إن لزم التزام لاحق رغم ذلك فلا يمسّ إلا `tasks.md` و`baseline/task-19.md` و`restore-points.md`، ويُذكر `git.exe diff --name-only` بينه وبين التزام الانحدار، ولا يُعاد الانحدار لأجله.
10. ثم `STATUS: READY_FOR_REVIEW` وتوقف. لا `-after`، لا دمج، لا دفع، لا تبديل فرع.

**معيار القبول**: معرّف طلب التفويض لا يغادر مضيف المنصة أو `mcp` إلا إلى `Domain` مسجّل لمتجر جاهز، بحالات T178 كلها خضراء؛ لا مساس بمسارات OAuth الأخرى؛ T179 وT180 كما وُصفا؛ الانحدار والبوابات خضراء.

## 3. تقرير المنفّذ (Claude Code)

**⚠️ مسار OAuth العام (حساس، `.claude/SENSITIVE_PATHS`): نقطة جديدة `GET /oauth/connect` — `apps/sharwa-saas/sharwa_mcp/oauth/connect.py` (جديد) وسطرها في `sharwa_mcp/http/urls.py`، وإعداد حدّها `SHARWA_MCP_CONNECT_RATE_PER_MINUTE` في `config/settings.py` و`sharwa_mcp/config.py`؛ ووثيقة `deploy/README.md` §5k.** لا مساس بـ `authorize`/`token`/`revoke`/`register` ولا بـ `consent.py` ولا بـ `http/auth.py` (يُستورد منه فحص الجاهزية القائم `_store_schema` قراءةً). لا محافظ، لا منطق مخططات، لا هجرة ولا نموذج. صفر نداء حي.

### التقرير — المهمة 19 (T176–T181)، الجولة 1

1. **الالتزام** فوق القاعدة `c39916fd` (والوسم المعنون `rp/028-19-premerge-before` عليها، `git.exe cat-file -t` ⇒ `tag`):
   - `e5bf7eb2 fix(028): task 19 - route the connect hand-off through the server (T176-T181)` — التزام واحد، ولا التزام بعد البناء والانحدار.
   ```
   git.exe diff -M --stat rp/028-19-premerge-before..HEAD
    .../sharwa-front/.specify/memory/restore-points.md |   1 +
    apps/sharwa-front/scripts/mcp-connect-check.ts     |  82 ++++--
    .../baseline/run-baseline.ps1                      |   2 +
    .../028-sharwa-remote-mcp/baseline/task-19.md      | 180 +++++++++++++
    .../specs/028-sharwa-remote-mcp/tasks.md           |  16 ++
    .../src/app/(marketing)/connect/authorize/page.tsx |  12 +-
    .../ai-actions/components/store-picker.tsx         |  11 +-
    .../src/features/ai-actions/schemas.ts             |  30 ++-
    apps/sharwa-saas/.env.example                      |   1 +
    apps/sharwa-saas/config/settings.py                |   2 +
    apps/sharwa-saas/deploy/README.md                  |  23 +-
    apps/sharwa-saas/sharwa_mcp/config.py              |   4 +
    apps/sharwa-saas/sharwa_mcp/http/urls.py           |   3 +-
    apps/sharwa-saas/sharwa_mcp/oauth/connect.py       | 148 +++++++++++
    .../sharwa_mcp/tests/test_claude_client_flow.py    |   8 +
    .../sharwa_mcp/tests/test_connect_route.py         | 279 +++++++++++++++++++++
    16 files changed, 758 insertions(+), 44 deletions(-)
   ```
   كل مسار في «النطاق والملفات المتوقعة»؛ لا `migrations/`؛ `connect.ts` غير موجود (منطقه في `schemas.ts` منذ المهمة 11) فلم يُلمس.
2. **ما تغيّر** (التفصيل وجدول الشروط في `baseline/task-19.md` §1–§2): الخادم وحده يقرّر وجهة معرّف الطلب — طلب `pending` لم ينتهِ (وإلا صفحة `400` الثابتة من `authorize._page` قبل قراءة `store`) ⇒ تطبيع `store` بقواعد `connectTarget` ⇒ مطابقة تامة على `tenants.Domain` لمتجر غير `public` و`_store_schema` ليس `None` ⇒ `302` إلى `<scheme>://<Domain>[:port]/dashboard/connect/authorize?request=<id>` (قاعدة `connect_url()`)، وإلا `302` إلى `connect_url(id)&error=store_not_found` بالرد نفسه لكل سبب؛ حدّ لكل IP بعدّاد `http/limits.py`؛ صفر كتابة. الواجهة: `connectTarget` يبقي التحقق المحلي ورسائله و`url` = `<protocol>//mcp.<base>[:port]/oauth/connect?request=&store=`؛ رسالة `store_not_found` العربية في `store-picker.tsx` و`page.tsx`؛ `rememberStore` كما هو.
3. **الاختبارات القائمة (E-028.28)**: البحث عن مستوردي `connectTarget` ⇒ `schemas.ts` و`store-picker.tsx` و`scripts/mcp-connect-check.ts` فقط، لا ملف `*.test.*`/`*.spec.*`. الأسطر المعدَّلة من الرابط القديم: `scripts/mcp-connect-check.ts` 94–99 (قبل) ⇒ 117–126 (بعد)، منسوخة حرفياً قبل وبعد في `task-19.md` §3. `test_claude_client_flow.py`: **إضافة بحتة** (سطر الوثيقة 10، والأسطر 160–166 خطوة `/oauth/connect`)، صفر سطر `-`. لا اختبار قائم آخر تغيّر.
4. **البوابة**:
   ```
   manage.py check                              System check identified no issues (0 silenced).
   makemigrations --check --dry-run --noinput   No changes detected
   cmd.exe /c npm run api:generate              rc=0 · git.exe diff --stat packages/api-client ⇒ (فارغ؛ تحذيرا LF/CRLF وحدهما)
   npx eslint scripts/mcp-connect-check.ts      قبل: ✖ 12 problems (12 errors, 0 warnings) — كلها no-explicit-any (task-19.md §5)
                                                بعد: eslint_exit=0 (لا مخرج)
   npm run typecheck --workspace=sharwa-frontend   نظيف · npx tsx scripts/mcp-connect-check.ts --offline ⇒ ✓ all mcp-connect checks passed (78)
   run-baseline.ps1 -ToolsOff -Labels … -OutDir C:\Users\Public\r028t19-labels
     sharwa_mcp.tests.test_connect_route      exit=0  Ran 21 tests in 0.907s   OK
     sharwa_mcp.tests.test_claude_client_flow exit=0  Ran 4 tests in 5.607s    OK
     sharwa_mcp.tests.test_oauth_e2e          exit=0  Ran 19 tests in 16.415s  OK
     sharwa_mcp.tests.test_isolation_e2e      exit=0  Ran 8 tests in 26.571s   OK
     sharwa_mcp.tests.test_metadata           exit=0  Ran 11 tests in 0.207s   OK
     sharwa_mcp.tests.test_channel_off        exit=0  Ran 6 tests in 0.221s    OK
     sharwa_mcp.tests.test_config             exit=0  Ran 10 tests in 0.055s   OK   (زائد: الإعداد تغيّر)
     sharwa_mcp.tests.test_authorize          exit=0  Ran 21 tests in 0.965s   OK   (زائد: النقطة تستعمل دواله)
     DONE
   run-baseline.ps1 -ToolsOff -Only guards -OutDir C:\Users\Public\r028t19-guards
     api.core.tests.test_api_layout 11 OK · api.core.tests.test_route_table 3 OK · ai_actions.tests.test_layout 10 OK · sharwa_mcp.tests.test_layout 11 OK · DONE
   cmd.exe /c npm run build  (عند e5bf7eb2، على الشاحن BatteryStatus=2)  build_rc=0
    Tasks:    4 successful, 4 total
   sharwa-saas:typecheck: scanned=817 classified=817 unclassified=0
    Tasks:    5 successful, 5 total
   gate-register --kind build --rc 0 ⇒ head=e5bf7eb24b60ce2e8c23bf0edb568fd9f6a2889f  (السجل: C:\Users\Public\r028t19-build.log)
   ```
5. **الانحدار الكامل** `run-baseline.ps1 -ToolsOff -OutDir C:\Users\Public\r028t19-exec` (PID 11704، `regression-register --role exec --flags=-ToolsOff` عند `e5bf7eb2`):
   ```
   head=e5bf7eb24b60ce2e8c23bf0edb568fd9f6a2889f  mode=fast  battery_start=2  battery_end=2
   started=2026-12-01T19:36:02  ended=2026-12-01T20:08:05
   fingerprint_start = fingerprint_end = tables=218 rows=1770 digest=b3787bd9d8410c137db237c003283e30
   summary.tsv: 184 أمراً · 2155 اختباراً · exit≠0: 0 · TIMEOUT: 0 · skipped=4 · DONE
   مقارنة بـ r028t18-exec: old 183 new 184 · old tests 2134 new tests 2155
     missing [] · decreased [] · timeouts [] · added ['sharwa_mcp.tests.test_connect_route']
   err.log: 184 ملفاً، Σ Ran = 2155، كلها OK، skipped=4 (الوحدات الأربع نفسها في r028t18-exec بـ «OK (skipped=1)»)
   الحرّاس داخله: test_api_layout 11 OK · test_route_table 3 OK · ai_actions.tests.test_layout 10 OK · sharwa_mcp.tests.test_layout 11 OK
   sharwa_mcp.tests.test_connect_route  exit=0  Ran 21 tests in 1.095s  OK
   testdb-leftover: nothing to drop
   ```
   184 = 183 + `test_connect_route` كما في §2 البند 8؛ 2155 = 2134 + 21. لا تسمية اختفت ولا عدّ نقص. فشل HNSW المتقطع لم يظهر، فلا إعادة.
6. **السجل**: T176–T181 `[x]` وقسم المهمة 19 وصف الملخص في `tasks.md`؛ `baseline/task-19.md`؛ نصف `-before` في `restore-points.md` — كلها في `e5bf7eb2` قبل البناء والانحدار. لا التزام بعدهما، فلا يلزم انحدار ثانٍ. البنود المفتوحة عمداً (T009، T093، T159، T164، T165) بلا تغيير.
7. **النداءات الحية**: صفر. لا هجرة، فلا P-5. لم أضع `-after` ولا `rp/028-closed`، ولا دمج ولا دفع ولا تبديل فرع.

### قرارات المنفّذ

- مضيف القناة في الواجهة `mcp.<NEXT_PUBLIC_TENANT_BASE_DOMAIN>` بمخطط الصفحة ومنفذها: لا مصدر إعداد قائم لمضيف `mcp` في الواجهة (`src/env.ts` بلا متغير له)، والقيمة تطابق افتراض الخادم `SHARWA_MCP_ISSUER`. ثابتان في `schemas.ts` بلا متغير بيئة جديد.
- الحدّ بـ `limits._increment` و`limits.WINDOW_SECONDS` دون تعديل `limits.py` (خارج الملفات المتوقعة)؛ الجاهزية بـ `http/auth._store_schema` لا فحص ثانٍ.
- رفض مضيفَي `SHARWA_MCP_ISSUER` و`SHARWA_MCP_PUBLIC_URL` صراحةً إلى جانب `mcp.<base>` المحجوز.
- وضع الخادم في `mcp-connect-check.ts` يجيب `/oauth/connect` بـ `ctx.route` كما يجيب Django (خادم Next الوهمي لا يخدم مضيف القناة)؛ لم يُشغَّل هنا (ليس من البوابة).

### حقائق مكتشفة

FACT: في التطوير المحلي مضيف القناة بمنفذ Next لا يصل إلى Django (`src/proxy.ts` يعامل `mcp.` محجوزاً)، كما كان `connect_url()` قبل المهمة يبني رابط صفحة Next بمنفذ المصدر؛ الإنتاج على 443 فلا فرق — `task-19.md` §8.
FACT: وسيط django-tenants يستعلم `tenants_domain` لمضيف الطلب نفسه (`mcp.localhost`) في كل طلب؛ تأكيد «لا كشف للمتجر» في `test_connect_route` يستثني هذا الاستعلام بالاسم ويمنع أي بحث آخر.
FACT: `handoff_tool.py gate-check` عند `e5bf7eb2`: البنود 1–4 و6–8 ناجحة («2155 ≥ 2134 · لا تسمية اختفت (184 أمراً)»، «بناء مسجَّل عند HEAD بـ rc=0»، «لا تعديل على اختبار قائم»، «6/6 بنداً [x]»، «ثوابت الخطوط الحمراء سليمة»)، والبند 5 يرفض `apps/sharwa-saas/.env.example` و`config/settings.py` و`sharwa_mcp/oauth/connect.py` «خارج النطاق». الثلاثة مسمّاة في §1 «النطاق والملفات المتوقعة»، لكن المحلِّل لا يقرأ العنصر الثاني في سطر بفاصل ` · ` ولا الاسم البديل `<وحدة جديدة>.py`. لم أعدّل §1 (للمخطِّط)؛ الحسم للمراجع: صياغة §1 بمسار في كل سطر، أو `scope_added` بالأسماء الثلاثة.
FACT: مقارنة `summary.tsv` بالنص الحرفي `OK` تعدّ `OK (skipped=1)` فشلاً (أربع وحدات في 028)؛ المقارنة الصحيحة بـ `startswith('OK')` مع `err.log`.

### أسئلة مفتوحة

لا شيء مانع. ينتظر المالك سطراً بسطر البند 23 من القائمة أعلاه (`connect.py`، `urls.py`، `config/settings.py`، `sharwa_mcp/config.py`، وتغيير `connectTarget`/`store-picker.tsx`/`page.tsx`)، والأسطر في §3 البند 3.

REGRESSION-LAUNCHED: C:\Users\Public\r028t19-exec

## 4. المراجعة (المراجع)

### مراجعة المهمة 19 — الحكم: ACCEPTED (مراجعة المخطِّط — Claude Desktop، 2026-12-01)

> المهمة حساسة (مسار OAuth العام). قرأتُ الفرق كاملاً بـ `git.exe diff rp/028-19-premerge-before..e5bf7eb2` (16 ملفاً، 758+/44−) قبل انتهاء الانحدار، ثم §3 و`summary.tsv`.

- **الثغرة مغلقة**: `connectTarget` لم يعد يبني رابط المتجر؛ يرسل `request` و`store` إلى `GET /oauth/connect` على مضيف `mcp`. `sharwa_mcp/oauth/connect.py` يتحقق من الطلب (قائم، `REQUEST_PENDING`، `expires_at > now`) **قبل** قراءة `store` أو `Domain`، ثم `store_host()` (قواعد `connectTarget`، المنصة و`www` والقناة والمحجوز مرفوضة)، ثم `Domain.objects.filter(domain=host)` مطابقة تامة، ثم `_store_schema()` القائم، ويحوّل إلى `domain` **المخزَّن** لا إلى المُدخل. كل رفض ⇒ الرد نفسه `store_not_found` على صفحة المنصة.
- **حدّ المعدل لكل عميل فعلاً**: `REMOTE_ADDR` يمرّ قبله بـ `config.middleware.RealIpMiddleware` (`X-Forwarded-For` من الوكيل الموثوق وحده)، كما في `oauth/register.py:96`.
- **لا مساس** بـ `authorize`/`token`/`revoke`/`register` ولا `consent.py` ولا `http/auth.py` (يُستورد منها `_store_schema` و`PUBLIC_SCHEMA` قراءةً). صفر كتابة (`test_nothing_is_written`).
- **الاختبارات القائمة**: `test_claude_client_flow.py` إضافة بحتة (+8). E-028.28 استُعمل في `scripts/mcp-connect-check.ts` وحده (أسطر الرابط القديم، والملف في T179 أصلاً). لا سطر محذوف أو معدَّل في أي اختبار قائم.
- **البوابات**: `r028t19-exec` = 184 أمراً + `DONE`، صفر `exit≠0`، صفر `TIMEOUT` (تحققتُ من `summary.tsv` بنفسي)؛ 2155 اختباراً بحسب §3؛ البناء والحرّاس كما في §3.
- **`SCOPE-ADD` (المخطِّط)**: البند 5 من `gate-check` يرفض `apps/sharwa-saas/.env.example` و`apps/sharwa-saas/config/settings.py` و`apps/sharwa-saas/sharwa_mcp/oauth/connect.py`. الثلاثة في §1 من الأصل (سطر يجمع مسارين بـ `·`، واسم بديل `<وحدة جديدة>.py`)، فهي في النطاق. الدرس للمخطِّط: مسار كامل واحد في كل سطر من «الملفات المتوقعة».

**ملاحظات غير مانعة** (تُضاف إلى البند 23):
- (أ) **التطوير المحلي**: الواجهة تبني `mcp.<base>` بمنفذ الصفحة، و`src/proxy.ts` يعامل `mcp.` محجوزاً فلا يصل الطلب إلى Django محلياً (FACT في §3؛ `connect_url()` كان كذلك من قبل). الإنتاج على 443 بلا فرق. **قبل P-6**: إن جرت P-6 محلياً فتحتاج توجيه `mcp.` إلى Django (أو تُجرى على بيئة فيها nginx).
- (ب) اسم مضيف القناة ثابت في الواجهة (`CHANNEL_HOST_LABEL = "mcp"`) لا مشتق من `SHARWA_MCP_ISSUER` — يطابق OD-1؛ تغيّر المضيف يكسر الاختيار ولا يسرّب المعرّف.
- (ج) سكربت مقارنة `summary.tsv` بالنص الحرفي `OK` يخطئ مع `OK (skipped=1)` (FACT في §3) — لـ fix4.

**الحالة**: `IDLE`. الالتزام `chore(rp): accept 028 task 19` (صف `restore-points.md` وحده) والوسم `rp/028-19-premerge-after` عليه. لا `rp/028-closed` (بعد P-6). الدمج في `main` والدفع بيد المالك.

> **الحساسية (الحلقة، بلا نموذج، 2026-11-30 18:18):** حساسة — الفرق يمسّ مساراً حساساً: apps/sharwa-saas/deploy/README.md (^apps/sharwa-saas/deploy/), sharwa-skill.md (^(AGENTS|CLAUDE|DEVELOPMENT_WORKFLOW|sharwa-skill)\.md$)

### مراجعة المهمة 18 — الحكم: ACCEPTED (مراجعة مستقلة — `--review sensitive`)

> مراجع الحلقة المستقل (التشغيل `20261130-175014`، 2026-11-30). المهمة حساسة لأن الفرق يمسّ مسارين في `SENSITIVE_PATHS`: `apps/sharwa-saas/deploy/README.md` و`sharwa-skill.md`. لم أعدّل كوداً ولا اختباراً ولا وثيقة من وثائق المهمة.

1. **الشروط المسبقة**: `git.exe status --short --branch` يعطي `## 028-sharwa-remote-mcp` نظيفة. `HEAD` = `955db109`، و`rp/028-18-docs-before^{commit}` = `b5fc73d8` (القاعدة، والوسم معنون `tag`). فوق القاعدة التزامان (`2612037e`، `955db109`)، ولا وسم `rp/028-18-docs-after`.
2. **الفرق كله** (`git.exe diff -M --stat rp/028-18-docs-before..HEAD`): `12 files changed, 635 insertions(+), 10 deletions(-)`. كل مسار في «النطاق والملفات المتوقعة». الأسطر `-` العشرة: ستة علامات `[ ]` في `tasks.md`، وسطران في `deploy/README.md` (§5j البندان 6 و7: «no MCP transport exists yet» و«is **not** purged»، صارا وصفاً لما بنته 028)، وسطر في `PROJECT_SPEC.md`، وسطر في `sharwa-skill.md:41`. صفر `*.py`/`*.ts(x)`، ولا `migrations/`، ولا `packages/api-client`، ولا `.env.example` ولا `AGENTS.md` ولا `.clinerules`. لا `TODO`/`TBD` في `task-18.md` ولا في ADR-028.
3. **الادعاءات مقابل الكود** (قرأتها بنفسي، لا من `task-18.md` §7):
   - الأقفال: `channel_gate` (`sharwa_mcp/http/views.py:44-53`) يردّ `channel_off_response()` (`http/errors.py:25-32`، `Cache-Control: no-store`) قبل أي قراءة، وهو على `/mcp` والنقاط الست في `oauth/{metadata,authorize,register,token_views}.py`؛ والشاملان `^oauth/` و`^\.well-known/oauth-` في `http/urls.py:20-21` يردّانه دائماً.
   - الهجرات: `billing/0021` `get_or_create` بـ `is_active_globally=False` و`requires_plan=True`؛ `ai_actions/0003` ثلاثة حقول (`opaque`/50/20) وثلاثة `CheckConstraint`.
   - الأحجام: `BODY_MAX_BYTES = 262144` (`http/views.py:33`) و`16384` (`oauth/register.py:20`، `oauth/token_views.py:13`).
   - Beat: `sharwa-mcp-purge-oauth` عند 04:25 (`config/settings.py:812-815`)؛ والمُهَل 7/30/90 يوماً (`oauth/service.py:34-36`).
   - `--check`: `RESERVED='mcp'` يرفض مخطط متجر أو نطاقاً `mcp`/`mcp.*` لغير `public` (`management/commands/sharwa_mcp.py:70-74`).
   - السجلات: `access_log_format` في `gunicorn.conf.py:53` بلا `authorization`.
   - الحدود في صفحة التاجر: `limits.hit` يعدّ للاتصال **و**للمتجر (`http/limits.py:41-51`) بـ `RATE_PER_MINUTE=60`.
   - `.env.example:300-321` مقابل `config/settings.py:1223-1255`: الأسماء الـ 21 والقيم الافتراضية متطابقة، بلا سرّ (`SHARWA_MCP_TOOLSET_MODULES` ثابت لا يُقرأ من البيئة، فغيابه صحيح).
   - صفحة التاجر لا تَعِد بالبطاقة داخل Claude (T159): التأكيد عبر رابط فقط، و`deploy/README.md` §5k البند 11 يسمّي ما لم يُجرَّب.
4. **البوابة أعدتها بنفسي** (على الشاحن، `BatteryStatus=2`):
   ```
   manage.py check                              System check identified no issues (0 silenced).
   makemigrations --check --dry-run --noinput   No changes detected
   cmd.exe /c npm run api:generate              rc=0 · git.exe diff --stat packages/api-client ⇒ (فارغ؛ تحذيرا LF/CRLF وحدهما)
   run-baseline.ps1 -ToolsOff -Only guards -OutDir C:\Users\Public\r028t18-review-guards
     api.core.tests.test_api_layout   exit=0  Ran 11 tests  OK
     api.core.tests.test_route_table  exit=0  Ran 3 tests   OK
     ai_actions.tests.test_layout     exit=0  Ran 10 tests  OK
     sharwa_mcp.tests.test_layout     exit=0  Ran 11 tests  OK
     DONE
   cmd.exe /c npm run build                     build_rc=0
    Tasks:    4 successful, 4 total
   sharwa-saas:typecheck: scanned=817 classified=817 unclassified=0
    Tasks:    5 successful, 5 total
   ```
   لا تسميات مهمة: لا ملف اختبار جديد منذ `-before`، فالشرط الإلزامي (1) متحقق فراغاً. الصفحة الجديدة مبنية: `apps/sharwa-docs/.next/server/app/docs/merchant/14-apps-ai-support/connect-claude.html`.
5. **الانحدار الكامل — أُعيد استخدامه** (بتعليمات الحلقة v4-fix3، لم أُعِده). المصدر `C:\Users\Public\r028t18-exec`: `_mode.txt` يذكر `head=955db109bd5b…` و`mode=fast` و`battery_start=2`/`battery_end=2`، والبصمة في البداية والنهاية `tables=218 rows=1770 digest=b3787bd9…`، والسطر الأخير `DONE`. قارنتُه بنفسي (سكربت على `summary.tsv`) مع آخر انحدار مقبول `r028t17-exec`:
   ```
   old 183 new 183 · old tests 2134 new tests 2134
   missing [] · decreased [] · bad [] · timeouts [] · added []
   err.log: 183 ملفاً، Σ Ran = 2134 · لا FAILED/ERROR · skipped=4
   ```
   الشرط الإلزامي (2) متحقق: لا تسمية اختفت ولا عدّ نقص.
6. **السجل**:
   - السطر الأول من §3 صادق: يسمّي المسارين الحساسين، ولا مساس بمصادقة ولا محافظ ولا مخططات ولا هجرة.
   - T170–T175 `[x]`، والبنود الخمسة المفتوحة عمداً (T009، T093، T159، T164، T165) `[ ]` بقراراتها، ولا `[ ]` غيرها في `tasks.md`. T175 عُلِّم في `955db109` بعد بناء وانحدار أخضرين، ثم أُعيدا عند `HEAD`.
   - `baseline/task-18.md` موجود بأقسامه (أ)–(هـ) من §2 البند 10. نصف `-before` من صف `restore-points.md` كان حاضراً.
   - صفر نداء حي، ولا ميزانية معتمدة ولا مستعملة. لا هجرة، فلا P-5.
7. **ملاحظات غير مانعة**:
   - (أ) `deploy/README.md` §5k البند 1 يقول إن الأقفال تُفحص «after the token»، لكن القفل الأول `SHARWA_MCP_ENABLED` يُفحص قبل الرمز وقبل أي قراءة (`channel_gate`)؛ والنقطة الفرعية تحته صحيحة. تصحيح لفظي يصلح مع مراجعة المالك.
   - (ب) كتلة `nginx` في §5k البند 4 مقترحة بـ `…` بدل أسطر `proxy_set_header`، وغير مطبَّقة في `nginx/sharwa.conf`. النص يقول ذلك صراحة، فعلى المشغّل إكمالها عند الإطلاق.
   - (ج) الانحدار الثاني للمنفّذ (`r028t18-exec-r2`) فشل فيه `ai_support.tests.test_semantic_query_model` مرة واحدة (HNSW، دين قائم منذ 020، ظهر في مراجعة المهمة 2). لم يُقبل الفشل: أُعيد الانحدار كاملاً عند `HEAD` نفسه فاخضرّ. الإصلاح الحتمي لمواصفة تمسّ `ai_support`.
   - (د) بنائي أعاد مخرجات Turbo من الكاش (المدخلات نفسها التي بناها المنفّذ عند `955db109`)؛ مخرَج الصفحة الجديدة موجود في `.next`.
8. **ينتظر مراجعة المالك سطراً بسطر** (البند 22 في القائمة أعلاه): §5k في `deploy/README.md` و`sharwa-skill.md:41` (مساران حساسان)، وصفحة التاجر وADR-028. لا قرار مفوَّض في هذه المهمة. البنود 1–21 باقية كما هي.
9. **الحفظ**: `c39916fd` = `chore(rp): accept 028 task 18` (صف `restore-points.md` وحده). **لم أضع الوسم `-after`** ولا `rp/028-closed`: الأول للحلقة بعد فحص ثوابت الخطوط الحمراء، والثاني بعد P-6 وحدها. لا مهمة تالية في `tasks.md`، فالحالة `IDLE` بسطر «P-6 بانتظار المالك» (نص T175).

**Checkpoint 3** (`sharwa-skill.md:132`، حرفياً): `تم إنجاز المهمة، هل أنتقل للمهمة التالية؟` — ولا مهمة تالية في 028: ما بقي جلسة P-6 للمالك، ثم `rp/028-closed`، ثم الدمج والدفع بيده.

### مراجعة المهمة 17 — الحكم: ACCEPTED (مراجعة مستقلة — `--review sensitive`)

> مراجع الحلقة المستقل (التشغيل `20261130-162546`، 2026-11-30 17:20). المهمة حساسة لأن رقمها في `.claude/SENSITIVE_TASKS` (028: 17). الفرق اختبارات ووثائق فقط، ولا مسار من `SENSITIVE_PATHS` فيه. لم أعدّل كوداً ولا اختباراً.

1. **الشروط المسبقة**: `git.exe status --short --branch` يعطي `## 028-sharwa-remote-mcp` نظيفة. `HEAD` = `7eda18d5`، و`rp/028-17-acceptance-before^{commit}` = `27cba963` (القاعدة، والوسم معنون `tag`). فوق القاعدة التزامان (`fb881de8`، `7eda18d5`)، ولا وسم `rp/028-17-acceptance-after`.
2. **الفرق كله** (`git.exe diff -M --stat rp/028-17-acceptance-before..HEAD`): `9 files changed, 1615 insertions(+), 7 deletions(-)`. كل مسار في «النطاق والملفات المتوقعة»: الوحدات الخمس الجديدة، و`run-baseline.ps1` (أربعة أسطر `+`: تعليقان وسطرا `$mcp +=`)، و`task-17.md`، و`tasks.md`، و`restore-points.md`. الأسطر `-` السبعة كلها علامات `[ ]` في `tasks.md`، **وصفر سطر `-` في أي اختبار قائم**. لا ملف إنتاج، ولا `migrations/`، ولا `packages/api-client`. لا `TODO` ولا `skip` ولا `@tag` في الإضافات. الالتزام الثاني `7eda18d5` يمسّ `tasks.md` وحده (3+/3−: T163، T168، T169).
3. **قراءة الاختبارات** (قرأتها كاملة):
   - `test_oauth_e2e.py`: الحالات الأربع عشرة مطابقة لترقيم `plan.md:470-473` حالةً حالة، وكلٌّ يثبت الرفض ورمزه وأن عدد `OAuthToken` لم يتغير. الموافقة بجلسة تاجر و`CSRF` مفروض. حماية SSRF الحقيقية (`cimd._download` الأصلي فوق مقبس مزيَّف): عنوان خاص أو loopback ⇒ لا اتصال أبداً، وتحويل أو حجم زائد ⇒ قراءة واحدة. المسارات الثلاثة الناجحة تنتهي بـ `tools/call`. `InspectorChecklistTests` يمرّ على البنود الخمسة للعصرين، والإصداران من `versions.LEGACY[-1]` و`versions.CURRENT` (نص E-028.27).
   - `test_latency.py`: أدوات القراءة مشتقة من `tools/list` (`readOnlyHint`، ≥ 27). تسخين غير محسوب، ثم 20 نداءً محسوباً لكل أداة، وp95 بأقرب رتبة. العتبتان 1.5ث/2ث تأكيدان صريحان. نقاط OAuth الست تشمل `/oauth/token` و`/oauth/register` والاكتشاف (نص E-028.26)، والمتجر بحجم جرد `eval_actions027`.
   - `test_isolation_e2e.py`: رمز «أ» على كل أداة في `tools/list` (32، ثلاثة إصدارات) بمعاملات «ب» نفسها، مع تأكيد أن كل أداة نوديت. وأثناء اتصال قائم: موظف موقوف أو مفصول، صلاحية مسحوبة، سياسة مطفأة أو حزمة معطَّلة، ومتجر معطَّل.
   - `test_catalog_review.py`: `sharwa_mcp --catalog` مقابل `EXPECTED` (32)، وصفوف §8.2 تُقرأ من `contracts/tools.md` نفسه. لا `NEVER` ولا مجال ممنوع، والكتابة = الأربع بالنسخة نفسها من السجل الافتراضي. SC-002 عبر HTTP: 3 × 4 أوضاع × بيئتان، وحالة المجال ثابتة. الحارس `test_confirm_is_called_by_its_channel_only` بلا تعديل.
   - `test_privacy_suite.py`: متجران بعلامات فريدة (اسم، هاتف، بريد، عنوان). كل أداة من الـ 32 تُنادى بكل معامل تعرفه البيانات، في عصرين، وفي `opaque` وفي `progressive` بلا `pii:contact`. الفحص على الرد كاملاً بعد فك JSON، مع تأكيد أن أدوات العملاء نجحت فعلاً (لا رفض عام يخفي تسرباً).
4. **البوابة أعدتها بنفسي** (على الشاحن، `BatteryStatus=2`):
   ```
   manage.py check                              System check identified no issues (0 silenced).
   makemigrations --check --dry-run --noinput   No changes detected
   cmd.exe /c npm run api:generate              rc=0 · git.exe diff --stat packages/api-client ⇒ (فارغ؛ تحذيرا LF/CRLF وحدهما)
   run-baseline.ps1 -ToolsOff -Labels … -OutDir C:\Users\Public\r028t17-review-labels
     sharwa_mcp.tests.test_oauth_e2e      exit=0  15  Ran 19 tests in 11.751s  OK
     sharwa_mcp.tests.test_latency        exit=0  36  Ran 2 tests in 32.859s   OK   (أعلى p95: get_store_numbers 104.5ms، run_health_check 76.3ms)
     sharwa_mcp.tests.test_isolation_e2e  exit=0  24  Ran 8 tests in 20.534s   OK
     sharwa_mcp.tests.test_catalog_review exit=0  17  Ran 9 tests in 13.505s   OK
     sharwa_mcp.tests.test_privacy_suite  exit=0  24  Ran 3 tests in 21.108s   OK
     DONE
   run-baseline.ps1 -ToolsOff -Only guards -OutDir C:\Users\Public\r028t17-review-guards
     api.core.tests.test_api_layout 11 OK · api.core.tests.test_route_table 3 OK · ai_actions.tests.test_layout 10 OK · sharwa_mcp.tests.test_layout 11 OK · DONE
   cmd.exe /c npm run build                     build_rc=0
    Tasks:    4 successful, 4 total
   sharwa-saas:typecheck: scanned=817 classified=817 unclassified=0
    Tasks:    5 successful, 5 total
   ```
5. **الانحدار الكامل — أُعيد استخدامه** (بتعليمات الحلقة v4-fix3، لم أُعِده). المصدر `C:\Users\Public\r028t17-exec`، ومنه: `_mode.txt` يذكر `head=7eda18d529f7…` و`mode=fast` و`battery_start=2`/`battery_end=2`، والبصمة في البداية والنهاية `tables=218 rows=1770 digest=b3787bd9…`، والسطر الأخير `DONE`. قارنتُه بنفسي (سكربت على `summary.tsv`) مع آخر انحدار مقبول `r028t16-review`:
   ```
   old 178 new 183 · old tests 2093 new tests 2134
   missing [] · decreased [] · bad [] · timeouts []
   added: test_catalog_review, test_isolation_e2e, test_latency, test_oauth_e2e, test_privacy_suite (sharwa_mcp.tests.*)
   err.log: 183 ملفاً، Σ Ran = 2134 · لا FAILED/ERROR · skipped=4
   ```
   الشرطان الإلزاميان متحققان. (1) كل ملف اختبار جديد يظهر بمساره النقطي بادئةً لتسمية ناجحة في `summary.tsv` (الخمس كلها). (2) لا تسمية من 178 اختفت، ولا عدّ نقص (2134 ≥ 2093). الحرّاس داخل الانحدار 11+3+10+11.
6. **السجل**:
   - السطر الأول من §3 صادق: صفر ملف إنتاج، ولا مساس بمصادقة ولا محافظ ولا مخططات ولا هجرة.
   - T162 وT166 وT167 `[x]`. T163 وT168 `[x]` بالحاشية حرفياً (E-028.26)، وعُلِّما في `7eda18d5` بعد انحدار أخضر، ثم أُعيد البناء والانحدار عند `HEAD`. T164 `[ ]` بحاشيته (E-028.27)، وT165 `[ ]`. T169 `[x]`.
   - `baseline/task-17.md` موجود: جدول SC-001…SC-016، وجدول p95، ومراجعة الكتالوج، و§5 للمالك. نصف `-before` من صف `restore-points.md` كان حاضراً.
   - صفر نداء حي، ولا ميزانية معتمدة ولا مستعملة.
   - E-028.26 وE-028.27 مطبَّقان بحدودهما: لا خادم ولا Inspector ولا `sharwa_db`، وأمر §5.1 مكتوب ولم يُشغَّل.
   - لا هجرة، فلا P-5 مطلوب.
7. **ملاحظات غير مانعة**:
   - (أ) `test_latency` تأكيد زمني داخل الانحدار. أعلى p95 عندي 104.5ms مقابل 58.9ms عند المنفّذ، والهامش واسع (×14)؛ لكن تشغيله على البطارية قد يبطئه، فالانحدار على الشاحن كما هو.
   - (ب) جدول SC في `task-17.md` يسمّي دين SC-016 («على متجر التقييم في P-6») وSC-012 («المراقبة الحية») باسم P-6، لا بمعرّف قرار مستقل. هو مسمّى وغير مسكوت عنه، ويُجمَع في وثيقة الإغلاق (المهمة 18، البند 10 (د)).
   - (ج) أمر §5.1 يضبط `SET TRANSACTION READ ONLY` بعد أول استعلام في المعاملة (`search_path`)، وPostgreSQL يقبل التحويل إلى القراءة وحدها أثناء المعاملة. الأمر للمالك ويراجعه سطراً بسطر (البند 21).
   - (د) `test_catalog_review` يقرأ `contracts/tools.md` من `apps/sharwa-front/specs/…` (مسار عابر للتطبيقات). نقل وثائق المواصفة لاحقاً يكسره.
8. **ينتظر مراجعة المالك سطراً بسطر** (البند 21 في القائمة أعلاه). لا مسار حساس في الفرق، ولا قرار مفوَّض مُعلَّم حساساً في هذه المهمة (E-028.26 «حساس: لا»، E-028.27 «حساس: لا»). ينتظر المالك أمر القراءة على `eval_actions027` في `task-17.md` §5.1 قبل تشغيله على `sharwa_db`، ودَينا SC-004/SC-014، وT164 بجوار T093، وT165.
9. **الحفظ**: `b5fc73d8` = `chore(rp): accept 028 task 17` (صف `restore-points.md` وحده). **لم أضع الوسم `-after`**: الحلقة تضعه بعد فحص ثوابت الخطوط الحمراء. نُقلت حقيقتان إلى `.claude/MEMORY.md`، وأُعيدت كتابة يوميات المواصفة.

**Checkpoint 3** (`sharwa-skill.md:132`، حرفياً): `تم إنجاز المهمة، هل أنتقل للمهمة التالية؟` — وموافقة المالك عليها هي `تسليم: نفّذ` (أو إطلاق الحلقة بعدد مهامها).

### تجهيز المهمة 18

- **البحث في الاختبارات القائمة**: النتيجة في §1 «الاستثناءات». المهمة وثائق فقط، ولا اختبار يقرأ الملفات التي ستلمسها، فلا تأكيد قائم يُتوقع كسره ولا استثناء مطلوب.
- **`MIGRATION: none`**: نص المهمة 18 في `tasks.md:371` («وثائق فقط»)، وجدول الملخص «هجرة: —».
- **نقاط التوقف**: لا شيء داخل الحلقة. وسم `rp/028-closed` بعد P-6 (نص T175). عند القبول تصير الحالة `IDLE` بسطر «P-6 بانتظار المالك».
- **تفسير «`tasks.md` كله معلَّم» (T170)**: هذا ليس قراراً جديداً، بل تطبيق لقرارات محسومة. البنود الخمسة المفتوحة عمداً تبقى `[ ]` بقراراتها: OD-9.1 (T009)، E-028.9 (T093)، OD-8/P-6 (T159)، E-028.27 (T164)، `tasks.md:361` (T165). تعليم أي منها `[x]` داخل الحلقة مخالفة.
- **حساسية متوقعة**: `deploy/README.md` و`sharwa-skill.md` (و`AGENTS.md`/`.clinerules`) في `SENSITIVE_PATHS`، فالمراجعة المستقلة تلقائية.

### تقرير المنفّذ — المهمة 18 (منقول من §3 عند تجهيز المهمة 19)

**مسارات حساسة في الفرق (`.claude/SENSITIVE_PATHS`): `apps/sharwa-saas/deploy/README.md` و`sharwa-skill.md`.** وثائق فقط: لا مساس بمصادقة ولا محافظ ولا Sharwa Pay ولا منطق مخططات ولا هجرة (الوثائق تصفها فقط). `AGENTS.md` و`.clinerules` لم يُلمسا.

### التقرير — المهمة 18 (T170–T175)، الجولة 1

1. **الالتزامان** فوق القاعدة `b5fc73d8` (والوسم المعنون `rp/028-18-docs-before` عليها):
   - `2612037e docs(028): task 18 - closing documentation (T170-T175)` — 12 ملفاً، `619 insertions(+), 9 deletions(-)`: `ADR-028-sharwa-remote-mcp.md` (جديد)، `PROJECT_SPEC.md`، رأس `027-ai-actions-core/spec.md`، `deploy/README.md` (§5k)، `connect-claude.mdx` (جديد) و`meta.json`، `sharwa-skill.md` (السطر 41، **Next number: 029**)، رأسا `spec.md`/`plan.md` لـ 028، `baseline/task-18.md` (جديد)، `tasks.md`، `restore-points.md`.
   - `955db109 chore(028): task 18 - mark T175 after a green build and full regression at 2612037e` — `task-18.md` (§9.1) و`tasks.md` (T175) وحدهما. ثم أُعيد البناء والانحدار عند `955db109` (§2 البند 11).
   - `.env.example` **بلا تغيير**: كتلة `SHARWA_MCP_*` (21 متغيراً) مطابقة لـ `config/settings.py` (`task-18.md` §6، أمر `grep` بمخرجه: الفرق لا شيء).
   - لا `*.py` ولا `*.ts(x)` ولا `migrations/` ولا `packages/api-client`. `gate-check` البند 5: «12 مساراً كلها في النطاق».
2. **`tasks.md`**: T170–T175 `[x]` كلها. المفتوح عمداً خمسة بقرار كلٍّ (`task-18.md` §3): T009 (OD-9.1)، T093 (E-028.9)، T159 (OD-8)، T164 (E-028.27)، T165 (`tasks.md:361`).
3. **البوابة**:
   ```
   manage.py check                              System check identified no issues (0 silenced).
   makemigrations --check --dry-run --noinput   No changes detected
   cmd.exe /c npm run api:generate              rc=0 · git.exe diff --stat packages/api-client ⇒ (فارغ)
   docs:check (السكربتات منفردةً؛ السلسلة تفشل عند القاعدة)  check_links base 77 broken = head 77 broken · check_terms مطابق · coverage يفشل عند القاعدة وHEAD (ملف 003 غائب)
   cmd.exe /c npm run build  (عند 955db109، على الشاحن)  rc=0
    Tasks:    4 successful, 4 total
   sharwa-saas:typecheck: scanned=817 classified=817 unclassified=0
    Tasks:    5 successful, 5 total
   gate-register --kind build --rc 0 ⇒ head=955db109bd5b0c9ee527abebe3d0136be57f4261
   ```
4. **الانحدار الكامل** `run-baseline.ps1 -ToolsOff -OutDir C:\Users\Public\r028t18-exec` (PID 37588، `regression-register --role exec` عند `955db109`):
   ```
   head=955db109bd5b0c9ee527abebe3d0136be57f4261  mode=fast  battery_start=2  battery_end=2
   started=2026-11-30T17:51:56  ended=2026-11-30T18:16:27
   fingerprint_start = fingerprint_end = tables=218 rows=1770 digest=b3787bd9d8410c137db237c003283e30
   summary.tsv: 183 أمراً · 2134 اختباراً · exit≠0: 0 · TIMEOUT: 0 · skipped=4 · DONE
   الحرّاس: test_api_layout 11 OK · test_route_table 3 OK · ai_actions.tests.test_layout 10 OK · sharwa_mcp.tests.test_layout 11 OK
   testdb-leftover: nothing to drop
   gate-check: ok=true، البنود 1–8 كلها ناجحة
   ```
   مطابق لخط الأساس `r028t17-exec` (183 / 2134 / `skipped=4`)، لا تسمية اختفت.
   **سجل الانحدارات الثلاثة كاملاً** (لا شيء مخفي): الأول عند `2612037e` أخضر. الثاني عند `955db109` فيه فشل متقطع واحد في `test_semantic_query_model` (HNSW)، محفوظ في `C:\Users\Public\r028t18-exec-r2`، والتفاصيل في «حقائق مكتشفة» أدناه. الثالث عند `955db109` نفسه (أعلاه) أخضر، ونجح فيه `ai_support.tests.test_semantic_query_model` (`Ran 22 tests … OK`). لم يُعدَّل أي اختبار، ولم يُقبل الفشل، وأُعيد الانحدار كاملاً لا جزئياً. **للمراجع**: الاختبار المتقطع دين قائم منذ 020، وأقترح إصلاحه الحتمي في مواصفة تمسّ اختبارات `ai_support` (سطر `LESSON` في `.claude/LESSONS_PROPOSED.md`).
5. **النداءات الحية**: صفر، ولا ميزانية معتمدة ولا مستعملة. لا هجرة، فلا P-5.
6. **ينتظر مراجعة المالك**: البند 22 في القائمة أعلاه، وهو §5k في `deploy/README.md` وصفحة التاجر و`sharwa-skill.md`. مراجع كل ادعاء في `task-18.md` §7. لم أضع الوسم `-after` ولا `rp/028-closed`.

REGRESSION-LAUNCHED: C:\Users\Public\r028t18-exec

### حقائق مكتشفة

FACT: الانحدار الأول عند `2612037e` أخضر: 183 أمراً، 2134 اختباراً، صفر فشل، صفر `TIMEOUT`، `skipped=4` — `baseline/task-18.md` §9.1.
FACT: الانحدار الثاني عند `955db109` (بعد التزام تعليم T175، ملفا Markdown وحدهما: `git.exe diff --stat 2612037e..955db109` = `task-18.md` و`tasks.md`) فيه فشل واحد: `ai_support.tests.test_semantic_query_model` `exit=1` `FAILED (failures=1)`، `test_cosine_distance_orders_nearest_first` (`test_semantic_query_model.py:117`): `['q-near'] != ['q-near', 'q-far']`. البقية 182 أمراً `exit=0`، والعدّ 2134، و`TIMEOUT` صفر — محفوظ كاملاً في `C:\Users\Public\r028t18-exec-r2`.
FACT: هو الفشل المتقطع نفسه الذي ظهر في مراجعة المهمة 2 (`C:\Users\Public\r028t2-review-r1\summary.tsv`، الرسالة نفسها حرفياً) وسُجِّل «لم يُعالَج، وقد يعود» (`baseline/task-2.md:142`). الكود والاختبار لم يتغيرا منذ 020 (`git.exe log -- ai_support/tests/test_semantic_query_model.py ai_support/models.py`). الفرضية: فهرس HNSW تقريبي (`ai_support/migrations/0002_semanticquery.py:5`)، وقد يُرجع مسحُه صفاً واحداً من صفين حين يختاره المخطِّط في قاعدة اختبار معاد استعمالها. لم أُثبتها بـ `EXPLAIN`: المهمة وثائق فقط، ولا تعديل على اختبار ولا على كود.
FACT: لم يُقبل الفشل ولم يُعدَّل أي اختبار. أُعيد الانحدار الكامل كاملاً عند `HEAD` نفسه `955db109` (PID 37588، `regression-register --role exec` في 17:51:56)، على نمط المهمة 2 (F-2). البناء عند `955db109`: `Tasks: 4 successful` + `unclassified=0` + `Tasks: 5 successful`، مسجَّل بـ `gate-register --kind build --rc 0`.



### سجل المراجعات السابقة

- **المهمة 18** — ACCEPTED (مراجعة مستقلة، `--review sensitive`) 2026-11-30 عند `955db109` في جولة واحدة؛ `c39916fd` = التزام القبول (الوسم `-after` للحلقة). الفرق 12 ملفاً وثائق في النطاق؛ ادعاءات §5k وصفحة التاجر طابقها المراجع بالكود؛ الحرّاس 11+3+10+11 في `r028t18-review-guards`؛ البناء 4/4 + 5/5؛ الانحدار 2134/183 من `r028t18-exec` أُعيد استخدامه وقورن بـ `r028t17-exec`. ملاحظات غير مانعة (أ)–(د) في مراجعة المهمة 18 أعلاه. الحالة `IDLE` — P-6 بانتظار المالك.
- **المهمة 17** — ACCEPTED (مراجعة مستقلة، `--review sensitive`) 2026-11-30 17:20 عند `7eda18d5` في جولة واحدة؛ `b5fc73d8` = التزام القبول (الوسم `-after` تضعه الحلقة). الوحدات الخمس أعاد المراجع تشغيلها في `r028t17-review-labels` (41 اختباراً)، والحرّاس 11+3+10+11 في `r028t17-review-guards`. الانحدار الكامل 2134/183 من `r028t17-exec` أُعيد استخدامه وقورن بـ `r028t16-review`. البناء 4/4 + 5/5. ملاحظات غير مانعة (أ)–(د) في مراجعة المهمة 17 أعلاه.
- **E-028.26** (AUTO-FABLE، 12:14) و**E-028.27** (AUTO-FABLE، 12:16)، التشغيل `20261130-114627`: T163/T168 في قاعدة الاختبار وحدها `[x]` بحاشية، وجزء `eval_actions027` صار `DEFERRED-OWNER: P-6` بأمر مكتوب لم يُشغَّل؛ وT164 `[ ]` مع بديل آلي `InspectorChecklistTests`. نُفِّذا بحدودهما في `fb881de8` و`7eda18d5`.
- **المهمة 16** — ACCEPTED (مراجعة مستقلة) 2026-11-30 12:35 عند `5bb04a3b`؛ التفصيل في صف `restore-points.md` و`baseline/task-16.md`.
- **E-028.24** (AUTO-FABLE، 10:26) و**E-028.25** (AUTO-OPUS، 10:28)، التشغيل `20261130-095715`: الأسطر الثلاثة `test_jsonrpc.py:223` و`test_versions.py:81,168` لأسماء الكتيّبات؛ وغلاف `node --test` `ui/tests/test_card_node.py` وسطره في `$mcp`؛ نُفِّذا بحدودهما في `b93b8f27`.
- **المهمة 15** — ACCEPTED (مراجعة مستقلة) 2026-11-30 10:25 عند `a7051201` (التفصيل كان في §4 قبل هذا التجهيز؛ صف `restore-points.md` و`baseline/task-15.md` يحفظانه).
- **المهمة 15** — ACCEPTED (مراجعة مستقلة) 2026-11-30 10:25 عند `a7051201` بعد جولتين (الجولة 1 `BLOCKED` بقرار E-028.23: سقف استعلامات `test_catalog.py:113`)؛ `36e745e1` = التزام القبول (الوسم `-after` للحلقة). الانحدار 2068/174 في `r028t15-review`؛ الحرّاس 11+3+10+11؛ البناء 4/4 + 5/5؛ ملاحظات غير مانعة (أ)–(هـ) في مراجعة المهمة 15 أعلاه.
- **E-028.22** (AUTO-FABLE، حساس، 01:06) و**E-028.23** (AUTO-FABLE، 01:44)، التشغيل `20261129-212728`: الأسطر السبعة لتسجيل `finance`؛ وسقف `test_catalog.py:113` `60` ⇒ `64`؛ نُفِّذا بحدودهما في `0d2ec1f5` و`01b8e6ff`.
- **المهمة 14** — ACCEPTED (مراجعة مستقلة) 2026-11-30 01:20 عند `39b6f526` في جولة واحدة؛ `3a84712f` = التزام القبول. الانحدار 2039/172 في `r028t14-review`؛ ملاحظات غير مانعة (أ)–(هـ): `list_low_stock` يُبقي أسماء المنتجات وأعداد التنبيه للمتجر كله لعضو محدود الفروع؛ `list_orders` يسجّل `customer_ref` حتى بلا `customers.view`؛ `list_orders` بلا بحث حر؛ `search_audience` تسجّل نص `EmbeddingUnavailable` في السجل؛ `list_low_stock` بلا صفحات.
- **E-028.18** (AUTO-FABLE، حساس، 22:57) و**E-028.19** (AUTO-FABLE، حساس، 23:00): الحزمتان `marketing`/`docs` وسطرا `test_registry_v3.py:66` و`test_config.py:83`؛ والأسطر التسعة؛ و**E-028.20** (AUTO-FABLE، 23:43): `search_audience` في `ai_support/services/retrieval.py`؛ و**E-028.21** (AUTO-OPUS، 23:45): `'no_such_tool'` في ثلاثة أسطر و`test_catalog.py:86`؛ كلها في التشغيل `20261129-212728`، ونُفِّذت بحدودها في `57e7577f` و`f5fbb134`.
- **المهمة 13** — ACCEPTED (مراجعة مستقلة) 2026-11-29 23:05 عند `4f5de76a` في جولة واحدة؛ `f7310e20` = التزام القبول (الوسم `-after` للحلقة). الانحدار 2005/170 في `r028t13-review`؛ الحرّاس 11+3+10+7؛ البناء 4/4 + 5/5؛ ملاحظات غير مانعة (أ)–(هـ) في مراجعة المهمة 13 أعلاه.
- **E-028.16** (AUTO-FABLE، حساس، التشغيل `20261129-175543`، 20:01): الحزمة `store` بـ `register_toolset` واستيراد الوحدات في `ready()` وسطر `test_registry_v3.py:66`؛ و**E-028.17** (AUTO-OPUS، حساس، 20:03): الأسطر العشرة في خمسة اختبارات قائمة؛ نُفِّذا بحدودهما في `74d89053`.
- **المهمة 12** — ACCEPTED (مراجعة مستقلة) 2026-11-29 20:10 عند `f813aa90` بعد جولتين (الجولة 1 `BLOCKED` بقرارين: E-028.14 `test_call.py:290` وE-028.15 نص الحالة)؛ `de02877f` = التزام القبول (الوسم `-after` للحلقة). الانحدار 1974/168 في `r028t12-review`؛ الحرّاس 11+3+10+7؛ البناء 4/4 + 5/5؛ ملاحظات غير مانعة (أ)–(د) في مراجعة المهمة 12 أعلاه وفي صف `restore-points.md`.
- **E-028.13** (AUTO-OPUS، حساس، التشغيل `20261129-175543`، 18:06): الأسطر التسعة في `test_config.py:83` و`test_catalog.py:32,41,92,112` و`test_isolation.py:127` و`test_registry_overlay.py:51-52` و`test_no_llm.py:50` و`config/settings.py:1246`؛ نُفِّذ بحدوده في المهمة 12.
- **E-028.14** (AUTO-OPUS، 18:48) و**E-028.15** (AUTO-FABLE، 18:50): سطرا `test_call.py:37,290`؛ والخيار (ب) لنص الحالة في جدول القناة؛ نُفِّذا بحدودهما في `63bc9376`.
- **المهمة 11** — `SELF-ACCEPTED` (بلا مراجعة مستقلة — `--review sensitive`) 2026-11-29 18:05 عند `03ee2b71` بعد ثلاث جولات (الجولة 1 `GATE-FAILED`: انحدار وبناء مسجَّلان عند القاعدة وثلاثة ملفات خارج النطاق؛ E-028.11 وE-028.12 رُفضا آلياً بعيب `verdict-check` في `[...path]`، فنُقل `connect.ts` إلى `schemas.ts` في `03ee2b71`، واعتمد المالك E-028.12)؛ `79e9dcd6` = التزام القبول. الانحدار 1947/165 في `r028t11-exec` عند `HEAD`؛ الحرّاس 11+3+10+7؛ البناء 4/4 + 5/5؛ مفتوحان غير مانعين في البند 15 أعلاه.
- **المهمة 10** — ACCEPTED 2026-11-29 15:45 عند `27de096a`؛ `ec059bf3` = `rp/028-10-consent-api-after`. الانحدار 1943/164 في `r028t10-review`؛ الحرّاس 11+3+10+7؛ ملاحظات غير مانعة: (أ) `deny` بلا ربط بالمتجر، (ب) مالك متجر مرتبط يرى ويلغي تفويضاً يشمل متجره بـ `stores:linked`، (ج) `test_the_package_never_imports_the_model_provider` لا ينزل إلى `views/`، (د) الإلغاء والسياسة متاحان والقناة مطفأة؛ التفاصيل في صف `restore-points.md` و`baseline/task-10.md`.
- **المهمة 9** — ACCEPTED 2026-11-29 14:00 عند `4596c58a`؛ `7a403f25` = `rp/028-09-adapter-after`. الانحدار 1912/161 في `r028t9-review`؛ الحرّاس 11+3+10+7؛ ملاحظات غير مانعة: (أ) رفض الميزة/السياسة في المهايئ بلا صف في `ActionAuditLog`، (ب) منع التكرار أثناء نداء جارٍ، (ج) `pagination.page` بلا مستهلك بعد، (د) السقفان حد ناعم، (هـ) النطاق يُفحص بعد حلّ المتجر؛ التفاصيل في صف `restore-points.md` و`baseline/task-9.md`.
- **E-028.10** (AUTO-OPUS، حساس، التشغيل `20261129-125030`، 14:03): الخيار (أ) — هدف `mock.patch` في `test_pending_api.py:211` و`test_isolation_api.py:151` وقيمة `module` للمسارات الثلاثة القائمة في `route_table.json` إلى `api.ai_actions.views.pending`؛ نُفِّذ بحدوده في المهمة 10 (خمسة أسطر).
- **المهمة 8** — ACCEPTED 2026-11-29 06:05 عند `496f8528`؛ `af2313eb` = `rp/028-08-transport-after`. الانحدار 1851/154 في `r028t8-review`؛ الحرّاس 11+3+10+7؛ ملاحظات غير مانعة: (أ) مطابقة المورد بطلبات التفويض الباقية بلا عمود مورد على الرمز، (ب) إصدار غير مدعوم في `initialize` ⇒ `-32602`، (ج) تعليق التفويض بعد كاش التحقق ≤ 60ث، (د) حالة حساب المالك لا تُفحص عند `/mcp`، (هـ) جسم بلا `Content-Length` يُقرأ كاملاً؛ التفاصيل في صف `restore-points.md` و`baseline/task-8.md`.
- **E-028.9** (AUTO-FABLE، حساس، التشغيل `20261129-051133`، 06:07): المهمة 9 بلا فحص MCP Inspector اليدوي؛ `--mint-dev-token` على قاعدة الاختبار وحدها مع اختبار رفضه بلا `DEBUG`، واختبار آلي `POST /mcp` على العصرين؛ `DEFERRED-OWNER: P-6`؛ T093 يبقى `[ ]`؛ نُفِّذ بحدوده في المهمة 9.
- **المهمة 7** — ACCEPTED 2026-11-29 02:20 عند `833d40cc`؛ `0bd2c6ab` = `rp/028-07-core-after`. الانحدار 1781/150 في `r028t7-review` (`summary.tsv` أسقط سطر `test_issue_invoice_tool`، والعدّ من 150 `err.log`)؛ `describe_all()` مطابق عدا `effects`؛ ملاحظات غير مانعة: (أ) أحداث `denied`/`failed` تُكتب في `dry_run`، (ب) `.delay()` المباشر داخل `execute` لا يتراجع، (ج) تعليق `CELERY_BEAT_SCHEDULE` قديم بعد OD-5، (د) مسودة `mcp` بتأكيد السياسة في `mcp_mode='draft'` تُقترح ثم يُرفض تأكيدها (FR-043)؛ التفاصيل في صف `restore-points.md` و`baseline/task-7.md`.
- **المهمة 6** — ACCEPTED 2026-11-29 01:30 عند `9cde38ad`؛ `5cf51483` = `rp/028-06-policy-fields-after`. الانحدار 1744/146 في `r028t6-review`؛ الهجرتان `ai_actions/0003` و`billing/0021` اعتمدهما المالك نفسه (P-5)، بصمتاهما و`sqlmigrate` مطابقة للتقرير؛ التفاصيل في صف `restore-points.md` و`baseline/task-6.md`.
- **E-028.8** (AUTO-FABLE، حساس، التشغيل `20261129-010118`، 01:25): استثناء `test_policy_v2.py::test_v2_resources_actions_and_open_cells_match_plan_5_2` (التوبل و`expected_open` و`15`⇒`17`) و`test_tools_policy.py::test_phase_one_opens_read_for_the_seven_resources_only` (`expected`) لموردي `carts` و`docs` قراءةً؛ نُفِّذ في المهمة 7 بحدوده (14 مورداً، 17 خلية)، والسطر `('ledger', 'read'),` في `policy.py` حرفي لأن `tampered_never` يستبدله نصياً.
- **المهمة 5** — ACCEPTED 2026-11-28 23:38 عند `437a9fd8`؛ `2d200f74` = `rp/028-05-token-flow-after`. الانحدار 1732/145 في `r028t5-review`؛ `test_beat_fanout` 8 و`test_tasks_package` 8؛ ملاحظات غير مانعة: (أ) التحديث بنطاق أضيق يعيد نطاق التفويض كاملاً، (ب) إجراءات `admin.py` تسري خلال ≤ 60ث (كاش التحقق)، (ج) إعادة استعمال رمز تفويض تُرفض ولا تلغي ما صدر منه، (د) `linked_tenants` بقاعدة `merchant_rollup`؛ التفاصيل في صف `restore-points.md` و`baseline/task-5.md`.
- **المهمة 4** — ACCEPTED 2026-11-28 22:48 عند `d17c4561`؛ `c14aaf4f` = `rp/028-04-discovery-after`. الانحدار 1670/140 في `r028t4-review`.
- **المهمة 3** — ACCEPTED 2026-11-28 21:50 عند `435c1165`؛ `417ecb94` = `rp/028-03-oauth-models-after`. الانحدار 1615/135.
- **المهمة 2** — ACCEPTED 2026-11-28 21:05 عند `3b950b39` بعد جولتين؛ `9e088196` = `rp/028-02-skeleton-after`.
- **المهمة 1** — ACCEPTED 2026-11-28 19:46 عند `fa2b4dbd`؛ `b9c0431a` = `rp/028-01-foundation-after`.
- **E-028.6** (AUTO-FABLE، حساس، التشغيل `20261128-184503`): استثناء `test_channel_off.py` السطرين 103 و108؛ يغطي المهمتين 5 و8 لهذا الملف، ويمنع أي تعديل آخر عليه.
- **E-028.7** (AUTO-FABLE، حساس، التشغيل `20261128-220014`): استثناء `test_metadata.py` السطر 105؛ نُفِّذ في المهمة 5، وحذف `'/mcp'` وحدها في المهمة 8 (نُفِّذ).
- **P-5 للمهمة 6** (المالك نفسه، 2026-11-29 ~00:15): اعتمد الهجرتين `ai_actions/0003` و`billing/0021` بنفسه بعد مراجعة المخطِّط؛ الخطوة أكملها المخطِّط بأمره (`9cde38ad`، `baseline/task-6.md` §6).

## 5. السجل

| الوقت | من | الانتقال | ملاحظة |
|---|---|---|---|
| 2026-12-01 20:15 | Code (المنفّذ) | `READY_FOR_CODE` ⇒ `READY_FOR_REVIEW` (المهمة 19، الجولة 1) | `rp/028-19-premerge-before` على `c39916fd` · `e5bf7eb2` (16 ملفاً في النطاق، لا هجرة) · `test_connect_route` 21 OK · البناء 4/4 + 5/5 مسجَّل عند `HEAD` · الانحدار `r028t19-exec`: 184 أمراً، 2155 اختباراً، صفر فشل، صفر TIMEOUT، `skipped=4`، البصمة ثابتة · الحرّاس 11+3+10+11 · `api-client` بلا فرق · ESLint 12 ⇒ 0 · صفر نداء حي |
| 2026-11-30 | Code (مراجع الحلقة) | `READY_FOR_REVIEW` ⇒ ACCEPTED (المهمة 18) ⇒ `IDLE` (P-6 بانتظار المالك) | التشغيل `20261130-175014` · مراجعة مستقلة (`--review sensitive`، `deploy/README.md` و`sharwa-skill.md`): الفرق 12 ملفاً في النطاق، صفر ملف كود أو هجرة، `api-client` بلا فرق، الادعاءات مطابقة للكود. الحرّاس 11+3+10+11 والبناء 4/4 + 5/5 أعدتها بنفسي. الانحدار الكامل أُعيد استخدامه من `r028t18-exec` عند `955db109`: 2134/183، صفر فشل، صفر TIMEOUT، `skipped=4`، لا تسمية اختفت ولا عدّ نقص عن `r028t17-exec` · `c39916fd` = التزام القبول (الوسم `-after` للحلقة) · لا مهمة تالية |
| 2026-11-30 17:20 | Code (مراجع الحلقة) | `READY_FOR_REVIEW` ⇒ ACCEPTED (المهمة 17) ⇒ المهمة 18 `READY_FOR_CODE` | التشغيل `20261130-162546` · مراجعة مستقلة (`--review sensitive`): الفرق 9 ملفات في النطاق، صفر ملف إنتاج، صفر سطر `-` في اختبار قائم، `api-client` بلا فرق. الوحدات الخمس (19+2+8+9+3) والحرّاس 11+3+10+11 أعدتها بنفسي، والبناء 4/4 + 5/5. الانحدار الكامل أُعيد استخدامه من `r028t17-exec` عند `7eda18d5`: 2134/183، صفر فشل، صفر TIMEOUT، `skipped=4`، لا تسمية اختفت ولا عدّ نقص عن `r028t16-review` · `b5fc73d8` = التزام القبول (الوسم `-after` للحلقة) · حقيقتان إلى `.claude/MEMORY.md` · المهمة 18 `MIGRATION: none`، وثائق فقط، لا تأكيد قائم يُكسر |
| 2026-11-30 16:25 | Code (منفّذ الحلقة) | `READY_FOR_CODE` ⇒ `READY_FOR_REVIEW` (المهمة 17) | التشغيل `20261130-143306`/`20261130-161856` · `fb881de8` + `7eda18d5`؛ 9 ملفات في النطاق، صفر ملف إنتاج؛ الانحدار عند `7eda18d5` 183/2134 صفر فشل صفر TIMEOUT `skipped=4`؛ البناء 4/4+5/5؛ T164/T165 `[ ]` (DEFERRED-OWNER: P-6) |
| 2026-11-29 20:10 | Code (مراجع الحلقة) | `READY_FOR_REVIEW` ⇒ ACCEPTED (المهمة 12) ⇒ مسودة المهمة 13 تنتظر `E-028.16` و`E-028.17` | التشغيل `20261129-175543` · مراجعة مستقلة: الفرق 19 ملفاً في النطاق والنطاق المضاف، أسطر `-` في الاختبارات القائمة = E-028.13 (تسعة) + E-028.14 (اثنان)، `api-client` بلا فرق، الانحدار أُعيد في `r028t12-review` على `f813aa90` 1974/168 صفر فشل صفر TIMEOUT `skipped=4` (لا تسمية اختفت ولا عدّ نقص)، الحرّاس 11+3+10+7، البناء 4/4 + 5/5 · `de02877f` = التزام القبول (الوسم `-after` للحلقة) · 3 حقائق إلى `.claude/MEMORY.md` · المهمة 13 `MIGRATION: none`؛ الحزمة `store` غير مسجَّلة ⇒ `OWNER-DECISION: E-028.16`، وأعداد الكتالوج و`mcp_registry().get` لأداة الاتصال ⇒ `OWNER-DECISION: E-028.17` |
| 2026-11-29 20:01 | AUTO-FABLE | قرار مفوَّض `E-028.16` (§4، المستوى 2) ⇒ `READY_FOR_REVIEW` | التشغيل `20261129-175543` · اعتُمد بتفويض المالك (AUTO-FABLE E-028.16) الخيار (أ) مع تشديدين واستثناء مسمّى واحد: تُعرَّف الحزمة `store` في `apps/sharwa-saas/sharwa_mcp/toolsets/store.py`  |
| 2026-11-29 20:03 | AUTO-OPUS | قرار مفوَّض `E-028.17` (§4، المستوى 1) ⇒ `READY_FOR_CODE` | التشغيل `20261129-175543` · اعتُمد بتفويض المالك (AUTO-OPUS E-028.17) الخيار (أ) بحدوده الحرفية. هذا استثناء محدود على أسطر مسمّاة في خمسة اختبارات قائمة، ليتّسع لأدوات المهمة 13 الست. هي  |
| 2026-11-29 21:00 | المخطِّط (بأمر المالك) | `READY_FOR_CODE` (المهمة 13) — القاعدة `de02877f` ⇒ `0f6e045f` | `chore(build)`: `turbo.json` يستثني `.next/dev/**` من مخرجات `build` (217 GB في `.turbo/cache` حُذفت بموافقة المالك 18:05) |
| 2026-11-29 22:30 | Code | `READY_FOR_CODE` ⇒ `READY_FOR_REVIEW` (المهمة 13، الجولة 1) | التشغيل `20261129-212728` · `74d89053` (المهمة) + `4f5de76a` (T137) · E-028.16 وE-028.17 بحدودهما الحرفية (الأعداد الفعلية = الملزمة) · الانحدار عند `HEAD` في `r028t13-exec`: 170 أمراً، 2005 اختبارات، صفر فشل، صفر TIMEOUT، `skipped=4` (وقبله مطابق عند `74d89053` في `r028t13-exec-r1`) · البناء 4/4 + 5/5 مسجَّل عند `HEAD` · الحرّاس 11+3+10+7 · `api-client` بلا فرق · أكبر أرشيف turbo 33 MB |
| 2026-11-29 23:05 | Code (مراجع الحلقة) | `READY_FOR_REVIEW` ⇒ ACCEPTED (المهمة 13) ⇒ مسودة المهمة 14 تنتظر `E-028.18` و`E-028.19` | التشغيل `20261129-212728` · مراجعة مستقلة: الفرق 19 ملفاً في النطاق والنطاق المضاف، أسطر `-` في الاختبارات القائمة = E-028.17 (عشرة) + E-028.16 (سطر)، `api-client` بلا فرق، الانحدار في `r028t13-review` (PID 34900) 2005/170 صفر فشل صفر TIMEOUT `skipped=4` لا تسمية اختفت، البناء 4/4 + 5/5 · `f7310e20` = التزام القبول (الوسم `-after` للحلقة) · قراران مقترحان حساسان للمهمة 14 |
| 2026-11-29 22:57 | AUTO-FABLE | قرار مفوَّض `E-028.18` (§4، المستوى 2) ⇒ `READY_FOR_REVIEW` | التشغيل `20261129-212728` · اعتُمد بتفويض المالك (AUTO-FABLE E-028.18) الخيار (أ) بحدوده الحرفية مع تشديدات: تُسجَّل الحزمة `marketing` في `apps/sharwa-saas/sharwa_mcp/toolsets/reads.py` و |
| 2026-11-29 23:00 | AUTO-FABLE | قرار مفوَّض `E-028.19` (§4، المستوى 2) ⇒ `READY_FOR_CODE` | التشغيل `20261129-212728` · اعتُمد بتفويض المالك (AUTO-FABLE E-028.19) الخيار (أ) بحدوده الحرفية: استثناء محدود على تسعة أسطر قائمة لتتّسع لأدوات المهمة 14 الخمس (`search_docs_chunks`، `li |
| 2026-11-29 23:50 | Code | `READY_FOR_CODE` ⇒ `READY_FOR_REVIEW` (المهمة 14، الجولة 1، `BLOCKED` + `OWNER-DECISION: E-028.20`، `E-028.21`) | التشغيل `20261129-212728` · `57e7577f` · T139–T141 وT143 `[x]`؛ T138/T142/T144/T145 مفتوحة · الانحدار عند `HEAD` في `r028t14-exec`: 171 أمراً، 2026 اختباراً، 0 TIMEOUT، `skipped=4`، 10 فشل في 7 تسميات كلها القراران · البناء 4/4 + 5/5 مسجَّل عند `HEAD` · الحرّاس 11+3+10+7 · `api-client` بلا فرق |
| 2026-11-29 23:43 | AUTO-FABLE | قرار مفوَّض `E-028.20` (§3، المستوى 2) ⇒ `READY_FOR_REVIEW` | التشغيل `20261129-212728` · اعتُمد بتفويض المالك (AUTO-FABLE E-028.20) الخيار (أ) مع تشديدات: تُضاف دالة قراءة جديدة واحدة في `apps/sharwa-saas/ai_support/services/retrieval.py` (مثلاً `se |
| 2026-11-29 23:45 | AUTO-OPUS | قرار مفوَّض `E-028.21` (§3، المستوى 1) ⇒ `READY_FOR_CODE` | التشغيل `20261129-212728` · اعتُمد بتفويض المالك (AUTO-OPUS E-028.21) الخيار (أ) بحدوده الحرفية. هو استثناء محدود على أربعة أسطر قائمة. في `test_call.py:206` و`test_jsonrpc.py:151` و`test_ |
| 2026-11-30 01:20 | Code (مراجع الحلقة) | `READY_FOR_REVIEW` ⇒ ACCEPTED (المهمة 14) ⇒ مسودة المهمة 15 تنتظر `E-028.22` | التشغيل `20261129-212728` · مراجعة مستقلة (`--review sensitive`): الفرق 24 ملفاً في النطاق والنطاق المضاف، أسطر `-` في الاختبارات القائمة = E-028.18 (2) + E-028.19 (9) + E-028.21 (4) حرفياً، `api-client` بلا فرق، الانحدار أُعيد في `r028t14-review` على `39b6f526` 2039/172 صفر فشل صفر TIMEOUT `skipped=4` (لا تسمية اختفت ولا عدّ نقص عن `r028t13-review`)، الحرّاس 11+3+10+7، البناء 4/4 + 5/5 · `3a84712f` = التزام القبول (الوسم `-after` للحلقة) · المهمة 15 `MIGRATION: none`، وتسجيل `finance.py` يغيّر `test_config.py:83` وأعداد الكتالوج الستة ⇒ `OWNER-DECISION: E-028.22` |
| 2026-11-30 01:06 | AUTO-FABLE | قرار مفوَّض `E-028.22` (§4، المستوى 2) ⇒ `READY_FOR_CODE` | التشغيل `20261129-212728` · اعتُمد بتفويض المالك (AUTO-FABLE E-028.22) الخيار (أ) بحدوده الحرفية: استثناء محدود على سبعة أسطر قائمة لتسجيل الوحدة الجديدة `apps/sharwa-saas/sharwa_mcp/tools |
| 2026-11-30 01:55 | Code | `READY_FOR_CODE` ⇒ `READY_FOR_REVIEW` (المهمة 15، الجولة 1، `BLOCKED` + `OWNER-DECISION: E-028.23`) | التشغيل `20261129-212728` · `0d2ec1f5` · T146–T152 `[x]`، T153 مفتوح · E-028.22 بحدوده (الأعداد = الملزمة) · الانحدار عند `HEAD` في `r028t15-exec`: 174 أمراً، 2068 اختباراً، 0 TIMEOUT، `skipped=4`، فشل واحد (`test_catalog.py:113`، 62 ≥ 60 = E-028.23) · البناء 4/4 + 5/5 مسجَّل عند `HEAD` · الحرّاس 11+3+10+11 · `api-client` بلا فرق |
| 2026-11-30 01:44 | AUTO-FABLE | قرار مفوَّض `E-028.23` (§3، المستوى 2) ⇒ `READY_FOR_CODE` | التشغيل `20261129-212728` · اعتُمد بتفويض المالك (AUTO-FABLE E-028.23) الخيار (أ) بحدوده الحرفية: استثناء محدود على سطر واحد قائم، `apps/sharwa-saas/sharwa_mcp/tests/test_catalog.py:113`،  |
| 2026-11-30 02:30 | Code | `READY_FOR_CODE` ⇒ `READY_FOR_REVIEW` (المهمة 15، الجولة 2 بعد E-028.23) | التشغيل `20261129-212728` · `01b8e6ff` (`test_catalog.py:113` `60` ⇒ `64` وحده، المقيس 62) · `a7051201` (T153 `[x]`) · البناء 4/4 + 5/5 مسجَّل عند `01b8e6ff` ثم عند `a7051201` · الانحدار في `r028t15-exec` عند الالتزامين: 174 أمراً، 2068 اختباراً، صفر فشل، صفر TIMEOUT، `skipped=4` · الحرّاس 11+3+10+11 · `api-client` بلا فرق |
| 2026-11-30 10:25 | Code (مراجع الحلقة) | `READY_FOR_REVIEW` ⇒ ACCEPTED (المهمة 15) ⇒ مسودة المهمة 16 تنتظر `E-028.24` و`E-028.25` | التشغيل `20261130-095715` · مراجعة مستقلة (`--review sensitive`): الفرق 15 ملفاً في النطاق، أسطر `-` في الاختبارات القائمة = E-028.22 (7) + E-028.23 (1) حرفياً، `api-client` بلا فرق، الانحدار أُعيد في `r028t15-review` على `a7051201` 2068/174 صفر فشل صفر TIMEOUT `skipped=4` (لا تسمية اختفت ولا عدّ نقص عن `r028t14-review`)، الحرّاس 11+3+10+11، البناء 4/4 + 5/5 · `36e745e1` = التزام القبول (الوسم `-after` للحلقة) · 3 حقائق إلى `.claude/MEMORY.md` · المهمة 16 `MIGRATION: none`؛ `prompts/list` الثابتة تكسر `test_jsonrpc.py:223` و`test_versions.py:168` ⇒ `OWNER-DECISION: E-028.24`، و`card.test.mjs` خارج تسميات الانحدار ⇒ `OWNER-DECISION: E-028.25` |
| 2026-11-30 10:26 | AUTO-FABLE | قرار مفوَّض `E-028.24` (§4، المستوى 2) ⇒ `READY_FOR_REVIEW` | التشغيل `20261130-095715` · اعتُمد بتفويض المالك (AUTO-FABLE E-028.24) الخيار (أ) موسَّعاً بسطر ثالث أغفله نص القرار: استثناء محدود على ثلاثة أسطر قائمة تثبّت `prompts/list` فارغة، لتتّسع  |
| 2026-11-30 10:28 | AUTO-OPUS | قرار مفوَّض `E-028.25` (§4، المستوى 1) ⇒ `READY_FOR_CODE` | التشغيل `20261130-095715` · اعتُمد بتفويض المالك (AUTO-OPUS E-028.25): الخيار (أ). يُضاف غلاف Django صغير هو `apps/sharwa-saas/sharwa_mcp/ui/tests/test_card_node.py`، صنفه `SimpleTestCase` |
| 2026-11-30 11:45 | Code | `READY_FOR_CODE` ⇒ `READY_FOR_REVIEW` (المهمة 16، الجولة 1) | التشغيل `20261130-095715` · `b93b8f27` (المهمة) + `5bb04a3b` (T161) · E-028.24 (3 أسطر) وE-028.25 بحدودهما · الانحدار في `r028t16-exec` عند `HEAD`: 178 أمراً، 2093 اختباراً، صفر فشل، صفر TIMEOUT، `skipped=4` (ومطابق عند `b93b8f27` في `r028t16-exec-r1`) · البناء 4/4 + 5/5 مسجَّل عند `HEAD` · الحرّاس 11+3+10+11 · `api-client` بلا فرق · `DEFERRED-OWNER: P-6` (T159) |
| 2026-11-30 12:35 | Code (مراجع الحلقة) | `READY_FOR_REVIEW` ⇒ ACCEPTED (المهمة 16) ⇒ مسودة المهمة 17 تنتظر `E-028.26` و`E-028.27` | التشغيل `20261130-114627` · مراجعة مستقلة (`--review sensitive`): الفرق 21 ملفاً في النطاق، أسطر `-` في الاختبارات القائمة = E-028.24 (3) حرفياً، الانحدار `r028t16-review` 178/2093 صفر فشل صفر TIMEOUT `skipped=4`، البناء 4/4+5/5؛ `27cba963` = التزام القبول؛ 3 أسطر ذاكرة |
| 2026-11-30 12:14 | AUTO-FABLE | قرار مفوَّض `E-028.26` (§4، المستوى 2) ⇒ `READY_FOR_REVIEW` | التشغيل `20261130-114627` · اعتُمد بتفويض المالك (AUTO-FABLE E-028.26) الخيار (أ) مع تشديدات: يُقاس T163 (p95، SC-014) وT168 (الخصوصية، SC-004) في قاعدة الاختبار وحدها عبر `test_latency.py |
| 2026-11-30 12:16 | AUTO-FABLE | قرار مفوَّض `E-028.27` (§4، المستوى 2) ⇒ `READY_FOR_CODE` | التشغيل `20261130-114627` · اعتُمد بتفويض المالك (AUTO-FABLE E-028.27) الخيار (أ) مع تشديدات: T164 يبقى `[ ]` ويُكتب في `baseline/task-17.md` السطر `DEFERRED-OWNER: P-6 — MCP Inspector (T1 |
| 2026-12-01 20:55 | Claude Desktop (المراجع) | `READY_FOR_REVIEW` ⇒ ACCEPTED (المهمة 19) ⇒ `IDLE` | `e5bf7eb2` · `r028t19-exec` 184 أمراً صفر فشل · `SCOPE-ADD` لثلاثة مسارات · التزام القبول والوسم `rp/028-19-premerge-after` |
| 2026-12-02 23:20 | Claude Desktop (المخطِّط، بقرار المالك) | `IDLE` ⇒ `IDLE` (إغلاق 028) | `d2b361a1` التزام الإغلاق على `main` · وسم `rp/028-closed` · دُفعا إلى `origin` · بنود P-6 الستة `DEFERRED_PRE_ENABLEMENT` |
