import { useEffect, type RefObject } from 'react';
import type { MotionState } from './useMotionController';

function clamp01(value: number): number {
  return Math.min(1, Math.max(0, value));
}

function band(progress: number, start: number, end: number): number {
  if (end <= start) return 1;
  return clamp01((progress - start) / (end - start));
}

function easeOut(t: number): number {
  return 1 - Math.pow(1 - t, 3);
}

function easeInOut(t: number): number {
  return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
}

const BEAT_WINDOWS: ReadonlyArray<readonly [number, number, number, number]> = [
  [0.25, 0.37, 0.49, 0.59],
  [0.54, 0.66, 0.76, 0.85],
  [0.79, 0.90, 1.04, 1.12],
];

/**
 * Scrubs Beat 0 (Problem zoom -> curved glide out) followed smoothly by Price, Delivery, and Payment one at a time.
 */
export function applyProblemScrub(stage: HTMLElement, rawProgress: number): void {
  const p = clamp01(rawProgress);
  const introEl = stage.querySelector<HTMLElement>('.problem-beat--intro');
  const beatEls = Array.from(stage.querySelectorAll<HTMLElement>('.problem-beat--dimension'));

  if (introEl) {
    const zoomIn = easeOut(band(p, 0.0, 0.14));
    const exitLeft = easeInOut(band(p, 0.20, 0.31));
    const opacity = (0.72 + 0.28 * zoomIn) * (1 - exitLeft);
    const scale = 0.90 + 0.10 * zoomIn - 0.05 * exitLeft;
    const xVw = -exitLeft * 24;
    const yPx = (1 - zoomIn) * 18 - exitLeft * 14;

    introEl.style.opacity = opacity.toFixed(3);
    introEl.style.transform = `translate3d(${xVw.toFixed(2)}vw, ${yPx.toFixed(1)}px, 0) scale(${scale.toFixed(3)})`;
    introEl.style.visibility = opacity < 0.01 ? 'hidden' : 'visible';
  }

  beatEls.forEach((beatEl, idx) => {
    const win = BEAT_WINDOWS[idx];
    if (!win) return;
    const [inA, inB, outA, outB] = win;
    const enter = easeOut(band(p, inA, inB));
    const exit = easeInOut(band(p, outA, outB));

    // Curved arc: rise gently from bottom-right into center, then glide out up-left
    const xVw = (1 - enter) * 20 - exit * 24;
    const yPx = (1 - enter) * 34 - exit * 16;
    const rot = (1 - enter) * 1.8 - exit * 1.8;
    const opacity = enter * (1 - exit);

    beatEl.style.opacity = opacity.toFixed(3);
    beatEl.style.transform =
      `translate3d(${xVw.toFixed(2)}vw, ${yPx.toFixed(1)}px, 0) rotate(${rot.toFixed(2)}deg)`;
    beatEl.style.visibility = opacity < 0.01 ? 'hidden' : 'visible';

    const emblem = beatEl.querySelector<HTMLElement>('.problem-emblem-wrap');
    if (emblem) {
      const eRot = (1 - enter) * 10 - exit * 10;
      const eScale = 0.82 + 0.18 * enter - 0.10 * exit;
      emblem.style.transform = `rotate(${eRot.toFixed(1)}deg) scale(${eScale.toFixed(3)})`;
    }
  });
}

export function useProblemScrub(
  sectionRef: RefObject<HTMLElement | null>,
  stageRef: RefObject<HTMLDivElement | null>,
  motionState: MotionState,
): void {
  useEffect(() => {
    const section = sectionRef.current;
    const stage = stageRef.current;
    if (motionState !== 'playing' || !section || !stage) return;

    const reducedMotion =
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const isDesktop =
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(min-width: 960px) and (min-height: 540px)').matches;

    if (reducedMotion || !isDesktop) return;

    let disposed = false;
    let trigger: { kill: () => void } | undefined;

    const mount = async () => {
      try {
        const [{ gsap }, { ScrollTrigger }] = await Promise.all([
          import('gsap'),
          import('gsap/ScrollTrigger'),
        ]);
        if (disposed) return;

        gsap.registerPlugin(ScrollTrigger);
        section.dataset.pinned = 'true';
        applyProblemScrub(stage, 0);

        trigger = ScrollTrigger.create({
          trigger: stage,
          start: 'top top',
          end: '+=480%',
          pin: true,
          scrub: 0.9,
          invalidateOnRefresh: true,
          onUpdate: (self) => {
            applyProblemScrub(stage, self.progress);
          },
        });
        ScrollTrigger.refresh();
      } catch {
        delete section.dataset.pinned;
      }
    };

    void mount();

    return () => {
      disposed = true;
      trigger?.kill();
      delete section.dataset.pinned;
      stage.querySelectorAll<HTMLElement>('.problem-beat, .problem-emblem-wrap').forEach((el) => {
        el.style.opacity = '';
        el.style.transform = '';
        el.style.visibility = '';
      });
    };
  }, [sectionRef, stageRef, motionState]);
}
