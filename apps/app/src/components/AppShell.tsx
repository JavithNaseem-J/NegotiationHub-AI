import { useEffect, useRef, useState, type ReactNode } from 'react';
import { flushSync } from 'react-dom';
import { Button, ConfirmDialog } from './Primitives';

type Theme = 'dark' | 'light';
const themeIcon: Record<Theme, string> = {
  light: 'M12 3v2m0 14v2M3 12h2m14 0h2M5.6 5.6 7 7m10 10 1.4 1.4M5.6 18.4 7 17m10-10 1.4-1.4M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z',
  dark: 'M20.5 14.5A8.5 8.5 0 0 1 9.5 3.5a8.5 8.5 0 1 0 11 11Z',
};

function initialTheme(): Theme {
  const preferred = matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
  try { const stored = localStorage.getItem('negotiationhub:theme'); return stored === 'dark' || stored === 'light' ? stored : preferred; }
  catch { return preferred; }
}

export function ThemePicker() {
  const [theme, setTheme] = useState<Theme>(initialTheme);
  const buttonRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);
  const changeTheme = (next: Theme) => {
    try { localStorage.setItem('negotiationhub:theme', next); } catch { /* Theme still applies to this tab. */ }
    const reduced = typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;
    const button = buttonRef.current;
    const doc = document as Document & {
      startViewTransition?: (callback: () => void) => { ready: Promise<void> };
    };
    if (!reduced && button && typeof doc.startViewTransition === 'function') {
      const rect = button.getBoundingClientRect();
      const x = rect.left + rect.width / 2;
      const y = rect.top + rect.height / 2;
      const radius = Math.hypot(Math.max(x, window.innerWidth - x), Math.max(y, window.innerHeight - y));
      const transition = doc.startViewTransition(() => {
        flushSync(() => setTheme(next));
        document.documentElement.dataset.theme = next;
      });
      void transition.ready.then(() => {
        document.documentElement.animate(
          { clipPath: [`circle(0px at ${x}px ${y}px)`, `circle(${radius}px at ${x}px ${y}px)`] },
          { duration: 440, easing: 'cubic-bezier(.22, 1, .36, 1)', pseudoElement: '::view-transition-new(root)' },
        );
      }, () => undefined);
      return;
    }
    setTheme(next);
  };
  const next = theme === 'dark' ? 'light' : 'dark';
  const label = `Theme: ${theme}. Switch to ${next}.`;
  return <button ref={buttonRef} type="button" className="theme-switch" aria-label={label} title={label} onClick={() => changeTheme(next)}>
    <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d={themeIcon[theme]} stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  </button>;
}

export function AppShell({ children, active, onNew, onLive, hasRfq, warnOnNew }: {
  children: ReactNode; active: 'launch' | 'workspace' | 'compare'; onNew: () => void;
  onLive?: () => void; hasRfq: boolean; warnOnNew: boolean;
}) {
  const [confirmOpen, setConfirmOpen] = useState(false);
  const requestNew = () => { if (warnOnNew) setConfirmOpen(true); else onNew(); };
  return <div className="app-shell">
    <a className="jump-link" href="#main">Skip to content</a>
    <aside className="sidebar" aria-label="Workspace navigation">
      <div className="brand"><img src="/brand.svg" alt="" /><span>NegotiationHub <strong>AI</strong></span></div>
      <nav aria-label="Main">
        <button type="button" className={`nav-item nav-start${active === 'launch' ? ' active' : ''}`} onClick={requestNew} aria-label="Start RFQ" aria-current={active === 'launch' ? 'page' : undefined}>
          <svg viewBox="0 0 20 20" fill="none" aria-hidden="true"><path d="M10 4v12M4 10h12" stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" /></svg>
          Start
        </button>
        {active === 'workspace' && <span className="nav-item active" aria-current="page"><span aria-hidden="true">◇</span> Live Negotiation</span>}
        {onLive && <button className="nav-item" onClick={onLive}><span aria-hidden="true">◇</span> Live Negotiation</button>}
        {active === 'compare' && <span className="nav-item active" aria-current="page"><span aria-hidden="true">✓</span> Compare &amp; Decide</span>}
      </nav>
    </aside>
    <div className="main-column">
      <header className="topbar">
        {active !== 'launch' && <span className="breadcrumb">RFQ <span aria-hidden="true">/</span> {active === 'compare' ? 'Compare & Decide' : 'Live Negotiation'}</span>}
        <div className="topbar-actions">
          {hasRfq && <Button variant="quiet" onClick={requestNew}>New RFQ</Button>}
          <ThemePicker />
        </div>
      </header>
      <main id="main" className="main-content">{children}</main>
    </div>
    <ConfirmDialog open={confirmOpen} title="Leave this request?" onCancel={() => setConfirmOpen(false)} onConfirm={() => { setConfirmOpen(false); onNew(); }}>Unsent changes or active view state on this page will be cleared if you leave.</ConfirmDialog>
  </div>;
}
