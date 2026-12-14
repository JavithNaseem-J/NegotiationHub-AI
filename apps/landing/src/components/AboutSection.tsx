import { useRef } from 'react';
import { PROBLEM_BEATS, PROBLEM_SECTION } from '../data/showcaseContent';
import { DimensionEmblem } from './DimensionEmblems';
import { useProblemScrub } from '../hooks/useProblemScrub';
import type { MotionState } from '../hooks/useMotionController';

export interface AboutSectionProps {
  motionState?: MotionState;
}

export function AboutSection({ motionState = 'playing' }: AboutSectionProps) {
  const sectionRef = useRef<HTMLElement | null>(null);
  const stageRef = useRef<HTMLDivElement | null>(null);

  useProblemScrub(sectionRef, stageRef, motionState);

  return (
    <section
      id="about"
      ref={sectionRef}
      className="about-section"
      tabIndex={-1}
      aria-label="About NegotiationHub AI"
    >
      <div className="problem-stage" ref={stageRef}>
        <div className="shell problem-stage-shell">
          <div className="problem-beats">
            {/* Beat 0: Zoom into The Problem */}
            <div className="problem-beat problem-beat--intro">
              <div className="about-lead-copy" data-speed="1.03">
                <div className="problem-pills" aria-hidden="true">
                  <span className="problem-pill problem-pill--cyan">{PROBLEM_SECTION.pillPrimary}</span>
                  <span className="problem-pill problem-pill--emerald">{PROBLEM_SECTION.pillSecondary}</span>
                </div>
                <h2 id="problem-heading" className="about-problem-heading">
                  {PROBLEM_SECTION.heading}
                </h2>
                <p className="section-lead-text">{PROBLEM_SECTION.lead}</p>
              </div>
            </div>

            {/* Beats 1..3: One-at-a-time Price -> Delivery -> Payment */}
            <ul className="problem-dimensions-list" aria-label="Negotiated commercial dimensions">
              {PROBLEM_BEATS.map((beat) => (
                <li
                  key={beat.id}
                  className={`problem-beat problem-beat--dimension problem-beat--${beat.id}`}
                >
                  <div className="problem-beat-copy">
                    <div className="problem-pills">
                      <span className={`problem-pill problem-pill--${beat.id}`}>{beat.pillPrimary}</span>
                      <span className="problem-pill problem-pill--secondary">{beat.pillSecondary}</span>
                    </div>
                    <h3 className="problem-beat-title">{beat.title}</h3>
                    <p className="problem-beat-detail">{beat.detail}</p>
                  </div>

                  <div className="problem-emblem-wrap">
                    <DimensionEmblem kind={beat.id} className="problem-emblem-svg" />
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </div>
    </section>
  );
}
