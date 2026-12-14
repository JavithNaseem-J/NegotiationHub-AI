export const DEFAULT_DEMO_APP_URL = 'https://negotiationhub-ai-core.vercel.app';

export interface LandingConfig {
  demoAppUrl: string;
  apiBaseUrl: string | null;
}

export function sanitizeHttpUrl(raw: string | undefined): string | null {
  const trimmed = raw?.trim() ?? '';
  if (!trimmed) return null;
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') return null;
    if (parsed.username || parsed.password) return null;
    return parsed.href.replace(/\/+$/, '');
  } catch {
    return null;
  }
}

export function resolveLandingConfig(
  env: Record<string, string | undefined> = import.meta.env as Record<string, string | undefined>,
): LandingConfig {
  const demoCandidate = sanitizeHttpUrl(env.VITE_DEMO_APP_URL ?? env.VITE_APP_URL);
  const apiCandidate = sanitizeHttpUrl(env.VITE_API_BASE_URL);
  return {
    demoAppUrl: demoCandidate ?? DEFAULT_DEMO_APP_URL,
    apiBaseUrl: apiCandidate,
  };
}

export async function pingApiHealth(
  apiBaseUrl: string | null,
  signal?: AbortSignal,
  fetcher: typeof fetch = fetch,
): Promise<boolean> {
  if (!apiBaseUrl) return false;
  try {
    const response = await fetcher(new URL('/api/v1/health', apiBaseUrl).href, {
      method: 'GET',
      credentials: 'omit',
      cache: 'no-store',
      signal,
    });
    return response.ok;
  } catch {
    /* Non-blocking warmup silently ignores offline or aborted probes. */
    return false;
  }
}
