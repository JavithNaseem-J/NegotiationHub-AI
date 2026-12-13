import { useEffect, useRef, useState } from 'react';
import { api, ApiClientError, type CommercialAttempt } from '../api/client';
import type { DecisionAction, DecisionRequest, LaunchReceipt, RankedOffer, RerunRequest, RfqSnapshot } from '../api/types';
import { ComparisonEvidence, EligibleOffers, OfferTerms, Recommendation } from '../components/CommercialComparison';
import { AuditHistory } from '../components/MissionControl';
import { Button, Card, InferenceNotice, RfqIdentifier, SelectControl, StatusPill } from '../components/Primitives';
import { RecoveryOptions } from '../components/RecoveryOptions';
import { label, money } from './missionFormat';
import './compare.css';

type Confirmation =
  | { kind: 'decision'; action: DecisionAction; version: number; offer?: RankedOffer }
  | { kind: 'rerun'; changes: RerunRequest };

const decisionLabels: Record<DecisionAction, string> = {
  APPROVE_RECOMMENDED: 'Approve recommended',
  SWITCH_AND_APPROVE: 'Switch and approve',
  REJECT_ALL: 'Reject all',
};

function DecisionReceipt({ snapshot }: { snapshot: RfqSnapshot }) {
  const approval = snapshot.status === 'Approved';
  const winning = approval ? snapshot.rankedOffers.find(offer => offer.threadId === snapshot.winningThreadId) : undefined;
  const winner = winning?.vendorName ?? snapshot.threads.find(thread => thread.id === snapshot.winningThreadId)?.vendorName;
  const lifecycle = snapshot.events.filter(event => event.eventType === `RFQ_STATUS_${snapshot.status.toUpperCase()}`).at(-1);
  const action = lifecycle?.payload.decisionAction as DecisionAction | undefined;
  return <section className="card decision-receipt" aria-labelledby="decision-receipt-title">
    <h2 id="decision-receipt-title">Decision receipt</h2>
    <dl className="receipt-award">
      <div className="receipt-supplier"><dt>Selected supplier</dt><dd>{approval ? (winner ?? 'Unavailable') : 'No supplier selected'}</dd></div>
      {winning && <>
        <div><dt>Unit price</dt><dd>{money(winning.unitPrice)}</dd></div>
        <div><dt>Delivery</dt><dd>{winning.deliveryDays} days</dd></div>
        <div><dt>Payment terms</dt><dd>{label(winning.paymentTerms)}</dd></div>
        <div className="receipt-total"><dt>Purchase total</dt><dd>{money(winning.unitPrice * snapshot.quantity)}</dd></div>
      </>}
    </dl>
    <dl className="receipt-meta">
      <div><dt>Buyer decision</dt><dd>{action && decisionLabels[action] ? decisionLabels[action] : snapshot.status}</dd></div>
      <div><dt>Finalized</dt><dd>{snapshot.finalizedAt
        ? <time dateTime={snapshot.finalizedAt}>{new Date(snapshot.finalizedAt).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'medium' })}</time> : 'Unavailable'}</dd></div>
      <div><dt>Decision reason</dt><dd>{snapshot.decisionReason || 'No reason recorded'}</dd></div>
      <div><dt>Saved version</dt><dd>{snapshot.version}</dd></div>
    </dl>
  </section>;
}

