// Tabs and the editor stage. One Monaco editor instance serves every file tab: switching tabs swaps the model and
// restores its view state, so undo history, scroll and cursor survive.
import { useEffect, useRef, useState } from 'react';
import { useT } from '../i18n';
import { setState, useStore, type Tab } from '../app/store';
import { Busy, Empty, Icon } from '../app/ui';
import { bufferOf, load, requestClose, save } from './buffers';
import { DiffView } from './Diff';
import { InlineEdit, linesOf, type InlineTarget } from './InlineEdit';
import { applyTheme, BASE_OPTIONS, monaco } from './monaco';

type Phase = { kind: 'idle' | 'loading' | 'ready' } | { kind: 'blocked'; reason: 'large' | 'binary' | 'encoding' } | { kind: 'error'; message: string };

function TabBar({ tabs, active }: { tabs: Tab[]; active: string | null }) {
  const t = useT();
  const current = useRef<HTMLDivElement>(null);
  useEffect(() => {
    current.current?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  }, [active]);
  if (!tabs.length) return null;
  return (
    <div className="tabs" role="tablist">
      {tabs.map((tab) => (
        <div
          key={tab.id}
          ref={tab.id === active ? current : undefined}
          role="tab"
          tabIndex={0}
          aria-selected={tab.id === active}
          className={'tab' + (tab.id === active ? ' on' : '')}
          title={tab.path}
          onClick={() => setState({ active: tab.id })}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') setState({ active: tab.id });
          }}
          onAuxClick={(e) => {
            if (e.button === 1) void requestClose(tab);
          }}
        >
          <Icon name={tab.kind === 'diff' ? 'split' : 'file'} small />
          <span className="clip ltr">{tab.title}</span>
          <button
            type="button"
            className={'x' + (tab.dirty ? '' : ' clean')}
            title={tab.dirty ? t('editor.unsaved') : t('editor.close')}
            aria-label={t('editor.close')}
            onClick={(e) => {
              e.stopPropagation();
              void requestClose(tab);
            }}
          >
            {tab.dirty ? <span className="dirty" /> : null}
            <span className="cross">
              <Icon name="close" small />
            </span>
          </button>
        </div>
      ))}
    </div>
  );
}

function FileStage({ tab }: { tab: Tab | null }) {
  const t = useT();
  const host = useRef<HTMLDivElement>(null);
  const editor = useRef<monaco.editor.IStandaloneCodeEditor | null>(null);
  const shown = useRef<string | null>(null);
  const [phase, setPhase] = useState<Phase>({ kind: 'idle' });
  const [attempt, setAttempt] = useState(0);
  const [inline, setInline] = useState<InlineTarget | null>(null);
  const reveal = useStore((s) => s.reveal);
  const id = tab?.id ?? null;
  const current = useRef<Tab | null>(tab);
  current.current = tab;

  const stash = () => {
    const b = shown.current ? bufferOf(shown.current) : undefined;
    if (b && editor.current) b.view = editor.current.saveViewState();
  };
  const publish = () => {
    const ed = editor.current;
    const model = ed?.getModel();
    const at = ed?.getPosition();
    setState({ cursor: model && at ? { line: at.lineNumber, col: at.column, language: model.getLanguageId(), eol: model.getEOL() === '\n' ? 'LF' : 'CRLF' } : null });
  };

  useEffect(() => {
    const ed = monaco.editor.create(host.current as HTMLDivElement, { ...BASE_OPTIONS, model: null });
    editor.current = ed;
    ed.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyS, () => {
      if (shown.current) void save(shown.current);
    });
    // Ctrl+K: inline edit of the selected lines (the line under the cursor when nothing is selected)
    ed.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyK, () => {
      const lines = linesOf(ed);
      const open = current.current;
      if (lines && open && shown.current === open.id) setInline((now) => now ?? { tab: open, ...lines, nonce: Date.now() });
    });
    const sub = ed.onDidChangeCursorPosition(publish);
    return () => {
      stash();
      sub.dispose();
      ed.dispose();
      editor.current = null;
      shown.current = null;
      setState({ cursor: null });
    };
  }, []);

  useEffect(() => {
    const ed = editor.current;
    if (!ed) return;
    stash();
    shown.current = null;
    setInline(null); // a proposal belongs to the tab it was asked in
    if (!tab) {
      ed.setModel(null);
      setPhase({ kind: 'idle' });
      publish();
      return;
    }
    let live = true;
    if (!bufferOf(tab.id)) setPhase({ kind: 'loading' });
    void load(tab).then((r) => {
      if (!live) return;
      if ('buffer' in r) {
        ed.setModel(r.buffer.model);
        if (r.buffer.view) ed.restoreViewState(r.buffer.view);
        shown.current = tab.id;
        setPhase({ kind: 'ready' });
        ed.focus();
        publish();
      } else {
        ed.setModel(null);
        publish();
        setPhase('blocked' in r ? { kind: 'blocked', reason: r.blocked } : { kind: 'error', message: r.error });
      }
    });
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, attempt]);

  // "open at line": from a search hit or a deep link
  useEffect(() => {
    const ed = editor.current;
    if (!ed || !reveal || phase.kind !== 'ready' || reveal.tab !== shown.current) return;
    const line = Math.min(reveal.line, ed.getModel()?.getLineCount() ?? reveal.line);
    ed.setPosition({ lineNumber: line, column: reveal.col ?? 1 });
    ed.revealLineInCenter(line);
    ed.focus();
  }, [reveal, phase.kind]);

  const hidden = !tab || phase.kind !== 'ready';
  return (
    <>
      <div className="code-host" ref={host} style={{ visibility: hidden ? 'hidden' : 'visible' }} />
      {inline && editor.current && tab && inline.tab.id === tab.id && phase.kind === 'ready' ? (
        <InlineEdit key={inline.nonce} editor={editor.current} target={inline} onClose={() => setInline(null)} />
      ) : null}
      {tab && phase.kind === 'loading' ? <Busy text={t('editor.loading')} /> : null}
      {tab && phase.kind === 'blocked' ? <Empty title={tab.title}><p>{t(`editor.${phase.reason}`)}</p></Empty> : null}
      {tab && phase.kind === 'error' ? (
        <Empty title={tab.title}>
          <p>{phase.message}</p>
          <button type="button" className="btn" onClick={() => setAttempt((n) => n + 1)}>
            {t('app.retry')}
          </button>
        </Empty>
      ) : null}
    </>
  );
}

export default function EditorArea() {
  const tabs = useStore((s) => s.tabs);
  const active = useStore((s) => s.active);
  const theme = useStore((s) => s.prefs.theme);
  const tab = tabs.find((x) => x.id === active) ?? null;

  useEffect(() => applyTheme(theme), [theme]);

  // Ctrl+S anywhere in the page saves the active file (the editor has its own binding for when it holds focus)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.shiftKey || e.key.toLowerCase() !== 's') return;
      e.preventDefault();
      if (tab?.kind === 'file') void save(tab.id);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [tab?.id, tab?.kind]);

  return (
    <>
      <TabBar tabs={tabs} active={active} />
      <div className="stage">
        <FileStage tab={tab?.kind === 'file' ? tab : null} />
        {tab?.kind === 'diff' ? <DiffView key={tab.id} tab={tab} /> : null}
      </div>
    </>
  );
}
