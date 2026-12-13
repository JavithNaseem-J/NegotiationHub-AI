import { useCallback, useEffect, useState, type FormEvent } from 'react';
import type { PaymentTerm } from '../api/types';
import { paymentTerms, seatLocator, vendorCapability, type VendorSeat } from '../api/vendor';
import { ThemePicker } from '../components/AppShell';
import { Button, Card, ConfirmDialog, Field, StatusPill } from '../components/Primitives';
import { Deadline, VendorTerms, VendorTranscript } from '../components/VendorTurn';
import { label } from './missionFormat';
import { openTurn, useVendorClock, useVendorSeat } from './useVendorSeat';
import './vendor.css';

const statusText: Record<VendorSeat['status'], string> = {
  Active: 'Waiting for buyer counteroffer',
  WaitingHuman: 'Your turn',
  ProcessingHuman: 'Buyer processing your reply',
  Converged: 'Terms agreed',
  MaxRoundsReached: 'Negotiation complete',
  WalkedAway: 'You walked away',
  TimedOut: 'Turn expired',
  Cancelled: 'Buyer cancelled the negotiation',
  InvalidOrBlocked: 'Negotiation closed',
  Error: 'Negotiation interrupted',
};
const blankDraft = { price: '', days: '', payment: '', message: '' };