export function CompareDecidePage({ snapshot, token, attempts, refresh, onDecision, onRerun, onDenied, onLive, onParent }: {
  snapshot: RfqSnapshot;
  token: string;
  attempts: Map<string, CommercialAttempt>;
  refresh: () => Promise<RfqSnapshot | null> | undefined;
  onDecision: (snapshot: RfqSnapshot) => void;
  onRerun: (receipt: LaunchReceipt) => void;
  onDenied: () => void;
  onLive: () => void;
  onParent: (id: string) => void;
}) {
  const [selection, setSelection] = useState('');
  const [reason, setReason] = useState('');
  const [confirmation, setConfirmation] = useState<Confirmation | null>(null);
  const [inFlight, setInFlight] = useState(false);
  const [notice, setNotice] = useState('');
  const [needsRefresh, setNeedsRefresh] = useState(false);
  const request = useRef<AbortController | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const pending = attempts.get(snapshot.id);
  const ranked = snapshot.rankedOffers;
  const recommended = ranked.find(offer => offer.rank === 1);
  const alternatives = ranked.filter(offer => offer.rank > 1);
  const selected = alternatives.find(offer => offer.threadId === selection);
  const recovery = snapshot.status === 'NoDeal' || snapshot.status === 'Failed';
  const final = snapshot.status === 'Approved' || snapshot.status === 'Rejected';
  const locked = inFlight || Boolean(pending) || needsRefresh;

  useEffect(() => {
    heading.current?.focus();
    return () => request.current?.abort();
  }, []);

  useEffect(() => {
    const previousTitle = document.title;
    const pageTitle = final ? `Decision receipt ${snapshot.id.slice(0, 8)}`
      : recovery ? 'Negotiation recovery' : 'Compare & Decide';
    document.title = `${pageTitle} · NegotiationHub AI`;
    return () => { document.title = previousTitle; };
  }, [final, recovery, snapshot.id]);

  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (confirmation && !element.open) {
      if (typeof element.showModal === 'function') element.showModal();
      else element.setAttribute('open', '');
      element.querySelector('button')?.focus();
    } else if (!confirmation && element.open) {
      if (typeof element.close === 'function') element.close();
      else element.removeAttribute('open');
    }
  }, [confirmation]);

  async function reconcile() {
    const fresh = await refresh();
    setNeedsRefresh(!fresh);
    setSelection('');
    setNotice(fresh ? 'The saved RFQ changed. Review its current state before making another decision.'
      : 'The saved RFQ could not be refreshed. Refresh it before making another decision.');
  }

  async function send(attempt: CommercialAttempt) {
    if (request.current) return;
    const controller = new AbortController();
    request.current = controller;
    attempts.set(snapshot.id, attempt);
    setInFlight(true);
    setNotice('');
    try {
      const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]);
      if (attempt.operation === 'decision') {
        const saved = await api.decide(snapshot.id, token, attempt, signal);
        if (controller.signal.aborted) return;
        if (saved.id !== snapshot.id || !['Approved', 'Rejected'].includes(saved.status)) throw new Error('Decision receipt unavailable');
        attempts.delete(snapshot.id);
        onDecision(saved);
      } else {
        const receipt = await api.rerun(snapshot.id, token, attempt, signal);
        if (controller.signal.aborted) return;
        if (receipt.parentRfqId !== snapshot.id || receipt.status !== 'Draft') throw new Error('Rerun receipt unavailable');
        attempts.delete(snapshot.id);
        onRerun(receipt);
      }
    } catch (error) {
      if (controller.signal.aborted) return;
      if (error instanceof ApiClientError) {
        if (error.status === 403) {
          attempts.delete(snapshot.id);
          onDenied();
          return;
        }
        if (error.status === 409 && error.body.code !== 'IN_FLIGHT') {
          attempts.delete(snapshot.id);
          await reconcile();
          return;
        }
        if (error.status === 422) {
          attempts.delete(snapshot.id);
          setNotice(error.body.message);
          return;
        }
      }
      setNotice('The result could not be confirmed. Retry the same request to recover its saved result.');
    } finally {
      request.current = null;
      if (!controller.signal.aborted) setInFlight(false);
    }
  }

  function confirm() {
    const choice = confirmation;
    if (!choice || locked) return;
    setConfirmation(null);
    if (choice.kind === 'rerun') {
      void send({ operation: 'rerun', key: crypto.randomUUID(), body: JSON.stringify(choice.changes) });
      return;
    }
    if (choice.version !== snapshot.version || snapshot.status !== 'PendingApproval') {
      void reconcile();
      return;
    }
    const common = { expectedVersion: choice.version, reason: reason.trim() || null };
    const payload: DecisionRequest = choice.action === 'SWITCH_AND_APPROVE'
      ? { ...common, decision: choice.action, selectedThreadId: choice.offer!.threadId }
      : { ...common, decision: choice.action };
    void send({ operation: 'decision', key: crypto.randomUUID(), body: JSON.stringify(payload) });
  }

  function choose(action: DecisionAction, offer?: RankedOffer) {
    setConfirmation({ kind: 'decision', action, offer, version: snapshot.version });
  }

  return <div className={`page-stack compare-workspace${final ? ' compare-finalized' : ''}`}>
    <div className="compare-title">
      <div className="compare-title-copy">
        <h1 ref={heading} tabIndex={-1}>{recovery ? 'Negotiation recovery' : 'Compare & Decide'}</h1>
        <InferenceNotice mode={snapshot.inferenceMode}
          hasLiveSupplier={snapshot.threads.some(thread => thread.mode === 'LIVE_HUMAN')}
          tokenUsage={snapshot.tokenUsage} />
      </div>
      <div className="compare-title-actions">
        <Button variant="quiet" onClick={onLive}>Back to Live Negotiation</Button>
        {final && <Button type="button" variant="secondary" className="compare-export-button"
          title="Open the print dialog to save as PDF" onClick={() => window.print()}>
          <span className="compare-export-content">
            <span className="compare-export-face" aria-hidden="true">
              <svg className="compare-export-icon" width="25" height="25" viewBox="0 0 24 24">
                <path d="M19.479 10.092c-.212-3.951-3.473-7.092-7.479-7.092-4.005 0-7.267 3.141-7.479 7.092-2.57.463-4.521 2.706-4.521 5.408 0 3.037 2.463 5.5 5.5 5.5h13c3.037 0 5.5-2.463 5.5-5.5 0-2.702-1.951-4.945-4.521-5.408zm-7.479 6.908l-4-4h3v-4h2v4h3l-4 4z" />
              </svg>
            </span>
            <span className="compare-export-face compare-export-label">Export PDF</span>
          </span>
        </Button>}
      </div>
    </div>
    <section className="compare-context mission-summary" aria-labelledby="compare-request">
      <div>
        <div className="compare-context-heading">
          <h2 id="compare-request">{snapshot.itemName}</h2>
          {snapshot.status !== 'Approved' && <StatusPill status={snapshot.status} tone="attention">{label(snapshot.status)}</StatusPill>}
        </div>
        <RfqIdentifier id={snapshot.id} />
      </div>
      <dl className="mission-request-facts">
        <div><dt>Quantity</dt><dd>{snapshot.quantity.toLocaleString()} units</dd></div>
        <div><dt>Max unit price</dt><dd>{money(snapshot.maxUnitPrice)}</dd></div>
        <div><dt>Delivery limit</dt><dd>{snapshot.maxDeliveryDays} days</dd></div>
      </dl>
    </section>
    {snapshot.parentRfqId && <Button variant="secondary" className="parent-rfq" onClick={() => onParent(snapshot.parentRfqId!)}>View parent RFQ</Button>}
    {notice && <p className="compare-note" role="alert">{notice}</p>}
    {inFlight && <p role="status">Saving to the backend…</p>}
    {pending && !inFlight && <Card className="compare-note">
      <p>The last {pending.operation === 'decision' ? 'decision' : 'linked attempt'} needs confirmation from the backend.</p>
      <Button onClick={() => void send(pending)}>Retry same request</Button>
    </Card>}
    {needsRefresh && <Button variant="secondary" onClick={() => void reconcile()}>Refresh saved RFQ</Button>}
    {final && <DecisionReceipt snapshot={snapshot} />}
    {recovery ? <RecoveryOptions snapshot={snapshot} locked={locked}
      request={changes => setConfirmation({ kind: 'rerun', changes })} /> : <>
      {snapshot.status === 'PendingApproval' && recommended && <section className="decision-panel" aria-labelledby="buyer-decision">
        <h2 id="buyer-decision">Buyer decision</h2>
        <Recommendation recommendation={recommended} preset={snapshot.scoringPreset} />
        <div className="decision-actions">
          {alternatives.length > 0 && <div className="field decision-supplier">
            <label htmlFor="decision-supplier">Supplier to approve</label>
            <SelectControl id="decision-supplier" value={(selected ?? recommended).threadId}
              onChange={event => setSelection(event.target.value)} disabled={locked}>
              <option value={recommended.threadId}>{recommended.vendorName}</option>
              {alternatives.map(offer => <option key={offer.threadId} value={offer.threadId}>{offer.vendorName}</option>)}
            </SelectControl>
          </div>}
          <div className="decision-buttons">
            <Button variant="secondary" className="uiverse-reject-btn" disabled={locked} onClick={() => choose('REJECT_ALL')}>
              <span className="uiverse-reject-text">Reject</span>
              <span className="uiverse-reject-icon" aria-hidden="true">
                <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">
                  <path d="M24 20.188l-8.315-8.209 8.2-8.282-3.697-3.697-8.212 8.318-8.31-8.203-3.666 3.666 8.321 8.24-8.206 8.313 3.666 3.666 8.237-8.318 8.285 8.203z" />
                </svg>
              </span>
            </Button>
            <Button className="uiverse-approve-btn" disabled={locked} onClick={() => choose(selected ? 'SWITCH_AND_APPROVE' : 'APPROVE_RECOMMENDED', selected ?? recommended)}>
              <span className="uiverse-slide-text">Approve</span>
              <span className="uiverse-slide-icon" aria-hidden="true">
                <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">
                  <path d="M9.2 19.6 2.8 13.2l2.6-2.6 3.8 3.8L18.6 5l2.6 2.6z" />
                </svg>
              </span>
            </Button>
          </div>
        </div>
      </section>}
      {ranked.length > 0 ? <EligibleOffers snapshot={snapshot} /> : <p>No eligible offers are available for this saved outcome.</p>}
      <ComparisonEvidence snapshot={snapshot} recommended={recommended} alternatives={alternatives} />
    </>}
    <AuditHistory events={snapshot.events} threads={snapshot.threads} />
    <dialog className="commercial-dialog" ref={dialog} aria-labelledby="commercial-confirm-title"
      onCancel={() => setConfirmation(null)}>
      {confirmation && <>
        <h2 id="commercial-confirm-title">{confirmation.kind === 'rerun' ? 'Confirm linked attempt'
          : confirmation.action === 'REJECT_ALL' ? 'Confirm rejection' : 'Confirm approval'}</h2>
        {confirmation.kind === 'decision' ? <>
          <p>{confirmation.offer
            ? <>Approve <strong>{confirmation.offer.vendorName}</strong> for {snapshot.quantity.toLocaleString()} units.
              <br /><OfferTerms terms={confirmation.offer} /> · {money(confirmation.offer.unitPrice * snapshot.quantity)} total.</>
            : 'Reject all offers and close this RFQ without an award.'}</p>
          <p>The saved decision is final.</p>
          <label htmlFor="decision-reason">Decision reason (optional)</label>
          <textarea id="decision-reason" value={reason} maxLength={500} onChange={event => setReason(event.target.value)} />
        </> : <>
          <p>Create a new Draft linked to this RFQ.</p>
          <dl className="offer-evidence">
            <div><dt>Target / unit</dt><dd>{money(confirmation.changes.targetUnitPrice ?? snapshot.targetUnitPrice)}</dd></div>
            <div><dt>Maximum / unit</dt><dd>{money(confirmation.changes.maxUnitPrice ?? snapshot.maxUnitPrice)}</dd></div>
            <div><dt>Delivery limit</dt><dd>{confirmation.changes.maxDeliveryDays ?? snapshot.maxDeliveryDays} days</dd></div>
            <div><dt>Scoring</dt><dd>{label(confirmation.changes.scoringPreset ?? snapshot.scoringPreset)}
              {confirmation.changes.customWeights && <small>
                {confirmation.changes.customWeights.price}% price · {confirmation.changes.customWeights.delivery}% delivery · {confirmation.changes.customWeights.payment}% payment
              </small>}</dd></div>
          </dl>
        </>}
        <div className="inline-actions">
          <Button variant="secondary" onClick={() => setConfirmation(null)}>Cancel</Button>
          <Button onClick={confirm}>{confirmation.kind === 'rerun' ? 'Create linked attempt'
            : confirmation.action === 'REJECT_ALL' ? 'Confirm rejection' : 'Confirm approval'}</Button>
        </div>
      </>}
    </dialog>
  </div>;
}
