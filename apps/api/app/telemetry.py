"""Structured JSON telemetry with secret redaction, request_id context, Sentry, and Langfuse."""

from __future__ import annotations

import json
import logging
import re
from contextvars import ContextVar, Token
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, cast

import sentry_sdk
from langfuse import Langfuse
from sentry_sdk.types import Event, Hint
from sqlalchemy.exc import SQLAlchemyError

from app.settings import Settings

_LOGGER = logging.getLogger("aeris.audit")
_REQUEST_ID_VAR: ContextVar[str | None] = ContextVar("aeris_request_id", default=None)
_SENSITIVE_KEY_RE = re.compile(
    r"(token|secret|password|passwd|api_?key|authorization|auth|dsn|credential)",
    re.IGNORECASE,
)
_BEARER_RE = re.compile(r"Bearer\s+[A-Za-z0-9._\-]+", re.IGNORECASE)
_SECRET_PREFIX_RE = re.compile(r"\b(?:csk|sk|pk|ghp|xoxb)-[A-Za-z0-9_\-]{6,}\b")
_CREDENTIAL_URL_RE = re.compile(r"(?<=://)[^/\s:@]+:[^/\s@]+(?=@)")


@dataclass(frozen=True, slots=True)
class ObservabilityStatus:
    """Status flags and active client handle for optional telemetry backends."""

    langfuse_enabled: bool
    sentry_enabled: bool
    langfuse_client: Langfuse | None = None


def set_current_request_id(request_id: str | None) -> Token[str | None]:
    """Bind request_id into async execution context for DB/telemetry correlation."""
    return _REQUEST_ID_VAR.set(request_id)


def reset_current_request_id(token: Token[str | None]) -> None:
    """Restore previous request_id context after completing an HTTP request."""
    _REQUEST_ID_VAR.reset(token)


def get_current_request_id() -> str | None:
    """Return active HTTP request_id if running inside a request context."""
    return _REQUEST_ID_VAR.get()


def redact_sensitive(value: Any) -> Any:
    """Recursively scrub credentials, tokens, and DSNs from logs/telemetry (SEC-04)."""
    if isinstance(value, dict):
        redacted: dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            if _SENSITIVE_KEY_RE.search(key_str):
                redacted[key_str] = "[REDACTED]"
            else:
                redacted[key_str] = redact_sensitive(v)
        return redacted
    if isinstance(value, list):
        return [redact_sensitive(item) for item in value]
    if isinstance(value, str):
        cleaned = _BEARER_RE.sub("Bearer [REDACTED]", value)
        cleaned = _CREDENTIAL_URL_RE.sub("[REDACTED]:[REDACTED]", cleaned)
        return _SECRET_PREFIX_RE.sub("[REDACTED]", cleaned)
    return value


def _sentry_before_send(event: Event, _hint: Hint) -> Event | None:
    return cast(Event, redact_sensitive(dict(event)))


def _langfuse_mask(*, data: Any, **_: Any) -> Any:
    return redact_sensitive(data)


def emit_json_log(
    event: str,
    *,
    request_id: str | None = None,
    rfq_id: str | None = None,
    **fields: Any,
) -> str:
    """Emit a single-line redacted JSON structured audit log record."""
    resolved_req_id = request_id if request_id is not None else get_current_request_id()
    record: dict[str, Any] = {
        "ts": datetime.now(UTC).isoformat(),
        "event": event,
        "requestId": resolved_req_id,
        "rfqId": rfq_id,
    }
    for key, val in fields.items():
        if _SENSITIVE_KEY_RE.search(key):
            record[key] = "[REDACTED]"
        else:
            record[key] = redact_sensitive(val)

    serialized = json.dumps(record, default=str)
    _LOGGER.info(serialized)
    return serialized


