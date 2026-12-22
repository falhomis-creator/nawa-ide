"""مزوّدو النماذج في Nawa IDE — طبقة واحدة فوق كل الحسابات والنماذج.

  base          الأنواع المشتركة: Account و TurnRequest و RoundResult و ProviderError وواجهة Adapter
  transport     HTTP/SSE بمكتبة بايثون القياسية وحدها، قابل للإلغاء من خيط آخر
  store         ‎data/provider-accounts.json‎ (بلا مفاتيح) و ‎data/secrets.json‎ (المفاتيح وحدها، 0600)
  registry      قائمة موحّدة: حسابات Claude CLI + مفتاح Anthropic القديم + حسابات المزوّدين
  openai_compat محوّل واحد لكل واجهة متوافقة مع OpenAI Chat Completions
  openai_responses محوّل OpenAI Responses API (تفكير مع أدوات، بلا حالة عند المزوّد)؛ يُختار بحقل الحساب ‎api‎
  gemini_api    محوّل Gemini المباشر (streamGenerateContent)
  anthropic_api قائمة نماذج Anthropic وفحص مفتاحها (البث نفسه في chat_module._run_api)
  agent         حلقة الأدوات العامة للمحوّلات (الأدوات والموافقات تُنفَّذ في chat_module)
  router        بدائل الحساب عند بلوغ الحد
  routes        ‎/api/providers*‎

صيغة الرسائل الداخلية هي كتل Anthropic (text / thinking / tool_use / tool_result / image) كما تُحفظ في archive.db؛ كل محوّل
يترجم منها وإليها. إضافة مزوّد HTTP جديد = صنف Adapter + سطر في registry.ADAPTERS + إعداد مسبق في presets.
وكيل CLI آخر (Codex أو Gemini CLI) = قيمة provider جديدة تُربط في chat_module._launch كما يُربط ‎cli‎.
"""
