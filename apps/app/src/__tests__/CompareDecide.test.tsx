import { afterEach, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { App } from '../App';
import { newBuyerToken } from '../api/client';
import fixtures from '../../../../docs/design/fixtures/core-api-v1.json';

const base = fixtures.buyerSnapshot;
const ranked = fixtures.comparisonExamples.rankedOffer;
const alternative = { ...ranked, rank: 2, threadId: base.threads[0]!.id,
  vendorName: 'Second Supply', comparison: fixtures.comparisonExamples.missingRoundOne };
const ready = { ...base, status: 'PendingApproval', version: 3, weightPrice: 100, weightDelivery: 0, weightPayment: 0,
  rankedOffers: [ranked, alternative] };
const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status });

afterEach(() => {
  vi.restoreAllMocks();
  window.history.replaceState(null, '', '/');
});

async function open() {
  window.history.replaceState(null, '', `/?rfq=${base.id}&view=compare`);
  render(<App />);
  fireEvent.change(screen.getByLabelText('Buyer credential'), { target: { value: newBuyerToken() } });
  fireEvent.click(screen.getByRole('button', { name: 'Open RFQ' }));
  await screen.findByRole('heading', { name: 'Compare & Decide' });
}

it('puts the recommendation and buyer actions before the comparison, with evidence available on demand', async () => {
  vi.spyOn(globalThis, 'fetch').mockImplementation(async () => json(ready));
  await open();

  const approve = screen.getByRole('button', { name: 'Approve' });
  const table = screen.getByRole('table', { name: 'Eligible supplier offers' });
  expect(approve.compareDocumentPosition(table) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

  const decision = screen.getByRole('region', { name: 'Buyer decision' });
  expect(decision).toContainElement(approve);
  expect(within(decision).getByRole('heading', { name: ranked.vendorName })).toBeVisible();
  expect(within(decision).getByRole('option', { name: ranked.vendorName })).toBeInTheDocument();
  expect(within(decision).queryByText(/\(recommended\)/i)).toBeNull();
  expect(within(decision).getByText(/rank 1/i)).toBeVisible();
  expect(within(decision).getByRole('button', { name: 'Reject' })).toBeVisible();

  const evidence = screen.getByText('Scoring and offer evidence').closest('details')!;
  expect(evidence).not.toHaveAttribute('open');
  expect(within(evidence).getByText('Delivery weight 0%')).toBeInTheDocument();
  expect(within(evidence).getByText(/Supply Co · Round 1 evidence/)).toBeInTheDocument();
});

it('renders a backend score tie, zero weights, and recorded Round 1 metrics', async () => {
  vi.spyOn(globalThis, 'fetch').mockImplementation(async () => json(ready));
  await open();
  const table = await screen.findByRole('table', { name: 'Eligible supplier offers' });
  const rows = within(table).getAllByRole('row');
  expect(rows[1]).toHaveTextContent('Supply Co');
  expect(rows[2]).toHaveTextContent('Second Supply');
  expect(within(table).getAllByText('59.5')).toHaveLength(2);
  expect(await screen.findByText('Delivery weight 0%')).toBeInTheDocument();
  expect(screen.getByText('Payment weight 0%')).toBeInTheDocument();
  expect(screen.getByText('$25.00 per unit')).toBeInTheDocument();
  expect(screen.getByText('+52.5 points')).toBeInTheDocument();
  expect(screen.getAllByText('Unavailable').length).toBeGreaterThan(0);
});

it('requires confirmation and renders a receipt only from a successful decision response', async () => {
  const print = vi.spyOn(window, 'print').mockImplementation(() => undefined);
  const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
    if (String(input).endsWith('/decision')) return json({ ...ready, status: 'Approved', version: 4,
      lastEventCursor: 2, finalizedAt: base.updatedAt, winningThreadId: ranked.threadId, decisionReason: 'Good fit' });
    return json(ready);
  });
  await open();
  expect(screen.queryByRole('button', { name: 'Export PDF' })).toBeNull();
  fireEvent.click(await screen.findByRole('button', { name: 'Approve' }));
  const dialog = await screen.findByRole('dialog');
  expect(fetcher.mock.calls.some(([input]) => String(input).endsWith('/decision'))).toBe(false);
  fireEvent.change(within(dialog).getByLabelText('Decision reason (optional)'), { target: { value: 'Good fit' } });
  fireEvent.click(within(dialog).getByRole('button', { name: 'Confirm approval' }));
  expect(await screen.findByRole('heading', { name: 'Decision receipt' })).toBeInTheDocument();
  expect(screen.getByText('Good fit')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Export PDF' }));
  expect(print).toHaveBeenCalledOnce();
  const call = fetcher.mock.calls.find(([input]) => String(input).endsWith('/decision'))!;
  expect(JSON.parse(String(call[1]?.body))).toEqual({ decision: 'APPROVE_RECOMMENDED', expectedVersion: 3, reason: 'Good fit' });
});

