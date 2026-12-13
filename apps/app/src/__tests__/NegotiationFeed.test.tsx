import { afterEach, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { App } from '../App';
import { WorkspacePage } from '../pages/WorkspacePage';
import { newBuyerToken } from '../api/client';
import fixtures from '../../../../docs/design/fixtures/core-api-v1.json';

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); window.history.replaceState(null, '', '/'); });

it('unauthorized deep link does not start execution, open SSE, or invent negotiation activity', () => {
  window.history.replaceState(null, '', '/?rfq=saved-1');
  const fetcher = vi.spyOn(globalThis, 'fetch');
  render(<App />);
  expect(screen.getByRole('heading', { name: 'Live Negotiation' })).toBeInTheDocument();
  expect(screen.queryByText(/Round 1 started/i)).not.toBeInTheDocument();
  expect(fetcher).not.toHaveBeenCalled();
});

const draft = fixtures.buyerSnapshot;
const response = (value: unknown) => new Response(JSON.stringify(value));
const terminal = { ...draft, status: 'PendingApproval', lastEventCursor: 5,
  rankedOffers: [fixtures.comparisonExamples.rankedOffer] };

function frame(cursor: number, eventType: string, payload: object, threadId: string | null, delivery = 'live') {
  return `id: v1:${draft.id}:${cursor}\nevent: audit\ndata: ${JSON.stringify({
    cursor, eventId: cursor + 100, rfqId: draft.id, threadId, createdAt: draft.updatedAt, eventType, payload, delivery,
  })}\n\n`;
}

function channel() {
  let stream!: ReadableStreamDefaultController<Uint8Array>;
  const body = new ReadableStream<Uint8Array>({ start(controller) { stream = controller; } });
  return {
    response: new Response(body, { headers: { 'Content-Type': 'text/event-stream' } }),
    send: (value: string) => stream.enqueue(new TextEncoder().encode(value)),
    close: () => stream.close(),
  };
}

const offer = {
  roundNumber: 1, actor: 'VENDOR_AI', action: 'OFFER', unitPrice: 190, deliveryDays: 11,
  paymentTerms: 'NET_30', message: '<img src=x onerror=alert(1)>', guardrailStatus: 'BLOCKED',
  guardrailViolations: ['EXCEEDS_MAX_BUDGET'], retryUsed: true,
};

