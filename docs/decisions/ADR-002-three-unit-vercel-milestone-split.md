# ADR-002: Three-Unit Vercel Monorepo Split & Strict Milestone 2 Isolation

- **Status:** Accepted
- **Date:** 2026-11-28
- **Design revision:** D1
- **Requirements revision:** 1.1

## Context and drivers
- Stakeholder requires two distinct web frontends—a sleek 4-screen Negotiation App (`CAP-08`, Milestone 1) and a 3D/animated Landing Showcase with `Home`, `About`, `Working Process`, and `See Demo` redirect (`CAP-11`, `FR-11`, Milestone 2)—plus a Python FastAPI backend (`CON-01` `$0` Vercel hosting, `NFR-05` API/UI decoupling for later UI redesigns, `CON-02` Milestone 1 verification before Milestone 2).

## Options considered
1. **Single combined monolith (UI + 3D + Python served together):** Avoids CORS setup, but mixes heavy 3D assets toward Vercel's 500 MB Python bundle limit and couples frontend redesigns to backend deploys.
2. **Two units (1 code-split React frontend `/` + `/app` + 1 FastAPI backend):** Eliminates cross-frontend CORS, but shares one frontend workspace and dependency graph between 3D Landing shaders and the Core App.
3. **Three Vercel deployable units in one repo (`apps/app`, `apps/api`, `apps/landing`) (Selected):** Cleanly separates Milestone 1 Core App from Milestone 2 3D dependencies (`@react-three/fiber`, `three`), honors the explicit two-frontend request, and enforces API-only communication (`NFR-05`).

## Decision and rationale
Structure the repository into three deployable Vercel units: `apps/api` (`FastAPI` + `LangGraph`), `apps/app` (`React + Vite + TypeScript + Tailwind`), and `apps/landing` (`React + Vite + Tailwind + @react-three/fiber + Framer Motion`, built strictly in Milestone 2 after Milestone 1 passes `AC-01`–`AC-06`, `AC-08`).

## Consequences and risks
- **Positive:** Core App stays lightweight and fast; 3D/WebGL failures or bundle bloat in Landing cannot break Core App or Python's 500 MB bundle limit; either frontend can be redesigned independently (`NFR-05`).
- **Negative / Risk:** Cross-origin requests across three Vercel domains (`landing` -> `app` -> `api`) can fail with CORS errors or stale `VITE_APP_URL` / `VITE_API_URL` links.
- **Mitigation:** Explicit `ALLOWED_ORIGINS` CORS configuration on FastAPI (never `*` with credentials), typed API client generation/contract checks, and Landing-page `/health` warmup ping.

## Evidence and verification approach
- Verified Vercel Python 500 MB uncompressed limit and Vite `WebGLWrapper` fallback patterns (`vercel.com` & Vite/R3F patterns, `2026-11-28`).
- Verify via `AC-07` (WebGL-disabled fallback + `See Demo` redirect) and `AC-08` (decoupled boundary check).

## Reconsideration triggers
- Merging `apps/landing` and `apps/app` into one Vite app if cross-domain redirect latency or multi-project Vercel management becomes burdensome.

## Related requirement IDs, docs and ADRs
- Requirements: `G-03`, `G-04`, `CAP-08`, `CAP-11`, `FR-11`, `NFR-04`, `NFR-05`, `CON-02`
- Docs: [HLD.md](../design/HLD.md), [API-contract.md](../design/API-contract.md), [security-design.md](../security-design.md)
