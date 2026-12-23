// Git panel: status groups, stage / unstage, discard behind a confirmation, commit with a message, recent history,
// and the agent's checkpoints (spec 002). Every action here is one the owner clicked; nothing touches the network.
import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { ApiError } from '../api/client';
import * as ws from '../api/workspace';
import { useT, type Key } from '../i18n';
import type { RegionProps } from '../app/registry';
import { ask, bumpTree, openDiff, openFile, setState, toast, useStore } from '../app/store';
import { Busy, Icon, IconButton } from '../app/ui';

type GroupId = 'conflicted' | 'staged' | 'unstaged' | 'untracked';
const GROUPS: { id: GroupId; title: Key }[] = [
  { id: 'conflicted', title: 'git.conflicted' },
  { id: 'staged', title: 'git.staged' },
  { id: 'unstaged', title: 'git.changes' },
  { id: 'untracked', title: 'git.untracked' },
];

const nameOf = (path: string) => path.split('/').pop() || path;
const dirOf = (path: string) => (path.includes('/') ? path.slice(0, path.lastIndexOf('/')) : '');
const message = (e: unknown, fallback: string) => (e instanceof ApiError && e.status ? e.message : fallback);

function Section({ title, count, children, actions, startOpen = true }: { title: string; count?: number; children: ReactNode; actions?: ReactNode; startOpen?: boolean }) {
  const [open, setOpen] = useState(startOpen);
  return (
    <section>
      <div className="group" role="button" tabIndex={0} aria-expanded={open} style={{ cursor: 'pointer' }} onClick={() => setOpen((v) => !v)} onKeyDown={(e) => e.key === 'Enter' && setOpen((v) => !v)}>
        <svg className={'twist' + (open ? ' open' : '')} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="m9 6 6 6-6 6" />
        </svg>
        <span>{title}</span>
        {count !== undefined ? <span className="count">{count}</span> : null}
        <span className="acts">{actions}</span>
      </div>
      {open ? children : null}
    </section>
  );
}

function Checkpoints({ root }: { root: string }) {
  const t = useT();
  const tick = useStore((s) => s.gitTick);
  const [items, setItems] = useState<ws.Checkpoint[] | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [files, setFiles] = useState<Record<string, ws.CheckpointFile[]>>({});

  useEffect(() => {
    let live = true;
    ws.checkpoints(root)
      .then((r) => live && setItems(r.items))
      .catch(() => live && setItems([]));
    return () => {
      live = false;
    };
  }, [root, tick]);

  const expand = (id: string) => {
    setOpen(open === id ? null : id);
    if (open !== id)
      ws.checkpointDiff(id)
        .then((r) => setFiles((m) => ({ ...m, [id]: r.files })))
        .catch((e) => toast('err', message(e, t('app.error'))));
  };

  if (!items) return <Busy text={t('app.loading')} />;
  if (!items.length) return <div className="pad faint">{t('git.checkpoints.none')}</div>;
  return (
    <>
      {items.map((cp) => (
        <div key={cp.id}>
          <div className="row" role="button" tabIndex={0} title={`${cp.id} · ${t('git.checkpoint.files', { n: cp.files })}`} style={{ paddingInlineStart: 22 }} onClick={() => expand(cp.id)} onKeyDown={(e) => e.key === 'Enter' && expand(cp.id)}>
            <Icon name="history" small />
            <span className="name">{cp.label || cp.kind}</span>
            <span className="tail mono ltr">{(cp.created_at || '').replace('T', ' ').slice(5, 16)}</span>
          </div>
          {open === cp.id
            ? (files[cp.id] ?? []).map((f) => (
                <div
                  key={f.path}
                  className={'row' + (f.status === 'unchanged' ? ' dim' : '')}
                  role="button"
                  tabIndex={0}
                  title={f.reason || f.path}
                  style={{ paddingInlineStart: 40 }}
                  onClick={() => openDiff({ root, path: f.path, source: 'checkpoint', checkpoint: cp.id, title: t('diff.checkpoint', { name: nameOf(f.path) }) })}
                  onKeyDown={(e) => e.key === 'Enter' && (e.currentTarget as HTMLElement).click()}
                >
                  <span className="name ltr">{f.path}</span>
                  <span className="tail mono ltr">{f.plus || f.minus ? `+${f.plus} −${f.minus}` : ''}</span>
                </div>
              ))
            : null}
          {open === cp.id && !files[cp.id] ? <div className="row dim" style={{ paddingInlineStart: 40 }}><span className="spin" /></div> : null}
        </div>
      ))}
    </>
  );
}

