import { afterEach, describe, expect, it, vi } from 'vitest';
import { api, createAttempt, newBuyerToken } from '../api/client';
import { readAuditStream } from '../api/auditStream';
import fixtures from '../../../../docs/design/fixtures/core-api-v1.json';

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllEnvs(); vi.resetModules(); });

it('decodes canonical shared fixtures across every byte boundary and discards a partial EOF', async () => {
  const bytes = new TextEncoder().encode(fixtures.sse.replay.replaceAll('\n', '\r\n') + fixtures.sse.heartbeat + fixtures.sse.liveRound + fixtures.sse.partialRound);
  const response = new Response(new ReadableStream({ start(controller) {
    for (const byte of bytes) controller.enqueue(Uint8Array.of(byte));
    controller.close();
  } }), { headers: { 'Content-Type': 'text/event-stream' } });
  const events = [];
  for await (const event of readAuditStream(response, fixtures.buyerSnapshot.id)) events.push(event);
  expect(events.map(event => event.cursor)).toEqual([1, 3]);
  expect(events[0]?.payload).toMatchObject({ itemName: 'Café Tools' });
  expect(events[1]?.delivery).toBe('live');
});

it('uses an exclusive follow cursor and keeps the execution request separate', async () => {
  const fetcher = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({ status: 'Negotiating', workRemaining: true })));
  const abort = new AbortController();
  const stream = api.streamRequest('saved', 'buy_example', abort.signal, 5);
  expect(new URL(stream.url).search).toBe('?follow=true&after=5');
  expect(stream.credentials).toBe('omit');
  expect(await api.execute('saved', 'buy_example', abort.signal)).toMatchObject({ workRemaining: true });
  expect(fetcher).toHaveBeenCalledWith('/api/v1/rfqs/saved/execute', expect.objectContaining({
    method: 'POST', headers: { Authorization: 'Bearer buy_example' }, signal: abort.signal,
  }));
});

