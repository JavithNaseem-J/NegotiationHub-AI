import { useCallback, useEffect, useState } from 'react';
import type { MotionController } from '../hooks/useMotionController';
import { AeroBackdrop } from './AeroBackdrop';
import { DemoLink } from './DemoLink';

interface HeroSectionProps {
  demoAppUrl: string;
  demoHighlighted: boolean;
  onDemoHoverChange: (highlighted: boolean) => void;
  motion: MotionController;
}

function SupplierBuildingIcon() {
  return (
    <svg viewBox="0 0 32 32" fill="none" aria-hidden="true">
      <path
        d="M5 28h23M7 28V6l11-3v25m0-18 8 4v14M11 9v2m4-3v2m-4 4v2m4-3v2m-4 4v2m4-3v2m7-2v2m0 3v2M11 28v-4h4v4"
        stroke="currentColor"
        strokeWidth="1.7"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export function HeroSection({
  demoAppUrl,
  demoHighlighted,
  onDemoHoverChange,
  motion,
}: HeroSectionProps) {
  const [bgReady, setBgReady] = useState(
    () => typeof navigator === 'undefined' || !('gpu' in navigator) || motion.motionState === 'paused',
  );
  const handleBgReady = useCallback(() => {
    setBgReady(true);
  }, []);

  useEffect(() => {
    if (bgReady || !motion.hasEntrance) return;
    const safety = window.setTimeout(() => setBgReady(true), 2400);
    return () => window.clearTimeout(safety);
  }, [bgReady, motion.hasEntrance]);

  const revealPhase = motion.hasEntrance ? (bgReady ? 'ready' : 'waiting') : undefined;
  const heroClasses = [
    'hero',
    motion.hasEntrance ? 'has-entrance' : '',
    demoHighlighted ? 'has-demo' : '',
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <section
      id="hero"
      ref={motion.heroRef}
      className={heroClasses}
      tabIndex={-1}
      data-motion={motion.motionState}
      data-reveal={revealPhase}
      aria-labelledby="hero-title"
    >
      <div className="hero-shot">
      <AeroBackdrop className="atmosphere" paused={motion.motionState === 'paused'} onReady={handleBgReady} />
      <div className="hero-layout shell">
        <div className="hero-copy">
          <h1 id="hero-title">
            <span className="hero-title-line">
              <span className="hero-title-inner">You set the rules.</span>
            </span>{' '}
            <span className="hero-title-line">
              <span className="hero-title-inner">
                AI <em>negotiates.</em>
              </span>
            </span>
          </h1>
          <p className="subhead">Competing offers. Clear decisions. Human control.</p>
          <div className="hero-actions">
            <DemoLink
              className="demo-link--hero"
              href={demoAppUrl}
              onMouseEnter={() => onDemoHoverChange(true)}
              onMouseLeave={() => onDemoHoverChange(false)}
              onFocus={() => onDemoHoverChange(true)}
              onBlur={() => onDemoHoverChange(false)}
            />
          </div>
        </div>

        <figure
          id="negotiation-scene"
          ref={motion.figureRef}
          className="figure"
          aria-label="Illustrative negotiation with three independent suppliers and a final human decision"
        >
          <div
            ref={motion.sceneRef}
            className="scene"
            onPointerMove={motion.handleScenePointerMove}
            onPointerLeave={motion.resetScenePointer}
          >
            <svg className="wiring" viewBox="0 0 740 640" aria-hidden="true">
              <defs>
                <linearGradient id="cyan-conduit" x1="0" y1="0" x2="0" y2="1">
                  <stop stopColor="#9afcff" />
                  <stop offset=".28" stopColor="#4ee4f9" stopOpacity=".94" />
                  <stop offset=".72" stopColor="#1185b3" stopOpacity=".7" />
                  <stop offset="1" stopColor="#0781ac" stopOpacity=".36" />
                </linearGradient>
                <linearGradient id="green-conduit" x1="0" y1="0" x2="0" y2="1">
                  <stop stopColor="#c8ffea" />
                  <stop offset=".32" stopColor="#5ff7c8" stopOpacity=".98" />
                  <stop offset=".76" stopColor="#26b898" stopOpacity=".82" />
                  <stop offset="1" stopColor="#0a8f7a" stopOpacity=".48" />
                </linearGradient>
                <linearGradient
                  id="amber-conduit"
                  x1="0"
                  y1="432"
                  x2="0"
                  y2="546"
                  gradientUnits="userSpaceOnUse"
                >
                  <stop stopColor="#ffe2a3" stopOpacity=".24" />
                  <stop offset=".45" stopColor="#ffcf78" stopOpacity=".86" />
                  <stop offset="1" stopColor="#ffdb98" />
                </linearGradient>
                <radialGradient id="ground">
                  <stop stopColor="#98f8eb" stopOpacity=".24" />
                  <stop offset=".42" stopColor="#31dcd6" stopOpacity=".11" />
                  <stop offset="1" stopColor="#0ac596" stopOpacity="0" />
                </radialGradient>
                <radialGradient id="decision-reflection">
                  <stop stopColor="#ffe8ac" stopOpacity=".28" />
                  <stop offset=".36" stopColor="#e6a360" stopOpacity=".12" />
                  <stop offset="1" stopColor="#895305" stopOpacity="0" />
                </radialGradient>
                <path
                  id="alpha-path"
                  pathLength={100}
                  d="M141 96 C141 168 242 162 280 245 L294 276"
                />
                <path
                  id="swift-path"
                  pathLength={100}
                  d="M370 76 V225"
                />
                <path
                  id="apex-path"
                  pathLength={100}
                  d="M599 96 C599 168 498 162 460 245"
                />
              </defs>
              <ellipse className="engine-ground" cx="370" cy="576" rx="260" ry="44" fill="url(#ground)" />
              <ellipse
                className="decision-reflection"
                cx="370"
                cy="584"
                rx="172"
                ry="26"
                fill="url(#decision-reflection)"
              />
              <ellipse className="floor-line" cx="370" cy="579" rx="220" ry="22" />
              <ellipse className="floor-line" cx="370" cy="579" rx="280" ry="32" />
              <g className="conduit conduit-alpha">
                <use href="#alpha-path" className="conduit-halo" />
                <use href="#alpha-path" className="conduit-edge" />
                <use href="#alpha-path" className="conduit-bed" />
                <use href="#alpha-path" className="conduit-trace" />
                <use href="#alpha-path" className="conduit-sheen" />
                <use href="#alpha-path" className="signal-path" />
              </g>
              <g className="conduit conduit-swift">
                <use href="#swift-path" className="conduit-halo" />
                <use href="#swift-path" className="conduit-edge" />
                <use href="#swift-path" className="conduit-bed" />
                <use href="#swift-path" className="conduit-trace" />
                <use href="#swift-path" className="conduit-sheen" />
                <use href="#swift-path" className="signal-path" />
              </g>
              <g className="conduit conduit-apex">
                <use href="#apex-path" className="conduit-halo" />
                <use href="#apex-path" className="conduit-edge" />
                <use href="#apex-path" className="conduit-bed" />
                <use href="#apex-path" className="conduit-trace" />
                <use href="#apex-path" className="conduit-sheen" />
                <use href="#apex-path" className="signal-path" />
              </g>
              <path className="decision-beam" d="M370 432V546" />
              <path
                className="decision-filament"
                d="M360 438V546 M365 438V546 M370 438V546 M375 438V546 M380 438V546"
              />
            </svg>

            <img
              className="machine"
              src="/media/negotiation-engine.webp"
              srcSet="/media/negotiation-engine-480.webp 480w, /media/negotiation-engine-768.webp 768w, /media/negotiation-engine-1080.webp 1080w, /media/negotiation-engine.webp 1536w"
              sizes="(max-width: 560px) 92vw, (max-width: 900px) 515px, 60vw"
              width={1536}
              height={1024}
              alt=""
              fetchPriority="high"
            />
            <div className="machine-labels">
              <span>Negotiate</span>
              <span>Validate</span>
              <span>Score</span>
            </div>

            <ol className="suppliers" aria-label="Simulated supplier channels">
              <li className="supplier supplier-alpha">
                <SupplierBuildingIcon />
                <span>
                  <strong>Alpha</strong>
                  <small>Supplier</small>
                </span>
              </li>
              <li className="supplier supplier-swift">
                <SupplierBuildingIcon />
                <span>
                  <strong>Swift</strong>
                  <small>Supplier</small>
                </span>
              </li>
              <li className="supplier supplier-apex">
                <SupplierBuildingIcon />
                <span>
                  <strong>Apex</strong>
                  <small>Supplier</small>
                </span>
              </li>
            </ol>

            <div className="decision">
              <svg viewBox="0 0 32 32" fill="none" aria-hidden="true">
                <circle cx="16" cy="10" r="5.5" />
                <path d="M4 27a12 12 0 0 1 24 0" />
              </svg>
              <strong>Human Decision</strong>
            </div>
          </div>
        </figure>
      </div>
      </div>
    </section>
  );
}