export function LiveVendorSeatPage({ initialSeat }: { initialSeat: string }) {
  const [seatId, setSeatId] = useState(initialSeat);
  const [locator, setLocator] = useState(initialSeat);
  const [credential, setCredential] = useState('');
  const [token, setToken] = useState<string | null>(null);
  const [entryNotice, setEntryNotice] = useState('');
  const [draft, setDraft] = useState(blankDraft);
  const [walkTurn, setWalkTurn] = useState<string | null>(null);
  const [fieldNotice, setFieldNotice] = useState('');
  const deny = useCallback(() => {
    setToken(null);
    setWalkTurn(null);
    setEntryNotice('This invitation is invalid, expired, revoked, or for another seat. Check the link and credential with the buyer.');
  }, []);
  const saved = useCallback(() => { setDraft(blankDraft); setFieldNotice(''); }, []);
  const session = useVendorSeat(seatId, token, deny, saved);
  const seat = token ? session.seat : null;
  const now = useVendorClock(seat?.status === 'WaitingHuman');
  const canReply = openTurn(seat, now) && session.connection === 'connected' && !session.pending && !session.sending;

  useEffect(() => {
    const path = initialSeat ? `/vendor-seat/${initialSeat}` : '/vendor-seat';
    if (location.pathname !== path || location.search || location.hash) history.replaceState(null, '', path);
    const previous = document.title;
    document.title = 'Live Vendor Seat · NegotiationHub AI';
    return () => { document.title = previous; };
  }, [initialSeat]);

  function authorize(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const id = locator.trim().toLowerCase();
    const candidate = credential.trim();
    if (!seatLocator.test(id) || !vendorCapability.test(candidate)) {
      setEntryNotice('Enter the seat ID and vendor credential supplied by the buyer.');
      return;
    }
    if (id !== seatId) saved();
    history.replaceState(null, '', `/vendor-seat/${id}`);
    setSeatId(id);
    setToken(candidate);
    setCredential('');
    setEntryNotice('');
  }

  function submitOffer(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canReply || !seat?.turnRef) return;
    const unitPrice = Number(draft.price);
    const deliveryDays = Number(draft.days);
    if (!Number.isFinite(unitPrice) || unitPrice <= 0 || !Number.isInteger(deliveryDays)
      || deliveryDays < 1 || deliveryDays > 365 || !paymentTerms.includes(draft.payment as PaymentTerm)) {
      setFieldNotice('Enter a positive price, whole delivery days from 1 to 365, and a payment term.');
      return;
    }
    setFieldNotice('');
    session.send({ turnRef: seat.turnRef, action: 'OFFER', unitPrice, deliveryDays,
      paymentTerms: draft.payment as PaymentTerm, message: draft.message });
  }

  const lastEntry = seat?.transcript.at(-1);
  const buyerEnded = seat?.status === 'WalkedAway'
    && lastEntry?.actor === 'BUYER' && lastEntry.action === 'WALK_AWAY';

  return <div className="vendor-shell">
    <a className="jump-link" href="#vendor-main">Skip to negotiation</a>
    <header className="topbar vendor-topbar">
      <div className="vendor-brand"><img src="/brand.svg" alt="" width="32" height="32" />NegotiationHub AI</div>
      <div className="topbar-actions"><ThemePicker /></div>
    </header>
    <main id="vendor-main" className="vendor-main page-stack">
      <header className="vendor-title">
        <div><h1>Live Vendor Seat</h1><p>{seat ? seat.vendorName : 'Open the invitation from your buyer.'}</p></div>
      </header>
      {!token && <Card className="vendor-entry-card">
        <h2>Enter your invitation</h2>
        <p>Use the seat ID and separate vendor credential shared by the buyer.</p>
        <form onSubmit={authorize}>
          <Field id="vendor-locator" label="Seat ID" value={locator} required onChange={e => setLocator(e.target.value)} />
          <Field id="vendor-token" label="Vendor credential" type="password" autoComplete="off" value={credential}
            required onChange={e => setCredential(e.target.value)} />
          {entryNotice && <p role="alert">{entryNotice}</p>}
          <Button type="submit">Open vendor seat</Button>
        </form>
      </Card>}
      {token && !seat && <Card>
        <p role="status">{session.connection === 'interrupted' ? 'Could not reach the seat service.' : 'Checking your invitation…'}</p>
        {session.connection === 'interrupted' && <Button onClick={session.refresh}>Retry connection</Button>}
      </Card>}
      {seat && <>
        <div className="vendor-summary">
          <div><h2>{seat.itemName}</h2><p>{seat.quantity.toLocaleString()} units{seat.round > 0 && ` · Round ${seat.round}`}</p></div>
          <div className="vendor-session">
            <strong role="status"><StatusPill status={buyerEnded ? 'Cancelled' : seat.status} tone={seat.status === 'Converged' ? 'positive'
              : seat.status === 'WaitingHuman' || seat.status === 'TimedOut' ? 'attention'
                : seat.status === 'Error' ? 'negative' : 'neutral'}>{buyerEnded ? 'Buyer ended negotiation' : statusText[seat.status]}</StatusPill></strong>
            {session.connection === 'interrupted' && <p role="status">Connection lost. Showing the last confirmed seat view.</p>}
            <Button variant="quiet" onClick={session.refresh}>Refresh seat</Button>
          </div>
        </div>
        <section className="vendor-counter" aria-labelledby="vendor-counter-title">
          <div>
            <h2 id="vendor-counter-title">Latest buyer counteroffer</h2>
            {seat.buyerOffer ? <VendorTerms offer={seat.buyerOffer} /> : <p>The buyer hasn’t published a counteroffer yet.</p>}
          </div>
          {seat.status === 'WaitingHuman' && seat.turnDeadlineAt && <Deadline deadline={seat.turnDeadlineAt} now={now} />}
        </section>
        {session.notice && <p className="vendor-notice" role="status">{session.notice}</p>}
        {session.pending && <Card className="vendor-notice">
          <p>{session.sending ? 'Checking the saved reply…' : 'Resolve this reply before sending another offer.'}</p>
          {!session.sending && <Button onClick={() => session.send()}>Retry same reply</Button>}
        </Card>}
        <section className="vendor-offer" aria-labelledby="vendor-offer-title">
          <h2 id="vendor-offer-title">Your offer</h2>
          <form onSubmit={submitOffer}>
            <fieldset aria-labelledby="vendor-offer-title" disabled={!canReply}>
              <Field label="Unit price" id="vendor-price" type="number" min="0" step="any" required
                value={draft.price} onChange={e => setDraft({ ...draft, price: e.target.value })} />
              <Field label="Delivery days" id="vendor-days" type="number" min="1" max="365" required
                value={draft.days} onChange={e => setDraft({ ...draft, days: e.target.value })} />
              <div className="field vendor-payment-field">
                <label htmlFor="vendor-payment">Payment terms</label>
                <select id="vendor-payment" required value={draft.payment} onChange={e => setDraft({ ...draft, payment: e.target.value })}>
                  <option value="">Choose payment terms</option>
                  {paymentTerms.map(term => <option key={term} value={term}>{label(term)}</option>)}
                </select>
              </div>
              <div className="field vendor-message-field">
                <label htmlFor="vendor-message">Message to buyer (optional)</label>
                <textarea id="vendor-message" maxLength={500} value={draft.message}
                  onChange={e => setDraft({ ...draft, message: e.target.value })} />
              </div>
              {fieldNotice && <p role="alert">{fieldNotice}</p>}
              <div className="vendor-actions">
                <Button type="submit">Submit offer</Button>
                <Button type="button" variant="quiet" onClick={() => setWalkTurn(seat.turnRef)}>Walk away</Button>
              </div>
            </fieldset>
          </form>
        </section>
        <VendorTranscript transcript={seat.transcript} />
        <ConfirmDialog open={Boolean(walkTurn)} title="Walk away from this negotiation?"
          confirmLabel="Confirm walk away" onCancel={() => setWalkTurn(null)} onConfirm={() => {
            const turnRef = walkTurn;
            setWalkTurn(null);
            if (turnRef && canReply && turnRef === seat.turnRef) session.send({ turnRef, action: 'WALK_AWAY' });
          }}>This ends your participation in this negotiation.</ConfirmDialog>
      </>}
    </main>
  </div>;
}
