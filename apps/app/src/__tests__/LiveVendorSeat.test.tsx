import { afterEach, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { App } from '../App';
import { newCapability } from '../api/client';
import fixtures from '../../../../docs/design/fixtures/core-api-v1.json';

afterEach(() => { vi.restoreAllMocks(); vi.useRealTimers(); window.history.replaceState(null, '', '/'); });

it('F1 buyer deep link never requests a vendor seat or sends a token from the URL', () => {
  window.history.replaceState(null, '', '/?rfq=saved-1&seat=seat-1#token=secret-from-old-link');
  const fetcher = vi.spyOn(globalThis, 'fetch');
  render(<App />);
  expect(screen.getByRole('heading', { name: /Enter your buyer credential/i })).toBeInTheDocument();
  expect(fetcher).not.toHaveBeenCalled();
  expect(screen.queryByText(/buyer target/i)).not.toBeInTheDocument();
});

const view = () => ({ ...fixtures.vendorView, turnDeadlineAt: new Date(Date.now() + 120_000).toISOString() });

function enter(token: string) {
  fireEvent.change(screen.getByLabelText('Vendor credential'), { target: { value: token } });
  fireEvent.click(screen.getByRole('button', { name: 'Open vendor seat' }));
}

it('opens the isolated seat without sending buyer traffic or reading a credential from the URL', async () => {
  window.history.replaceState(null, '', `/vendor-seat/${fixtures.vendorView.seatId}?rfq=private#old-token`);
  const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => Response.json({
    ...view(), buyerConstraints: { targetUnitPrice: 155, maximumUnitPrice: 180.17 }, ranking: [{ vendorName: 'Competing supplier' }],
  }));
  render(<App />);
  expect(screen.getByLabelText('Vendor credential')).toHaveAttribute('type', 'password');
  expect(fetcher).not.toHaveBeenCalled();
  expect(location.search + location.hash).toBe('');
  enter(newCapability('vnd'));
  expect(await screen.findByText('Café Tools')).toBeInTheDocument();
  expect(screen.getByLabelText('Unit price')).toHaveValue(null);
  expect(screen.queryByText(/buyer target|scoring|launch rfq/i)).toBeNull();
  expect(screen.queryByText(/155/)).not.toBeInTheDocument();
  expect(screen.queryByText(/180\.17|Competing supplier/)).toBeNull();
  const call = fetcher.mock.calls[0]!;
  expect(String(call[0])).toBe(`/api/v1/vendor-seats/${fixtures.vendorView.seatId}`);
  expect(new Headers(call[1]?.headers).has('Authorization')).toBe(false);
  expect(new Headers(call[1]?.headers).has('X-Vendor-Seat-Token')).toBe(true);
});

const denied = () => Response.json({ error: { code: 'INVALID_SEAT_TOKEN' } }, { status: 403 });
const seatUrl = `/vendor-seat/${fixtures.vendorView.seatId}`;
const isPost = (input: RequestInfo | URL) => String(input).endsWith('/reply');

it('shows a buyer exit without attributing the walk-away to the vendor', async () => {
  vi.spyOn(globalThis, 'fetch').mockResolvedValue(Response.json({
    ...view(), status: 'WalkedAway', buyerOffer: null, turnRef: null, turnDeadlineAt: null,
    transcript: [{
      round: 2, actor: 'BUYER', action: 'WALK_AWAY', offer: null,
      message: 'Buyer ended the negotiation.', outcome: 'CLOSED',
    }],
  }));
  await open();
  expect(screen.getByText('Buyer ended negotiation')).toBeVisible();
  expect(screen.queryByText('You walked away')).not.toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Submit offer' })).toBeDisabled();
});

it('shows a cancelled negotiation as closed to the vendor', async () => {
  vi.spyOn(globalThis, 'fetch').mockResolvedValue(Response.json({
    ...view(), status: 'Cancelled', turnRef: null, turnDeadlineAt: null,
  }));
  await open();
  expect(screen.getByText('Buyer cancelled the negotiation')).toBeVisible();
  expect(screen.getByRole('button', { name: 'Submit offer' })).toBeDisabled();
  expect(screen.queryByRole('timer')).not.toBeInTheDocument();
});

async function open() {
  history.replaceState(null, '', seatUrl);
  render(<App />);
  enter(newCapability('vnd'));
  await screen.findByRole('heading', { name: 'Café Tools' });
}

