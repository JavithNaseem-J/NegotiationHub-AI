import type { RankedOffer, RecordedTerms, RfqSnapshot } from '../api/types';
import { label, money, presetName } from '../pages/missionFormat';

export function OfferTerms({ terms }: { terms: RecordedTerms | RankedOffer }) {
  return <>{money(terms.unitPrice)} · {terms.deliveryDays} days · {label(terms.paymentTerms)}</>;
}

function ScoreMeter({ value, name, showScale = false }: { value: number; name: string; showScale?: boolean }) {
  return <div className="score-meter">
    <meter min={0} max={100} value={value} aria-label={name} aria-valuetext={`${value} out of 100`} />
    <span>{value}{showScale && <small> / 100</small>}</span>
  </div>;
}

const criteria = [
  { label: 'Price', weight: 'weightPrice', score: 'priceScore' },
  { label: 'Delivery', weight: 'weightDelivery', score: 'deliveryScore' },
  { label: 'Payment', weight: 'weightPayment', score: 'paymentScore' },
] as const;

function SupplierDetails({ offer, snapshot }: { offer: RankedOffer; snapshot: RfqSnapshot }) {
  const { roundOne, finalOffer, unitPriceSavings, utilityImprovementPoints } = offer.comparison;
  const percent = roundOne && roundOne.utilityScore > 0 && utilityImprovementPoints !== null
    ? utilityImprovementPoints / roundOne.utilityScore * 100 : null;
  return <details className="supplier-evidence">
    <summary>{offer.vendorName} · {finalOffer.roundNumber > 1 ? `Round 1 to ${finalOffer.roundNumber} comparison` : 'Round 1 breakdown'}</summary>
    <dl className="offer-evidence">
      <div><dt>Opening quote · Round 1</dt><dd>{roundOne
        ? <><OfferTerms terms={roundOne} /><small>{label(roundOne.guardrailStatus)} · utility / 100</small>
          <ScoreMeter value={roundOne.utilityScore} name="Opening utility out of 100" /></>
        : 'Unavailable'}</dd></div>
      <div><dt>Final offer · Round {finalOffer.roundNumber}</dt><dd>
        <OfferTerms terms={finalOffer} /><small>{label(finalOffer.guardrailStatus)} · utility / 100</small>
        <ScoreMeter value={finalOffer.utilityScore} name="Final utility out of 100" />
      </dd></div>
      <div><dt>Savings vs Round 1</dt><dd>{unitPriceSavings === null ? 'Unavailable' : `${money(unitPriceSavings)} per unit`}</dd></div>
      <div><dt>Utility improvement</dt><dd>{utilityImprovementPoints === null ? 'Unavailable'
        : `${utilityImprovementPoints > 0 ? '+' : ''}${utilityImprovementPoints} points`}
      {percent !== null && <small>{percent > 0 ? '+' : ''}{percent.toFixed(1)}% relative to opening utility</small>}</dd></div>
    </dl>
    <div className="criterion-grid">{criteria.map(({ score, weight, label }) =>
      <div key={score}><strong>{label} · {snapshot[weight]}% weight</strong>
        <ScoreMeter value={offer[score]} name={`${offer.vendorName} ${label.toLowerCase()} score out of 100`} /></div>)}</div>
    <small className="mono rfq-id">Final round record {finalOffer.roundId}</small>
  </details>;
}

export function EligibleOffers({ snapshot }: { snapshot: RfqSnapshot }) {
  return <section className="compare-offers">
    <h2>Eligible supplier offers</h2>
    <div className="compare-table-wrap" role="region" aria-label="Scrollable offer comparison" tabIndex={0}>
      <table className="compare-table" role="table">
        <caption className="sr-only">Eligible supplier offers</caption>
        <thead role="rowgroup"><tr role="row"><th scope="col">Supplier</th><th scope="col">Unit price</th><th scope="col">Purchase total</th>
          <th scope="col">Delivery</th><th scope="col">Payment</th><th scope="col">Utility score / 100</th></tr></thead>
        <tbody role="rowgroup">{snapshot.rankedOffers.map(offer => <tr role="row" key={offer.threadId} className={offer.rank === 1 ? 'recommended-row' : undefined}>
          <th scope="row" role="rowheader"><span className="offer-rank">#{offer.rank}</span> {offer.vendorName}</th>
          <td role="cell" data-label="Unit price">{money(offer.unitPrice)}</td>
          <td role="cell" data-label="Purchase total">{money(offer.unitPrice * snapshot.quantity)}</td>
          <td role="cell" data-label="Delivery">{offer.deliveryDays} days</td><td role="cell" data-label="Payment">{label(offer.paymentTerms)}</td>
          <td role="cell" data-label="Utility score / 100"><ScoreMeter value={offer.compositeScore} name={`${offer.vendorName} utility out of 100`} /></td>
        </tr>)}</tbody>
      </table>
    </div>
  </section>;
}

function difference(value: number, equalText: string, format: (absolute: number) => string, higher: string, lower: string) {
  return value === 0 ? equalText : `${format(Math.abs(value))} ${value > 0 ? higher : lower}`;
}

export function Recommendation({ recommendation, preset }: { recommendation: RankedOffer; preset: RfqSnapshot['scoringPreset'] }) {
  return <div className="compare-recommendation">
    <div className="recommendation-offer">
      <h3>{recommendation.vendorName}</h3>
      <dl className="recommendation-terms">
        <div><dt>Unit price</dt><dd>{money(recommendation.unitPrice)}</dd></div>
        <div><dt>Delivery</dt><dd>{recommendation.deliveryDays} days</dd></div>
        <div><dt>Payment</dt><dd>{label(recommendation.paymentTerms)}</dd></div>
      </dl>
    </div>
    <div className="recommendation-score">
      <p>Rank 1 · {presetName(preset)} scoring</p>
      <ScoreMeter value={recommendation.compositeScore} name="Recommended offer utility score" showScale />
    </div>
  </div>;
}

export function ComparisonEvidence({ snapshot, recommended, alternatives }: {
  snapshot: RfqSnapshot;
  recommended?: RankedOffer;
  alternatives: RankedOffer[];
}) {
  return <details className="comparison-evidence">
    <summary>Scoring and offer evidence</summary>
    <h2>Scoring weights · {presetName(snapshot.scoringPreset)}</h2>
    <ul className="weight-legend">{criteria.map(({ weight, label }) =>
      <li key={weight}>{label} weight {snapshot[weight]}%</li>)}</ul>
    {recommended && alternatives.length > 0 && <div className="comparison-tradeoffs">
      <h2>Tradeoffs against rank 1</h2>
      <ul>{alternatives.map(offer => <li key={offer.threadId}><strong>{offer.vendorName}</strong>
        <small>{difference(offer.unitPrice - recommended.unitPrice, 'Same unit price', money, 'more per unit', 'less per unit')}
        {' · '}{difference(offer.deliveryDays - recommended.deliveryDays, 'Same delivery', value => `${value} days`, 'slower', 'faster')}
        {' · '}{offer.paymentTerms === recommended.paymentTerms ? 'Same payment terms' : label(offer.paymentTerms)}</small></li>)}</ul>
    </div>}
    {snapshot.rankedOffers.map(offer => <SupplierDetails key={offer.threadId} offer={offer} snapshot={snapshot} />)}
  </details>;
}
