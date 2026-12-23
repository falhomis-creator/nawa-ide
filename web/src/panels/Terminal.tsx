// Terminal drawer: xterm.js tabs over the hub's PTY sessions. Each connection redeems a single-use ticket; the
// transport is a WebSocket, or SSE + POST when WebSocket is unavailable. Sessions live on the server, so a dropped
// connection (or a hidden drawer) reconnects and replays from the session's buffer.
import { FitAddon } from '@xterm/addon-fit';
import { Terminal as XTerm } from '@xterm/xterm';
import '@xterm/xterm/css/xterm.css';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError, b64ToBytes, sse } from '../api/client';
import * as ws from '../api/workspace';
import { useT } from '../i18n';
import { chatLink } from '../app/links';
import { token } from '../app/prefs';
import type { RegionProps } from '../app/registry';
import { toast, useStore } from '../app/store';
import { Empty, Icon, IconButton } from '../app/ui';

const RETRY_MS = [400, 1000, 2000, 4000, 8000];
const terms = new Map<string, XTerm>(); // session id → live xterm, for "send to chat"
const message = (e: unknown, fallback: string) => (e instanceof ApiError && e.status ? e.message : fallback);

function palette() {
  const ansi = (n: number) => token(`--ansi-${n}`);
  return {
    background: token('--bg'), foreground: token('--text'), cursor: token('--accent'), cursorAccent: token('--bg'), selectionBackground: token('--sel'),
    black: ansi(0), red: ansi(1), green: ansi(2), yellow: ansi(3), blue: ansi(4), magenta: ansi(5), cyan: ansi(6), white: ansi(7),
    brightBlack: ansi(8), brightRed: ansi(9), brightGreen: ansi(10), brightYellow: ansi(11), brightBlue: ansi(12), brightMagenta: ansi(13), brightCyan: ansi(14), brightWhite: ansi(15),
  };
}

type Link = 'connecting' | 'open' | 'retrying' | 'lost';

