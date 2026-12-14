import { useEffect, useState } from 'react';

export type NavSectionId = 'hero' | 'about' | 'core-app' | 'faq';

const SECTION_IDS: ReadonlyArray<NavSectionId> = ['hero', 'about', 'core-app', 'faq'];

export function useScrollSpy(initial: NavSectionId = 'hero'): [NavSectionId, (id: NavSectionId) => void] {
  const [active, setActive] = useState<NavSectionId>(initial);

  useEffect(() => {
    if (typeof IntersectionObserver !== 'function') return;

    const elements = SECTION_IDS.map((id) => document.getElementById(id)).filter(
      (el): el is HTMLElement => el !== null,
    );
    if (elements.length === 0) return;

    const observer = new IntersectionObserver(
      (entries) => {
        const visible = entries
          .filter((entry) => entry.isIntersecting)
          .sort((a, b) => b.intersectionRatio - a.intersectionRatio);
        const top = visible[0];
        if (top && SECTION_IDS.includes(top.target.id as NavSectionId)) {
          setActive(top.target.id as NavSectionId);
        }
      },
      { rootMargin: '-32% 0px -48% 0px', threshold: [0, 0.25, 0.5] },
    );

    for (const el of elements) observer.observe(el);
    return () => observer.disconnect();
  }, []);

  return [active, setActive];
}
