// Small shared pieces: icons, empty states, the single modal host and toasts.
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { useT } from '../i18n';
import { useStore } from './store';

const PATHS = {
  files: 'M4 5.5A1.5 1.5 0 0 1 5.5 4h4l2 2.5h7A1.5 1.5 0 0 1 20 8v9.5a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 17.5z',
  search: 'M10.5 17a6.5 6.5 0 1 1 0-13 6.5 6.5 0 0 1 0 13zm4.6-1.9L20 20',
  git: 'M7 4.5v10M7 19.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zM7 4.5a2.5 2.5 0 1 0 0-.01M17 9.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zm0 0c0 4-4 4.5-10 5',
  terminal: 'M4.5 5h15A1.5 1.5 0 0 1 21 6.5v11a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 17.5v-11A1.5 1.5 0 0 1 4.5 5zM7 10l3 2.5L7 15m5.5 0H17',
  check: 'M12 21a9 9 0 1 1 0-18 9 9 0 0 1 0 18zm-4-9 3 3 5-6',
  chevron: 'm9 6 6 6-6 6',
  close: 'M6 6l12 12M18 6 6 18',
  plus: 'M12 5v14M5 12h14',
  minus: 'M5 12h14',
  refresh: 'M20 12a8 8 0 1 1-2.6-5.9M20 4v5h-5',
  file: 'M7 3.5h7l4 4V19a1.5 1.5 0 0 1-1.5 1.5h-9A1.5 1.5 0 0 1 6 19V5A1.5 1.5 0 0 1 7.5 3.5zm6.5 0V8H18',
  folder: 'M3.5 6.5A1.5 1.5 0 0 1 5 5h4.5l2 2.5H19A1.5 1.5 0 0 1 20.5 9v8.5A1.5 1.5 0 0 1 19 19H5a1.5 1.5 0 0 1-1.5-1.5z',
  newFile: 'M7 3.5h7l4 4V19a1.5 1.5 0 0 1-1.5 1.5h-9A1.5 1.5 0 0 1 6 19V5A1.5 1.5 0 0 1 7.5 3.5zM12 11v6m-3-3h6',
  newFolder: 'M3.5 6.5A1.5 1.5 0 0 1 5 5h4.5l2 2.5H19A1.5 1.5 0 0 1 20.5 9v8.5A1.5 1.5 0 0 1 19 19H5a1.5 1.5 0 0 1-1.5-1.5zM12 10.5v5m-2.5-2.5h5',
  edit: 'M4 20h4L19 9l-4-4L4 16zm9.5-13.5 4 4',
  trash: 'M5 7h14M10 7V4.5h4V7m-7 0 1 12.5h8L17 7m-7 4v5m4-5v5',
  undo: 'M9 7 4.5 11.5 9 16M5 11.5h9a5 5 0 0 1 0 10h-2',
  lock: 'M7 11V8a5 5 0 0 1 10 0v3m-11 0h12v9H6z',
  collapse: 'm7 9 5-5 5 5M7 15l5 5 5-5',
  sun: 'M12 16.5a4.5 4.5 0 1 0 0-9 4.5 4.5 0 0 0 0 9zM12 2.5v2m0 15v2m9.5-9.500h-2m-15 0h-2m16.2-6.7-1.4 1.400M6.7 17.300l-1.4 1.400m0-13.4 1.4 1.400m10.6 10.6 1.4 1.4',
  moon: 'M20 14.500A8 8 0 0 1 9.5 4a7 7 0 1 0 10.5 10.500z',
  chat: 'M4.5 5h15A1.5 1.5 0 0 1 21 6.500v9a1.5 1.5 0 0 1-1.5 1.500H11l-5 3.500V17H4.500A1.5 1.5 0 0 1 3 15.500v-9A1.5 1.5 0 0 1 4.5 5z',
  play: 'M7 4.500v15l12-7.500z',
  stop: 'M6.5 6.500h11v11h-11z',
  send: 'M4 12 20 4.5 15 20l-3.5-6.500zm7.5 1.500L20 4.5',
  side: 'M4.5 5h15A1.5 1.5 0 0 1 21 6.500v11a1.5 1.5 0 0 1-1.5 1.500h-15A1.5 1.5 0 0 1 3 17.500v-11A1.5 1.5 0 0 1 4.5 5zM9 5v14',
  split: 'M4.5 5h15A1.5 1.5 0 0 1 21 6.500v11a1.5 1.5 0 0 1-1.5 1.500h-15A1.5 1.5 0 0 1 3 17.500v-11A1.5 1.5 0 0 1 4.5 5zM12 5v14',
  history: 'M12 7.500V12l3 2m6-2a9 9 0 1 1-3-6.700M21 4v4.500h-4.5',
  filter: 'M4 6h16l-6 7v5l-4 2v-7z',
} as const;