it('shows blocked offers before the lanes, retains the latest quote, and filters both with one control', async () => {
  const live = channel();
  vi.spyOn(globalThis, 'fetch').mockImplementation(async input => input instanceof Request ? live.response : response(draft));
  const { unmount } = render(<WorkspacePage id={draft.id} token="buyer-test" onToken={vi.fn()} />);
  await screen.findByText('Observing committed events');
  const vendor = draft.threads[1]!;
  expect(screen.queryByText('View negotiation map')).toBeNull();

  await act(async () => {
    live.send(frame(2, 'ROUND_RECORDED', offer, vendor.id));
    live.send(frame(3, 'ROUND_RECORDED', {
      ...offer, roundNumber: 2, unitPrice: 165, guardrailStatus: 'PASSED', guardrailViolations: [],
    }, vendor.id));
    live.send(frame(4, 'ROUND_RECORDED', {
      ...offer, roundNumber: 3, action: 'WALK_AWAY', unitPrice: null, deliveryDays: null, paymentTerms: null,
      guardrailStatus: 'WALK_AWAY', guardrailViolations: [],
    }, vendor.id));
  });

  const blocked = await screen.findByRole('region', { name: 'Blocked supplier offers' });
  const lane = screen.getByRole('article', { name: vendor.vendorName });
  const audit = screen.getByText('Audit history · 4 records');
  expect(blocked.compareDocumentPosition(lane) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(lane.compareDocumentPosition(audit) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(blocked).toHaveTextContent(/USD\s+190\.00.*Exceeds maximum unit price/);
  expect(within(lane).getByText(/\$165.00/)).toBeVisible();
  expect(screen.getAllByRole('combobox')).toHaveLength(1);
  fireEvent.change(screen.getByLabelText('Supplier'), { target: { value: draft.threads[0]!.id } });
  expect(screen.queryByRole('region', { name: 'Blocked supplier offers' })).toBeNull();
  expect(screen.queryByRole('article', { name: vendor.vendorName })).toBeNull();
  unmount();
  live.close();
});

it('starts an independent execution once and renders committed supplier events, escaping audit messages', async () => {
  const live = channel();
  let resolveExecution!: (value: Response) => void;
  const execution = new Promise<Response>(resolve => { resolveExecution = resolve; });
  let snapshot = draft as typeof draft | typeof terminal;
  const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
    if (input instanceof Request) return live.response;
    if (String(input).endsWith('/execute')) return execution;
    return response(snapshot);
  });
  const { container } = render(<WorkspacePage id={draft.id} token="buyer-test" onToken={vi.fn()} />);
  await screen.findByText('Observing committed events');
  const button = screen.getByRole('button', { name: 'Start negotiation' });
  fireEvent.click(button);
  fireEvent.click(button);
  expect(fetcher.mock.calls.filter(([url]) => String(url).endsWith('/execute'))).toHaveLength(1);
  const vendor = draft.threads[1]!;
  const round = frame(2, 'ROUND_RECORDED', offer, vendor.id);
  live.send(`: heartbeat\n\n${round}${round}`);
  const lane = await screen.findByRole('article', { name: vendor.vendorName });
  expect(await within(lane).findByText(/\$190.00/)).toBeInTheDocument();
  expect(within(lane).getByText('EXCEEDS_MAX_BUDGET')).toBeInTheDocument();
  expect(within(lane).getByText(/Retry recorded/)).toBeInTheDocument();
  expect(within(screen.getByRole('article', { name: draft.threads[0]!.vendorName })).queryByText(/\$190.00/)).toBeNull();
  expect(lane.querySelector('.rule-highlight')).toHaveTextContent('Policy blocked');
  expect(container.querySelectorAll('.rule-highlight, .lane-highlight')).toHaveLength(1);
  fireEvent.click(screen.getByText('Audit history · 2 records'));
  expect(await screen.findByText(offer.message)).toBeInTheDocument();
  const audit = await screen.findByText('Record #102 · ROUND_RECORDED');
  fireEvent.click(audit);
  await waitFor(() => expect(audit.closest('details')?.querySelector('pre')?.textContent).toContain('ROUND_RECORDED'));
  expect(container.querySelector('img[src="x"]')).toBeNull();
  fireEvent.change(screen.getByLabelText('Supplier'), { target: { value: vendor.id } });
  expect(screen.getAllByRole('article')).toHaveLength(1);
  fireEvent.change(screen.getByLabelText('Supplier'), { target: { value: '' } });
  expect(screen.getAllByRole('article')).toHaveLength(draft.threads.length);
  live.send(frame(3, 'ROUND_RECORDED', { ...offer, guardrailViolations: [], message: 'Separate supplier offer' }, draft.threads[0]!.id));
  expect(await screen.findByText('Separate supplier offer')).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText('Supplier'), { target: { value: vendor.id } });
  expect(screen.getByText(offer.message)).toBeInTheDocument();
  expect(screen.queryByText('Separate supplier offer')).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText('Supplier'), { target: { value: '' } });
  expect(screen.getByText('Separate supplier offer')).toBeInTheDocument();

  snapshot = terminal;
  await act(async () => {
    resolveExecution(response({ status: 'PendingApproval', workRemaining: false }));
    live.close();
  });
  fireEvent.click(await screen.findByRole('button', { name: 'Open comparison handoff' }));
  expect(screen.getByRole('heading', { name: 'Compare & Decide' })).toHaveFocus();
  expect(within(screen.getByRole('table', { name: 'Eligible supplier offers' })).getByText('$165.00')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Approve' })).toBeEnabled();
  fireEvent.click(screen.getByRole('button', { name: 'Approve' }));
  expect(screen.getByRole('dialog', { name: 'Confirm approval' }))
    .toHaveTextContent(`Approve ${fixtures.comparisonExamples.rankedOffer.vendorName}`);
  expect(fetcher.mock.calls.some(([input]) => String(input).endsWith('/decision'))).toBe(false);
});

