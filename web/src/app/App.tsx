// The frame: top bar, activity bar, side panel, editor area, bottom drawer and status bar.
import { Suspense, useEffect } from 'react';
import * as ws from '../api/workspace';
import { useT } from '../i18n';
import { parseLink, syncAddress } from './links';
import { applyPrefs, recall, remember, withLang } from './prefs';
import { DRAWER, EditorArea, SIDE } from './registry';
import { getState, openDiff, openDrawer, openFile, setPrefs, setState, useStore, type DrawerId, type PanelId } from './store';
import { Busy, DialogHost, Empty, Icon, IconButton, Toasts } from './ui';

const ROOT_KEY = 'nawa.ide.root';

/** Leave for the chat shell at `/`, which opens the view named in `nawa.view`. */
function leave(view: 'chat' | 'archive' | 'projects'): void {
  remember('nawa.view', view);
  window.location.assign('/');
}

async function loadRoots(): Promise<void> {
  const link = parseLink();
  try {
    setState({ rootsError: false });
    const list = (await ws.roots()).roots;
    const usable = list.filter((r) => r.exists);
    const wanted = [link.root, recall(ROOT_KEY)].find((x) => x && usable.some((r) => r.root === x));
    const root = wanted || usable[0]?.root || null;
    const panel = link.panel && link.panel in SIDE ? (link.panel as PanelId) : getState().panel;
    setState({ roots: list, rootsLoaded: true, root, panel });
    if (root && link.file) {
      if (link.checkpoint) openDiff({ root, path: link.file, source: 'checkpoint', checkpoint: link.checkpoint });
      else openFile(root, link.file, link.line, link.col);
    }
  } catch {
    setState({ rootsLoaded: true, rootsError: true, roots: [], root: null });
  }
}

function TopBar() {
  const t = useT();
  const prefs = useStore((s) => s.prefs);
  const roots = useStore((s) => s.roots);
  const root = useStore((s) => s.root);
  const sideOpen = useStore((s) => s.sideOpen);
  return (
    <header className="top">
      <div className="brand" aria-hidden="true">N</div>
      <nav className="seg" aria-label={t('nav.label')}>
        <button type="button" title={t('app.backToChat')} onClick={() => leave('chat')}>{t('nav.chat')}</button>
        <button type="button" onClick={() => leave('archive')}>{t('nav.archive')}</button>
        <button type="button" onClick={() => leave('projects')}>{t('nav.projects')}</button>
        <button type="button" className="on mono ltr" aria-current="page" title={t('nav.code')}>{'</>'}</button>
      </nav>
      <IconButton icon="side" label={t('app.sidebar')} on={sideOpen} onClick={() => setState({ sideOpen: !sideOpen })} />
      <label className="rootpick">
        <span className="faint">{t('roots.label')}</span>
        <select
          value={root ?? ''}
          disabled={!roots.length}
          onChange={(e) => {
            remember(ROOT_KEY, e.target.value);
            setState({ root: e.target.value, branch: null });
          }}
        >
          {roots.map((r) => (
            <option key={r.root} value={r.root} disabled={!r.exists} title={r.exists ? r.root : t('roots.missing')}>
              {r.label}
            </option>
          ))}
        </select>
      </label>
      <div className="grow" />
      <button type="button" className="tbtn" title={t('app.lang.title')} onClick={() => setPrefs(withLang(prefs, prefs.lang === 'ar' ? 'en' : 'ar'))}>
        {t('app.lang')}
      </button>
      <IconButton
        icon={prefs.theme === 'dark' ? 'sun' : 'moon'}
        label={t(prefs.theme === 'dark' ? 'app.theme.light' : 'app.theme.dark')}
        onClick={() => setPrefs({ ...prefs, theme: prefs.theme === 'dark' ? 'light' : 'dark' })}
      />
    </header>
  );
}

function ActivityBar() {
  const t = useT();
  const panel = useStore((s) => s.panel);
  const sideOpen = useStore((s) => s.sideOpen);
  const drawer = useStore((s) => s.drawer);
  return (
    <div className="activity" role="toolbar" aria-orientation="vertical">
      {(Object.keys(SIDE) as PanelId[]).map((id) => (
        <IconButton key={id} icon={SIDE[id].icon} label={t(SIDE[id].title)} on={sideOpen && panel === id} onClick={() => setState({ panel: id, sideOpen: !(sideOpen && panel === id) })} />
      ))}
      <div className="gap" />
      {(Object.keys(DRAWER) as DrawerId[]).map((id) => (
        <IconButton key={id} icon={DRAWER[id].icon} label={t(DRAWER[id].title)} on={drawer === id} onClick={() => (drawer === id ? setState({ drawer: null }) : openDrawer(id))} />
      ))}
    </div>
  );
}

