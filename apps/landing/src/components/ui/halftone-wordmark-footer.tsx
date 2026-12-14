"use client";

import { useEffect, useRef, type CSSProperties } from 'react';
import '@/styles/halftone-wordmark-footer.css';

interface HalftonePalette {
  background: string;
  ink: string;
  warm: string;
}

type HalftonePreset = 'night' | 'paper' | 'ember' | 'cobalt';

export interface FooterColumn {
  title: string;
  links: { label: string; href: string }[];
}

export interface HalftoneWordmarkFooterProps {
  wordmark: string;
  label?: string;
  meta?: string;
  columns?: FooterColumn[];
  backToTop?: boolean;
  onBackToTop?: () => void;
  preset?: HalftonePreset;
  palette?: Partial<HalftonePalette>;
  dotGap?: number;
  radius?: number;
  crop?: number;
  grain?: number;
  interactive?: boolean;
  fontFamily?: string;
  fontWeight?: number;
  monoFamily?: string;
  height?: string;
  className?: string;
}

const presets: Record<HalftonePreset, HalftonePalette> = {
  night: { background: '#0c0c0b', ink: '#e9e4da', warm: '#e9762b' },
  paper: { background: '#efebe3', ink: '#17150f', warm: '#c2361c' },
  ember: { background: '#160a06', ink: '#f2c48c', warm: '#ff5a1f' },
  cobalt: { background: '#0d1b4d', ink: '#dfe7ff', warm: '#ffcd3c' },
};

interface Point {
  x: number;
  y: number;
}

interface Dot extends Point {
  homeX: number;
  homeY: number;
  vx: number;
  vy: number;
  size: number;
}

