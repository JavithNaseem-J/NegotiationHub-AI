import { useEffect, useRef, useState } from 'react';
import { api, ApiClientError } from '../api/client';
import { readAuditStream } from '../api/auditStream';
import type { RfqSnapshot, StreamEvent } from '../api/types';

export function isActive(snapshot: RfqSnapshot) {
  return snapshot.status === 'Draft' || snapshot.status === 'Negotiating';
}

function wait(ms: number, signal: AbortSignal) {
  return new Promise<void>(resolve => {
    if (signal.aborted) { resolve(); return; }
    const done = () => {
      clearTimeout(timer);
      signal.removeEventListener('abort', done);
      resolve();
    };
    const timer = setTimeout(done, ms);
    signal.addEventListener('abort', done, { once: true });
  });
}

const denied = (error: unknown) => error instanceof ApiClientError && error.status === 403;
const invalidCursor = (error: unknown) => error instanceof ApiClientError && error.body.code === 'INVALID_EVENT_CURSOR';
const leaseConflict = (error: unknown) => error instanceof ApiClientError && error.status === 409 && error.body.code === 'IN_FLIGHT';
const quotaLimited = (error: unknown) => error instanceof ApiClientError && error.status === 429;
export const MAX_EXECUTION_SLICES = 12;
export const MAX_RECOVERY_RETRIES = 8;
const MAX_TOTAL_EXECUTION_CALLS = MAX_EXECUTION_SLICES + MAX_RECOVERY_RETRIES;

function retryDelayMs(error: ApiClientError, retries: number): number {
  if (error.retryAfterMs !== null) {
    return Math.min(65_000, Math.max(500, error.retryAfterMs));
  }
  return Math.min(12_000, 2_000 * 2 ** retries);
}
type Wave = { event: StreamEvent; at: number };

