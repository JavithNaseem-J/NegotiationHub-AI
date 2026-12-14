/*!
 * Adapted from Cnippet UI: https://ui.cnippet.dev/motion/text-animations/random-letter-swap
 * MIT License — Copyright (c) 2021 Cnippet
 *
 * Permission is hereby granted, free of charge, to any person obtaining a copy
 * of this software and associated documentation files (the "Software"), to deal
 * in the Software without restriction, including without limitation the rights
 * to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
 * copies of the Software, and to permit persons to whom the Software is
 * furnished to do so, subject to the following conditions:
 *
 * The above copyright notice and this permission notice shall be included in all
 * copies or substantial portions of the Software.
 *
 * THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
 * IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
 * FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
 * AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
 * LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
 * OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
 * SOFTWARE.
 */
import type { PointerEvent } from 'react';
import '../../styles/random-letter-swap.css';

interface RandomLetterSwapProps {
  label: string;
  className?: string;
  reverse?: boolean;
  staggerDuration?: number;
  transition?: { duration: number; type: 'spring' | 'tween' };
}

const defaultTransition = { duration: 0.6, type: 'spring' } as const;

export function RandomLetterSwap({
  label,
  className,
  reverse = true,
  staggerDuration = 0.025,
  transition = defaultTransition,
}: RandomLetterSwapProps) {
  function play(event: PointerEvent<HTMLSpanElement>) {
    if (event.pointerType === 'touch' || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    if (typeof event.currentTarget.animate !== 'function') return;

    const tracks = Array.from(event.currentTarget.querySelectorAll('.letter-swap-track'));
    if (tracks.some((track) => track.getAnimations().length > 0)) return;

    for (let index = tracks.length - 1; index > 0; index -= 1) {
      const other = Math.floor(Math.random() * (index + 1));
      [tracks[index], tracks[other]] = [tracks[other]!, tracks[index]!];
    }

    tracks.forEach((track, index) => {
      track.animate(
        { transform: ['translateY(0)', reverse ? 'translateY(100%)' : 'translateY(-100%)'] },
        {
          duration: transition.duration * 1000,
          delay: index * staggerDuration * 1000,
          easing: transition.type === 'spring' ? 'cubic-bezier(.2,.75,.3,1.02)' : 'ease-out',
        },
      );
    });
  }

  return (
    <span
      className={className ? `letter-swap ${className}` : 'letter-swap'}
      data-direction={reverse ? undefined : 'up'}
      onPointerEnter={play}
    >
      <span className="sr-only">{label}</span>
      <span className="letter-swap-glyphs" aria-hidden="true">
        {Array.from(label, (letter, index) => (
          <span className="letter-swap-glyph" key={index}>
            <span className="letter-swap-track">
              {letter}
              <span className="letter-swap-copy">{letter}</span>
            </span>
          </span>
        ))}
      </span>
    </span>
  );
}
