import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ApiClientError, type ApiClient } from '../api/client';
import type { DemoScenario, LaunchReceipt } from '../api/types';
import { LaunchRfqPage } from '../pages/LaunchRfqPage';

const demos: DemoScenario[] = [{ key: 'ergonomic-chairs', title: '200 Ergonomic Mesh Office Chairs', itemName: 'Ergonomic Mesh Office Chairs', quantity: 200, targetUnitPrice: 160, maxUnitPrice: 180, maxDeliveryDays: 14, preferredPaymentTerm: 'NET_30', allowedPaymentTerms: ['NET_60', 'NET_30', 'NET_15'], defaultPreset: 'BALANCED', vendors: [{ vendorKey: 'alpha_supply', vendorName: 'Alpha Office Supply', style: 'Flexible trader', openingUnitPrice: 184, typicalDeliveryDays: 9, preferredPaymentTerms: 'NET_30' }, { vendorKey: 'swift_seating', vendorName: 'Swift Seating Co.', style: 'Fast delivery', openingUnitPrice: 179, typicalDeliveryDays: 5, preferredPaymentTerms: 'NET_15' }] }];
const receipt: LaunchReceipt = { id: 'saved', status: 'Draft', itemName: demos[0]!.itemName, maxUnitPrice: 180, parentRfqId: null, liveSeatThreadId: null, liveSeatInviteVersion: null };

function mockApi() {
  const catalog = vi.fn().mockResolvedValue(demos);
  const launch = vi.fn().mockResolvedValue(receipt);
  return { api: { demos: catalog, launch } as unknown as ApiClient, catalog, launch };
}
afterEach(() => vi.restoreAllMocks());

