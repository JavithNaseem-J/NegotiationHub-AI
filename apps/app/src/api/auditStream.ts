import { expectSuccess } from './client';
import type { AuditEvent, RoundPayload, StreamEvent } from './types';

function record(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

export function roundPayload(event: AuditEvent): RoundPayload | null {
  if (event.eventType !== 'ROUND_RECORDED') return null;
  const p = event.payload;
  if (!['BUYER_AI', 'VENDOR_AI', 'HUMAN_VENDOR', 'SYSTEM'].includes(String(p.actor))
    || !['ACCEPT', 'COUNTER_OFFER', 'OFFER', 'WALK_AWAY', 'BLOCKED', 'TIMEOUT'].includes(String(p.action))
    || !Number.isSafeInteger(p.roundNumber)
    || !(p.unitPrice === null || Number.isFinite(p.unitPrice))
    || !(p.deliveryDays === null || Number.isSafeInteger(p.deliveryDays))
    || !(p.paymentTerms === null || ['NET_60', 'NET_45', 'NET_30', 'NET_15', 'UPFRONT'].includes(String(p.paymentTerms)))
    || typeof p.message !== 'string' || typeof p.retryUsed !== 'boolean'
    || typeof p.guardrailStatus !== 'string' || !Array.isArray(p.guardrailViolations)
    || p.guardrailViolations.some(value => typeof value !== 'string')) return null;
  return p as unknown as RoundPayload;
}

function parseFrame(frame: string, rfqId: string): StreamEvent | null {
  const lines = frame.split(/\r?\n/);
  const fields = (name: string) => lines.filter(line => line.startsWith(`${name}:`))
    .map(line => line.slice(name.length + 1).replace(/^ /, ''));
  if (fields('event')[0] !== 'audit') {
    if (fields('data').length) throw new Error('Unsupported audit frame');
    return null;
  }
  const value: unknown = JSON.parse(fields('data').join('\n'));
  if (!record(value) || value.rfqId !== rfqId || !Number.isSafeInteger(value.eventId)
    || typeof value.cursor !== 'number' || !Number.isSafeInteger(value.cursor) || value.cursor < 1
    || fields('id')[0] !== `v1:${rfqId}:${value.cursor}`
    || !(value.threadId === null || typeof value.threadId === 'string')
    || typeof value.createdAt !== 'string' || !Number.isFinite(Date.parse(value.createdAt))
    || typeof value.eventType !== 'string' || !record(value.payload)
    || (value.delivery !== 'live' && value.delivery !== 'replay')) throw new Error('Invalid audit event');
  const event = value as unknown as StreamEvent;
  if (event.eventType === 'ROUND_RECORDED' && (!event.threadId || !roundPayload(event))) {
    throw new Error('Invalid recorded round');
  }
  return event;
}

export async function* readAuditStream(response: Response, rfqId: string): AsyncGenerator<StreamEvent> {
  await expectSuccess(response);
  if (!response.body || !response.headers.get('content-type')?.startsWith('text/event-stream')) {
    throw new Error('Audit stream unavailable');
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder('utf-8', { fatal: true });
  let buffer = '';
  try {
    while (true) {
      const chunk = await reader.read();
      if (chunk.done) break;
      buffer += decoder.decode(chunk.value, { stream: true });
      let separator = /\r?\n\r?\n/.exec(buffer);
      while (separator) {
        const frame = buffer.slice(0, separator.index);
        buffer = buffer.slice(separator.index + separator[0].length);
        const event = parseFrame(frame, rfqId);
        if (event) yield event;
        separator = /\r?\n\r?\n/.exec(buffer);
      }
      if (buffer.length > 256 * 1024) throw new Error('Unterminated audit frame');
    }
  } finally {
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}
