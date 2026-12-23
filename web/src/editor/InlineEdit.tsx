// Ctrl+K: the owner selects lines, writes a short instruction, and the selected account proposes a replacement.
// The proposal streams into the editor as an inline diff (lines that go are tinted, lines that arrive sit in view
// zones under them). Nothing is written until "Accept": the hub then takes a checkpoint and writes the file itself;
// "Reject" removes the preview and the file stays exactly as it was.
import { useEffect, useRef, useState } from 'react';
import { ApiError } from '../api/client';
import * as ws from '../api/workspace';
import { useT } from '../i18n';
import { bumpGit, toast, type Tab } from '../app/store';
import { Icon } from '../app/ui';
import { adopt, bufferOf, save } from './buffers';
import { monaco } from './monaco';

type Editor = monaco.editor.IStandaloneCodeEditor;
export interface InlineTarget { tab: Tab; start: number; end: number; nonce: number }
type Phase = 'ask' | 'streaming' | 'ready' | 'applying';

const ACCOUNT_KEY = 'nawa.ide.inlineAccount';
const DIFF_CELLS = 400_000; // above this the preview stays a plain block instead of computing a line diff

/** The whole lines a selection covers. A selection that stops at the start of a line does not include that line. */
export function linesOf(ed: Editor): { start: number; end: number } | null {
  const sel = ed.getSelection();
  if (!sel || !ed.getModel()) return null;
  const end = sel.endLineNumber > sel.startLineNumber && sel.endColumn === 1 ? sel.endLineNumber - 1 : sel.endLineNumber;
  return { start: sel.startLineNumber, end };
}

export interface Hunks { removed: number[]; added: { after: number; lines: string[] }[] }

/** Line diff (longest common subsequence): which old lines go, and which new lines arrive after which old line. */
export function lineDiff(old: string[], next: string[]): Hunks {
  const n = old.length;
  const m = next.length;
  if (n * m > DIFF_CELLS) return { removed: old.map((_, i) => i), added: m ? [{ after: n, lines: next }] : [] };
  const w = m + 1;
  const lcs = new Uint16Array((n + 1) * w);
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) lcs[i * w + j] = old[i] === next[j] ? lcs[(i + 1) * w + j + 1] + 1 : Math.max(lcs[(i + 1) * w + j], lcs[i * w + j + 1]);
  }
  const out: Hunks = { removed: [], added: [] };
  const add = (after: number, line: string) => {
    const last = out.added[out.added.length - 1];
    if (last && last.after === after) last.lines.push(line);
    else out.added.push({ after, lines: [line] });
  };
  let i = 0;
  let j = 0;
  while (i < n || j < m) {
    if (i < n && j < m && old[i] === next[j]) {
      i++;
      j++;
    } else if (i < n && (j >= m || lcs[(i + 1) * w + j] >= lcs[i * w + j + 1])) {
      out.removed.push(i++);
    } else {
      add(i, next[j++]);
    }
  }
  return out;
}

/** The preview inside the editor: decorations on the lines that go, view zones for the lines that arrive. */
class Preview {
  private marks: monaco.editor.IEditorDecorationsCollection;
  private zones: string[] = [];

  constructor(private ed: Editor, private start: number, private end: number) {
    this.marks = ed.createDecorationsCollection();
  }

  private old(): string[] {
    return this.ed.getModel()?.getLinesContent().slice(this.start - 1, this.end) ?? [];
  }

  /** While the reply streams: the whole selection is marked, the text so far sits under it. */
  stream(text: string): void {
    const old = this.old();
    this.paint({ removed: old.map((_, i) => i), added: [{ after: old.length, lines: text.split('\n') }] });
  }

  /** When the reply is complete: only the lines that really differ. */
  settle(text: string): void {
    this.paint(lineDiff(this.old(), text.split('\n')));
  }

