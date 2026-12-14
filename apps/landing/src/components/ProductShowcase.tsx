/** A product overview that uses only first-party markup and makes no outcome claims. */
export function ProductShowcase() {
  return (
    <section
      id="core-app"
      className="product-showcase story-section"
      tabIndex={-1}
      aria-labelledby="product-overview-title"
    >
      <div className="shell showcase-overview">
        <div className="showcase-overview-copy">
          <p className="section-eyebrow">Core App</p>
          <h2 id="product-overview-title">From request to human decision.</h2>
          <p className="section-lead-text">
            Set your commercial limits, follow each supplier conversation, and review
            eligible offers before making the final decision.
          </p>
        </div>
        <div className="showcase-workspace" aria-label="Illustrative buyer workflow">
          <div className="showcase-workspace-heading">
            <span>Buyer workspace</span>
            <span className="showcase-workspace-badge">Illustration</span>
          </div>
          <ol className="showcase-workflow">
            <li>
              <span className="showcase-workflow-index">01</span>
              <div><h3>Set the rules</h3><p>Choose a target, a price ceiling, delivery limit, and payment terms.</p></div>
            </li>
            <li>
              <span className="showcase-workflow-index">02</span>
              <div><h3>Review negotiations</h3><p>See supplier offers and the reason a rule accepts or rejects each one.</p></div>
            </li>
            <li>
              <span className="showcase-workflow-index">03</span>
              <div><h3>Make the decision</h3><p>Compare eligible offers. Only a person can approve or reject an award.</p></div>
            </li>
          </ol>
          <p className="showcase-workspace-note">Illustrative workflow. No real supplier data is shown.</p>
        </div>
      </div>
    </section>
  );
}