it('approves the chosen eligible alternative, blocks repeat submission and retries the same body and key', async () => {
  let finish!: () => void;
  const first = new Promise<void>(resolve => { finish = resolve; });
  let decisionCalls = 0;
  const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
    if (!String(input).endsWith('/decision')) return json(ready);
    if (++decisionCalls === 1) {
      await first;
      throw new TypeError('Response lost');
    }
    return json({ ...ready, status: 'Approved', version: 4, lastEventCursor: 2, winningThreadId: alternative.threadId });
  });
  await open();
  const approve = await screen.findByRole('button', { name: 'Approve' });
  const supplier = screen.getByLabelText('Supplier to approve');
  expect(supplier).toHaveValue(ranked.threadId);
  fireEvent.change(supplier, { target: { value: alternative.threadId } });
  const switchButton = screen.getByRole('button', { name: 'Approve' });
  expect(switchButton).toBe(approve);
  expect(screen.queryByRole('button', { name: 'Approve recommended' })).toBeNull();
  fireEvent.click(approve);
  const dialog = within(await screen.findByRole('dialog'));
  expect(dialog.getByText(alternative.vendorName)).toBeVisible();
  const confirm = dialog.getByRole('button', { name: 'Confirm approval' });
  for (let click = 0; click < 2; click++) fireEvent.click(confirm);
  expect(switchButton).toBeDisabled();
  expect(decisionCalls).toBe(1);
  expect(screen.queryByRole('heading', { name: 'Decision receipt' })).toBeNull();
  finish();
  fireEvent.click(await screen.findByRole('button', { name: 'Retry same request' }));
  const receipt = (await screen.findByRole('heading', { name: 'Decision receipt' })).closest('section')!;
  expect(within(receipt).getByText('Second Supply')).toBeInTheDocument();
  const [, options1] = fetcher.mock.calls.find(([input]) => String(input).endsWith('/decision'))!;
  const [, options2] = fetcher.mock.calls.filter(([input]) => String(input).endsWith('/decision'))[1]!;
  expect(options2?.headers).toEqual(options1?.headers);
  expect(options2?.body).toBe(options1?.body);
  expect(JSON.parse(String(options1?.body))).toMatchObject({ decision: 'SWITCH_AND_APPROVE', selectedThreadId: alternative.threadId });
});

