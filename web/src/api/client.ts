// One HTTP client for the hub. Every request carries the dashboard header the hub's LocalGuard requires on mutating
// calls (and on a few sensitive reads). Errors keep the server's `detail`, which may be a string or a structured object
// (write conflicts, confirmations).

export type Query = Record<string, string | number | boolean | null | undefined>;

export class ApiError extends Error {
  constructor(public status: number, message: string, public detail: unknown = null) {
    super(message);
    this.name = 'ApiError';
  }

  /** Structured detail (`{conflict: true, ...}`, `{needs_confirm: true, ...}`) or an empty object. */
  get info(): Record<string, unknown> {
    return this.detail && typeof this.detail === 'object' ? (this.detail as Record<string, unknown>) : {};
  }
}

export function urlOf(path: string, query?: Query): string {
  const url = new URL(path, window.location.origin);
  for (const [k, v] of Object.entries(query || {})) {
    if (v !== undefined && v !== null && v !== '') url.searchParams.set(k, String(v));
  }
  return url.pathname + url.search;
}

export async function api<T = unknown>(method: string, path: string, opts: { query?: Query; body?: unknown; signal?: AbortSignal } = {}): Promise<T> {
  const headers: Record<string, string> = { 'X-Claude-Hub': '1' };
  if (opts.body !== undefined) headers['Content-Type'] = 'application/json';
  let res: Response;
  try {
    res = await fetch(urlOf(path, opts.query), {
      method,
      headers,
      body: opts.body === undefined ? undefined : JSON.stringify(opts.body),
      signal: opts.signal,
      credentials: 'same-origin',
      cache: 'no-store',
    });
  } catch (e) {
    if ((e as Error).name === 'AbortError') throw e;
    throw new ApiError(0, (e as Error).message || 'network');
  }
  const text = await res.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }
  if (!res.ok) {
    const detail = data && typeof data === 'object' && 'detail' in (data as object) ? (data as { detail: unknown }).detail : data;
    throw new ApiError(res.status, typeof detail === 'string' && detail ? detail : res.statusText || String(res.status), detail);
  }
  return data as T;
}

export const get = <T = unknown>(path: string, query?: Query, signal?: AbortSignal) => api<T>('GET', path, { query, signal });
export const post = <T = unknown>(path: string, body: unknown = {}) => api<T>('POST', path, { body });
export const put = <T = unknown>(path: string, body: unknown = {}) => api<T>('PUT', path, { body });
export const del = <T = unknown>(path: string) => api<T>('DELETE', path);

/** Server-sent events with JSON payloads. Returns a function that closes the stream. */
export function sse(path: string, query: Query, on: Record<string, (data: any) => void>, onError?: () => void): () => void {
  const es = new EventSource(urlOf(path, query));
  let closed = false;
  for (const [name, fn] of Object.entries(on)) {
    es.addEventListener(name, (ev) => {
      let data: unknown = null;
      try {
        data = JSON.parse((ev as MessageEvent).data);
      } catch {
        return;
      }
      fn(data);
    });
  }
  es.onerror = () => {
    if (closed) return;
    closed = true;
    es.close(); // no silent auto-retry: tickets are single-use, the caller decides how to reconnect
    onError?.();
  };
  return () => {
    closed = true;
    es.close();
  };
}

/** POST whose answer is a server-sent event stream (EventSource cannot POST). Guards answer with a plain HTTP error
 *  before the stream starts, exactly like `api`; resolves when the stream ends. */
export async function postStream(path: string, body: unknown, on: Record<string, (data: any) => void>, signal?: AbortSignal): Promise<void> {
  let res: Response;
  try {
    res = await fetch(urlOf(path), {
      method: 'POST',
      headers: { 'X-Claude-Hub': '1', 'Content-Type': 'application/json', Accept: 'text/event-stream' },
      body: JSON.stringify(body),
      signal,
      credentials: 'same-origin',
      cache: 'no-store',
    });
  } catch (e) {
    if ((e as Error).name === 'AbortError') throw e;
    throw new ApiError(0, (e as Error).message || 'network');
  }
  if (!res.ok || !res.body) {
    let detail: unknown = null;
    try {
      detail = ((await res.json()) as { detail?: unknown }).detail ?? null;
    } catch {
      detail = null;
    }
    throw new ApiError(res.status, typeof detail === 'string' && detail ? detail : res.statusText || String(res.status), detail);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let pending = '';
  for (;;) {
    const { done, value } = await reader.read();
    pending += decoder.decode(value, { stream: !done });
    const frames = pending.split('\n\n');
    pending = frames.pop() ?? '';
    for (const frame of frames) {
      let name = '';
      let data = '';
      for (const line of frame.split('\n')) {
        if (line.startsWith('event: ')) name = line.slice(7);
        else if (line.startsWith('data: ')) data += line.slice(6);
      }
      if (!name || !on[name]) continue;
      try {
        on[name](JSON.parse(data));
      } catch {
        // a frame that is not JSON is skipped
      }
    }
    if (done) return;
  }
}

export function b64ToBytes(b64: string): Uint8Array {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}