it.each(['Converged', 'MaxRoundsReached', 'WalkedAway', 'TimedOut', 'Cancelled', 'InvalidOrBlocked', 'Error'])(
  'stops automatic polling for %s while keeping manual refresh and revocation checks', async status => {
    vi.useFakeTimers();
    let revoked = false;
    const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => revoked ? denied()
      : Response.json({ ...view(), status, turnRef: null, turnDeadlineAt: null }));
    history.replaceState(null, '', seatUrl);
    render(<App />);
    await act(async () => enter(newCapability('vnd')));
    expect(screen.getByRole('button', { name: 'Submit offer' })).toBeDisabled();
    await act(async () => { await vi.advanceTimersByTimeAsync(10_000); });
    expect(fetcher).toHaveBeenCalledTimes(1);
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Refresh seat' })));
    expect(fetcher).toHaveBeenCalledTimes(2);
    revoked = true;
    await act(async () => window.dispatchEvent(new Event('focus')));
    expect(fetcher).toHaveBeenCalledTimes(3);
    expect(screen.getByLabelText('Vendor credential')).toBeVisible();
    expect(screen.queryByRole('heading', { name: 'Café Tools' })).not.toBeInTheDocument();
  },
);

it.each(['Active', 'WaitingHuman', 'ProcessingHuman'])(
  'continues polling while the supplier is %s', async status => {
    vi.useFakeTimers();
    const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => Response.json({ ...view(), status }));
    history.replaceState(null, '', seatUrl);
    render(<App />);
    await act(async () => enter(newCapability('vnd')));
    await act(async () => { await vi.advanceTimersByTimeAsync(2500); });
    expect(fetcher).toHaveBeenCalledTimes(2);
  },
);

it('keeps polling a terminal view while a reply receipt is unresolved, then stops after replay', async () => {
  vi.useFakeTimers();
  let posts = 0;
  const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
    if (isPost(input)) return Response.json(view(), { status: ++posts === 1 ? 202 : 200 });
    return Response.json(posts ? { ...view(), status: 'WalkedAway', turnRef: null, turnDeadlineAt: null } : view());
  });
  history.replaceState(null, '', seatUrl);
  render(<App />);
  await act(async () => enter(newCapability('vnd')));
  fill();
  await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Submit offer' })));
  expect(screen.getByText('You walked away')).toBeVisible();
  expect(screen.getByRole('button', { name: 'Retry same reply' })).toBeEnabled();
  await act(async () => { await vi.advanceTimersByTimeAsync(2500); });
  expect(fetcher.mock.calls.filter(([input]) => !isPost(input))).toHaveLength(3);
  await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Retry same reply' })));
  expect(screen.queryByRole('button', { name: 'Retry same reply' })).not.toBeInTheDocument();
  expect(screen.getByText('Reply recorded.')).toBeVisible();
  const calls = fetcher.mock.calls.length;
  await act(async () => { await vi.advanceTimersByTimeAsync(10_000); });
  expect(fetcher).toHaveBeenCalledTimes(calls);
  const attempts = fetcher.mock.calls.filter(([input]) => isPost(input));
  expect(attempts).toHaveLength(2);
  expect(attempts[0]?.[1]?.body).toEqual(attempts[1]?.[1]?.body);
  expect(attempts[0]?.[1]?.headers).toEqual(attempts[1]?.[1]?.headers);
});