describe('Launch RFQ F1', () => {
  it('offers a draft save beside the selected scenario and saves that scenario', async () => {
    const { api, catalog, launch } = mockApi();
    catalog.mockResolvedValue([...demos, { ...demos[0]!, key: 'shipping-cartons', title: '5,000 Shipping Cartons', itemName: 'Shipping Cartons' }]);
    render(<LaunchRfqPage api={api} onRfqLaunched={vi.fn()} />);

    await userEvent.click(await screen.findByRole('button', { name: /5,000 Shipping Cartons/ }));
    const selected = screen.getByRole('region', { name: 'Shipping Cartons' });
    const save = within(selected).getByRole('button', { name: 'Save demo draft' });
    expect(save).toHaveAccessibleDescription(/then start negotiation/);
    expect(screen.getByRole('button', { name: /5,000 Shipping Cartons/ })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('button', { name: /200 Ergonomic Mesh Office Chairs/ })).toHaveAttribute('aria-pressed', 'false');
    expect(launch).not.toHaveBeenCalled();

    await userEvent.click(save);
    await waitFor(() => expect(launch).toHaveBeenCalledTimes(1));
    expect(JSON.parse(launch.mock.calls[0]![0].body)).toEqual({ scenarioKey: 'shipping-cartons', includeLiveHuman: false });
  });

  it('shows actual catalog details and saves the selected scenario with the optional live seat', async () => {
    const { api, launch } = mockApi(); const onLaunched = vi.fn();
    render(<LaunchRfqPage api={api} onRfqLaunched={onLaunched} />);
    await userEvent.click(await screen.findByText('Review terms and suppliers'));
    await screen.findByRole('heading', { name: 'Selected supplier lineup' });
    expect(screen.getByText('Simulated suppliers')).toBeInTheDocument();
    expect(screen.getByText('Alpha Office Supply')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('checkbox', { name: /Include a live human vendor seat/i }));
    await userEvent.click(screen.getByRole('button', { name: 'Save demo draft' }));
    await waitFor(() => expect(launch).toHaveBeenCalledTimes(1));
    expect(JSON.parse(launch.mock.calls[0]![0].body)).toEqual({ scenarioKey: 'ergonomic-chairs', includeLiveHuman: true });
    expect(onLaunched).toHaveBeenCalledWith(receipt, expect.stringMatching(/^buy_/));
  });

  it('reports cold start and retries catalog loading', async () => {
    const { api, catalog } = mockApi(); catalog.mockRejectedValueOnce(new Error('offline'));
    render(<LaunchRfqPage api={api} onRfqLaunched={vi.fn()} />);
    expect(screen.getByRole('status')).toHaveTextContent(/Connecting to the procurement service/);
    expect(await screen.findByRole('alert')).toHaveTextContent(/waking up/i);
    expect(catalog).toHaveBeenCalledTimes(1);
    await userEvent.click(screen.getByRole('button', { name: /Retry connection/i }));
    await userEvent.click(await screen.findByText('Review terms and suppliers'));
    expect(await screen.findByText('Alpha Office Supply')).toBeInTheDocument();
    expect(catalog).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('saves a custom RFQ when the demo catalog fails', async () => {
    const { api, catalog, launch } = mockApi();
    catalog.mockRejectedValueOnce(new Error('catalog unavailable'));
    render(<LaunchRfqPage api={api} onRfqLaunched={vi.fn()} />);
    await screen.findByRole('alert');
    await userEvent.click(screen.getByRole('button', { name: 'Custom RFQ' }));
    expect(screen.queryByText(/service may be waking up/i)).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Item name'), { target: { value: 'Warehouse shelving' } });
    fireEvent.change(screen.getByLabelText('Target unit price ($)'), { target: { value: '100' } });
    fireEvent.change(screen.getByLabelText('Maximum unit price ($)'), { target: { value: '120' } });
    fireEvent.change(screen.getByLabelText('Supplier 1'), { target: { value: 'Iron Works' } });
    fireEvent.change(screen.getByLabelText('Supplier 2'), { target: { value: 'Steel Supply' } });
    await userEvent.click(screen.getByRole('button', { name: 'Save custom draft' }));
    await waitFor(() => expect(launch).toHaveBeenCalledTimes(1));
    expect(launch.mock.calls[0]![0].path).toBe('/rfqs');
    expect(JSON.parse(launch.mock.calls[0]![0].body)).toMatchObject({ itemName: 'Warehouse shelving' });
  });

  it('preserves a custom draft entered while the catalog is still loading', async () => {
    const { api, catalog } = mockApi();
    let resolveCatalog!: (value: DemoScenario[]) => void;
    catalog.mockImplementationOnce(() => new Promise<DemoScenario[]>(resolve => { resolveCatalog = resolve; }));
    render(<LaunchRfqPage api={api} onRfqLaunched={vi.fn()} />);
    await userEvent.click(screen.getByRole('button', { name: 'Custom RFQ' }));
    fireEvent.change(screen.getByLabelText('Quantity'), { target: { value: '42' } });
    await act(async () => resolveCatalog(demos));
    expect(screen.getByLabelText('Quantity')).toHaveValue(42);
    expect(screen.getByLabelText('Item name')).toHaveValue('');
  });

  it('validates price bounds and custom weights before sending a request', async () => {
    const { api, launch } = mockApi();
    render(<LaunchRfqPage api={api} onRfqLaunched={vi.fn()} />);
    await userEvent.click(await screen.findByRole('button', { name: /Custom RFQ/i }));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Maximum unit price ($)'), { target: { value: '100' } });
    await userEvent.click(screen.getByRole('radio', { name: /Custom split/i }));
    fireEvent.change(screen.getByLabelText('Delivery weight (%)'), { target: { value: '10' } });
    expect(screen.queryByText(/Weights must sum to 100%/i)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Save custom draft' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/highlighted fields/i);
    expect(screen.getByText(/Weights must sum to 100%/i)).toBeInTheDocument();
    expect(screen.getByText(/Maximum unit price must be at least/i)).toBeInTheDocument();
    expect(launch).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText('Delivery weight (%)'), { target: { value: '30' } });
    await userEvent.click(screen.getByRole('button', { name: 'Save custom draft' }));
    expect(launch).not.toHaveBeenCalled();
  });

  it('links payment and scoring errors to their controls until corrected', async () => {
    const { api, launch } = mockApi();
    render(<LaunchRfqPage api={api} onRfqLaunched={vi.fn()} />);
    await userEvent.click(await screen.findByRole('button', { name: /Custom RFQ/i }));
    const paymentGroup = screen.getByRole('group', { name: 'Allowed payment terms' });
    const preferred = screen.getByLabelText('Preferred payment term');
    for (const term of within(paymentGroup).getAllByRole('checkbox')) {
      if ((term as HTMLInputElement).checked) await userEvent.click(term);
    }
    await userEvent.selectOptions(preferred, 'UPFRONT');
    await userEvent.click(screen.getByRole('radio', { name: /Custom split/i }));
    const weights = ['Price', 'Delivery', 'Payment'].map(name => screen.getByLabelText(`${name} weight (%)`));
    fireEvent.change(weights[0]!, { target: { value: '51' } });
    const supplier = screen.getByLabelText('Supplier 2') as HTMLInputElement;
    const supplierName = supplier.value;
    await userEvent.clear(supplier);
    await userEvent.click(screen.getByRole('button', { name: 'Save custom draft' }));

    expect(paymentGroup).toHaveAttribute('aria-invalid', 'true');
    expect(paymentGroup).toHaveAccessibleDescription('Select at least one payment term.');
    expect(preferred).toBeInvalid();
    expect(preferred).toHaveAccessibleDescription('Preferred term must also be allowed.');
    for (const weight of weights) {
      expect(weight).toBeInvalid();
      expect(weight).toHaveAccessibleDescription(/Weights must sum to 100%/);
    }
    expect(screen.getByRole('alert')).toHaveTextContent(/Allowed payment terms.*Preferred payment term.*Custom scoring weights/i);
    const summary = within(screen.getByRole('alert'));
    await userEvent.click(summary.getByRole('link', { name: 'Allowed payment terms' }));
    expect(within(paymentGroup).getByRole('checkbox', { name: 'Net 60' })).toHaveFocus();
    await userEvent.click(summary.getByRole('link', { name: 'Preferred payment term' }));
    expect(preferred).toHaveFocus();
    await userEvent.click(summary.getByRole('link', { name: 'Custom scoring weights' }));
    expect(weights[0]).toHaveFocus();
    await userEvent.click(summary.getByRole('link', { name: 'Supplier names' }));
    expect(supplier).toHaveFocus();
    expect(launch).not.toHaveBeenCalled();

    await userEvent.click(within(paymentGroup).getByRole('checkbox', { name: 'Upfront' }));
    expect(paymentGroup).not.toHaveAccessibleDescription();
    expect(preferred).toBeValid();
    fireEvent.change(weights[0]!, { target: { value: '52' } });
    expect(weights[1]).toHaveAccessibleDescription(/Weights must sum to 100%/);
    fireEvent.change(weights[0]!, { target: { value: '50' } });
    expect(weights[1]).not.toHaveAccessibleDescription();
    fireEvent.change(supplier, { target: { value: supplierName } });
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('submits edited supplier names, terms, scoring and a human seat as one custom RFQ', async () => {
    const { api, launch } = mockApi();
    const onLaunched = vi.fn();
    render(<LaunchRfqPage api={api} onRfqLaunched={onLaunched} />);
    await userEvent.click(await screen.findByRole('button', { name: /Custom RFQ/i }));
    await userEvent.clear(screen.getByLabelText('Item name'));
    await userEvent.type(screen.getByLabelText('Item name'), 'Warehouse shelving');
    await userEvent.clear(screen.getByLabelText('Quantity'));
    await userEvent.type(screen.getByLabelText('Quantity'), '100');
    await userEvent.clear(screen.getByLabelText('Supplier 1'));
    await userEvent.type(screen.getByLabelText('Supplier 1'), 'Iron Works');
    await userEvent.click(screen.getByRole('checkbox', { name: 'Net 15' }));
    await userEvent.click(screen.getByRole('radio', { name: /Lowest cost/i }));
    await userEvent.click(screen.getByRole('button', { name: /Add human seat/i }));
    const save = screen.getByRole('button', { name: 'Save custom draft' });
    expect(save).toHaveAccessibleDescription('Review the saved draft, then start negotiation.');
    await userEvent.click(save);
    await waitFor(() => expect(launch).toHaveBeenCalledTimes(1));
    const payload = JSON.parse(launch.mock.calls[0]![0].body);
    expect(payload).toMatchObject({ itemName: 'Warehouse shelving', scoringPreset: 'LOWEST_COST', allowedPaymentTerms: ['NET_60', 'NET_30'], vendors: expect.arrayContaining([expect.objectContaining({ vendorName: 'Iron Works' }), expect.objectContaining({ mode: 'LIVE_HUMAN' })]) });
    expect(payload).toMatchObject({ quantity: 100, targetUnitPrice: 160, maxUnitPrice: 180, maxDeliveryDays: 14, preferredPaymentTerm: 'NET_30' });
    expect(onLaunched).toHaveBeenCalledWith(receipt, expect.stringMatching(/^buy_/));
  });

  it('adds and removes suppliers with distinct keys and sends a valid custom split', async () => {
    const { api, launch } = mockApi();
    render(<LaunchRfqPage api={api} onRfqLaunched={vi.fn()} />);
    await userEvent.click(await screen.findByRole('button', { name: /Custom RFQ/i }));
    await userEvent.click(screen.getByRole('button', { name: /Add AI supplier/i }));
    await userEvent.type(screen.getByLabelText('Supplier 3'), 'First Extra');
    await userEvent.click(screen.getByRole('button', { name: /Add AI supplier/i }));
    await userEvent.type(screen.getByLabelText('Supplier 4'), 'Fourth Supply');
    expect(screen.getAllByRole('textbox', { name: /^Supplier \d/ })).toHaveLength(4);
    await userEvent.click(screen.getAllByRole('button', { name: 'Remove' })[3]!);
    expect(screen.getAllByRole('textbox', { name: /^Supplier \d/ })).toHaveLength(3);
    await userEvent.click(screen.getAllByRole('button', { name: 'Remove' })[1]!);
    await userEvent.click(screen.getByRole('button', { name: /Add AI supplier/i }));
    await userEvent.type(screen.getByLabelText('Supplier 3'), 'New Supply');
    await userEvent.click(screen.getByRole('radio', { name: /Custom split/i }));
    await userEvent.click(screen.getByRole('button', { name: 'Save custom draft' }));
    await waitFor(() => expect(launch).toHaveBeenCalledTimes(1));
    const payload = JSON.parse(launch.mock.calls[0]![0].body);
    expect(payload.customWeights).toEqual({ price: 50, delivery: 30, payment: 20 });
    expect(new Set(payload.vendors.map((vendor: { vendorKey: string }) => vendor.vendorKey)).size).toBe(3);
    expect(payload.vendors.map((vendor: { vendorName: string }) => vendor.vendorName)).toContain('New Supply');
  });

  it('blocks duplicate submit and reuses the same attempt after an uncertain response', async () => {
    const { api, launch } = mockApi();
    let rejectFirst!: (reason: Error) => void;
    launch.mockImplementationOnce(() => new Promise((_resolve, reject) => { rejectFirst = reject; }));
    render(<LaunchRfqPage api={api} onRfqLaunched={vi.fn()} />);
    const button = await screen.findByRole('button', { name: 'Save demo draft' });
    await userEvent.click(button); await userEvent.click(button);
    expect(launch).toHaveBeenCalledTimes(1);
    rejectFirst(new TypeError('Failed to fetch'));
    await userEvent.click(await screen.findByRole('button', { name: /Retry same request/i }));
    await waitFor(() => expect(launch).toHaveBeenCalledTimes(2));
    expect(launch.mock.calls[1]![0]).toBe(launch.mock.calls[0]![0]);
  });

  it('shows rate-limit guidance without launching another RFQ', async () => {
    const { api, launch } = mockApi();
    launch.mockRejectedValueOnce(new ApiClientError(429, { code: 'RATE_LIMIT_EXCEEDED', message: 'Hourly limit reached', details: { retryAfterSeconds: 60 }, requestId: 'req' }));
    render(<LaunchRfqPage api={api} onRfqLaunched={vi.fn()} />);
    await userEvent.click(await screen.findByRole('button', { name: 'Save demo draft' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/Retry after 60s/i);
    expect(launch).toHaveBeenCalledTimes(1);
  });

  it('labels live inference clearly when health reports cerebras', async () => {
    const { api } = mockApi();
    render(<LaunchRfqPage api={api} onRfqLaunched={vi.fn()} llmMode="cerebras" />);
    expect(await screen.findByText('Live model · Simulated suppliers')).toBeInTheDocument();
  });
});