it('reconciles an interrupted stream and resumes exclusively without replay motion', async () => {
  const first = channel();
  const second = channel();
  const vendor = draft.threads[1]!;
  let streamCount = 0;
  const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
    if (input instanceof Request) return streamCount++ === 0 ? first.response : second.response;
    // A response behind an already applied frame must not rewind the cursor or remove the record.
    return response(draft);
  });
  const { container, unmount } = render(<WorkspacePage id={draft.id} token="buyer-test" onToken={vi.fn()} />);
  await screen.findByText('Observing committed events');
  first.send(frame(2, 'ROUND_RECORDED', offer, vendor.id, 'replay'));
  await screen.findByText(/\$190.00/);
  expect(container.querySelector('.rule-highlight')).toBeNull();
  expect(container.querySelector('.lane-highlight')).toBeNull();
  first.close();
  await screen.findByText('Reconnecting to audit feed');
  await waitFor(() => expect(streamCount).toBe(2), { timeout: 3000 });
  const request = fetcher.mock.calls.filter(([input]) => input instanceof Request).at(-1)?.[0] as Request;
  expect(new URL(request.url).searchParams.get('after')).toBe('2');
  const hydrationCalls = fetcher.mock.calls.filter(([input]) => String(input).endsWith(`/rfqs/${draft.id}`));
  expect(hydrationCalls).toHaveLength(2);
  expect(screen.getByText(/\$190.00/)).toBeInTheDocument();
  second.send(frame(3, 'ROUND_RECORDED', { ...offer, unitPrice: 180 }, vendor.id, 'replay'));
  expect(await within(screen.getByRole('article', { name: vendor.vendorName })).findByText(/\$180.00/)).toBeInTheDocument();
  expect(container.querySelector('.rule-highlight')).toBeNull();
  expect(container.querySelector('.lane-highlight')).toBeNull();
  unmount();
  expect(request.signal.aborted).toBe(true);
  second.close();
});

it('hydrates a committed approval handoff and closes the observer even before stream EOF', async () => {
  const live = channel();
  let snapshot: unknown = draft;
  const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async input =>
    input instanceof Request ? live.response : response(snapshot));
  render(<WorkspacePage id={draft.id} token="buyer-test" onToken={vi.fn()} />);
  await screen.findByText('Observing committed events');
  const announcement = screen.getAllByRole('status').find(region => region.classList.contains('sr-only'));
  expect(announcement).toBeEmptyDOMElement();
  const start = screen.getByRole('button', { name: 'Start negotiation' });
  start.focus();
  start.blur();
  const request = fetcher.mock.calls.find(([input]) => input instanceof Request)?.[0] as Request;
  snapshot = terminal;
  live.send(frame(2, 'RFQ_STATUS_PENDINGAPPROVAL', { newStatus: 'PendingApproval' }, null));
  expect(await screen.findByRole('button', { name: 'Open comparison handoff' })).toBeEnabled();
  expect(screen.getByRole('button', { name: 'Open comparison handoff' })).toHaveFocus();
  expect(screen.getByText('Pending Approval')).toHaveClass('status-attention');
  expect(screen.getByRole('status')).toBe(announcement);
  expect(announcement).toHaveTextContent('Pending approval. The supplier comparison is ready for review.');
  expect(request.signal.aborted).toBe(true);
  expect(screen.queryByText(/reconnecting|retry observation/i)).not.toBeInTheDocument();
  expect(fetcher.mock.calls.filter(([input]) => input instanceof Request)).toHaveLength(1);
});

it('keeps focus on the supplier filter if the user leaves the execution controls', async () => {
  const live = channel();
  let snapshot: unknown = draft;
  vi.spyOn(globalThis, 'fetch').mockImplementation(async input =>
    input instanceof Request ? live.response : response(snapshot));
  render(<WorkspacePage id={draft.id} token="buyer-test" onToken={vi.fn()} />);
  await screen.findByText('Observing committed events');
  screen.getByRole('button', { name: 'Start negotiation' }).focus();
  const filter = screen.getByRole('combobox', { name: 'Supplier' });
  filter.focus();
  snapshot = terminal;
  live.send(frame(2, 'RFQ_STATUS_PENDINGAPPROVAL', { newStatus: 'PendingApproval' }, null));
  expect(await screen.findByRole('button', { name: 'Open comparison handoff' })).toBeEnabled();
  expect(filter).toHaveFocus();
});