function hexChannels(hex: string) {
  const value = hex.replace(/^#/, '');
  const full = value.length === 3 ? value.split('').map(char => char + char).join('') : value;
  return [0, 2, 4].map(offset => Number.parseInt(full.slice(offset, offset + 2), 16));
}

function grainPattern(ctx: CanvasRenderingContext2D) {
  const tile = document.createElement('canvas');
  tile.width = tile.height = 256;
  const tileContext = tile.getContext('2d');
  if (!tileContext) return null;

  const noise = tileContext.createImageData(256, 256);
  for (let offset = 0; offset < noise.data.length; offset += 4) {
    const shade = Math.random() * 255;
    noise.data[offset] = shade;
    noise.data[offset + 1] = shade;
    noise.data[offset + 2] = shade;
    noise.data[offset + 3] = Math.random() < 0.5 ? 0 : 255;
  }
  tileContext.putImageData(noise, 0, 0);
  return ctx.createPattern(tile, 'repeat');
}

export default function HalftoneWordmarkFooter({
  wordmark, label, meta, columns = [], backToTop = true, onBackToTop,
  preset = 'night', palette, dotGap = 6, radius = 80, crop = 0.2, grain = 0.5,
  interactive = true, fontFamily = 'Inter, system-ui, sans-serif', fontWeight = 800,
  monoFamily = 'ui-monospace, monospace', height, className,
}: HalftoneWordmarkFooterProps) {
  const rootRef = useRef<HTMLElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const { background, ink, warm } = { ...presets[preset], ...palette };
  const hasTopContent = Boolean(label || meta || columns.length);
  const wordmarkOnly = !hasTopContent && !backToTop;

  useEffect(() => {
    const root = rootRef.current;
    const canvas = canvasRef.current;
    if (!root || !canvas || typeof ResizeObserver !== 'function') return;

    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    const base = hexChannels(ink);
    const glow = hexChannels(warm);
    let texture: CanvasPattern | null | undefined;
    let dots: Dot[] = [];
    let pointer: Point | null = null;
    let ring: (Point & { start: number }) | null = null;
    let width = 0;
    let height = 0;
    let dpr = 1;
    let frame = 0;
    let near = false;
    let dirty = true;
    let disposed = false;

    function layout() {
      if (!canvas) return;
      width = Math.round(canvas.clientWidth);
      height = Math.round(canvas.clientHeight);
      if (!width || !height) return;

      dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      if (texture === undefined) texture = ctx && grain > 0 ? grainPattern(ctx) : null;

      const mask = document.createElement('canvas');
      mask.width = width;
      mask.height = height;
      const source = mask.getContext('2d', { willReadFrequently: true });
      if (!source) return;
      source.font = fontWeight + ' 100px ' + fontFamily;
      const measured = source.measureText(wordmark).width;
      if (measured <= 0) return;
      const fit = Math.min((width * 0.98 / measured) * 100, height * (wordmarkOnly ? 1.15 : 0.47));
      source.font = fontWeight + ' ' + fit + 'px ' + fontFamily;
      const box = source.measureText(wordmark);
      const cap = box.actualBoundingBoxAscent || fit * 0.72;
      const baseline = height + cap * Math.max(0, Math.min(0.6, crop));
      source.fillText(wordmark, (width - box.width) / 2, baseline);

      const gap = Math.max(3, Math.min(dotGap, width / 125));
      const top = Math.max(0, Math.floor((baseline - cap) / gap) * gap);
      const alpha = source.getImageData(0, 0, width, height).data;
      dots = [];
      for (let cellY = top; cellY < height; cellY += gap) {
        for (let cellX = 0; cellX < width; cellX += gap) {
          let coverage = 0;
          for (let row = 0; row < 3; row += 1) {
            const y = Math.min(height - 1, Math.floor(cellY + ((row + 0.5) * gap) / 3));
            for (let col = 0; col < 3; col += 1) {
              const x = Math.min(width - 1, Math.floor(cellX + ((col + 0.5) * gap) / 3));
              coverage += alpha[(y * width + x) * 4 + 3] ?? 0;
            }
          }
          coverage /= 9 * 255;
          if (coverage < 0.06) continue;
          const x = cellX + gap / 2;
          const y = cellY + gap / 2;
          dots.push({ x, y, homeX: x, homeY: y, vx: 0, vy: 0, size: Math.sqrt(coverage) * gap * 0.56 });
        }
      }
    }

    function draw(now: number) {
      if (!ctx || !root) return false;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.fillStyle = background;
      ctx.fillRect(0, 0, width, height);

      const canMove = interactive && !motion.matches;
      const ringAge = ring ? now - ring.start : Infinity;
      if (ringAge >= 900) ring = null;
      let moving = false;

      for (const dot of dots) {
        if (canMove) {
          if (ring) {
            const dx = dot.homeX - ring.x;
            const dy = dot.homeY - ring.y;
            const distance = Math.hypot(dx, dy) || 0.001;
            const band = Math.max(0, 1 - Math.abs(distance - ringAge * 0.9) / 26);
            const force = band * 3.2 * (1 - ringAge / 900);
            dot.vx += (dx / distance) * force;
            dot.vy += (dy / distance) * force;
          }
          if (pointer && radius > 0) {
            const dx = dot.x - pointer.x;
            const dy = dot.y - pointer.y;
            const distance = Math.hypot(dx, dy) || 0.001;
            if (distance < radius) {
              const force = (1 - distance / radius) * 2.6;
              dot.vx += (dx / distance) * force;
              dot.vy += (dy / distance) * force;
            }
          }
          dot.vx = (dot.vx + (dot.homeX - dot.x) * 0.05) * 0.84;
          dot.vy = (dot.vy + (dot.homeY - dot.y) * 0.05) * 0.84;
          dot.x += dot.vx;
          dot.y += dot.vy;
          if (Math.abs(dot.vx) + Math.abs(dot.vy) > 0.02 || Math.abs(dot.x - dot.homeX) + Math.abs(dot.y - dot.homeY) > 0.05) {
            moving = true;
          } else {
            dot.x = dot.homeX;
            dot.y = dot.homeY;
            dot.vx = dot.vy = 0;
          }
        }
        const warmth = Math.min(1, Math.hypot(dot.x - dot.homeX, dot.y - dot.homeY) / 28);
        ctx.fillStyle = warmth > 0.02
          ? 'rgb(' + base.map((channel, index) => Math.round(channel + ((glow[index] ?? channel) - channel) * warmth)).join(',') + ')'
          : ink;
        ctx.beginPath();
        ctx.arc(dot.x, dot.y, dot.size, 0, Math.PI * 2);
        ctx.fill();
      }

      if (texture) {
        ctx.globalAlpha = Math.min(1, grain) * 0.09;
        ctx.globalCompositeOperation = 'overlay';
        ctx.fillStyle = texture;
        ctx.fillRect(0, 0, width, height);
        ctx.globalAlpha = 1;
        ctx.globalCompositeOperation = 'source-over';
      }
      if (dots.length) root.dataset.hwfReady = '';
      return canMove && (moving || ring !== null);
    }

    function wake() {
      if (!near || frame) return;
      frame = requestAnimationFrame(now => {
        frame = 0;
        if (dirty) {
          layout();
          dirty = false;
        }
        if (draw(now)) wake();
      });
    }

    function invalidate() {
      dirty = true;
      wake();
    }

    function position(event: PointerEvent) {
      const bounds = canvas!.getBoundingClientRect();
      return { x: event.clientX - bounds.left, y: event.clientY - bounds.top };
    }

    function onMove(event: PointerEvent) {
      if (!interactive || motion.matches || event.pointerType === 'touch') return;
      pointer = position(event);
      wake();
    }

    function onLeave() {
      pointer = null;
      wake();
    }

    function onDown(event: PointerEvent) {
      if (!interactive || motion.matches || (event.target instanceof Element && event.target.closest('a, button'))) return;
      ring = { ...position(event), start: performance.now() };
      wake();
    }

    function onMotionChange() {
      pointer = ring = null;
      invalidate();
    }

    const resize = new ResizeObserver(invalidate);
    resize.observe(root);
    const visibility = new IntersectionObserver(([entry]) => {
      near = Boolean(entry?.isIntersecting);
      if (near) {
        wake();
      } else {
        pointer = ring = null;
        dirty = true;
        cancelAnimationFrame(frame);
        frame = 0;
      }
    }, { rootMargin: '180px' });
    visibility.observe(root);
    document.fonts?.ready.then(() => {
      if (!disposed) invalidate();
    });
    motion.addEventListener('change', onMotionChange);
    root.addEventListener('pointermove', onMove);
    root.addEventListener('pointerleave', onLeave);
    root.addEventListener('pointerdown', onDown);

    return () => {
      disposed = true;
      cancelAnimationFrame(frame);
      visibility.disconnect();
      resize.disconnect();
      motion.removeEventListener('change', onMotionChange);
      root.removeEventListener('pointermove', onMove);
      root.removeEventListener('pointerleave', onLeave);
      root.removeEventListener('pointerdown', onDown);
      delete root.dataset.hwfReady;
    };
  }, [wordmark, wordmarkOnly, background, ink, warm, dotGap, radius, crop, grain, interactive, fontFamily, fontWeight]);

  function scrollToTop() {
    if (onBackToTop) {
      onBackToTop();
      return;
    }
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    window.scrollTo({ top: 0, behavior: reduced ? 'instant' : 'smooth' });
  }

  return (
    <footer
      ref={rootRef}
      className={['hwf-root', wordmarkOnly && 'hwf-root--wordmark-only', className].filter(Boolean).join(' ')}
      aria-label={wordmarkOnly ? wordmark : undefined}
      style={{
        minHeight: height,
        '--hwf-bg': background,
        '--hwf-ink': ink,
        '--hwf-display': fontFamily,
        '--hwf-weight': fontWeight,
        '--hwf-mono': monoFamily,
      } as CSSProperties}
    >
      <canvas className="hwf-canvas" ref={canvasRef} aria-hidden="true" />
      <div className="hwf-wordmark" aria-hidden="true">{wordmark}</div>
      {hasTopContent && (
        <div className="hwf-top">
          <div className="hwf-brand">
            {label && <strong>{label}</strong>}
            {meta && <p>{meta}</p>}
          </div>
          {columns.map(column => (
            <nav className="hwf-col" key={column.title} aria-label={'Footer ' + column.title}>
              <h2>{column.title}</h2>
              <ul>
                {column.links.map(link => <li key={link.href}><a href={link.href}>{link.label}</a></li>)}
              </ul>
            </nav>
          ))}
        </div>
      )}
      {backToTop && (
        <div className="hwf-rule">
          <button type="button" className="hwf-up" onClick={scrollToTop}>
            Back to top <span aria-hidden="true">↑</span>
          </button>
        </div>
      )}
    </footer>
  );
}
