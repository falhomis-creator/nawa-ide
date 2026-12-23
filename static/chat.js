// المحادثة — واجهة الأعمدة الثلاثة بهوية Claude Desktop Warm Minimalist (يخدمها chat_module.py على /chat-ui.js).
// الألوان كلها من متغيرات السمة في index.html (‎--bg --card --surface --border --text --accent …‎)؛ لا لون صريح هنا.
// منتقي الوضع ونقاط الاسترجاع في agent.js (window.HubAgent)، ولوحة Progress في speckit.js (window.HubSpecKit)،
// وإكمال ‎@‎ وشرائح الإشارات في context.js (window.HubContext).
// وخوادم MCP في connectors.js (window.HubConnectors)، والمرآة والذاكرة بمصادرها في sync.js (window.HubSync).
// تعتمد على أدوات الصفحة: api و esc و toast و mdRender، وعلى window.HubBlocks من archive.js (عرض الكتل المطويّة).
(function () {
  'use strict';
  const C = { open: false, cfg: null, list: [], q: '', project: '', scope: 'hub', conv: null, draftProject: '', atts: [], streaming: false,
              lastI: 0, live: null, timer: null, tick: null, shownFrom: 0, proposals: [], seq: 0, wide: new Set() };
  const e = v => esc(v == null ? '' : v);
  const H = () => window.HubBlocks || { renderBlocks: () => '', md: t => '<pre>' + e(t) + '</pre>', copy: async t => navigator.clipboard.writeText(t), fmt: t => t || '—', size: n => n + ' B' };
  const md = t => H().md(t || '');
  const ORANGE = 'var(--accent)';
  const PAGE = 40;

  async function raw(method, url, body) {
    const r = await fetch(url, { method, headers: { 'X-Claude-Hub': '1', 'Content-Type': 'application/octet-stream' }, body });
    let d = null; try { d = await r.json(); } catch (err) { /* */ }
    if (!r.ok) throw new Error(d && d.detail ? d.detail : 'HTTP ' + r.status);
    return d;
  }

  // ── الهيكل: الشريط الجانبي · بطاقة Progress · المحادثة — بخصائص منطقية فيعمل RTL و LTR ───────────
  const LS = { get: (k, d) => { try { const v = localStorage.getItem(k); return v == null ? d : v; } catch (err) { return d; } },
               set: (k, v) => { try { localStorage.setItem(k, v); } catch (err) { /* وضع خاص */ } } };
  const root = document.createElement('div');
  root.id = 'chatView';
  root.className = 'hidden fixed inset-0 z-40 flex';
  root.dir = LS.get('nawa.dir', 'rtl') === 'ltr' ? 'ltr' : 'rtl';
  root.innerHTML =
    '<aside id="chSide" class="chCol">' +
      '<div class="flex items-center gap-2 px-3 pt-3 pb-2"><div class="brand">N</div><div class="font-bold flex-1" dir="ltr">Nawa</div>' +
        '<button id="chNew" class="ibtn" title="محادثة جديدة" aria-label="محادثة جديدة">✎</button></div>' +
      '<div class="px-3 pb-2"><div class="seg" role="tablist" aria-label="اللوحات">' +
        '<button class="on" role="tab" aria-selected="true">محادثة</button>' +
        '<button id="chNavArchive" role="tab" title="أرشيف كلود">الأرشيف</button>' +
        '<button id="chClose" role="tab" title="لوحة المشاريع والحلقات">المشاريع</button>' +
        '<button id="chNavIde" class="fit mono" dir="ltr" role="tab" title="مساحة الكود: الملفات والمحرر و Git والطرفية">&lt;/&gt;</button></div></div>' +
      '<div class="px-3 pb-2 flex items-center gap-1">' +
        '<input id="chSearch" class="chSearch" dir="auto" placeholder="ابحث في المحادثات…" autocomplete="off" aria-label="بحث في المحادثات">' +
        '<button data-sc="hub" class="chSc" title="محادثات اللوحة فقط">اللوحة</button>' +
        '<button data-sc="" class="chSc" title="مع محادثات الأرشيف المستوردة">الكل</button></div>' +
      '<div id="chList" class="flex-1 overflow-y-auto px-2 pb-2"></div>' +
      '<div class="chSideFoot">' +
        '<div id="chAccCard" class="chAcc" title="الحساب الذي يجيب — انقر للتبديل أو لإدارة الحسابات">' +
          '<span id="chAccDot" class="chDot"></span>' +
          '<div class="min-w-0 flex-1"><div id="chAccName" class="chAccName truncate" dir="auto"></div><div id="chAccSub" class="chAccSub truncate" dir="auto"></div></div>' +
          '<span class="chChev dn"></span>' +
          '<select id="chAccount" aria-label="الحساب الذي يجيب"></select></div>' +
        '<div class="flex items-center gap-1 pt-1">' +
          '<button id="chUsage" class="chQuiet flex-1 truncate hidden" title="تفاصيل الاستهلاك والرصيد"></button>' +
          '<button id="chMemBtn" class="chQuiet" title="الذاكرة العامة وذاكرة المشاريع">الذاكرة <span id="chMemBadge" class="hidden chBadge"></span></button>' +
          '<button id="chSettingsBtn" class="ibtn" title="الإعدادات" aria-label="الإعدادات">⚙</button></div>' +
      '</div>' +
    '</aside>' +
    '<aside id="chSide2" class="chCol"><div class="nwCard">' +
      '<section id="skPanel"><div class="nwH">Progress</div><div class="nwNote">لوحة Spec-Kit غير محمّلة.</div></section>' +
      '<div class="nwSep"></div>' +
      '<section id="agSession"><div class="nwH">Used in this session</div>' +
        '<div class="nwRow"><span class="nwK">Connectors / Tools</span><span id="agTools" class="nwV" dir="auto">—</span></div>' +
        '<div id="cnBox"></div>' +
        '<div class="nwRow"><span class="nwK">Memory</span><button id="chCtx" class="nwV nwLink" dir="auto" title="ما يُحقن في بداية المحادثة"></button></div>' +
        '<div class="nwRow"><button id="chExtract" class="chQuiet ms-auto" title="يقترح تحديثاً للذاكرة العامة وذاكرة المشروع من هذه المحادثة">تحديث الذاكرة من المحادثة</button></div>' +
        '<div id="syBox"></div>' +
        '<div class="nwRow"><span class="nwK">Checkpoints</span><span id="agCpBadge" class="chBadge ms-auto">0</span></div>' +
        '<div id="agCps"></div>' +
      '</section></div></aside>' +
    '<main id="chMain" class="flex-1 min-w-0 flex flex-col relative">' +
      '<div class="chTop">' +
        '<button id="chSideBtn" class="ibtn" title="إظهار / طيّ الشريط الجانبي" aria-label="الشريط الجانبي">☰</button>' +
        '<select id="chProject" class="chBare" title="المشروع" aria-label="المشروع"></select><span class="chSlash">/</span>' +
        '<div id="chTitle" class="chTitle truncate" dir="auto" title="انقر لإعادة التسمية">محادثة جديدة</div>' +
        '<div class="ms-auto flex items-center gap-1">' +
          '<span id="chStatus" class="chStatus"></span>' +
          '<button id="chDelete" class="ibtn hidden" title="حذف المحادثة" aria-label="حذف المحادثة">🗑</button>' +
          '<button id="chDirBtn" class="ibtn" title="اتجاه الواجهة: RTL / LTR" aria-label="اتجاه الواجهة">⇄</button>' +
          '<button id="chThemeBtn" class="ibtn" title="تبديل السمة: فاتح / داكن" aria-label="تبديل السمة">◐</button>' +
          '<button id="chSide2Btn" class="ibtn" title="إظهار / طيّ بطاقة Progress" aria-label="بطاقة Progress">▤</button>' +
        '</div></div>' +
      '<div id="chBanner" class="hidden"></div>' +
      '<div id="chScroll" class="flex-1 overflow-y-auto"><div id="chMsgs" class="chWrap py-6 space-y-5"></div></div>' +
      '<div class="chWrap w-full pb-3">' +
        // مربّع الإدخال العائم: + · الحقل · إرسال/إيقاف
        '<div id="chBox" class="chBox">' +
          '<div id="chAtts" class="flex flex-wrap gap-2 px-3 pt-2 empty:hidden"></div>' +
          '<div class="flex items-end gap-1 p-2">' +
            '<button id="chAttach" class="ibtn chPlus" title="إرفاق ملفات نصية/كود/PDF أو صور" aria-label="إرفاق">+</button>' +
            '<input id="chFile" type="file" multiple class="hidden">' +
            '<textarea id="chInput" rows="1" dir="auto" class="chInput" aria-label="الرسالة" ' +
              'placeholder="اكتب رسالتك…  Enter للإرسال · Shift+Enter سطر جديد · Ctrl+V للصق صورة أو ملف"></textarea>' +
            '<button id="chSend" class="chSend" title="إرسال" aria-label="إرسال">↑</button></div></div>' +
        // السطر الهادئ خارج البطاقة: الموديل · الجهد · وضع الوكيل + Auto — ثم مساحة العمل (المجلد والبيئة)
        '<div id="chBar" class="chBar">' +
          '<select id="chModel" class="chPick" title="الموديل" aria-label="الموديل"></select>' +
          '<input id="chModelCustom" class="chPick hidden mono" dir="ltr" style="width:200px" list="chModelList" placeholder="اسم الموديل" title="الموديل" autocomplete="off" spellcheck="false">' +
          '<datalist id="chModelList"></datalist>' +
          '<select id="chEffort" class="chPick" title="مستوى التفكير (Effort)" aria-label="مستوى التفكير"></select>' +
          '<div id="agModeBar" class="flex items-center gap-2"></div>' +
          '<div id="chWsSide" class="ms-auto flex items-center gap-1 min-w-0">' +
            '<select id="chFolder" class="chPick mono" dir="ltr" style="max-width:220px" title="مجلد المشروع (الجذر الذي لا تخرج عنه الأدوات)" aria-label="مجلد المشروع"></select>' +
            '<select id="chEnv" class="chPick" title="البيئة: أين تُشغَّل أوامر run_command" aria-label="البيئة"></select>' +
            '<span id="chFolderWarn" class="hidden" style="color:var(--err)"></span></div>' +
        '</div></div>' +
      '<div id="chDrop" class="hidden absolute inset-0 z-20 flex items-center justify-center text-lg font-semibold" style="background:var(--overlay);border:3px dashed var(--accent)">أفلت الملفات أو الصور هنا</div>' +
    '</main>' +
    '<div id="chModal" class="hidden fixed inset-0 z-50 flex items-center justify-center p-4" style="background:var(--overlay)"></div>';
  document.body.appendChild(root);
  const el = id => root.querySelector('#' + id);
  const style = document.createElement('style');
  style.textContent = [
    '#chatView{background:var(--bg);color:var(--text)}',
    '#chatView .chCol{flex:none;display:flex;flex-direction:column;min-height:0}',
    '#chSide{width:260px;border-inline-end:1px solid var(--border)}',
    '#chSide2{width:312px;padding-block:12px;padding-inline-start:12px}',
    '#chatView.noSide #chSide,#chatView.noSide2 #chSide2{display:none}',
    '#chatView select option{background:var(--card);color:var(--text)}',
    // بطاقة Progress و «Used in this session»
    '#chatView .nwCard{flex:1;min-height:0;overflow-y:auto;background:var(--card);border:1px solid var(--border);border-radius:var(--r-card);padding:14px}',
    '#chatView .nwH{font-size:12px;font-weight:700;color:var(--text-2);margin-bottom:8px}',
    '#chatView .nwSep{height:1px;background:var(--border);margin:14px 0}',
    '#chatView .nwRow{display:flex;align-items:center;gap:8px;min-height:26px;font-size:12.5px}',
    '#chatView .nwK{color:var(--text-2);flex:none}',
    '#chatView .nwV{margin-inline-start:auto;min-width:0;text-align:end;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}',
    '#chatView .nwLink:hover{color:var(--accent-2)}',
    '#chatView .nwNote{font-size:12px;color:var(--text-3);line-height:1.7}',
    '#chatView .chBadge{display:inline-flex;align-items:center;justify-content:center;min-width:18px;height:18px;padding:0 6px;border-radius:99px;background:var(--surface);color:var(--text-2);font-size:11px;font-weight:600}',
    '#chatView .chQuiet{font-size:12px;color:var(--text-2);padding:4px 8px;border-radius:8px}',
    '#chatView .chQuiet:hover{background:var(--surface);color:var(--text)}',
    '#chatView .chQuiet:disabled{opacity:.5}',
    // سهم صغير يتبع الاتجاه: للأمام مغلقاً وللأسفل مفتوحاً
    '#chatView .chChev{display:inline-block;width:6px;height:6px;flex:none;border-inline-end:1.5px solid currentColor;border-block-end:1.5px solid currentColor;transform:rotate(45deg);opacity:.7}',
    '#chatView[dir=ltr] .chChev{transform:rotate(-45deg)}',
    '#chatView .chChev.dn,#chatView details[open]>summary>.chChev{transform:rotate(-45deg)}',
    '#chatView[dir=ltr] .chChev.dn,#chatView[dir=ltr] details[open]>summary>.chChev{transform:rotate(45deg)}',
    '@keyframes chPulse{50%{opacity:.35}}',
    // الشريط الجانبي
    '#chatView .chSearch{flex:1;min-width:0;background:var(--card);border:1px solid var(--border);border-radius:9px;padding:5px 9px;font-size:13px;outline:none;color:var(--text)}',
    '#chatView .chSearch:focus{border-color:var(--accent)}',
    '#chatView .chSearch::placeholder{color:var(--text-3)}',
    '#chatView .chSc{font-size:11px;padding:4px 7px;border-radius:7px;color:var(--text-3)}',
    '#chatView .chSc.on{background:var(--surface);color:var(--text)}',
    '#chatView .chGrpRow{display:flex;align-items:center;margin-top:8px}',
    '#chatView .chGrp{display:flex;align-items:center;gap:7px;flex:1;min-width:0;padding:5px 8px;font-size:11.5px;font-weight:600;color:var(--text-3);text-align:start;border-radius:8px}',
    '#chatView .chGrp:hover{color:var(--text)}',
    '#chatView .chGrpN{font-weight:400;opacity:.8}',
    '#chatView .chGrpAdd{width:24px;height:24px;opacity:0}',
    '#chatView .chGrpRow:hover .chGrpAdd,#chatView .chGrpAdd:focus-visible{opacity:1}',
    '#chatView .chItem{display:flex;align-items:center;gap:7px;width:100%;padding:6px 10px;border-radius:9px;font-size:13.5px;text-align:start}',
    '#chatView .chItem:hover{background:var(--surface)}',
    '#chatView .chItem.on{background:var(--surface);font-weight:600}',
    '#chatView .chItem .nm{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}',
    '#chatView .chItem .tg{font-size:10.5px;color:var(--text-3);flex:none}',
    '#chatView .chSnip{font-size:11px;color:var(--text-3);padding-inline:24px 10px;padding-bottom:4px}',
    '#chatView .chMoreG{font-size:11.5px;color:var(--text-3);padding:3px 24px;text-align:start;width:100%}',
    '#chatView .chMoreG:hover{color:var(--text)}',
    '#chatView .chDot{width:7px;height:7px;border-radius:99px;flex:none}',
    '#chatView .chDot.busy{background:var(--busy);animation:chPulse 1.2s ease-in-out infinite}',
    '#chatView .chDot.ok{background:var(--ok)}#chatView .chDot.off{background:var(--text-3)}',
    '#chatView .chSideFoot{border-top:1px solid var(--border);padding:8px}',
    '#chatView .chAcc{position:relative;display:flex;align-items:center;gap:9px;padding:8px 10px;border-radius:12px;border:1px solid var(--border);background:var(--card)}',
    '#chatView .chAcc:hover{border-color:var(--border-2)}',
    '#chatView .chAcc select{position:absolute;inset:0;width:100%;height:100%;opacity:0;cursor:pointer}',
    '#chatView .chAccName{font-size:13px;font-weight:600}#chatView .chAccSub{font-size:11px;color:var(--text-3)}',
    // الشريط العلوي
    '#chatView .chTop{display:flex;align-items:center;gap:6px;min-height:48px;padding:6px 12px}',
    '#chatView .chBare{background:transparent;border:0;outline:0;color:var(--text-2);font-size:13.5px;max-width:200px;cursor:pointer;padding:2px 0;appearance:none;-webkit-appearance:none;text-overflow:ellipsis}',
    '#chatView .chBare:hover{color:var(--text)}',
    '#chatView .chSlash{color:var(--text-3)}',
    '#chatView .chTitle{font-weight:600;font-size:14px;cursor:pointer;max-width:46vw}',
    '#chatView .chStatus{font-size:12px;color:var(--text-3);font-variant-numeric:tabular-nums}',
    // الرسائل: رد الوكيل بلا فقاعة، ورسالة المستخدم فقاعة ناعمة تُطوى إن طالت
    '#chatView .chWrap{max-width:780px;margin-inline:auto;padding-inline:20px}',
    '#chatView .chMsg.chUser{margin-inline-start:auto;width:fit-content;max-width:86%;background:var(--surface);border-radius:16px;padding:10px 14px}',
    '#chatView .chMeta{display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:11px;color:var(--text-3);margin-top:6px;min-height:16px}',
    '#chatView .chCopyMsg{opacity:0}#chatView .chMsg:hover .chCopyMsg,#chatView .chCopyMsg:focus-visible{opacity:1}',
    '#chatView .chCopyMsg:hover{color:var(--text)}',
    '#chatView .chClamp{max-height:11.5em;overflow:hidden;-webkit-mask-image:linear-gradient(black 55%,transparent);mask-image:linear-gradient(black 55%,transparent)}',
    '#chatView .chMore{font-size:12px;color:var(--text-2);margin-top:4px;text-decoration:underline;text-underline-offset:3px}',
    '#chatView .md pre{position:relative}',
    '#chatView .cpy{position:absolute;top:6px;inset-inline-end:6px;font-size:11px;padding:2px 8px;border-radius:6px;background:var(--card);color:var(--text-2);border:1px solid var(--border);opacity:.85}',
    '#chatView .cpy:hover{opacity:1;color:var(--text)}',
    '#chatView .dIns{background:var(--ok-bg);color:var(--ok)}#chatView .dDel{background:var(--err-bg);color:var(--err);text-decoration:line-through}',
    '#chatView .caret::after{content:"▍";animation:chBlink 1s steps(2) infinite;color:var(--accent)}@keyframes chBlink{50%{opacity:0}}',
    '#chatView .chFold{border:1px solid var(--border);border-radius:10px;background:var(--sunken);margin:8px 0;font-size:13px}',
    '#chatView .chFold.bad{border-color:var(--err-line)}',
    // استدعاءات الأدوات: سطر واحد مدمج يتوسّع
    '#chatView .chTl{margin:6px 0;font-size:12.5px}',
    '#chatView .chTl>summary{list-style:none;display:flex;align-items:center;gap:8px;cursor:pointer;color:var(--text-2);padding:3px 0;width:fit-content;max-width:100%}',
    '#chatView .chTl>summary::-webkit-details-marker{display:none}',
    '#chatView .chTl>summary:hover{color:var(--text)}',
    '#chatView .chTlName{font-weight:600;flex:none}',
    '#chatView .chTlSub{color:var(--text-3);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0}',
    '#chatView .chTlTime{color:var(--text-3);font-variant-numeric:tabular-nums;flex:none}',
    '#chatView .chDotS{width:7px;height:7px;border-radius:99px;flex:none;background:var(--text-3)}',
    '#chatView .chDotS.run{background:var(--busy);animation:chPulse 1.2s ease-in-out infinite}',
    '#chatView .chDotS.wait{background:var(--accent)}#chatView .chDotS.ok{background:var(--ok)}#chatView .chDotS.bad{background:var(--err)}',
    '#chatView .chTlList{margin-inline-start:3px;padding-inline-start:14px;border-inline-start:1px solid var(--border)}',
    '#chatView .chTlRow{display:flex;gap:6px;align-items:baseline;padding:2px 0;color:var(--text-2)}',
    '#chatView .chTlRow .tg{color:var(--text)}#chatView .chTlRow .inf{color:var(--text-3);margin-inline-start:auto}',
    '#chatView .chTlRow details summary{cursor:pointer}',
    '#chatView .chDiff{background:var(--sunken)}#chatView .chDiff div{white-space:pre;padding:0 6px}',
    '#chatView .chDiff .a{background:var(--ok-bg);color:var(--ok)}#chatView .chDiff .d{background:var(--err-bg);color:var(--err)}',
    '#chatView .chDiff .h{color:var(--info)}#chatView .chDiff .f{color:var(--text-3)}',
    '#chatView .chAppr{border:1px solid var(--warn-line);background:var(--warn-bg);border-radius:12px}',
    // مربّع الإدخال العائم والسطر الهادئ تحته
    '#chatView .chBox{background:var(--card);border:1px solid var(--border);border-radius:var(--r-composer);box-shadow:var(--shadow)}',
    '#chatView .chBox:focus-within{border-color:var(--border-2)}',
    '#chatView .chInput{flex:1;min-width:0;background:transparent;resize:none;outline:none;border:0;padding:5px 6px;font-size:14.5px;line-height:1.6;max-height:40vh;color:var(--text)}',
    '#chatView .chInput::placeholder{color:var(--text-3)}',
    '#chatView .chPlus{font-size:20px;font-weight:400}',
    '#chatView .chSend{width:32px;height:32px;border-radius:10px;background:var(--accent);color:var(--accent-ink);font-weight:700;flex:none;display:flex;align-items:center;justify-content:center;transition:background .12s}',
    '#chatView .chSend:hover{background:var(--accent-2)}',
    '#chatView .chSend.stop{background:var(--text);color:var(--bg)}',
    '#chatView .chBar{display:flex;align-items:center;gap:6px;flex-wrap:wrap;padding:8px 6px 0;font-size:12px;color:var(--text-2)}',
    '#chatView .chPick{background:transparent;border:0;outline:0;color:var(--text-2);font-size:12px;padding:4px 6px;border-radius:8px;cursor:pointer;max-width:190px}',
    '#chatView .chPick:hover{background:var(--surface);color:var(--text)}',
    '#chatView input.chPick{border:1px solid var(--border);cursor:text;max-width:none}',
    '#chatView #chModal>div{border-radius:var(--r-card)}',
  ].join('');
  document.head.appendChild(style);

  // ── أدوات العرض ─────────────────────────────────────────────────────────────
  function addCopyButtons(scope) {
    scope.querySelectorAll('.md pre').forEach(pre => {
      if (pre.querySelector(':scope > .cpy')) return;
      const b = document.createElement('button');
      b.className = 'cpy'; b.textContent = 'نسخ'; b.type = 'button';
      b.onclick = ev => { ev.stopPropagation(); const code = pre.querySelector('code'); H().copy((code || pre).textContent.replace(/نسخ$/, ''), 'الكود'); };
      pre.appendChild(b);
    });
  }
  const nearBottom = () => { const s = el('chScroll'); return s.scrollHeight - s.scrollTop - s.clientHeight < 160; };
  const toBottom = () => { const s = el('chScroll'); s.scrollTop = s.scrollHeight; };
  const PROVIDER_LABEL = { cli: 'Claude CLI', api: 'Anthropic API', openai: 'OpenAI-compatible', gemini: 'Gemini' };
  const isClaude = pv => !pv || pv === 'cli' || pv === 'api';
  const modelName = id => String(id || '').split('/').pop() || 'النموذج';
  function metaLine(m) {
    const x = m.meta || {};
    if (m.sender !== 'assistant' || !x.provider) return '';
    const u = x.usage || {}, tok = (u.input_tokens || 0) + (u.cache_read_input_tokens || 0) + (u.cache_creation_input_tokens || 0);
    const st = { stopped: '<span style="color:var(--warn)">⏹ أُوقف</span>', error: '<span style="color:var(--err)">⚠️ خطأ</span>',
                 interrupted: '<span style="color:var(--warn)">انقطع</span>', streaming: '…' }[x.status] || '';
    return '<span class="mono" dir="ltr">' + e(x.account && !['cli:default', 'api:anthropic'].includes(x.account) ? x.account_label || x.account : PROVIDER_LABEL[x.provider] || x.provider) + ' · ' + e(x.real_model || x.model || '') +
      (x.effort ? ' · ' + e(x.effort) : '') + (tok ? ' · ' + tok.toLocaleString() + '↓ ' + (u.output_tokens || 0).toLocaleString() + '↑' : '') +
      (x.duration_s ? ' · ' + x.duration_s + 's' : '') + '</span> ' + st;
  }
  const TOOL_ICON = { read_file: '📄', list_dir: '📁', grep_search: '🔍', git_readonly: '🌿', write_file: '📝', edit_file: '✏️', run_command: '⌨️',
    Read: '📄', Glob: '📁', Grep: '🔍', Write: '📝', Edit: '✏️', NotebookEdit: '📓', Bash: '⌨️', WebSearch: '🌐', WebFetch: '🌐' };
  const APPROVAL_LABEL = { approved: '✓ بموافقتك', rejected: '✕ رفضتَه', timeout: '⌛ انتهت المهلة', cancelled: '⏹ أُلغي', auto: '⚡ تلقائي' };
  function udiffHtml(d) {
    return '<div class="chDiff mono text-xs rounded border border-slate-800 my-1" dir="ltr" style="max-height:320px;overflow:auto">' +
      String(d || '').replace(/\n$/, '').split('\n').map(l => '<div class="' + (l.startsWith('+++') || l.startsWith('---') ? 'f' : l.startsWith('@@') ? 'h' :
        l.startsWith('+') ? 'a' : l.startsWith('-') ? 'd' : '') + '">' + (e(l) || ' ') + '</div>').join('') + '</div>';
  }
  function cmdHtml(c) {
    return '<div class="mono text-xs rounded border border-slate-800 my-1 p-2" dir="ltr" style="background:var(--sunken);white-space:pre-wrap;word-break:break-all">$ ' + e(c.command || '') +
      '</div><div class="text-slate-500 text-xs" dir="auto">' + e(envLabel(c.env)) + ' · <span class="mono" dir="ltr">' + e(c.cwd || c.root || '') + '</span>' +
      (c.timeout_s ? ' · مهلة ' + c.timeout_s + 'ث' : '') + '</div>';
  }
  function toolRow(c) {
    const st = c.pending ? (c.awaiting ? '⏸' : '⏳') : (c.ok === false ? '⚠️' : '✓');
    const row = '<span>' + st + '</span><span>' + (TOOL_ICON[c.name] || '🔧') + '</span>' +
      '<span class="mono text-slate-400" dir="ltr">' + e(c.name) + '</span><span class="tg mono truncate" dir="ltr" style="max-width:420px">' + e(c.target || '') + '</span>' +
      (c.approval && c.approval !== 'auto' ? '<span class="text-slate-500">' + e(APPROVAL_LABEL[c.approval] || c.approval) + '</span>' : '') +
      '<span class="inf" dir="auto"' + (c.ok === false ? ' style="color:var(--err)"' : '') + '>' + e(c.info || '') + '</span>';
    if (c.diff || c.command) return '<details data-tid="' + e(c.id || '') + '"><summary class="chTlRow">' + row + ' <span class="chChev"></span></summary>' +
      (c.diff ? udiffHtml(c.diff) : cmdHtml(c)) + '</details>';
    return '<div class="chTlRow" data-tid="' + e(c.id || '') + '">' + row + '</div>';
  }
  const clock = ms => { const t = Math.max(0, Math.floor(ms / 1000)); return String(Math.floor(t / 60)).padStart(2, '0') + 'm ' + String(t % 60).padStart(2, '0') + 's'; };
  function toolNames(calls) {
    const n = new Map(); calls.forEach(c => n.set(c.name, (n.get(c.name) || 0) + 1));
    return Array.from(n, ([k, v]) => k + (v > 1 ? ' ×' + v : '')).join(' · ');
  }
  // سطر واحد مدمج يتوسّع: «Running <أداة> 00m 12s» أثناء التشغيل (بعدّاد حي)، ثم «Used tool <أداة>» أو «Used N tools»
  function toolLine(calls) {
    const wait = calls.find(c => c.pending && c.awaiting), run = calls.find(c => c.pending && !c.awaiting), cur = wait || run;
    const bad = calls.filter(c => c.ok === false).length, one = calls.length === 1 ? calls[0] : null, shown = cur || one;
    const label = wait ? 'Waiting for approval' : run ? 'Running' : one ? 'Used tool' : 'Used ' + calls.length + ' tools';
    return '<span class="chDotS ' + (wait ? 'wait' : run ? 'run' : bad ? 'bad' : 'ok') + '"></span><span class="chTlName" dir="ltr">' + label + '</span>' +
      '<span class="chTlSub mono" dir="ltr">' + e(shown ? shown.name + (shown.target ? ' ' + shown.target : '') : toolNames(calls)) + '</span>' +
      (cur && cur.t0 ? '<span class="chTlTime mono" dir="ltr" data-t0="' + cur.t0 + '">' + clock(Date.now() - cur.t0) + '</span>' : '') +
      (bad && !cur ? '<span dir="ltr" style="color:var(--err)">' + bad + ' failed</span>' : '') + '<span class="chChev"></span>';
  }
  function toolsHtml(calls, limit, open) {
    const lim = limit ? '<div class="text-xs my-1" style="color:var(--warn)">بلغ سقف جولات الأدوات؛ الرد مبني على ما جُمع حتى السقف.</div>' : '';
    if (!calls || !calls.length) return lim;
    return '<details class="chTl"' + (open ? ' open' : '') + '><summary>' + toolLine(calls) + '</summary>' +
      '<div class="chTlList">' + calls.map(toolRow).join('') + '</div></details>' + lim;
  }
  // رسالة المستخدم الطويلة تُطوى («Show more»)؛ رد الوكيل بلا فقاعة، وتحته سطر هادئ: الوقت والموديل والاستهلاك وشارة النقطة
  const LONG_CHARS = 900, LONG_LINES = 12;
  const isLong = t => (t || '').length > LONG_CHARS || (t || '').split('\n').length > LONG_LINES;
  function msgHtml(m) {
    const me = m.sender === 'human' || m.sender === 'user';
    const x = m.meta || {}, apiTools = !me && (x.tool_calls || []).length;
    const blocks = m.blocks && apiTools ? m.blocks.filter(b => b.type !== 'tool_use' && b.type !== 'tool_result') : m.blocks;
    const body = (apiTools || x.tool_limit ? toolsHtml(x.tool_calls, x.tool_limit) : '') +
      (blocks ? H().renderBlocks(blocks, m.attachments) : '<div class="md" dir="auto" style="word-break:break-word">' + md(m.text || '') + '</div>');
    const err = x.error ? '<div class="text-xs mt-2 rounded-lg p-2" dir="auto" style="background:var(--err-bg);color:var(--err);border:1px solid var(--err-line)">' + e(x.error) + '</div>' : '';
    return '<div class="chMsg ' + (me ? 'chUser' : 'chBot') + '" data-id="' + e(m.id) + '">' +
      (me && isLong(m.text) ? '<div class="chClamp">' + body + '</div><button class="chMore" dir="ltr" aria-expanded="false">Show more</button>' : body) + err + (window.HubContext ? window.HubContext.badges(m) : '') +
      '<div class="chMeta"><span dir="ltr">' + e(H().fmt(m.created_at)) + '</span>' + metaLine(m) + (window.HubAgent ? window.HubAgent.badges(m) : '') +
      '<button class="chCopyMsg" title="نسخ الرسالة" aria-label="نسخ الرسالة">⧉</button></div></div>';
  }
  const RETRYABLE = ['stopped', 'error', 'interrupted'], CONTINUABLE = ['stopped', 'interrupted'];
  function paintActions() {
    root.querySelectorAll('.chActs').forEach(x => x.remove());
    if (!C.conv || C.streaming) return;
    const m = C.conv.messages[C.conv.messages.length - 1], x = m && m.meta;
    if (!m || m.sender !== 'assistant' || !x || x.origin !== 'hub' || !RETRYABLE.includes(x.status)) return;
    const node = el('chMsgs').querySelector('.chMsg[data-id="' + CSS.escape(m.id) + '"]');
    if (!node) return;
    const canCont = CONTINUABLE.includes(x.status) && (m.text || '').trim() && (x.provider !== 'cli' || x.session_id);
    const d = document.createElement('div');
    d.className = 'chActs flex gap-2 mt-2 text-xs';
    d.innerHTML = '<button class="chRetry btn bg-slate-800 hover:bg-slate-700" title="رد جديد لرسالتك نفسها (يحل محل هذا الرد)">↻ إعادة المحاولة</button>' +
      (canCont ? '<button class="chCont btn text-slate-950" style="background:' + ORANGE + '" title="يكمل الرد من حيث توقف داخل الفقاعة نفسها">▶ استئناف</button>' : '') +
      '<span class="self-center" style="color:var(--text-3)">' + ({ stopped: 'أُوقف هذا الرد', error: 'فشل هذا الرد', interrupted: 'انقطع هذا الرد (أُعيد تشغيل اللوحة)' }[x.status]) + '</span>';
    node.appendChild(d);
    d.querySelector('.chRetry').onclick = () => streamAction('retry');
    const c = d.querySelector('.chCont'); if (c) c.onclick = () => streamAction('continue');
  }
  function bindMsgs(scope) {
    addCopyButtons(scope);
    scope.querySelectorAll('.chMore').forEach(b => b.onclick = () => {
      const open = b.previousElementSibling.classList.toggle('chClamp') === false;
      b.textContent = open ? 'Show less' : 'Show more'; b.setAttribute('aria-expanded', String(open));
    });
    scope.querySelectorAll('.chCopyMsg').forEach(b => b.onclick = () => {
      const id = b.closest('.chMsg').dataset.id, m = C.conv && C.conv.messages.find(x => x.id === id);
      if (m) H().copy(m.text || '', 'الرسالة');
    });
  }

  // ── القائمة ─────────────────────────────────────────────────────────────────
  async function loadList() {
    const seq = ++C.seq;
    const url = '/api/archive/conversations?limit=200&q=' + encodeURIComponent(C.q) + '&project=' + encodeURIComponent(C.project) + '&origin=' + C.scope;
    let r; try { r = await api('GET', url); } catch (err) { toast(err.message, 'err'); return; }
    if (seq !== C.seq) return;
    C.list = r.items; paintList();
  }
  // المشاريع (الأحدث نشاطاً أولاً) وبداخل كل مشروع محادثاته: العنصر المفتوح pill ناعم، والمحادثة التي تُولَّد الآن نقطة صفراء
  const GROUP_PAGE = 6;
  try { C.shut = new Set(JSON.parse(LS.get('nawa.groups.shut', '[]'))); } catch (err) { C.shut = new Set(); }
  function paintList() {
    const running = new Set((C.cfg && C.cfg.running) || []), pend = new Set(C.proposals.map(p => p.conversation_uuid));
    const groups = new Map(), cur = C.conv && C.conv.uuid;
    C.list.forEach(c => {
      const k = c.project_uuid || '';
      if (!groups.has(k)) groups.set(k, { id: k, name: k ? (c.project_name || '(بلا اسم)') : 'محادثات عامة', items: [] });
      groups.get(k).items.push(c);
    });
    const item = c => '<button data-c="' + e(c.uuid) + '" class="chItem' + (cur === c.uuid ? ' on' : '') + '" title="' + e(c.name || '') + '"' + (cur === c.uuid ? ' aria-current="true"' : '') + '>' +
      '<span class="chDot' + (running.has(c.uuid) ? ' busy' : '') + '"' + (running.has(c.uuid) ? ' title="يُولَّد الآن"' : '') + '></span>' +
      '<span class="nm" dir="auto">' + e(c.name || '(بلا عنوان)') + '</span>' +
      (pend.has(c.uuid) ? '<span class="tg" title="اقتراح ذاكرة بانتظار المراجعة">🧠</span>' : '') + (c.origin === 'hub' ? '' : '<span class="tg">' + ({ code: 'Code', sync: 'Sync' }[c.origin] || 'أرشيف') + '</span>') + '</button>' +
      (c.snippet ? '<div class="chSnip truncate" dir="auto">' + e(c.snippet) + '</div>' : '');
    el('chList').innerHTML = C.list.length ? Array.from(groups.values()).map(g => {
      const shut = C.shut.has(g.id) && !C.q, all = !!C.q || C.wide.has(g.id) || g.items.length <= GROUP_PAGE + 1;
      const rows = shut ? [] : all ? g.items : g.items.slice(0, GROUP_PAGE).concat(g.items.slice(GROUP_PAGE).filter(c => c.uuid === cur));
      return '<div class="chGrpRow"><button class="chGrp" data-g="' + e(g.id) + '" aria-expanded="' + !shut + '"><span class="chChev' + (shut ? '' : ' dn') + '"></span>' +
        '<span class="truncate" dir="auto">' + e(g.name) + '</span><span class="chGrpN">' + g.items.length + '</span></button>' +
        '<button class="chGrpAdd ibtn" data-n="' + e(g.id) + '" title="محادثة جديدة في هذا المشروع" aria-label="محادثة جديدة في هذا المشروع">+</button></div>' +
        rows.map(item).join('') + (!shut && !all ? '<button class="chMoreG" data-w="' + e(g.id) + '">عرض الكل (' + g.items.length + ')</button>' : '');
    }).join('') : '<div class="p-6 text-center text-sm" style="color:var(--text-3)">' + (C.q ? 'لا نتائج.' : 'لا محادثات بعد. ابدأ واحدة جديدة.') + '</div>';
    root.querySelectorAll('.chItem').forEach(b => b.onclick = () => openConv(b.dataset.c));
    root.querySelectorAll('.chGrp').forEach(b => b.onclick = () => {
      if (!C.shut.delete(b.dataset.g)) C.shut.add(b.dataset.g);
      LS.set('nawa.groups.shut', JSON.stringify(Array.from(C.shut))); paintList();
    });
    root.querySelectorAll('.chGrpAdd').forEach(b => b.onclick = () => newChat(b.dataset.n));
    root.querySelectorAll('.chMoreG').forEach(b => b.onclick = () => { C.wide.add(b.dataset.w); paintList(); });
  }
  async function loadProjects() {
    const ps = await api('GET', '/api/archive/projects');
    const real = ps.filter(p => !p.virtual);
    el('chProject').innerHTML = '<option value="">عام (بلا مشروع)</option>' + real.map(p => '<option value="' + e(p.uuid) + '">' + e(p.name || '(بلا اسم)') + '</option>').join('');
    C.projects = real;
  }
  const projName = uid => { const p = (C.projects || []).find(x => x.uuid === uid); return p ? p.name : 'محادثة عامة'; };

  // ── المزوّد والموديل ────────────────────────────────────────────────────────
  function paintControls(src) {
    const cfg = C.cfg, st = cfg.settings;
    const provider = (src && src.provider) || st.provider, model = (src && src.model) || st.model, effort = (src && src.effort) || st.effort;
    const accs = cfg.accounts || [], want = (src && src.account) || (provider === st.provider ? st.account : '') || { cli: 'cli:default', api: 'api:anthropic' }[provider];
    const acc = accs.find(a => a.ref === want) || accs.find(a => a.provider === provider && a.ready) || accs.find(a => a.ref === 'cli:default') || { ref: 'cli:default', provider: 'cli' };
    C.provider = acc.provider; C.account = acc.ref; C.tools = src && src.tools != null ? src.tools : defaultTools(C.provider);
    paintAccounts();
    paintModels(acc.provider === provider ? model : null);
    el('chEffort').innerHTML = cfg.efforts.map(x => '<option value="' + x + '">تفكير: ' + x + '</option>').join('');
    el('chEffort').value = effort;
    const draft = C.wsDraft || {};
    const ws = (src && src.ws) || { env: draft.env, root: draft.root, permission: src ? null : draft.permission, agent_mode: src ? null : draft.agent_mode };
    C.ws = { env: ws.env || st.api_env || 'wsl', root: ws.root || st.api_tools_root, permission: ws.permission || st.api_permission || 'read' };
    // وضع الوكيل: المحفوظ في المحادثة كما هو؛ والمحادثة الجديدة تبدأ بالافتراضي من الإعدادات. غيابه = بلا وضع (المحادثات القديمة لا يُكتب لها)
    const mode = ws.agent_mode != null ? ws.agent_mode : (src ? null : st.agent_mode || null);
    if (mode != null) C.ws.agent_mode = mode;
    if (src && src.ws == null && src.tools != null && provider !== 'cli') C.ws.permission = src.tools ? 'read' : 'off';
    paintTools(); paintUsage();
  }
  const curAccount = () => ((C.cfg && C.cfg.accounts) || []).find(a => a.ref === C.account);
  function paintAccounts() {
    const accs = (C.cfg.accounts || []).filter(a => a.ready || a.ref === C.account), s = el('chAccount');
    s.innerHTML = ['cli', 'api', 'openai', 'gemini'].map(pv => {
      const rows = accs.filter(a => a.provider === pv);
      return rows.length ? '<optgroup label="' + e(PROVIDER_LABEL[pv]) + '">' + rows.map(a => '<option value="' + e(a.ref) + '">' + e(a.label) + (a.ready ? '' : ' (غير جاهز)') + '</option>').join('') + '</optgroup>' : '';
    }).join('') + '<option value="__manage">＋ إضافة وإدارة الحسابات…</option>';
    s.value = C.account;
    const a = curAccount() || {};            // بطاقة الحساب أسفل الشريط الجانبي
    el('chAccName').textContent = a.label || PROVIDER_LABEL[C.provider] || C.provider;
    el('chAccSub').textContent = (PROVIDER_LABEL[C.provider] || C.provider) + (a.ready === false ? ' · غير جاهز' : '');
    el('chAccDot').className = 'chDot ' + (a.ready === false ? 'off' : 'ok');
  }
  // نماذج Claude قائمة قصيرة + اسم مخصص؛ وغيرها خانة بحث تكمل من قائمة الحساب (قد تبلغ المئات)
  function paintModels(model) {
    const acc = curAccount() || {}, st = C.cfg.settings, claude = isClaude(C.provider);
    if (!model) model = acc.default_model || (claude ? (isClaude(st.provider) ? st.model : C.cfg.models[0].id) : acc.ref === st.account ? st.model : '');
    const known = C.cfg.models.map(m => m.id), custom = !claude || !known.includes(model);
    el('chModel').innerHTML = C.cfg.models.map(m => '<option value="' + m.id + '">' + e(m.label) + '</option>').join('') + '<option value="__custom">اسم مخصص…</option>';
    el('chModel').value = custom ? '__custom' : model;
    el('chModel').classList.toggle('hidden', !claude);
    el('chModelCustom').classList.toggle('hidden', !custom);
    el('chModelCustom').value = custom ? model : '';
    loadModelList(acc);
  }
  C.modelLists = {};
  async function loadModelList(acc) {
    const put = rows => { if (C.account === acc.ref) el('chModelList').innerHTML = (rows || []).map(m => '<option value="' + e(m.id) + '">' + (m.label !== m.id ? e(m.label) : '') + '</option>').join(''); };
    put(C.modelLists[acc.ref]);
    if (!acc.ref || acc.provider === 'cli' || !acc.ready || C.modelLists[acc.ref]) return;
    try { C.modelLists[acc.ref] = (await api('GET', '/api/providers/accounts/' + encodeURIComponent(acc.ref) + '/models')).models; put(C.modelLists[acc.ref]); }
    catch (err) { /* الاسم يُكتب يدوياً؛ وسبب الفشل يظهر في فحص الحساب */ }
  }
  const PERM_LABEL = { off: 'بدون أدوات', read: 'قراءة فقط', ask: 'اسأل قبل التنفيذ', auto: 'تلقائي' };
  const envLabel = id => { const x = ((C.cfg && C.cfg.api_tools && C.cfg.api_tools.envs) || []).find(v => v.id === id); return x ? x.label : (id || ''); };
  function paintTools() {
    const api = C.provider !== 'cli', info = (C.cfg && C.cfg.api_tools) || {}, ws = C.ws || {};
    // مساحة عمل واحدة للمحادثة: المجلد ووضع الوكيل لكل المزوّدين · البيئة WSL/Windows لـ API وحده
    el('chEnv').classList.toggle('hidden', !api);
    if (window.HubAgent) window.HubAgent.modes(el('agModeBar'), ws, C.provider);
    const envs = info.envs || [{ id: 'wsl', label: 'WSL (Linux)' }, { id: 'windows', label: 'Windows (This computer)' }];
    el('chEnv').innerHTML = envs.map(v => '<option value="' + v.id + '">' + e(v.label) + '</option>').join('');
    el('chEnv').value = ws.env || 'wsl';
    const folders = info.folders || [];
    const list = folders.some(f => f.path === ws.root) || !ws.root ? folders : folders.concat([{ path: ws.root, exists: false, missing: true }]);
    el('chFolder').innerHTML = list.map(f => '<option value="' + e(f.path) + '">' + e(f.path) + (f.exists ? '' : ' ✗') + '</option>').join('') +
      '<option value="__add">＋ إضافة مجلد…</option>' + (list.length > 1 ? '<option value="__del">إزالة المجلد الحالي من القائمة</option>' : '');
    el('chFolder').value = ws.root || '';
    const cur = list.find(f => f.path === ws.root), off = ws.permission === 'off';
    const warn = !cur ? '' : cur.missing ? 'المجلد ليس في القائمة' : !cur.exists ? 'المجلد غير موجود' :
      (api && ws.env === 'windows' && !cur.windows_ok ? 'بيئة Windows تتطلب مجلداً على قرص ويندوز' : '');
    el('chFolderWarn').textContent = warn ? '⚠️ ' + warn : ''; el('chFolderWarn').classList.toggle('hidden', !warn || off);
    el('chFolder').style.color = warn && !off ? 'var(--err)' : '';
    el('chWsSide').style.opacity = off ? '.55' : '';
  }
  const defaultTools = pv => { const st = C.cfg.settings; return pv !== 'cli' ? st.api_permission !== 'off' : !!st.tools; };
  // اختيارات الشريط تُحفظ: في المحادثة (workspace_json) إن وُجدت، وإلا مسودةً في الجلسة (تبقى بعد F5)
  async function saveWs(patch) {
    C.ws = Object.assign({}, C.ws, patch); paintTools();
    C.wsDraft = Object.assign({}, C.ws);
    try { sessionStorage.setItem('chWsDraft', JSON.stringify(C.wsDraft)); } catch (err) { /* */ }
    if (C.conv && C.conv.uuid) {
      try { const c = await api('PATCH', '/api/chat/conversations/' + encodeURIComponent(C.conv.uuid), { workspace: C.ws }); C.conv.workspace = c.workspace; }
      catch (err) { toast(err.message, 'err'); }
    }
  }
  try { C.wsDraft = JSON.parse(sessionStorage.getItem('chWsDraft') || 'null'); } catch (err) { C.wsDraft = null; }
  // تغيير الوضع أو Auto من منتقي agent.js: التنفيذ التلقائي يُؤكَّد صراحةً قبل حفظه
  function pickMode(patch) {
    if (patch.permission === 'auto' && (C.ws || {}).permission !== 'auto' &&
      !confirm('⚠️ «Auto» ينفّذ التعديلات والأوامر داخل المجلد دون أن يسألك (عدا git push وذكر الملفات الحساسة)' +
        (C.provider === 'cli' ? '،\nبأدوات Claude Code الكاملة (Bash · Edit · Write) وبصلاحيات مستخدمك في WSL — شبكة أمان لا صندوق رمل' : '') +
        '.\nاستعمله في المشاريع الموثوقة فقط. متابعة؟')) { paintTools(); return; }
    saveWs(patch);
  }
  el('chEnv').onchange = () => saveWs({ env: el('chEnv').value });
  el('chFolder').onchange = async () => {
    const v = el('chFolder').value, cur = (C.ws || {}).root;
    if (v === '__add') {
      const p = (prompt('مسار المجلد (ويندوز مثل C:\\my-project أو لينكس مثل /home/me/app):', '') || '').trim();
      if (!p) { paintTools(); return; }
      const folders = ((C.cfg.api_tools || {}).folders || []).map(f => f.path);
      try { await api('PUT', '/api/chat/settings', { api_folders: folders.concat([p]) }); await refreshCfg(); toast('أُضيف المجلد', 'ok'); saveWs({ root: p }); }
      catch (err) { toast(err.message, 'err'); paintTools(); }
      return;
    }
    if (v === '__del') {
      if (!cur || !confirm('إزالة «' + cur + '» من قائمة المجلدات؟ (لا يُحذف شيء من القرص)')) { paintTools(); return; }
      const st = C.cfg.settings;
      if (cur === st.api_tools_root) { toast('هذا هو المجلد الافتراضي؛ غيّره من ⚙ الإعدادات أولاً', 'warn'); paintTools(); return; }
      const rest = ((C.cfg.api_tools || {}).folders || []).map(f => f.path).filter(f => f !== cur && f !== st.api_tools_root);
      try { await api('PUT', '/api/chat/settings', { api_folders: rest }); await refreshCfg(); toast('أُزيل من القائمة', 'ok'); saveWs({ root: st.api_tools_root }); }
      catch (err) { toast(err.message, 'err'); paintTools(); }
      return;
    }
    saveWs({ root: v });
  };
  const currentModel = () => el('chModel').value === '__custom' ? el('chModelCustom').value.trim() : el('chModel').value;
  function manageAccounts() {
    window.HubProviders.open(async () => { C.modelLists = {}; try { await refreshCfg(); } catch (err) { return; } if (!curAccount()) { C.account = 'cli:default'; C.provider = 'cli'; paintModels(null); } paintAccounts(); loadModelList(curAccount() || {}); paintTools(); });
  }
  el('chAccount').onchange = () => {
    const v = el('chAccount').value;
    if (v === '__manage') { el('chAccount').value = C.account; manageAccounts(); return; }
    const was = C.provider, model = currentModel();
    C.account = v; C.provider = v.split(':')[0]; C.tools = defaultTools(C.provider);
    paintModels(isClaude(was) && isClaude(C.provider) ? model : null); paintTools(); paintUsage();
    if (!currentModel()) el('chModelCustom').focus();
  };
  el('chModel').onchange = () => { el('chModelCustom').classList.toggle('hidden', el('chModel').value !== '__custom'); if (el('chModel').value === '__custom') el('chModelCustom').focus(); };

  // ── فتح محادثة ───────────────────────────────────────────────────────────────
  function newChat(project) {
    if (C.streaming) { toast('أوقف التوليد أو انتظره أولاً', 'warn'); return; }
    if (C.wsDraft) { C.wsDraft.permission = null; delete C.wsDraft.agent_mode; }          // محادثة جديدة ⇒ الصلاحية والوضع الافتراضيان
    C.conv = null; C.atts = []; C.draftProject = project != null ? project : (C.project && C.project !== 'general' ? C.project : C.draftProject || '');
    el('chMsgs').innerHTML = '<div class="text-center py-16" style="color:var(--text-3)"><div class="text-2xl font-semibold mb-2" style="color:var(--text)">بماذا نبدأ؟</div>' +
      '<div class="text-sm">يُحقن تلقائياً: الذاكرة العامة وذاكرة الحساب + تعليمات المشروع وذاكرته وملفات معرفته.</div></div>';
    el('chTitle').textContent = 'محادثة جديدة'; el('chDelete').classList.add('hidden'); el('chExtract').classList.add('hidden');
    el('chProject').value = C.draftProject; paintHeader(); paintControls(null); paintAtts(); paintBanner(); loadList();
    notify('conversation', null);
    el('chInput').focus();
  }
  async function openConv(uuid) {
    if (C.streaming && (!C.conv || C.conv.uuid !== uuid)) { toast('الرد ما زال يُولَّد؛ يكمل في الخلفية', 'info'); }
    let c;
    try { c = await api('GET', '/api/archive/conversations/' + encodeURIComponent(uuid)); } catch (err) { toast(err.message, 'err'); return; }
    detachLive();
    C.conv = c; C.atts = [];
    const running = c.messages.find(m => m.meta && m.meta.status === 'streaming');
    c.messages = c.messages.filter(m => !(m.meta && m.meta.status === 'streaming' && !m.meta.continuing));
    el('chTitle').textContent = c.name || '(بلا عنوان)';
    el('chDelete').classList.toggle('hidden', c.origin !== 'hub'); el('chExtract').classList.remove('hidden');
    el('chProject').value = c.project_uuid || '';
    paintControls({ provider: c.provider, account: c.account, model: c.model, effort: c.effort, ws: c.workspace || null });
    C.shownFrom = Math.max(0, c.messages.length - PAGE);
    paintMessages(); toBottom(); paintHeader(); paintAtts(); loadList(); paintBanner();
    notify('conversation', c);
    if (running) attachLive(uuid, 0);
  }
  function paintMessages() {
    const c = C.conv, box = el('chMsgs');
    const older = C.shownFrom > 0 ? '<div class="text-center"><button id="chOlder" class="chQuiet">عرض ' + Math.min(PAGE, C.shownFrom) + ' رسالة أقدم (' + C.shownFrom + ' مخفية)</button></div>' : '';
    const origin = c.origin !== 'hub' ? '<div class="text-xs text-center" style="color:var(--text-3)">' + ({ code: 'جلسة Claude Code محلية (مرآة)', sync: 'محادثة claude.ai أرسلتها إضافة المتصفح' }[c.origin] || 'محادثة من أرشيف Claude Desktop') + ' — أكمِلها من الأسفل؛ تاريخها كله يُمرَّر للنموذج.</div>' : '';
    box.innerHTML = origin + older + c.messages.slice(C.shownFrom).map(msgHtml).join('') +
      (c.messages.length ? '' : '<div class="text-center py-16" style="color:var(--text-3)">لا رسائل بعد.</div>');
    bindMsgs(box); paintActions();
    const o = el('chOlder');
    if (o) o.onclick = () => { const s = el('chScroll'), h = s.scrollHeight; C.shownFrom = Math.max(0, C.shownFrom - PAGE); paintMessages(); s.scrollTop = s.scrollHeight - h; };
    notify('painted');
  }
  async function paintHeader() {
    const b = el('chCtx');
    if (!C.conv || !C.conv.messages.length) { b.textContent = 'يُحقن عند أول رسالة'; b.dataset.ready = ''; return; }
    try {
      const ctx = await api('GET', '/api/chat/conversations/' + encodeURIComponent(C.conv.uuid) + '/context');
      const p = ctx.parts, bits = [];
      if (p.global_memory || p.account_memory_files) bits.push('ذاكرة عامة' + (p.account_memory_files ? ' +' + p.account_memory_files + ' ملف' : ''));
      if (p.project_instructions) bits.push('تعليمات');
      if (p.project_memory || p.project_memory_files) bits.push('ذاكرة المشروع');
      if (p.knowledge_files) bits.push(p.knowledge_files + ' ملف معرفة');
      if (p.knowledge_omitted.length) bits.push(p.knowledge_omitted.length + ' لم يُحقن');
      b.textContent = (bits.join(' · ') || 'بلا سياق') + ' · ' + Math.round(ctx.chars / 1000) + 'K';
      b.title = b.textContent + ' — انقر لعرض السياق المحقون';
      b.dataset.ready = '1';
    } catch (err) { b.textContent = '—'; }
  }
  el('chCtx').onclick = async () => {
    if (!C.conv || !el('chCtx').dataset.ready) { toast('يُبنى السياق عند أول رسالة في المحادثة', 'info'); return; }
    const show = ctx => modal('السياق المحقون', '<div class="text-xs text-slate-400 mb-2">بُني ' + e(H().fmt(ctx.built_at)) + ' · ' + ctx.chars.toLocaleString() + ' محرفاً. ' +
        'يبقى ثابتاً طوال المحادثة (لصالح الكاش) حتى تحدّثه.</div>' +
        (ctx.parts.knowledge_omitted.length ? '<div class="text-xs text-amber-300 mb-2">لم يُحقن نصاً لكبره: ' + ctx.parts.knowledge_omitted.map(x => e(x.filename)).join('، ') +
          ' — رفع حد «ملفات المعرفة» من الإعدادات أو فعّل أدوات القراءة.</div>' : '') +
        '<pre class="mono text-xs whitespace-pre-wrap bg-slate-950 border border-slate-800 rounded p-3" dir="auto" style="max-height:60vh;overflow:auto">' + e(ctx.text) + '</pre>',
      '<button id="mRefresh" class="btn text-slate-950" style="background:' + ORANGE + '">تحديث السياق الآن</button>', m => {
        m.querySelector('#mRefresh').onclick = async () => {
          try { const c2 = await api('POST', '/api/chat/conversations/' + encodeURIComponent(C.conv.uuid) + '/context/refresh'); toast('حُدّث السياق', 'ok'); closeModal(); show(c2); paintHeader(); }
          catch (err) { toast(err.message, 'err'); }
        };
      });
    try { show(await api('GET', '/api/chat/conversations/' + encodeURIComponent(C.conv.uuid) + '/context')); } catch (err) { toast(err.message, 'err'); }
  };
  el('chTitle').onclick = async () => {
    if (!C.conv) return;
    const name = prompt('اسم المحادثة:', C.conv.name || '');
    if (name == null) return;
    try { const c = await api('PATCH', '/api/chat/conversations/' + encodeURIComponent(C.conv.uuid), { name }); C.conv.name = c.name; el('chTitle').textContent = c.name || '(بلا عنوان)'; loadList(); }
    catch (err) { toast(err.message, 'err'); }
  };
  el('chProject').onchange = async () => {
    const v = el('chProject').value;
    if (!C.conv) { C.draftProject = v; paintHeader(); return; }
    if (C.conv.messages.length && !confirm('نقل المحادثة إلى «' + projName(v) + '»؟ سيُعاد بناء السياق المحقون عند الرسالة التالية.')) { el('chProject').value = C.conv.project_uuid || ''; return; }
    try {
      const c = await api('PATCH', '/api/chat/conversations/' + encodeURIComponent(C.conv.uuid), { project: v });
      C.conv.project_uuid = c.project_uuid; C.conv.project_name = c.project_name; paintHeader(); loadList();
    } catch (err) { toast(err.message, 'err'); el('chProject').value = C.conv.project_uuid || ''; }
  };
  el('chDelete').onclick = async () => {
    if (!C.conv || !confirm('حذف المحادثة «' + (C.conv.name || '') + '» نهائياً؟ (مرفقاتها تُنقل إلى data/trash)')) return;
    try { await api('DELETE', '/api/chat/conversations/' + encodeURIComponent(C.conv.uuid)); toast('حُذفت المحادثة', 'ok'); newChat(); }
    catch (err) { toast(err.message, 'err'); }
  };

  async function ensureConv() {
    if (C.conv) return C.conv;
    const c = await api('POST', '/api/chat/conversations', { project: el('chProject').value });
    C.conv = c; el('chDelete').classList.remove('hidden'); el('chExtract').classList.remove('hidden');
    return c;
  }

  // ── المرفقات ─────────────────────────────────────────────────────────────────
  function paintAtts() {
    el('chAtts').innerHTML = C.atts.map((a, i) =>
      '<span class="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800 px-2 py-1 text-xs">' +
        (a.kind === 'image' && a.preview ? '<img src="' + a.preview + '" style="height:28px;border-radius:4px">' : '<span>' + (a.kind === 'image' ? '🖼' : '📄') + '</span>') +
        '<span dir="auto" class="truncate" style="max-width:160px">' + e(a.filename) + '</span>' +
        '<span class="text-slate-500">' + (a.uploading ? '…' : a.error ? '⚠️' : H().size(a.size)) + '</span>' +
        '<button data-i="' + i + '" class="chAttDel text-slate-400 hover:text-red-300">✕</button></span>').join('');
    root.querySelectorAll('.chAttDel').forEach(b => b.onclick = async () => {
      const a = C.atts[+b.dataset.i]; C.atts.splice(+b.dataset.i, 1); paintAtts();
      if (a && a.id) api('DELETE', '/api/chat/attachments/' + a.id).catch(() => {});
    });
  }
  async function addFiles(files) {
    files = Array.from(files || []);
    if (!files.length) return;
    try { await ensureConv(); } catch (err) { toast(err.message, 'err'); return; }
    await Promise.all(files.map(async f => {
      const name = f.name && f.name !== 'image.png' ? f.name : 'لصق-' + new Date().toISOString().slice(11, 19).replace(/:/g, '') + '.' + ((f.type.split('/')[1] || 'png').replace('jpeg', 'jpg'));
      const a = { filename: name, size: f.size, kind: /^image\//.test(f.type) ? 'image' : 'text', uploading: true,
                  preview: /^image\//.test(f.type) ? URL.createObjectURL(f) : null };
      C.atts.push(a); paintAtts();
      try {
        const r = await raw('POST', '/api/chat/conversations/' + encodeURIComponent(C.conv.uuid) + '/attachments?filename=' + encodeURIComponent(name), f);
        Object.assign(a, r, { uploading: false });
      } catch (err) { C.atts.splice(C.atts.indexOf(a), 1); toast(name + ': ' + err.message, 'err'); }
      paintAtts();
    }));
  }
  el('chAttach').onclick = () => { el('chFile').value = ''; el('chFile').click(); };
  el('chFile').onchange = ev => addFiles(ev.target.files);
  el('chInput').addEventListener('paste', ev => {
    const files = Array.from((ev.clipboardData && ev.clipboardData.files) || []);
    if (files.length) { ev.preventDefault(); addFiles(files); }
  });
  let dragDepth = 0;
  el('chMain').addEventListener('dragenter', ev => { if (ev.dataTransfer && Array.from(ev.dataTransfer.types).includes('Files')) { dragDepth++; el('chDrop').classList.remove('hidden'); } });
  el('chMain').addEventListener('dragleave', () => { if (--dragDepth <= 0) { dragDepth = 0; el('chDrop').classList.add('hidden'); } });
  el('chMain').addEventListener('dragover', ev => ev.preventDefault());
  el('chMain').addEventListener('drop', ev => { ev.preventDefault(); dragDepth = 0; el('chDrop').classList.add('hidden'); addFiles(ev.dataTransfer.files); });

  // ── الإرسال والبث ────────────────────────────────────────────────────────────
  const input = el('chInput');
  input.addEventListener('input', () => { input.style.height = 'auto'; input.style.height = Math.min(input.scrollHeight, window.innerHeight * 0.4) + 'px'; });
  input.addEventListener('keydown', ev => { if (ev.key === 'Enter' && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); send(); } });
  el('chSend').onclick = () => (C.streaming ? stop() : send());

  function setStreaming(on) {
    C.streaming = on;
    const b = el('chSend');
    b.textContent = on ? '■' : '↑'; b.title = on ? 'إيقاف التوليد' : 'إرسال'; b.setAttribute('aria-label', b.title); b.classList.toggle('stop', on);
    clearInterval(C.timer); clearInterval(C.tick);
    if (on) {
      const t0 = Date.now();
      C.timer = setInterval(() => { el('chStatus').textContent = 'يُولِّد… ' + Math.round((Date.now() - t0) / 1000) + 'ث'; }, 500);
      // العدّاد الحي لسطر الأداة الجارية (Running … 00m 12s)
      C.tick = setInterval(() => root.querySelectorAll('.chTlTime[data-t0]').forEach(n => { n.textContent = clock(Date.now() - (+n.dataset.t0)); }), 1000);
    } else { el('chStatus').textContent = ''; paintActions(); }
  }
  async function readSSE(resp, onEvent) {
    const reader = resp.body.getReader(), dec = new TextDecoder();
    let buf = '';
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let k;
      while ((k = buf.indexOf('\n\n')) >= 0) {
        const chunk = buf.slice(0, k); buf = buf.slice(k + 2);
        const data = chunk.split('\n').filter(l => l.startsWith('data: ')).map(l => l.slice(6)).join('\n');
        if (data) { try { onEvent(JSON.parse(data)); } catch (err) { console.error(err); } }
      }
    }
  }

  // رسالة قيد البث: كتل حيّة تُستبدل بالعرض النهائي عند done
  function liveStart(convUuid) {
    const wrap = document.createElement('div');
    wrap.className = 'chMsg chBot';
    wrap.innerHTML = '<div class="chLiveBody caret"></div><div class="chMeta"><span class="chLiveStatus"></span></div>';
    el('chMsgs').appendChild(wrap);
    C.live = { conv: convUuid, wrap, body: wrap.querySelector('.chLiveBody'), blocks: [], raf: 0, closed: false };
    return C.live;
  }
  function liveBlockEl(L, ev) {
    const t = ev.block.type, d = document.createElement('div');
    if (t === 'text') { d.className = 'md'; d.dir = 'auto'; d.style.wordBreak = 'break-word'; }
    else if (t === 'thinking') d.innerHTML = '<details class="chFold"><summary class="cursor-pointer px-3 py-1.5 text-slate-400">💭 <span class="lt">يفكّر…</span></summary><div class="px-3 pb-3 text-slate-400 whitespace-pre-wrap" dir="auto" style="font-size:13px;max-height:300px;overflow:auto"></div></details>';
    else if (t === 'tool_use' && L.apiTools) return null;
    else if (t === 'tool_use') d.innerHTML = '<details class="chFold"><summary class="cursor-pointer px-3 py-1.5 text-slate-400">🔧 <span class="mono" dir="ltr">' + e(ev.block.name || 'أداة') + '</span> <span class="lt"></span></summary><pre class="mono text-xs p-3 whitespace-pre-wrap" dir="ltr" style="max-height:300px;overflow:auto"></pre></details>';
    else return null;
    L.body.appendChild(d);
    return d;
  }
  function paintLiveTools(L) {
    if (!L.tools) return;
    const d = L.toolsEl.querySelector('details.chTl'), open = d ? d.open : false;
    L.toolsEl.innerHTML = toolsHtml(L.tools, false, open);
    if (nearBottom()) toBottom();
  }
  // بطاقة الموافقة داخل فقاعة الرد (Ask، أو تصعيد في Auto): معاينة الـ diff أو الأمر + «موافقة» / «رفض»
  function approvalCard(L, ev) {
    const c = (L.tools || []).find(x => x.id === ev.tool_use_id); if (c) { c.awaiting = true; paintLiveTools(L); }
    const d = document.createElement('div');
    d.className = 'chAppr my-2 text-xs'; d.dataset.aid = ev.approval_id;
    const mins = Math.max(1, Math.round((ev.expires_at - Date.now()) / 60000));
    d.innerHTML = '<div class="px-3 pt-2 font-semibold" dir="auto" style="color:var(--warn)">يطلب النموذج موافقتك:' +
        ' <span class="mono" dir="ltr">' + e(ev.name) + '</span> <span class="mono" dir="ltr" style="color:var(--text)">' + e(ev.name === 'run_command' || ev.name === 'Bash' ? '' : ev.target || '') + '</span>' +
        (ev.info ? ' <span class="text-slate-400">(' + e(ev.info) + ')</span>' : '') + '</div>' +
      (ev.escalate ? '<div class="px-3" dir="auto" style="color:var(--warn)">⚠️ يتطلب موافقة يدوية حتى في الوضع التلقائي: ' + e(ev.escalate) + '</div>' : '') +
      '<div class="px-3">' + (ev.diff != null ? udiffHtml(ev.diff) : cmdHtml(ev)) + '</div>' +
      '<div class="flex items-center gap-2 px-3 pb-2 pt-1 flex-wrap"><button class="chOk btn font-semibold" style="background:var(--accent);color:var(--accent-ink)">موافقة</button>' +
        '<button class="chNo btn" style="background:var(--card);color:var(--err);border:1px solid var(--err-line)">رفض</button>' +
        '<span class="text-slate-500">المجلد: <span class="mono" dir="ltr">' + e(ev.root || '') + '</span> · بلا رد خلال ' + mins + ' دقيقة يُعدّ رفضاً</span></div>';
    L.body.appendChild(d);
    const decide = async decision => {
      d.querySelectorAll('button').forEach(b => { b.disabled = true; b.style.opacity = '.5'; });
      try { await api('POST', '/api/chat/conversations/' + encodeURIComponent(L.conv) + '/tool-approval', { approval_id: ev.approval_id, decision }); }
      catch (err) { toast(err.message, 'err'); d.querySelectorAll('button').forEach(b => { b.disabled = false; b.style.opacity = ''; }); }
    };
    d.querySelector('.chOk').onclick = () => decide('approve');
    d.querySelector('.chNo').onclick = () => decide('reject');
    if (nearBottom()) toBottom();
  }
  function onEvent(ev) {
    const L = C.live;
    if (typeof ev.i === 'number') C.lastI = ev.i + 1;
    if (!L) return;
    notify('event', ev, L);
    if (ev.type === 'start') {
      if (C.conv && ev.name && !C.conv.name) { C.conv.name = ev.name; el('chTitle').textContent = ev.name; }
      L.apiTools = !!ev.tools; L.mode = ev.mode || 'new';          // API و CLI: الأدوات شاراتٌ (tool_start/tool_end) لا كتل
      L.replaceId = ev.replaces || (ev.mode === 'continue' ? ev.assistant_message_id : null);
      if (ev.mode === 'continue') L.wrap.querySelector('.chLiveStatus').textContent = '▶ يستأنف…';
      return;
    }
    if (ev.type === 'tool_start' || ev.type === 'tool_end') {
      if (!L.tools) { L.tools = []; const d = document.createElement('div'); L.body.prepend(d); L.toolsEl = d; }
      let c = L.tools.find(x => x.id === ev.id);
      if (!c) { c = { id: ev.id, t0: Date.now() }; L.tools.push(c); }
      const { type, i, ...rest } = ev;
      Object.assign(c, rest, { info: ev.info || '', pending: ev.type === 'tool_start', awaiting: false });
      paintLiveTools(L);
      return;
    }
    if (ev.type === 'tool_approval_required') { approvalCard(L, ev); return; }
    if (ev.type === 'tool_approval_resolved') {
      const card = L.body.querySelector('.chAppr[data-aid="' + CSS.escape(ev.approval_id) + '"]');
      if (card) card.remove();
      const c = (L.tools || []).find(x => x.id === ev.tool_use_id); if (c) { c.awaiting = false; c.approval = ev.decision; paintLiveTools(L); }
      return;
    }
    if (ev.type === 'account') { C.account = ev.account; paintAccounts(); toast(ev.message, 'warn'); L.blocks.forEach(b => b && b.el && b.el.remove()); L.blocks = []; return; }
    if (ev.type === 'status') { L.wrap.querySelector('.chLiveStatus').textContent = ev.text; return; }
    if (ev.type === 'block_start') { L.blocks[ev.index] = { type: ev.block.type, text: '', el: liveBlockEl(L, ev) }; return; }
    const b = L.blocks[ev.index];
    const stick = nearBottom();
    if (ev.type === 'delta' && b && b.el) {
      b.text += ev.text;
      if (b.type === 'text') {
        if (!L.raf) L.raf = requestAnimationFrame(() => { L.raf = 0; L.blocks.forEach(x => { if (x && x.type === 'text' && x.dirty) { x.el.innerHTML = md(x.text); x.dirty = false; } }); if (nearBottom()) toBottom(); });
        b.dirty = true;
      } else if (b.type === 'thinking') { b.el.querySelector('div').textContent = b.text; }
      else if (b.type === 'tool_use') { b.el.querySelector('pre').textContent = b.text; }
    } else if (ev.type === 'block_stop' && b && b.el) {
      if (b.type === 'thinking') b.el.querySelector('.lt').textContent = b.text ? 'تفكير' : 'فكّر (النص غير معروض)';
    } else if (ev.type === 'tool_result' && L.apiTools) {
      /* أدوات المشروع تظهر شاراتٍ (tool_start/tool_end) لا كتلاً */
    } else if (ev.type === 'tool_result') {
      const d = document.createElement('div');
      d.innerHTML = '<details class="chFold' + (ev.is_error ? ' bad' : '') + '"><summary class="cursor-pointer px-3 py-1.5 text-slate-400">📤 نتيجة أداة' + (ev.is_error ? ' ⚠️' : '') + '</summary><pre class="mono text-xs p-3 whitespace-pre-wrap" dir="ltr" style="max-height:300px;overflow:auto"></pre></details>';
      d.querySelector('pre').textContent = ev.text || '(فارغة)';
      L.body.appendChild(d);
    } else if (ev.type === 'error') {
      toast(ev.message, 'err');
    } else if (ev.type === 'warning') {
      toast(ev.message, 'warn');
    } else if (ev.type === 'done') {
      L.closed = true;
      const m = ev.message;
      if (C.conv && C.conv.uuid === L.conv) {
        for (const id of [L.replaceId, m.id]) {        // إعادة المحاولة تحل محل الرد القديم؛ الاستئناف يحدّث الرد نفسه
          if (!id) continue;
          const k = C.conv.messages.findIndex(x => x.id === id); if (k >= 0) C.conv.messages.splice(k, 1);
          el('chMsgs').querySelectorAll('.chMsg[data-id="' + CSS.escape(id) + '"]').forEach(n => { if (n !== L.wrap) n.remove(); });
        }
        C.conv.messages.push(m);
        const tmp = document.createElement('div'); tmp.innerHTML = msgHtml(m);
        const node = tmp.firstChild; L.wrap.replaceWith(node); bindMsgs(node);
        const pending = C.conv.messages.find(x => x._pending); if (pending) delete pending._pending;
      }
      C.live = null;
      setTimeout(paintActions, 0);
      refreshUsage();
    }
    if (stick) toBottom();
  }
  function detachLive() { if (C.live && C.live.abort) C.live.abort.abort(); C.live = null; setStreaming(false); }

  async function attachLive(uuid, start) {
    const L = liveStart(uuid);
    L.abort = new AbortController();
    setStreaming(true); toBottom();
    try {
      const r = await fetch('/api/chat/conversations/' + encodeURIComponent(uuid) + '/live?start=' + (start || 0), { signal: L.abort.signal });
      if (r.ok) await readSSE(r, onEvent);
      else { L.wrap.remove(); if (C.live === L) C.live = null; }          // لا توليد جارٍ (أُعيد تشغيل اللوحة): لا إعادة محاولة
    } catch (err) { if (err.name !== 'AbortError') toast(err.message, 'err'); }
    if (C.live === L) { L.wrap.remove(); C.live = null; if (C.conv && C.conv.uuid === uuid) openConv(uuid); }
    if (!C.live) setStreaming(false);
  }

  // مساحة العمل لكل دور (API و CLI). ‎agent_mode‎ يُرسل فقط إن اختير صراحةً؛ المحادثات القديمة بلا وضع تبقى كما هي
  const toolBody = () => Object.assign({ permission: C.ws.permission, env: C.ws.env, root: C.ws.root }, C.ws.agent_mode != null ? { agent_mode: C.ws.agent_mode } : {});
  async function send() {
    if (C.streaming) return;
    const text = input.value.trim();
    if (EXT().some(x => x.command && x.command(text))) { input.value = ''; input.style.height = 'auto'; return; }       // ‎/compact‎ (context.js)
    if (C.atts.some(a => a.uploading)) { toast('انتظر اكتمال رفع المرفقات', 'warn'); return; }
    const atts = C.atts.filter(a => a.id);
    if (!text && !atts.length) return;
    const model = currentModel();
    if (!model) { toast('اختر الموديل أو اكتب اسمه', 'warn'); el('chModelCustom').focus(); return; }
    let conv;
    try { conv = await ensureConv(); } catch (err) { toast(err.message, 'err'); return; }
    const body = Object.assign({ text, attachment_ids: atts.map(a => a.id), provider: C.provider, account: C.account, model, effort: el('chEffort').value }, toolBody());
    notify('compose', body);          // context.js يضيف شرائح الإشارات (mentions) إن وُجدت
    const L0 = el('chMsgs').querySelector('.py-16'); if (L0 && !conv.messages.length) el('chMsgs').innerHTML = '';
    notify('conversation', conv);
    const um = { id: 'pending', sender: 'human', created_at: new Date().toISOString().slice(0, 19), text, _pending: true,
                 blocks: [{ type: 'text', text }].filter(b => b.text).concat(atts.map(a => ({ type: 'file', kind: a.kind, title: a.filename, attachment_id: a.id }))) };
    const tmp = document.createElement('div'); tmp.innerHTML = msgHtml(um); const unode = tmp.firstChild;
    el('chMsgs').appendChild(unode); bindMsgs(unode);
    input.value = ''; input.style.height = 'auto'; const keepAtts = C.atts; C.atts = []; paintAtts();
    const L = liveStart(conv.uuid);
    L.abort = new AbortController();
    setStreaming(true); toBottom(); C.lastI = 0;
    let resp;
    try {
      resp = await fetch('/api/chat/conversations/' + encodeURIComponent(conv.uuid) + '/messages', {
        method: 'POST', headers: { 'X-Claude-Hub': '1', 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal: L.abort.signal });
    } catch (err) { resp = null; toast(err.message, 'err'); }
    if (!resp || !resp.ok) {
      let msg = resp ? 'HTTP ' + resp.status : 'تعذّر الاتصال';
      try { const d = await resp.json(); msg = d.detail || msg; } catch (err) { /* */ }
      if (resp) toast(msg, 'err');
      unode.remove(); L.wrap.remove(); C.live = null; input.value = text; C.atts = keepAtts; paintAtts(); setStreaming(false);
      return;
    }
    notify('sent');
    let startEv = null;
    try { await readSSE(resp, ev => { if (ev.type === 'start') { startEv = ev; um.id = ev.user_message_id; unode.dataset.id = ev.user_message_id; C.conv.messages.push(um); } onEvent(ev); }); }
    catch (err) { if (err.name !== 'AbortError') toast('انقطع البث؛ يكمل التوليد في الخلفية — أعد فتح المحادثة', 'warn'); }
    if (C.live === L) {          // انقطع قبل done: إعادة الاشتراك من آخر حدث
      L.wrap.remove(); C.live = null;
      if (startEv && C.conv && C.conv.uuid === conv.uuid) { attachLive(conv.uuid, 0); return; }
    }
    setStreaming(false);
    if (C.conv && C.conv.uuid === conv.uuid) { paintHeader(); }
    refreshCfg().then(loadList);
  }
  async function stop() {
    if (!C.conv) return;
    const uuid = C.conv.uuid, L = C.live;
    el('chStatus').textContent = 'يوقف…';
    try { await api('POST', '/api/chat/conversations/' + encodeURIComponent(uuid) + '/stop'); } catch (err) { toast(err.message, 'err'); }
    // الخادم يعيد بعد حفظ الرد الجزئي؛ إن تأخر حدث done في البث نحرّر الخانة ونعيد تحميل المحادثة
    setTimeout(() => {
      if (L && !L.closed && C.live === L) { try { L.abort && L.abort.abort(); } catch (err) { /* */ } L.closed = true; L.wrap.remove(); C.live = null; setStreaming(false);
        if (C.conv && C.conv.uuid === uuid) openConv(uuid); }
    }, 1500);
  }

  // إعادة المحاولة والاستئناف: بث في فقاعة حية بلا رسالة مستخدم جديدة
  async function streamAction(kind) {
    if (C.streaming || !C.conv) return;
    const conv = C.conv, last = conv.messages[conv.messages.length - 1];
    if (!last) return;
    const model = currentModel();
    if (kind === 'retry' && !model) { toast('اكتب اسم الموديل المخصص', 'warn'); return; }
    const body = kind === 'retry' ? Object.assign({ provider: C.provider, account: C.account, model, effort: el('chEffort').value }, toolBody()) : {};
    root.querySelectorAll('.chActs').forEach(x => x.remove());
    const oldNode = el('chMsgs').querySelector('.chMsg[data-id="' + CSS.escape(last.id) + '"]');
    if (kind === 'retry' && oldNode) oldNode.style.display = 'none';
    const L = liveStart(conv.uuid);
    L.abort = new AbortController();
    setStreaming(true); toBottom(); C.lastI = 0;
    let resp;
    try {
      resp = await fetch('/api/chat/conversations/' + encodeURIComponent(conv.uuid) + '/' + kind, {
        method: 'POST', headers: { 'X-Claude-Hub': '1', 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal: L.abort.signal });
    } catch (err) { resp = null; toast(err.message, 'err'); }
    if (!resp || !resp.ok) {
      let msg = resp ? 'HTTP ' + resp.status : 'تعذّر الاتصال';
      try { const d = await resp.json(); msg = d.detail || msg; } catch (err) { /* */ }
      if (resp) toast(msg, 'err');
      L.wrap.remove(); C.live = null; if (oldNode) oldNode.style.display = ''; setStreaming(false); paintActions();
      return;
    }
    let started = false;
    try { await readSSE(resp, ev => { if (ev.type === 'start') started = true; onEvent(ev); }); }
    catch (err) { if (err.name !== 'AbortError') toast('انقطع البث؛ يكمل التوليد في الخلفية — أعد فتح المحادثة', 'warn'); }
    if (C.live === L && !L.closed) {
      L.wrap.remove(); C.live = null;
      if (started && C.conv && C.conv.uuid === conv.uuid) { openConv(conv.uuid); return; }
    }
    setStreaming(false); paintActions();
    refreshCfg().then(loadList);
  }

  // ── نافذة منبثقة ─────────────────────────────────────────────────────────────
  function modal(title, body, footer, onMount, wide) {
    const m = el('chModal');
    m.innerHTML = '<div class="rounded-xl border border-slate-700 bg-slate-900 w-full flex flex-col" style="max-width:' + (wide ? '1200px' : '860px') + ';max-height:92vh">' +
      '<div class="px-4 py-3 border-b border-slate-800 flex items-center gap-2"><div class="font-bold text-slate-50">' + title + '</div>' +
      '<button id="mClose" class="btn bg-slate-800 hover:bg-slate-700 text-xs ms-auto">✕</button></div>' +
      '<div class="p-4 overflow-y-auto flex-1 min-h-0">' + body + '</div>' +
      (footer ? '<div class="px-4 py-3 border-t border-slate-800 flex items-center gap-2 flex-wrap">' + footer + '</div>' : '') + '</div>';
    m.classList.remove('hidden');
    m.querySelector('#mClose').onclick = closeModal;
    m.onclick = ev => { if (ev.target === m) closeModal(); };
    if (onMount) onMount(m);
  }
  function closeModal() { el('chModal').classList.add('hidden'); el('chModal').innerHTML = ''; }

  // ── الاستهلاك والرصيد ────────────────────────────────────────────────────────
  const usd = x => '$' + (+x || 0).toFixed(2);
  const ktok = n => (n || 0) >= 1e6 ? ((n / 1e6).toFixed(1) + 'M') : (Math.round((n || 0) / 1000) + 'K');
  async function refreshUsage() {
    try { C.usage = await api('GET', '/api/chat/usage'); C.usageAcc = (await api('GET', '/api/chat/usage/accounts')).accounts; } catch (err) { C.usage = C.usage || null; C.usageAcc = C.usageAcc || {}; }
    paintUsage();
  }
  function paintUsage() {
    const b = el('chUsage'), U = C.usage;
    if (!b) return;
    if (!U) { b.classList.add('hidden'); return; }
    b.classList.remove('hidden');
    let warn = false;
    if (!['cli:default', 'api:anthropic'].includes(C.account)) {
      const a = (C.usageAcc || {})[C.account] || { today_tokens: 0, usd: 0 };
      b.textContent = 'اليوم: ' + ktok(a.today_tokens) + ' توكن' + (a.usd ? ' · 7 أيام: ' + usd(a.usd) : '');
    } else if (C.provider === 'api') {
      const a = U.api;
      b.textContent = (a.remaining_usd != null ? 'المتبقي: ' + usd(a.remaining_usd) : 'الرصيد غير مضبوط') + ' · اليوم: ' + usd(a.today_usd);
      warn = a.remaining_pct != null && a.remaining_pct < 20;
    } else {
      const t = U.cli.today;
      b.textContent = 'اليوم: ' + ktok(t.total) + ' توكن' + (t.cache_pct != null ? ' (كاش ' + Math.round(t.cache_pct) + '%)' : '');
      const rl = U.cli.rate_limit, info = rl && rl.info;
      warn = !!(info && info.status && info.status !== 'allowed');
    }
    b.style.background = warn ? 'var(--warn-bg)' : ''; b.style.color = warn ? 'var(--warn)' : '';
  }
  function resetText(ts) {
    if (!ts) return '';
    try { return new Date(ts * 1000).toLocaleString('ar', { dateStyle: 'medium', timeStyle: 'short' }); } catch (err) { return String(ts); }
  }
  function otherUsage(row, tbl, tokCols) {
    const rows = Object.entries(C.usageAcc || {}).filter(([ref]) => !['cli:default', 'api:anthropic'].includes(ref));
    if (!rows.length) return '';
    return '<div class="rounded-lg border border-slate-800 p-3"><div class="font-semibold">الحسابات الأخرى — آخر 7 أيام</div>' +
      tbl(['الحساب', 'ردود', 'إدخال', 'إخراج', 'كتابة كاش', 'قراءة كاش', 'التكلفة'], rows.map(([ref, x]) => row(['<span dir="auto">' + e(x.label || ref) + '</span>', x.messages, ...tokCols(x),
        x.usd ? usd(x.usd) + (x.unpriced ? '+' : '') : '—'])).join('')) +
      '<div class="text-xs text-slate-500 mt-1">التكلفة تظهر لما أعاد المزوّد تكلفته أو له سعر في جدول الأسعار.</div></div>';
  }
  async function openUsage() {
    await refreshUsage();
    const U = C.usage; if (!U) { toast('تعذّر جلب الاستهلاك', 'err'); return; }
    const a = U.api, c = U.cli;
    const row = cells => '<tr class="border-t border-slate-800">' + cells.map(x => '<td class="px-2 py-1">' + x + '</td>').join('') + '</tr>';
    const head = cols => '<tr class="text-slate-400">' + cols.map(x => '<th class="px-2 py-1 text-start font-normal">' + x + '</th>').join('') + '</tr>';
    const tokCols = m => [ktok(m.input), ktok(m.output), ktok(m.cache_write), ktok(m.cache_read)];
    const apiRows = Object.entries(a.by_model).map(([m, x]) => row(['<span class="mono" dir="ltr">' + e(m) + '</span>', x.messages, ...tokCols(x), usd(x.usd)])).join('');
    const cliRows = Object.entries(c.by_model).map(([m, x]) => row(['<span class="mono" dir="ltr">' + e(m) + '</span>', x.messages, ...tokCols(x)])).join('');
    const rl = c.rate_limit || {}, info = rl.info || {}, win = info.unifiedWindows || {};
    const winTxt = Object.entries(win).map(([k, w]) => '<div>' + e({ five_hour: 'نافذة 5 ساعات', seven_day: 'نافذة 7 أيام' }[k] || k) + ': ' +
      Math.round((w.utilization || 0) * 100) + '% · ' + e(w.status || '') + (w.resetsAt ? ' · يتجدد ' + e(resetText(w.resetsAt)) : '') + '</div>').join('');
    const tbl = (h, rows) => rows ? '<table class="w-full text-xs mt-2">' + head(h) + rows + '</table>' : '<div class="text-xs text-slate-500 mt-2">لا استهلاك مسجّل.</div>';
    modal('💰 الاستهلاك والرصيد',
      '<div class="space-y-4 text-sm">' +
      '<div class="rounded-lg border border-slate-800 p-3"><div class="font-semibold">API (مفتاح Anthropic)</div>' +
        '<div class="grid grid-cols-3 gap-2 mt-2 text-xs">' +
          '<div>الرصيد الابتدائي: <b>' + (a.budget_usd ? usd(a.budget_usd) : '—') + '</b></div>' +
          '<div>المصروف منذ الضبط: <b>' + usd(a.spent_usd) + '</b></div>' +
          '<div>المتبقي: <b style="color:' + (a.remaining_pct != null && a.remaining_pct < 20 ? 'var(--warn)' : 'var(--ok)') + '">' + (a.remaining_usd != null ? usd(a.remaining_usd) + ' (' + a.remaining_pct + '%)' : '—') + '</b></div>' +
          '<div>اليوم: <b>' + usd(a.today_usd) + '</b></div>' +
          '<div class="col-span-2 text-slate-500">' + (a.budget_set_at ? 'ضُبط الرصيد ' + e(H().fmt(a.budget_set_at)) : 'الجدول أدناه: آخر 7 أيام') + '</div></div>' +
        tbl(['الموديل', 'ردود', 'إدخال', 'إخراج', 'كتابة كاش', 'قراءة كاش', 'التكلفة'], apiRows) +
        (a.unpriced ? '<div class="text-xs text-amber-300 mt-1">' + a.unpriced + ' رد بموديل بلا سعر في الجدول (لم يُحسب).</div>' : '') +
        '<div class="flex gap-2 items-center mt-3"><span class="text-xs text-slate-400">تحديث الرصيد ($):</span>' +
          '<input id="uBudget" type="number" step="0.01" min="0" class="field text-xs" style="width:120px" dir="ltr" value="' + (a.budget_usd || '') + '">' +
          '<button id="uBudgetSave" class="btn text-slate-950 text-xs" style="background:' + ORANGE + '">حفظ (يبدأ العدّ من الآن)</button>' +
          '<button id="uBudgetZero" class="btn bg-slate-800 hover:bg-slate-700 text-xs">تصفير</button>' +
          '<a href="https://platform.claude.com/settings/billing" target="_blank" rel="noopener" class="text-xs underline ms-auto" style="color:' + ORANGE + '">صفحة الفوترة ↗</a></div>' +
        '<div class="text-xs text-slate-500 mt-1">التكلفة تقديرية من جدول الأسعار في ⚙ الإعدادات؛ الرقم الدقيق في صفحة الفوترة.</div></div>' +
      '<div class="rounded-lg border border-slate-800 p-3"><div class="font-semibold">Claude CLI (الاشتراك) — آخر 7 أيام</div>' +
        '<div class="grid grid-cols-2 gap-2 mt-2 text-xs">' +
          '<div>اليوم: <b>' + ktok(c.today.total) + '</b> توكن' + (c.today.cache_pct != null ? ' · كاش ' + c.today.cache_pct + '%' : '') + '</div>' +
          '<div>هذا الأسبوع: <b>' + ktok(c.week.total) + '</b> توكن' + (c.week.cache_pct != null ? ' · كاش ' + c.week.cache_pct + '%' : '') + '</div></div>' +
        tbl(['الموديل', 'ردود', 'إدخال', 'إخراج', 'كتابة كاش', 'قراءة كاش'], cliRows) +
        '<div class="text-xs mt-3 space-y-1"><div class="text-slate-400">آخر حالة حد' + (rl.info_at ? ' (' + e(H().fmt(rl.info_at)) + ')' : '') + ':</div>' +
          (winTxt || '<div class="text-slate-500">لم تُسجَّل بعد؛ تظهر بعد أول رد عبر CLI.</div>') +
          (rl.limit_error ? '<div class="text-amber-300">⚠️ ' + e(rl.limit_error) + ' <span class="text-slate-500">(' + e(H().fmt(rl.limit_error_at)) + ')</span></div>' : '') +
        '</div></div>' + otherUsage(row, tbl, tokCols) + '</div>', '', m => {
        const q = id => m.querySelector('#' + id);
        const setBudget = async v => {
          try { await api('PUT', '/api/chat/settings', { api_budget_usd: v }); toast('حُدّث الرصيد', 'ok'); closeModal(); openUsage(); } catch (err) { toast(err.message, 'err'); }
        };
        q('uBudgetSave').onclick = () => { const v = parseFloat(q('uBudget').value); if (!(v >= 0)) { toast('أدخل مبلغاً صحيحاً', 'warn'); return; } setBudget(v); };
        q('uBudgetZero').onclick = () => { if (confirm('تصفير الرصيد؟ (يتوقف عرض المتبقي)')) setBudget(0); };
      });
  }
  el('chUsage').onclick = () => openUsage().catch(err => toast(err.message, 'err'));

  // ── الإعدادات ────────────────────────────────────────────────────────────────
  async function openSettings() {
    await refreshCfg(); await refreshUsage();
    C.prices = (C.usage && C.usage.prices) || {};
    const c = C.cfg, s = c.settings, defAcc = s.account || { cli: 'cli:default', api: 'api:anthropic' }[s.provider] || '';
    const opt = (v, cur, label) => '<option value="' + v + '"' + (v === cur ? ' selected' : '') + '>' + e(label || v) + '</option>';
    modal('⚙ إعدادات المحادثة',
      '<div class="space-y-4 text-sm">' +
      '<div class="rounded-lg border border-slate-800 p-3 space-y-1"><div class="font-semibold">Claude CLI (الاشتراك)</div>' +
        '<div class="text-xs text-slate-400 mono" dir="ltr">' + e(c.cli.path || 'غير موجود') + ' · ' + e(c.cli.version || '') + '</div>' +
        '<div class="text-xs text-slate-500">يعمل بتسجيل دخول claude الحالي؛ ANTHROPIC_API_KEY يُحذف من بيئته حتى لا يُحسب على API.</div></div>' +
      '<div class="rounded-lg border border-slate-800 p-3 space-y-2"><div class="flex items-center gap-2"><div class="font-semibold">الحسابات والنماذج</div>' +
        '<button id="sManage" class="btn bg-slate-800 hover:bg-slate-700 text-xs ms-auto">إدارة الحسابات</button></div>' +
        '<label class="flex items-start gap-2 text-xs text-slate-400"><input id="sFb" type="checkbox"' + (s.auto_fallback ? ' checked' : '') + '><span>عند بلوغ حساب حدّه، أعد الطلب تلقائياً بحساب آخر يقدّم الموديل نفسه. (قبل أن يبدأ الرد فقط، ويظهر لك التبديل)</span></label></div>' +
      '<div class="rounded-lg border border-slate-800 p-3 space-y-2"><div class="font-semibold">مفتاح Anthropic API الأساسي</div>' +
        '<div class="text-xs text-slate-400">' + (c.api.key_set ? 'محفوظ: <span class="mono" dir="ltr">' + e(c.api.key_hint) + '</span>' : 'لا مفتاح محفوظ') +
          ' · يُحفظ في data/secrets.json (صلاحية 600) ولا يُعرض كاملاً أبداً.' + (c.api.sdk ? '' : ' <span class="text-red-300">حزمة anthropic غير مثبتة.</span>') + '</div>' +
        '<div class="flex gap-2"><input id="sKey" type="password" autocomplete="off" class="field text-xs mono" dir="ltr" placeholder="sk-ant-…">' +
          '<button id="sKeySave" class="btn text-slate-950 text-xs" style="background:' + ORANGE + '">حفظ</button>' +
          (c.api.key_set ? '<button id="sKeyDel" class="btn bg-red-950 hover:bg-red-900 text-red-200 text-xs">حذف</button>' : '') + '</div></div>' +
      '<div class="grid grid-cols-2 gap-3">' +
        '<label class="space-y-1"><div class="text-xs text-slate-400">الحساب الافتراضي</div><select id="sAcc" class="field text-sm">' +
          (c.accounts || []).filter(a => a.ready || a.ref === defAcc).map(a => opt(a.ref, defAcc, (a.provider === 'cli' ? 'Claude CLI · ' : '') + a.label)).join('') + '</select></label>' +
        '<label class="space-y-1"><div class="text-xs text-slate-400">الموديل الافتراضي</div><input id="sModel" class="field text-sm mono" dir="ltr" value="' + e(s.model) + '"></label>' +
        '<label class="space-y-1"><div class="text-xs text-slate-400">مستوى التفكير الافتراضي</div><select id="sEffort" class="field text-sm">' + c.efforts.map(x => opt(x, s.effort)).join('') + '</select></label>' +
        '<label class="space-y-1"><div class="text-xs text-slate-400">حد ملفات المعرفة المحقونة (محارف)</div><input id="sKb" type="number" class="field text-sm" value="' + s.knowledge_budget + '"></label>' +
        '<label class="space-y-1"><div class="text-xs text-slate-400">حد تاريخ المحادثة المُمرَّر (محارف)</div><input id="sHb" type="number" class="field text-sm" value="' + s.history_budget + '"></label>' +
        '<label class="space-y-1"><div class="text-xs text-slate-400">موديل استخراج الذاكرة</div><input id="sMm" class="field text-sm mono" dir="ltr" value="' + e(s.memory_model) + '"></label>' +
        '<label class="space-y-1"><div class="text-xs text-slate-400">اقتراح الذاكرة تلقائياً بعد سكون (دقائق)</div><div class="flex gap-2"><select id="sAm" class="field text-sm">' +
          opt('1', s.auto_memory ? '1' : '0', 'مفعّل') + opt('0', s.auto_memory ? '1' : '0', 'مطفأ') + '</select><input id="sIdle" type="number" class="field text-sm" value="' + s.auto_memory_idle_min + '"></div></label>' +
      '</div>' +
      '<div class="rounded-lg border border-slate-800 p-3 space-y-2"><div class="font-semibold">أدوات المشروع (API و Claude CLI)</div>' +
        '<div class="grid grid-cols-3 gap-2 text-xs">' +
          '<label class="space-y-1 col-span-2"><div class="text-slate-400">المجلد الافتراضي (يُضاف لقائمة المجلدات دائماً)</div><input id="sRoot" class="field text-xs mono" dir="ltr" value="' + e(s.api_tools_root || '') + '"></label>' +
          '<label class="space-y-1"><div class="text-slate-400">أقصى جولات لكل رسالة</div><input id="sRounds" type="number" min="1" max="50" class="field text-xs" value="' + (s.api_tools_max_rounds || 15) + '"></label>' +
          '<label class="space-y-1"><div class="text-slate-400">الصلاحية الافتراضية للمحادثات الجديدة (CLI و API)</div><select id="sPerm" class="field text-xs">' +
            ['off', 'read', 'ask', 'auto'].map(k => opt(k, s.api_permission || 'read', PERM_LABEL[k])).join('') + '</select></label>' +
          '<label class="space-y-1"><div class="text-slate-400">البيئة الافتراضية</div><select id="sEnv" class="field text-xs">' +
            opt('wsl', s.api_env || 'wsl', '🐧 WSL (Linux)') + opt('windows', s.api_env || 'wsl', '🪟 Windows (This computer)') + '</select></label>' +
          '<label class="space-y-1"><div class="text-slate-400">مهلة run_command (ث، حتى 300)</div><input id="sCmdTo" type="number" min="1" max="300" class="field text-xs" value="' + (s.api_cmd_timeout || 60) + '"></label>' +
          '<div class="col-span-2 text-slate-500 self-end">' + (c.api_tools.exists ? '✓ ' + e(c.api_tools.local) : '<span class="text-red-300">✗ غير موجود: ' + e(c.api_tools.local) + '</span>') +
          ' · محجوب قراءةً وكتابةً: ‎.env*‎ (عدا ‎.env.example‎)، المفاتيح والشهادات، نسخ القواعد، و ‎*.sql‎ في الجذر؛ والكتابة داخل ‎.git/‎ ممنوعة. ' +
          'الأوامر التخريبية مرفوضة دائماً، و git push أو ذكر ملف حساس يطلب موافقتك حتى في «تلقائي». موافقة بلا رد خلال ' + (c.api_tools.approval_timeout_min || 30) + ' دقيقة = رفض.</div></div></div>' +
      '<div class="rounded-lg border border-slate-800 p-3 space-y-2"><div class="font-semibold">الوكيل ونقاط الاسترجاع و Spec-Kit</div>' +
        '<div class="grid grid-cols-4 gap-2 text-xs">' +
          '<label class="space-y-1"><div class="text-slate-400">الوضع الافتراضي للمحادثات الجديدة</div><select id="sMode" class="field text-xs">' +
            [['', 'بلا وضع'], ['ask', 'Ask'], ['plan', 'Plan'], ['agent', 'Agent'], ['debug', 'Debug']].map(([k, l]) => opt(k, s.agent_mode || '', l)).join('') + '</select></label>' +
          '<label class="space-y-1"><div class="text-slate-400">نقطة استرجاع قبل أول تعديل</div><select id="sCp" class="field text-xs">' +
            opt('1', s.checkpoints === false ? '0' : '1', 'مفعّلة') + opt('0', s.checkpoints === false ? '0' : '1', 'مطفأة') + '</select></label>' +
          '<label class="space-y-1"><div class="text-slate-400">النقاط المحفوظة لكل مجلد</div><input id="sCpKeep" type="number" min="1" max="1000" class="field text-xs" value="' + (s.checkpoint_keep || 100) + '"></label>' +
          '<label class="space-y-1"><div class="text-slate-400">ميزانية سياق Spec-Kit (محارف)</div><input id="sSkB" type="number" min="4000" max="200000" class="field text-xs" value="' + (s.speckit_context_budget || 24000) + '"></label>' +
        '</div></div>' +
      '<div class="rounded-lg border border-slate-800 p-3 space-y-2"><div class="font-semibold">رصيد API والأسعار</div>' +
        '<label class="flex items-center gap-2 text-xs"><span class="text-slate-400">الرصيد الابتدائي ($، 0 = غير مضبوط):</span><input id="sBudget" type="number" step="0.01" min="0" class="field text-xs" style="width:120px" dir="ltr" value="' + (s.api_budget_usd || 0) + '">' +
          '<span class="text-slate-500">' + (s.api_budget_set_at ? 'ضُبط ' + e(H().fmt(s.api_budget_set_at)) : '') + ' · تغييره يبدأ العدّ من لحظة الحفظ</span></label>' +
        '<div class="text-xs text-slate-400">الأسعار ($ لكل مليون توكن):</div>' +
        '<table class="w-full text-xs"><tr class="text-slate-400"><th class="text-start font-normal">الموديل</th><th class="font-normal">إدخال</th><th class="font-normal">إخراج</th><th class="font-normal">كتابة كاش</th><th class="font-normal">قراءة كاش</th></tr>' +
          Object.entries(C.prices || {}).map(([mdl, p]) => '<tr data-pm="' + e(mdl) + '"><td class="mono" dir="ltr">' + e(mdl) + '</td>' +
            ['input', 'output', 'cache_write', 'cache_read'].map(k => '<td><input data-pk="' + k + '" type="number" step="0.001" min="0" class="field text-xs" dir="ltr" value="' + p[k] + '"></td>').join('') + '</tr>').join('') +
        '</table><button id="sPriceReset" class="btn bg-slate-800 hover:bg-slate-700 text-xs">استعادة الأسعار الافتراضية</button></div>' +
      '</div>',
      '<button id="sSave" class="btn text-slate-950" style="background:' + ORANGE + '">حفظ الإعدادات</button>', m => {
        const q = id => m.querySelector('#' + id);
        q('sManage').onclick = () => { closeModal(); manageAccounts(); };
        q('sKeySave').onclick = async () => {
          try { await api('PUT', '/api/chat/api-key', { key: q('sKey').value }); toast('حُفظ المفتاح', 'ok'); closeModal(); openSettings(); } catch (err) { toast(err.message, 'err'); }
        };
        if (q('sKeyDel')) q('sKeyDel').onclick = async () => {
          if (!confirm('حذف مفتاح API المحفوظ؟')) return;
          try { await api('DELETE', '/api/chat/api-key'); toast('حُذف المفتاح', 'ok'); closeModal(); openSettings(); } catch (err) { toast(err.message, 'err'); }
        };
        const readPrices = () => {
          const out = {};
          m.querySelectorAll('tr[data-pm]').forEach(tr => { const r = {}; tr.querySelectorAll('input[data-pk]').forEach(i => { r[i.dataset.pk] = +i.value || 0; }); out[tr.dataset.pm] = r; });
          return out;
        };
        q('sPriceReset').onclick = async () => {
          try { await api('PUT', '/api/chat/settings', { api_prices: null }); toast('استُعيدت الأسعار الافتراضية', 'ok'); closeModal(); openSettings(); } catch (err) { toast(err.message, 'err'); }
        };
        q('sSave').onclick = async () => {
          try {
            const body = { account: q('sAcc').value, auto_fallback: q('sFb').checked, model: q('sModel').value.trim(), effort: q('sEffort').value,
              knowledge_budget: +q('sKb').value, history_budget: +q('sHb').value, memory_model: q('sMm').value.trim(), auto_memory: q('sAm').value === '1',
              auto_memory_idle_min: +q('sIdle').value, api_prices: readPrices(),
              api_tools_root: q('sRoot').value.trim(), api_tools_max_rounds: +q('sRounds').value,
              api_permission: q('sPerm').value, api_env: q('sEnv').value, api_cmd_timeout: +q('sCmdTo').value,
              agent_mode: q('sMode').value, checkpoints: q('sCp').value === '1', checkpoint_keep: +q('sCpKeep').value, speckit_context_budget: +q('sSkB').value };
            if (+q('sBudget').value !== (+s.api_budget_usd || 0)) body.api_budget_usd = +q('sBudget').value;
            await api('PUT', '/api/chat/settings', body);
            refreshUsage();
            toast('حُفظت الإعدادات', 'ok'); closeModal(); await refreshCfg(); if (!C.conv) paintControls(null);
          } catch (err) { toast(err.message, 'err'); }
        };
      });
  }
  el('chSettingsBtn').onclick = () => openSettings().catch(err => toast(err.message, 'err'));

  // ── الذاكرة: محرّر ومراجعات ──────────────────────────────────────────────────
  async function openMemory(sel) {
    let ov;
    try { ov = await api('GET', '/api/chat/memory'); } catch (err) { toast(err.message, 'err'); return; }
    const account = ov.files.filter(f => !f.project_uuid), projFiles = ov.files.filter(f => f.project_uuid);
    const item = (scope, key, label, sub) => '<button data-scope="' + scope + '" data-key="' + e(key) + '" class="mItem block w-full text-start px-2 py-1.5 rounded hover:bg-slate-800 text-sm">' +
      '<div class="truncate" dir="auto">' + e(label) + '</div>' + (sub ? '<div class="text-[11px] text-slate-500 truncate">' + sub + '</div>' : '') + '</button>';
    const withMem = ov.projects.filter(p => p.chars || projFiles.some(f => f.project_uuid === p.uuid));
    const nav =
      '<div class="text-xs font-semibold text-slate-500 px-2 mt-1">عامة (تُحقن في كل محادثة)</div>' + item('global', 'GLOBAL_MEMORY.md', '🌐 GLOBAL_MEMORY.md', H().size(ov.global.chars)) +
      '<div class="text-xs font-semibold text-slate-500 px-2 mt-3 flex items-center">ذاكرة الحساب (من Claude Desktop)<button id="mNewFile" class="ms-auto text-xs text-slate-300 hover:text-white">+ ملف</button></div>' +
      account.map(f => item('file', f.path, f.path, H().size(f.chars) + (f.edited_at ? ' · عُدّل هنا' : ''))).join('') +
      '<div class="text-xs font-semibold text-slate-500 px-2 mt-3">ذاكرة المشاريع</div>' +
      '<select id="mProj" class="field text-xs my-1"><option value="">اختر مشروعاً…</option>' + ov.projects.map(p => '<option value="' + e(p.uuid) + '">' + e(p.name) + (p.chars ? ' ·' : '') + '</option>').join('') + '</select>' +
      withMem.map(p => item('project', p.uuid, '📁 ' + p.name, H().size(p.chars || 0) + (p.edited_at ? ' · عُدّل هنا' : '')) +
        projFiles.filter(f => f.project_uuid === p.uuid).map(f => item('file', f.path, '  ↳ ' + f.path.split('/').slice(3).join('/'), H().size(f.chars))).join('')).join('');
    modal('🗂 الذاكرة', '<div class="flex gap-4" style="min-height:60vh"><div class="w-64 shrink-0 border-e border-slate-800 pe-2 overflow-y-auto" style="max-height:75vh">' + nav + '</div>' +
      '<div id="mEdit" class="flex-1 min-w-0 text-sm text-slate-500">اختر ذاكرة لعرضها وتحريرها. كل حفظ يُسجَّل مراجعةً يمكن استعادتها.</div></div>', '', m => {
      m.querySelectorAll('.mItem').forEach(b => b.onclick = () => editMemory(m, b.dataset.scope, b.dataset.key));
      m.querySelector('#mProj').onchange = ev => { if (ev.target.value) editMemory(m, 'project', ev.target.value); };
      m.querySelector('#mNewFile').onclick = () => {
        const p = prompt('مسار ملف الذاكرة الجديد (مثال: /areas/topic.md):', '/areas/');
        if (p) editMemory(m, 'file', p.trim(), true);
      };
      if (sel) editMemory(m, sel.scope, sel.key);
    }, true);
  }
  async function editMemory(m, scope, key, isNew) {
    let item = { scope, key, content: '' };
    if (!isNew) { try { item = await api('GET', '/api/chat/memory/item?scope=' + scope + '&key=' + encodeURIComponent(key)); } catch (err) { toast(err.message, 'err'); return; } }
    let revs = [];
    try { revs = await api('GET', '/api/chat/memory/revisions?scope=' + scope + '&key=' + encodeURIComponent(key)); } catch (err) { /* */ }
    const title = scope === 'global' ? '🌐 الذاكرة العامة — GLOBAL_MEMORY.md' : scope === 'project' ? '📁 ذاكرة المشروع: ' + e(item.project_name || key) : '📄 ' + e(key);
    const box = m.querySelector('#mEdit');
    box.className = 'flex-1 min-w-0 flex flex-col gap-2';
    box.innerHTML = '<div class="flex items-center gap-2 flex-wrap"><div class="font-semibold text-slate-100" dir="auto">' + title + '</div>' +
      (item.edited_at ? '<span class="text-xs text-slate-500">عُدّل هنا ' + e(H().fmt(item.edited_at)) + ' (لن يكتب فوقه الاستيراد)</span>' : '') +
      '<div class="ms-auto flex gap-2"><button id="mPrev" class="btn bg-slate-800 hover:bg-slate-700 text-xs">معاينة</button>' +
      (scope === 'file' && !isNew ? '<button id="mDel" class="btn bg-red-950 hover:bg-red-900 text-red-200 text-xs">حذف</button>' : '') +
      '<button id="mSave" class="btn text-slate-950 text-xs" style="background:' + ORANGE + '">حفظ</button></div></div>' +
      '<textarea id="mText" dir="auto" class="field mono text-xs flex-1" style="min-height:50vh;resize:vertical"></textarea>' +
      '<div id="mPreview" class="hidden md rounded border border-slate-800 p-3" dir="auto" style="max-height:50vh;overflow:auto"></div>' +
      '<div class="flex items-center gap-2 text-xs"><span class="text-slate-500">المراجعات:</span><select id="mRevs" class="field text-xs" style="width:auto;max-width:420px">' +
        (revs.length ? revs.map(r => '<option value="' + r.id + '">#' + r.id + ' · ' + e(H().fmt(r.created_at)) + ' · ' + e(r.source) + ' · ' + H().size(r.chars) + '</option>').join('') : '<option value="">لا مراجعات بعد</option>') +
      '</select><button id="mRevShow" class="btn bg-slate-800 hover:bg-slate-700 text-xs">عرض</button><button id="mRevRestore" class="btn bg-slate-800 hover:bg-slate-700 text-xs">استعادة</button></div>';
    const q = id => box.querySelector('#' + id);
    q('mText').value = item.content || '';
    q('mPrev').onclick = () => { const p = q('mPreview'); p.classList.toggle('hidden'); p.innerHTML = md(q('mText').value); addCopyButtons(p); };
    q('mSave').onclick = async () => {
      try { await api('PUT', '/api/chat/memory/item', { scope, key, content: q('mText').value }); toast('حُفظت الذاكرة', 'ok'); editMemory(m, scope, key); }
      catch (err) { toast(err.message, 'err'); }
    };
    if (q('mDel')) q('mDel').onclick = async () => {
      if (!confirm('حذف ملف الذاكرة ' + key + '؟ (يبقى في المراجعات)')) return;
      try { await api('DELETE', '/api/chat/memory/file?path=' + encodeURIComponent(key)); toast('حُذف', 'ok'); closeModal(); openMemory(); } catch (err) { toast(err.message, 'err'); }
    };
    q('mRevShow').onclick = async () => {
      if (!q('mRevs').value) return;
      try { const r = await api('GET', '/api/chat/memory/revisions/' + q('mRevs').value);
        const p = q('mPreview'); p.classList.remove('hidden'); p.innerHTML = '<div class="text-xs text-slate-500 mb-2">مراجعة #' + r.id + ' (' + e(r.source) + ') — الفرق عن النص الحالي:</div>' + diffHtml(q('mText').value, r.content); }
      catch (err) { toast(err.message, 'err'); }
    };
    q('mRevRestore').onclick = async () => {
      if (!q('mRevs').value || !confirm('استعادة المراجعة #' + q('mRevs').value + '؟ (النص الحالي يبقى في المراجعات)')) return;
      try { await api('POST', '/api/chat/memory/revisions/' + q('mRevs').value + '/restore'); toast('استُعيدت', 'ok'); editMemory(m, scope, key); } catch (err) { toast(err.message, 'err'); }
    };
  }
  el('chMemBtn').onclick = () => openMemory();

  // فرق أسطر (LCS) للمقارنة قبل/بعد
  function diffHtml(a, b) {
    const x = (a || '').split('\n'), y = (b || '').split('\n');
    if (x.length * y.length > 4e6) return '<pre class="mono text-xs whitespace-pre-wrap" dir="auto">' + e(b) + '</pre>';
    const n = x.length, mm = y.length, L = Array.from({ length: n + 1 }, () => new Uint32Array(mm + 1));
    for (let i = n - 1; i >= 0; i--) for (let j = mm - 1; j >= 0; j--) L[i][j] = x[i] === y[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
    const out = []; let i = 0, j = 0;
    while (i < n || j < mm) {
      if (i < n && j < mm && x[i] === y[j]) { out.push('<div>' + (e(x[i]) || '&nbsp;') + '</div>'); i++; j++; }
      else if (j < mm && (i >= n || L[i][j + 1] >= L[i + 1][j])) { out.push('<div class="dIns">+ ' + e(y[j]) + '</div>'); j++; }
      else { out.push('<div class="dDel">- ' + e(x[i]) + '</div>'); i++; }
    }
    return '<div class="mono text-xs whitespace-pre-wrap" dir="auto" style="line-height:1.6">' + out.join('') + '</div>';
  }

  // ── اقتراحات الذاكرة ─────────────────────────────────────────────────────────
  async function refreshProposals() {
    try { C.proposals = await api('GET', '/api/chat/memory/proposals'); } catch (err) { return; }
    const n = C.proposals.length, b = el('chMemBadge');
    b.textContent = n; b.classList.toggle('hidden', !n);
    paintBanner();
  }
  function paintBanner() {
    const p = C.conv && C.proposals.find(x => x.conversation_uuid === C.conv.uuid), b = el('chBanner');
    const other = C.proposals.filter(x => !C.conv || x.conversation_uuid !== C.conv.uuid);
    if (!p && !other.length) { b.className = 'hidden'; b.innerHTML = ''; return; }
    b.className = 'px-5 py-2 border-b border-amber-900 bg-amber-950 text-amber-100 text-sm flex items-center gap-2 flex-wrap';
    b.innerHTML = p ? '🧠 اقتراح لتحديث الذاكرة من هذه المحادثة جاهز (' + (p.changes || []).length + ' تغيير).' +
        '<button id="chBanRev" class="btn text-slate-950 text-xs ms-auto" style="background:' + ORANGE + '">مراجعة (قبل/بعد)</button>'
      : '🧠 ' + other.length + ' اقتراح ذاكرة بانتظار المراجعة: ' + other.slice(0, 3).map(x => '<button data-p="' + x.id + '" class="chBanOther underline" dir="auto">' + e(x.conversation_name || 'محادثة') + '</button>').join('، ');
    if (p) b.querySelector('#chBanRev').onclick = () => reviewProposal(p);
    b.querySelectorAll('.chBanOther').forEach(x => x.onclick = () => reviewProposal(C.proposals.find(y => y.id === +x.dataset.p)));
  }
  function reviewProposal(p) {
    if (!p) return;
    const sec = (key, label, s) => !s ? '' :
      '<div class="rounded-lg border border-slate-800 mb-4"><div class="px-3 py-2 border-b border-slate-800 flex items-center gap-2"><label class="flex items-center gap-2 font-semibold">' +
        '<input type="checkbox" id="pa_' + key + '" checked> ' + label + '</label><button data-k="' + key + '" class="pEditT btn bg-slate-800 hover:bg-slate-700 text-xs ms-auto">تحرير النص الجديد</button></div>' +
      '<div class="grid gap-3 p-3" style="grid-template-columns:1fr"><div><div class="text-xs text-slate-500 mb-1">الفرق (قبل ← بعد)</div><div class="rounded bg-slate-950 border border-slate-800 p-2" style="max-height:45vh;overflow:auto">' + diffHtml(s.before, s.after) + '</div></div>' +
      '<textarea id="pt_' + key + '" dir="auto" class="field mono text-xs hidden" style="min-height:35vh"></textarea></div></div>';
    modal('🧠 مراجعة تحديث الذاكرة — ' + e(p.conversation_name || ''),
      (p.changes && p.changes.length ? '<div class="mb-3"><div class="text-xs text-slate-400 mb-1">التغييرات المقترحة:</div><ul class="list-disc ps-5 text-sm space-y-0.5">' + p.changes.map(c => '<li dir="auto">' + e(c) + '</li>').join('') + '</ul></div>' : '') +
      sec('global', '🌐 الذاكرة العامة (GLOBAL_MEMORY.md)', p.global) + sec('project', '📁 ذاكرة المشروع: ' + e(p.project ? p.project.name : ''), p.project) +
      '<div class="text-xs text-slate-500">' + e(p.account_label || PROVIDER_LABEL[p.provider] || p.provider) + ' · ' + e(p.model) + ' · ' + (p.source === 'auto' ? 'اقتراح تلقائي بعد السكون' : 'طلب يدوي') + '</div>',
      '<button id="pApply" class="btn text-slate-950" style="background:' + ORANGE + '">اعتماد المحدَّد</button><button id="pDismiss" class="btn bg-slate-800 hover:bg-slate-700">تجاهل</button>', m => {
        const q = id => m.querySelector('#' + id);
        ['global', 'project'].forEach(k => { if (q('pt_' + k)) q('pt_' + k).value = p[k].after; });
        m.querySelectorAll('.pEditT').forEach(b => b.onclick = () => q('pt_' + b.dataset.k).classList.toggle('hidden'));
        q('pApply').onclick = async () => {
          const body = {};
          if (p.global) { body.apply_global = q('pa_global').checked; body.global_memory = q('pt_global').value; }
          if (p.project) { body.apply_project = q('pa_project').checked; body.project_memory = q('pt_project').value; }
          try { const r = await api('POST', '/api/chat/memory/proposals/' + p.id + '/apply', body); toast('حُدّثت الذاكرة: ' + (r.applied.join('، ') || 'لا شيء'), 'ok'); closeModal(); refreshProposals(); }
          catch (err) { toast(err.message, 'err'); }
        };
        q('pDismiss').onclick = async () => {
          try { await api('POST', '/api/chat/memory/proposals/' + p.id + '/dismiss'); toast('تُجوهل الاقتراح', 'info'); closeModal(); refreshProposals(); } catch (err) { toast(err.message, 'err'); }
        };
      }, true);
  }
  el('chExtract').onclick = async () => {
    if (!C.conv) return;
    const b = el('chExtract'), label = b.textContent;
    b.disabled = true; b.textContent = '🧠 يستخرج…';
    try {
      const r = await api('POST', '/api/chat/conversations/' + encodeURIComponent(C.conv.uuid) + '/memory/extract', { provider: C.provider, account: C.account, model: isClaude(C.provider) ? undefined : currentModel() });
      if (r.status === 'empty') toast('لا قرارات أو معلومات جديدة تستحق الحفظ في هذه المحادثة', 'info');
      else { await refreshProposals(); reviewProposal(r); }
    } catch (err) { toast(err.message, 'err'); }
    finally { b.disabled = false; b.textContent = label; }
  };

  // ── فتح وإغلاق ───────────────────────────────────────────────────────────────
  async function refreshCfg() { C.cfg = await api('GET', '/api/chat/config'); return C.cfg; }
  el('chSearch').oninput = ev => { clearTimeout(C.st); C.st = setTimeout(() => { C.q = ev.target.value.trim(); loadList(); }, 220); };
  const paintScope = () => root.querySelectorAll('.chSc').forEach(b => b.classList.toggle('on', b.dataset.sc === C.scope));
  root.querySelectorAll('.chSc').forEach(b => b.onclick = () => { C.scope = b.dataset.sc; paintScope(); loadList(); });
  el('chNew').onclick = () => newChat();
  // المبدّل العلوي: محادثة · الأرشيف · المشاريع (التنقل نفسه في كل اللوحات عبر NawaNav إن وُجد)
  const nav = v => { if (window.NawaNav) window.NawaNav.go(v); else if (v === 'chat') open(); else { close(); if (v === 'archive' && window.HubArchive) window.HubArchive.open(); } };
  el('chClose').onclick = () => nav('projects');
  el('chNavArchive').onclick = () => nav('archive');
  // مساحة الكود (المواصفة 004) صفحة مستقلة على ‎/ide/‎؛ تُفتح على مجلد المحادثة الحالي إن كان من جذورها
  el('chNavIde').onclick = () => { const r = (C.ws || {}).root; window.location.assign('/ide/' + (r ? '?root=' + encodeURIComponent(r) : '')); };
  // طيّ العمودين وتبديل السمة والاتجاه — كلها تُحفظ
  root.classList.toggle('noSide', LS.get('nawa.side.off', '0') === '1');
  root.classList.toggle('noSide2', LS.get('nawa.side2.off', window.innerWidth < 1180 ? '1' : '0') === '1');
  el('chSideBtn').onclick = () => LS.set('nawa.side.off', root.classList.toggle('noSide') ? '1' : '0');
  el('chSide2Btn').onclick = () => LS.set('nawa.side2.off', root.classList.toggle('noSide2') ? '1' : '0');
  el('chThemeBtn').onclick = () => window.NawaTheme && window.NawaTheme.toggle();
  el('chDirBtn').onclick = () => { root.dir = root.dir === 'ltr' ? 'rtl' : 'ltr'; LS.set('nawa.dir', root.dir); };
  document.addEventListener('keydown', ev => {
    if (!C.open || ev.key !== 'Escape') return;
    if (!el('chModal').classList.contains('hidden')) closeModal();
  });
  function close() { C.open = false; root.classList.add('hidden'); }
  async function open(uuid) {
    C.open = true; root.classList.remove('hidden');
    if (window.HubArchive) { try { window.HubArchive.close(); } catch (err) { /* */ } }
    try { await refreshCfg(); await loadProjects(); } catch (err) { toast('المحادثة غير متاحة (' + err.message + '). إن كانت اللوحة تعمل منذ قبل التحديث فأعد تشغيلها.', 'err'); return; }
    paintScope(); refreshProposals(); refreshUsage();
    if (uuid) await openConv(uuid);
    else if (!C.conv) newChat();
    else loadList();
  }
  setInterval(() => { if (C.open) refreshProposals(); }, 60000);
  const btn = document.getElementById('btnChat');
  if (btn) btn.onclick = () => open();
  // الجسر إلى agent.js و speckit.js و context.js: يقرآن الحالة ويطلبان الأفعال من هنا، ولا يلمسان DOM المحادثة مباشرة
  const EXT = () => [window.HubAgent, window.HubSpecKit, window.HubContext, window.HubConnectors, window.HubSync].filter(Boolean);
  function notify(name, a, b) { EXT().forEach(x => { try { if (x[name]) x[name](a, b); } catch (err) { console.error(err); } }); }
  const bridge = { root, el, api, toast, e, modal, closeModal, udiff: udiffHtml, pick: pickMode, state: () => C, openConv, refreshCfg, paintTools,
    turn: () => ({ provider: C.provider, account: C.account, model: currentModel(), effort: el('chEffort').value, env: (C.ws || {}).env, project: el('chProject').value }) };
  notify('init', bridge);
  // رابط عميق من مساحة الكود (‎/?compose=<نص>‎): يضع النص في مربع الرسالة — مثل إشارة ‎@terminal‎ — ولا يرسله
  function compose(text) {
    const t = String(text || '').slice(0, 2000);
    if (!t) return;
    input.value = input.value ? input.value.replace(/\s*$/, ' ') + t : t;
    input.dispatchEvent(new Event('input', { bubbles: true }));
    input.focus();
  }
  window.HubChat = { open, close, compose, isOpen: () => C.open };
})();
