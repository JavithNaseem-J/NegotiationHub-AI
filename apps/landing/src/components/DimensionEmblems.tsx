import { useId } from 'react';

export type EmblemKind = 'price' | 'delivery' | 'payment';

interface DimensionEmblemProps {
  kind: EmblemKind;
  className?: string;
}

/**
 * Oversized modern duotone SVG emblem with a 100% opacity front layer
 * and a 15% opacity tilted backside echo layer.
 */
export function DimensionEmblem({ kind, className = '' }: DimensionEmblemProps) {
  const uid = useId().replace(/:/g, '');

  if (kind === 'price') {
    return (
      <svg
        viewBox="0 0 140 140"
        fill="none"
        className={className}
        aria-hidden="true"
      >
        <defs>
          <radialGradient id={`${uid}-glow`} cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="#22d3ee" stopOpacity="0.28" />
            <stop offset="100%" stopColor="#22d3ee" stopOpacity="0" />
          </radialGradient>
          <linearGradient id={`${uid}-stroke`} x1="22" y1="22" x2="116" y2="116" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#a5f3fc" />
            <stop offset="100%" stopColor="#0ea5e9" />
          </linearGradient>
          <linearGradient id={`${uid}-glass`} x1="26" y1="26" x2="112" y2="112" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#22d3ee" stopOpacity="0.24" />
            <stop offset="100%" stopColor="#0284c7" stopOpacity="0.06" />
          </linearGradient>
        </defs>

        <circle cx="70" cy="70" r="64" fill={`url(#${uid}-glow)`} />

        {/* Backside echo layer at 15% opacity */}
        <g opacity="0.15" transform="rotate(-7 70 70) translate(-5 -4)">
          <rect x="28" y="30" width="84" height="78" rx="20" fill="#22d3ee" fillOpacity="0.3" stroke="#a5f3fc" strokeWidth="2" />
          <path d="M42 80l17-18 12 10 22-24" stroke="#a5f3fc" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round" />
        </g>

        {/* Crisp front layer at 100% opacity */}
        <g opacity="1">
          <rect x="28" y="30" width="84" height="78" rx="20" fill={`url(#${uid}-glass)`} stroke={`url(#${uid}-stroke)`} strokeWidth="2.2" />
          <path d="M42 80l17-18 12 10 22-24" stroke={`url(#${uid}-stroke)`} strokeWidth="3.4" strokeLinecap="round" strokeLinejoin="round" />
          <path d="M80 48h13v13" stroke={`url(#${uid}-stroke)`} strokeWidth="3.4" strokeLinecap="round" strokeLinejoin="round" />
          <circle cx="93" cy="48" r="6" fill="#0b1826" stroke="#a5f3fc" strokeWidth="2" />
        </g>
      </svg>
    );
  }

  if (kind === 'delivery') {
    return (
      <svg
        viewBox="0 0 140 140"
        fill="none"
        className={className}
        aria-hidden="true"
      >
        <defs>
          <radialGradient id={`${uid}-glow`} cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="#34d399" stopOpacity="0.28" />
            <stop offset="100%" stopColor="#34d399" stopOpacity="0" />
          </radialGradient>
          <linearGradient id={`${uid}-stroke`} x1="20" y1="30" x2="120" y2="108" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#a7f3d0" />
            <stop offset="100%" stopColor="#10b981" />
          </linearGradient>
          <linearGradient id={`${uid}-glass`} x1="24" y1="36" x2="112" y2="98" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#34d399" stopOpacity="0.24" />
            <stop offset="100%" stopColor="#059669" stopOpacity="0.06" />
          </linearGradient>
        </defs>

        <circle cx="70" cy="70" r="64" fill={`url(#${uid}-glow)`} />

        {/* Backside echo layer at 15% opacity */}
        <g opacity="0.15" transform="rotate(-7 70 70) translate(-6 -5)">
          <rect x="28" y="38" width="52" height="46" rx="12" fill="#34d399" fillOpacity="0.3" stroke="#a7f3d0" strokeWidth="2" />
          <path d="M80 52h17l14 15v17H80V52Z" fill="#34d399" fillOpacity="0.3" stroke="#a7f3d0" strokeWidth="2" strokeLinejoin="round" />
          <circle cx="48" cy="91" r="7.5" stroke="#a7f3d0" strokeWidth="2.2" />
          <circle cx="96" cy="91" r="7.5" stroke="#a7f3d0" strokeWidth="2.2" />
        </g>

        {/* Crisp front layer at 100% opacity */}
        <g opacity="1">
          <path d="M16 50h16M12 62h22M18 74h12" stroke="#34d399" strokeOpacity="0.55" strokeWidth="2.2" strokeLinecap="round" />
          <rect x="30" y="40" width="50" height="46" rx="12" fill={`url(#${uid}-glass)`} stroke={`url(#${uid}-stroke)`} strokeWidth="2.2" />
          <path d="M80 54h17l14 15v17H80V54Z" fill={`url(#${uid}-glass)`} stroke={`url(#${uid}-stroke)`} strokeWidth="2.2" strokeLinejoin="round" />
          <path d="M47 55v12l8 4.5" stroke={`url(#${uid}-stroke)`} strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
          <circle cx="49" cy="92" r="7.5" fill="#071217" stroke={`url(#${uid}-stroke)`} strokeWidth="2.4" />
          <circle cx="96" cy="92" r="7.5" fill="#071217" stroke={`url(#${uid}-stroke)`} strokeWidth="2.4" />
        </g>
      </svg>
    );
  }

  return (
    <svg
      viewBox="0 0 140 140"
      fill="none"
      className={className}
      aria-hidden="true"
    >
      <defs>
        <radialGradient id={`${uid}-glow`} cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="#ffcf87" stopOpacity="0.28" />
          <stop offset="100%" stopColor="#f59e0b" stopOpacity="0" />
        </radialGradient>
        <linearGradient id={`${uid}-stroke`} x1="20" y1="28" x2="118" y2="110" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#fef08a" />
          <stop offset="100%" stopColor="#f59e0b" />
        </linearGradient>
        <linearGradient id={`${uid}-glass`} x1="24" y1="36" x2="112" y2="100" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#ffcf87" stopOpacity="0.24" />
          <stop offset="100%" stopColor="#d97706" stopOpacity="0.06" />
        </linearGradient>
      </defs>

      <circle cx="70" cy="70" r="64" fill={`url(#${uid}-glow)`} />

      {/* Backside echo layer at 15% opacity */}
      <g opacity="0.15" transform="rotate(-7 70 70) translate(-5 -5)">
        <rect x="26" y="38" width="86" height="56" rx="14" fill="#ffcf87" fillOpacity="0.3" stroke="#fef08a" strokeWidth="2" />
        <path d="M26 56h86" stroke="#fef08a" strokeWidth="2" />
      </g>

      {/* Crisp front layer at 100% opacity */}
      <g opacity="1">
        <rect x="24" y="42" width="88" height="58" rx="14" fill={`url(#${uid}-glass)`} stroke={`url(#${uid}-stroke)`} strokeWidth="2.2" />
        <path d="M24 60h88" stroke={`url(#${uid}-stroke)`} strokeWidth="2.2" />
        <rect x="37" y="71" width="18" height="13" rx="3.5" stroke={`url(#${uid}-stroke)`} strokeWidth="2" />
        <circle cx="96" cy="91" r="14" fill="#0d141f" stroke={`url(#${uid}-stroke)`} strokeWidth="2.2" />
        <path d="M90 91l4 4 7.5-8" stroke={`url(#${uid}-stroke)`} strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" />
      </g>
    </svg>
  );
}