function Session({ id, visible, forceSse, onExit }: { id: string; visible: boolean; forceSse: boolean; onExit: (code: number | null) => void }) {
  const t = useT();
  const host = useRef<HTMLDivElement>(null);
  const theme = useStore((s) => s.prefs.theme);
  const [link, setLink] = useState<Link>('connecting');
  const [round, setRound] = useState(0); // bumped by the "reconnect" button
  const term = useRef<XTerm | null>(null);
  const fit = useRef<FitAddon | null>(null);
  const exited = useRef(false);

  const refit = useCallback(() => {
    const el = host.current;
    if (!el || !fit.current || el.offsetWidth < 40 || el.offsetHeight < 20) return; // hidden: keep the last size
    try {
      fit.current.fit();
    } catch {
      /* not laid out yet */
    }
  }, []);

  // the xterm instance lives as long as the tab
  useEffect(() => {
    const x = new XTerm({ fontFamily: '"Cascadia Mono", Consolas, "DejaVu Sans Mono", monospace', fontSize: 13, cursorBlink: true, scrollback: 5000, theme: palette() });
    const f = new FitAddon();
    x.loadAddon(f);
    x.open(host.current as HTMLDivElement);
    term.current = x;
    fit.current = f;
    terms.set(id, x);
    const watch = new ResizeObserver(() => refit());
    watch.observe(host.current as HTMLDivElement);
    return () => {
      watch.disconnect();
      terms.delete(id);
      x.dispose();
      term.current = null;
    };
  }, [id, refit]);

  useEffect(() => {
    if (term.current) term.current.options.theme = palette();
  }, [theme]);

  useEffect(() => {
    if (!visible) return;
    refit();
    term.current?.focus();
  }, [visible, refit]);

  // the connection: ticket → WebSocket (or SSE), with reconnection from the server-side buffer
  useEffect(() => {
    const x = term.current;
    if (!x) return;
    let disposed = false;
    let attempt = 0;
    let timer = 0;
    let socket: WebSocket | null = null;
    let closeStream: (() => void) | null = null;
    let useSse = forceSse;
    let posting: Promise<unknown> = Promise.resolve(); // SSE mode: keystrokes are POSTed one after another, in order
    const encoder = new TextEncoder();

    const finish = (code: number | null) => {
      exited.current = true;
      onExit(code);
    };
    const retry = () => {
      if (disposed || exited.current) return;
      socket = null;
      closeStream?.();
      closeStream = null;
      if (attempt >= RETRY_MS.length) return setLink('lost');
      setLink('retrying');
      timer = window.setTimeout(() => void connect(), RETRY_MS[attempt++]);
    };
    const connect = async () => {
      let ticket: ws.Ticket;
      try {
        ticket = await ws.termTicket(id);
      } catch (e) {
        if (disposed) return;
        if (e instanceof ApiError && e.status === 404) return finish(null); // the session is gone (closed or swept)
        return retry();
      }
      if (disposed) return;
      if (!ticket.transports.websocket) useSse = true;
      if (useSse) {
        closeStream = sse(
          ticket.stream,
          { ticket: ticket.ticket },
          {
            snapshot: (d: { data: string; alive: boolean; exit_code: number | null }) => {
              attempt = 0;
              setLink('open');
              x.reset();
              x.write(b64ToBytes(d.data));
              if (!d.alive) finish(d.exit_code);
              refit();
              void ws.termResize(id, x.cols, x.rows).catch(() => undefined);
            },
            output: (d: { data: string }) => x.write(b64ToBytes(d.data)),
            exit: (d: { code: number | null }) => finish(d.code),
            lagged: () => retry(),
          },
          retry,
        );
        return;
      }
      let opened = false;
      const sock = new WebSocket(`${window.location.protocol === 'https:' ? 'wss' : 'ws'}://${window.location.host}${ticket.ws}?ticket=${encodeURIComponent(ticket.ticket)}`);
      sock.binaryType = 'arraybuffer';
      socket = sock;
      sock.onopen = () => {
        opened = true;
      };
      sock.onmessage = (ev) => {
        if (typeof ev.data !== 'string') return x.write(new Uint8Array(ev.data as ArrayBuffer));
        let msg: { type?: string; alive?: boolean; exit_code?: number | null; code?: number | null };
        try {
          msg = JSON.parse(ev.data);
        } catch {
          return;
        }
        if (msg.type === 'snapshot') {
          attempt = 0;
          setLink('open');
          x.reset(); // the buffer follows as binary frames
          if (msg.alive === false) finish(msg.exit_code ?? null);
          refit();
          sock.send(JSON.stringify({ type: 'resize', cols: x.cols, rows: x.rows }));
        } else if (msg.type === 'exit') finish(msg.code ?? null);
      };
      sock.onclose = () => {
        if (disposed || socket !== sock) return;
        if (!opened) useSse = true; // the upgrade itself failed (proxy, missing library): fall back for this tab
        retry();
      };
    };

    const onData = x.onData((data) => {
      if (exited.current) return;
      if (socket && socket.readyState === WebSocket.OPEN) socket.send(encoder.encode(data));
      else if (useSse) posting = posting.then(() => ws.termInput(id, data)).catch(() => undefined);
    });
    const onResize = x.onResize(({ cols, rows }) => {
      if (exited.current) return;
      if (socket && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: 'resize', cols, rows }));
      else if (useSse) void ws.termResize(id, cols, rows).catch(() => undefined);
    });
    setLink('connecting');
    void connect();
    return () => {
      disposed = true;
      window.clearTimeout(timer);
      onData.dispose();
      onResize.dispose();
      closeStream?.();
      if (socket) {
        const s = socket;
        socket = null;
        s.close();
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, round, forceSse]);

  return (
    <div className="fill" hidden={!visible}>
      <div className="term-host" ref={host} />
      {link === 'open' ? null : (
        <div className="toasts" style={{ position: 'absolute', insetBlockEnd: 8, insetInlineEnd: 12 }}>
          <div className={'toast' + (link === 'lost' ? ' err' : '')}>
            <span className="line">
              {link === 'lost' ? null : <span className="spin" />}
              {t(link === 'connecting' ? 'term.connecting' : link === 'retrying' ? 'term.reconnecting' : 'term.lost')}
              {link === 'lost' ? (
                <button type="button" className="tbtn" onClick={() => setRound((n) => n + 1)}>
                  {t('term.reconnect')}
                </button>
              ) : null}
            </span>
          </div>
        </div>
      )}
    </div>
  );
}

