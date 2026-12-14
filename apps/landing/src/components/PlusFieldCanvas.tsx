import { useEffect, useRef } from 'react';

interface PlusFieldCanvasProps {
  paused: boolean;
  onReady?: () => void;
}

interface PlusParticle {
  x: number;
  y: number;
  size: number;
  baseAlpha: number;
  phase: number;
  speed: number;
  depth: number;
  cyan: boolean;
}

const PARTICLE_COUNT = 54;

function createParticles(seed: number): PlusParticle[] {
  let state = seed >>> 0;
  const next = () => {
    state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
    return state / 4294967296;
  };
  return Array.from({ length: PARTICLE_COUNT }, () => ({
    x: next(),
    y: next(),
    size: 4 + next() * 5,
    baseAlpha: 0.14 + next() * 0.28,
    phase: next() * Math.PI * 2,
    speed: 0.45 + next() * 0.75,
    depth: 0.18 + next() * 0.65,
    cyan: next() > 0.42,
  }));
}

/** Lightweight 2D canvas drawing the ambient floating "+" grid without a second WebGPU bloom device. */
export function PlusFieldCanvas({ paused, onReady }: PlusFieldCanvasProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const pausedRef = useRef(paused);
  const onReadyRef = useRef(onReady);

  useEffect(() => {
    pausedRef.current = paused;
  }, [paused]);

  useEffect(() => {
    onReadyRef.current = onReady;
  }, [onReady]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) {
      onReadyRef.current?.();
      return;
    }

    const particles = createParticles(2026);
    let width = 0;
    let height = 0;
    let dpr = 1;
    let raf = 0;
    let visible = true;
    let clock = 0;
    let lastTime = 0;
    let notified = false;

    const resize = () => {
      const rect = canvas.getBoundingClientRect();
      dpr = Math.min(window.devicePixelRatio || 1, 1.5);
      width = Math.max(1, Math.round(rect.width));
      height = Math.max(1, Math.round(rect.height));
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
    };

    const drawFrame = (time: number) => {
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, width, height);
      const scrollShift = (window.scrollY || 0) * 0.18;
      ctx.lineCap = 'round';
      ctx.lineWidth = 1.35;

      for (const p of particles) {
        const twinkle = 0.55 + 0.45 * Math.sin(time * p.speed + p.phase);
        const alpha = p.baseAlpha * twinkle;
        const px = p.x * width;
        const rawY = p.y * height - scrollShift * p.depth;
        const py = ((rawY % height) + height) % height;
        const half = p.size * 0.5;

        ctx.strokeStyle = p.cyan
          ? `rgba(56, 189, 248, ${alpha.toFixed(3)})`
          : `rgba(156, 201, 255, ${(alpha * 0.8).toFixed(3)})`;
        ctx.beginPath();
        ctx.moveTo(px - half, py);
        ctx.lineTo(px + half, py);
        ctx.moveTo(px, py - half);
        ctx.lineTo(px, py + half);
        ctx.stroke();
      }
    };

    const reducedMotion =
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    const renderOnce = () => {
      drawFrame(clock);
      if (!notified) {
        notified = true;
        onReadyRef.current?.();
      }
    };

    const tick = (now: number) => {
      raf = requestAnimationFrame(tick);
      if (!visible || document.hidden || pausedRef.current || reducedMotion) {
        lastTime = now;
        return;
      }
      const dt = lastTime ? Math.min((now - lastTime) / 1000, 0.05) : 0;
      lastTime = now;
      clock += dt;
      drawFrame(clock);
      if (!notified) {
        notified = true;
        onReadyRef.current?.();
      }
    };

    resize();
    renderOnce();

    const ro = new ResizeObserver(() => {
      resize();
      renderOnce();
    });
    ro.observe(canvas);

    const io = new IntersectionObserver((entries) => {
      visible = entries.some((entry) => entry.isIntersecting);
    });
    io.observe(canvas);

    if (!reducedMotion) {
      raf = requestAnimationFrame(tick);
    }

    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
      io.disconnect();
    };
  }, []);

  return (
    <canvas
      ref={canvasRef}
      className="plus-field-canvas"
      aria-hidden="true"
      style={{ position: 'absolute', inset: 0, width: '100%', height: '100%', display: 'block', pointerEvents: 'none' }}
    />
  );
}