it('keeps a healthy transport label across a normal quiet follow window', async () => {
  const first = channel();
  const next = channel();
  const now = Date.now();
  const clock = vi.spyOn(Date, 'now').mockReturnValue(now);
  let opens = 0;
  vi.spyOn(globalThis, 'fetch').mockImplementation(async input =>
    input instanceof Request ? (opens++ === 0 ? first.response : next.response) : response(draft));
  const { unmount } = render(<WorkspacePage id={draft.id} token="buyer-test" onToken={vi.fn()} />);
  await screen.findByText('Observing committed events');
  clock.mockReturnValue(now + 5_000);
  await act(async () => first.close());
  expect(screen.queryByText('Reconnecting to audit feed')).not.toBeInTheDocument();
  expect(opens).toBe(1);
  await waitFor(() => expect(opens).toBe(2), { timeout: 2_000 });
  unmount();
  next.close();
});

it('clears private rows and cancels observation on stream authorization failure', async () => {
  const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async input => input instanceof Request
    ? new Response('{}', { status: 403 }) : response(draft));
  render(<WorkspacePage id={draft.id} token="buyer-test" onToken={vi.fn()} />);
  expect(await screen.findByRole('alert')).toHaveTextContent('Access expired');
  expect(screen.queryByRole('article')).toBeNull();
  expect((fetcher.mock.calls.find(([input]) => input instanceof Request)?.[0] as Request).signal.aborted).toBe(true);
});

it('honors reduced motion for newly observed records', async () => {
  vi.spyOn(window, 'matchMedia').mockImplementation(query => ({
    matches: query.includes('reduced-motion'), media: query, addEventListener: vi.fn(), removeEventListener: vi.fn(),
  }) as unknown as MediaQueryList);
  const live = channel();
  vi.spyOn(globalThis, 'fetch').mockImplementation(async input => input instanceof Request ? live.response : response(draft));
  const { container, unmount } = render(<WorkspacePage id={draft.id} token="buyer-test" onToken={vi.fn()} />);
  await screen.findByText('Observing committed events');
  live.send(frame(2, 'ROUND_RECORDED', offer, draft.threads[1]!.id));
  expect(await screen.findByText(/\$190.00/)).toBeInTheDocument();
  expect(container.querySelector('.rule-highlight')).toBeNull();
  expect(container.querySelector('.lane-highlight')).toBeNull();
  unmount();
  live.close();
});

it.each(['live', 'replay', 'reduced'])(
  'applies %s motion rules to supplier offers, buyer counters, and supplier status changes', async delivery => {
    if (delivery === 'reduced') vi.spyOn(window, 'matchMedia').mockImplementation(query => ({
      matches: query.includes('reduced-motion'), media: query, addEventListener: vi.fn(), removeEventListener: vi.fn(),
    }) as unknown as MediaQueryList);
    const live = channel();
    vi.spyOn(globalThis, 'fetch').mockImplementation(async input => input instanceof Request ? live.response : response(draft));
    const { container, unmount } = render(<WorkspacePage id={draft.id} token="buyer-test" onToken={vi.fn()} />);
    await screen.findByText('Observing committed events');
    const vendor = draft.threads[1]!;
    const source = delivery === 'replay' ? 'replay' : 'live';
    await act(async () => {
      live.send(frame(2, 'ROUND_RECORDED', offer, vendor.id, source));
      live.send(frame(3, 'ROUND_RECORDED', {
        ...offer, actor: 'BUYER_AI', action: 'COUNTER_OFFER', unitPrice: 160,
        guardrailStatus: 'PASSED', guardrailViolations: [],
      }, vendor.id, source));
      live.send(frame(4, 'THREAD_STATUS_CHANGED', {
        oldStatus: 'Active', newStatus: 'WaitingHuman', roundNumber: 1,
      }, vendor.id, source));
    });
    const lane = screen.getByRole('article', { name: vendor.vendorName });
    expect(await within(lane).findByText('Waiting Human')).toBeInTheDocument();
    expect(within(lane).getByText('$190.00')).toBeInTheDocument();
    expect(within(lane).getByText('$160.00')).toBeInTheDocument();
    expect(within(lane).getByText(/Policy blocked/)).toBeInTheDocument();
    expect(within(lane).getByText(/Policy passed/)).toBeInTheDocument();
    expect(lane.querySelectorAll('.rule-highlight')).toHaveLength(delivery === 'live' ? 2 : 0);
    expect(lane.querySelectorAll('.lane-highlight')).toHaveLength(delivery === 'live' ? 1 : 0);
    expect(container.querySelectorAll('.rule-highlight, .lane-highlight')).toHaveLength(delivery === 'live' ? 3 : 0);
    unmount();
    live.close();
  },
);

