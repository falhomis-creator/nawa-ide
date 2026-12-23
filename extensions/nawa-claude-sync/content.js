// Nawa Claude Sync — يُحقن في التبويب النشط مرة واحدة عند ضغطة «Sync to Nawa» (من ‎popup.js‎)، لا تلقائياً.
// يقرأ DOM الصفحة الظاهرة فقط: لا كوكيز، لا تخزين الصفحة، لا طلب شبكة. قيمة التعبير الأخير هي الحمولة التي تعود للنافذة.
// المحدِّدات متسامحة عمداً (DOM الموقع يتغيّر): إن لم يوجد شيء مفهوم تعود ‎{ error }‎ والتصدير الرسمي يبقى المسار الكامل.
(() => {
  'use strict';
  const UUID = '[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}';
  const HUMAN = ['[data-testid="user-message"]', '[data-message-author-role="user"]', '.font-user-message'];
  const ASSISTANT = ['.font-claude-response', '.font-claude-message', '[data-testid="assistant-message"]', '[data-message-author-role="assistant"]'];
  const MEMORY = ['[data-testid*="memory" i]', '[aria-label*="memory" i]', '[role="dialog"]'];
  const MAX_TEXT = 900000, MAX_MESSAGES = 5000;

  const clean = s => String(s || '').replace(/\u00a0/g, ' ').replace(/[ \t]+\n/g, '\n').replace(/\n{3,}/g, '\n\n').trim();

  // نص العنصر بتنسيق قريب من Markdown: كتل الكود بسياج، والقوائم والعناوين بعلاماتها، والباقي نصاً ظاهراً
  function text(node) {
    const out = [];
    const walk = n => {
      if (n.nodeType === Node.TEXT_NODE) { out.push(n.nodeValue); return; }
      if (n.nodeType !== Node.ELEMENT_NODE) return;
      const tag = n.tagName.toLowerCase();
      if (['script', 'style', 'button', 'svg', 'noscript', 'textarea', 'input'].includes(tag) || n.getAttribute('aria-hidden') === 'true') return;
      if (tag === 'pre') {
        const code = n.querySelector('code');
        const lang = ((code && code.className.match(/language-([\w+-]+)/)) || [])[1] || '';
        out.push('\n\n```' + lang + '\n' + (code || n).textContent.replace(/\n$/, '') + '\n```\n\n');
        return;
      }
      if (tag === 'br') { out.push('\n'); return; }
      if (tag === 'code') { out.push('`' + n.textContent + '`'); return; }
      const h = /^h([1-6])$/.exec(tag);
      if (h) out.push('\n\n' + '#'.repeat(Number(h[1])) + ' ');
      if (tag === 'li') out.push('\n- ');
      n.childNodes.forEach(walk);
      if (h || ['p', 'div', 'ul', 'ol', 'table', 'tr', 'blockquote'].includes(tag)) out.push('\n\n');
    };
    walk(node);
    return clean(out.join('')).slice(0, MAX_TEXT);
  }

  const all = sels => Array.from(document.querySelectorAll(sels.join(',')));
  // العنصر الأبعد فقط: محدِّدان يطابقان عنصراً وابنه لا يكرران الرسالة
  const outer = els => els.filter(el => !els.some(o => o !== el && o.contains(el)));

  function conversation(uuid) {
    const humans = new Set(outer(all(HUMAN)));
    const turns = outer(all(HUMAN.concat(ASSISTANT)));
    const messages = [];
    for (const el of turns.slice(0, MAX_MESSAGES)) {
      const t = text(el);
      if (t) messages.push({ sender: humans.has(el) ? 'human' : 'assistant', text: t });
    }
    if (!messages.length) return { error: 'no-messages' };
    const link = document.querySelector('a[href^="/project/"]');
    const pm = link && new RegExp('^/project/(' + UUID + ')').exec(link.getAttribute('href') || '');
    const out = { kind: 'conversation', uuid: uuid.toLowerCase(), title: clean(document.title.replace(/\s*[-–|]\s*Claude\s*$/i, '')).slice(0, 300), messages };
    if (pm) out.project = { uuid: pm[1].toLowerCase(), name: clean(link.textContent).slice(0, 300) };
    return out;
  }

  function memory() {
    for (const sel of MEMORY) {
      for (const el of document.querySelectorAll(sel)) {
        const t = text(el);
        if (t.length >= 40 && /memory|ذاكرة/i.test((el.getAttribute('aria-label') || '') + ' ' + (el.getAttribute('data-testid') || '') + ' ' + t.slice(0, 400))) {
          const pm = new RegExp('/project/(' + UUID + ')').exec(location.pathname);
          return pm ? { kind: 'memory', scope: 'project', project_uuid: pm[1].toLowerCase(), content: t } : { kind: 'memory', scope: 'account', content: t };
        }
      }
    }
    return null;
  }

  if (location.hostname !== 'claude.ai') return { error: 'not-claude' };
  const chat = new RegExp('^/chat/(' + UUID + ')').exec(location.pathname);
  if (chat) return conversation(chat[1]);
  return memory() || { error: 'nothing-found' };
})();
