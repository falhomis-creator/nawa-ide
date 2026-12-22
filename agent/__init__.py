"""محرك الوكيل (Unified Agent Engine) — المواصفتان specs/002-unified-agent-engine و specs/003-context-mcp-compaction.

    approvals.py        بوابة موافقة المالك (انتظار القرار وحسمه)
    executor.py         تنفيذ أدوات المشروع لمزوّدي HTTP عبر ProjectTools، وتنسيق أدوات الكتابة والأوامر
    loop.py             حلقة الأدوات الموحّدة: نواة الجولات (‎run_rounds‎) وسائق المحوّلات (OpenAI-compat و Gemini)
    anthropic_loop.py   سائق Anthropic Messages API: بصمة البادئة، إعادة المحاولة عند خطأ توقيع التفكير، البديل الخادمي
    cli_gate.py         حارس Claude CLI (طلبات الإذن عبر stdio)
    modes.py            أوضاع الوكيل ask / plan / agent / debug: الأدوات والصلاحية الفعلية والتعليمة وأعلام CLI
    checkpoints.py      نقاط الاسترجاع: لقطة قبل أول تعديل، فرق، استرجاع قابل للتراجع
    turn_context.py     خطّاف سياق الدور: نص يُلحق بدور واحد لكل المزوّدين، ووسوم تُحفظ مع الرسالة
    speckit.py          Spec-Kit قراءة فقط: اكتشاف ‎specs/‎ ومحلّل ‎tasks.md‎ (عربي وإنجليزي) وقراءة الوثائق
    speckit_run.py      جسر تنفيذ Spec-Kit: تركيب السياق، تشغيل مهمة، سطر النتيجة، تعليم البنود، التحقق
    mentions.py         الإشارات ‎@file‎ / ‎@folder‎ / ‎@git‎ / ‎@archive‎ / ‎@spec‎ / ‎@map‎: تحليل وحل بميزانية ثم إلحاق بسياق الدور
    mcp_tools.py        جسر أدوات MCP (‎mcp_client/‎): التسمية ‎mcp__server__tool‎، النطاق حسب الصلاحية، الموافقة، وإعداد Claude CLI
    compaction.py       عدّاد السياق والضغط غير المتلف: جدول ‎conversation_compactions‎، تلخيص يدوي وتلقائي، تراجع
    repomap.py          خريطة المستودع الخفيفة: فهرس ملفات ورموز (ast وتعابير نمطية) بكاش ‎mtime‎ وإخراج بميزانية
    routes.py           مسارات ‎/api/agent/*‎ و ‎/api/speckit/*‎

اتجاه الاعتماد: agent ← project_tools و providers. لا تستورد هذه الحزمة chat_module ولا server؛ ما تحتاجه منهما يصلها وسيطاً
(كائن الدور Job بواجهته، دوال، إعدادات). و providers/ لا تستورد agent/.
"""