it('shares a separate invitation capability, copies locator and credential securely, and repeats only the digest on an uncertain response', async () => {
  const digest = vi.fn().mockResolvedValue(new Uint8Array(32).fill(18).buffer);
  vi.stubGlobal('crypto', {
    getRandomValues: crypto.getRandomValues.bind(crypto), subtle: { digest },
  });
  const writeText = vi.fn().mockResolvedValue(undefined);
  const originalClipboard = Object.getOwnPropertyDescriptor(navigator, 'clipboard');
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
  const live = channel();
  const bodies: string[] = [];
  const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    if (input instanceof Request) return live.response;
    if (String(input).endsWith('/invitation')) {
      bodies.push(String(init?.body));
      if (bodies.length === 1) throw new TypeError('Connection lost');
      return response({ seatId: draft.liveSeatThreadId, expiresAt: draft.updatedAt, version: bodies.length - 1 });
    }
    return response(draft);
  });
  try {
    const { unmount } = render(<WorkspacePage id={draft.id} token="buyer-test" onToken={vi.fn()} />);
    const inviteSection = (await screen.findByRole('heading', { name: 'Live vendor invitation' })).closest('section')!;
    fireEvent.click(within(inviteSection).getByRole('button', { name: 'Copy seat ID' }));
    expect(await within(inviteSection).findByRole('status')).toHaveTextContent('Seat ID copied.');
    expect(writeText).toHaveBeenLastCalledWith(draft.liveSeatThreadId);

    fireEvent.click(within(inviteSection).getByRole('button', { name: 'Issue invitation' }));
    fireEvent.click(await within(inviteSection).findByRole('button', { name: 'Retry invitation request' }));
    const credential = await within(inviteSection).findByLabelText('Vendor credential') as HTMLInputElement;
    expect(credential.type).toBe('password');
    expect(credential.value).toMatch(/^vnd_[A-Za-z0-9_-]{43}$/);
    expect(await within(inviteSection).findByRole('status')).toHaveTextContent('Invitation saved. Share the seat ID and credential separately.');
    expect(bodies[0]).toBe(bodies[1]);
    expect(digest).toHaveBeenCalledWith('SHA-256', new TextEncoder().encode(credential.value));
    expect(JSON.parse(bodies[1]!)).toEqual({
      expectedVersion: 0, tokenDigest: '12'.repeat(32),
    });
    expect(fetcher.mock.calls.some(([input]) => String(input).includes(credential.value))).toBe(false);

    fireEvent.click(within(inviteSection).getByRole('button', { name: 'Copy seat link' }));
    expect(await within(inviteSection).findByRole('status')).toHaveTextContent('Seat link copied.');
    const copiedLink = String(writeText.mock.calls.at(-1)?.[0]);
    expect(copiedLink).toBe(`${window.location.origin}/vendor-seat/${draft.liveSeatThreadId}`);
    expect(copiedLink).not.toContain(credential.value);
    expect(copiedLink).not.toMatch(/[?#]/);

    fireEvent.click(within(inviteSection).getByRole('button', { name: 'Copy vendor credential' }));
    expect(await within(inviteSection).findByRole('status')).toHaveTextContent('Vendor credential copied.');
    expect(writeText).toHaveBeenLastCalledWith(credential.value);

    writeText.mockRejectedValueOnce(new Error('Clipboard denied'));
    fireEvent.click(within(inviteSection).getByRole('button', { name: 'Copy seat link' }));
    expect(await within(inviteSection).findByRole('status')).toHaveTextContent('Clipboard unavailable. Select the value and copy it manually.');

    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: undefined });
    fireEvent.click(within(inviteSection).getByRole('button', { name: 'Copy seat ID' }));
    expect(within(inviteSection).getByRole('status')).toHaveTextContent('Clipboard unavailable. Select the value and copy it manually.');

    fireEvent.click(within(inviteSection).getByRole('button', { name: 'Revoke invitation' }));
    fireEvent.click(within(inviteSection).getByRole('button', { name: 'Confirm revocation' }));
    expect(await within(inviteSection).findByText('Invitation revoked.')).toBeInTheDocument();
    expect(JSON.parse(bodies[2]!)).toEqual({ expectedVersion: 1, tokenDigest: null });
    expect(screen.queryByLabelText('Vendor credential')).toBeNull();
    unmount();
  } finally {
    if (originalClipboard) Object.defineProperty(navigator, 'clipboard', originalClipboard);
    else Reflect.deleteProperty(navigator, 'clipboard');
    live.close();
  }
});