it('refreshes a stale version, requires a new confirmation, and keeps a saved rejection read-only', async () => {
  let version = 3;
  const payloads: { expectedVersion: number; decision: string; reason: string }[] = [];
  const keys: string[] = [];
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, options) => {
    if (!String(input).endsWith('/decision')) return json({ ...ready, version });
    payloads.push(JSON.parse(String(options?.body)));
    keys.push(new Headers(options?.headers).get('Idempotency-Key') ?? '');
    if (version++ === 3) return json(fixtures.decisionExamples.staleVersion, 409);
    return json({ ...ready, status: 'Rejected', version, lastEventCursor: 2, decisionReason: 'Budget review', winningThreadId: null });
  });
  await open();
  fireEvent.click(await screen.findByRole('button', { name: 'Reject' }));
  fireEvent.change(screen.getByLabelText('Decision reason (optional)'), { target: { value: 'Budget review' } });
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Confirm rejection' }));
  expect(await screen.findByText(/saved RFQ changed/i)).toBeInTheDocument();
  expect(payloads).toHaveLength(1);
  fireEvent.click(screen.getByRole('button', { name: 'Reject' }));
  expect(screen.getByLabelText('Decision reason (optional)')).toHaveValue('Budget review');
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Confirm rejection' }));
  expect(await screen.findByText('No supplier selected')).toBeInTheDocument();
  expect(payloads.map(payload => payload.expectedVersion)).toEqual([3, 4]);
  expect(payloads[1]).toEqual({ decision: 'REJECT_ALL', expectedVersion: 4, reason: 'Budget review' });
  expect(keys[1]).not.toBe(keys[0]);
  expect(screen.queryByRole('button', { name: 'Reject' })).toBeNull();
  expect(screen.queryByRole('button', { name: 'Review linked attempt' })).toBeNull();
});

it('reconciles an immutable response to a competing persisted decision', async () => {
  let finalized = false;
  vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
    if (String(input).endsWith('/decision')) {
      finalized = true;
      return json({ error: { code: 'RFQ_IMMUTABLE', message: 'Finalized' } }, 409);
    }
    return json(finalized ? { ...ready, status: 'Approved', version: 4, lastEventCursor: 2, winningThreadId: alternative.threadId } : ready);
  });
  await open();
  fireEvent.click(await screen.findByRole('button', { name: 'Reject' }));
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Confirm rejection' }));
  const receipt = (await screen.findByRole('heading', { name: 'Decision receipt' })).closest('section')!;
  expect(within(receipt).getByText('Second Supply')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Reject' })).toBeNull();
});

it('uses backend rejected order, persists revised limits, and keeps a linked child under the same owner', async () => {
  const closest = fixtures.comparisonExamples.closestRejectedOffer;
  const parent = { ...base, status: 'NoDeal', scoringPreset: 'CUSTOM', weightPrice: 65, weightDelivery: 0, weightPayment: 35,
    closestRejectedOffers: [closest, { ...closest, vendorName: 'Farther Supply', roundId: 'second' }] };
  const child = { ...base, id: 'new-attempt', parentRfqId: base.id, scoringPreset: 'CUSTOM', weightPrice: 65, weightDelivery: 0, weightPayment: 35 };
  const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
    if (input instanceof Request) return new Response('', { headers: { 'Content-Type': 'text/event-stream' } });
    if (String(input).endsWith('/rerun')) return json(child, 201);
    if (String(input).endsWith('/new-attempt')) return json(child);
    return json(parent);
  });
  window.history.replaceState(null, '', `/?rfq=${base.id}&view=compare`);
  render(<App />);
  const token = newBuyerToken();
  fireEvent.change(screen.getByLabelText('Buyer credential'), { target: { value: token } });
  fireEvent.click(screen.getByRole('button', { name: 'Open RFQ' }));
  const list = (await screen.findByRole('heading', { name: 'Closest rejected offers' })).nextElementSibling as HTMLOListElement;
  expect(list.firstElementChild).toHaveTextContent(closest.vendorName);
  expect(list.lastElementChild).toHaveTextContent('Farther Supply');
  expect(within(list).getAllByText('DISALLOWED_PAYMENT_TERMS')).toHaveLength(2);
  expect(screen.queryByRole('table', { name: 'Eligible supplier offers' })).toBeNull();
  expect(screen.getByLabelText('Delivery %')).toHaveValue(0);
  fireEvent.change(screen.getByLabelText('Maximum unit price'), { target: { value: '185' } });
  fireEvent.click(screen.getByRole('button', { name: 'Review linked attempt' }));
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Create linked attempt' }));
  const parentButton = await screen.findByRole('button', { name: 'View parent RFQ' });
  expect(window.location.search).toBe('?rfq=new-attempt');
  const rerun = fetcher.mock.calls.find(([request]) => String(request).endsWith('/rerun'))!;
  expect(JSON.parse(String(rerun[1]?.body))).toEqual({ maxUnitPrice: 185 });
  expect(new Headers(rerun[1]?.headers).get('Authorization')).toBe(`Bearer ${token}`);
  fireEvent.click(parentButton);
  expect(await screen.findByRole('heading', { name: 'No eligible deal' })).toBeInTheDocument();
  await waitFor(() => expect(window.location.search).toBe(`?rfq=${base.id}&view=compare`));
});

