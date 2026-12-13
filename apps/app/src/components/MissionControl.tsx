import { useEffect, useRef, useState } from 'react';
import { roundPayload } from '../api/auditStream';
import type { AuditEvent, RecordedRound, RfqSnapshot, StreamEvent, SupplierThread } from '../api/types';
import { label, money } from '../pages/missionFormat';
import { Card, SelectControl, StatusPill } from './Primitives';

type Wave = { event: StreamEvent; at: number };
const vendorRound = (round: RecordedRound) => round.actor === 'VENDOR_AI' || round.actor === 'HUMAN_VENDOR';
const time = (value: string) => new Date(value).toLocaleTimeString('en-GB', { timeZone: 'UTC' });
const latest = <T,>(items: T[], predicate: (item: T) => boolean) => items.filter(predicate).at(-1);
const blockedOfferPrice = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', currencyDisplay: 'code' });

function PriceHistory({ rounds }: { rounds: RecordedRound[] }) {
  const prices = rounds.filter(vendorRound).flatMap(round => round.unitPrice === null ? [] : [round.unitPrice]);
  if (prices.length < 2) return null;
  const lo = Math.min(...prices);
  const range = Math.max(...prices) - lo || 1;
  const points = prices.map((price, i) => `${2 + i * 96 / (prices.length - 1)},${28 - (price - lo) * 24 / range}`);
  return <figure className="price-history">
    <svg viewBox="0 0 100 32" role="img" aria-label={`Recorded supplier prices: ${prices.map(money).join(', ')}`}>
      <polyline points={points.join(' ')} />
    </svg>
    <figcaption>Supplier price history</figcaption>
  </figure>;
}

const violationLabels: Record<string, string> = {
  EXCEEDS_MAX_BUDGET: 'Exceeds maximum unit price',
  EXCEEDS_MAX_DELIVERY: 'Exceeds maximum delivery days',
  DISALLOWED_PAYMENT_TERMS: 'Payment terms are not allowed',
};
const violationLabel = (code: string) => violationLabels[code] ?? label(code);
const actionLabels: Record<RecordedRound['action'], string> = {
  OFFER: 'submitted an offer', COUNTER_OFFER: 'sent a counteroffer', ACCEPT: 'accepted terms',
  WALK_AWAY: 'walked away', BLOCKED: 'had an offer blocked', TIMEOUT: 'timed out',
};
const policyLabels: Record<string, string> = {
  PASSED: 'Policy passed', BLOCKED: 'Policy blocked', NOT_APPLICABLE: 'No policy check',
};

function Offer({ title, round, flash }: { title: string; round?: RecordedRound; flash?: StreamEvent }) {
  if (!round) return <div className="mission-offer"><strong>{title}</strong><p>No recorded offer</p></div>;
  const pulse = flash && round.actor === flash.payload.actor && round.roundNumber === flash.payload.roundNumber;
  return <div className={`mission-offer${title === 'Supplier offer' ? ' mission-offer-current' : ''}`}>
    <strong>{title} · Round {round.roundNumber}</strong>
    <div className="mission-terms">
      {round.unitPrice !== null && <b>{money(round.unitPrice)} <small>/ unit</small></b>}
      {round.deliveryDays !== null && <span>{round.deliveryDays} days</span>}
      {round.paymentTerms && <span>{label(round.paymentTerms)}</span>}
    </div>
    <div key={pulse ? flash.eventId : 'guardrail'} className={pulse ? 'mission-guardrail rule-highlight' : 'mission-guardrail'}>
      {policyLabels[round.guardrailStatus] ?? label(round.guardrailStatus)}{round.retryUsed && ' · Retry recorded'}
    </div>
    {round.guardrailViolations.length > 0 && <ul className="mission-violations">
      {round.guardrailViolations.map(code => <li key={code}>{violationLabel(code)} <code>{code}</code></li>)}
    </ul>}
  </div>;
}

