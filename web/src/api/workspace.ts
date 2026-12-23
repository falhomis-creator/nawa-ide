// Typed wrappers over the hub's workspace, Spec-Kit and checkpoint endpoints. No logic here.
import { del, get, post, postStream, put } from './client';

export interface RootInfo { root: string; label: string; source: string; exists: boolean; repo: boolean; handoff_running: boolean }
export interface Entry { name: string; path: string; type: 'dir' | 'file'; locked: boolean; symlink?: boolean; noisy?: boolean; ignored?: boolean; size?: number; mtime?: number }
export interface TreeResult { root: string; path: string; entries: Entry[]; truncated: boolean }
export interface FileResult { root: string; path: string; editable: boolean; reason?: 'large' | 'binary' | 'encoding'; content?: string; sha?: string; eol?: string; size?: number; mtime_ns?: number }
export interface WriteResult { root: string; path: string; sha: string; mtime_ns: number; size: number; created: boolean }

export const roots = () => get<{ roots: RootInfo[] }>('/api/workspace/roots');
export const tree = (root: string, path = '.') => get<TreeResult>('/api/workspace/tree', { root, path });
export const readFile = (root: string, path: string) => get<FileResult>('/api/workspace/file', { root, path });
export const writeFile = (root: string, path: string, content: string, opts: { expect_sha?: string; create?: boolean; force?: boolean } = {}) =>
  put<WriteResult>('/api/workspace/file', { root, path, content, ...opts });
export const fsCreate = (root: string, path: string, kind: 'file' | 'dir') => post<{ path: string; type: string }>('/api/workspace/fs/create', { root, path, kind });
export const fsRename = (root: string, from: string, to: string) => post<{ from: string; path: string; type: string }>('/api/workspace/fs/rename', { root, from, to });
export const fsDelete = (root: string, path: string, opts: { recursive?: boolean; confirm?: boolean } = {}) =>
  post<{ path: string; deleted: number }>('/api/workspace/fs/delete', { root, path, ...opts });

// ── search ──────────────────────────────────────────────────────────────────────────────────────────────────────────
export interface Match { line: number; col: number; text: string; ranges: [number, number][]; clipped?: boolean; before?: { line: number; text: string }[]; after?: { line: number; text: string }[] }
export interface SearchResult { engine: string; files: { path: string; matches: Match[] }[]; total: number; files_count: number; truncated: boolean; reason?: string; elapsed_ms: number }
export interface SearchOptions { regex?: boolean; case?: boolean; word?: boolean; include?: string; exclude?: string; context?: number; limit?: number }
export const search = (root: string, query: string, opts: SearchOptions = {}) => post<SearchResult>('/api/workspace/search', { root, query, ...opts });

// ── git ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
export interface Change { path: string; status: string; old_path?: string; locked?: boolean }
export interface GitStatus {
  root: string; repo: boolean; branch?: string | null; detached?: boolean; upstream?: string | null; ahead?: number; behind?: number; initial?: boolean;
  staged?: Change[]; unstaged?: Change[]; untracked?: Change[]; conflicted?: Change[]; truncated?: boolean; changed?: number; skipped?: string[];
}
export interface Side { exists: boolean; content: string; skipped?: 'large' | 'binary' | 'encoding' }
export interface GitDiff { root: string; path: string; staged: boolean; diff: string; clipped: boolean; old: Side; new: Side }
export interface Commit { id: string; short: string; author: string; date: string; subject: string }

export const gitStatus = (root: string) => get<GitStatus>('/api/workspace/git/status', { root });
export const gitDiff = (root: string, path: string, staged: boolean) => get<GitDiff>('/api/workspace/git/diff', { root, path, staged: staged ? '1' : '' });
export const gitLog = (root: string, n = 30) => get<{ repo: boolean; commits: Commit[] }>('/api/workspace/git/log', { root, n });
export const gitStage = (root: string, paths: string[] | null) => post<GitStatus>('/api/workspace/git/stage', paths ? { root, paths } : { root, all: true });
export const gitUnstage = (root: string, paths: string[] | null) => post<GitStatus>('/api/workspace/git/unstage', paths ? { root, paths } : { root, all: true });
export const gitDiscard = (root: string, paths: string[], opts: { confirm?: boolean; untracked?: boolean } = {}) =>
  post<GitStatus>('/api/workspace/git/discard', { root, paths, ...opts });
