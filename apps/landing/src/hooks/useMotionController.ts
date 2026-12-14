import { useCallback, useEffect, useRef, useState } from 'react';

export type MotionState = 'playing' | 'paused';

export interface MotionController {
  motionState: MotionState;
  reducedMotion: boolean;
  pausedByUser: boolean;
  hasEntrance: boolean;
  togglePause: () => void;
  heroRef: React.RefObject<HTMLElement | null>;
  figureRef: React.RefObject<HTMLElement | null>;
  sceneRef: React.RefObject<HTMLDivElement | null>;
  handleScenePointerMove: (event: React.PointerEvent<HTMLDivElement>) => void;
  resetScenePointer: () => void;
}

function getMatches(query: string): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false;
  return window.matchMedia(query).matches;
}

export function useMotionController(): MotionController {
  const [reducedMotion, setReducedMotion] = useState<boolean>(() =>
    getMatches('(prefers-reduced-motion: reduce)'),
  );
  const [pausedByUser, setPausedByUser] = useState(false);
  const [heroVisible, setHeroVisible] = useState(true);
  const [hasEntrance, setHasEntrance] = useState<boolean>(() =>
    !getMatches('(prefers-reduced-motion: reduce)'),
  );

  const heroRef = useRef<HTMLElement | null>(null);
  const figureRef = useRef<HTMLElement | null>(null);
  const sceneRef = useRef<HTMLDivElement | null>(null);
  const pointerFrameRef = useRef<number | undefined>(undefined);

  const motionState: MotionState =
    heroVisible && !pausedByUser && !reducedMotion ? 'playing' : 'paused';

  const resetScenePointer = useCallback(() => {
    if (pointerFrameRef.current !== undefined) {
      cancelAnimationFrame(pointerFrameRef.current);
      pointerFrameRef.current = undefined;
    }
    const scene = sceneRef.current;
    if (scene) {
      scene.style.removeProperty('--scene-x');
      scene.style.removeProperty('--scene-y');
    }
  }, []);

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    const media = window.matchMedia('(prefers-reduced-motion: reduce)');
    const onChange = (event?: MediaQueryListEvent) => {
      const nextReduced = event?.matches ?? media.matches;
      setReducedMotion(nextReduced);
      if (nextReduced) {
        setHasEntrance(false);
        resetScenePointer();
      }
    };
    media.addEventListener('change', onChange);
    return () => media.removeEventListener('change', onChange);
  }, [resetScenePointer]);

  useEffect(() => {
    if (motionState !== 'playing') {
      resetScenePointer();
    }
  }, [motionState, resetScenePointer]);

  useEffect(() => {
    const scene = sceneRef.current;
    if (!scene || typeof IntersectionObserver !== 'function') return;
    const observer = new IntersectionObserver(([entry]) => {
      if (entry) setHeroVisible(entry.isIntersecting);
    });
    observer.observe(scene);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (!hasEntrance) return;
    const fallbackTimer = window.setTimeout(() => setHasEntrance(false), 6000);
    return () => {
      window.clearTimeout(fallbackTimer);
    };
  }, [hasEntrance]);

  const togglePause = useCallback(() => {
    setPausedByUser((prev) => {
      const next = !prev;
      if (next) {
        setHasEntrance(false);
        resetScenePointer();
      }
      return next;
    });
  }, [resetScenePointer]);

  const handleScenePointerMove = useCallback(
    (event: React.PointerEvent<HTMLDivElement>) => {
      if (motionState !== 'playing') return;
      if (!getMatches('(hover: hover) and (pointer: fine)')) return;
      const figure = figureRef.current;
      const scene = sceneRef.current;
      if (!figure || !scene) return;

      const { clientX, clientY } = event;
      if (!Number.isFinite(clientX) || !Number.isFinite(clientY)) return;
      if (pointerFrameRef.current !== undefined) {
        cancelAnimationFrame(pointerFrameRef.current);
      }
      pointerFrameRef.current = requestAnimationFrame(() => {
        const bounds = figure.getBoundingClientRect();
        if (bounds.width <= 0 || bounds.height <= 0) return;
        const x = (clientX - bounds.left) / bounds.width - 0.5;
        const y = (clientY - bounds.top) / bounds.height - 0.5;
        scene.style.setProperty('--scene-x', `${(x * 11).toFixed(2)}px`);
        scene.style.setProperty('--scene-y', `${(y * 7).toFixed(2)}px`);
      });
    },
    [motionState],
  );

  return {
    motionState,
    reducedMotion,
    pausedByUser,
    hasEntrance,
    togglePause,
    heroRef,
    figureRef,
    sceneRef,
    handleScenePointerMove,
    resetScenePointer,
  };
}