  private paint(h: Hunks): void {
    const ed = this.ed;
    this.marks.set(
      h.removed.map((i) => ({
        range: new monaco.Range(this.start + i, 1, this.start + i, 1),
        options: { isWholeLine: true, className: 'ik-del', linesDecorationsClassName: 'ik-del-bar' },
      })),
    );
    ed.changeViewZones((acc) => {
      this.zones.forEach((id) => acc.removeZone(id));
      this.zones = h.added.map((run) => {
        const dom = document.createElement('div');
        dom.className = 'ik-add';
        dom.dir = 'ltr';
        ed.applyFontInfo(dom);
        for (const line of run.lines) {
          const row = document.createElement('div');
          row.textContent = line || '\u00a0';
          dom.appendChild(row);
        }
        return acc.addZone({ afterLineNumber: this.start - 1 + run.after, heightInLines: run.lines.length, domNode: dom });
      });
    });
  }

  clear(): void {
    this.marks.clear();
    this.ed.changeViewZones((acc) => this.zones.forEach((id) => acc.removeZone(id)));
    this.zones = [];
  }
}

export function InlineEdit({ editor, target, onClose }: { editor: Editor; target: InlineTarget; onClose: () => void }) {
  const t = useT();
  const { tab, start, end } = target;
  const [phase, setPhase] = useState<Phase>('ask');
  const [instruction, setInstruction] = useState('');
  const [error, setError] = useState('');
  const [via, setVia] = useState('');
  const [accounts, setAccounts] = useState<ws.Account[]>([]);
  const [account, setAccount] = useState(() => localStorage.getItem(ACCOUNT_KEY) || '');
  const box = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const accept = useRef<HTMLButtonElement>(null);
  const preview = useRef<Preview | null>(null);
  const abort = useRef<AbortController | null>(null);
  const proposal = useRef<ws.InlineDone | null>(null);

  // the editor is read-only while the box is open, so the selected lines cannot move under the preview
  useEffect(() => {
    const p = new Preview(editor, start, end);
    preview.current = p;
    editor.updateOptions({ readOnly: true });
    editor.revealLinesInCenterIfOutsideViewport(start, end);
    p.stream('');
    input.current?.focus();
    return () => {
      abort.current?.abort();
      p.clear();
      editor.updateOptions({ readOnly: false });
    };
  }, [editor, start, end]);

  // the box sits in a view zone of its own height just above the selection, so it never covers the lines it is about
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    let id = '';
    el.style.left = `${editor.getLayoutInfo().contentLeft}px`; // the editor itself is always left-to-right
    const zone: monaco.editor.IViewZone = {
      afterLineNumber: start - 1,
      heightInPx: el.offsetHeight + 14,
      domNode: document.createElement('div'),
      onDomNodeTop: (top) => {
        el.style.top = `${top + 7}px`;
      },
    };
    editor.changeViewZones((acc) => {
      id = acc.addZone(zone);
    });
    const watch = new ResizeObserver(() => {
      zone.heightInPx = el.offsetHeight + 14;
      editor.changeViewZones((acc) => acc.layoutZone(id));
    });
    watch.observe(el);
    return () => {
      watch.disconnect();
      editor.changeViewZones((acc) => acc.removeZone(id));
    };
  }, [editor, start]);

  useEffect(() => {
    let live = true;
    ws.accounts().then(
      (r) => live && setAccounts(r.accounts.filter((a) => a.enabled && a.ready)),
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, []);

  useEffect(() => {
    if (phase === 'ready') accept.current?.focus();
  }, [phase]);

  const close = () => {
    onClose();
    editor.focus();
  };

  const propose = async () => {
    const text = instruction.trim();
    if (!text || phase === 'streaming' || phase === 'applying') return;
    setError('');
    if (tab.dirty && !(await save(tab.id))) return setError(t('inline.saveFirst'));
    const b = bufferOf(tab.id);
    if (!b) return;
    abort.current?.abort();
    const ctl = new AbortController();
    abort.current = ctl;
    proposal.current = null;
    let got = '';
    setPhase('streaming');
    preview.current?.stream('');
    try {
      await ws.inlinePropose(
        { root: tab.root, path: tab.path, expect_sha: b.sha, start_line: start, end_line: end, instruction: text, account: account || undefined },
        {
          start: (d: ws.InlineStart) => setVia(`${d.account_label} · ${d.model}`),
          delta: (d: { text: string }) => {
            got += d.text;
            preview.current?.stream(got);
          },
          done: (d: ws.InlineDone) => {
            proposal.current = d;
            preview.current?.settle(d.replacement);
            setPhase('ready');
          },
          error: (d: { message: string }) => {
            preview.current?.stream('');
            setError(d.message);
            setPhase('ask');
          },
        },
        ctl.signal,
      );
      if (!proposal.current && !ctl.signal.aborted) setPhase((p) => (p === 'streaming' ? 'ask' : p));
    } catch (e) {
      if (ctl.signal.aborted) return;
      preview.current?.stream('');
      setError(e instanceof ApiError && e.status ? e.message : t('app.offline'));
      setPhase('ask');
    }
  };

  const apply = async () => {
    const p = proposal.current;
    if (!p || phase !== 'ready') return;
    setPhase('applying');
    try {
      const done = await ws.inlineApply({ root: tab.root, path: tab.path, expect_sha: p.sha, start_line: p.start_line, end_line: p.end_line, replacement: p.replacement, instruction: instruction.trim() });
      preview.current?.clear();
      editor.updateOptions({ readOnly: false });
      adopt(tab.id, done.content, done.sha, done.start_line);
      bumpGit();
      toast('ok', t('inline.applied', { id: done.checkpoint_id }));
      close();
    } catch (e) {
      setError(e instanceof ApiError && e.status ? e.message : t('app.offline'));
      setPhase('ready');
    }
  };

  const busy = phase === 'streaming' || phase === 'applying';
  return (
    <div
      ref={box}
      className="ik"
      role="dialog"
      aria-label={t('inline.title')}
      onKeyDown={(e) => {
        if (e.key === 'Escape') {
          e.preventDefault();
          close();
        }
      }}
    >
      <div className="ik-row">
        <Icon name="edit" small />
        <input
          ref={input}
          className="field"
          dir="auto"
          value={instruction}
          maxLength={2000}
          placeholder={t('inline.placeholder')}
          disabled={phase === 'applying'}
          onChange={(e) => setInstruction(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault();
              void propose();
            }
          }}
        />
        <span className="ik-lines ltr">{start === end ? `L${start}` : `L${start}–${end}`}</span>
      </div>
      {error ? <div className="ik-err">{error}</div> : null}
      <div className="ik-row">
        <select
          className="field ik-acc"
          value={account}
          disabled={busy}
          aria-label={t('inline.account')}
          onChange={(e) => {
            setAccount(e.target.value);
            if (e.target.value) localStorage.setItem(ACCOUNT_KEY, e.target.value);
            else localStorage.removeItem(ACCOUNT_KEY);
          }}
        >
          <option value="">{t('inline.account.default')}</option>
          {accounts.map((a) => (
            <option key={a.ref} value={a.ref}>
              {a.label}
            </option>
          ))}
        </select>
        <span className="ik-via clip">{phase === 'streaming' ? t('inline.streaming') : phase === 'applying' ? t('inline.applying') : via}</span>
        <span className="grow" />
        {phase === 'ready' || phase === 'applying' ? (
          <>
            <button type="button" className="btn" disabled={busy} onClick={() => void propose()}>
              {t('inline.retry')}
            </button>
            <button type="button" className="btn" disabled={phase === 'applying'} onClick={close}>
              {t('inline.reject')}
            </button>
            <button type="button" className="btn primary" ref={accept} disabled={phase === 'applying'} onClick={() => void apply()}>
              {t('inline.accept')}
            </button>
          </>
        ) : (
          <>
            <button type="button" className="btn" onClick={close}>
              {phase === 'streaming' ? t('inline.stop') : t('app.cancel')}
            </button>
            <button type="button" className="btn primary" disabled={busy || !instruction.trim()} onClick={() => void propose()}>
              {t('inline.send')}
            </button>
          </>
        )}
      </div>
    </div>
  );
}