it('leads with the current counteroffer and deadline, then the vendor reply', async () => {
  const seat = { ...view(), buyerOffer: { unitPrice: 147.25, deliveryDays: 8, paymentTerms: 'NET_30' } };
  vi.spyOn(globalThis, 'fetch').mockResolvedValue(Response.json(seat));
  await open();

  const counteroffer = screen.getByRole('region', { name: 'Latest buyer counteroffer' });
  expect(within(counteroffer).getByText('$147.25')).toBeVisible();
  expect(within(counteroffer).getByRole('time')).toHaveAttribute('datetime', seat.turnDeadlineAt);
  expect(within(counteroffer).getByRole('timer')).toBeVisible();

  const submit = screen.getByRole('button', { name: 'Submit offer' });
  const walkAway = screen.getByRole('button', { name: 'Walk away' });
  expect(counteroffer.compareDocumentPosition(submit) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(submit).toBeEnabled();
  expect(submit).toHaveClass('button-primary');
  expect(walkAway).toBeEnabled();
  expect(walkAway).toHaveClass('button-quiet');
  const transcript = screen.getByText('Negotiation transcript').closest('details');
  expect(transcript).not.toHaveAttribute('open');
});

function fill() {
  fireEvent.change(screen.getByLabelText('Unit price'), { target: { value: '170.25' } });
  fireEvent.change(screen.getByLabelText('Delivery days'), { target: { value: '9' } });
  fireEvent.change(screen.getByLabelText('Payment terms'), { target: { value: 'NET_30' } });
  fireEvent.change(screen.getByLabelText('Message to buyer (optional)'), { target: { value: 'Keep my draft message' } });
}

it('submits one structured offer, survives a pending response and uses the same body and key', async () => {
  let complete!: (response: Response) => void;
  let sent = 0;
  let current = view();
  const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
    if (!isPost(input)) return Response.json(current);
    if (++sent === 1) return new Promise(resolve => { complete = resolve; });
    const next = { ...view(), round: 2, turnRef: '00000000-0000-4000-8000-000000000022' };
    current = next;
    return Response.json(next);
  });
  await open();
  fill();
  const submit = screen.getByRole('button', { name: 'Submit offer' });
  fireEvent.click(submit);
  fireEvent.click(submit);
  expect(sent).toBe(1);
  await act(async () => complete(Response.json({ ...current, status: 'ProcessingHuman', turnRef: null }, { status: 202 })));
  expect(screen.getByLabelText('Message to buyer (optional)')).toHaveValue('Keep my draft message');
  fireEvent.click(await screen.findByRole('button', { name: 'Retry same reply' }));
  expect(await screen.findByText(/units · Round 2/)).toBeInTheDocument();
  expect(screen.getByLabelText('Unit price')).toHaveValue(null);
  const posts = fetcher.mock.calls.filter(([input]) => isPost(input));
  expect(posts).toHaveLength(2);
  expect(posts[0]?.[1]?.body).toBe(posts[1]?.[1]?.body);
  expect(posts[0]?.[1]?.headers).toEqual(posts[1]?.[1]?.headers);
  expect(JSON.parse(String(posts[0]?.[1]?.body))).toEqual({
    action: 'OFFER', turnRef: fixtures.vendorView.turnRef, unitPrice: 170.25, deliveryDays: 9,
    paymentTerms: 'NET_30', message: 'Keep my draft message',
  });
});

it('withdraws data on revocation and keeps the draft in memory after valid re-entry', async () => {
  let revoked = false;
  let deniedOnce = false;
  let round = 1;
  const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
    if (isPost(input) && !deniedOnce) { revoked = true; deniedOnce = true; return denied(); }
    if (isPost(input)) round = 2;
    return revoked ? denied() : Response.json({ ...view(), round });
  });
  await open();
  fill();
  fireEvent.click(screen.getByRole('button', { name: 'Submit offer' }));
  expect(await screen.findByRole('alert')).toHaveTextContent(/invalid, expired, revoked/i);
  expect(screen.queryByRole('heading', { name: 'Café Tools' })).toBeNull();
  revoked = false;
  enter(newCapability('vnd'));
  expect(await screen.findByLabelText('Message to buyer (optional)')).toHaveValue('Keep my draft message');
  const posts = fetcher.mock.calls.filter(([input]) => isPost(input));
  expect(posts).toHaveLength(1);
  fireEvent.click(screen.getByRole('button', { name: 'Submit offer' }));
  expect(await screen.findByText(/units · Round 2/)).toBeInTheDocument();
  const [, retried] = fetcher.mock.calls.filter(([input]) => isPost(input)).at(-1)!;
  expect(JSON.parse(String(retried?.body))).toEqual(expect.objectContaining({ message: 'Keep my draft message' }));
  expect(localStorage.length).toBe(0);
  expect(sessionStorage.length).toBe(0);
});

it('clears local commercial terms when the vendor enters a different seat', async () => {
  const otherSeat = '00000000-0000-4000-8000-000000000099';
  vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
    if (isPost(input)) return denied();
    return Response.json(String(input).endsWith(otherSeat)
      ? { ...view(), seatId: otherSeat, vendorName: 'Another vendor' } : view());
  });
  await open();
  fill();
  fireEvent.click(screen.getByRole('button', { name: 'Submit offer' }));
  expect(await screen.findByRole('alert')).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText('Seat ID'), { target: { value: otherSeat } });
  enter(newCapability('vnd'));
  expect(await screen.findByText('Another vendor')).toBeInTheDocument();
  expect(screen.getByLabelText('Unit price')).toHaveValue(null);
  expect(screen.getByLabelText('Message to buyer (optional)')).toHaveValue('');
});

