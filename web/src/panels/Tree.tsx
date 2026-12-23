// The file tree: one level per request, folders load when first opened. Blocked files (secrets, keys) are shown but
// cannot be opened; ignored and bulky folders are dimmed. Create, rename and delete go through explicit dialogs.
import { useCallback, useEffect, useRef, useState, type ReactElement } from 'react';
import { ApiError } from '../api/client';
import * as ws from '../api/workspace';
import { useT } from '../i18n';
import type { RegionProps } from '../app/registry';
import { ask, bumpTree, isDirty, openFile, pathChanged, toast, useStore } from '../app/store';
import { Busy, Icon, IconButton } from '../app/ui';

interface Level { entries: ws.Entry[]; truncated: boolean; error?: string }

const join = (dir: string, name: string) => (dir ? dir + '/' + name : name);
const parentOf = (path: string) => (path.includes('/') ? path.slice(0, path.lastIndexOf('/')) : '');
const nameOf = (path: string) => path.split('/').pop() || path;
const message = (e: unknown, fallback: string) => (e instanceof ApiError && e.status ? e.message : fallback);

export default function Tree({ root }: RegionProps) {
  const t = useT();
  const [levels, setLevels] = useState<Record<string, Level>>({});
  const [open, setOpen] = useState<Set<string>>(() => new Set(['']));
  const tick = useStore((s) => s.treeTick);
  const activePath = useStore((s) => {
    const tab = s.tabs.find((x) => x.id === s.active);
    return tab && tab.root === root ? tab.path : null;
  });
  const openRef = useRef(open);
  openRef.current = open;

  const loadDir = useCallback(
    async (dir: string) => {
      try {
        const r = await ws.tree(root, dir || '.');
        setLevels((m) => ({ ...m, [dir]: { entries: r.entries, truncated: r.truncated } }));
      } catch (e) {
        setLevels((m) => ({ ...m, [dir]: { entries: [], truncated: false, error: message(e, t('app.offline')) } }));
      }
    },
    [root, t],
  );

  // first load, and a refresh of every open folder whenever something changed the tree
  useEffect(() => {
    for (const dir of openRef.current) void loadDir(dir);
  }, [loadDir, tick]);

  const toggle = (dir: string) => {
    const next = new Set(open);
    if (next.has(dir)) next.delete(dir);
    else {
      next.add(dir);
      if (!levels[dir]) void loadDir(dir);
    }
    setOpen(next);
  };

  const create = async (dir: string, kind: 'file' | 'dir') => {
    const title = t(kind === 'file' ? 'tree.newFile.in' : 'tree.newFolder.in', { dir: dir || '/' });
    const name = await ask({ title, input: { label: t('tree.name'), value: '' } });
    if (!name) return;
    try {
      const made = await ws.fsCreate(root, join(dir, name), kind);
      setOpen((s) => new Set(s).add(dir));
      bumpTree();
      toast('ok', t('tree.created', { name: nameOf(made.path) }));
      if (kind === 'file') openFile(root, made.path);
    } catch (e) {
      toast('err', message(e, t('app.error')));
    }
  };

  const rename = async (entry: ws.Entry) => {
    if (isDirty(root, entry.path)) return toast('err', t('tree.dirtyFirst'));
    const name = await ask({ title: t('tree.rename.of', { name: entry.name }), input: { label: t('tree.name'), value: entry.name } });
    if (!name || name === entry.name) return;
    try {
      const done = await ws.fsRename(root, entry.path, join(parentOf(entry.path), name));
      pathChanged(root, entry.path, done.path);
      bumpTree();
      toast('ok', t('tree.renamed', { name: nameOf(done.path) }));
    } catch (e) {
      toast('err', message(e, t('app.error')));
    }
  };

  const remove = async (entry: ws.Entry) => {
    if (isDirty(root, entry.path)) return toast('err', t('tree.dirtyFirst'));
    const sure = await ask({ title: t('tree.delete.ask', { name: entry.name }), body: t('tree.delete.body'), confirm: { label: t('tree.delete'), danger: true } });
    if (sure === null) return;
    try {
      try {
        await ws.fsDelete(root, entry.path, { confirm: true });
      } catch (e) {
        // a folder with content needs a second, explicit agreement
        if (!(e instanceof ApiError) || !e.info.needs_recursive) throw e;
        const all = await ask({ title: t('tree.delete.folder', { name: entry.name, n: Number(e.info.entries) || 0 }), body: t('tree.delete.body'), confirm: { label: t('tree.delete'), danger: true } });
        if (all === null) return;
        await ws.fsDelete(root, entry.path, { confirm: true, recursive: true });
      }
      pathChanged(root, entry.path, null);
      bumpTree();
      toast('ok', t('tree.deleted', { name: entry.name }));
    } catch (e) {
      toast('err', message(e, t('app.error')));
    }
  };

  const rows = (dir: string, depth: number): ReactElement[] => {
    const level = levels[dir];
    const pad = { paddingInlineStart: 8 + depth * 14 };
    if (!level) return [<div key={dir + '\u0000busy'} className="row dim" style={pad}><span className="spin" /></div>];
    if (level.error) return [<div key={dir + '\u0000err'} className="note err">{level.error}</div>];
    const out: ReactElement[] = [];
    if (!level.entries.length && depth > 0) out.push(<div key={dir + '\u0000empty'} className="row dim" style={{ ...pad, cursor: 'default' }}>{t('tree.empty')}</div>);
    for (const entry of level.entries) {
      const isDir = entry.type === 'dir';
      const isOpen = isDir && open.has(entry.path);
      const dim = entry.ignored || entry.noisy;
      out.push(
        <div
          key={entry.path}
          role="treeitem"
          tabIndex={0}
          aria-expanded={isDir ? isOpen : undefined}
          aria-selected={entry.path === activePath}
          className={'row' + (entry.path === activePath ? ' on' : '') + (entry.locked ? ' locked' : dim ? ' dim' : '')}
          style={pad}
          title={entry.locked ? t('tree.locked') : entry.path}
          onClick={() => (entry.locked ? toast('info', t('tree.locked')) : isDir ? toggle(entry.path) : openFile(root, entry.path))}
          onKeyDown={(e) => {
            if (e.key !== 'Enter' && e.key !== ' ') return;
            e.preventDefault();
            (e.currentTarget as HTMLElement).click();
          }}
        >
          {isDir ? (
            <svg className={'twist' + (isOpen ? ' open' : '')} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="m9 6 6 6-6 6" />
            </svg>
          ) : (
            <span className="twist" />
          )}
          <Icon name={entry.locked ? 'lock' : isDir ? 'folder' : 'file'} small />
          <span className="name ltr">{entry.name}</span>
          {entry.locked ? null : (
            <span className="acts">
              {isDir ? <IconButton icon="newFile" small label={t('tree.newFile')} onClick={() => void create(entry.path, 'file')} /> : null}
              {isDir ? <IconButton icon="newFolder" small label={t('tree.newFolder')} onClick={() => void create(entry.path, 'dir')} /> : null}
              <IconButton icon="edit" small label={t('tree.rename')} onClick={() => void rename(entry)} />
              <IconButton icon="trash" small label={t('tree.delete')} onClick={() => void remove(entry)} />
            </span>
          )}
        </div>,
      );
      if (isOpen) out.push(...rows(entry.path, depth + 1));
    }
    if (level.truncated) out.push(<div key={dir + '\u0000more'} className="row dim" style={{ ...pad, cursor: 'default' }}>{t('tree.truncated')}</div>);
    return out;
  };

  return (
    <>
      <div className="side-head">
        <span className="grow">{t('panel.files')}</span>
        <IconButton icon="newFile" small label={t('tree.newFile')} onClick={() => void create('', 'file')} />
        <IconButton icon="newFolder" small label={t('tree.newFolder')} onClick={() => void create('', 'dir')} />
        <IconButton icon="refresh" small label={t('app.refresh')} onClick={bumpTree} />
        <IconButton icon="collapse" small label={t('tree.collapse')} onClick={() => setOpen(new Set(['']))} />
      </div>
      <div className="side-body" role="tree" aria-label={t('panel.files')}>
        {levels[''] ? rows('', 0) : <Busy text={t('app.loading')} />}
        {levels[''] && !levels[''].error && !levels[''].entries.length ? <div className="pad faint">{t('tree.empty')}</div> : null}
      </div>
    </>
  );
}
