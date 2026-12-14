import { useEffect, useRef, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes } from 'react';

import type { TokenUsageSummary } from '../api/types';

export function Button({ variant = 'primary', className = '', ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: 'primary' | 'secondary' | 'quiet' | 'danger' }) {
  return <button className={`button button-${variant} ${className}`} {...props} />;
}

export function Card({ children, className = '' }: { children: ReactNode; className?: string }) {
  return <section className={`card ${className}`}>{children}</section>;
}

export function StatusPill({ children, tone = 'neutral', status }: { children: ReactNode; tone?: 'neutral' | 'positive' | 'attention' | 'negative'; status?: string }) {
  const statusSlug = status?.replace(/([a-z])([A-Z])/g, '$1-$2').replaceAll('_', '-').toLowerCase();
  return <span className={`status-pill status-${tone}`} data-status={statusSlug}>{children}</span>;
}

export function InferenceNotice({ mode, hasLiveSupplier, tokenUsage }: { mode: 'mock' | 'cerebras' | 'mixed' | null | undefined; hasLiveSupplier: boolean; tokenUsage?: TokenUsageSummary | null }) {
  const parts = [
    mode === 'mock' ? 'Mock inference' : mode === 'cerebras' ? 'Live AI'
      : mode === 'mixed' ? 'Mixed inference' : 'Inference mode unknown',
  ];
  if (hasLiveSupplier) parts.push('Live partner seat');
  if (tokenUsage && tokenUsage.totalTokens > 0) parts.push(`${tokenUsage.totalTokens.toLocaleString()} tokens`);
  return <p className="inference-notice">{parts.join(' · ')}</p>;
}

export function SelectControl(props: SelectHTMLAttributes<HTMLSelectElement>) {
  return <span className="select-control">
    <select {...props} />
    <svg viewBox="0 0 20 20" fill="none" aria-hidden="true">
      <path d="m5.5 8 4.5 4.5L14.5 8" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  </span>;
}

export function RfqIdentifier({ id }: { id: string }) {
  if (id.length <= 12) return <p className="mono rfq-id">{id}</p>;
  return <details className="mono rfq-id">
    <summary aria-label={`RFQ ${id.slice(0, 8)}. Show full identifier`}>RFQ {id.slice(0, 8)}</summary>
    <code>{id}</code>
  </details>;
}

export function Field({ label, id, error, hint, ...props }: InputHTMLAttributes<HTMLInputElement> & { label: string; id: string; error?: string; hint?: string }) {
  return <div className="field">
    <label htmlFor={id}>{label}</label>
    <input id={id} aria-invalid={Boolean(error)} aria-describedby={error ? `${id}-error` : hint ? `${id}-hint` : undefined} {...props} />
    {error && <span className="field-error" id={`${id}-error`}>{error}</span>}
    {!error && hint && <span className="field-hint" id={`${id}-hint`}>{hint}</span>}
  </div>;
}

export function ConfirmDialog({ open, title, children, onCancel, onConfirm, confirmLabel = 'Leave request' }: {
  open: boolean; title: string; children: ReactNode; onCancel: () => void; onConfirm: () => void; confirmLabel?: string;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) { if (typeof dialog.showModal === 'function') dialog.showModal(); else dialog.setAttribute('open', ''); }
    else if (!open && dialog.open) { if (typeof dialog.close === 'function') dialog.close(); else dialog.removeAttribute('open'); }
  }, [open]);
  return <dialog ref={ref} onClose={onCancel} onCancel={onCancel} aria-labelledby="confirm-title">
    <h2 id="confirm-title">{title}</h2><p>{children}</p>
    <div className="inline-actions"><Button variant="secondary" onClick={onCancel} autoFocus>Keep editing</Button><Button onClick={onConfirm}>{confirmLabel}</Button></div>
  </dialog>;
}