it('keeps a timed-out supplier lane visible alongside eligible offers through comparison handoff', async () => {
  const live = channel();
  const seat = draft.threads[0]!;
  const supplier = draft.threads[1]!;
  const waitingSnapshot = {
    ...draft,
    status: 'Negotiating',
    threads: [
      { ...seat, status: 'WaitingHuman', currentRound: 1, turnDeadlineAt: '2026-12-01T10:03:00Z' },
      { ...supplier, status: 'Converged', currentRound: 3 },
    ],
  };
  const timedOutSnapshot = {
    ...terminal,
    threads: [
      { ...seat, status: 'TimedOut', currentRound: 1, turnDeadlineAt: null },
      { ...supplier, status: 'Converged', currentRound: 3 },
    ],
  };
  let current: unknown = waitingSnapshot;
  const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async input =>
    input instanceof Request ? live.response : response(current));

  render(<WorkspacePage id={draft.id} token="buyer-test" onToken={vi.fn()} />);
  const timedOutLane = await screen.findByRole('article', { name: seat.vendorName });
  expect(within(timedOutLane).getByText('Waiting Human')).toBeInTheDocument();
  expect(within(timedOutLane).getByText(/Waiting for vendor reply/)).toBeInTheDocument();

  current = timedOutSnapshot;
  live.send(frame(2, 'HUMAN_TIMEOUT', { expiredAt: '2026-12-01T10:03:05Z', roundNumber: 1 }, seat.id));
  live.send(frame(3, 'THREAD_STATUS_CHANGED', { previousStatus: 'WaitingHuman', newStatus: 'TimedOut', roundNumber: 1 }, seat.id));
  live.send(frame(4, 'RFQ_STATUS_PENDINGAPPROVAL', { newStatus: 'PendingApproval' }, null));

  const handoff = await screen.findByRole('button', { name: 'Open comparison handoff' });
  expect(handoff).toBeEnabled();
  expect(within(timedOutLane).getByText('Timed Out')).toBeInTheDocument();
  expect(within(timedOutLane).queryByText(/Waiting for vendor reply/)).toBeNull();
  expect(within(screen.getByRole('article', { name: supplier.vendorName })).getByText('Converged')).toBeInTheDocument();
  expect(screen.getAllByRole('article')).toHaveLength(2);
  expect((fetcher.mock.calls.find(([input]) => input instanceof Request)?.[0] as Request).signal.aborted).toBe(true);

  fireEvent.click(handoff);
  expect(await screen.findByRole('heading', { name: 'Compare & Decide' })).toBeInTheDocument();
  expect(within(screen.getByRole('table', { name: 'Eligible supplier offers' })).getByText('Supply Co')).toBeInTheDocument();
  expect(screen.getByRole('table', { name: 'Eligible supplier offers' })).not.toHaveTextContent(seat.vendorName);
  expect(screen.getByRole('button', { name: 'Approve' })).toBeEnabled();
  fireEvent.click(screen.getByRole('button', { name: 'Approve' }));
  expect(screen.getByRole('dialog', { name: 'Confirm approval' })).toHaveTextContent(`Approve ${supplier.vendorName}`);
});

