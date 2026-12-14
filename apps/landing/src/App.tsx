import { useEffect, useRef, useState } from 'react';
import { pingApiHealth, resolveLandingConfig, type LandingConfig } from './config';
import { useMotionController } from './hooks/useMotionController';
import { useScrollSpy, type NavSectionId } from './hooks/useScrollSpy';
import { scrollToTargetSmooth, useGsapScrollEffects } from './hooks/useGsapScrollEffects';
import { HeaderNav } from './components/HeaderNav';
import { HeroSection } from './components/HeroSection';
import { AeroBackdrop } from './components/AeroBackdrop';
import { AboutSection } from './components/AboutSection';
import { DemoTransitionSection } from './components/DemoTransitionSection';
import { Footer } from './components/Footer';
import { ProductShowcase } from './components/ProductShowcase';

export interface AppProps {
  configOverride?: LandingConfig;
}

export function App({ configOverride }: AppProps = {}) {
  const config = configOverride ?? resolveLandingConfig();
  const motion = useMotionController();
  const sectionMotion = motion.reducedMotion || motion.pausedByUser ? 'paused' : 'playing';
  const rootRef = useRef<HTMLDivElement>(null);
  useGsapScrollEffects(rootRef, sectionMotion);
  const [activeSection, setActiveSection] = useScrollSpy('hero');
  const [demoHighlighted, setDemoHighlighted] = useState(false);
  const [headerHidden, setHeaderHidden] = useState(false);

  useEffect(() => {
    const onScroll = () => {
      setHeaderHidden(window.scrollY > 40);
    };
    onScroll();
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void pingApiHealth(config.apiBaseUrl, controller.signal);
    return () => controller.abort();
  }, [config.apiBaseUrl]);

  const handleSectionNavigate = (id: NavSectionId) => {
    setActiveSection(id);
    const target = document.getElementById(id);
    if (target) {
      void scrollToTargetSmooth(target, sectionMotion === 'paused');
    }
  };

  return (
    <div className="showcase-root" data-motion={sectionMotion} ref={rootRef}>
      <div className="scroll-progress-bar" aria-hidden="true" />
      <a className="jump-to-hero" href="#hero">
        Skip to content
      </a>

      <div className="topbar-band" data-scrolled-hidden={headerHidden ? 'true' : 'false'}>
        <HeaderNav
          activeSection={activeSection}
          demoAppUrl={config.demoAppUrl}
          onSectionNavigate={handleSectionNavigate}
          onDemoHoverChange={setDemoHighlighted}
        />
      </div>

      <div id="smooth-wrapper">
        <div id="smooth-content">
          <main id="main-content">
            <HeroSection
              demoAppUrl={config.demoAppUrl}
              demoHighlighted={demoHighlighted}
              onDemoHoverChange={setDemoHighlighted}
              motion={motion}
            />

            <div className="lower-sections-band">
              <div className="lower-atmosphere" aria-hidden="true">
                <AeroBackdrop
                  className="lower-atmosphere-sticky"
                  count={0}
                  intro={false}
                  holdToGather={false}
                  speed={0.9}
                  glow={0.3}
                  grain={0.04}
                  vignette={0.18}
                  parallax={0.35}
                  paused={sectionMotion === 'paused'}
                />
              </div>

              <AboutSection motionState={sectionMotion} />

              <ProductShowcase motionState={sectionMotion} />

              <DemoTransitionSection
                demoAppUrl={config.demoAppUrl}
                onDemoHoverChange={setDemoHighlighted}
              />
            </div>
          </main>

          <Footer paused={sectionMotion === 'paused'} />
        </div>
      </div>
    </div>
  );
}