it('keeps an unauthorized comparison private and offers credential re-entry', async () => {
  vi.spyOn(globalThis, 'fetch').mockImplementation(async () => json({}, 403));
  window.history.replaceState(null, '', `/?rfq=${base.id}&view=compare`);
  render(<App />);
  fireEvent.change(screen.getByLabelText('Buyer credential'), { target: { value: newBuyerToken() } });
  fireEvent.click(screen.getByRole('button', { name: 'Open RFQ' }));
  expect(await screen.findByRole('alert')).toHaveTextContent(/Access expired/);
  expect(screen.queryByRole('table')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Enter another credential' }));
  expect(screen.getByLabelText('Buyer credential')).toBeInTheDocument();
});

it('recovers Failed with explicitly edited custom weights and safely retries an uncertain rerun', async () => {
  const child = { ...base, id: 'retry-child', parentRfqId: base.id };
  let attempts = 0;
  const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
    if (input instanceof Request) return new Response('', { headers: { 'Content-Type': 'text/event-stream' } });
    if (String(input).endsWith('/rerun')) {
      if (++attempts === 1) return json({ error: { code: 'IN_FLIGHT', message: 'Try the same request' } }, 409);
      return json(child, 201);
    }
    if (String(input).endsWith('/retry-child')) return json(child);
    return json({ ...base, status: 'Failed' });
  });
  window.history.replaceState(null, '', `/?rfq=${base.id}&view=compare`);
  render(<App />);
  fireEvent.change(screen.getByLabelText('Buyer credential'), { target: { value: newBuyerToken() } });
  fireEvent.click(screen.getByRole('button', { name: 'Open RFQ' }));
  expect(await screen.findByRole('heading', { name: 'Negotiation failed' })).toBeInTheDocument();
  expect(screen.queryByRole('heading', { name: 'Closest rejected offers' })).toBeNull();
  fireEvent.change(screen.getByLabelText('Scoring preset'), { target: { value: 'CUSTOM' } });
  fireEvent.change(screen.getByLabelText('Delivery %'), { target: { value: '0' } });
  const button = screen.getByRole('button', { name: 'Review linked attempt' });
  fireEvent.click(button);
  expect(screen.getByRole('alert')).toHaveTextContent('Custom weights must total 100%.');
  expect(attempts).toBe(0);
  fireEvent.change(screen.getByLabelText('Price %'), { target: { value: '80' } });
  fireEvent.click(button);
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Create linked attempt' }));
  fireEvent.click(await screen.findByRole('button', { name: 'Retry same request' }));
  expect(await screen.findByRole('button', { name: 'View parent RFQ' })).toBeInTheDocument();
  const reruns = fetcher.mock.calls.filter(([input]) => String(input).endsWith('/rerun'));
  expect(reruns).toHaveLength(2);
  expect(reruns[1]?.[1]?.body).toBe(reruns[0]?.[1]?.body);
  expect(reruns[1]?.[1]?.headers).toEqual(reruns[0]?.[1]?.headers);
  expect(JSON.parse(String(reruns[0]?.[1]?.body))).toEqual({
    scoringPreset: 'CUSTOM', customWeights: { price: 80, delivery: 0, payment: 20 },
  });
});
