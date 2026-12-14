import type { AnchorHTMLAttributes } from 'react';
import SpecularButton from './ui/SpecularButton/SpecularButton';

type DemoLinkProps = Required<Pick<AnchorHTMLAttributes<HTMLAnchorElement>, 'href'>> &
  Pick<AnchorHTMLAttributes<HTMLAnchorElement>, 'className' | 'onMouseEnter' | 'onMouseLeave' | 'onFocus' | 'onBlur'>;

export function DemoLink({ className = '', ...props }: DemoLinkProps) {
  return (
    <SpecularButton
      {...props}
      className={`demo-link ${className}`}
      size="lg"
      radius={18}
      tint="#ffffff"
      tintOpacity={0.04}
      textColor="#f5f5f5"
      lineColor="#ffffff"
      baseColor="#525252"
      intensity={1}
      idleIntensity={0.35}
      shineSize={10}
      shineFade={34}
      thickness={1.2}
      glow={1}
      followMouse
      proximity={250}
    >
      See Demo <span aria-hidden="true">↗</span>
    </SpecularButton>
  );
}
