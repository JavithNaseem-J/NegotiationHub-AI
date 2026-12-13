import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { App } from '../App';
import { AppShell } from '../components/AppShell';
import { WorkspacePage } from '../pages/WorkspacePage';

const demos = [{ key: 'ergonomic-chairs', title: '200 Ergonomic Mesh Office Chairs', itemName: 'Ergonomic Mesh Office Chairs', quantity: 200, targetUnitPrice: 160, maxUnitPrice: 180, maxDeliveryDays: 14, preferredPaymentTerm: 'NET_30', allowedPaymentTerms: ['NET_60', 'NET_30', 'NET_15'], defaultPreset: 'BALANCED', vendors: [{ vendorKey: 'alpha_supply', vendorName: 'Alpha Office Supply', style: 'Flexible trader', openingUnitPrice: 184, typicalDeliveryDays: 9, preferredPaymentTerms: 'NET_30' }] }];
const snapshot = { inferenceMode: 'mock', id: 'saved-1', status: 'Draft', itemName: 'Ergonomic Mesh Office Chairs', quantity: 200, targetUnitPrice: 160, maxUnitPrice: 180, maxDeliveryDays: 14, scoringPreset: 'BALANCED', threads: [{ id: 'thread-1', vendorName: 'Alpha Office Supply', mode: 'AI', status: 'Active' }] };

afterEach(() => { vi.restoreAllMocks(); window.history.replaceState(null, '', '/'); localStorage.clear(); });

