import { useEffect } from 'react';
import type { MotionState } from './useMotionController';

type GsapInstance = typeof import('gsap').gsap;

function scrubFrom(
  gsap: GsapInstance,
  root: HTMLElement,
  selector: string,
  fromVars: gsap.TweenVars,
  triggerTarget: string | Element,
  start = 'top 88%',
  end = 'top 52%',
  scrub: number | boolean = 0.75,
) {
  const targets = root.querySelectorAll<HTMLElement>(selector);
  if (!targets.length) return;
  const trigger =
    typeof triggerTarget === 'string' ? root.querySelector(triggerTarget) : triggerTarget;
  if (!trigger) return;

  gsap.from(targets, {
    ...fromVars,
    ease: fromVars.ease ?? 'power2.out',
    scrollTrigger: {
      trigger,
      start,
      end,
      scrub,
    },
  });
}

export function useGsapScrollEffects(
  rootRef: React.RefObject<HTMLDivElement | null>,
  motion: MotionState,
) {
  useEffect(() => {
    const root = rootRef.current;
    if (!root || motion !== 'playing') return;

    const reducedMotion =
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (reducedMotion) return;

    let disposed = false;
    let cleanup: (() => void) | undefined;

    const setup = async () => {
      try {
        const [{ gsap }, { ScrollTrigger }, smootherMod, splitMod] = await Promise.all([
          import('gsap'),
          import('gsap/ScrollTrigger'),
          import('gsap/ScrollSmoother').catch(() => null),
          import('gsap/SplitText').catch(() => null),
        ]);
        if (disposed) return;

        const ScrollSmoother = smootherMod?.ScrollSmoother;
        const SplitText = splitMod?.SplitText;
        const plugins: object[] = [ScrollTrigger];
        if (ScrollSmoother) plugins.push(ScrollSmoother);
        if (SplitText) plugins.push(SplitText);
        gsap.registerPlugin(...plugins);

        root.dataset.gsapScroll = '';
        const mm = gsap.matchMedia();

        mm.add(
          {
            desktop: '(min-width: 1050px) and (min-height: 760px)',
            narrow: '(max-width: 1049px), (max-height: 759px)',
          },
          (context) => {
            const { desktop } = context.conditions ?? {};
            const wrapper = root.querySelector('#smooth-wrapper');
            const content = root.querySelector('#smooth-content');

            let smoother: { kill: () => void } | undefined;
            if (desktop && ScrollSmoother && wrapper && content) {
              smoother = ScrollSmoother.create({
                wrapper: '#smooth-wrapper',
                content: '#smooth-content',
                smooth: 1.15,
                effects: true,
                smoothTouch: 0,
              });
            }

            // Effect #4: Opposing Hero Counter-Planes on desktop exit.
            const heroCopy = root.querySelector('.hero-copy');
            const heroFigure = root.querySelector('.figure');
            if (desktop && heroCopy && heroFigure) {
              const heroExit = gsap.timeline({
                scrollTrigger: {
                  trigger: '#hero',
                  start: '12% top',
                  end: 'bottom top',
                  scrub: 0.75,
                },
              });
              heroExit
                .to(heroCopy, { y: -52, opacity: 0.22, ease: 'none' }, 0)
                .to(heroFigure, { y: 42, scale: 0.9, rotateX: 8, opacity: 0.3, ease: 'none' }, 0);
            }

            // Word-by-Word Focus Unblur on About lead statement.
            const aboutLead = root.querySelector<HTMLElement>('.about-lead-copy .section-lead-text');
            let aboutSplit: { words: Element[]; revert: () => void } | undefined;
            if (aboutLead) {
              if (SplitText) {
                aboutSplit = SplitText.create(aboutLead, {
                  type: 'words',
                  wordsClass: 'unblur-word',
                });
                if (aboutSplit.words.length) {
                  gsap.from(aboutSplit.words, {
                    opacity: 0.16,
                    filter: 'blur(4px)',
                    rotate: 2.5,
                    stagger: 0.035,
                    ease: 'power2.out',
                    scrollTrigger: {
                      trigger: aboutLead,
                      start: 'top 90%',
                      end: 'top 66%',
                      scrub: 0.6,
                    },
                  });
                }
              } else {
                scrubFrom(
                  gsap,
                  root,
                  '.about-lead-copy .section-lead-text',
                  { y: 24, opacity: 0 },
                  aboutLead,
                  'top 90%',
                  'top 62%',
                  0.7,
                );
              }
            }

            scrubFrom(
              gsap,
              root,
              '.faq-list details',
              desktop ? { y: 20, opacity: 0.25, stagger: 0.08 } : { y: 18, opacity: 0, stagger: 0.08 },
              '.faq-list',
              'top 92%',
              'top 68%',
              0.65,
            );

            scrubFrom(
              gsap,
              root,
              '.faq-line',
              { scaleX: 0, stagger: 0.08, ease: 'power2.out' },
              '.faq-list',
              'top 90%',
              'top 64%',
              0.65,
            );

            // Smooth full-width lift reveal on Final CTA card without slicing text.
            scrubFrom(
              gsap,
              root,
              '.demo-frame',
              { scale: 0.96, y: 28, opacity: 0.45 },
              '.demo-frame',
              'top 92%',
              'top 60%',
              0.75,
            );

            if (desktop) {
              const lowerBand = root.querySelector('.lower-sections-band');
              const lowerAtmo = root.querySelector('.lower-atmosphere-sticky');
              if (lowerBand && lowerAtmo) {
                ScrollTrigger.create({
                  trigger: lowerBand,
                  start: 'top top',
                  end: 'bottom bottom',
                  pin: lowerAtmo,
                  pinSpacing: false,
                });
              }
            }

            const progressBar = root.querySelector('.scroll-progress-bar');
            if (progressBar) {
              gsap.fromTo(
                progressBar,
                { scaleX: 0 },
                {
                  scaleX: 1,
                  ease: 'none',
                  scrollTrigger: {
                    trigger: content ?? root,
                    start: 'top top',
                    end: 'bottom bottom',
                    scrub: true,
                  },
                },
              );
            }

            return () => {
              aboutSplit?.revert();
              smoother?.kill();
            };
          },
        );

        ScrollTrigger.refresh();

        cleanup = () => {
          mm.revert();
          delete root.dataset.gsapScroll;
        };
      } catch {
        delete root.dataset.gsapScroll;
      }
    };

    void setup();

    return () => {
      disposed = true;
      cleanup?.();
    };
  }, [rootRef, motion]);
}

export async function scrollToTargetSmooth(target: HTMLElement, instant: boolean) {
  if (!instant) {
    try {
      const { ScrollSmoother } = await import('gsap/ScrollSmoother');
      const smoother = ScrollSmoother.get();
      if (smoother) {
        smoother.scrollTo(target, true, 'top 84px');
        return;
      }
    } catch {
      // Fall through to native scrollIntoView when ScrollSmoother is unavailable.
    }
  }
  target.scrollIntoView({
    behavior: instant ? 'instant' : 'smooth',
    block: 'start',
  });
}