export default function TerminalPanel({ root, active }: RegionProps) {
  const t = useT();
  const [list, setList] = useState<ws.TermInfo[] | null>(null);
  const [current, setCurrent] = useState<string | null>(null);
  const [exits, setExits] = useState<Record<string, number | null>>({});
  const [noWs, setNoWs] = useState(false);
  const [error, setError] = useState('');
  const started = useRef(false);

  const create = useCallback(async () => {
    try {
      const made = await ws.termCreate(root, 100, 28);
      setList((l) => [...(l ?? []), made]);
      setCurrent(made.id);
    } catch (e) {
      // 409 on create is the session limit: say it in the owner's language
      toast('err', e instanceof ApiError && e.status === 409 ? t('term.limit') : message(e, t('app.error')));
    }
  }, [root, t]);

  useEffect(() => {
    let live = true;
    ws.termList(root)
      .then((r) => {
        if (!live) return;
        setNoWs(!r.transports.websocket);
        setList(r.terminals);
        setCurrent((c) => c ?? r.terminals[r.terminals.length - 1]?.id ?? null);
        setExits(Object.fromEntries(r.terminals.filter((x) => !x.alive).map((x) => [x.id, x.exit_code])));
        // opening the drawer on a project with no terminal starts one: that is what the drawer is for
        if (!r.terminals.length && !started.current) {
          started.current = true;
          void create();
        }
      })
      .catch((e) => live && setError(message(e, t('app.offline'))));
    return () => {
      live = false;
    };
  }, [root, create, t]);

  const close = async (id: string) => {
    try {
      await ws.termClose(id);
    } catch (e) {
      if (!(e instanceof ApiError) || e.status !== 404) return toast('err', message(e, t('app.error')));
    }
    setList((l) => {
      const next = (l ?? []).filter((x) => x.id !== id);
      setCurrent((c) => (c === id ? (next[next.length - 1]?.id ?? null) : c));
      return next;
    });
  };

  /** Deposit the selection (when there is one) and open the chat with an @terminal mention in the composer. */
  const sendToChat = async () => {
    if (!current) return;
    const picked = terms.get(current)?.getSelection() ?? '';
    try {
      if (picked.trim()) await ws.termSelection(current, picked);
      window.location.assign(chatLink(`@terminal:${current}${picked.trim() ? ':sel' : ''} `));
    } catch (e) {
      toast('err', message(e, t('app.error')));
    }
  };

  if (error) return <Empty title={t('drawer.terminal')}><p>{error}</p></Empty>;
  return (
    <div className="fill" style={{ display: 'flex', flexDirection: 'column' }}>
      <div className="drawer-head" role="tablist">
        {(list ?? []).map((s, i) => (
          <span key={s.id} className={'dtab' + (s.id === current ? ' on' : '')} role="tab" tabIndex={0} aria-selected={s.id === current} onClick={() => setCurrent(s.id)} onKeyDown={(e) => e.key === 'Enter' && setCurrent(s.id)} style={{ cursor: 'pointer' }}>
            <span className={'dot' + (s.id in exits ? '' : ' ok')} />
            <span className="mono ltr">{s.title || `sh ${i + 1}`}</span>
            <IconButton icon="close" small label={t('term.close')} onClick={() => void close(s.id)} />
          </span>
        ))}
        <IconButton icon="plus" small label={t('term.new')} onClick={() => void create()} />
        <span className="grow" />
        {noWs ? <span className="pill" title={t('term.fallback')}>SSE</span> : null}
        {current && current in exits ? <span className="pill">{t('term.exited', { code: exits[current] ?? '?' })}</span> : null}
        <IconButton icon="stop" small label={t('term.interrupt')} disabled={!current || current in exits} onClick={() => current && void ws.termSignal(current, 'INT').catch(() => undefined)} />
        <button type="button" className="tbtn" title={t('term.send.title')} disabled={!current} onClick={() => void sendToChat()}>
          <span className="line">
            <Icon name="send" small />
            {t('term.send')}
          </span>
        </button>
      </div>
      <div className="drawer-body">
        {list && !list.length ? (
          <Empty title={t('term.empty')}>
            <button type="button" className="btn" onClick={() => void create()}>
              {t('term.open')}
            </button>
          </Empty>
        ) : null}
        {(list ?? []).map((s) => (
          <Session key={s.id} id={s.id} visible={active && s.id === current} forceSse={noWs} onExit={(code) => setExits((m) => ({ ...m, [s.id]: code }))} />
        ))}
      </div>
    </div>
  );
}