describe('F1 launch and workspace', () => {
  it.each([
    ['mock', 'Mock negotiation'],
    ['cerebras', 'Live AI'],
    ['mixed', 'Mixed inference'],
    [null, 'Inference mode unknown'],
  ])('labels a reopened RFQ from its recorded mode %s', async (inferenceMode, expected) => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(Response.json({ ...snapshot, inferenceMode }));
    render(<WorkspacePage id="saved-1" token="buy_saved" onToken={vi.fn()} />);
    expect(await screen.findByText(new RegExp(String(expected)))).toBeInTheDocument();
  });

  it('displays Draft health mode and token usage totals when provided', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      Response.json({
        ...snapshot,
        inferenceMode: 'cerebras',
        tokenUsage: { promptTokens: 900, completionTokens: 520, totalTokens: 1420 },
      }),
    );
    render(<WorkspacePage id="saved-1" token="buy_saved" healthMode="cerebras" onToken={vi.fn()} />);
    expect(await screen.findByText(/Live AI · Simulated suppliers · 1,420 tokens/)).toBeInTheDocument();
  });

  it('reports denied ownership and permits a different credential', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({ error: { code: 'INVALID_BUYER_CAPABILITY', message: 'Invalid owner', details: null, requestId: 'req' } }), { status: 403 }));
    const onToken = vi.fn();
    render(<WorkspacePage id="saved-1" token="buy_invalid" onToken={onToken} />);
    expect(await screen.findByRole('alert')).toHaveTextContent(/credential does not own/i);
    await userEvent.click(screen.getByRole('button', { name: /Enter another credential/i }));
    expect(onToken).toHaveBeenCalledWith(null);
  });
  it('confirms before discarding a dirty request or in-memory credential', async () => {
    const onNew = vi.fn();
    render(<AppShell active="launch" hasRfq={false} warnOnNew onNew={onNew}><h1>Editing</h1></AppShell>);
    await userEvent.click(screen.getByRole('button', { name: 'Start RFQ' }));
    expect(screen.getByRole('dialog')).toHaveTextContent(/Unsent changes/i);
    expect(onNew).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole('button', { name: /Keep editing/i }));
    expect(onNew).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole('button', { name: 'Start RFQ' }));
    await userEvent.click(screen.getByRole('button', { name: /Leave request/i }));
    expect(onNew).toHaveBeenCalledTimes(1);
  });
  it('renders usable scenarios before the optional health check finishes', async () => {
    let resolveHealth!: (response: Response) => void;
    const slowHealth = new Promise<Response>(resolve => { resolveHealth = resolve; });
    vi.spyOn(globalThis, 'fetch').mockImplementation(async input => String(input).endsWith('/health')
      ? slowHealth : new Response(JSON.stringify(demos)));

    render(<App />);

    expect(await screen.findByRole('button', { name: /200 Ergonomic Mesh Office Chairs/ })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Save demo draft' })).toBeEnabled();
    expect(screen.queryByText('New request')).not.toBeInTheDocument();
    resolveHealth(new Response(JSON.stringify({ status: 'ok', database: 'ok', llmMode: 'cerebras', version: '0.1.0' })));
    expect(await screen.findByText('Live model · Simulated suppliers')).toBeInTheDocument();
  });

  it('switches directly between light and dark and saves the chosen theme', async () => {
    const user = userEvent.setup();
    localStorage.setItem('negotiationhub:theme', 'system');
    render(<AppShell active="launch" hasRfq={false} warnOnNew={false} onNew={vi.fn()}><h1>Launch RFQ</h1></AppShell>);
    for (const [before, after] of [['dark', 'light'], ['light', 'dark']]) {
      await user.click(screen.getByRole('button', { name: `Theme: ${before}. Switch to ${after}.` }));
      expect(localStorage.getItem('negotiationhub:theme')).toBe(after);
      expect(document.documentElement.dataset.theme).toBe(after);
    }
    expect(screen.getByRole('button', { name: /Theme: dark/i })).toHaveFocus();
  });
  it('launches one public demo and hydrates the saved RFQ using its owner bearer', async () => {
    const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith('/health')) return new Response(JSON.stringify({ status: 'ok', database: 'ok', llmMode: 'mock', version: '0.1.0' }));
      if (url.endsWith('/demos')) return new Response(JSON.stringify(demos));
      if (url.endsWith('/rfqs/demo')) return new Response(JSON.stringify({ id: 'saved-1', status: 'Draft', itemName: snapshot.itemName, maxUnitPrice: 180, parentRfqId: null, liveSeatThreadId: null, liveSeatInviteVersion: null }), { status: 201 });
      if (url.endsWith('/rfqs/saved-1') && init?.headers) return new Response(JSON.stringify(snapshot));
      return new Response('{}', { status: 404 });
    });
    render(<App />);
    expect(screen.getByRole('heading', { name: 'Launch RFQ' })).toBeInTheDocument();
    expect(screen.getByText(/NegotiationHub/)).toBeInTheDocument();
    expect(await screen.findByText('200 Ergonomic Mesh Office Chairs')).toBeInTheDocument();
    expect(screen.getByText('Simulated suppliers')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Save demo draft' }));
    expect(await screen.findByRole('heading', { name: 'Alpha Office Supply' })).toBeInTheDocument();
    expect(screen.getByText('Mock negotiation · Simulated suppliers')).toBeInTheDocument();
    expect(screen.getByRole('article', { name: 'Alpha Office Supply' })).toContainElement(
      screen.getByRole('heading', { name: 'Alpha Office Supply' }),
    );
    expect(screen.getByRole('option', { name: 'Alpha Office Supply' })).toBeInTheDocument();
    expect(window.location.search).toBe('?rfq=saved-1');
    const launchCall = fetcher.mock.calls.find(([url]) => String(url).endsWith('/rfqs/demo'));
    const hydrationCall = fetcher.mock.calls.find(([url]) => String(url).endsWith('/rfqs/saved-1'));
    expect(launchCall?.[1]?.headers).toMatchObject({ 'Idempotency-Key': expect.any(String), Authorization: expect.stringMatching(/^Bearer buy_/) });
    expect(hydrationCall?.[1]?.headers).toMatchObject({ Authorization: (launchCall?.[1]?.headers as Record<string, string>).Authorization });
    expect(fetcher.mock.calls.some(([url]) => String(url).includes('/execute'))).toBe(false);
    const writeText = vi.fn().mockResolvedValue(undefined);
    const originalClipboard = Object.getOwnPropertyDescriptor(navigator, 'clipboard');
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
    try {
      const credentialCard = screen.getByRole('heading', { name: /Keep your buyer credential/i }).closest('section')!;
      fireEvent.click(within(credentialCard).getByText(/Keep your buyer credential/i));
      fireEvent.click(within(credentialCard).getByRole('button', { name: 'Copy credential' }));
      expect(await within(credentialCard).findByRole('status')).toHaveTextContent('Copied to clipboard.');
      expect(writeText).toHaveBeenCalledWith((launchCall?.[1]?.headers as Record<string, string>).Authorization?.replace('Bearer ', ''));
      Object.defineProperty(navigator, 'clipboard', { configurable: true, value: undefined });
      fireEvent.click(within(credentialCard).getByRole('button', { name: 'Copy credential' }));
      expect(within(credentialCard).getByRole('status')).toHaveTextContent('Clipboard unavailable.');
    } finally {
      if (originalClipboard) Object.defineProperty(navigator, 'clipboard', originalClipboard);
      else Reflect.deleteProperty(navigator, 'clipboard');
    }
    act(() => { window.history.replaceState(null, '', '/'); window.dispatchEvent(new PopStateEvent('popstate')); });
    expect(await screen.findByRole('heading', { name: 'Launch RFQ' })).toBeInTheDocument();
    act(() => { window.history.replaceState(null, '', '/?rfq=saved-1'); window.dispatchEvent(new PopStateEvent('popstate')); });
    expect(await screen.findByRole('heading', { name: /Keep your buyer credential/i })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: /Enter your buyer credential/i })).not.toBeInTheDocument();
  });

  it('requires manual owner credential after refresh and makes no private request without it', async () => {
    window.history.replaceState(null, '', '/?rfq=saved-1&token=legacy#token=legacy');
    const fetcher = vi.spyOn(globalThis, 'fetch');
    render(<App />);
    expect(screen.getByRole('heading', { name: /Enter your buyer credential/i })).toBeInTheDocument();
    expect(fetcher).not.toHaveBeenCalled();
    expect(window.location.hash).toBe('');
    expect(window.location.search).toBe('?rfq=saved-1');
    expect(window.sessionStorage.length).toBe(0);
    await userEvent.click(screen.getByRole('button', { name: /New RFQ/i }));
    expect(await screen.findByRole('heading', { name: 'Launch RFQ' })).toBeInTheDocument();
    expect(window.location.search).toBe('');
  });
});