export type IconName = keyof typeof PATHS;

export function Icon({ name, small }: { name: IconName; small?: boolean }) {
  return (
    <svg className={small ? 'icon sm' : 'icon'} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={PATHS[name]} />
    </svg>
  );
}

export function IconButton(props: { icon: IconName; label: string; onClick?: () => void; on?: boolean; small?: boolean; disabled?: boolean }) {
  return (
    <button
      type="button"
      className={'ibtn' + (props.small ? ' sm' : '') + (props.on ? ' on' : '')}
      title={props.label}
      aria-label={props.label}
      aria-pressed={props.on}
      disabled={props.disabled}
      onClick={(e) => {
        e.stopPropagation();
        props.onClick?.();
      }}
    >
      <Icon name={props.icon} small={props.small} />
    </button>
  );
}

export function Empty({ glyph, title, children }: { glyph?: string; title?: string; children?: ReactNode }) {
  return (
    <div className="empty">
      {glyph ? <div className="glyph">{glyph}</div> : null}
      {title ? <h2>{title}</h2> : null}
      {children}
    </div>
  );
}

export const Busy = ({ text }: { text: string }) => (
  <div className="empty">
    <div className="line">
      <span className="spin" />
      <span>{text}</span>
    </div>
  </div>
);

export function DialogHost() {
  const dialog = useStore((s) => s.dialog);
  const t = useT();
  const [text, setText] = useState('');
  const input = useRef<HTMLInputElement>(null);
  const first = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    setText(dialog?.input?.value ?? '');
    if (!dialog) return;
    const id = window.setTimeout(() => {
      if (input.current) {
        input.current.focus();
        input.current.select();
      } else first.current?.focus();
    }, 0);
    return () => window.clearTimeout(id);
  }, [dialog]);

  if (!dialog) return null;
  const accept = () => dialog.resolve(dialog.input ? text.trim() || null : 'ok');
  return (
    <div
      className="overlay"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) dialog.resolve(null);
      }}
      onKeyDown={(e) => {
        if (e.key === 'Escape') dialog.resolve(null);
      }}
    >
      <form
        className="dialog"
        role="dialog"
        aria-modal="true"
        aria-label={dialog.title}
        onSubmit={(e) => {
          e.preventDefault();
          if (!dialog.choices) accept();
        }}
      >
        <h3>{dialog.title}</h3>
        {dialog.body ? <p>{dialog.body}</p> : null}
        {dialog.input ? (
          <input ref={input} className="field ltr" dir="ltr" aria-label={dialog.input.label} placeholder={dialog.input.label} value={text} onChange={(e) => setText(e.target.value)} spellCheck={false} autoComplete="off" />
        ) : null}
        {dialog.choices ? (
          <div className="stack">
            {dialog.choices.map((c, i) => (
              <button key={c.id} ref={i === 0 ? first : undefined} type="button" className={'choice' + (c.danger ? ' danger' : '')} onClick={() => dialog.resolve(c.id)}>
                <b>{c.label}</b>
                {c.hint ? <span>{c.hint}</span> : null}
              </button>
            ))}
          </div>
        ) : null}
        <div className="acts">
          <button type="button" className="btn" ref={dialog.choices || dialog.input ? undefined : first} onClick={() => dialog.resolve(null)}>
            {t('app.cancel')}
          </button>
          {dialog.choices ? null : (
            <button type="submit" className={'btn ' + (dialog.confirm?.danger ? 'danger' : 'primary')}>
              {dialog.confirm?.label ?? t('app.ok')}
            </button>
          )}
        </div>
      </form>
    </div>
  );
}

export function Toasts() {
  const toasts = useStore((s) => s.toasts);
  return (
    <div className="toasts" role="status" aria-live="polite">
      {toasts.map((x) => (
        <div key={x.id} className={'toast ' + x.kind}>
          {x.text}
        </div>
      ))}
    </div>
  );
}
