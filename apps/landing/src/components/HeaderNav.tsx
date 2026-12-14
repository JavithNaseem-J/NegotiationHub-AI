import { useEffect, useRef, useState } from 'react';
import type { NavSectionId } from '../hooks/useScrollSpy';
import { RandomLetterSwap } from './ui/random-letter-swap';
import { MobileMenuToggle } from './ui/MobileMenuToggle';
import { DemoLink } from './DemoLink';

interface HeaderNavProps {
  activeSection: NavSectionId;
  demoAppUrl: string;
  onSectionNavigate: (id: NavSectionId) => void;
  onDemoHoverChange: (highlighted: boolean) => void;
}

const NAV_ITEMS: ReadonlyArray<{ id: NavSectionId; label: string; href: string }> = [
  { id: 'hero', label: 'Home', href: '#hero' },
  { id: 'about', label: 'About', href: '#about' },
  { id: 'core-app', label: 'Product', href: '#core-app' },
  { id: 'faq', label: 'FAQ', href: '#faq' },
];

export function HeaderNav({
  activeSection,
  demoAppUrl,
  onSectionNavigate,
  onDemoHoverChange,
}: HeaderNavProps) {
  const [menuOpen, setMenuOpen] = useState(false);
  const navRef = useRef<HTMLElement | null>(null);
  const menuButtonRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (!menuOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setMenuOpen(false);
        menuButtonRef.current?.focus();
      }
    };
    const onPointerDown = (event: PointerEvent) => {
      if (navRef.current && !navRef.current.contains(event.target as Node)) {
        setMenuOpen(false);
      }
    };
    document.addEventListener('keydown', onKeyDown);
    document.addEventListener('pointerdown', onPointerDown);
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      document.removeEventListener('pointerdown', onPointerDown);
    };
  }, [menuOpen]);

  const handleLinkClick = (id: NavSectionId) => {
    setMenuOpen(false);
    onSectionNavigate(id);
  };

  return (
    <header className="topbar shell">
      <a
        className="brand"
        href="#hero"
        aria-label="NegotiationHub AI home"
        onClick={() => handleLinkClick('hero')}
      >
        <img src="/media/brand.svg" alt="" width={31} height={34} />
        <span>NegotiationHub AI</span>
      </a>

      <div className="nav">
        <nav ref={navRef} aria-label="Main">
          <MobileMenuToggle
            ref={menuButtonRef}
            open={menuOpen}
            onToggle={() => setMenuOpen((prev) => !prev)}
          />

          <ul id="primary-nav-list" className={menuOpen ? 'nav-list is-open' : 'nav-list'}>
            {NAV_ITEMS.map((item) => (
              <li key={item.id}>
                <a
                  href={item.href}
                  aria-current={activeSection === item.id ? 'location' : undefined}
                  onClick={() => handleLinkClick(item.id)}
                >
                  <RandomLetterSwap label={item.label} />
                </a>
              </li>
            ))}
          </ul>
        </nav>

        <DemoLink
          className="demo-link--header"
          href={demoAppUrl}
          onMouseEnter={() => onDemoHoverChange(true)}
          onMouseLeave={() => onDemoHoverChange(false)}
          onFocus={() => onDemoHoverChange(true)}
          onBlur={() => onDemoHoverChange(false)}
        />
      </div>
    </header>
  );
}