export const gitCommit = (root: string, message: string) => post<GitStatus & { commit: { id: string; short: string; subject: string }; files: number }>('/api/workspace/git/commit', { root, message });

// ── terminals ───────────────────────────────────────────────────────────────────────────────────────────────────────
export interface TermInfo { id: string; root: string; title: string; cols: number; rows: number; alive: boolean; exit_code: number | null; clients: number; bytes: number; selection: boolean; reason?: string }
export interface Transports { websocket: boolean; sse: boolean }
export interface Ticket { ticket: string; expires_in: number; ws: string; stream: string; transports: Transports }

export const termList = (root?: string) => get<{ terminals: TermInfo[]; limit: number; transports: Transports }>('/api/workspace/terminals', { root });
export const termCreate = (root: string, cols: number, rows: number, title?: string) => post<TermInfo>('/api/workspace/terminals', { root, cols, rows, title });
export const termClose = (id: string) => del<{ closed: boolean }>(`/api/workspace/terminals/${id}`);
export const termInput = (id: string, data: string) => post(`/api/workspace/terminals/${id}/input`, { data });
export const termResize = (id: string, cols: number, rows: number) => post(`/api/workspace/terminals/${id}/resize`, { cols, rows });
export const termSignal = (id: string, name: 'INT' | 'TERM' | 'KILL' | 'HUP') => post(`/api/workspace/terminals/${id}/signal`, { name });
export const termTicket = (id: string) => post<Ticket>(`/api/workspace/terminals/${id}/ticket`);
export const termSelection = (id: string, text: string) => post<{ selection: boolean; chars: number }>(`/api/workspace/terminals/${id}/selection`, { text });

// ── Spec-Kit verify (streamed) ──────────────────────────────────────────────────────────────────────────────────────
export interface SpecSummary { id: string; title: string; done?: number; total?: number }
export interface SpecTask { key: string; title: string; verify: string[]; done: number; total: number }
export interface VerifyResult { command: string; ok: boolean; exit_code: number | null; output: string; info: string; duration_ms: number; clipped: boolean; task: string; index: number; stopped?: boolean; error?: string }

export const specs = (root: string) => get<{ specs: SpecSummary[] }>('/api/speckit/specs', { root });
export const spec = (root: string, id: string) => get<{ tasks: SpecTask[] }>('/api/speckit/spec', { root, spec: id });
export const verifyStart = (body: { root: string; spec: string; task: string; index: number; command: string; confirm?: boolean }) =>
  post<{ job: string; command: string }>('/api/speckit/verify/start', body);
export const verifyStop = (job: string) => post<{ stopping: boolean }>(`/api/speckit/verify/${job}/stop`);

// ── checkpoints (spec 002) ──────────────────────────────────────────────────────────────────────────────────────────
export interface Checkpoint { id: string; kind: string; status: string; created_at: string; label: string | null; files: number; root: string }
export interface CheckpointFile { path: string; status: string; diff: string; plus: number; minus: number; binary: boolean; truncated: boolean; reason?: string; large?: boolean; old?: string | null; new?: string | null }

export const checkpoints = (root: string) => get<{ items: Checkpoint[] }>('/api/agent/checkpoints', { root, limit: 30 });
export const checkpointDiff = (id: string, path?: string, contents = false) =>
  get<{ id: string; files: CheckpointFile[] }>(`/api/agent/checkpoints/${id}/diff`, { path, contents: contents ? '1' : '' });

// ── Ctrl+K inline edit ──────────────────────────────────────────────────────────────────────────────────────────────
export interface Account { ref: string; label: string; provider: string; enabled: boolean; ready: boolean; default_model?: string | null }
export interface InlineRequest { root: string; path: string; expect_sha: string; start_line: number; end_line: number; instruction: string; account?: string }
export interface InlineStart { path: string; start_line: number; end_line: number; sha: string; provider: string; account: string; account_label: string; model: string }
export interface InlineDone extends InlineStart { replacement: string }
export interface InlineApplied { ok: boolean; path: string; sha: string; content: string; checkpoint_id: string; start_line: number; removed: number; added: number }

export const accounts = () => get<{ accounts: Account[] }>('/api/providers');
export const inlinePropose = (body: InlineRequest, on: Record<string, (data: any) => void>, signal?: AbortSignal) => postStream('/api/agent/inline-edit', body, on, signal);
export const inlineApply = (body: Omit<InlineRequest, 'account'> & { replacement: string }) => post<InlineApplied>('/api/agent/inline-edit/apply', body);
