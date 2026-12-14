import HalftoneWordmarkFooter from '@/components/ui/halftone-wordmark-footer';

export function Footer({ paused }: { paused: boolean }) {
  return (
    <HalftoneWordmarkFooter
      wordmark="NegotiationHub AI"
      backToTop={false}
      palette={{ background: '#070b12', ink: '#91d9e8', warm: '#22d3ee' }}
      fontFamily={'"Space Grotesk", system-ui, sans-serif'}
      fontWeight={700}
      dotGap={5}
      crop={0.12}
      grain={0.4}
      interactive={!paused}
    />
  );
}