def init_observability(settings: Settings) -> ObservabilityStatus:
    """Initialize optional Sentry and Langfuse SDKs safely with secret redaction."""
    langfuse_on = bool(settings.langfuse_public_key and settings.langfuse_secret_key)
    sentry_on = bool(settings.sentry_dsn)
    langfuse_client: Langfuse | None = None

    if sentry_on:
        sentry_sdk.init(
            dsn=settings.sentry_dsn,
            environment=settings.app_env,
            send_default_pii=False,
            traces_sample_rate=0.0,
            before_send=_sentry_before_send,
        )

    if langfuse_on:
        langfuse_client = Langfuse(
            public_key=settings.langfuse_public_key,
            secret_key=settings.langfuse_secret_key,
            host=settings.langfuse_host,
            environment=settings.app_env,
            mask=_langfuse_mask,
        )

    status = ObservabilityStatus(
        langfuse_enabled=langfuse_on,
        sentry_enabled=sentry_on,
        langfuse_client=langfuse_client,
    )
    if langfuse_on or sentry_on:
        emit_json_log(
            "observability_configured",
            langfuseEnabled=langfuse_on,
            sentryEnabled=sentry_on,
        )
    return status


def capture_exception_if_enabled(
    status: ObservabilityStatus,
    exc: BaseException,
    *,
    request_id: str | None = None,
) -> None:
    """Report unhandled backend errors to Sentry with request_id tag when configured."""
    if not status.sentry_enabled:
        return
    try:
        resolved_req_id = request_id if request_id is not None else get_current_request_id()
        safe_exc: BaseException = (
            RuntimeError(f"Database unavailable ({type(exc).__name__})")
            if isinstance(exc, SQLAlchemyError)
            else exc
        )
        with sentry_sdk.new_scope() as scope:
            if resolved_req_id:
                scope.set_tag("request_id", resolved_req_id)
            sentry_sdk.capture_exception(safe_exc)
    except Exception as capture_exc:
        emit_json_log("sentry_capture_error", error=type(capture_exc).__name__)


def record_llm_generation(
    status: ObservabilityStatus,
    *,
    rfq_id: str,
    thread_id: str,
    round_number: int,
    role: str,
    model: str,
    latency_ms: int,
    guardrail_status: str,
    retry_used: bool,
    prompt_tokens: int | None = None,
    completion_tokens: int | None = None,
    total_tokens: int | None = None,
    request_id: str | None = None,
) -> None:
    """Emit a redacted Langfuse generation observation without private buyer bounds."""
    client = status.langfuse_client
    if client is None:
        return
    try:
        resolved_req_id = request_id if request_id is not None else get_current_request_id()
        obs_kwargs: dict[str, Any] = {
            "name": "negotiation_turn",
            "as_type": "generation",
            "model": model,
            "input": redact_sensitive(
                {
                    "rfqId": rfq_id,
                    "threadId": thread_id,
                    "roundNumber": round_number,
                    "role": role,
                }
            ),
            "output": redact_sensitive(
                {
                    "guardrailStatus": guardrail_status,
                    "retryUsed": retry_used,
                }
            ),
            "metadata": redact_sensitive(
                {
                    "latencyMs": latency_ms,
                    "requestId": resolved_req_id,
                }
            ),
        }
        if prompt_tokens is not None or completion_tokens is not None or total_tokens is not None:
            obs_kwargs["usage_details"] = {
                "input": int(prompt_tokens or 0),
                "output": int(completion_tokens or 0),
                "total": int(total_tokens or ((prompt_tokens or 0) + (completion_tokens or 0))),
            }
        obs = client.start_observation(**obs_kwargs)
        obs.end()
    except Exception as trace_exc:
        emit_json_log(
            "langfuse_trace_error",
            rfq_id=rfq_id,
            request_id=request_id,
            error=type(trace_exc).__name__,
        )


def shutdown_observability(status: ObservabilityStatus) -> None:
    """Flush pending Langfuse traces cleanly during application shutdown."""
    client = status.langfuse_client
    if client is None:
        return
    try:
        client.flush()
        client.shutdown()
    except Exception as shutdown_exc:
        emit_json_log("telemetry_shutdown_error", error=type(shutdown_exc).__name__)
