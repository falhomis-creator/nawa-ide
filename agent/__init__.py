"""محرك الوكيل (Unified Agent Engine) — المواصفة specs/002-unified-agent-engine.

    approvals.py        بوابة موافقة المالك (انتظار القرار وحسمه)
    executor.py         تنفيذ أدوات المشروع لمزوّدي HTTP عبر ProjectTools، وتنسيق أدوات الكتابة والأوامر
    loop.py             حلقة الأدوات للمحوّلات (OpenAI-compat و Gemini)
    anthropic_loop.py   حلقة الأدوات لـ Anthropic Messages API
    cli_gate.py         حارس Claude CLI (طلبات الإذن عبر stdio)
    modes.py            أوضاع الوكيل ask / plan / agent / debug: الأدوات والصلاحية الفعلية والتعليمة وأعلام CLI
    checkpoints.py      نقاط الاسترجاع: لقطة قبل أول تعديل، فرق، استرجاع قابل للتراجع
    routes.py           مسارات ‎/api/agent/*‎

اتجاه الاعتماد: agent ← project_tools و providers. لا تستورد هذه الحزمة chat_module ولا server؛ ما تحتاجه منهما يصلها وسيطاً
(كائن الدور Job بواجهته، دوال، إعدادات). و providers/ لا تستورد agent/.
"""
