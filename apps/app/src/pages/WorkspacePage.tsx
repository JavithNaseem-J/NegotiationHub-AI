import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import type { CommercialAttempt } from '../api/client';
import { MissionControl } from '../components/MissionControl';
import { Button, Card, InferenceNotice, RfqIdentifier, StatusPill } from '../components/Primitives';
import { SeatInvitation } from '../components/SeatInvitation';
import { CompareDecidePage } from './CompareDecidePage';
import { label, money } from './missionFormat';
import { isActive, useNegotiation } from './useNegotiation';
import './mission.css';

function CredentialEntry({ onToken }: { onToken: (token: string) => void }) {
  const [entry, setEntry] = useState('');
  const [invalid, setInvalid] = useState(false);
  return <Card className="access-card">
    <h2>Enter your buyer credential</h2>
    <p>Enter the credential you kept when creating the RFQ. This tab holds it in memory until you leave or reload.</p>
    <form onSubmit={event => {
      event.preventDefault();
      const value = entry.trim();
      if (/^buy_[A-Za-z0-9_-]{43}$/.test(value)) onToken(value);
      else setInvalid(true);
    }}>
      <label htmlFor="buyer-token">Buyer credential</label>
      <input id="buyer-token" type="password" autoComplete="off" value={entry}
        aria-invalid={invalid} aria-describedby={invalid ? 'credential-error' : undefined}
        onChange={event => { setEntry(event.target.value); setInvalid(false); }} />
      {invalid && <p id="credential-error" role="alert">Enter a valid buyer credential.</p>}
      <Button type="submit">Open RFQ</Button>
    </form>
  </Card>;
}

function BuyerCredential({ token }: { token: string }) {
  const [message, setMessage] = useState('');
  return <section className="mission-access" aria-labelledby="mission-access-title">
    <details>
      <summary><h2 id="mission-access-title">Keep your buyer credential</h2></summary>
      <p>Save this privately. You need it to reopen the RFQ after refreshing or closing this tab.</p>
      <div className="mission-access-controls">
        <Button variant="secondary" onClick={() => {
          if (!navigator.clipboard?.writeText) {
            setMessage('Clipboard unavailable. Select and copy the credential manually.');
            return;
          }
          void navigator.clipboard.writeText(token).then(() => setMessage('Copied to clipboard.'))
            .catch(() => setMessage('Clipboard unavailable. Select and copy the credential manually.'));
        }}>Copy credential</Button>
        <label className="sr-only" htmlFor="current-token">Buyer credential</label>
        <input id="current-token" type="password" readOnly value={token} autoComplete="off"
          onFocus={event => event.currentTarget.select()} />
      </div>
      {message && <p role="status">{message}</p>}
    </details>
  </section>;
}

function ActionArrow() {
  return <svg viewBox="0 0 20 20" fill="none" aria-hidden="true">
    <path d="M4 10h11m-4-4 4 4-4 4" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
  </svg>;
}

type View = 'live' | 'compare';
type Navigate = (id: string, view: View) => void;

