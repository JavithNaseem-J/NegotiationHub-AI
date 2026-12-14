import { useEffect, useRef, useState } from 'react';
import { roundPayload } from '../api/auditStream';
import type { AuditEvent, RecordedRound, RfqSnapshot, StreamEvent, SupplierThread } from '../api/types';
import { label, money, presetName } from '../pages/missionFormat';
import { Card, SelectControl, StatusPill } from './Primitives';

type Wave = { event: StreamEvent; at: number };
const vendorRound = (round: RecordedRound) => round.actor === 'VENDOR_AI' || round.actor === 'HUMAN_VENDOR';
const localTime = (value: string) => new Date(value).toLocaleString(undefined, {
  month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit', timeZoneName: 'short',
});
const latest = <T,>(items: T[], predicate: (item: T) => boolean) => items.filter(predicate).at(-1);

function PriceHistory({ rounds, maxUnitPrice }: { rounds: RecordedRound[]; maxUnitPrice: number }) {
  const offers = rounds.filter(round => vendorRound(round) && round.unitPrice !== null);
  if (offers.length < 2) return null;
  const first = offers[0]!;
  const last = offers[offers.length - 1]!;
  const prices = offers.map(round => round.unitPrice!);
  const minPrice = Math.min(...prices);
  const maxPrice = Math.max(...prices);
  const range = maxPrice - minPrice || 1;
  const padX = 12;
  const width = 240;
  const height = 56;
  const coords = offers.map((round, index) => ({
    x: padX + index * (width - padX * 2) / (offers.length - 1),
    y: 44 - (round.unitPrice! - minPrice) * 32 / range,
    blocked: round.guardrailStatus === 'BLOCKED',
    roundNumber: round.roundNumber,
    price: round.unitPrice!,
  }));
  const linePoints = coords.map(point => `${point.x.toFixed(1)},${point.y.toFixed(1)}`).join(' ');
  const areaPoints = `${coords[0]!.x.toFixed(1)},${height} ${linePoints} ${coords[coords.length - 1]!.x.toFixed(1)},${height}`;
  const delta = last.unitPrice! - first.unitPrice!;
  const pct = first.unitPrice! > 0 ? (delta / first.unitPrice!) * 100 : 0;
  const deltaText = delta === 0 ? 'Unchanged' : `${delta > 0 ? '+' : ''}${pct.toFixed(1)}%`;
  const deltaTone = delta < 0 ? 'positive' : delta > 0 ? 'attention' : 'neutral';
  const showCeiling = maxUnitPrice >= minPrice && maxUnitPrice <= maxPrice * 1.08;
  const ceilingY = 44 - (maxUnitPrice - minPrice) * 32 / range;

  return <figure className="price-history">
    <div className="price-history-head">
      <figcaption>Price progression</figcaption>
      <span className={`price-delta tone-${deltaTone}`}>
        {money(first.unitPrice!)} → {money(last.unitPrice!)} <small>({deltaText})</small>
      </span>
    </div>
    <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`Recorded supplier prices: ${prices.map(money).join(', ')}`}>
      {showCeiling && <line className="price-ceiling-line" x1={padX} y1={ceilingY} x2={width - padX} y2={ceilingY} />}
      <polygon className="price-area" points={areaPoints} />
      <polyline className="price-line" points={linePoints} />
      {coords.map((point, index) => <circle key={`${point.roundNumber}-${index}`} cx={point.x} cy={point.y} r="3.2"
        className={point.blocked ? 'price-point-blocked' : 'price-point'} />)}
    </svg>
    <ol className="price-history-steps">
      {offers.map((round, index) => <li key={`${round.id}-${round.roundNumber}-${index}`} data-blocked={round.guardrailStatus === 'BLOCKED' || undefined}>
        <span>R{round.roundNumber}</span>
        <strong>{money(round.unitPrice!)}</strong>
      </li>)}
    </ol>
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
      {round.unitPrice !== null && <span className="mission-price-row"><b>{money(round.unitPrice)}</b><small>/ unit</small></span>}
      {(round.deliveryDays !== null || round.paymentTerms) && <span className="mission-meta-row">
        {round.deliveryDays !== null && <span>{round.deliveryDays} days</span>}
        {round.paymentTerms && <span>{label(round.paymentTerms)}</span>}
      </span>}
    </div>
    <div key={pulse ? flash.eventId : 'guardrail'} className={pulse ? 'mission-guardrail rule-highlight' : 'mission-guardrail'}>
      {policyLabels[round.guardrailStatus] ?? label(round.guardrailStatus)}{round.retryUsed && ' · Retry recorded'}
    </div>
    {round.guardrailViolations.length > 0 && <ul className="mission-violations">
      {round.guardrailViolations.map(code => <li key={code}>{violationLabel(code)}</li>)}
    </ul>}
  </div>;
}