it('reopens an authorized saved RFQ after manual credential entry and rejects a malformed credential', async () => {
  const token = newBuyerToken();
  window.history.replaceState(null, '', `/?rfq=${draft.id}`);
  const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => response(terminal));
  render(<App />);
  fireEvent.click(screen.getByRole('button', { name: 'Open RFQ' }));
  expect(screen.getByRole('alert')).toHaveTextContent('Enter a valid buyer credential.');
  expect(fetcher).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText('Buyer credential'), { target: { value: token } });
  fireEvent.click(screen.getByRole('button', { name: 'Open RFQ' }));
  expect(await screen.findByRole('button', { name: 'Open comparison handoff' })).toBeInTheDocument();
  expect(fetcher.mock.calls[0]?.[1]?.headers).toEqual({ Authorization: `Bearer ${token}` });
  expect(window.location.href.includes(token)).toBe(false);
  expect(Object.values(sessionStorage).includes(token)).toBe(false);
  expect(Object.values(localStorage).includes(token)).toBe(false);
});

it('backs off on a claimed execution, then continues only when the backend reports remaining work', async () => {
  const live = channel();
  let calls = 0;
  let current: unknown = draft;
  vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
    if (input instanceof Request) return live.response;
    if (!String(input).endsWith('/execute')) return response(current);
    calls += 1;
    if (calls === 1) return new Response(JSON.stringify({ error: { code: 'IN_FLIGHT', message: 'Claim held' } }), { status: 409 });
    if (calls === 2) return response({ status: 'Negotiating', workRemaining: true });
    current = { ...terminal, status: 'NoDeal', rankedOffers: [] };
    return response({ status: 'NoDeal', workRemaining: false });
  });
  const { unmount } = render(<WorkspacePage id={draft.id} token="buyer-test" onToken={vi.fn()} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Start negotiation' }));
  expect(await screen.findByText(/holds the execution claim/)).toBeInTheDocument();
  expect(calls).toBe(1);
  fireEvent.click(await screen.findByRole('button', { name: 'Open recovery handoff' }, { timeout: 4000 }));
  expect(calls).toBe(3);
  expect(screen.getByRole('heading', { name: 'No eligible deal' })).toBeInTheDocument();
  unmount();
  live.close();
});

it('completes a seven-slice rate-limited negotiation on the same RFQ without duplicate concurrent calls', async () => {
  const live = channel();
  const seenUrls: string[] = [];
  let execCalls = 0;
  let current: unknown = draft;
  vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
    if (input instanceof Request) return live.response;
    const url = String(input);
    if (!url.endsWith('/execute')) return response(current);
    seenUrls.push(url);
    execCalls += 1;
    if (execCalls < 7) {
      current = { ...draft, status: 'Negotiating', lastEventCursor: Math.min(5, execCalls) };
      return response({ status: 'Negotiating', workRemaining: true });
    }
    current = terminal;
    return response({ status: 'PendingApproval', workRemaining: false });
  });

  const { unmount } = render(<WorkspacePage id={draft.id} token="buyer-test" onToken={vi.fn()} />);
  const start = await screen.findByRole('button', { name: 'Start negotiation' });
  fireEvent.click(start);
  fireEvent.click(start);
  await screen.findByText(/step 2 of 12/i, {}, { timeout: 4_000 });
  const handoff = await screen.findByRole('button', { name: 'Open comparison handoff' }, { timeout: 8_000 });
  expect(handoff).toBeEnabled();
  expect(execCalls).toBe(7);
  expect(seenUrls.every(url => url.endsWith(`/rfqs/${draft.id}/execute`))).toBe(true);
  unmount();
  live.close();
}, 15_000);

it('respects server Retry-After quota guidance and enforces a finite continuation cap with manual recovery', async () => {
  const live = channel();
  let execCalls = 0;
  let current: unknown = draft;
  vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
    if (input instanceof Request) return live.response;
    if (!String(input).endsWith('/execute')) return response(current);
    execCalls += 1;
    if (execCalls === 1) {
      return new Response(
        JSON.stringify({ error: { code: 'RATE_LIMIT_EXCEEDED', message: 'Slow down', details: { retryAfterSeconds: 1 }, requestId: 'r-1' } }),
        { status: 429, headers: { 'Retry-After': '1' } },
      );
    }
    if (execCalls <= 13) {
      current = { ...draft, status: 'Negotiating', lastEventCursor: 2 };
      return response({ status: 'Negotiating', workRemaining: true });
    }
    current = terminal;
    return response({ status: 'PendingApproval', workRemaining: false });
  });

  const { unmount } = render(<WorkspacePage id={draft.id} token="buyer-test" onToken={vi.fn()} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Start negotiation' }));
  expect(await screen.findByText(/quota pause|Waiting 1s/i)).toBeInTheDocument();
  const paused = await screen.findByText(/12-step continuation limit/i, {}, { timeout: 10_000 });
  expect(paused).toBeInTheDocument();
  expect(execCalls).toBe(13); // 1 throttled retry + 12 bounded slices

  const resume = await screen.findByRole('button', { name: 'Continue negotiation' });
  expect(resume).toBeEnabled();
  fireEvent.click(resume);
  expect(await screen.findByRole('button', { name: 'Open comparison handoff' }, { timeout: 4_000 })).toBeEnabled();
  expect(execCalls).toBe(14);
  unmount();
  live.close();
}, 15_000);

