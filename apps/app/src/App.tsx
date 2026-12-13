import { useEffect, useRef, useState } from 'react';
import { api, type CommercialAttempt } from './api/client';
import type { LaunchReceipt } from './api/types';
import { AppShell } from './components/AppShell';
import { LaunchRfqPage } from './pages/LaunchRfqPage';
import { WorkspacePage } from './pages/WorkspacePage';
import { LiveVendorSeatPage } from './pages/LiveVendorSeatPage';
import { seatLocator } from './api/vendor';

type View = 'live' | 'compare';
type Route = { id: string | null; view: View };

function locationRoute(): Route {
  const params = new URLSearchParams(window.location.search);
  const id = params.get('rfq');
  return { id, view: id && params.get('view') === 'compare' ? 'compare' : 'live' };
}

function routeQuery({ id, view }: Route) {
  return id ? `?rfq=${encodeURIComponent(id)}${view === 'compare' ? '&view=compare' : ''}` : '';
}

function cleanLocation(): Route {
  const route = locationRoute();
  const clean = `${window.location.pathname}${routeQuery(route)}`;
  if (`${window.location.pathname}${window.location.search}${window.location.hash}` !== clean) window.history.replaceState(null, '', clean);
  return route;
}

export function App() {
  const [path, setPath] = useState(() => location.pathname);
  useEffect(() => {
    const update = () => setPath(location.pathname);
    window.addEventListener('popstate', update);
    return () => window.removeEventListener('popstate', update);
  }, []);
  if (path === '/vendor-seat' || path.startsWith('/vendor-seat/')) {
    const locator = path.slice('/vendor-seat/'.length);
    const seat = seatLocator.test(locator) ? locator.toLowerCase() : '';
    return <LiveVendorSeatPage key={seat} initialSeat={seat} />;
  }
  return <BuyerApp />;
}

function BuyerApp() {
  const [route, setRoute] = useState(locationRoute);
  const { id: rfqId, view } = route;
  const [token, setToken] = useState<string | null>(null);
  const [llmMode, setLlmMode] = useState<'mock' | 'cerebras' | null>(null);
  const [visitedLaunch, setVisitedLaunch] = useState(rfqId === null);
  const credentials = useRef(new Map<string, string>());
  const attempts = useRef(new Map<string, CommercialAttempt>());
  const [dirty, setDirty] = useState(false);
  useEffect(() => {
    cleanLocation();
    const onPop = () => {
      const next = cleanLocation();
      setRoute(next);
      if (!next.id) setVisitedLaunch(true);
      setToken(next.id ? credentials.current.get(next.id) ?? null : null);
    };
    window.addEventListener('popstate', onPop);
    return () => window.removeEventListener('popstate', onPop);
  }, []);
  useEffect(() => {
    if (!visitedLaunch) return;
    const controller = new AbortController();
    void api.health(controller.signal).then(health => {
      if (!controller.signal.aborted) setLlmMode(health.llmMode);
    }, () => undefined);
    return () => controller.abort();
  }, [visitedLaunch]);
  const onNew = () => {
    credentials.current.clear();
    attempts.current.clear();
    window.history.pushState(null, '', '/');
    setRoute({ id: null, view: 'live' });
    setToken(null);
    setVisitedLaunch(true);
    setDirty(false);
  };
  const navigate = (id: string, view: View, owner: string | null) => {
    if (owner) credentials.current.set(id, owner);
    const next = { id, view };
    window.history.pushState(null, '', `/${routeQuery(next)}`);
    setToken(owner);
    setRoute(next);
  };
  const onLaunched = (receipt: LaunchReceipt, buyerToken: string) => {
    setDirty(false);
    navigate(receipt.id, 'live', buyerToken);
  };
  return <AppShell active={rfqId ? (view === 'compare' ? 'compare' : 'workspace') : 'launch'}
    hasRfq={Boolean(rfqId)} warnOnNew={dirty || Boolean(rfqId && token)} onNew={onNew}
    onLive={rfqId && view === 'compare' ? () => navigate(rfqId, 'live', token) : undefined}>
    {rfqId ? <WorkspacePage key={rfqId} id={rfqId} token={token} view={view} attempts={attempts.current}
      healthMode={llmMode} navigate={(id, nextView) => navigate(id, nextView, token)}
      onToken={value => {
        if (value) credentials.current.set(rfqId, value);
        else { credentials.current.delete(rfqId); attempts.current.delete(rfqId); }
        setToken(value);
      }} /> : <LaunchRfqPage api={api} onRfqLaunched={onLaunched} onDirtyChange={setDirty} llmMode={llmMode} />}
  </AppShell>;
}
