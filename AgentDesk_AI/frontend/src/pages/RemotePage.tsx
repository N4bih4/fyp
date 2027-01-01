import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from 'react';
import { QRCodeSVG } from 'qrcode.react';
import { remoteApi, type RemoteStatus } from '../api';

const plain = (e: unknown) => (e instanceof Error ? e.message : String(e)).replace(/^Request failed \(\d+\): /, '');
const CARD = 'rounded-xl border border-slate-200 bg-white p-5 shadow-sm';
const PRIMARY = 'rounded-lg bg-blue-700 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50';
const SECONDARY = 'rounded-lg bg-white px-4 py-2 text-sm font-semibold text-slate-700 ring-1 ring-inset ring-slate-300 disabled:opacity-50';
const DANGER = 'rounded-lg bg-white px-4 py-2 text-sm font-semibold text-red-700 ring-1 ring-inset ring-red-300 disabled:opacity-50';
const RESULT: Record<string, string> = { completed: 'Done', failed: 'Failed', cancelled: 'Stopped', running: 'Running' };

function Step({ n, children }: { n: number; children: ReactNode }) {
  return (
    <li className="flex items-start gap-3 text-sm">
      <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-blue-700 text-xs font-bold text-white" aria-hidden="true">{n}</span>
      <span className="pt-0.5">{children}</span>
    </li>
  );
}

/** Seconds left on the code, ticking. */
function useSecondsLeft(iso: string | undefined): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!iso) return;
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, [iso]);
  return iso ? Math.max(0, Math.round((new Date(iso).getTime() - now) / 1000)) : 0;
}

