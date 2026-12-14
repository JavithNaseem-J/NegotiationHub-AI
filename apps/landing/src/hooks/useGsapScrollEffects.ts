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
        const [{ gsap }, { ScrollTrigger }, splitMod] = await Promise.all([
          import('gsap'),
          import('gsap/ScrollTrigger'),
          import('gsap/SplitText').catch(() => null),
        ]);
        if (disposed) return;

        const SplitText = splitMod?.SplitText;
        const plugins: object[] = [ScrollTrigger];
        if (SplitText) plugins.push(SplitText);
        gsap.registerPlugin(...plugins);

        root.dataset.gsapScroll = '';
        const mm = gsap.matchMedia();

        mm.add(
          {
            desktop: '(min-width: 960px) and (min-height: 540px)',
            narrow: '(max-width: 959px), (max-height: 539px)',
          },
          (context) => {
            const { desktop } = context.conditions ?? {};
            const content = root.querySelector('#smooth-content');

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
                    y: 10,
                    rotate: 1.5,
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

            if (desktop) {
              scrubFrom(
                gsap,
                root,
                '.faq-intro',
                { y: 26, opacity: 0.2 },
                '.faq-layout',
                'top 92%',
                'top 42%',
                0.9,
              );
              const faqDetails = root.querySelectorAll<HTMLElement>('.faq-list details');
              const faqListTrigger = root.querySelector('.faq-list');
              if (faqDetails.length && faqListTrigger) {
                gsap.fromTo(
                  faqDetails,
                  {
                    y: 28,
                    opacity: 0.1,
                    clipPath: 'polygon(0% 0%, 6% 0%, 0% 100%, 0% 100%)',
                  },
                  {
                    y: 0,
                    opacity: 1,
                    clipPath: 'polygon(0% 0%, 100% 0%, 100% 100%, 0% 100%)',
                    duration: 0.9,
                    stagger: 0.3,
                    ease: 'power2.out',
                    scrollTrigger: {
                      trigger: faqListTrigger,
                      start: 'top 90%',
                      end: 'bottom 58%',
                      scrub: 0.95,
                    },
                  },
                );
              }
            } else {
              scrubFrom(
                gsap,
                root,
                '.faq-list details',
                { y: 18, opacity: 0, stagger: 0.2 },
                '.faq-list',
                'top 92%',
                'bottom 68%',
                0.75,
              );
            }

            scrubFrom(
              gsap,
              root,
              '.faq-line',
              { scaleX: 0, duration: 0.9, stagger: 0.3, ease: 'power2.out' },
              '.faq-list',
              'top 90%',
              'bottom 58%',
              0.95,
            );

            // Option 2 HUD Aperture Unmask + Horizon Scanner sweep on See Demo frame.
            const demoFrame = root.querySelector<HTMLElement>('.demo-frame');
            if (demoFrame) {
              const demoTl = gsap.timeline({
                scrollTrigger: {
                  trigger: demoFrame,
                  start: 'top 95%',
                  end: 'bottom 99%',
                  scrub: 0.75,
                },
              });
              demoTl.fromTo(
                demoFrame,
                {
                  clipPath: 'inset(42% 2% 42% 2% round 12px)',
                  y: 24,
                  scale: 0.96,
                  opacity: 0.25,
                },
                {
                  clipPath: 'inset(0% 0% 0% 0% round 12px)',
                  y: 0,
                  scale: 1,
                  opacity: 1,
                  ease: 'power2.out',
                },
                0,
              );

              const scanLaser = demoFrame.querySelector<HTMLElement>('.demo-scan-laser');
              if (scanLaser) {
                demoTl.fromTo(
                  scanLaser,
                  { y: 0, opacity: 0 },
                  {
                    y: () => demoFrame.offsetHeight || 220,
                    keyframes: [
                      { opacity: 0.95, duration: 0.18 },
                      { opacity: 0.95, duration: 0.68 },
                      { opacity: 0, duration: 0.14 },
                    ],
                    ease: 'none',
                  },
                  0,
                );
              }

              const corners = demoFrame.querySelectorAll<HTMLElement>('.demo-hud-corner');
              if (corners.length) {
                demoTl.fromTo(
                  corners,
                  { scale: 1.45, opacity: 0 },
                  { scale: 1, opacity: 1, ease: 'power2.out' },
                  0.12,
                );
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
  target.scrollIntoView({
    behavior: instant ? 'instant' : 'smooth',
    block: 'start',
  });
}