function OwnedWorkspace({ id, token, view, navigate, attempts, healthMode, clearToken }: {
  id: string; token: string; view: View; navigate: Navigate; attempts: Map<string, CommercialAttempt>; healthMode?: 'mock' | 'cerebras' | null; clearToken: () => void;
}) {
  const session = useNegotiation(id, token);
  const { snapshot, forbidden, updates } = session;
  const active = snapshot !== null && isActive(snapshot);
  const workbar = useRef<HTMLDivElement>(null);
  const handoff = useRef<HTMLDivElement>(null);
  const focusFromWorkbar = useRef(false);

  useEffect(() => {
    const releaseWorkbarFocus = (event: Event) => {
      // Chromium can blur a focused button to the body when it becomes disabled.
      if (event.type === 'focusin' && event.target === document.body) return;
      if (event.target instanceof Node && !workbar.current?.contains(event.target)) focusFromWorkbar.current = false;
    };
    document.addEventListener('focusin', releaseWorkbarFocus);
    document.addEventListener('pointerdown', releaseWorkbarFocus, true);
    return () => {
      document.removeEventListener('focusin', releaseWorkbarFocus);
      document.removeEventListener('pointerdown', releaseWorkbarFocus, true);
    };
  }, []);

  useLayoutEffect(() => {
    if (!handoff.current || !focusFromWorkbar.current) return;
    focusFromWorkbar.current = false;
    if (document.activeElement === document.body) handoff.current.querySelector('button')?.focus();
  }, [active, view]);

  if (forbidden) return <Card>
    <p role="alert">Access expired or this credential does not own the RFQ.</p>
    <Button onClick={clearToken}>Enter another credential</Button>
  </Card>;
  if (!snapshot) return <Card>
    <p role="status">{session.connection}</p>
    {session.needsRetry && <Button onClick={session.reconnect}>Retry connection</Button>}
  </Card>;

  const recoverable = snapshot.status === 'NoDeal' || snapshot.status === 'Failed';
  const waiting = snapshot.status === 'Negotiating'
    && snapshot.threads.some(thread => thread.status === 'WaitingHuman')
    && !snapshot.threads.some(thread => ['Active', 'ProcessingHuman'].includes(thread.status));
  const lastUpdate = updates.at(-1)?.createdAt ?? snapshot.events?.at(-1)?.createdAt ?? snapshot.updatedAt;
  const displayStatus = active && updates.some(event => event.eventType === 'RFQ_STATUS_NEGOTIATING')
    ? 'Negotiating' : snapshot.status;
  const draft = displayStatus === 'Draft';
  if (view === 'compare' && !active) return <CompareDecidePage snapshot={snapshot} token={token} attempts={attempts}
    refresh={session.refresh} onDecision={session.accept} onDenied={clearToken}
    onRerun={receipt => navigate(receipt.id, 'live')} onLive={() => navigate(id, 'live')}
    onParent={parent => navigate(parent, 'compare')} />;

  return <>
    <div className="page-heading mission-heading">
      <h1>Live Negotiation</h1>
      <InferenceNotice mode={snapshot.inferenceMode ?? (draft ? healthMode ?? null : null)}
        hasLiveSupplier={snapshot.threads.some(thread => thread.mode === 'LIVE_HUMAN')}
        tokenUsage={snapshot.tokenUsage} />
    </div>
    <p className="sr-only" role="status" aria-atomic="true">
      {snapshot.status === 'PendingApproval' ? 'Pending approval. The supplier comparison is ready for review.' : ''}
    </p>
    <Card className="rfq-identity mission-request">
      <div className="mission-request-head">
        <div className="mission-request-name">
          <div className="mission-request-title">
            <h2>{snapshot.itemName}</h2>
            <StatusPill status={displayStatus} tone={displayStatus === 'Approved' ? 'positive'
              : displayStatus === 'Failed' ? 'negative'
                : ['PendingApproval', 'NoDeal', 'Rejected', 'Cancelled'].includes(displayStatus) ? 'attention' : 'neutral'}>{label(displayStatus)}</StatusPill>
          </div>
          <RfqIdentifier id={snapshot.id} />
        </div>
        <dl className="mission-request-facts">
          <div><dt>Quantity</dt><dd>{snapshot.quantity.toLocaleString()}</dd></div>
          <div><dt>Max unit price</dt><dd>{money(snapshot.maxUnitPrice)}</dd></div>
          <div><dt>Delivery limit</dt><dd>{snapshot.maxDeliveryDays} days</dd></div>
        </dl>
        {!active && <div className="mission-handoff" ref={handoff}>
          <Button className="mission-action uiverse-gold-btn" onClick={() => navigate(id, 'compare')}>
            <span>
              {recoverable ? 'Open recovery handoff'
                : snapshot.status === 'PendingApproval' ? 'Open comparison handoff' : 'View saved outcome'}
              <ActionArrow />
            </span>
          </Button>
        </div>}
      </div>
      {active && <div className="mission-workbar" ref={workbar} onFocus={() => { focusFromWorkbar.current = true; }}>
        <div><strong role="status">{session.connection}</strong>
          {lastUpdate && <small>Last confirmed update <time dateTime={lastUpdate}>{new Date(lastUpdate).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })}</time></small>}
          {session.execution && <small role="status">{session.execution}</small>}
          {waiting && <small>Waiting for the live supplier to reply.</small>}
        </div>
        <div className="inline-actions">
          {session.needsRetry && <Button variant="secondary" onClick={session.reconnect}>Retry connection</Button>}
          <Button variant="secondary" className="uiverse-gold-btn uiverse-cancel-btn" disabled={session.running || session.cancelling} onClick={session.cancel}>
            <span>{session.cancelling ? 'Cancelling…' : 'Cancel negotiation'}</span>
          </Button>
          <Button className="mission-action uiverse-gold-btn" disabled={session.running || session.cancelling} onClick={session.execute}>
            <span>
              {session.running ? 'Negotiation in progress' : snapshot.status === 'Draft' ? 'Start negotiation' : 'Continue negotiation'}
              <ActionArrow />
            </span>
          </Button>
        </div>
      </div>}
      <BuyerCredential token={token} />
    </Card>
    {snapshot.parentRfqId && <Button variant="secondary" className="parent-rfq" onClick={() => navigate(snapshot.parentRfqId!, 'compare')}>View parent RFQ</Button>}
    <MissionControl snapshot={snapshot} updates={updates} waves={session.waves} draft={draft} />
    {active && snapshot.liveSeatThreadId && snapshot.liveSeatInviteVersion !== null && <SeatInvitation
      id={id} seat={snapshot.liveSeatThreadId} owner={token} version={snapshot.liveSeatInviteVersion}
      refresh={session.refresh} onDenied={clearToken} />}
  </>;
}

export function WorkspacePage({ id, token, onToken, view = 'live', navigate, attempts, healthMode }: {
  id: string; token: string | null; onToken: (value: string | null) => void;
  view?: View; navigate?: Navigate; attempts?: Map<string, CommercialAttempt>; healthMode?: 'mock' | 'cerebras' | null;
}) {
  const localAttempts = useRef(new Map<string, CommercialAttempt>());
  const [localView, setLocalView] = useState<View>('live');
  return <div className="page-stack mission-page">
    {token
      ? <OwnedWorkspace key={id} id={id} token={token} view={navigate ? view : localView}
        attempts={attempts ?? localAttempts.current} healthMode={healthMode}
        navigate={navigate ?? ((_, view) => setLocalView(view))}
        clearToken={() => onToken(null)} />
      : <><div className="page-heading"><h1>{view === 'compare' ? 'Compare & Decide' : 'Live Negotiation'}</h1></div>
        <CredentialEntry onToken={onToken} /></>}
  </div>;
}