export default function Git({ root }: RegionProps) {
  const t = useT();
  const tick = useStore((s) => s.gitTick);
  const [status, setStatus] = useState<ws.GitStatus | null>(null);
  const [error, setError] = useState('');
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [log, setLog] = useState<ws.Commit[]>([]);

  const take = useCallback((s: ws.GitStatus) => {
    setStatus(s);
    setError('');
    setState({ branch: s.repo ? (s.detached ? '(detached)' : s.branch ?? null) : null });
  }, []);

  useEffect(() => {
    let live = true;
    ws.gitStatus(root)
      .then((s) => live && take(s))
      .catch((e) => live && setError(message(e, t('app.offline'))));
    ws.gitLog(root, 30)
      .then((r) => live && setLog(r.commits))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [root, tick, take, t]);

  /** Run one Git action; `disk` says the working tree changed, so the tree and open diffs refresh too. */
  const act = async (fn: () => Promise<ws.GitStatus>, disk = false): Promise<ws.GitStatus | null> => {
    setBusy(true);
    try {
      const s = await fn();
      take(s);
      if (s.skipped?.length) toast('info', t('git.skipped', { n: s.skipped.length }));
      if (disk) bumpTree();
      else setState((st) => ({ gitTick: st.gitTick + 1 }));
      return s;
    } catch (e) {
      toast('err', message(e, t('app.error')));
      return null;
    } finally {
      setBusy(false);
    }
  };

  const discard = async (change: ws.Change, untracked: boolean) => {
    const name = nameOf(change.path);
    const sure = await ask({
      title: untracked ? t('git.discard.untracked', { name }) : t('git.discard.ask', { name }),
      body: untracked ? t('tree.delete.body') : t('git.discard.body'),
      confirm: { label: untracked ? t('tree.delete') : t('git.discard.confirm'), danger: true },
    });
    if (sure !== null) await act(() => ws.gitDiscard(root, [change.path], { confirm: true, untracked }), true);
  };

  const commit = async () => {
    if (!status?.staged?.length) return toast('info', t('git.nothing'));
    const done = (await act(() => ws.gitCommit(root, text))) as (ws.GitStatus & { commit?: { short: string; subject: string } }) | null;
    if (done?.commit) {
      setText('');
      toast('ok', t('git.committed', { short: done.commit.short, subject: done.commit.subject }));
    }
  };

  const open = (group: GroupId, change: ws.Change) => {
    if (change.locked) return toast('info', t('git.locked'));
    if (group === 'untracked') return openFile(root, change.path);
    const staged = group === 'staged';
    openDiff({ root, path: change.path, source: 'git', staged, title: t(staged ? 'diff.staged' : 'diff.worktree', { name: nameOf(change.path) }) });
  };

  const head = (
    <div className="side-head">
      <span className="grow">{t('panel.git')}</span>
      {busy ? <span className="spin" /> : null}
      <IconButton icon="refresh" small label={t('app.refresh')} onClick={() => setState((s) => ({ gitTick: s.gitTick + 1 }))} />
    </div>
  );
  if (error) return <>{head}<div className="note err">{error}</div></>;
  if (!status) return <>{head}<Busy text={t('app.loading')} /></>;
  if (!status.repo) return <>{head}<div className="pad faint">{t('git.notRepo')}</div><Section title={t('git.checkpoints')} startOpen={false}><Checkpoints root={root} /></Section></>;

  const total = GROUPS.reduce((n, g) => n + (status[g.id]?.length ?? 0), 0);
  return (
    <>
      {head}
      <div className="pad stack">
        <div className="line muted">
          <Icon name="git" small />
          <span className="mono ltr clip">{status.detached ? t('status.detached') : status.branch}</span>
          {status.ahead ? <span className="pill">{t('git.ahead', { n: status.ahead })}</span> : null}
          {status.behind ? <span className="pill">{t('git.behind', { n: status.behind })}</span> : null}
        </div>
        <textarea
          className="field"
          dir="auto"
          rows={2}
          value={text}
          placeholder={t('git.message')}
          aria-label={t('git.message')}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) void commit();
          }}
          style={{ resize: 'vertical' }}
        />
        <button type="button" className="btn primary" disabled={busy || !text.trim() || !status.staged?.length} onClick={() => void commit()}>
          {t('git.commit')}
        </button>
      </div>
      <div className="side-body">
        {!total ? <div className="pad faint">{t('git.clean')}</div> : null}
        {status.truncated ? <div className="note">{t('tree.truncated')}</div> : null}
        {GROUPS.map((g) => {
          const list = status[g.id] ?? [];
          if (!list.length) return null;
          return (
            <Section
              key={g.id}
              title={t(g.title)}
              count={list.length}
              actions={
                g.id === 'staged' ? (
                  <IconButton icon="minus" small label={t('git.unstageAll')} disabled={busy} onClick={() => void act(() => ws.gitUnstage(root, null))} />
                ) : g.id === 'conflicted' ? null : (
                  <IconButton icon="plus" small label={t('git.stageAll')} disabled={busy} onClick={() => void act(() => ws.gitStage(root, list.filter((c) => !c.locked).map((c) => c.path)))} />
                )
              }
            >
              {list.map((c) => (
                <div
                  key={c.path}
                  className={'row' + (c.locked ? ' locked' : '')}
                  role="button"
                  tabIndex={0}
                  title={c.old_path ? `${c.old_path} → ${c.path}` : c.path}
                  style={{ paddingInlineStart: 22 }}
                  onClick={() => open(g.id, c)}
                  onKeyDown={(e) => e.key === 'Enter' && open(g.id, c)}
                >
                  {c.locked ? <Icon name="lock" small /> : null}
                  <span className="name ltr">{nameOf(c.path)}</span>
                  <span className="faint ltr clip grow" style={{ fontSize: 11.5 }}>{dirOf(c.path)}</span>
                  <span className="acts">
                    {g.id !== 'untracked' && g.id !== 'conflicted' && !c.locked ? <IconButton icon="file" small label={t('git.openFile')} onClick={() => openFile(root, c.path)} /> : null}
                    {g.id === 'unstaged' || g.id === 'untracked' ? (
                      <IconButton icon="undo" small label={t('git.discard')} disabled={busy || c.locked} onClick={() => void discard(c, g.id === 'untracked')} />
                    ) : null}
                    {g.id === 'staged' ? (
                      <IconButton icon="minus" small label={t('git.unstage')} disabled={busy} onClick={() => void act(() => ws.gitUnstage(root, [c.path]))} />
                    ) : (
                      <IconButton icon="plus" small label={t('git.stage')} disabled={busy || c.locked} onClick={() => void act(() => ws.gitStage(root, [c.path]))} />
                    )}
                  </span>
                  <span className={'badge ' + (g.id === 'untracked' ? 'U' : g.id === 'conflicted' ? 'C' : c.status.charAt(0))}>{g.id === 'untracked' ? 'U' : g.id === 'conflicted' ? '!' : c.status.charAt(0)}</span>
                </div>
              ))}
            </Section>
          );
        })}
        <Section title={t('git.history')} count={log.length} startOpen={false}>
          {log.map((c) => (
            <div key={c.id} className="row" style={{ paddingInlineStart: 22, cursor: 'default' }} title={`${c.author} · ${c.date}`}>
              <span className="mono ltr faint">{c.short}</span>
              <span className="name" dir="auto">{c.subject}</span>
            </div>
          ))}
        </Section>
        <Section title={t('git.checkpoints')} startOpen={false}>
          <Checkpoints root={root} />
        </Section>
      </div>
    </>
  );
}