describe('current buyer wire contract', () => {
  it('fetches health and the public demo catalog without any credential', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(new Response(JSON.stringify({ status: 'ok', database: 'ok', llmMode: 'mock', version: '0.1.0' })))
      .mockResolvedValueOnce(new Response(JSON.stringify([{ key: 'ergonomic-chairs' }])));
    const health = await api.health();
    const demos = await api.demos();
    expect(health.llmMode).toBe('mock');
    expect(health).toMatchObject({ status: 'ok', database: 'ok', llmMode: 'mock', version: '0.1.0' });
    expect(demos).toHaveLength(1);
    expect(demos[0]?.key).toBe('ergonomic-chairs');
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual(['/api/v1/health', '/api/v1/demos']);
    for (const [, options] of fetchMock.mock.calls) {
      expect(options).toMatchObject({ credentials: 'omit' });
      expect(options?.headers).toBeUndefined();
    }
  });

  it('preserves live llmMode and routes buyer and vendor requests to a configured API origin', async () => {
    vi.stubEnv('VITE_API_BASE_URL', ' https://api.example.test/// ');
    vi.resetModules();
    const [{ api: configuredApi }, { vendorApi: configuredVendorApi }] = await Promise.all([
      import('../api/client'),
      import('../api/vendor'),
    ]);
    const fetchMock = vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(new Response(JSON.stringify({ status: 'ok', database: 'ok', llmMode: 'cerebras', version: '0.1.0' })))
      .mockResolvedValueOnce(new Response(JSON.stringify([{ key: 'ergonomic-chairs' }])))
      .mockResolvedValueOnce(new Response(JSON.stringify(fixtures.vendorView)));

    const health = await configuredApi.health();
    const demos = await configuredApi.demos();
    const stream = configuredApi.streamRequest('rfq/1', 'buy_example', undefined, 12);
    const seat = await configuredVendorApi.read(fixtures.vendorView.seatId, 'vnd_example', new AbortController().signal);

    expect(health.llmMode).toBe('cerebras');
    expect(demos).toHaveLength(1);
    expect(seat.seatId).toBe(fixtures.vendorView.seatId);
    expect(fetchMock.mock.calls[0]?.[0]).toBe('https://api.example.test/api/v1/health');
    expect(fetchMock.mock.calls[1]?.[0]).toBe('https://api.example.test/api/v1/demos');
    expect(fetchMock.mock.calls[2]?.[0]).toBe(`https://api.example.test/api/v1/vendor-seats/${fixtures.vendorView.seatId}`);
    expect(stream.url).toBe('https://api.example.test/api/v1/rfqs/rfq%2F1/stream?follow=true&after=12');
    expect(stream.headers.get('Authorization')).toBe('Bearer buy_example');
    expect(new Headers(fetchMock.mock.calls[2]?.[1]?.headers).get('X-Vendor-Seat-Token')).toBe('vnd_example');
  });

  it('uses a fresh 32-byte buyer capability and repeats exact body, token and key on retry', async () => {
    const attempt = createAttempt('/rfqs/demo', { scenarioKey: 'ergonomic-chairs', includeLiveHuman: false });
    const fetcher = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => new Response(JSON.stringify({ id: 'rfq_123', status: 'Draft' }), { status: 201 }));
    const launched = await api.launch(attempt);
    expect(launched.id).toBe('rfq_123');
    expect(await api.launch(attempt)).toEqual(launched);
    expect(attempt.token).toMatch(/^buy_[A-Za-z0-9_-]{43}$/);
    expect(newBuyerToken()).not.toBe(attempt.token);
    const first = fetcher.mock.calls[0]?.[1]; const second = fetcher.mock.calls[1]?.[1];
    expect(first?.body).toBe(attempt.body);
    expect(second?.body).toBe(first?.body);
    expect(first?.headers).toEqual(second?.headers);
    expect(first?.headers).toMatchObject({ Authorization: `Bearer ${attempt.token}`, 'Idempotency-Key': attempt.key });
    expect(String(fetcher.mock.calls[0]?.[0])).not.toContain(attempt.token);
  });

  it('sends separate commercial keys and encodes both resource paths', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => new Response('{}'));
    const signal = new AbortController().signal;
    const decision = { operation: 'decision' as const, key: 'dec-1', body: '{"decision":"REJECT_ALL","expectedVersion":3}' };
    const rerun = { operation: 'rerun' as const, key: 'rerun-1', body: '{"maxUnitPrice":205}' };
    await api.decide('rfq/1', 'buy_example', decision, signal);
    await api.rerun('rfq/1', 'buy_example', rerun, signal);
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual(['/api/v1/rfqs/rfq%2F1/decision', '/api/v1/rfqs/rfq%2F1/rerun']);
    expect(new Headers(fetchMock.mock.calls[0]?.[1]?.headers).get('Idempotency-Key')).toBe('dec-1');
    expect(new Headers(fetchMock.mock.calls[1]?.[1]?.headers).get('Idempotency-Key')).toBe(
      'rerun-1',
    );
    expect(fetchMock.mock.calls.map(([, options]) => [options?.method, options?.body, new Headers(options?.headers).get('Authorization')]))
      .toEqual([['POST', decision.body, 'Bearer buy_example'], ['POST', rerun.body, 'Bearer buy_example']]);
  });

  it('parses structured errors and forms owner-only hydration and F2 fetch requests', async () => {
    const fetcher = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(new Response(JSON.stringify({ error: { code: 'RATE_LIMIT_EXCEEDED', message: 'Too many RFQs', details: { retryAfterSeconds: 60 }, requestId: 'req-1' } }), { status: 429 })).mockResolvedValueOnce(new Response(JSON.stringify({ id: 'saved', status: 'Draft' }), { status: 200 }));
    await expect(api.launch(createAttempt('/rfqs/demo', { scenarioKey: 'ergonomic-chairs' }))).rejects.toMatchObject({ status: 429, body: { code: 'RATE_LIMIT_EXCEEDED' } });
    await api.rfq('saved', 'buy_example');
    expect(fetcher.mock.calls[1]?.[1]?.headers).toMatchObject({ Authorization: 'Bearer buy_example' });
    const stream = api.streamRequest('saved', 'buy_example');
    expect(stream.headers.get('Authorization')).toBe('Bearer buy_example');
    expect(stream.url).not.toContain('buy_example');
  });

  it('extracts Retry-After header or retryAfterSeconds details into ApiClientError.retryAfterMs', async () => {
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(new Response(JSON.stringify({ error: { code: 'RATE_LIMIT_EXCEEDED', message: 'Wait', details: { retryAfterSeconds: 60 }, requestId: 'r1' } }), { status: 429, headers: { 'Retry-After': '14' } }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ error: { code: 'RATE_LIMIT_EXCEEDED', message: 'Wait', details: { retryAfterSeconds: 45 }, requestId: 'r2' } }), { status: 429 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ error: { code: 'IN_FLIGHT', message: 'Busy', details: null, requestId: 'r3' } }), { status: 409, headers: { 'Retry-After': 'invalid' } }));

    await expect(api.execute('rfq-1', 'buy_example')).rejects.toMatchObject({ status: 429, retryAfterMs: 14_000 });
    await expect(api.execute('rfq-1', 'buy_example')).rejects.toMatchObject({ status: 429, retryAfterMs: 45_000 });
    await expect(api.execute('rfq-1', 'buy_example')).rejects.toMatchObject({ status: 409, retryAfterMs: null });
  });
});