it('requires walk-away confirmation and reconciles a stale submit without dropping the draft', async () => {
  let stale = false;
  const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
    if (isPost(input)) {
      stale = true;
      return Response.json({ error: { code: 'STATE_CONFLICT' } }, { status: 409 });
    }
    return Response.json(stale ? { ...view(), status: 'TimedOut', turnRef: null, turnDeadlineAt: null } : view());
  });
  await open();
  fill();
  fireEvent.click(screen.getByRole('button', { name: 'Walk away' }));
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Keep editing' }));
  expect(fetcher.mock.calls.some(([input]) => isPost(input))).toBe(false);
  fireEvent.click(screen.getByRole('button', { name: 'Walk away' }));
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Confirm walk away' }));
  expect(await screen.findByText('Turn expired')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Submit offer' })).toBeDisabled();
  expect(screen.getByLabelText('Message to buyer (optional)')).toHaveValue('Keep my draft message');
  const post = fetcher.mock.calls.find(([input]) => isPost(input))!;
  expect(JSON.parse(String(post[1]?.body))).toEqual({ action: 'WALK_AWAY', turnRef: fixtures.vendorView.turnRef });
  expect(fetcher.mock.calls.every(([input]) => String(input).startsWith('/api/v1/vendor-seats/'))).toBe(true);
});

it('locks at local expiry and checks the authoritative turn using only the vendor GET', async () => {
  vi.useFakeTimers();
  const deadline = new Date(Date.now() + 1000).toISOString();
  let reads = 0;
  const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => Response.json(++reads === 1
    ? { ...view(), turnDeadlineAt: deadline }
    : { ...view(), status: 'TimedOut', turnRef: null, turnDeadlineAt: null }));
  history.replaceState(null, '', seatUrl);
  render(<App />);
  await act(async () => enter(newCapability('vnd')));
  expect(screen.getByRole('timer')).toHaveTextContent('00:01');
  await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
  expect(screen.getByRole('timer')).toHaveTextContent('00:00');
  expect(screen.getByRole('button', { name: 'Submit offer' })).toBeDisabled();
  expect(screen.getByText('Checking turn status')).toBeInTheDocument();
  await act(async () => { await vi.advanceTimersByTimeAsync(21); });
  expect(screen.getByText('Turn expired')).toBeInTheDocument();
  expect(fetcher.mock.calls).toHaveLength(2);
  expect(fetcher.mock.calls.every(([input, options]) => String(input).endsWith(fixtures.vendorView.seatId) && options?.method === 'GET')).toBe(true);
});

it('checks the persisted deadline immediately on browser lifecycle resume', async () => {
  vi.useFakeTimers();
  const start = Date.now();
  let reads = 0;
  const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => Response.json(++reads === 1
    ? { ...view(), turnDeadlineAt: new Date(start + 5000).toISOString() }
    : { ...view(), status: 'TimedOut', turnRef: null, turnDeadlineAt: null }));
  history.replaceState(null, '', seatUrl);
  render(<App />);
  await act(async () => enter(newCapability('vnd')));
  expect(screen.getByRole('timer')).toHaveTextContent('00:05');
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(true);
  act(() => document.dispatchEvent(new Event('freeze')));
  vi.setSystemTime(start + 6000);
  expect(fetcher).toHaveBeenCalledTimes(1);
  await act(async () => document.dispatchEvent(new Event('resume')));
  expect(screen.getByText('Turn expired')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Submit offer' })).toBeDisabled();
  expect(fetcher).toHaveBeenCalledTimes(2);
  await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
  expect(fetcher).toHaveBeenCalledTimes(2);
});

it('keeps the last view read-only during connection loss and resyncs on return', async () => {
  let reconnect = false;
  vi.spyOn(globalThis, 'fetch').mockImplementation(async () => Response.json({
    ...view(), round: reconnect ? 2 : 1,
    transcript: [{ ...view().transcript[0], message: '<img src=x onerror=alert(1)>' }],
  }));
  await open();
  fill();
  act(() => window.dispatchEvent(new Event('offline')));
  expect(screen.getByText(/Connection lost/)).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Submit offer' })).toBeDisabled();
  expect(screen.getByText('<img src=x onerror=alert(1)>')).toBeInTheDocument();
  expect(document.querySelector('img[src=x]')).toBeNull();
  reconnect = true;
  act(() => window.dispatchEvent(new Event('online')));
  expect(await screen.findByText(/units · Round 2/)).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Submit offer' })).toBeEnabled();
  expect(screen.getByLabelText('Message to buyer (optional)')).toHaveValue('Keep my draft message');
});
