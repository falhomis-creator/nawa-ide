// Open files: one Monaco model per tab, with the sha the server returned when it was read. Saving sends that sha
// back, so a file changed on disk meanwhile is never overwritten silently (reload / compare / overwrite).
import { ApiError } from '../api/client';
import * as ws from '../api/workspace';
import { translate, type Key, type Vars } from '../i18n';
import { ask, bumpGit, closeTab, getState, markDirty, onTabClose, setState, tabId, toast, type Tab } from '../app/store';
import { monaco, uriOf } from './monaco';

export interface Buffer {
  tab: string;
  root: string;
  path: string;
  model: monaco.editor.ITextModel;
  sha: string;
  savedVersion: number;
  view: monaco.editor.ICodeEditorViewState | null;
}

export type LoadResult = { buffer: Buffer } | { blocked: 'large' | 'binary' | 'encoding' } | { error: string };

const buffers = new Map<string, Buffer>();
const loading = new Map<string, Promise<LoadResult>>();
/** Text of the losing side of a conflict, shown read-only in a diff tab: tab id → disk content. */
export const conflicts = new Map<string, { disk: string; mine: monaco.editor.ITextModel }>();

const t = (key: Key, vars?: Vars) => translate(getState().prefs.lang, key, vars);
const nameOf = (path: string) => path.split('/').pop() || path;

export const bufferOf = (tab: string): Buffer | undefined => buffers.get(tab);

export function load(tab: Tab): Promise<LoadResult> {
  const have = buffers.get(tab.id);
  if (have) return Promise.resolve({ buffer: have });
  let pending = loading.get(tab.id);
  if (!pending) {
    pending = read(tab).finally(() => loading.delete(tab.id));
    loading.set(tab.id, pending);
  }
  return pending;
}

async function read(tab: Tab): Promise<LoadResult> {
  try {
    const file = await ws.readFile(tab.root, tab.path);
    if (!file.editable || file.content === undefined) return { blocked: file.reason ?? 'binary' };
    const uri = uriOf(tab.root, tab.path);
    const model = monaco.editor.getModel(uri) ?? monaco.editor.createModel(file.content, undefined, uri);
    const buffer: Buffer = { tab: tab.id, root: tab.root, path: tab.path, model, sha: file.sha ?? '', savedVersion: model.getAlternativeVersionId(), view: null };
    model.onDidChangeContent(() => markDirty(tab.id, model.getAlternativeVersionId() !== buffer.savedVersion));
    buffers.set(tab.id, buffer);
    return { buffer };
  } catch (e) {
    return { error: e instanceof ApiError && e.status ? e.message : t('app.offline') };
  }
}

function release(tab: string): void {
  const b = buffers.get(tab);
  if (b) {
    b.model.dispose();
    buffers.delete(tab);
  }
  conflicts.delete(tab);
}
onTabClose(release);

/** Replace the buffer with what is on disk now (the "reload" answer to a conflict). */
async function reload(b: Buffer): Promise<void> {
  const file = await ws.readFile(b.root, b.path);
  if (!file.editable || file.content === undefined) throw new ApiError(409, t('editor.binary'));
  b.model.setValue(file.content);
  b.sha = file.sha ?? '';
  b.savedVersion = b.model.getAlternativeVersionId();
  markDirty(b.tab, false);
}

/** The hub wrote this file itself (an accepted Ctrl+K proposal): take its content and sha as the saved state. The
 *  change goes through the undo stack, so Ctrl+Z still brings the old lines back (as an unsaved edit). */
export function adopt(tab: string, content: string, sha: string, line?: number): void {
  const b = buffers.get(tab);
  if (!b) return;
  if (b.model.getValue() !== content) b.model.pushEditOperations([], [{ range: b.model.getFullModelRange(), text: content }], () => null);
  b.sha = sha;
  b.savedVersion = b.model.getAlternativeVersionId();
  markDirty(tab, false);
  if (line) setState({ reveal: { tab, line: Math.min(line, b.model.getLineCount()), seq: Date.now() } });
}

function accepted(b: Buffer, version: number, sha: string): void {
  b.sha = sha;
  b.savedVersion = version;
  markDirty(b.tab, b.model.getAlternativeVersionId() !== version);
  toast('ok', t('editor.saved', { name: nameOf(b.path) }));
  bumpGit();
}

export async function save(tab: string, mode: 'check' | 'force' = 'check'): Promise<boolean> {
  const b = buffers.get(tab);
  if (!b) return false;
  const version = b.model.getAlternativeVersionId();
  const content = b.model.getValue();
  try {
    const done = await ws.writeFile(b.root, b.path, content, mode === 'force' ? { force: true } : { expect_sha: b.sha });
    accepted(b, version, done.sha);
    return true;
  } catch (e) {
    if (!(e instanceof ApiError)) throw e;
    if (e.status === 409 && e.info.conflict) return resolveConflict(b);
    if (e.status === 404) {
      // deleted on disk while open: saving recreates it, after the owner agrees
      const answer = await ask({ title: t('editor.gone'), body: b.path, confirm: { label: t('editor.save') } });
      if (answer === null) return false;
      try {
        const done = await ws.writeFile(b.root, b.path, content, { create: true });
        accepted(b, version, done.sha);
        return true;
      } catch (again) {
        toast('err', again instanceof ApiError && again.status ? again.message : t('editor.saveFailed'));
        return false;
      }
    }
    toast('err', e.status ? e.message : t('app.offline'));
    return false;
  }
}

async function resolveConflict(b: Buffer): Promise<boolean> {
  const name = nameOf(b.path);
  const answer = await ask({
    title: t('conflict.title', { name }),
    body: t('conflict.body'),
    choices: [
      { id: 'compare', label: t('conflict.compare'), hint: t('conflict.compare.hint') },
      { id: 'reload', label: t('conflict.reload'), hint: t('conflict.reload.hint') },
      { id: 'overwrite', label: t('conflict.overwrite'), hint: t('conflict.overwrite.hint'), danger: true },
    ],
  });
  try {
    if (answer === 'reload') {
      await reload(b);
      return false;
    }
    if (answer === 'overwrite') return await save(b.tab, 'force');
    if (answer === 'compare') {
      const disk = await ws.readFile(b.root, b.path);
      const id = tabId('diff', b.root, b.path, 'conflict');
      conflicts.set(id, { disk: disk.content ?? '', mine: b.model });
      setState((s) => ({
        tabs: s.tabs.some((x) => x.id === id) ? s.tabs : [...s.tabs, { id, kind: 'diff', source: 'conflict', root: b.root, path: b.path, title: t('conflict.tab', { name }) }],
        active: id,
      }));
    }
  } catch (e) {
    toast('err', e instanceof ApiError && e.status ? e.message : t('app.offline'));
  }
  return false;
}

/** Close a tab, asking first when it holds unsaved changes. */
export async function requestClose(tab: Tab): Promise<void> {
  if (tab.dirty) {
    const answer = await ask({ title: t('editor.close.ask', { name: tab.title }), body: t('editor.close.body'), confirm: { label: t('editor.close.discard'), danger: true } });
    if (answer === null) return;
  }
  closeTab(tab.id);
}