function StatusBar() {
  const t = useT();
  const root = useStore((s) => s.root);
  const branch = useStore((s) => s.branch);
  const cursor = useStore((s) => s.cursor);
  const plain = useStore((s) => s.roots.some((r) => r.root === s.root && r.exists && !r.repo));
  return (
    <footer className="status">
      {root ? <span className="item mono ltr clip" title={root}>{root}</span> : null}
      {plain && !branch ? <span className="item">{t('status.noRepo')}</span> : null}
      {branch ? (
        <span className="item">
          <Icon name="git" small />
          <span className="mono ltr">{branch}</span>
        </span>
      ) : null}
      <span className="grow" />
      {cursor ? (
        <>
          <span className="item">{t('status.position', { line: cursor.line, col: cursor.col })}</span>
          <span className="item mono ltr">{cursor.eol}</span>
          <span className="item mono ltr">{cursor.language}</span>
        </>
      ) : null}
    </footer>
  );
}

export function App() {
  const t = useT();
  const prefs = useStore((s) => s.prefs);
  const loaded = useStore((s) => s.rootsLoaded);
  const roots = useStore((s) => s.roots);
  const root = useStore((s) => s.root);
  const panel = useStore((s) => s.panel);
  const sideOpen = useStore((s) => s.sideOpen);
  const drawer = useStore((s) => s.drawer);
  const seen = useStore((s) => s.drawerSeen);
  const failed = useStore((s) => s.rootsError);
  const active = useStore((s) => s.tabs.find((x) => x.id === s.active) ?? null);

  useEffect(() => {
    applyPrefs(prefs);
    document.title = t('app.title');
  }, [prefs, t]);

  useEffect(() => {
    void loadRoots();
  }, []);

  // The address bar follows what is open, so a reload or a copied link returns to the same place.
  useEffect(() => {
    if (!loaded || !root) return;
    if (active?.kind === 'file') syncAddress({ root: active.root, file: active.path });
    else if (active?.source === 'checkpoint') syncAddress({ root: active.root, file: active.path, checkpoint: active.checkpoint });
    else syncAddress({ root });
  }, [loaded, root, active]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey)) return;
      const key = e.key.toLowerCase();
      const side = e.shiftKey ? ({ e: 'files', f: 'search', g: 'git' } as Record<string, PanelId>)[key] : undefined;
      if (side) setState({ panel: side, sideOpen: true });
      else if (key === 'b' && !e.shiftKey) setState((s) => ({ sideOpen: !s.sideOpen }));
      else if (e.key === '`') getState().drawer === 'terminal' ? setState({ drawer: null }) : openDrawer('terminal');
      else return;
      e.preventDefault();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const info = roots.find((r) => r.root === root);
  const Side = SIDE[panel].view;

  return (
    <div className="shell">
      <TopBar />
      {!loaded ? (
        <Busy text={t('app.loading')} />
      ) : failed ? (
        <Empty title={t('app.offline')}>
          <button type="button" className="btn" onClick={() => void loadRoots()}>{t('app.retry')}</button>
        </Empty>
      ) : !root ? (
        <Empty glyph="</>" title={t('roots.none')}>
          <p>{t('roots.none.hint')}</p>
        </Empty>
      ) : (
        <div className="body">
          <ActivityBar />
          {sideOpen ? (
            <aside className="side" aria-label={t(SIDE[panel].title)}>
              {info?.handoff_running ? <div className="note">{t('roots.readonly')}</div> : null}
              <Suspense fallback={<Busy text={t('app.loading')} />}>
                <Side key={root} root={root} active />
              </Suspense>
            </aside>
          ) : null}
          <main className="main">
            <Suspense fallback={<Busy text={t('app.loading')} />}>
              <EditorArea />
            </Suspense>
            <section className="drawer" hidden={!drawer} aria-label={drawer ? t(DRAWER[drawer].title) : undefined}>
              <div className="drawer-head">
                {(Object.keys(DRAWER) as DrawerId[]).map((id) => (
                  <button key={id} type="button" className={'dtab' + (drawer === id ? ' on' : '')} onClick={() => openDrawer(id)}>
                    <Icon name={DRAWER[id].icon} small />
                    {t(DRAWER[id].title)}
                  </button>
                ))}
                <span className="grow" />
                <IconButton icon="close" small label={t('drawer.hide')} onClick={() => setState({ drawer: null })} />
              </div>
              <div className="drawer-body">
                {/* A drawer view stays mounted once opened: hiding it must not drop a terminal or a running verify job. */}
                {seen.map((id) => {
                  const View = DRAWER[id].view;
                  return (
                    <div key={id} className="fill" hidden={drawer !== id}>
                      <Suspense fallback={<Busy text={t('app.loading')} />}>
                        <View key={root} root={root} active={drawer === id} />
                      </Suspense>
                    </div>
                  );
                })}
              </div>
            </section>
          </main>
        </div>
      )}
      <StatusBar />
      <DialogHost />
      <Toasts />
    </div>
  );
}
