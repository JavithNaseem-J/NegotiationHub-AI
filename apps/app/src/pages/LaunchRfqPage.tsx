import { useEffect, useRef, useState } from 'react';
import { api as defaultApi, ApiClientError, createAttempt, type ApiClient, type LaunchAttempt } from '../api/client';
import type { CreateRfqRequest, DemoScenario, LaunchReceipt, PaymentTerm, ScoringPreset } from '../api/types';
import { Button, Card, Field, StatusPill } from '../components/Primitives';

const terms: PaymentTerm[] = ['NET_60', 'NET_45', 'NET_30', 'NET_15', 'UPFRONT'];
const presets: { value: ScoringPreset; name: string; weights: string }[] = [
  { value: 'BALANCED', name: 'Balanced', weights: '50 / 30 / 20' },
  { value: 'LOWEST_COST', name: 'Lowest cost', weights: '75 / 15 / 10' },
  { value: 'FASTEST_DELIVERY', name: 'Fastest delivery', weights: '30 / 55 / 15' },
  { value: 'CUSTOM', name: 'Custom split', weights: 'Set your own' },
];
const termLabel = (term: PaymentTerm) => term === 'UPFRONT' ? 'Upfront' : `Net ${term.slice(4)}`;
const supplier = (index: number) => ({ vendorKey: `supplier_${index + 1}`, vendorName: '', mode: 'AI' as const });
const relatedErrors = ['allowedPaymentTerms', 'preferredPaymentTerm', 'customWeights'] as const;
const errorFields = [
  ['itemName', 'Item name'],
  ['quantity', 'Quantity'],
  ['targetUnitPrice', 'Target unit price'],
  ['maxUnitPrice', 'Maximum unit price'],
  ['maxDeliveryDays', 'Maximum delivery'],
  ['allowedPaymentTerms', 'Allowed payment terms', 'first-allowed-term'],
  ['preferredPaymentTerm', 'Preferred payment term'],
  ['vendors', 'Supplier names'],
  ['customWeights', 'Custom scoring weights', 'weightPrice'],
] as const;

function initialForm(scenario?: DemoScenario): CreateRfqRequest {
  return {
    itemName: scenario?.itemName ?? '', quantity: scenario?.quantity ?? 1,
    targetUnitPrice: scenario?.targetUnitPrice ?? 0, maxUnitPrice: scenario?.maxUnitPrice ?? 0,
    maxDeliveryDays: scenario?.maxDeliveryDays ?? 1,
    allowedPaymentTerms: scenario?.allowedPaymentTerms ?? ['NET_30'],
    preferredPaymentTerm: scenario?.preferredPaymentTerm ?? 'NET_30',
    scoringPreset: scenario?.defaultPreset ?? 'BALANCED', customWeights: { price: 50, delivery: 30, payment: 20 },
    vendors: scenario ? scenario.vendors.map((vendor, index) => ({ vendorKey: `supplier_${index + 1}`, vendorName: vendor.vendorName, mode: 'AI' })) : [supplier(0), supplier(1)],
  };
}

function validate(form: CreateRfqRequest): Record<string, string> {
  const errors: Record<string, string> = {};
  if (form.itemName.trim().length < 2) errors.itemName = 'Enter an item name with at least 2 characters.';
  if (!Number.isInteger(form.quantity) || form.quantity < 1 || form.quantity > 1_000_000) errors.quantity = 'Enter a whole quantity from 1 to 1,000,000.';
  if (!Number.isFinite(form.targetUnitPrice) || form.targetUnitPrice <= 0) errors.targetUnitPrice = 'Enter a positive target unit price.';
  if (!Number.isFinite(form.maxUnitPrice) || form.maxUnitPrice < form.targetUnitPrice) errors.maxUnitPrice = 'Maximum unit price must be at least the target unit price.';
  if (!Number.isInteger(form.maxDeliveryDays) || form.maxDeliveryDays < 1 || form.maxDeliveryDays > 365) errors.maxDeliveryDays = 'Enter a delivery limit from 1 to 365 days.';
  if (!form.allowedPaymentTerms.length) errors.allowedPaymentTerms = 'Select at least one payment term.';
  if (!form.allowedPaymentTerms.includes(form.preferredPaymentTerm)) errors.preferredPaymentTerm = 'Preferred term must also be allowed.';
  if (form.vendors.length < 2 || form.vendors.length > 4) errors.vendors = 'Select 2 to 4 suppliers.';
  if (form.vendors.some(vendor => !vendor.vendorName.trim())) errors.vendors = 'Name every supplier.';
  if (form.scoringPreset === 'CUSTOM' && (!form.customWeights || Object.values(form.customWeights).some(value => !Number.isInteger(value) || value < 0 || value > 100) || Object.values(form.customWeights).reduce((sum, value) => sum + value, 0) !== 100)) errors.customWeights = 'Weights must sum to 100% and each be a whole number from 0 to 100.';
  return errors;
}

