# NegotiationHub AI landing showcase

This Vite app presents NegotiationHub AI. The Core App overview is an illustrative workflow built from first-party markup.

From the repository root, run the development server with `npm --prefix apps/landing run dev`. For local production review, run `npm --prefix apps/landing run build` followed by `npm --prefix apps/landing run preview`.

| Build variable | Purpose |
| --- | --- |
| `VITE_DEMO_APP_URL` | Public Core App URL for every **See Demo** link. Defaults to the verified hosted Core App. |
| `VITE_API_BASE_URL` | Optional public API origin for a credential-free `GET /api/v1/health` warmup. Configure only for an origin the API allows. The demo link works independently of the warmup. |

The intended public launch uses live Cerebras inference with synthetic supplier personas. Confirm the deployed API reports `llmMode: cerebras` before publishing this page.

The hero uses a `vgpu` WebGPU shard backdrop (`AeroBackdrop` / `AeroShards`) with a static/2D CSS fallback (`data-fallback="true"`), paired with GSAP scroll choreography (`useGsapScrollEffects`) and an interactive halftone canvas footer (`halftone-wordmark-footer`). Font notices ship alongside the self-hosted files.

## Asset Provenance & Licensing

| Asset | Provenance and licensing |
| --- | --- |
| `public/media/negotiation-engine*.webp` | Original ImageGen mechanical artwork with alpha, generated for this project. OpenAI's published terms assign Output rights to the user to the extent permitted by law: https://openai.com/policies/row-terms-of-use/ . The asset was visually checked for third-party marks during release preparation. |
| Core App overview | First-party HTML and CSS illustration, with no third-party video or music. |
| `public/media/brand.svg` & inline SVGs | Original NegotiationHub AI mark, conduits, and section icons. |
| `public/fonts/*.woff2` | Self-hosted Latin fonts (`Space Grotesk`, `Geist`, `IBM Plex Mono`) under **SIL Open Font License 1.1**; matching `*-OFL.txt` notices ship alongside the font files. |
| `SpecularButton` (`src/components/ui/SpecularButton/`) | Adapted from React Bits Specular Button; license notice ships at `public/licenses/react-bits.txt`. |
| `MobileMenuToggle` / `RandomLetterSwap` | Adapted from MIT-licensed components (Uiverse `JulanDeAlb/tall-swan-6` and Cnippet UI; attribution preserved in headers). |