function SupplierLane({ thread, rounds, waves, updates, draft }: {
  thread: SupplierThread; rounds: RecordedRound[]; waves: Record<string, Wave>; updates: StreamEvent[]; draft: boolean;
}) {
  const buyer = waves[`${thread.id}:buyer`]?.event;
  const vendor = waves[`${thread.id}:vendor`]?.event;
  const statusActivity = waves[`${thread.id}:status`]?.event;
  const threadEvents = updates.filter(event => event.threadId === thread.id);
  const state = latest(threadEvents, event => event.eventType === 'THREAD_STATUS_CHANGED');
  const deadline = latest(threadEvents, event => event.eventType === 'HUMAN_TURN_OPENED')?.payload.turnDeadlineAt ?? thread.turnDeadlineAt;
  const status = typeof state?.payload.newStatus === 'string' ? state.payload.newStatus : thread.status;
  const turn = Math.max(thread.currentRound ?? 0, ...rounds.map(round => round.roundNumber));
  const awaitingStart = draft && turn === 0 && status === 'Active';
  return <article aria-label={thread.vendorName} className="mission-lane">
    <header>
      <div><h3>{thread.vendorName}</h3><span>{thread.mode === 'AI' ? 'Simulated supplier' : 'Live human supplier'}</span></div>
    </header>
    {!awaitingStart && <>
      <div className="mission-lane-meta">
        <span key={statusActivity?.eventId} className={statusActivity ? 'lane-highlight' : undefined}>
          <StatusPill status={status} tone={status === 'Converged' ? 'positive' : status === 'WaitingHuman' ? 'attention' : 'neutral'}>{label(status)}</StatusPill>
        </span>
        <p className="mission-round">{turn ? `Round ${turn} of 5` : 'No rounds recorded'}</p>
      </div>
      {status === 'WaitingHuman' && <p className="mission-human">Waiting for vendor reply{typeof deadline === 'string' && ` until ${time(deadline)} UTC`}</p>}
      {status === 'ProcessingHuman' && <p className="mission-human">Vendor reply accepted. Processing recorded turn.</p>}
      <Offer title="Supplier offer" round={latest(rounds, round => vendorRound(round) && round.unitPrice !== null)} flash={vendor} />
      <details className="mission-lane-details">
        <summary>Buyer response and price history</summary>
        <Offer title="Buyer response" round={latest(rounds, round => round.actor === 'BUYER_AI')} flash={buyer} />
        <PriceHistory rounds={rounds} />
      </details>
    </>}
  </article>;
}

function eventText(event: AuditEvent) {
  const round = roundPayload(event);
  if (round) {
    if (round.guardrailStatus === 'BLOCKED') return `Offer blocked by buyer policy · Round ${round.roundNumber}`;
    const actor = round.actor === 'BUYER_AI' ? 'Buyer AI' : 'Supplier';
    const action = actionLabels[round.action];
    return `${actor} ${action}${round.unitPrice === null ? '' : ` at ${money(round.unitPrice)}`} · Round ${round.roundNumber}`;
  }
  if (event.eventType === 'RANKING_READY') return 'Offer ranking is ready';
  if (event.eventType === 'RFQ_CREATED') return 'Draft saved';
  if (event.eventType === 'HUMAN_TURN_OPENED') return 'Vendor invited to reply';
  if (event.eventType === 'RFQ_STATUS_PENDINGAPPROVAL') return 'Offer review opened';
  if (event.eventType === 'THREAD_STATUS_CHANGED' || event.eventType.startsWith('RFQ_STATUS_'))
    return label(String(event.payload.newStatus));
  return label(event.eventType);
}

function ExactAuditRecord({ event }: { event: AuditEvent }) {
  const [open, setOpen] = useState(false);
  return <details className="audit-record" onToggle={toggle => setOpen(toggle.currentTarget.open)}>
    <summary>Record #{event.eventId} · {event.eventType}</summary>
    {open && <pre>{JSON.stringify(event, null, 2)}</pre>}
  </details>;
}

function EventList({ events, threads, detailed = false }: { events: AuditEvent[]; threads: SupplierThread[]; detailed?: boolean }) {
  if (!events.length) return <p>No audit records for this selection.</p>;
  return <ol className="mission-events">{events.map(event => {
    const round = roundPayload(event);
    const supplier = threads.find(thread => thread.id === event.threadId);
    return <li key={event.eventId}>
      <time dateTime={event.createdAt}>{time(event.createdAt)} UTC</time>
      <strong>{supplier && `${supplier.vendorName} · `}{eventText(event)}</strong>
      {detailed && round && <><p>{round.message}</p>
        {round.guardrailViolations.length > 0 && <p>{round.guardrailViolations.join(', ')}</p>}
      </>}
      {detailed && <ExactAuditRecord event={event} />}
    </li>;
  })}</ol>;
}

export function AuditHistory({ events, threads }: { events: AuditEvent[]; threads: SupplierThread[] }) {
  const [open, setOpen] = useState(false);
  return <Card><details onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>Audit history · {events.length} {events.length === 1 ? 'record' : 'records'}</summary>
    {open && <EventList events={events} threads={threads} detailed />}
  </details></Card>;
}

