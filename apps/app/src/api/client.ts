import type { ApiErrorBody, CreateRfqRequest, DemoScenario, HealthResponse, LaunchReceipt, RfqSnapshot, RfqStatus } from './types';

const base = (import.meta.env.VITE_API_BASE_URL ?? '').trim().replace(/\/+$/, '');
const prefix = `${base}/api/v1`;

export class ApiClientError extends Error {
  constructor(public status: number, public body: ApiErrorBody, public retryAfterMs: number | null = null) {
    super(body.message);
    this.name = 'ApiClientError';
  }
}

export function newBuyerToken(): string {
  return newCapability('buy');
}

export function newCapability(role: 'buy' | 'vnd'): string {
  const bytes = crypto.getRandomValues(new Uint8Array(32));
  let binary = '';
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return `${role}_${btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')}`;
}

export interface LaunchAttempt {
  path: '/rfqs/demo' | '/rfqs';
  body: string;
  key: string;
  token: string;
}

export interface CommercialAttempt {
  operation: 'decision' | 'rerun';
  body: string;
  key: string;
}

export function createAttempt(path: LaunchAttempt['path'], payload: unknown): LaunchAttempt {
  return { path, body: JSON.stringify(payload), key: crypto.randomUUID(), token: newBuyerToken() };
}

function parseRetryAfterMs(response: Response, details: unknown): number | null {
  const rawHeader = response.headers.get('Retry-After');
  const parsedHeader = rawHeader !== null && rawHeader.trim() !== '' ? Number(rawHeader) : Number.NaN;
  if (Number.isFinite(parsedHeader) && parsedHeader > 0) return Math.round(parsedHeader * 1000);
  if (details && typeof details === 'object' && 'retryAfterSeconds' in details) {
    const parsedDetail = Number((details as { retryAfterSeconds?: unknown }).retryAfterSeconds);
    if (Number.isFinite(parsedDetail) && parsedDetail > 0) return Math.round(parsedDetail * 1000);
  }
  return null;
}

export async function expectSuccess(response: Response): Promise<Response> {
  if (!response.ok) {
    let body: { error?: ApiErrorBody } = {};
    try { body = await response.json() as { error?: ApiErrorBody }; } catch { /* Non-JSON upstream failure. */ }
    const errorBody = body.error ?? {
      code: 'HTTP_ERROR', message: `Request failed (${response.status})`, details: null, requestId: null,
    };
    throw new ApiClientError(response.status, errorBody, parseRetryAfterMs(response, errorBody.details));
  }
  return response;
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await expectSuccess(await fetch(`${prefix}${path}`, { ...options, credentials: 'omit', cache: 'no-store' }));
  return response.json() as Promise<T>;
}

function commercial<T>(id: string, token: string, attempt: CommercialAttempt, signal: AbortSignal) {
  return request<T>(`/rfqs/${encodeURIComponent(id)}/${attempt.operation}`, {
    method: 'POST', signal, body: attempt.body,
    headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json', 'Idempotency-Key': attempt.key },
  });
}

export const api = {
  health: (signal?: AbortSignal) => request<HealthResponse>('/health', { signal }),
  demos: (signal?: AbortSignal) => request<DemoScenario[]>('/demos', { signal }),
  launch: (attempt: LaunchAttempt, signal?: AbortSignal) => request<LaunchReceipt>(attempt.path, {
    method: 'POST', signal, body: attempt.body,
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${attempt.token}`, 'Idempotency-Key': attempt.key },
  }),
  rfq: (id: string, token: string, signal?: AbortSignal) => request<RfqSnapshot>(`/rfqs/${encodeURIComponent(id)}`, {
    signal, headers: { Authorization: `Bearer ${token}` },
  }),
  decide: (id: string, token: string, attempt: CommercialAttempt, signal: AbortSignal) => commercial<RfqSnapshot>(id, token, attempt, signal),
  rerun: (id: string, token: string, attempt: CommercialAttempt, signal: AbortSignal) => commercial<LaunchReceipt>(id, token, attempt, signal),
  execute: (id: string, token: string, signal?: AbortSignal) => request<{ status: RfqStatus; workRemaining: boolean }>(`/rfqs/${encodeURIComponent(id)}/execute`, {
    method: 'POST', signal, headers: { Authorization: `Bearer ${token}` },
  }),
  cancelRfq: (id: string, token: string, expectedVersion: number, idempotencyKey: string, signal?: AbortSignal, reason?: string) =>
    request<RfqSnapshot>(`/rfqs/${encodeURIComponent(id)}/cancel`, {
      method: 'POST', signal,
      body: JSON.stringify(reason ? { expectedVersion, reason } : { expectedVersion }),
      headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json', 'Idempotency-Key': idempotencyKey },
    }),
  streamRequest: (id: string, token: string, signal?: AbortSignal, after = 0): Request => new Request(new URL(`${prefix}/rfqs/${encodeURIComponent(id)}/stream?follow=true&after=${after}`, window.location.origin), {
    signal, credentials: 'omit', cache: 'no-store', headers: { Authorization: `Bearer ${token}`, Accept: 'text/event-stream' },
  }),
  invitation: (id: string, seat: string, token: string, expectedVersion: number, tokenDigest: string | null, signal: AbortSignal) =>
    request<{ seatId: string; version: number; expiresAt: string | null }>(`/rfqs/${encodeURIComponent(id)}/vendor-seats/${encodeURIComponent(seat)}/invitation`, {
      method: 'POST', signal, body: JSON.stringify({ expectedVersion, tokenDigest }),
      headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    }),
};

export type ApiClient = typeof api;
export type { CreateRfqRequest };
