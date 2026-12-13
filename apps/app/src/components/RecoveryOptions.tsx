import { useState, type FormEvent } from 'react';
import type { CommercialViolation, RerunRequest, RfqSnapshot, ScoringPreset } from '../api/types';
import { label, money } from '../pages/missionFormat';
import { OfferTerms } from './CommercialComparison';
import { Button, Card, Field } from './Primitives';

function Violation({ violation }: { violation: CommercialViolation }) {
  if (violation.code === 'DISALLOWED_PAYMENT_TERMS') return <li>
    <strong>Payment terms are not allowed</strong><code>{violation.code}</code>
    <span>Recorded {label(violation.actual)} · Allowed {violation.allowed.map(label).join(', ')}</span>
  </li>;
  const price = violation.code === 'EXCEEDS_MAX_BUDGET';
  const format = price ? money : (value: number) => `${value} days`;
  return <li><strong>{price ? 'Exceeds maximum unit price' : 'Exceeds maximum delivery days'}</strong>
    <code>{violation.code}</code>
    <span>Recorded {format(violation.actual)} · Limit {format(violation.maximum)} · Excess {format(violation.excess)}</span>
  </li>;
}

function RejectedOffers({ snapshot }: { snapshot: RfqSnapshot }) {
  return <Card className="recovery-rejected">
    <h2>{snapshot.status === 'NoDeal' ? 'No eligible deal' : 'Negotiation failed'}</h2>
    <p>{snapshot.status === 'NoDeal'
      ? 'No final supplier offer qualified for ranking under the saved constraints.'
      : 'Execution ended without a ranked outcome. Review the recorded activity before starting a linked attempt.'}</p>
    {snapshot.closestRejectedOffers.length ? <>
      <h3>Closest rejected offers</h3>
      <ol>{snapshot.closestRejectedOffers.map(offer => <li key={offer.roundId}>
        <details open><summary>{offer.vendorName} · Round {offer.roundNumber}</summary>
          <p><OfferTerms terms={offer} /></p>
          <ul className="rejected-violations">{offer.violations.map(violation =>
            <Violation key={violation.code} violation={violation} />)}</ul>
          <p className="mono rfq-id">Recorded offer {offer.roundId}</p>
        </details>
      </li>)}</ol>
    </> : <p>No comparable rejected quotes were recorded. The negotiation history includes other supplier outcomes.</p>}
  </Card>;
}

const presets: ScoringPreset[] = ['BALANCED', 'LOWEST_COST', 'FASTEST_DELIVERY', 'CUSTOM'];

export function RecoveryOptions({ snapshot, locked, request }: {
  snapshot: RfqSnapshot; locked: boolean; request: (changes: RerunRequest) => void;
}) {
  const [preset, setPreset] = useState(snapshot.scoringPreset);
  const [formError, setFormError] = useState('');
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const number = (field: string) => Number(data.get(field));
    const target = number('target');
    const maximum = number('maximum');
    const days = number('days');
    if (!(target > 0 && maximum >= target)) {
      setFormError('Enter a positive target and a price ceiling at least as high as the target.');
      return;
    }
    const changes: RerunRequest = {};
    if (target !== snapshot.targetUnitPrice) changes.targetUnitPrice = target;
    if (maximum !== snapshot.maxUnitPrice) changes.maxUnitPrice = maximum;
    if (days !== snapshot.maxDeliveryDays) changes.maxDeliveryDays = days;
    if (preset !== snapshot.scoringPreset) changes.scoringPreset = preset;
    if (preset === 'CUSTOM') {
      const weights = { price: number('price'), delivery: number('delivery'), payment: number('payment') };
      if (weights.price + weights.delivery + weights.payment !== 100) {
        setFormError('Custom weights must total 100%.');
        return;
      }
      if (preset !== snapshot.scoringPreset || weights.price !== snapshot.weightPrice
        || weights.delivery !== snapshot.weightDelivery || weights.payment !== snapshot.weightPayment) {
        changes.scoringPreset = 'CUSTOM';
        changes.customWeights = weights;
      }
    }
    setFormError('');
    request(changes);
  }
  return <div className="compare-grid">
    <RejectedOffers snapshot={snapshot} />
    <Card className="recovery-form">
      <h2>Start a linked attempt</h2>
      <p>Quantity, suppliers and payment terms carry forward.</p>
      <p>Allowed payment {snapshot.allowedPaymentTerms.map(label).join(', ')} · Preferred {label(snapshot.preferredPaymentTerm)}</p>
      <form onSubmit={submit}>
        <fieldset disabled={locked}>
          <Field id="retry-target" name="target" label="Target unit price" type="number" min="0" step="any" required defaultValue={snapshot.targetUnitPrice} />
          <Field id="retry-maximum" name="maximum" label="Maximum unit price" type="number" min="0" step="any" required defaultValue={snapshot.maxUnitPrice} />
          <Field id="retry-days" name="days" label="Delivery limit (days)" type="number" min="1" max="365" required defaultValue={snapshot.maxDeliveryDays} />
          <label htmlFor="retry-preset">Scoring preset</label>
          <select id="retry-preset" value={preset} onChange={event => setPreset(event.target.value as ScoringPreset)}>
            {presets.map(preset => <option key={preset} value={preset}>{label(preset)}</option>)}
          </select>
          {preset === 'CUSTOM' && <div className="recovery-weights">
            <Field id="retry-price-weight" name="price" label="Price %" type="number" min="0" max="100" required defaultValue={snapshot.weightPrice} />
            <Field id="retry-delivery-weight" name="delivery" label="Delivery %" type="number" min="0" max="100" required defaultValue={snapshot.weightDelivery} />
            <Field id="retry-payment-weight" name="payment" label="Payment %" type="number" min="0" max="100" required defaultValue={snapshot.weightPayment} />
          </div>}
          <Button type="submit">Review linked attempt</Button>
        </fieldset>
        {formError && <p role="alert">{formError}</p>}
      </form>
    </Card>
  </div>;
}
