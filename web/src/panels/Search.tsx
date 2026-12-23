// Project search: options, include/exclude globs, results grouped by file; a click opens the file at that line.
import { useRef, useState, type ReactNode } from 'react';
import { ApiError } from '../api/client';
import * as ws from '../api/workspace';
import { useT } from '../i18n';
import type { RegionProps } from '../app/registry';
import { openFile } from '../app/store';
import { Busy, Icon, IconButton } from '../app/ui';

function marked(match: ws.Match): ReactNode[] {
  const out: ReactNode[] = [];
  let at = 0;
  for (const [a, b] of match.ranges) {
    if (a < at || b <= a) continue;
    if (a > at) out.push(match.text.slice(at, a));
    out.push(<mark key={a}>{match.text.slice(a, b)}</mark>);
    at = b;
  }
  out.push(match.text.slice(at));
  return out;
}

export default function Search({ root }: RegionProps) {
  const t = useT();
  const [query, setQuery] = useState('');
  const [opts, setOpts] = useState({ case: false, word: false, regex: false });
  const [include, setInclude] = useState('');
  const [exclude, setExclude] = useState('');
  const [filters, setFilters] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState<ws.SearchResult | null>(null);
  const [closed, setClosed] = useState<Set<string>>(() => new Set());
  const run = useRef(0);

  const search = async () => {
    const q = query;
    if (!q.trim()) return;
    const mine = ++run.current;
    setBusy(true);
    setError('');
    try {
      const r = await ws.search(root, q, { ...opts, include: include.trim() || undefined, exclude: exclude.trim() || undefined });
      if (mine !== run.current) return; // a newer search owns the panel
      setResult(r);
      setClosed(new Set());
    } catch (e) {
      if (mine !== run.current) return;
      setResult(null);
      setError(e instanceof ApiError && e.status ? e.message : t('app.offline'));
    } finally {
      if (mine === run.current) setBusy(false);
    }
  };

  const flip = (key: keyof typeof opts) => setOpts((o) => ({ ...o, [key]: !o[key] }));
  const toggleFile = (path: string) =>
    setClosed((s) => {
      const next = new Set(s);
      if (!next.delete(path)) next.add(path);
      return next;
    });

  return (
    <>
      <div className="side-head">
        <span className="grow">{t('panel.search')}</span>
        <IconButton icon="filter" small label={t('search.filters')} on={filters} onClick={() => setFilters((v) => !v)} />
      </div>
      <form
        className="pad stack"
        onSubmit={(e) => {
          e.preventDefault();
          void search();
        }}
      >
        <div className="line">
          <input className="field" dir="auto" value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t('search.placeholder')} aria-label={t('search.placeholder')} spellCheck={false} autoComplete="off" />
          <button type="submit" className="ibtn" title={t('search.run')} aria-label={t('search.run')} disabled={busy || !query.trim()}>
            <Icon name="search" />
          </button>
        </div>
        <div className="line">
          <button type="button" className={'tog' + (opts.case ? ' on' : '')} aria-pressed={opts.case} title={t('search.case')} onClick={() => flip('case')}>Aa</button>
          <button type="button" className={'tog' + (opts.word ? ' on' : '')} aria-pressed={opts.word} title={t('search.word')} onClick={() => flip('word')}>ab|</button>
          <button type="button" className={'tog' + (opts.regex ? ' on' : '')} aria-pressed={opts.regex} title={t('search.regex')} onClick={() => flip('regex')}>.*</button>
        </div>
        {filters ? (
          <>
            <input className="field ltr" dir="ltr" value={include} onChange={(e) => setInclude(e.target.value)} placeholder={t('search.include')} aria-label={t('search.include')} spellCheck={false} />
            <input className="field ltr" dir="ltr" value={exclude} onChange={(e) => setExclude(e.target.value)} placeholder={t('search.exclude')} aria-label={t('search.exclude')} spellCheck={false} />
          </>
        ) : null}
      </form>
      <div className="side-body">
        {busy ? <Busy text={t('app.loading')} /> : null}
        {error ? <div className="note err">{error}</div> : null}
        {!busy && !error && !result ? <div className="pad faint">{t('search.hint')}</div> : null}
        {!busy && result ? (
          <>
            <div className="pad muted">{result.total ? t('search.summary', { total: result.total, files: result.files_count }) : t('search.none')}</div>
            {result.truncated ? <div className="note">{t(result.reason === 'timeout' ? 'search.timeout' : 'search.limit')}</div> : null}
            {result.files.map((file) => (
              <div key={file.path}>
                <div className="row" role="button" tabIndex={0} title={file.path} onClick={() => toggleFile(file.path)} onKeyDown={(e) => e.key === 'Enter' && toggleFile(file.path)}>
                  <svg className={'twist' + (closed.has(file.path) ? '' : ' open')} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <path d="m9 6 6 6-6 6" />
                  </svg>
                  <span className="name ltr">{file.path}</span>
                  <span className="tail">{file.matches.length}</span>
                </div>
                {closed.has(file.path)
                  ? null
                  : file.matches.map((m, i) => (
                      <a
                        key={i}
                        className="hit mono"
                        href={'?root=' + encodeURIComponent(root) + '&file=' + encodeURIComponent(file.path) + '&line=' + m.line}
                        onClick={(e) => {
                          e.preventDefault();
                          openFile(root, file.path, m.line, m.clipped ? 1 : m.col);
                        }}
                      >
                        <span className="ln">{m.line}</span>
                        {marked(m)}
                      </a>
                    ))}
              </div>
            ))}
          </>
        ) : null}
      </div>
    </>
  );
}
