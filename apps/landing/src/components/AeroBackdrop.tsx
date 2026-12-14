import { Component, lazy, Suspense, useEffect, useState, type ReactNode } from 'react';

const AeroShards = lazy(() => import('./AeroShards'));

class BackdropErrorBoundary extends Component<
  { children: ReactNode; onError: () => void },
  { failed: boolean }
> {
  state = { failed: false };

  static getDerivedStateFromError() { return { failed: true }; }

  componentDidCatch() { this.props.onError(); }

  render() { return this.state.failed ? null : this.props.children; }
}

export interface AeroBackdropProps {
  className: string;
  paused: boolean;
  count?: number;
  intro?: boolean;
  holdToGather?: boolean;
  speed?: number;
  glow?: number;
  grain?: number;
  vignette?: number;
  parallax?: number;
  onReady?: () => void;
}

/** Lazy WebGPU Glacier field with static fallback when WebGPU is unavailable or errors. */
export function AeroBackdrop({
  className,
  paused,
  count = 1300,
  intro = true,
  holdToGather = true,
  speed = 1,
  glow = 0.35,
  grain = 0.06,
  vignette = 0.3,
  parallax = 0.5,
  onReady,
}: AeroBackdropProps) {
  const [failed, setFailed] = useState(
    () => count === 0 || typeof navigator === 'undefined' || !('gpu' in navigator),
  );

  useEffect(() => {
    if (failed) {
      onReady?.();
    }
  }, [failed, onReady]);

  return (
    <div className={className} data-fallback={failed ? 'true' : undefined} aria-hidden="true">
      {!failed && (
        <BackdropErrorBoundary onError={() => setFailed(true)}>
        <Suspense fallback={null}>
          <AeroShards
            shardColor="#9cc9ff"
            accentColor="#38bdf8"
            backgroundColor="transparent"
            placement="full"
            material="glass"
            markers="plus"
            count={count}
            depthOfField={0.75}
            vignette={vignette}
            mouseInteraction
            pulseOnClick
            holdToGather={holdToGather}
            lightMode={false}
            shardSize={1}
            spread={1}
            twist={1}
            billow={1}
            speed={speed}
            scale={1}
            glow={glow}
            grain={grain}
            intro={intro}
            mouseStrength={0.6}
            parallax={parallax}
            paused={paused}
            onReady={onReady}
            onError={() => setFailed(true)}
          />
        </Suspense>
        </BackdropErrorBoundary>
      )}
    </div>
  );
}
