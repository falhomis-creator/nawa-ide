// A tiny external store (no dependency): one immutable state object, shallow updates, React binding through
// useSyncExternalStore. Selectors must return a stable slice (a primitive or an object kept by reference).
import { useSyncExternalStore } from 'react';
import type { RootInfo } from '../api/workspace';
import { applyPrefs, initialPrefs, savePrefs, type Prefs } from './prefs';

export type PanelId = 'files' | 'search' | 'git';
export type DrawerId = 'terminal' | 'verify';

export interface Tab {
  id: string; // unique: kind + root + path (+ variant)
  kind: 'file' | 'diff';
  root: string;
  path: string;
  title: string;
  dirty?: boolean;
  // diff tabs
  source?: 'git' | 'checkpoint' | 'conflict';
  staged?: boolean;
  checkpoint?: string;
}

export interface Toast { id: number; kind: 'ok' | 'err' | 'info'; text: string }
export interface Choice { id: string; label: string; hint?: string; danger?: boolean; primary?: boolean }
export interface DialogSpec {
  title: string;
  body?: string;
  input?: { label: string; value: string };
  choices?: Choice[]; // a vertical list of described options (the conflict dialog)
  confirm?: { label: string; danger?: boolean };
  resolve: (answer: string | null) => void;
}
export interface Cursor { line: number; col: number; language: string; eol: string }

export interface State {
  prefs: Prefs;
  roots: RootInfo[];
  rootsLoaded: boolean;
  rootsError: boolean;
  root: string | null;
  panel: PanelId;
  sideOpen: boolean;
  drawer: DrawerId | null;
  drawerSeen: DrawerId[];
  tabs: Tab[];
  active: string | null;
  reveal: { tab: string; line: number; col?: number; seq: number } | null;
  cursor: Cursor | null;
  branch: string | null;
  gitTick: number; // bumped after anything that may change the working tree, so panels refresh
  treeTick: number;
  toasts: Toast[];
  dialog: DialogSpec | null;
}

type Listener = () => void;
const listeners = new Set<Listener>();

let state: State = {
  prefs: initialPrefs(),
  roots: [],
  rootsLoaded: false,
  rootsError: false,
  root: null,
  panel: 'files',
  sideOpen: true,
  drawer: null,
  drawerSeen: [],
  tabs: [],
  active: null,
  reveal: null,
  cursor: null,
  branch: null,
  gitTick: 0,
  treeTick: 0,
  toasts: [],
  dialog: null,
};

export const getState = (): State => state;

export function setState(patch: Partial<State> | ((s: State) => Partial<State>)): void {
  const next = typeof patch === 'function' ? patch(state) : patch;
  state = { ...state, ...next };
  listeners.forEach((fn) => fn());
}

function subscribe(fn: Listener): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function useStore<T>(selector: (s: State) => T): T {
  return useSyncExternalStore(subscribe, () => selector(state));
}

/** Theme, direction and language reach the document at once (not in an effect), so code that reads the resolved
 *  design tokens right after a switch — Monaco and xterm themes — sees the new values. */
export function setPrefs(prefs: Prefs): void {
  applyPrefs(prefs);
  savePrefs(prefs);
  setState({ prefs });
}

// ── actions shared by several panels ────────────────────────────────────────────────────────────────────────────────
let toastSeq = 0;
export function toast(kind: Toast['kind'], text: string): void {
  const id = ++toastSeq;
  setState((s) => ({ toasts: [...s.toasts.slice(-3), { id, kind, text }] }));
  window.setTimeout(() => setState((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })), kind === 'err' ? 7000 : 3500);
}

/** One modal at a time. Resolves with the chosen id, the typed text, 'ok', or null when dismissed. */
export function ask(spec: Omit<DialogSpec, 'resolve'>): Promise<string | null> {
  return new Promise((resolve) => {
    getState().dialog?.resolve(null);
    setState({ dialog: { ...spec, resolve: (answer) => { setState({ dialog: null }); resolve(answer); } } });
  });
}

export const tabId = (kind: Tab['kind'], root: string, path: string, variant = ''): string => `${kind}\u0001${root}\u0001${path}\u0001${variant}`;

let revealSeq = 0;
export function openFile(root: string, path: string, line?: number, col?: number): void {
  const id = tabId('file', root, path);
  setState((s) => ({
    tabs: s.tabs.some((t) => t.id === id) ? s.tabs : [...s.tabs, { id, kind: 'file', root, path, title: path.split('/').pop() || path }],
    active: id,
    reveal: line ? { tab: id, line, col, seq: ++revealSeq } : s.reveal,
  }));
}

export function openDiff(tab: Omit<Tab, 'id' | 'kind' | 'title'> & { title?: string }): void {
  const variant = tab.source === 'checkpoint' ? `cp:${tab.checkpoint}` : tab.staged ? 'staged' : 'worktree';
  const id = tabId('diff', tab.root, tab.path, variant);
  const title = tab.title || tab.path.split('/').pop() || tab.path;
  setState((s) => ({ tabs: s.tabs.some((t) => t.id === id) ? s.tabs : [...s.tabs, { ...tab, id, kind: 'diff', title }], active: id }));
}

const closeHooks = new Set<(id: string) => void>();
/** The editor registers here to free a tab's model; the store itself knows nothing about Monaco. */
export const onTabClose = (fn: (id: string) => void): void => void closeHooks.add(fn);

export function closeTab(id: string): void {
  setState((s) => {
    const i = s.tabs.findIndex((t) => t.id === id);
    if (i < 0) return {};
    const tabs = s.tabs.filter((t) => t.id !== id);
    const active = s.active === id ? (tabs[Math.min(i, tabs.length - 1)]?.id ?? null) : s.active;
    return { tabs, active, cursor: active ? s.cursor : null };
  });
  closeHooks.forEach((fn) => fn(id));
}

const under = (path: string, base: string): boolean => path === base || path.startsWith(base + '/');

/** Unsaved changes in this file, or in any open file below this folder. */
export const isDirty = (root: string, path: string): boolean => state.tabs.some((x) => x.kind === 'file' && x.root === root && !!x.dirty && under(x.path, path));

/** A path was renamed (`to`) or deleted (`to === null`) in the tree: tabs pointing at it follow or close. */
export function pathChanged(root: string, from: string, to: string | null): void {
  for (const tab of state.tabs) {
    if (tab.root !== root || !under(tab.path, from)) continue;
    const wasActive = state.active === tab.id;
    closeTab(tab.id);
    if (to !== null && tab.kind === 'file') {
      const next = to + tab.path.slice(from.length);
      const id = tabId('file', root, next);
      setState((s) => ({ tabs: [...s.tabs, { id, kind: 'file', root, path: next, title: next.split('/').pop() || next }], active: wasActive ? id : s.active }));
    }
  }
}

export const markDirty = (id: string, dirty: boolean): void =>
  setState((s) => (s.tabs.some((t) => t.id === id && !!t.dirty !== dirty) ? { tabs: s.tabs.map((t) => (t.id === id ? { ...t, dirty } : t)) } : {}));

export const openDrawer = (id: DrawerId): void => setState((s) => ({ drawer: id, drawerSeen: s.drawerSeen.includes(id) ? s.drawerSeen : [...s.drawerSeen, id] }));

export const bumpGit = (): void => setState((s) => ({ gitTick: s.gitTick + 1 }));
export const bumpTree = (): void => setState((s) => ({ treeTick: s.treeTick + 1, gitTick: s.gitTick + 1 }));
