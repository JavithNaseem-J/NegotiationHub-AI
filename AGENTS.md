# Agent Instructions

Read `CONSTRAINTS.md` before writing code. Do not weaken it to make a change pass.

## Project Baseline & Workflow
- **Authoritative Requirements:** [SPEC.md](./SPEC.md), [docs/PRD.md](./docs/PRD.md) (`rev 1.1`), and [docs/SRS.md](./docs/SRS.md) (`rev 1.2`, bounded amendments to 1.1).
- **Authoritative Design:** [docs/design/HLD.md](./docs/design/HLD.md) (`Design revision: D1`), linked design documents under `docs/design/`, [docs/security-design.md](./docs/security-design.md), and ADRs under `docs/decisions/`.
- **Build Sequence (`CON-02`):** Implement and verify **Milestone 1** (`apps/api` + `apps/app`) before starting **Milestone 2** (`apps/landing`).
- **Before Coding:** Ensure engineering setup (`docs/implementation-plan.md`) and Task 1 environment activation (`.git`, `.venv`, lockfiles, and pending constraint tools) are approved by the user.

## Coding & Debugging Minimalism (Ponytail Principles)
- **Minimalism Ladder (stop at the first rung that works):** (1) Skip if unneeded (YAGNI) -> (2) Reuse existing repo code -> (3) Standard library -> (4) Native platform/browser features -> (5) Already-installed dependencies -> (6) Smallest clear custom implementation.
- **Surgical Debugging & Edits:** Diagnose root cause first, fix with the minimum lines needed, and reject speculative abstractions, wrapper bloat, or unrelated refactoring.
- **Safety Floor Protected:** Never trade away readability, input validation at trust boundaries, security, or `CONSTRAINTS.md` test bars (`100%` safety/scoring core, `>= 85%` other changed lines) for fewer lines.