it('stops at a recoverable pause when claim retry budget is exhausted', async () => {
  const live = channel();
  let execCalls = 0;
  let current: unknown = draft;
  vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
    if (input instanceof Request) return live.response;
    if (!String(input).endsWith('/execute')) return response(current);
    execCalls += 1;
    current = { ...draft, status: 'Negotiating', lastEventCursor: 2 };
    return new Response(
      JSON.stringify({ error: { code: 'IN_FLIGHT', message: 'Claim held', details: { retryAfterSeconds: 0.25 }, requestId: 'r-claim' } }),
      { status: 409 },
    );
  });

  const { unmount } = render(<WorkspacePage id={draft.id} token="buyer-test" onToken={vi.fn()} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Start negotiation' }));
  expect(await screen.findByText(/bounded retry budget/i, {}, { timeout: 8_000 })).toBeInTheDocument();
  expect(execCalls).toBe(9); // 1 initial attempt + 8 bounded claim retries
  expect(await screen.findByRole('button', { name: 'Continue negotiation' })).toBeEnabled();
  unmount();
  live.close();
}, 15_000);

it('cancels an active Draft RFQ with version and Idempotency-Key and updates status to Cancelled', async () => {
  const live = channel();
  let current: unknown = draft;
  let cancelHeaders: Headers | undefined;
  let cancelBody: unknown;
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    if (input instanceof Request) return live.response;
    if (String(input).endsWith('/cancel')) {
      cancelHeaders = new Headers(init?.headers);
      cancelBody = JSON.parse(String(init?.body ?? '{}'));
      current = { ...draft, status: 'Cancelled', version: draft.version + 1 };
      return response(current);
    }
    return response(current);
  });

  const { unmount } = render(<WorkspacePage id={draft.id} token="buyer-test" onToken={vi.fn()} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Cancel negotiation' }));
  expect(await screen.findByRole('button', { name: 'View saved outcome' })).toBeEnabled();
  expect(cancelHeaders?.get('Idempotency-Key')).toBeTruthy();
  expect(cancelBody).toEqual({ expectedVersion: draft.version });
  unmount();
  live.close();
});

it('replays the same cancellation after the first response and refresh are lost', async () => {
  const live = channel();
  const requests: { key: string | null; body: string }[] = [];
  const cancelled = { ...draft, status: 'Cancelled', version: draft.version + 1 };
  let committed = false;
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    if (input instanceof Request) return live.response;
    if (String(input).endsWith('/cancel')) {
      requests.push({ key: new Headers(init?.headers).get('Idempotency-Key'), body: String(init?.body) });
      if (!committed) {
        committed = true;
        throw new TypeError('Response lost after commit');
      }
      return response(cancelled);
    }
    if (committed) throw new TypeError('Refresh unavailable');
    return response(draft);
  });

  const { unmount } = render(<WorkspacePage id={draft.id} token="buyer-test" onToken={vi.fn()} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Cancel negotiation' }));
  expect(await screen.findByText(/Cancellation result is uncertain/)).toBeVisible();
  await waitFor(() => expect(screen.getByRole('button', { name: 'Cancel negotiation' })).toBeEnabled());
  fireEvent.click(screen.getByRole('button', { name: 'Cancel negotiation' }));
  expect(await screen.findByRole('button', { name: 'View saved outcome' })).toBeEnabled();
  expect(requests).toHaveLength(2);
  expect(requests[0]!.key).toBeTruthy();
  expect(requests[1]).toEqual(requests[0]);
  expect(JSON.parse(requests[1]!.body)).toEqual({ expectedVersion: draft.version });
  unmount();
  live.close();
});
