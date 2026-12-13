export type PaymentTerm = 'NET_60' | 'NET_45' | 'NET_30' | 'NET_15' | 'UPFRONT';
export type ScoringPreset = 'BALANCED' | 'LOWEST_COST' | 'FASTEST_DELIVERY' | 'CUSTOM';

export interface HealthResponse {
  status: 'ok' | 'degraded';
  database: 'ok' | 'degraded';
  llmMode: 'mock' | 'cerebras' | null;
  version?: string;
}

export interface DemoVendor {
  vendorKey: string;
  vendorName: string;
  style: string;
  openingUnitPrice: number;
  typicalDeliveryDays: number;
  preferredPaymentTerms: PaymentTerm;
}

export interface DemoScenario {
  key: string;
  title: string;
  itemName: string;
  quantity: number;
  targetUnitPrice: number;
  maxUnitPrice: number;
  maxDeliveryDays: number;
  preferredPaymentTerm: PaymentTerm;
  allowedPaymentTerms: PaymentTerm[];
  defaultPreset: Exclude<ScoringPreset, 'CUSTOM'>;
  vendors: DemoVendor[];
}

export interface VendorInput {
  vendorKey: string;
  vendorName: string;
  mode: 'AI' | 'LIVE_HUMAN';
}

export interface CreateRfqRequest {
  itemName: string;
  quantity: number;
  targetUnitPrice: number;
  maxUnitPrice: number;
  maxDeliveryDays: number;
  preferredPaymentTerm: PaymentTerm;
  allowedPaymentTerms: PaymentTerm[];
  scoringPreset: ScoringPreset;
  customWeights: { price: number; delivery: number; payment: number } | null;
  vendors: VendorInput[];
}

export interface LaunchReceipt {
  id: string;
  status: 'Draft';
  parentRfqId: string | null;
  itemName: string;
  maxUnitPrice: number;
  liveSeatThreadId: string | null;
  liveSeatInviteVersion: number | null;
}

export interface TokenUsageSummary {
  promptTokens: number;
  completionTokens: number;
  totalTokens: number;
}

export interface RfqSnapshot extends Omit<LaunchReceipt, 'status'> {
  inferenceMode?: 'mock' | 'cerebras' | 'mixed' | null;
  tokenUsage?: TokenUsageSummary | null;
  scenarioKey: string | null;
  quantity: number;
  targetUnitPrice: number;
  maxDeliveryDays: number;
  preferredPaymentTerm: PaymentTerm;
  allowedPaymentTerms: PaymentTerm[];
  scoringPreset: ScoringPreset;
  weightPrice: number;
  weightDelivery: number;
  weightPayment: number;
  status: RfqStatus;
  version: number;
  lastEventCursor: number;
  updatedAt: string;
  finalizedAt: string | null;
  winningThreadId: string | null;
  decisionReason: string | null;
  threads: SupplierThread[];
  events: AuditEvent[];
  rounds: RecordedRound[];
  rankedOffers: RankedOffer[];
  closestRejectedOffers: RejectedOffer[];
}

export interface RecordedTerms {
  roundId: string;
  roundNumber: number;
  unitPrice: number;
  deliveryDays: number;
  paymentTerms: PaymentTerm;
}

export interface ScoredTerms extends RecordedTerms {
  utilityScore: number;
  guardrailStatus: string;
}

export interface RankedOffer {
  rank: number;
  threadId: string;
  vendorName: string;
  unitPrice: number;
  deliveryDays: number;
  paymentTerms: PaymentTerm;
  priceScore: number;
  deliveryScore: number;
  paymentScore: number;
  compositeScore: number;
  comparison: {
    roundOne: ScoredTerms | null;
    finalOffer: ScoredTerms;
    unitPriceSavings: number | null;
    utilityImprovementPoints: number | null;
  };
}

export type CommercialViolation =
  | { code: 'EXCEEDS_MAX_BUDGET' | 'EXCEEDS_MAX_DELIVERY'; actual: number; maximum: number; excess: number }
  | { code: 'DISALLOWED_PAYMENT_TERMS'; actual: PaymentTerm; allowed: PaymentTerm[] };

export interface RejectedOffer extends RecordedTerms {
  threadId: string;
  vendorName: string;
  violations: CommercialViolation[];
}

export type DecisionAction = 'APPROVE_RECOMMENDED' | 'SWITCH_AND_APPROVE' | 'REJECT_ALL';
export type DecisionRequest = { expectedVersion: number; reason: string | null } & (
  | { decision: 'APPROVE_RECOMMENDED' | 'REJECT_ALL'; selectedThreadId?: never }
  | { decision: 'SWITCH_AND_APPROVE'; selectedThreadId: string }
);
export interface RerunRequest {
  targetUnitPrice?: number;
  maxUnitPrice?: number;
  maxDeliveryDays?: number;
  scoringPreset?: ScoringPreset;
  customWeights?: { price: number; delivery: number; payment: number };
}

export type RfqStatus = 'Draft' | 'Negotiating' | 'PendingApproval' | 'Approved' | 'Rejected' | 'NoDeal' | 'Failed' | 'Cancelled';

export interface SupplierThread {
  id: string;
  vendorName: string;
  mode: 'AI' | 'LIVE_HUMAN';
  status: string;
  currentRound: number;
  turnDeadlineAt: string | null;
}

export interface RoundPayload {
  actor: 'BUYER_AI' | 'VENDOR_AI' | 'HUMAN_VENDOR' | 'SYSTEM';
  action: 'ACCEPT' | 'COUNTER_OFFER' | 'OFFER' | 'WALK_AWAY' | 'BLOCKED' | 'TIMEOUT';
  roundNumber: number;
  unitPrice: number | null;
  deliveryDays: number | null;
  paymentTerms: PaymentTerm | null;
  guardrailStatus: string;
  guardrailViolations: string[];
  retryUsed: boolean;
  message: string;
}

export interface RecordedRound extends RoundPayload {
  id: string;
  threadId: string;
  createdAt: string;
}

export interface AuditEvent {
  eventId: number;
  cursor: number;
  rfqId: string;
  threadId: string | null;
  createdAt: string;
  eventType: string;
  payload: Record<string, unknown>;
}

export interface StreamEvent extends AuditEvent {
  delivery: 'replay' | 'live';
}

export interface ApiErrorBody {
  code: string;
  message: string;
  details: unknown;
  requestId: string | null;
}