function SupplierLane({ thread, rounds, waves, updates, draft, maxUnitPrice }: {
  thread: SupplierThread; rounds: RecordedRound[]; waves: Record<string, Wave>; updates: StreamEvent[]; draft: boolean; maxUnitPrice: number;
}) {
  const buyer = waves[`${thread.id}:buyer`]?.event;
  const vendor = waves[`${thread.id}:vendor`]?.event;
  const statusActivity = waves[`${thread.id}:status`]?.event;
  const threadEvents = updates.filter(event => event.threadId === thread.id);
  const state = latest(threadEvents, event => event.eventType === 'THREAD_STATUS_CHANGED');
  const status = typeof state?.payload.newStatus === 'string' ? state.payload.newStatus : thread.status;
  const turn = Math.max(thread.currentRound ?? 0, ...rounds.map(round => round.roundNumber));
  const awaitingStart = draft && turn === 0 && status === 'Active';
  return <article aria-label={thread.vendorName} className="mission-lane">
    <header>
      <div className="mission-lane-title">
        <h3>{thread.vendorName}</h3>
        {thread.mode !== 'AI' && <span className="mission-lane-badge">Live partner</span>}
      </div>
    </header>
    {!awaitingStart && <>
      <div className="mission-lane-meta">
        <span key={statusActivity?.eventId} className={statusActivity ? 'lane-highlight' : undefined}>
          <StatusPill status={status} tone={status === 'Converged' ? 'positive' : status === 'WaitingHuman' ? 'attention' : 'neutral'}>{label(status)}</StatusPill>
        </span>
        <p className="mission-round">{turn ? `Round ${turn} of 5` : 'No rounds recorded'}</p>
      </div>
      {status === 'WaitingHuman' && <p className="mission-human">Waiting for vendor reply</p>}
      {status === 'ProcessingHuman' && <p className="mission-human">Vendor reply accepted. Processing recorded turn.</p>}
      <Offer title="Supplier offer" round={latest(rounds, round => vendorRound(round) && round.unitPrice !== null)} flash={vendor} />
      <details className="mission-lane-details">
        <summary>Buyer response and price history</summary>
        <Offer title="Buyer response" round={latest(rounds, round => round.actor === 'BUYER_AI')} flash={buyer} />
        <PriceHistory rounds={rounds} maxUnitPrice={maxUnitPrice} />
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
  if (event.eventType === 'EXECUTION_RESUMED') return 'Execution resumed';
  if (event.eventType === 'EXECUTION_STARTED') return 'Negotiation started';
  if (event.eventType === 'THREAD_STATUS_CHANGED' || event.eventType.startsWith('RFQ_STATUS_'))
    return label(String(event.payload.newStatus));
  return presetName(event.eventType);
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
    return <li key={event.eventId} title={detailed ? undefined : localTime(event.createdAt)}>
      {detailed && <time dateTime={event.createdAt}>{localTime(event.createdAt)}</time>}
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
    const currentOffer = latest(rounds, round => vendorRound(round) && round.unitPrice !== null);
    return currentOffer?.guardrailStatus === 'BLOCKED' ? [{ thread, blocked: currentOffer }] : [];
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
            {blocked.unitPrice !== null && ` · ${money(blocked.unitPrice)} per unit`}
            {blocked.guardrailViolations.length > 0 && <p>{blocked.guardrailViolations.map(violationLabel).join(' · ')}</p>}
          </li>)}</ul>
        </section>}
        {!threads.length && <p>No suppliers are recorded for this RFQ.</p>}
        <div className="mission-lanes" data-count={lanes.length}>
          {lanes.map(({ thread, rounds }) => <SupplierLane key={thread.id} thread={thread}
            rounds={rounds} waves={visibleWaves} updates={updates} draft={draft} maxUnitPrice={snapshot.maxUnitPrice} />)}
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
          <div><dt>Scoring preset</dt><dd>{presetName(snapshot.scoringPreset)}</dd></div>
        </dl>
      </section>
    </aside>
  </div>;
}