export function useNegotiation(id: string, token: string) {
  const [snapshot, setSnapshot] = useState<RfqSnapshot | null>(null);
  const [updates, setUpdates] = useState<StreamEvent[]>([]);
  const [waves, setWaves] = useState<Record<string, Wave>>({});
  const [connection, setConnection] = useState('Loading saved RFQ');
  const [execution, setExecution] = useState('');
  const [running, setRunning] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [forbidden, setForbidden] = useState(false);
  const [needsRetry, setNeedsRetry] = useState(false);
  const actions = useRef<{
    execute: () => void; cancel: () => void; hydrate: () => Promise<RfqSnapshot | null>; reconnect: () => void;
    accept: (snapshot: RfqSnapshot) => void;
  } | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    const observer = new AbortController();
    const observationSignal = AbortSignal.any([signal, observer.signal]);
    let current: RfqSnapshot | null = null;
    let cursor = 0;
    let confirmed = 0;
    let requestNumber = 0;
    let appliedRequest = 0;
    let inExecution = false;
    let cancelInFlight = false;
    let cancelAttempt: { expectedVersion: number; key: string } | null = null;
    let openingSnapshot = true;
    let resumeObservation: (() => void) | undefined;
    let waveTimer: ReturnType<typeof setTimeout> | undefined;
    let renderFrame: number | undefined;
    let bufferedEvents: StreamEvent[] = [];
    let bufferedWaves: Record<string, Wave> = {};
    const identities = new Map<number, number>();
    const motionPreference = window.matchMedia('(prefers-reduced-motion: reduce)');
    setConnection('Loading saved RFQ');
    setNeedsRetry(false);
    setRunning(false);
    setCancelling(false);
    setUpdates([]);
    setWaves({});

    function loseAccess() {
      controller.abort();
      setForbidden(true);
      setSnapshot(null);
      setUpdates([]);
      setWaves({});
      setRunning(false);
      setCancelling(false);
    }

    async function hydrate(resync = false, requestSignal = signal) {
      const number = ++requestNumber;
      const fresh = await api.rfq(id, token, AbortSignal.any([requestSignal, AbortSignal.timeout(20_000)]));
      if (!requestSignal.aborted) accept(fresh, number, resync);
      return current;
    }

    function accept(fresh: RfqSnapshot, number: number, resync = false) {
      if (signal.aborted || fresh.id !== id) return;
      // A terminal projection cannot regress even if a stale request finishes later.
      if (current && !isActive(current) && isActive(fresh)) return;
      if (fresh.lastEventCursor < confirmed
        || (fresh.lastEventCursor === confirmed && number < appliedRequest)) return;
      appliedRequest = number;
      confirmed = fresh.lastEventCursor;
      if (openingSnapshot || resync) {
        cursor = confirmed;
        identities.clear();
        for (const event of fresh.events ?? []) identities.set(event.eventId, event.cursor);
        openingSnapshot = false;
      }
      setUpdates(events => events.filter(event => event.cursor > fresh.lastEventCursor));
      current = fresh;
      setSnapshot(fresh);
      if (!isActive(fresh)) {
        observer.abort();
        setConnection('Saved outcome confirmed');
        setNeedsRetry(false);
        setExecution('');
      }
    }

    function publish() {
      renderFrame = undefined;
      if (signal.aborted) return;
      const additions = bufferedEvents.filter(event => event.cursor > (current?.lastEventCursor ?? 0));
      bufferedEvents = [];
      if (additions.length) setUpdates(events => [...events, ...additions]);
      const newWaves = bufferedWaves;
      bufferedWaves = {};
      if (!Object.keys(newWaves).length || motionPreference.matches || document.hidden) return;
      const now = Date.now();
      setWaves(previous => ({
        ...Object.fromEntries(Object.entries(previous).filter(([, wave]) => now - wave.at < 800)),
        ...newWaves,
      }));
      clearTimeout(waveTimer);
      waveTimer = setTimeout(() => setWaves({}), 800);
    }

    function apply(event: StreamEvent) {
      const prior = identities.get(event.eventId);
      if (prior === event.cursor) return;
      if (prior !== undefined || event.cursor !== cursor + 1) throw new Error('Audit sequence changed');
      cursor = event.cursor;
      identities.set(event.eventId, event.cursor);
      confirmed = Math.max(confirmed, cursor);
      if (cursor > (current?.lastEventCursor ?? 0)) bufferedEvents.push(event);
      if (event.delivery === 'live' && !document.hidden && !motionPreference.matches) {
        const key = event.threadId ?? 'rfq';
        const at = Date.now();
        if (event.eventType === 'THREAD_STATUS_CHANGED') bufferedWaves[`${key}:status`] = { event, at };
        if (event.eventType === 'ROUND_RECORDED') {
          const channel = event.payload.actor === 'BUYER_AI' ? 'buyer' : 'vendor';
          bufferedWaves[`${key}:${channel}`] = { event, at };
        }
      }
      // A committed burst advances the cursor immediately and can share one paint.
      renderFrame ??= requestAnimationFrame(publish);
    }

    async function observe() {
      let failures = 0;
      let resync = false;
      while (!observationSignal.aborted) {
        let quietWindow = false;
        try {
          await hydrate(resync, observationSignal);
          if (observationSignal.aborted) return;
          if (!current) throw new Error('RFQ unavailable');
          resync = false;
          const windowSignal = AbortSignal.any([observationSignal, AbortSignal.timeout(20_000)]);
          const started = Date.now();
          const response = await fetch(api.streamRequest(id, token, windowSignal, cursor));
          if (observationSignal.aborted) return;
          if (response.ok) setConnection('Observing committed events');
          for await (const event of readAuditStream(response, id)) {
            if (observationSignal.aborted) return;
            const before = cursor;
            apply(event);
            if (cursor > before) failures = 0;
            if (event.eventType.startsWith('RFQ_STATUS_') && event.payload.newStatus !== 'Negotiating') {
              await hydrate(false, observationSignal);
              if (observationSignal.aborted) return;
            }
          }
          // An ordinary five second window is expected even during quiet human turns.
          quietWindow = Date.now() - started >= 4_500;
          if (quietWindow) failures = 0;
        } catch (error) {
          if (observationSignal.aborted) return;
          if (denied(error)) { loseAccess(); return; }
          resync = invalidCursor(error);
        }
        if (observationSignal.aborted) return;
        if (++failures > 4) {
          setConnection('Observation interrupted');
          setNeedsRetry(true);
          await new Promise<void>(resolve => {
            const done = () => {
              resumeObservation = undefined;
              observationSignal.removeEventListener('abort', done);
              resolve();
            };
            resumeObservation = done;
            observationSignal.addEventListener('abort', done, { once: true });
          });
          if (observationSignal.aborted) return;
          failures = 0;
          setNeedsRetry(false);
          openingSnapshot = true;
          continue;
        }
        if (!quietWindow) setConnection('Reconnecting to audit feed');
        await wait(1_000 * 2 ** (failures - 1) + Math.random() * 200, observationSignal);
        // Hydration covers missed frames on reconnect. Resume from that coherent projection.
        openingSnapshot = true;
      }
    }

    async function execute() {
      if (inExecution || !current || !isActive(current) || signal.aborted) return;
      inExecution = true;
      setRunning(true);
      let slice = 0;
      let retries = 0;
      let calls = 0;
      try {
        while (slice < MAX_EXECUTION_SLICES && calls < MAX_TOTAL_EXECUTION_CALLS && !observationSignal.aborted) {
          setExecution(
            slice === 0
              ? `Execution request in progress (step 1 of ${MAX_EXECUTION_SLICES})`
              : `Continuing negotiation from saved progress (step ${slice + 1} of ${MAX_EXECUTION_SLICES})`,
          );
          try {
            calls += 1;
            const response = await api.execute(id, token, AbortSignal.any([signal, AbortSignal.timeout(90_000)]));
            slice += 1;
            retries = 0;
            if (signal.aborted || observer.signal.aborted) return;
            await hydrate();
            if (observationSignal.aborted) return;
            if (!response.workRemaining) {
              setExecution('Execution request finished');
              return;
            }
            if (slice < MAX_EXECUTION_SLICES && calls < MAX_TOTAL_EXECUTION_CALLS) {
              setExecution(`Committed progress saved (step ${slice} of ${MAX_EXECUTION_SLICES}); continuing.`);
              await wait(500, observationSignal);
            }
          } catch (error) {
            if (signal.aborted) return;
            if (denied(error)) { loseAccess(); return; }
            if (observer.signal.aborted) return;
            const isClaim = leaseConflict(error);
            const isQuota = quotaLimited(error);
            if ((!isClaim && !isQuota) || retries >= MAX_RECOVERY_RETRIES || calls >= MAX_TOTAL_EXECUTION_CALLS) {
              setExecution(
                isClaim || isQuota
                  ? 'Execution paused after bounded retry budget; committed progress is saved. Continue negotiation to resume.'
                  : 'Execution could not be confirmed. Continue to recover from committed progress.',
              );
              void hydrate().catch(err => { if (denied(err) && !signal.aborted) loseAccess(); });
              return;
            }
            const delay = retryDelayMs(error as ApiClientError, retries);
            const waitSeconds = Math.max(1, Math.ceil(delay / 1000));
            setExecution(
              isClaim
                ? `Another request holds the execution claim. Waiting ${waitSeconds}s to retry (${retries + 1} of ${MAX_RECOVERY_RETRIES}).`
                : `Execution quota pause. Waiting ${waitSeconds}s to resume (${retries + 1} of ${MAX_RECOVERY_RETRIES}).`,
            );
            await wait(delay, observationSignal);
            retries += 1;
          }
        }
        if (!observationSignal.aborted) {
          setExecution(
            `Reached the ${MAX_EXECUTION_SLICES}-step continuation limit; committed progress is saved. Select Continue negotiation to resume.`,
          );
        }
      } finally {
        inExecution = false;
        if (!signal.aborted) setRunning(false);
      }
    }

    async function cancel() {
      if (signal.aborted || !current || !isActive(current) || inExecution || cancelInFlight) return;
      if (cancelAttempt && cancelAttempt.expectedVersion !== current.version) cancelAttempt = null;
      const attempt = cancelAttempt ?? { expectedVersion: current.version, key: crypto.randomUUID() };
      cancelAttempt = attempt;
      cancelInFlight = true;
      setCancelling(true);
      try {
        const fresh = await api.cancelRfq(id, token, attempt.expectedVersion, attempt.key, signal);
        cancelAttempt = null;
        accept(fresh, ++requestNumber);
      } catch (error) {
        if (signal.aborted) return;
        if (denied(error)) { loseAccess(); return; }
        const definitive = error instanceof ApiClientError
          && (error.status === 422 || (error.status === 409 && error.body.code !== 'IN_FLIGHT'));
        if (definitive) cancelAttempt = null;
        setExecution(definitive
          ? 'Cancellation was rejected. Refreshing saved progress.'
          : 'Cancellation result is uncertain. Refreshing saved progress; retry cancellation to recover its result.');
        void hydrate().catch(err => { if (denied(err) && !signal.aborted) loseAccess(); });
      } finally {
        cancelInFlight = false;
        if (!signal.aborted) setCancelling(false);
      }
    }

    actions.current = { execute: () => { void execute(); }, cancel: () => { void cancel(); }, reconnect: () => resumeObservation?.(),
      accept: fresh => accept(fresh, ++requestNumber),
      hydrate: () => hydrate().catch(error => {
        if (denied(error) && !signal.aborted) loseAccess();
        return null;
      }),
    };
    void observe();
    const clearWaves = () => {
      if (document.hidden) {
        bufferedWaves = {};
        setWaves({});
      }
    };
    document.addEventListener('visibilitychange', clearWaves);
    return () => {
      controller.abort();
      if (renderFrame !== undefined) cancelAnimationFrame(renderFrame);
      clearTimeout(waveTimer);
      actions.current = null;
      document.removeEventListener('visibilitychange', clearWaves);
    };
  }, [id, token]);

  return { snapshot, updates, waves, connection, execution, running, cancelling, forbidden, needsRetry,
    reconnect: () => actions.current?.reconnect(),
    execute: () => actions.current?.execute(),
    cancel: () => actions.current?.cancel(),
    refresh: () => actions.current?.hydrate(),
    accept: (fresh: RfqSnapshot) => actions.current?.accept(fresh) };
}
