# NegotiationHub AI landing showcase

This Vite app presents Obsidian Nexus. Application Overview illustrates the Core App workflow and labels the video’s figures as historical synthetic results.

From the repository root, run the development server with `npm --prefix apps/landing run dev`. For local production review, run `npm --prefix apps/landing run build` followed by `npm --prefix apps/landing run preview`.

| Build variable | Purpose |
| --- | --- |
| `VITE_DEMO_APP_URL` | Public Core App URL for every **See Demo** link. Defaults to the verified hosted Core App. |
| `VITE_API_BASE_URL` | Optional public API origin for a credential-free `GET /api/v1/health` warmup. Configure only for an origin the API allows. The demo link works independently of the warmup. |

The demo scenarios use synthetic supplier personas. The Core App API requires a server-side Cerebras key.

The hero uses a `vgpu` WebGPU shard backdrop (`AeroBackdrop` / `AeroShards`) with a static/2D CSS fallback (`data-fallback="true"`), paired with GSAP scroll choreography (`useGsapScrollEffects`) and an interactive halftone canvas footer (`halftone-wordmark-footer`). Font notices ship alongside the self-hosted files.

## Asset Provenance & Licensing

| Asset | Provenance and licensing |
| --- | --- |
| `public/media/negotiation-engine*.webp` | Original ImageGen mechanical artwork with alpha (`1536 × 1024`, `239,956` bytes source asset). Separate public distribution terms for this custom artwork remain undocumented and require clearance before public release. |
| `public/media/product-overview.mp4` & `public/media/product-overview-poster.jpg` | Custom 30s (`1920 × 1080`) motion-graphics launch video and Step 02 poster rendered for this project. Audio mix uses Sascha Ende ("Happy Beats Business Moves Vol. 1", CC-BY-4.0) and Kenney UI sound effects (CC0). |
| `public/media/brand.svg` & inline SVGs | Original NegotiationHub AI mark, conduits, and section icons. |
| `public/fonts/*.woff2` | Self-hosted Latin fonts (`Space Grotesk`, `Geist`, `IBM Plex Mono`) under **SIL Open Font License 1.1**; matching `*-OFL.txt` notices ship alongside the font files. |
| `SpecularButton` (`src/components/ui/SpecularButton/`) | Adapted from React Bits Specular Button; license notice ships at `public/licenses/react-bits.txt`. |
| `MobileMenuToggle` / `RandomLetterSwap` | Adapted from MIT-licensed components (Uiverse `JulanDeAlb/tall-swan-6` and Cnippet UI; attribution preserved in headers). |