export function LaunchRfqPage({ api = defaultApi, onRfqLaunched, onDirtyChange, llmMode }: {
  api?: ApiClient; onRfqLaunched: (receipt: LaunchReceipt, token: string) => void;
  onDirtyChange?: (dirty: boolean) => void; llmMode?: 'mock' | 'cerebras' | null;
}) {
  const [demos, setDemos] = useState<DemoScenario[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [selectedMode, setMode] = useState<'demo' | 'custom' | null>(null);
  const [selected, setSelected] = useState('');
  const [demoHuman, setDemoHuman] = useState(false);
  const [form, setForm] = useState<CreateRfqRequest>(initialForm());
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [launchError, setLaunchError] = useState('');
  const [pending, setPending] = useState<LaunchAttempt | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [reload, setReload] = useState(0);
  const busy = useRef(false);
  const formEdited = useRef(false);
  const errorRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setLoadError('');
    void api.demos(controller.signal).then(catalog => {
      if (controller.signal.aborted) return;
      setDemos(catalog); setSelected(value => value || catalog[0]?.key || '');
      setForm(value => formEdited.current ? value : initialForm(catalog[0]));
    }).catch(() => { if (!controller.signal.aborted) setLoadError('The service may be waking up. Check the connection and retry.'); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [api, reload]);

  const mode = selectedMode ?? 'demo';
  const chosen = demos.find(demo => demo.key === selected);
  const linkedErrors = errorFields.filter(([field]) => errors[field]);
  const update = <K extends keyof CreateRfqRequest>(key: K, value: CreateRfqRequest[K]) => {
    formEdited.current = true;
    const nextForm = { ...form, [key]: value };
    setForm(nextForm);
    setErrors(current => {
      const nextErrors = { ...current, [key]: '' };
      const displayed = relatedErrors.filter(field => current[field]);
      if (displayed.length > 0) {
        const currentValidation = validate(nextForm);
        for (const field of displayed) nextErrors[field] = currentValidation[field] ?? '';
      }
      return nextErrors;
    });
    onDirtyChange?.(true);
  };
  const execute = async (attempt: LaunchAttempt) => {
    if (busy.current) return;
    busy.current = true; setSubmitting(true); setLaunchError('');
    try {
      const receipt = await api.launch(attempt);
      setPending(null);
      onRfqLaunched(receipt, attempt.token);
    } catch (reason) {
      if (reason instanceof ApiClientError && reason.status === 422) setPending(null);
      else setPending(attempt);
      const detail = reason instanceof ApiClientError ? `${reason.body.message} (${reason.body.code})` : 'The result is uncertain. Retry this exact request to avoid creating another RFQ.';
      const details = reason instanceof ApiClientError && typeof reason.body.details === 'object' && reason.body.details !== null && !Array.isArray(reason.body.details) ? reason.body.details as Record<string, unknown> : null;
      const retry = reason instanceof ApiClientError && reason.status === 429 && typeof details?.retryAfterSeconds === 'number' ? ` Retry after ${details.retryAfterSeconds}s.` : '';
      setLaunchError(`${detail}${retry}`);
    } finally { busy.current = false; setSubmitting(false); }
  };
  const submitDemo = () => { if (!chosen || pending || busy.current) return; void execute(createAttempt('/rfqs/demo', { scenarioKey: chosen.key, includeLiveHuman: demoHuman })); };
  const submitCustom = (event: React.FormEvent) => {
    event.preventDefault();
    if (pending || busy.current) return;
    const found = validate(form); setErrors(found);
    if (Object.keys(found).length) { requestAnimationFrame(() => errorRef.current?.focus()); return; }
    void execute(createAttempt('/rfqs', { ...form, itemName: form.itemName.trim(), vendors: form.vendors.map(vendor => ({ ...vendor, vendorName: vendor.vendorName.trim() })), customWeights: form.scoringPreset === 'CUSTOM' ? form.customWeights : null }));
  };
  const updateVendor = (index: number, name: string) => update('vendors', form.vendors.map((vendor, i) => i === index ? { ...vendor, vendorName: name } : vendor));
  const nextSupplier = () => { let index = 0; while (form.vendors.some(vendor => vendor.vendorKey === `supplier_${index + 1}`)) index += 1; return supplier(index); };
  const hasHuman = form.vendors.some(vendor => vendor.mode === 'LIVE_HUMAN');
  const draftLocked = submitting || Boolean(pending);

  return <div className="page-stack launch-page" data-reveal-mode={selectedMode ?? undefined}>
    <div className="page-heading launch-heading">
      <h1>Launch RFQ</h1>
      <div className="mode-picker" data-mode={mode} role="group" aria-label="Request type">
        <Button type="button" variant="quiet" aria-pressed={mode === 'demo'} onClick={() => { if (mode !== 'demo') setMode('demo'); }} disabled={draftLocked}>Ready scenarios</Button>
        <Button type="button" variant="quiet" aria-pressed={mode === 'custom'} onClick={() => setMode('custom')} disabled={draftLocked}>Custom RFQ</Button>
      </div>
    </div>
    {mode === 'demo' && loading && <Card><p role="status">Connecting to the procurement service…</p><div className="skeleton" /></Card>}
    {mode === 'demo' && loadError && <Card><p role="alert" className="error-text">{loadError}</p><Button variant="secondary" onClick={() => setReload(value => value + 1)}>Retry connection</Button></Card>}
    {mode === 'demo' && !loading && !loadError && demos.length === 0 && <Card><p role="status">No scenarios are available right now.</p></Card>}
    {launchError && <div tabIndex={-1} role="alert" className="notice error-notice"><strong>Request needs attention.</strong> {launchError} {pending && <Button variant="secondary" onClick={() => void execute(pending)} disabled={submitting}>Retry same request</Button>}</div>}
    {mode === 'demo' && !loading && !loadError && chosen && <div className="demo-launch">
      <section className="demo-scenarios" aria-labelledby="demo-scenarios-title">
        <div className="scenario-heading">
          <h2 id="demo-scenarios-title">Demo scenarios</h2>
          <p>{llmMode === 'cerebras' ? 'Live model · Simulated suppliers' : 'Simulated suppliers'}</p>
        </div>
        <div className="scenario-grid">{demos.map(demo =>
          <button key={demo.key} type="button" className="scenario-card" aria-pressed={selected === demo.key}
            onClick={() => setSelected(demo.key)} disabled={draftLocked}>
            <strong>{demo.title}</strong>
            <span aria-hidden="true" className="scenario-selection">
              {selected === demo.key && <svg viewBox="0 0 16 16" fill="none"><path d="m4 8 2.5 2.5L12 5" stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round" /></svg>}
            </span>
            <span className="scenario-meta">{demo.vendors.length} suppliers · Up to {demo.maxDeliveryDays} days</span>
          </button>
        )}</div>
      </section>
      <section className="summary-card demo-draft" aria-labelledby="demo-draft-title">
        <h2 id="demo-draft-title">{chosen.itemName}</h2>
        <dl className="demo-limits">
          <div><dt>Quantity</dt><dd>{chosen.quantity.toLocaleString()} units</dd></div>
          <div><dt>Price ceiling</dt><dd>${chosen.maxUnitPrice.toLocaleString()} per unit</dd></div>
          <div><dt>Delivery limit</dt><dd>{chosen.maxDeliveryDays} days</dd></div>
        </dl>
        <label className="toggle-row">
          <input type="checkbox" checked={demoHuman} onChange={event => setDemoHuman(event.target.checked)} disabled={draftLocked} />
          <span>Include a live human vendor seat <small>Send the invitation from the saved draft.</small></span>
        </label>
        <Button onClick={submitDemo} disabled={draftLocked} className="wide uiverse-gold-btn" aria-describedby="demo-draft-next">
          <span>
            {submitting ? 'Saving draft…' : 'Save demo draft'}
            <span aria-hidden="true">→</span>
          </span>
        </Button>
        <p id="demo-draft-next" className="fine-print">Review the saved draft, then start negotiation.</p>
        <details className="demo-details">
          <summary>Review terms and suppliers</summary>
          <dl className="facts">
            <div><dt>Target / unit</dt><dd>${chosen.targetUnitPrice.toLocaleString()}</dd></div>
            <div><dt>Payment terms</dt><dd>{chosen.allowedPaymentTerms.map(termLabel).join(', ')}</dd></div>
            <div><dt>Scoring</dt><dd>{presets.find(preset => preset.value === chosen.defaultPreset)?.name}</dd></div>
            <div><dt>Suppliers</dt><dd>{chosen.vendors.length + Number(demoHuman)}</dd></div>
          </dl>
          <h3>Selected supplier lineup</h3>
          <ul className="supplier-list">{chosen.vendors.map(vendor => <li key={vendor.vendorKey}>
            <span><strong>{vendor.vendorName}</strong><small>{vendor.style}</small></span><StatusPill status="AI">AI</StatusPill>
          </li>)}</ul>
        </details>
      </section>
    </div>}
    {mode === 'custom' && <form noValidate onSubmit={submitCustom} className="launch-grid"><div className="page-stack">
      {linkedErrors.length > 0 && <div ref={errorRef} tabIndex={-1} role="alert" className="notice error-notice">
        Review the highlighted fields before saving.
        <ul>{linkedErrors.map(([field, name, id]) => {
          const target = field === 'vendors' ? `vendor-${Math.max(0, form.vendors.findIndex(vendor => !vendor.vendorName.trim()))}` : id ?? field;
          return <li key={field}><a href={`#${target}`} onClick={event => {
            event.preventDefault();
            document.getElementById(target)?.focus();
          }}>{name}</a></li>;
        })}</ul>
      </div>}
      <Card><div className="section-heading"><div><span className="eyebrow">01 / REQUIREMENTS</span><h2>What do you need?</h2></div></div><div className="form-grid"><Field id="itemName" label="Item name" value={form.itemName} onChange={event => update('itemName', event.target.value)} error={errors.itemName} disabled={Boolean(pending)} /><Field id="quantity" label="Quantity" type="number" min="1" max="1000000" step="1" value={form.quantity} onChange={event => update('quantity', Number(event.target.value))} error={errors.quantity} disabled={Boolean(pending)} /><Field id="targetUnitPrice" label="Target unit price ($)" type="number" min="0.01" step="0.01" value={form.targetUnitPrice} onChange={event => update('targetUnitPrice', Number(event.target.value))} error={errors.targetUnitPrice} disabled={Boolean(pending)} /><Field id="maxUnitPrice" label="Maximum unit price ($)" type="number" min="0.01" step="0.01" value={form.maxUnitPrice} onChange={event => update('maxUnitPrice', Number(event.target.value))} error={errors.maxUnitPrice} disabled={Boolean(pending)} /><Field id="maxDeliveryDays" label="Maximum delivery (days)" type="number" min="1" max="365" step="1" value={form.maxDeliveryDays} onChange={event => update('maxDeliveryDays', Number(event.target.value))} error={errors.maxDeliveryDays} disabled={Boolean(pending)} /></div></Card>
      <Card>
        <span className="eyebrow">02 / COMMERCIAL TERMS</span><h2>Payment terms</h2>
        <fieldset className="terms-field" aria-invalid={Boolean(errors.allowedPaymentTerms)}
          aria-describedby={errors.allowedPaymentTerms ? 'allowed-payment-error' : undefined}>
          <legend>Allowed payment terms</legend>
          <div className="checkbox-group">{terms.map((term, index) => <label key={term}><input type="checkbox"
            id={index === 0 ? 'first-allowed-term' : undefined}
            checked={form.allowedPaymentTerms.includes(term)} disabled={Boolean(pending)}
            onChange={event => update('allowedPaymentTerms', event.target.checked
              ? [...form.allowedPaymentTerms, term] : form.allowedPaymentTerms.filter(value => value !== term))} />{termLabel(term)}</label>)}</div>
          {errors.allowedPaymentTerms && <p id="allowed-payment-error" className="field-error">{errors.allowedPaymentTerms}</p>}
        </fieldset>
        <div className="field">
          <label htmlFor="preferredPaymentTerm">Preferred payment term</label>
          <select id="preferredPaymentTerm" value={form.preferredPaymentTerm} disabled={Boolean(pending)}
            aria-invalid={Boolean(errors.preferredPaymentTerm)} aria-describedby={errors.preferredPaymentTerm ? 'preferred-payment-error' : undefined}
            onChange={event => update('preferredPaymentTerm', event.target.value as PaymentTerm)}>
            {terms.map(term => <option key={term} value={term}>{termLabel(term)}</option>)}
          </select>
          {errors.preferredPaymentTerm && <span id="preferred-payment-error" className="field-error">{errors.preferredPaymentTerm}</span>}
        </div>
      </Card>
      <Card><span className="eyebrow">03 / SUPPLIERS</span><h2>Who should receive the RFQ?</h2><p className="section-copy">Choose 2 to 4 suppliers. AI suppliers are simulated. Add at most one human seat.</p><div className="vendor-fields">{form.vendors.map((vendor, index) => <div className="vendor-row" key={vendor.vendorKey}><Field id={`vendor-${index}`} label={`Supplier ${index + 1}${vendor.mode === 'LIVE_HUMAN' ? ' · human' : ''}`} value={vendor.vendorName} onChange={event => updateVendor(index, event.target.value)} disabled={Boolean(pending)} /><Button type="button" variant="quiet" onClick={() => update('vendors', form.vendors.filter((_, i) => i !== index))} disabled={form.vendors.length <= 2 || Boolean(pending)}>Remove</Button></div>)}</div>{errors.vendors && <p className="field-error">{errors.vendors}</p>}<div className="inline-actions"><Button type="button" variant="secondary" onClick={() => update('vendors', [...form.vendors, nextSupplier()])} disabled={form.vendors.length >= 4 || Boolean(pending)}>Add AI supplier</Button><Button type="button" variant="secondary" onClick={() => update('vendors', [...form.vendors, { vendorKey: 'live_partner', vendorName: 'Live Partner Seat', mode: 'LIVE_HUMAN' }])} disabled={hasHuman || form.vendors.length >= 4 || Boolean(pending)}>Add human seat</Button></div></Card>
      <Card><span className="eyebrow">04 / SCORING</span><h2>How should offers be compared?</h2><div className="preset-grid">{presets.map(preset => <label key={preset.value} className={form.scoringPreset === preset.value ? 'preset selected' : 'preset'}><input type="radio" name="scoringPreset" value={preset.value} checked={form.scoringPreset === preset.value} onChange={() => update('scoringPreset', preset.value)} disabled={Boolean(pending)} /><span><strong>{preset.name}</strong><small>{preset.weights}</small></span></label>)}</div>
        {form.scoringPreset === 'CUSTOM' && <>
          <div className="form-grid weights">
            {(['price', 'delivery', 'payment'] as const).map(criterion => {
              const name = criterion.charAt(0).toUpperCase() + criterion.slice(1);
              return <Field key={criterion} id={`weight${name}`} label={`${name} weight (%)`} type="number" min="0" max="100" step="1"
                value={form.customWeights?.[criterion] ?? 0} disabled={Boolean(pending)}
                aria-invalid={Boolean(errors.customWeights)} aria-describedby={errors.customWeights ? 'scoring-weights-error' : undefined}
                onChange={event => update('customWeights', { ...form.customWeights!, [criterion]: Number(event.target.value) })} />;
            })}
          </div>
          {errors.customWeights && <p id="scoring-weights-error" className="field-error">{errors.customWeights}</p>}
        </>}
      </Card></div>
      <aside className="summary-stack"><Card className="summary-card"><span className="eyebrow">LIVE REQUEST SUMMARY</span><h2>{form.itemName || 'Your new RFQ'}</h2><dl className="facts"><div><dt>Quantity</dt><dd>{Number.isFinite(form.quantity) ? form.quantity.toLocaleString() : '—'}</dd></div><div><dt>Target / unit</dt><dd>${form.targetUnitPrice || '—'}</dd></div><div><dt>Max / unit</dt><dd>${form.maxUnitPrice || '—'}</dd></div><div><dt>Delivery</dt><dd>≤ {form.maxDeliveryDays} days</dd></div><div><dt>Suppliers</dt><dd>{form.vendors.length}</dd></div><div><dt>Scoring</dt><dd>{form.scoringPreset === 'CUSTOM' ? `${Object.values(form.customWeights ?? {}).reduce((sum, value) => sum + value, 0)}% total` : form.scoringPreset.replaceAll('_', ' ')}</dd></div></dl>
        <Button type="submit" disabled={draftLocked} className="wide uiverse-gold-btn" aria-describedby="custom-draft-next">
          <span>
            {submitting ? 'Saving draft…' : 'Save custom draft'}
            <span aria-hidden="true">→</span>
          </span>
        </Button>
        <p id="custom-draft-next" className="fine-print">Review the saved draft, then start negotiation.</p>
      </Card></aside></form>}
  </div>;
}
