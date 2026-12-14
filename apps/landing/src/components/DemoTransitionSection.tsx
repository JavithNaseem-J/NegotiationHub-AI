import type { PointerEvent } from 'react';
import { FAQ_SECTION } from '../data/showcaseContent';
import { DemoLink } from './DemoLink';

interface DemoTransitionSectionProps {
  demoAppUrl: string;
  onDemoHoverChange: (highlighted: boolean) => void;
}

export function DemoTransitionSection({
  demoAppUrl,
  onDemoHoverChange,
}: DemoTransitionSectionProps) {
  const handleListPointerMove = (event: PointerEvent<HTMLDivElement>) => {
    const el = event.currentTarget;
    const rect = el.getBoundingClientRect();
    el.style.setProperty('--mx', `${(event.clientX - rect.left).toFixed(1)}px`);
    el.style.setProperty('--my', `${(event.clientY - rect.top).toFixed(1)}px`);
  };

  return (
    <section
      id="faq"
      className="demo-section"
      tabIndex={-1}
      aria-labelledby="faq-heading"
    >
      <div className="shell">
        <div className="faq-layout">
          <div className="faq-intro">
            <span className="faq-pill" aria-hidden="true">{FAQ_SECTION.pill}</span>
            <h2 id="faq-heading">{FAQ_SECTION.heading}</h2>
            <p className="faq-lead">{FAQ_SECTION.intro}</p>
          </div>

          <div className="faq-list" onPointerMove={handleListPointerMove}>
            {FAQ_SECTION.items.map((item, idx) => (
              <details
                key={item.question}
                className="faq-item"
                data-lag={String((idx + 1) * 0.04)}
              >
                <summary className="faq-summary">
                  <span className="faq-line" aria-hidden="true" />
                  <span className="faq-question">{item.question}</span>
                  <svg
                    className="faq-plus-icon"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2"
                    strokeLinecap="round"
                    aria-hidden="true"
                  >
                    <path d="M12 5v14M5 12h14" />
                  </svg>
                </summary>
                <div className="faq-answer">
                  <p>{item.answer}</p>
                </div>
              </details>
            ))}
          </div>
        </div>

        <div id="demo" className="demo-frame">
          <div className="demo-scan-laser" aria-hidden="true" />
          <span className="demo-hud-corner corner-tl" aria-hidden="true" />
          <span className="demo-hud-corner corner-tr" aria-hidden="true" />
          <span className="demo-hud-corner corner-bl" aria-hidden="true" />
          <span className="demo-hud-corner corner-br" aria-hidden="true" />
          <div className="demo-copy">
            <p className="demo-description">
              The public demonstration uses <strong>live Cerebras AI with synthetic supplier personas</strong>{' '}
              so you can try an RFQ, enter a human vendor seat, and inspect the audit trail. No account is required.
            </p>
            <p className="demo-truth-note">
              <strong>Demo data.</strong> Scenarios and supplier personas are synthetic. Offers and outcomes
              in the public demonstration are not evidence of real-world procurement savings.
            </p>
          </div>

          <aside className="demo-action-box" aria-label="Core App destination details">
            <DemoLink
              className="demo-cta-wide"
              href={demoAppUrl}
              onMouseEnter={() => onDemoHoverChange(true)}
              onMouseLeave={() => onDemoHoverChange(false)}
              onFocus={() => onDemoHoverChange(true)}
              onBlur={() => onDemoHoverChange(false)}
            />
          </aside>
        </div>
      </div>
    </section>
  );
}
