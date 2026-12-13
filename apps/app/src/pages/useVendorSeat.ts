import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiClientError } from '../api/client';
import { seatLocator, vendorApi, type ReplyAttempt, type VendorReply, type VendorSeat } from '../api/vendor';

export function openTurn(seat: VendorSeat | null, now = Date.now()) {
  if (seat?.status !== 'WaitingHuman' || !seat.turnRef || !seatLocator.test(seat.turnRef) || !seat.turnDeadlineAt) return false;
  return Date.parse(seat.turnDeadlineAt) > now;
}

const accessDenied = (error: unknown) => error instanceof ApiClientError && error.status === 403;

export function useVendorClock(active: boolean) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (!active) return;
    const tick = () => setNow(Date.now());
    tick();
    const clock = setInterval(() => { if (!document.hidden) tick(); }, 500);
    document.addEventListener('visibilitychange', tick);
    document.addEventListener('resume', tick);
    window.addEventListener('focus', tick);
    return () => {
      clearInterval(clock);
      document.removeEventListener('visibilitychange', tick);
      document.removeEventListener('resume', tick);
      window.removeEventListener('focus', tick);
    };
  }, [active]);
  return now;
}

export function useVendorSeat(id: string, token: string | null, onDenied: () => void, onSaved: () => void) {
  const [seat, setSeat] = useState<VendorSeat | null>(null);
  const [connection, setConnection] = useState<'loading' | 'connected' | 'interrupted'>('loading');
  const [pending, setPending] = useState(false);
  const [sending, setSending] = useState(false);
  const [notice, setNotice] = useState('');
  const actions = useRef<{ refresh: () => void; send: (reply?: VendorReply) => void } | null>(null);

  useEffect(() => {
    if (!token) return;
    const controller = new AbortController();
    const { signal } = controller;
    let snapshot: VendorSeat | null = null;
    let intent: ReplyAttempt | undefined;
    let busy = false;
    let refreshing = false;
    let queued: { reply?: VendorReply } | undefined;
    let connected = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    setSeat(null);
    setConnection('loading');
    setPending(false);
    setSending(false);
    setNotice('');

    function deny() {
      setSeat(null);
      setPending(false);
      setSending(false);
      controller.abort();
      onDenied();
    }

    function schedule() {
      clearTimeout(timer);
      if (signal.aborted || document.hidden || !navigator.onLine) return;
      if (snapshot && !['Active', 'WaitingHuman', 'ProcessingHuman'].includes(snapshot.status) && !intent) return;
      const remaining = snapshot?.turnDeadlineAt ? Date.parse(snapshot.turnDeadlineAt) - Date.now() : 0;
      timer = setTimeout(() => { void refresh(); }, remaining > 0 ? Math.min(remaining + 20, 2500) : 2500);
    }

    async function hydrate() {
      try {
        const current = await vendorApi.read(id, token!, AbortSignal.any([signal, AbortSignal.timeout(9000)]));
        if (signal.aborted) return;
        connected = navigator.onLine;
        snapshot = current;
        setSeat(current);
        setConnection(connected ? 'connected' : 'interrupted');
      } catch (error) {
        if (signal.aborted) return;
        if (accessDenied(error)) { deny(); return; }
        connected = false;
        setConnection('interrupted');
      }
    }

    async function refresh() {
      if (busy || signal.aborted) return;
      clearTimeout(timer);
      busy = true;
      refreshing = true;
      await hydrate();
      refreshing = false;
      busy = false;
      const next = queued;
      queued = undefined;
      if (next) void send(next.reply);
      else schedule();
    }

    async function send(reply?: VendorReply) {
      if (signal.aborted || !navigator.onLine) return;
      if (busy) {
        if (refreshing && !queued) queued = { reply };
        return;
      }
      if (reply) {
        if (intent || !connected || !openTurn(snapshot) || snapshot?.turnRef !== reply.turnRef) {
          void refresh();
          return;
        }
        intent = { key: crypto.randomUUID(), body: JSON.stringify(reply) };
      }
      if (!intent) return;
      busy = true;
      clearTimeout(timer);
      setPending(true);
      setSending(true);
      setNotice('');
      try {
        const result = await vendorApi.reply(id, token!, intent, AbortSignal.any([signal, AbortSignal.timeout(50_000)]));
        if (signal.aborted) return;
        if (result.status === 202) {
          setNotice('The reply was accepted and is still processing. Retry the same reply to check its result.');
        } else {
          intent = undefined;
          setPending(false);
          setNotice('Reply recorded.');
          onSaved();
        }
      } catch (error) {
        if (signal.aborted) return;
        if (accessDenied(error)) { deny(); return; }
        if (error instanceof ApiClientError && error.status === 409 && error.body.code !== 'IN_FLIGHT') {
          intent = undefined;
          setPending(false);
          setNotice('The turn changed or closed. Your unsent draft was kept.');
        } else if (error instanceof ApiClientError && error.status === 422) {
          intent = undefined;
          setPending(false);
          setNotice('The reply was not accepted. Review your terms and the current turn.');
        } else {
          setNotice('The reply could not be confirmed. Retry the same reply to recover its saved result.');
        }
      } finally {
        // A replay can describe an older turn. Always load the current restricted view.
        if (!signal.aborted) {
          await hydrate();
          if (!signal.aborted) setSending(false);
        }
        busy = false;
        schedule();
      }
    }

    const visible = () => {
      if (document.hidden) clearTimeout(timer);
      else void refresh();
    };
    const offline = () => {
      connected = false;
      clearTimeout(timer);
      setConnection('interrupted');
    };
    const pause = () => clearTimeout(timer);
    const thaw = () => { if (navigator.onLine) void refresh(); };
    const resume = () => { if (!document.hidden) thaw(); };
    actions.current = { refresh: resume, send: reply => { void send(reply); } };
    document.addEventListener('visibilitychange', visible);
    document.addEventListener('freeze', pause);
    document.addEventListener('resume', thaw);
    window.addEventListener('focus', resume);
    window.addEventListener('online', resume);
    window.addEventListener('offline', offline);
    void refresh();
    return () => {
      actions.current = null;
      controller.abort();
      clearTimeout(timer);
      document.removeEventListener('visibilitychange', visible);
      document.removeEventListener('freeze', pause);
      document.removeEventListener('resume', thaw);
      window.removeEventListener('focus', resume);
      window.removeEventListener('online', resume);
      window.removeEventListener('offline', offline);
    };
  }, [id, token, onDenied, onSaved]);

  return {
    seat, connection, pending, sending, notice,
    refresh: useCallback(() => actions.current?.refresh(), []),
    send: (reply?: VendorReply) => actions.current?.send(reply),
  };
}
