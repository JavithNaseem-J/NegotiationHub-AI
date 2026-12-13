import { useEffect, useRef, useState } from 'react';
import { api, ApiClientError, newCapability } from '../api/client';
import { Button, Card } from './Primitives';

type Intent = { version: number; token: string | null; digest: string | null };

export function SeatInvitation({ id, seat, owner, version, refresh, onDenied }: {
  id: string; seat: string; owner: string; version: number; refresh: () => void; onDenied: () => void;
}) {
  const [pending, setPending] = useState<Intent | null>(null);
  const [result, setResult] = useState<{ token: string | null; expiresAt: string | null; version: number }>();
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const request = useRef<AbortController | null>(null);
  const management = useRef<HTMLDivElement>(null);
  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => {
    if (confirm) management.current?.querySelector('button')?.focus();
  }, [confirm]);
  const invitationVersion = Math.max(version, result?.version ?? 0);
  const credential = result && version <= result.version ? result.token : null;
  const expiresAt = credential ? result?.expiresAt : null;

  async function submit(revoke: boolean) {
    if (request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setBusy(true);
    setConfirm(false);
    setMessage('');
    let intent = pending;
    try {
      if (!intent) {
        const token = revoke ? null : newCapability('vnd');
        const bytes = token && await crypto.subtle.digest('SHA-256', new TextEncoder().encode(token));
        const digest = bytes ? Array.from(new Uint8Array(bytes), byte => byte.toString(16).padStart(2, '0')).join('') : null;
        intent = { version: invitationVersion, token, digest };
      }
      const reply = await api.invitation(id, seat, owner, intent.version, intent.digest,
        AbortSignal.any([controller.signal, AbortSignal.timeout(12_000)]));
      if (controller.signal.aborted) return;
      setPending(null);
      setResult({ token: intent.token, expiresAt: reply.expiresAt, version: reply.version });
      setMessage(revoke ? 'Invitation revoked.' : 'Invitation saved. Share the seat ID and credential separately.');
      refresh();
    } catch (error) {
      if (controller.signal.aborted) return;
      if (error instanceof ApiClientError && error.status === 403) { onDenied(); return; }
      if (error instanceof ApiClientError && error.status === 409) {
        setPending(null);
        setResult(undefined);
        setMessage('The invitation changed or the RFQ has closed. Refreshing the saved state.');
        refresh();
      } else {
        setPending(intent);
        setMessage('Invitation could not be confirmed. Retry the same request.');
      }
    } finally {
      request.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  function copy(value: string, copied: string) {
    if (!navigator.clipboard?.writeText) {
      setMessage('Clipboard unavailable. Select the value and copy it manually.');
      return;
    }
    void navigator.clipboard.writeText(value).then(() => setMessage(copied))
      .catch(() => setMessage('Clipboard unavailable. Select the value and copy it manually.'));
  }

  return <Card className="mission-invitation">
    <div className="invitation-heading">
      <div><h2>Live vendor invitation</h2><p>Share the seat link and credential separately through a secure channel.</p></div>
      {expiresAt && <p className="invitation-expiry">Expires <time dateTime={expiresAt}>{new Date(expiresAt).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })}</time></p>}
    </div>
    <div className="invitation-sharing">
      <div className="invitation-share-group">
        <span className="invitation-label">Seat ID</span>
        <p className="mono invitation-seat-id">{seat}</p>
        <div className="invitation-actions">
          <Button variant="secondary" onClick={() => copy(seat, 'Seat ID copied.')}>Copy seat ID</Button>
          {invitationVersion > 0 && <Button variant="secondary"
            onClick={() => copy(new URL(`/vendor-seat/${seat}`, location.origin).href, 'Seat link copied.')}>Copy seat link</Button>}
        </div>
      </div>
      {credential && <div className="invitation-share-group">
        <label className="invitation-label" htmlFor="vendor-credential">Vendor credential</label>
        <input id="vendor-credential" type="password" readOnly value={credential} autoComplete="off"
          onFocus={event => event.currentTarget.select()} />
        <div className="invitation-actions">
          <Button variant="secondary" onClick={() => copy(credential, 'Vendor credential copied.')}>Copy vendor credential</Button>
        </div>
      </div>}
    </div>
    <div className="invitation-management" ref={management}>
      {confirm ? <div className="invitation-confirm" role="group" aria-label="Confirm invitation revocation">
        <p>The current vendor credential will stop working.</p>
        <div className="invitation-actions">
          <Button variant="secondary" onClick={() => {
            setConfirm(false);
            requestAnimationFrame(() => management.current?.querySelector<HTMLButtonElement>('.revoke-invitation')?.focus());
          }}>Keep invitation</Button>
          <Button variant="secondary" className="confirm-invitation-revocation invitation-danger" onClick={() => void submit(true)}>Confirm revocation</Button>
        </div>
      </div> : <div className="invitation-actions">
        {pending ? <Button disabled={busy} onClick={() => void submit(pending.token === null)}>Retry invitation request</Button> : <>
          <Button className="issue-invitation" variant={invitationVersion ? 'secondary' : 'primary'} disabled={busy} onClick={() => void submit(false)}>
            {invitationVersion ? 'Issue new credential' : 'Issue invitation'}
          </Button>
          <Button className="revoke-invitation invitation-danger" variant="quiet" disabled={busy} onClick={() => setConfirm(true)}>Revoke invitation</Button>
        </>}
      </div>}
      {message && <p className="invitation-status" role="status">{message}</p>}
    </div>
  </Card>;
}
