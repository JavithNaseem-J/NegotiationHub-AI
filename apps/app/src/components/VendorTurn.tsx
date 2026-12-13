import type { PublishedTerms, VendorSeat } from '../api/vendor';
import { label, money } from '../pages/missionFormat';

export function Deadline({ deadline, now }: { deadline: string; now: number }) {
  const expires = Date.parse(deadline);
  if (!Number.isFinite(expires)) return null;
  const remaining = Math.max(0, expires - now);
  const seconds = Math.ceil(remaining / 1000);
  const timer = `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`;
  return <div className={`vendor-deadline ${seconds <= 30 ? 'deadline-near' : ''}`}>
    <div>
      <span>Reply deadline</span>
      <time dateTime={deadline}>{new Date(expires).toLocaleString()}</time>
    </div>
    <div className="vendor-countdown">
      <strong role="timer" aria-label="Time remaining">{timer}</strong>
      <span>{seconds ? 'remaining' : 'Checking turn status'}</span>
    </div>
    <span className="sr-only" role="status">{seconds > 0 && seconds <= 30 ? 'Less than 30 seconds remain.' : ''}</span>
  </div>;
}

export function VendorTerms({ offer }: { offer: PublishedTerms }) {
  return <dl className="vendor-terms">
    <div><dt>Unit price</dt><dd>{money(offer.unitPrice)}</dd></div>
    <div><dt>Delivery</dt><dd>{offer.deliveryDays} days</dd></div>
    <div><dt>Payment</dt><dd>{label(offer.paymentTerms)}</dd></div>
  </dl>;
}

export function VendorTranscript({ transcript }: { transcript: VendorSeat['transcript'] }) {
  return <details className="vendor-transcript">
    <summary>Negotiation transcript</summary>
    {transcript.length === 0 ? <p>Published offers and replies will appear here.</p> : <ol>
      {transcript.map((entry, index) => <li className={`vendor-entry vendor-entry-${entry.actor.toLowerCase()}`} key={index}>
        <div className="vendor-entry-meta"><strong>{entry.actor === 'BUYER' ? 'Buyer AI' : entry.actor === 'VENDOR' ? 'You' : 'Turn update'}</strong>
          <span>Round {entry.round} · {label(entry.action).toLowerCase()}</span></div>
        <p>{entry.message}</p>
        {entry.offer && <VendorTerms offer={entry.offer} />}
        {entry.outcome === 'NOT_ACCEPTED' && <small>Offer not accepted</small>}
      </li>)}
    </ol>}
  </details>;
}
