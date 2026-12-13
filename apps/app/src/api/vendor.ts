import { expectSuccess } from './client';
import type { PaymentTerm } from './types';

export const seatLocator = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
export const vendorCapability = /^vnd_[A-Za-z0-9_-]{43}$/;
export const paymentTerms: PaymentTerm[] = ['NET_60', 'NET_45', 'NET_30', 'NET_15', 'UPFRONT'];
const prefix = `${(import.meta.env.VITE_API_BASE_URL ?? '').trim().replace(/\/+$/, '')}/api/v1/vendor-seats`;

export interface PublishedTerms {
  unitPrice: number;
  deliveryDays: number;
  paymentTerms: PaymentTerm;
}

export interface VendorSeat {
  seatId: string;
  vendorName: string;
  itemName: string;
  quantity: number;
  status: 'Active' | 'WaitingHuman' | 'ProcessingHuman' | 'Converged' | 'MaxRoundsReached'
    | 'WalkedAway' | 'TimedOut' | 'Cancelled' | 'InvalidOrBlocked' | 'Error';
  round: number;
  turnRef: string | null;
  turnDeadlineAt: string | null;
  buyerOffer: PublishedTerms | null;
  transcript: {
    round: number;
    actor: 'BUYER' | 'VENDOR' | 'SYSTEM';
    action: 'COUNTER_OFFER' | 'ACCEPT' | 'OFFER' | 'WALK_AWAY' | 'TIMEOUT' | 'UNAVAILABLE';
    offer: PublishedTerms | null;
    message: string;
    outcome: 'PUBLISHED' | 'SUBMITTED' | 'NOT_ACCEPTED' | 'CLOSED';
  }[];
}

export type VendorReply = { turnRef: string } & (
  | ({ action: 'OFFER'; message: string } & PublishedTerms)
  | { action: 'WALK_AWAY' }
);
export type ReplyAttempt = { body: string; key: string };

function published(offer: PublishedTerms | null): PublishedTerms | null {
  return offer && { unitPrice: offer.unitPrice, deliveryDays: offer.deliveryDays, paymentTerms: offer.paymentTerms };
}

function project(seat: VendorSeat, id: string): VendorSeat {
  if (seat.seatId !== id || typeof seat.itemName !== 'string' || typeof seat.vendorName !== 'string'
    || !Number.isFinite(seat.quantity) || !Array.isArray(seat.transcript)) throw new Error('Invalid vendor seat response');
  return {
    seatId: seat.seatId,
    vendorName: seat.vendorName,
    itemName: seat.itemName,
    quantity: seat.quantity,
    round: seat.round,
    status: seat.status,
    turnRef: seat.turnRef,
    turnDeadlineAt: seat.turnDeadlineAt,
    buyerOffer: published(seat.buyerOffer),
    transcript: seat.transcript.map(entry => ({
      round: entry.round,
      actor: entry.actor,
      action: entry.action,
      offer: published(entry.offer),
      message: entry.message,
      outcome: entry.outcome,
    })),
  };
}

async function request(id: string, token: string, signal: AbortSignal, attempt?: ReplyAttempt) {
  const response = await expectSuccess(await fetch(`${prefix}/${encodeURIComponent(id)}${attempt ? '/reply' : ''}`, {
    method: attempt ? 'POST' : 'GET',
    body: attempt?.body,
    signal,
    cache: 'no-store',
    credentials: 'omit',
    redirect: 'error',
    headers: {
      'X-Vendor-Seat-Token': token,
      ...(attempt && { 'Idempotency-Key': attempt.key, 'Content-Type': 'application/json' }),
    },
  }));
  return { seat: project(await response.json() as VendorSeat, id), status: response.status };
}

export const vendorApi = {
  read: async (id: string, token: string, signal: AbortSignal) => (await request(id, token, signal)).seat,
  reply: (id: string, token: string, attempt: ReplyAttempt, signal: AbortSignal) => request(id, token, signal, attempt),
};
