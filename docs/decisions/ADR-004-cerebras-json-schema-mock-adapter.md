# ADR-004: Cerebras gpt-oss-120b Strict JSON Schema Adapter & Deterministic Mock Mode

- **Status:** Accepted
- **Date:** 2026-11-28
- **Design revision:** D1
- **Requirements revision:** 1.1

## Context and drivers
- Platform generates multi-round buyer/vendor negotiation turns (`FR-03`) strictly parsed into typed offers (`FR-05`, `AI-01`) under `$0` user-supplied Cerebras API access (`CON-01`) while preserving offline CI testing (`AI-04`, `CON-04`) and protecting against malformed outputs and `429` rate limits (`AI-03`).

## Options considered
1. **LangChain tool-calling (`with_structured_output` default) or free-form text + regex parsing:** Brittle regex parsing risks misreading prices; Cerebras official docs warn that mixing `tools` and `response_format` on `gpt-oss-120b` causes request failures (`cerebras.ai`, `2026-11-28`).
2. **Direct OpenAI-compatible SDK against Cerebras (`response_format` strict JSON Schema only) behind `ModelAdapter` + `MockModelAdapter` (Selected):** Keeps Python bundle slim (< 500 MB on Vercel), enforces strict schema structure (`strict: true`, `additionalProperties: false`, all fields in `required`), bounds token pre-estimation via explicit `max_completion_tokens`, and enables `$0` offline deterministic tests.

## Decision and rationale
Implement a narrow **`ModelAdapter` interface** (`generate_turn(prompt_context) -> TurnProposal`) with two implementations:
1. **`CerebrasAdapter`:** Uses `AsyncOpenAI(base_url="https://api.cerebras.ai/v1")` calling `gpt-oss-120b` with `response_format={"type": "json_schema", "strict": True, ...}`, **zero `tools` parameter**, explicit tight `max_completion_tokens`, and bounded backoff retries on `429`/transient timeouts (`AI-03`).
2. **`MockModelAdapter`:** Deterministic rule-based fixture generator used across all offline unit/integration tests and fallback evaluation (`AI-04`).
- Deterministic Python `GuardrailValidator` still validates every field independently outside the LLM (`BR-01`, `NFR-01`).

## Consequences and risks
- **Positive:** Eliminates `tools + response_format` 400 errors on `gpt-oss-120b`, mitigates Cerebras pre-request `429` token overestimation, shrinks Vercel deployment size, and decouples vendor lock-in.
- **Negative / Risk:** Cerebras free-tier RPM/TPM limits will be the first bottleneck under traffic spikes (Check 5); exact latency and `429` ceiling under the user's API key remain unmeasured until Milestone 1 testing.

## Evidence and verification approach
- Verified Cerebras `gpt-oss-120b` OpenAI-compatible `base_url`, strict JSON Schema rules, `no tools + response_format`, and `max_completion_tokens` rate-limit estimation via Cerebras & Instructor docs (`2026-11-28`).
- Verify via `AC-02` (mock + adversarial suite) and `AC-06` (benchmark run under Cerebras + Mock).

## Reconsideration triggers
- Persistent Cerebras `429` saturation requiring a secondary free-tier fallback adapter (e.g., Gemini Flash / Groq) or queue worker upgrade.

## Related requirement IDs, docs and ADRs
- Requirements: `FR-03`, `FR-05`, `FR-06`, `AI-01`–`AI-04`, `NFR-01`, `NFR-03`, `CON-01`, `CON-04`
- Docs: [LLD.md](../design/LLD.md), [HLD.md](../design/HLD.md), [security-design.md](../security-design.md)
