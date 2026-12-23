// The diff editor. A tab names where its two sides come from; `sidesOf` fetches them.
//   git         — index ↔ working tree, or HEAD ↔ index for a staged change
//   checkpoint  — the file as an agent checkpoint (spec 002) saved it ↔ the file now
//   conflict    — the disk copy next to the open buffer (the buffer stays editable, so a merge by hand is possible)
import { useEffect, useRef, useState } from 'react';
import { ApiError } from '../api/client';
import * as ws from '../api/workspace';
import { useT, type Key } from '../i18n';
import { useStore, type Tab } from '../app/store';
import { Busy, Empty, IconButton } from '../app/ui';
import { conflicts } from './buffers';
import { applyTheme, BASE_OPTIONS, monaco, uriOf } from './monaco';

export interface Sides {
  original: string;
  modified: string | monaco.editor.ITextModel; // a live model is borrowed, never disposed here
  labels: [Key, Key];
  editable?: boolean;
}
export type SidesResult = Sides | { note: Key } | { message: string };

export async function sidesOf(tab: Tab): Promise<SidesResult> {
  if (tab.source === 'conflict') {
    const c = conflicts.get(tab.id);
    if (!c) return { note: 'diff.same' };
    return { original: c.disk, modified: c.mine, labels: ['conflict.disk', 'conflict.mine'], editable: true };
  }
  if (tab.source === 'checkpoint' && tab.checkpoint) {
    const file = (await ws.checkpointDiff(tab.checkpoint, tab.path, true)).files[0];
    if (!file) return { note: 'diff.same' };
    if (file.reason) return { message: file.reason };
    if (file.binary) return { note: 'diff.binary' };
    if (file.large) return { note: 'diff.large' };
    return { original: file.old ?? '', modified: file.new ?? '', labels: ['diff.side.checkpoint', 'diff.side.now'] };
  }
  const d = await ws.gitDiff(tab.root, tab.path, !!tab.staged);
  const skipped = d.old.skipped ?? d.new.skipped;
  if (skipped) return { note: `diff.${skipped}` };
  return { original: d.old.content, modified: d.new.content, labels: tab.staged ? ['diff.side.head', 'diff.side.index'] : ['diff.side.index', 'diff.side.worktree'] };
}

let seq = 0;

export function DiffView({ tab }: { tab: Tab }) {
  const t = useT();
  const host = useRef<HTMLDivElement>(null);
  const editor = useRef<monaco.editor.IStandaloneDiffEditor | null>(null);
  const theme = useStore((s) => s.prefs.theme);
  const tick = useStore((s) => (tab.source === 'conflict' ? 0 : s.gitTick)); // Git and checkpoint diffs follow the working tree
  const [inline, setInline] = useState(false);
  const [phase, setPhase] = useState<{ kind: 'loading' | 'ready' | 'same' } | { kind: 'note'; text: string } | { kind: 'error'; message: string }>({ kind: 'loading' });
  const [labels, setLabels] = useState<[Key, Key] | null>(null);

  useEffect(() => applyTheme(theme), [theme]);

  useEffect(() => {
    let live = true;
    const owned: monaco.editor.ITextModel[] = [];
    void sidesOf(tab)
      .then((sides) => {
        if (!live) return;
        if (!('original' in sides)) {
          setPhase({ kind: 'note', text: 'note' in sides ? t(sides.note) : sides.message });
          return;
        }
        const n = ++seq;
        const make = (text: string, side: string) => {
          const model = monaco.editor.createModel(text, undefined, uriOf(tab.root, tab.path, `diff-${side}-${n}`));
          owned.push(model);
          return model;
        };
        const original = make(sides.original, 'a');
        const modified = typeof sides.modified === 'string' ? make(sides.modified, 'b') : sides.modified;
        const ed =
          editor.current ??
          monaco.editor.createDiffEditor(host.current as HTMLDivElement, {
            ...BASE_OPTIONS,
            readOnly: !sides.editable,
            originalEditable: false,
            renderSideBySide: !inline,
            useInlineViewWhenSpaceIsLimited: true,
            ignoreTrimWhitespace: false,
            renderGutterMenu: false,
          });
        editor.current = ed;
        const view = ed.saveViewState();
        ed.setModel({ original, modified });
        if (view) ed.restoreViewState(view);
        setLabels(sides.labels);
        setPhase({ kind: original.getValue() === modified.getValue() ? 'same' : 'ready' });
      })
      .catch((e: unknown) => {
        if (live) setPhase({ kind: 'error', message: e instanceof ApiError && e.status ? e.message : t('app.offline') });
      });
    return () => {
      live = false;
      editor.current?.setModel(null);
      owned.forEach((m) => m.dispose());
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab.id, tick]);

  useEffect(
    () => () => {
      editor.current?.dispose();
      editor.current = null;
    },
    [],
  );

  useEffect(() => {
    editor.current?.updateOptions({ renderSideBySide: !inline });
  }, [inline]);

  const shown = phase.kind === 'ready' || phase.kind === 'same';
  return (
    <div className="fill" style={{ display: 'flex', flexDirection: 'column' }}>
      <div className="drawer-head">
        <span className="muted mono ltr clip">{tab.path}</span>
        <span className="grow" />
        {labels ? (
          <span className="faint ltr">
            <bdi>{t(labels[0])}</bdi> ↔ <bdi>{t(labels[1])}</bdi>
          </span>
        ) : null}
        {phase.kind === 'same' ? <span className="pill">{t('diff.same')}</span> : null}
        <IconButton icon="split" small label={t('diff.inline')} on={!inline} onClick={() => setInline((v) => !v)} />
      </div>
      <div className="stage">
        <div className="code-host" ref={host} style={{ visibility: shown ? 'visible' : 'hidden' }} />
        {phase.kind === 'loading' ? <Busy text={t('diff.loading')} /> : null}
        {phase.kind === 'note' ? <Empty title={tab.title}><p>{phase.text}</p></Empty> : null}
        {phase.kind === 'error' ? <Empty title={tab.title}><p>{phase.message}</p></Empty> : null}
      </div>
    </div>
  );
}
