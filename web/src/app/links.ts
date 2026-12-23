// Deep links between the two shells.
//   /ide/?root=<path>&file=<rel>&line=<n>          open a file at a line
//   /ide/?root=<path>&checkpoint=<id>&file=<rel>   open a checkpoint diff (spec 002)
//   /?compose=<text>&root=<path>                   back to the chat with the composer prefilled (e.g. an @terminal mention)

export interface DeepLink { root?: string; file?: string; line?: number; col?: number; checkpoint?: string; panel?: string }

export function parseLink(search: string = window.location.search): DeepLink {
  const q = new URLSearchParams(search);
  const num = (k: string): number | undefined => {
    const n = Number.parseInt(q.get(k) || '', 10);
    return Number.isFinite(n) && n > 0 ? n : undefined;
  };
  return {
    root: q.get('root') || undefined,
    file: q.get('file') || undefined,
    line: num('line'),
    col: num('col'),
    checkpoint: q.get('checkpoint') || undefined,
    panel: q.get('panel') || undefined,
  };
}

export function ideLink(link: DeepLink): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(link)) if (v !== undefined && v !== '') q.set(k, String(v));
  const s = q.toString();
  return '/ide/' + (s ? '?' + s : '');
}

/** The chat shell, optionally with text placed in its composer. */
export function chatLink(compose?: string, root?: string | null): string {
  const q = new URLSearchParams();
  if (compose) q.set('compose', compose);
  if (root) q.set('root', root);
  const s = q.toString();
  return '/' + (s ? '?' + s : '');
}

/** Keep the address bar in step with what is open, so a reload or a copied link lands on the same file. */
export function syncAddress(link: DeepLink): void {
  const next = ideLink(link);
  if (next !== window.location.pathname + window.location.search) window.history.replaceState(null, '', next);
}
