"""الإعدادات المسبقة: أين يقع كل مزوّد وما الذي يختلف فيه عن غيره. لا أسماء نماذج هنا — تُجلب من المزوّد نفسه.

effort   كيف يُرسل مستوى التفكير: "reasoning_effort" | "openrouter" | "" (لا يُرسل)
none_ok  يقبل ‎reasoning_effort: "none"‎ (OpenAI ترفض الأدوات مع أي مستوى آخر في Chat Completions من GPT-5.4)
echo     إعادة تفكير الردود السابقة في الطلب: "reasoning_content" (إلزامي عند DeepSeek مع الأدوات، وموصى به عند GLM)
         | "reasoning_details" (OpenRouter)
key_url  طلب مجاني يثبت المفتاح حين تكون ‎/models‎ عامة
api      الواجهة حين يكون حقل الحساب ‎api = auto‎: "responses" لـ OpenAI نفسها؛ غيابه = Chat Completions (كل ما عداها)
"""
PRESETS = {
    "openai": {"label": "OpenAI", "provider": "openai", "base_url": "https://api.openai.com/v1", "effort": "reasoning_effort", "none_ok": True,
               "api": "responses"},
    "deepseek": {"label": "DeepSeek", "provider": "openai", "base_url": "https://api.deepseek.com", "effort": "reasoning_effort",
                 "echo": "reasoning_content"},
    "zai": {"label": "GLM / Z.ai", "provider": "openai", "base_url": "https://api.z.ai/api/paas/v4", "echo": "reasoning_content",
            "extra": {"thinking": {"type": "enabled"}}},
    "zai-coding": {"label": "GLM Coding Plan", "provider": "openai", "base_url": "https://api.z.ai/api/coding/paas/v4",
                   "echo": "reasoning_content", "extra": {"thinking": {"type": "enabled"}},
                   "hint": "لمشتركي GLM Coding Plan؛ المفتاح نفسه على الرابط العام يُحسب من الرصيد."},
    "openrouter": {"label": "OpenRouter", "provider": "openai", "base_url": "https://openrouter.ai/api/v1", "effort": "openrouter",
                   "echo": "reasoning_details", "key_url": "/key"},
    "groq": {"label": "Groq", "provider": "openai", "base_url": "https://api.groq.com/openai/v1", "effort": "reasoning_effort"},
    "ollama": {"label": "Ollama (محلي)", "provider": "openai", "base_url": "http://localhost:11434/v1", "effort": "reasoning_effort",
               "key_optional": True, "editable_url": True,
               "hint": "إن كان Ollama على ويندوز و WSL بشبكة NAT فاستعمل عنوان مضيف ويندوز بدل localhost."},
    "custom": {"label": "رابط مخصص (متوافق مع OpenAI)", "provider": "openai", "base_url": "", "effort": "reasoning_effort",
               "key_optional": True, "editable_url": True, "hint": "مثال: https://host/v1 — بلا ‎/chat/completions‎."},
    "gemini": {"label": "Google Gemini", "provider": "gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta"},
    "anthropic": {"label": "Anthropic API", "provider": "api", "base_url": "https://api.anthropic.com"},
}


def public_presets() -> list:
    return [{"id": k, "label": p["label"], "provider": p["provider"], "base_url": p["base_url"], "hint": p.get("hint", ""),
             "key_optional": bool(p.get("key_optional")), "editable_url": bool(p.get("editable_url")), "api": p.get("api", "chat")} for k, p in PRESETS.items()]
