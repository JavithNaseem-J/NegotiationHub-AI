import { useCallback, useEffect, useRef, useState } from 'react';
import type { MotionState } from '../hooks/useMotionController';
import { ContainerScroll } from '@/components/ui/container-scroll-animation';

export interface ProductShowcaseProps {
  motionState?: MotionState;
}

function clamp(value: number, min: number, max: number): number {
  if (min > max) return (min + max) / 2;
  return Math.min(Math.max(value, min), max);
}

function isElementInViewport(el: HTMLElement): boolean {
  const rect = el.getBoundingClientRect();
  if (rect.height <= 0 || window.innerHeight <= 0) return true;
  const visibleTop = Math.max(rect.top, 0);
  const visibleBottom = Math.min(rect.bottom, window.innerHeight);
  const visibleHeight = Math.max(0, visibleBottom - visibleTop);
  return visibleHeight / rect.height >= 0.25;
}

/**
 * Embedded full-width 16:9 product launch video with forced music on play and icon-only pause.
 */
export function ProductShowcase({ motionState = 'playing' }: ProductShowcaseProps) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const previewRef = useRef<HTMLDivElement | null>(null);
  const [hasStarted, setHasStarted] = useState(false);
  const [isPlaying, setIsPlaying] = useState(false);
  const [isHovering, setIsHovering] = useState(false);
  const [cursorPos, setCursorPos] = useState({ x: 0, y: 0 });

  const playWithMusic = useCallback((video: HTMLVideoElement) => {
    video.muted = false;
    video.volume = 1;

    const attempt = video.play?.();
    if (attempt && typeof attempt.catch === 'function') {
      attempt.catch(() => undefined);
    }
  }, []);

  useEffect(() => {
    if (motionState !== 'paused' || !isPlaying) return;
    videoRef.current?.pause();
    setIsPlaying(false);
  }, [motionState, isPlaying]);

  useEffect(() => {
    if (!isPlaying) return;
    const target = previewRef.current;
    if (!target) return;

    const pauseIfHidden = () => {
      if (target.getBoundingClientRect().height <= 0) return;
      if (!isElementInViewport(target)) {
        videoRef.current?.pause();
        setIsPlaying(false);
      }
    };

    window.addEventListener('scroll', pauseIfHidden, { passive: true });
    window.addEventListener('resize', pauseIfHidden, { passive: true });
    const intervalId = window.setInterval(pauseIfHidden, 200);

    let observer: IntersectionObserver | undefined;
    if (typeof IntersectionObserver === 'function') {
      observer = new IntersectionObserver(
        ([entry]) => {
          if (!entry || (entry.isIntersecting && entry.intersectionRatio >= 0.25)) return;
          if (target.getBoundingClientRect().height > 0 && isElementInViewport(target)) return;
          videoRef.current?.pause();
          setIsPlaying(false);
        },
        { threshold: [0, 0.25] },
      );
      observer.observe(target);
    }

    return () => {
      window.removeEventListener('scroll', pauseIfHidden);
      window.removeEventListener('resize', pauseIfHidden);
      window.clearInterval(intervalId);
      observer?.disconnect();
    };
  }, [isPlaying]);

  const startOrResume = () => {
    const video = videoRef.current;
    const isFreshStart = !hasStarted;
    setHasStarted(true);
    setIsPlaying(true);
    setIsHovering(false);
    if (!video) return;

    if (isFreshStart && video.readyState >= 1) {
      video.currentTime = 0;
    }
    playWithMusic(video);
  };

  const pausePlayback = () => {
    videoRef.current?.pause();
    setIsPlaying(false);
  };

  const handlePreviewMouseMove = (event: React.MouseEvent<HTMLButtonElement>) => {
    const rect = event.currentTarget.getBoundingClientRect();
    const rawX = event.clientX - rect.left;
    const rawY = event.clientY - rect.top;
    if (!isHovering) setIsHovering(true);
    setCursorPos({
      x: clamp(rawX, 92, Math.max(92, rect.width - 92)),
      y: clamp(rawY, 34, Math.max(34, rect.height - 34)),
    });
  };

  return (
    <section
      id="core-app"
      className="product-showcase story-section"
      tabIndex={-1}
      aria-label="Core application overview"
    >
      <div className="shell">
        <ContainerScroll titleComponent={null}>
          <div
            ref={previewRef}
            className="showcase-preview"
            data-hovering={isHovering ? 'true' : 'false'}
            data-started={hasStarted ? 'true' : 'false'}
            data-playing={isPlaying ? 'true' : 'false'}
          >
            <div className="showcase-camera-stage">
              <img
                src="/media/product-overview-poster.jpg"
                alt="NegotiationHub AI launch video thumbnail"
                width={1920}
                height={1080}
                className="showcase-poster"
                draggable={false}
              />
              <video
                ref={videoRef}
                className="showcase-video"
                src="/media/product-overview.mp4"
                poster="/media/product-overview-poster.jpg"
                width={1920}
                height={1080}
                loop
                playsInline
                preload="metadata"
                aria-label="NegotiationHub AI launch video with music"
              />
            </div>

            {!isPlaying ? (
              <button
                type="button"
                className="showcase-preview-trigger"
                aria-label="Play Video"
                onClick={startOrResume}
                onMouseEnter={(event) => {
                  handlePreviewMouseMove(event);
                  setIsHovering(true);
                }}
                onMouseMove={handlePreviewMouseMove}
                onMouseLeave={() => setIsHovering(false)}
              >
                <span className="showcase-hover-scrim" aria-hidden="true" />
                <span
                  className="showcase-cursor-pill"
                  aria-hidden="true"
                  style={
                    isHovering
                      ? {
                          left: `${cursorPos.x}px`,
                          top: `${cursorPos.y}px`,
                          transform: 'translate(-50%, -50%) scale(1)',
                        }
                      : undefined
                  }
                >
                  <span className="showcase-play-orb">
                    <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
                      <path d="M8.5 6.2v11.6l9.5-5.8-9.5-5.8z" />
                    </svg>
                  </span>
                  <span className="showcase-play-label">Play Video</span>
                </span>
              </button>
            ) : (
              <>
                <button
                  type="button"
                  className="showcase-playing-surface"
                  aria-label="Pause video"
                  onClick={pausePlayback}
                />
                <div className="showcase-playing-controls">
                  <button
                    type="button"
                    className="showcase-icon-toggle"
                    aria-label="Pause video controls"
                    title="Pause"
                    onClick={pausePlayback}
                  >
                    <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
                      <rect x="7" y="5.5" width="3.5" height="13" rx="1" />
                      <rect x="13.5" y="5.5" width="3.5" height="13" rx="1" />
                    </svg>
                  </button>
                </div>
              </>
            )}
          </div>
        </ContainerScroll>
        <p className="section-lead-text">The video illustrates the workflow. The savings figures come from an earlier offline benchmark with synthetic suppliers.</p>
      </div>
    </section>
  );
}
