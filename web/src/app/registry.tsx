// What fills each region of the shell. Panels are lazy so that Monaco and xterm.js are only downloaded when used.
import type { ComponentType } from 'react';
import { useT } from '../i18n';
import type { DrawerId, PanelId } from './store';
import { Empty, type IconName } from './ui';
import type { Key } from '../i18n';

export interface RegionProps { root: string; active: boolean }

const Placeholder = ({ title }: { title: Key }) => {
  const t = useT();
  return <Empty title={t(title)} />;
};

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
  files: { icon: 'files', title: 'panel.files', view: () => <Placeholder title="panel.files" /> },
  search: { icon: 'search', title: 'panel.search', view: () => <Placeholder title="panel.search" /> },
  git: { icon: 'git', title: 'panel.git', view: () => <Placeholder title="panel.git" /> },
};

export const DRAWER: Record<DrawerId, { icon: IconName; title: Key; view: ComponentType<RegionProps> }> = {
  terminal: { icon: 'terminal', title: 'drawer.terminal', view: () => <Placeholder title="drawer.terminal" /> },
  verify: { icon: 'check', title: 'drawer.verify', view: () => <Placeholder title="drawer.verify" /> },
};

export const EditorArea: ComponentType = Welcome;