export function MissionControl({ snapshot, updates, waves, draft }: {
  snapshot: RfqSnapshot; updates: StreamEvent[]; waves: Record<string, Wave>; draft: boolean;
}) {
  const [filtered, setFiltered] = useState('');
  const panel = useRef<HTMLDivElement>(null);
  const [visibleSince, setVisibleSince] = useState(typeof IntersectionObserver === 'function' ? Infinity : 0);
  useEffect(() => {
    if (!panel.current || typeof IntersectionObserver !== 'function') return;
    const observer = new IntersectionObserver(([entry]) => {
      setVisibleSince(entry?.isIntersecting ? Date.now() : Infinity);
    });
    observer.observe(panel.current);
    return () => observer.disconnect();
  }, []);
  const visibleWaves = Object.fromEntries(Object.entries(waves).filter(([, wave]) => wave.at >= visibleSince));
  const threads = snapshot.threads;
  const events = [...(snapshot.events ?? []), ...updates.filter(event => event.cursor > snapshot.lastEventCursor)];
  const rounds = [...(snapshot.rounds ?? [])];
  for (const event of updates) {
    const payload = roundPayload(event);
    if (payload && event.threadId && event.cursor > snapshot.lastEventCursor) {
      rounds.push({ ...payload, id: `event-${event.eventId}`, createdAt: event.createdAt, threadId: event.threadId });
    }
  }
  const visibleEvents = events.filter(event => !filtered || !event.threadId || event.threadId === filtered);
  const lanes = threads.filter(thread => !filtered || thread.id === filtered)
    .map(thread => ({ thread, rounds: rounds.filter(round => round.threadId === thread.id) }));
  const latestBlocks = lanes.flatMap(({ thread, rounds }) => {
    const blocked = latest(rounds, round => vendorRound(round) && round.guardrailStatus === 'BLOCKED');
    return blocked ? [{ thread, blocked }] : [];
  });
  return <div className="mission-grid">
    <div className="mission-board-main" ref={panel}>
      <section className="mission-panel" aria-labelledby="mission-offers-title">
        <div className="mission-panel-head"><h2 id="mission-offers-title">Supplier offers</h2>
          <div className="mission-filter">
            <span className="mission-filter-label" aria-hidden="true">Filter view</span>
            <label>
              <span className="sr-only">Supplier</span>
              <SelectControl value={filtered} onChange={event => setFiltered(event.target.value)}>
                <option value="">All suppliers</option>{threads.map(thread => <option value={thread.id} key={thread.id}>{thread.vendorName}</option>)}
              </SelectControl>
            </label>
          </div>
        </div>
        {draft && threads.length > 0 && rounds.length === 0 && <p className="mission-offers-empty">Offers will appear here after you start negotiation.</p>}
        {latestBlocks.length > 0 && <section className="mission-blocked" aria-labelledby="mission-blocked-title">
          <h3 id="mission-blocked-title">Blocked supplier offers</h3>
          <ul>{latestBlocks.map(({ thread, blocked }) => <li key={thread.id}>
            <strong>{thread.vendorName}</strong> · Round {blocked.roundNumber}
            {blocked.unitPrice !== null && ` · ${blockedOfferPrice.format(blocked.unitPrice)} per unit`}
            {blocked.guardrailViolations.length > 0 && <p>{blocked.guardrailViolations.map(violationLabel).join(' · ')}</p>}
          </li>)}</ul>
        </section>}
        {!threads.length && <p>No suppliers are recorded for this RFQ.</p>}
        <div className="mission-lanes" data-count={lanes.length}>
          {lanes.map(({ thread, rounds }) => <SupplierLane key={thread.id} thread={thread}
            rounds={rounds} waves={visibleWaves} updates={updates} draft={draft} />)}
        </div>
      </section>
      <div className="mission-board-audit"><AuditHistory events={visibleEvents} threads={threads} /></div>
    </div>
    <aside className="mission-context" aria-label="Negotiation context">
      <section><h2>Negotiation activity</h2><EventList events={visibleEvents.slice(-4).reverse()} threads={threads} /></section>
      <section><h2>Buyer limits</h2>
        <dl className="facts">
          <div><dt>Target / unit</dt><dd>{money(snapshot.targetUnitPrice)}</dd></div>
          <div><dt>Maximum / unit</dt><dd>{money(snapshot.maxUnitPrice)}</dd></div>
          <div><dt>Delivery limit</dt><dd>{snapshot.maxDeliveryDays} days</dd></div>
          <div><dt>Allowed payment</dt><dd>{snapshot.allowedPaymentTerms?.map(label).join(', ')}</dd></div>
          <div><dt>Preferred payment</dt><dd>{snapshot.preferredPaymentTerm && label(snapshot.preferredPaymentTerm)}</dd></div>
          <div><dt>Scoring preset</dt><dd>{label(snapshot.scoringPreset)}</dd></div>
        </dl>
      </section>
    </aside>
  </div>;
}
