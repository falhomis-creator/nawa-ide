// What fills each region of the shell. Panels are lazy so that Monaco and xterm.js are only downloaded when used.
import { lazy, type ComponentType } from 'react';
import { useT } from '../i18n';
import { useStore, type DrawerId, type PanelId } from './store';
import { Empty, type IconName } from './ui';
import type { Key } from '../i18n';

export interface RegionProps { root: string; active: boolean }

function Welcome() {
  const t = useT();
  return (
    <Empty glyph="</>" title={t('welcome.title')}>
      <p>{t('welcome.body')}</p>
      <span className="kbd">{t('welcome.keys')}</span>
    </Empty>
  );
}

export const SIDE: Record<PanelId, { icon: IconName; title: Key; view: ComponentType<RegionProps> }> = {
  files: { icon: 'files', title: 'panel.files', view: lazy(() => import('../panels/Tree')) },
  search: { icon: 'search', title: 'panel.search', view: lazy(() => import('../panels/Search')) },
  git: { icon: 'git', title: 'panel.git', view: lazy(() => import('../panels/Git')) },
};

export const DRAWER: Record<DrawerId, { icon: IconName; title: Key; view: ComponentType<RegionProps> }> = {
  terminal: { icon: 'terminal', title: 'drawer.terminal', view: lazy(() => import('../panels/Terminal')) },
  verify: { icon: 'check', title: 'drawer.verify', view: lazy(() => import('../panels/Verify')) },
};

const Editor = lazy(() => import('../editor/EditorArea'));

/** Monaco is a large chunk: it is fetched when the first tab opens, not with the page. */
export function EditorArea() {
  const hasTabs = useStore((s) => s.tabs.length > 0);
  return hasTabs ? <Editor /> : <Welcome />;
}
