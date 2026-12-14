import React, { useEffect, useRef, useState } from 'react';
import { motion, useReducedMotion, useScroll, useTransform, type MotionValue } from 'framer-motion';

export interface ContainerScrollProps {
  titleComponent?: string | React.ReactNode | null;
  children: React.ReactNode;
}

export function ContainerScroll({ titleComponent, children }: ContainerScrollProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const { scrollYProgress } = useScroll({
    target: containerRef,
    offset: ['start 0.95', 'center 0.62'],
  });
  const [isMobile, setIsMobile] = useState(false);
  const shouldReduceMotion = useReducedMotion() ?? false;

  useEffect(() => {
    const checkMobile = () => {
      setIsMobile(window.innerWidth <= 768);
    };
    checkMobile();
    window.addEventListener('resize', checkMobile);
    return () => {
      window.removeEventListener('resize', checkMobile);
    };
  }, []);

  const scaleDimensions = (): [number, number] => {
    if (shouldReduceMotion) return [1, 1];
    return isMobile ? [0.92, 1] : [1.04, 1];
  };

  const rotate = useTransform(scrollYProgress, [0, 1], shouldReduceMotion ? [0, 0] : [20, 0]);
  const scale = useTransform(scrollYProgress, [0, 1], scaleDimensions());
  const translate = useTransform(scrollYProgress, [0, 1], shouldReduceMotion ? [0, 0] : [0, -16]);

  return (
    <div ref={containerRef} className="relative flex items-center justify-center p-1 md:p-4">
      <div className="relative w-full py-1 md:py-3" style={{ perspective: '1000px' }}>
        {titleComponent ? <Header translate={translate} titleComponent={titleComponent} /> : null}
        <Card rotate={rotate} scale={scale} hasTitle={Boolean(titleComponent)}>
          {children}
        </Card>
      </div>
    </div>
  );
}

export interface HeaderProps {
  translate: MotionValue<number>;
  titleComponent: React.ReactNode;
}

export function Header({ translate, titleComponent }: HeaderProps) {
  return (
    <motion.div style={{ translateY: translate }} className="mx-auto max-w-5xl text-center">
      {titleComponent}
    </motion.div>
  );
}

export interface CardProps {
  rotate: MotionValue<number>;
  scale: MotionValue<number>;
  hasTitle?: boolean;
  children: React.ReactNode;
}

export function Card({ rotate, scale, hasTitle = false, children }: CardProps) {
  return (
    <motion.div
      style={{
        rotateX: rotate,
        scale,
        boxShadow:
          '0 0 #0000004d, 0 9px 20px #0000004a, 0 37px 37px #00000042, 0 84px 50px #00000026, 0 149px 60px #0000000a, 0 233px 65px #00000003',
      }}
      className={`${hasTitle ? '-mt-12 ' : ''}mx-auto aspect-[16/9] w-full max-w-[min(92vw,1200px,calc(76svh*1.778))] overflow-hidden rounded-[22px] md:rounded-[28px] border-2 md:border-4 border-solid border-[#6C6C6C] bg-[#070b12] p-0 shadow-2xl`}
    >
      <div className="h-full w-full overflow-hidden rounded-[20px] md:rounded-[24px] bg-[#070b12]">
        {children}
      </div>
    </motion.div>
  );
}