/** Control this PC from the phone app: switch it on, sign in, scan the QR code. */
export function RemotePage() {
  const [status, setStatus] = useState<RemoteStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [server, setServer] = useState('');
  const [showLogin, setShowLogin] = useState(false);
  const left = useSecondsLeft(status?.pairing?.expires_at);

  const load = useCallback(async () => {
    try {
      const next = await remoteApi.status();
      setStatus(next);
      setEmail((old) => old || next.email || '');
      setServer((old) => old || next.server_url);
    } catch (e) {
      setError(plain(e));
    }
  }, []);
  useEffect(() => {
    void load();
    const t = window.setInterval(() => void load(), 2000);
    return () => window.clearInterval(t);
  }, [load]);

  const act = async (work: () => Promise<RemoteStatus>): Promise<boolean> => {
    setBusy(true);
    setError(null);
    try {
      setStatus(await work());
      return true;
    } catch (e) {
      setError(plain(e));
      return false;
    } finally {
      setBusy(false);
    }
  };

  const login = (e: FormEvent) => {
    e.preventDefault();
    void act(() => remoteApi.login(email.trim(), password, server.trim())).then((ok) => { if (ok) { setPassword(''); setShowLogin(false); } });
  };

  if (!status) return <p className="text-sm text-slate-500">{error ?? 'Loading…'}</p>;
  const on = status.enabled || showLogin;
  const codeOver = Boolean(status.pairing) && (left === 0 || ['expired', 'rejected'].includes(status.pairing!.status));
  const step = !on ? 'off' : status.pairing && !(codeOver && status.paired) ? 'code' : status.paired ? 'paired' : status.signed_in ? 'again' : 'login';
  const toggle = () => {
    if (on) { setShowLogin(false); void act(() => remoteApi.enabled(false)); } else if (status.paired) void act(() => remoteApi.enabled(true)); else setShowLogin(true);
  };

  return (
    <div className="flex flex-col gap-6" data-testid="remote-page" data-step={step}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">Remote</h2>
          <p className="text-sm text-slate-500">Control this PC from the app on your phone.</p>
        </div>
        <button type="button" role="switch" aria-checked={on} aria-label="Remote" disabled={busy} onClick={toggle} data-testid="remote-switch"
          className={`flex items-center gap-3 rounded-full px-4 py-2 text-sm font-semibold disabled:opacity-50 ${on ? 'bg-emerald-600 text-white' : 'bg-slate-100 text-slate-700 ring-1 ring-inset ring-slate-300'}`}>
          <span className="h-3 w-3 rounded-full bg-current" aria-hidden="true" />
          {on ? 'On' : 'Off'}
        </button>
      </div>

      {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}
      {status.error && on && <p role="status" className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">{status.error}</p>}

      {step === 'off' && (
        <section className={CARD}>
          <h3 className="font-semibold">Remote is off</h3>
          <p className="mt-1 text-sm text-slate-600">Your phone cannot reach this PC. Switch Remote on to connect it.</p>
          <ol className="mt-4 flex flex-col gap-3">
            <Step n={1}>Switch Remote on and sign in with the account you use in the phone app.</Step>
            <Step n={2}>Scan the QR code with the phone app.</Step>
            <Step n={3}>Write a command on the phone, for example “open notepad”. It runs here.</Step>
          </ol>
        </section>
      )}

      {step === 'login' && (
        <section className={CARD} aria-labelledby="remote-login">
          <h3 id="remote-login" className="font-semibold">Sign in</h3>
          <p className="mt-1 text-sm text-slate-600">Use the same email and password as in the phone app. The password is not saved on this PC.</p>
          <form onSubmit={login} className="mt-4 flex max-w-md flex-col gap-3">
            <label className="text-sm font-medium">Email
              <input type="email" required autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} className="mt-1 w-full rounded border p-2 font-normal" />
            </label>
            <label className="text-sm font-medium">Password
              <input type="password" required autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} className="mt-1 w-full rounded border p-2 font-normal" />
            </label>
            <details className="text-sm text-slate-600">
              <summary className="cursor-pointer">Server address</summary>
              <input aria-label="Server address" value={server} onChange={(e) => setServer(e.target.value)} className="mt-2 w-full rounded border p-2" />
              <p className="mt-1 text-xs">The phone app must use the same server.</p>
            </details>
            <button type="submit" disabled={busy} className={`${PRIMARY} self-start`}>{busy ? 'Signing in…' : 'Sign in and show QR code'}</button>
          </form>
        </section>
      )}

      {step === 'code' && status.pairing && (
        <section className={CARD} aria-labelledby="remote-code">
          <h3 id="remote-code" className="font-semibold">Connect your phone</h3>
          {codeOver ? (
            <div className="mt-3">
              <p className="text-sm text-slate-600">{status.pairing.status === 'rejected' ? 'The phone said no to this PC.' : 'This code has expired.'} Show a new one to try again.</p>
              <button type="button" disabled={busy} onClick={() => void act(remoteApi.code)} className={`mt-4 ${PRIMARY}`}>Show a new code</button>
            </div>
          ) : (
            <div className="mt-4 flex flex-col items-center gap-6 sm:flex-row sm:items-start">
              {/* always dark on white: phone cameras do not read an inverted code reliably */}
              <div className="shrink-0 rounded-xl p-4" style={{ background: '#ffffff' }} data-testid="remote-qr">
                <QRCodeSVG value={status.pairing.qr} size={232} level="M" bgColor="#ffffff" fgColor="#000000" title="QR code for the phone app" />
              </div>
              <div className="flex flex-col gap-4">
                <ol className="flex flex-col gap-3">
                  <Step n={1}>Open the app on your phone and go to the QR scanner.</Step>
                  <Step n={2}>Point the camera at this code.</Step>
                  <Step n={3}>Tap <strong>Approve</strong> on the phone.</Step>
                </ol>
                {status.pairing.short_code && (
                  <div>
                    <p className="text-sm text-slate-600">Camera not working? Type this code in the app:</p>
                    <p className="mt-1 font-mono text-2xl font-bold tracking-widest" data-testid="remote-short-code">{status.pairing.short_code}</p>
                  </div>
                )}
                <p className="text-sm text-slate-600" role="status">
                  {status.pairing.status === 'claimed' ? 'Scanned. Waiting for Approve on the phone…' : `Valid for ${Math.floor(left / 60)}:${String(left % 60).padStart(2, '0')}`}
                </p>
              </div>
            </div>
          )}
        </section>
      )}

      {step === 'again' && (
        <section className={CARD}>
          <p className="text-sm text-slate-600">No phone is connected.</p>
          <button type="button" disabled={busy} onClick={() => void act(remoteApi.code)} className={`mt-3 ${PRIMARY}`}>Show QR code</button>
        </section>
      )}

      {step === 'paired' && (
        <section className={CARD} aria-labelledby="remote-paired">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h3 id="remote-paired" className="font-semibold">{status.device_name}</h3>
              <p className="text-sm text-slate-600">{status.email}</p>
            </div>
            <span data-testid="remote-connected" className={`rounded-full border px-3 py-1 text-xs font-semibold ${status.connected ? 'border-emerald-300 bg-emerald-100 text-emerald-800' : 'border-amber-300 bg-amber-100 text-amber-800'}`}>
              {status.connected ? 'Connected' : 'Connecting…'}
            </span>
          </div>
          {status.stopped && (
            <div className="mt-4 rounded-lg bg-amber-50 p-3 text-sm text-amber-900" role="alert">
              <p>Emergency Stop was pressed on the phone. New commands are refused.</p>
              <button type="button" disabled={busy} onClick={() => void act(remoteApi.resume)} className={`mt-2 ${PRIMARY}`}>Resume</button>
            </div>
          )}
          <h4 className="mt-5 text-sm font-semibold">Commands from the phone</h4>
          {status.recent.length === 0 ? (
            <p className="mt-1 text-sm text-slate-600">None yet. Write “open notepad” in the app to try it.</p>
          ) : (
            <ul className="mt-2 flex flex-col gap-2">
              {status.recent.map((r) => (
                <li key={r.at + r.command} className="flex items-center justify-between gap-3 rounded-lg bg-slate-50 px-3 py-2 text-sm">
                  <span className="min-w-0 break-words">{r.command}</span>
                  <span className={`shrink-0 text-xs font-semibold ${r.status === 'completed' ? 'text-emerald-800' : r.status === 'failed' ? 'text-red-800' : 'text-slate-500'}`}>{RESULT[r.status] ?? r.status}</span>
                </li>
              ))}
            </ul>
          )}
          <p className="mt-4 text-xs text-slate-500">Risky actions, like deleting a file or shutting down, wait until you allow them on the phone or on this screen.</p>
          <div className="mt-4 flex flex-wrap gap-2">
            {status.signed_in && <button type="button" disabled={busy} onClick={() => void act(remoteApi.code)} className={SECONDARY}>Connect another phone</button>}
            <button type="button" disabled={busy} onClick={() => void act(remoteApi.disconnect)} className={DANGER} data-testid="remote-disconnect">Disconnect phone</button>
          </div>
        </section>
      )}
    </div>
  );
}
