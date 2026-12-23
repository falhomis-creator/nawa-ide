// Spec-Kit verify, streamed: pick a spec, a task and one of its verify commands; output arrives while the command
// runs, and it can be stopped. The command text always comes from tasks.md on the server, never from this page.
import { useEffect, useRef, useState } from 'react';
import { ApiError, sse } from '../api/client';
import * as ws from '../api/workspace';
import { useT } from '../i18n';
import type { RegionProps } from '../app/registry';
import { ask, bumpTree } from '../app/store';
import { Busy, Empty, Icon } from '../app/ui';

const message = (e: unknown, fallback: string) => (e instanceof ApiError && e.status ? e.message : fallback);

export default function Verify({ root }: RegionProps) {
  const t = useT();
  const [specs, setSpecs] = useState<ws.SpecSummary[] | null>(null);
  const [spec, setSpec] = useState('');
  const [tasks, setTasks] = useState<ws.SpecTask[]>([]);
  const [task, setTask] = useState('');
  const [index, setIndex] = useState(0);
  const [output, setOutput] = useState('');
  const [job, setJob] = useState<string | null>(null);
  const [result, setResult] = useState<ws.VerifyResult | null>(null);
  const [error, setError] = useState('');
  const closeStream = useRef<(() => void) | null>(null);
  const pane = useRef<HTMLPreElement>(null);

  useEffect(() => {
    let live = true;
    ws.specs(root)
      .then((r) => {
        if (!live) return;
        setSpecs(r.specs);
        setSpec((s) => s || r.specs[r.specs.length - 1]?.id || '');
      })
      .catch((e) => live && (setSpecs([]), setError(message(e, t('app.offline')))));
    return () => {
      live = false;
      closeStream.current?.();
    };
  }, [root, t]);

  useEffect(() => {
    if (!spec) return;
    let live = true;
    ws.spec(root, spec)
      .then((r) => {
        if (!live) return;
        const runnable = r.tasks.filter((x) => x.verify.length);
        setTasks(runnable);
        setTask((runnable.find((x) => x.done < x.total) ?? runnable[0])?.key ?? ''); // the first unfinished task
        setIndex(0);
      })
      .catch((e) => live && setError(message(e, t('app.error'))));
    return () => {
      live = false;
    };
  }, [root, spec]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const el = pane.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [output]);

  const chosen = tasks.find((x) => x.key === task);
  const command = chosen?.verify[index] ?? '';

  const start = async (confirm = false): Promise<void> => {
    if (!command || job) return;
    setError('');
    setResult(null);
    setOutput('');
    try {
      const started = await ws.verifyStart({ root, spec, task, index, command, confirm: confirm || undefined });
      setJob(started.job);
      closeStream.current = sse(
        `/api/speckit/verify/${started.job}/stream`,
        {},
        {
          output: (d: { text: string }) => setOutput((o) => o + d.text),
          done: (r: ws.VerifyResult) => {
            closeStream.current?.();
            closeStream.current = null;
            setResult(r);
            setJob(null);
            bumpTree(); // a verify command may write files (builds, snapshots)
          },
        },
        () => {
          setJob(null);
          setError(t('app.offline'));
        },
      );
    } catch (e) {
      if (e instanceof ApiError && e.info.needs_confirm) {
        const agreed = await ask({ title: t('verify.confirm'), body: `${String(e.info.reason ?? '')}\n${command}`, confirm: { label: t('verify.confirm.run'), danger: true } });
        if (agreed !== null) return start(true);
        return;
      }
      setError(message(e, t('app.error')));
    }
  };

  const stop = () => {
    if (job) void ws.verifyStop(job).catch((e) => setError(message(e, t('app.error'))));
  };

  if (!specs) return <Busy text={t('app.loading')} />;
  if (!specs.length) return <Empty title={error ? t('drawer.verify') : t('verify.none')}>{error ? <p>{error}</p> : null}</Empty>;
  return (
    <div className="fill" style={{ display: 'flex', flexDirection: 'column' }}>
      <div className="verify-bar">
        <select value={spec} aria-label={t('verify.spec')} title={t('verify.spec')} disabled={!!job} onChange={(e) => setSpec(e.target.value)}>
          {specs.map((s) => (
            <option key={s.id} value={s.id}>{s.id}</option>
          ))}
        </select>
        <select value={task} aria-label={t('verify.task')} title={t('verify.task')} disabled={!!job || !tasks.length} onChange={(e) => (setTask(e.target.value), setIndex(0))}>
          {tasks.map((x) => (
            <option key={x.key} value={x.key}>{`${x.key} — ${x.title} (${x.done}/${x.total})`}</option>
          ))}
        </select>
        {chosen && chosen.verify.length > 1 ? (
          <select value={index} aria-label={t('verify.command')} title={t('verify.command')} disabled={!!job} onChange={(e) => setIndex(Number(e.target.value))} className="mono ltr">
            {chosen.verify.map((c, i) => (
              <option key={i} value={i}>{c.length > 60 ? c.slice(0, 60) + '…' : c}</option>
            ))}
          </select>
        ) : null}
        {job ? (
          <button type="button" className="btn danger" onClick={stop}>
            <span className="line"><Icon name="stop" small />{t('verify.stop')}</span>
          </button>
        ) : (
          <button type="button" className="btn primary" disabled={!command} onClick={() => void start()}>
            <span className="line"><Icon name="play" small />{t('verify.start')}</span>
          </button>
        )}
        {job ? <span className="pill busy"><span className="spin" />{t('verify.running')}</span> : null}
        {result ? (
          <span className={'pill ' + (result.ok ? 'ok' : 'err')}>
            {t(result.stopped ? 'verify.stopped' : result.ok ? 'verify.passed' : 'verify.failed')}
            {result.exit_code !== null && !result.stopped ? ' · ' + t('verify.exit', { code: result.exit_code }) : ''}
            {' · ' + t('verify.duration', { s: (result.duration_ms / 1000).toFixed(1) })}
          </span>
        ) : null}
      </div>
      {command ? <div className="pad mono ltr muted clip" title={command}>$ {command}</div> : <div className="pad faint">{tasks.length ? t('verify.noCommands') : t('verify.hint')}</div>}
      {error ? <div className="note err">{error}</div> : null}
      <div className="drawer-body">
        <pre className="out mono" ref={pane}>{output || (result ? result.output || result.error || '' : '')}</pre>
      </div>
    </div>
  );
}
