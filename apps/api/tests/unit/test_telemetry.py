"""Unit tests for Sentry/Langfuse observability initialization, redaction, and safe fallbacks."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest
import sentry_sdk
from sqlalchemy.exc import OperationalError

from app import telemetry
from app.settings import Settings


def test_init_observability_noops_without_keys() -> None:
    status = telemetry.init_observability(Settings(database_url="sqlite:///./unused.db"))
    assert status.langfuse_enabled is False
    assert status.sentry_enabled is False
    assert status.langfuse_client is None


def test_init_observability_configures_redacted_sentry_and_langfuse(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_sentry_kwargs: dict[str, Any] = {}
    captured_langfuse_kwargs: dict[str, Any] = {}
    mock_langfuse_instance = MagicMock()

    def _fake_sentry_init(**kwargs: Any) -> None:
        captured_sentry_kwargs.update(kwargs)

    def _fake_langfuse(**kwargs: Any) -> Any:
        captured_langfuse_kwargs.update(kwargs)
        return mock_langfuse_instance

    monkeypatch.setattr(sentry_sdk, "init", _fake_sentry_init)
    monkeypatch.setattr(telemetry, "Langfuse", _fake_langfuse)

    status = telemetry.init_observability(
        Settings(
            database_url="sqlite:///./unused.db",
            app_env="production",
            sentry_dsn="https://key@example.ingest.sentry.io/1",
            langfuse_public_key="test-public-placeholder",
            langfuse_secret_key="test-secret-placeholder",
            langfuse_host="https://cloud.langfuse.com",
        )
    )

    assert status.sentry_enabled is True
    assert status.langfuse_enabled is True
    assert status.langfuse_client is mock_langfuse_instance
    assert captured_sentry_kwargs["send_default_pii"] is False
    assert captured_sentry_kwargs["environment"] == "production"

    fake_bearer = " ".join(["Bearer", "buy_test_example"])
    fake_db = "".join(["postgresql://", "sample_u", ":", "sample_p", "@db.example.com/app"])
    fake_api = "".join(["csk", "-sample-123456"])
    scrubbed = telemetry._sentry_before_send(
        {
            "request": {"headers": {"authorization": fake_bearer}},
            "extra": {"note": fake_db},
        },
        {},
    )
    assert scrubbed is not None
    assert isinstance(scrubbed["request"], dict)
    assert isinstance(scrubbed["request"]["headers"], dict)
    assert isinstance(scrubbed["extra"], dict)
    assert scrubbed["request"]["headers"]["authorization"] == "[REDACTED]"
    assert "[REDACTED]:[REDACTED]@db.example.com/app" in scrubbed["extra"]["note"]

    masked = captured_langfuse_kwargs["mask"](data={"apiKey": fake_api})
    assert masked == {"apiKey": "[REDACTED]"}


def test_capture_and_record_telemetry_helpers_are_fail_safe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_scope = MagicMock()
    captured: list[BaseException] = []

    class _ScopeCtx:
        def __enter__(self) -> MagicMock:
            return mock_scope

        def __exit__(self, *_args: Any) -> None:
            return None

    monkeypatch.setattr(sentry_sdk, "new_scope", lambda: _ScopeCtx())
    monkeypatch.setattr(sentry_sdk, "capture_exception", captured.append)

    mock_obs = MagicMock()
    mock_client = MagicMock()
    mock_client.start_observation.return_value = mock_obs
    status = telemetry.ObservabilityStatus(
        langfuse_enabled=True,
        sentry_enabled=True,
        langfuse_client=mock_client,
    )

    exc = RuntimeError("boom")
    telemetry.capture_exception_if_enabled(status, exc, request_id="req-123")
    mock_scope.set_tag.assert_called_once_with("request_id", "req-123")
    assert captured == [exc]

    sql_exc = OperationalError(
        "SELECT * FROM rfqs WHERE owner_digest = 'abc'", {}, RuntimeError("raw detail")
    )
    telemetry.capture_exception_if_enabled(status, sql_exc, request_id="req-db")
    assert len(captured) == 2
    assert isinstance(captured[1], RuntimeError)
    assert str(captured[1]) == "Database unavailable (OperationalError)"
    assert "SELECT" not in str(captured[1])

    telemetry.record_llm_generation(
        status,
        rfq_id="rfq-1",
        thread_id="thr-1",
        round_number=2,
        role="BUYER_AI",
        model="gpt-oss-120b",
        latency_ms=42,
        guardrail_status="PASSED",
        retry_used=False,
        prompt_tokens=70,
        completion_tokens=35,
        total_tokens=105,
        request_id="req-123",
    )
    mock_client.start_observation.assert_called_once()
    assert mock_client.start_observation.call_args.kwargs["usage_details"] == {
        "input": 70,
        "output": 35,
        "total": 105,
    }
    mock_obs.end.assert_called_once()

    # Errors inside Langfuse / Sentry SDKs must never bubble out into negotiation execution.
    mock_client.start_observation.side_effect = OSError("network down")
    telemetry.record_llm_generation(
        status,
        rfq_id="rfq-1",
        thread_id="thr-1",
        round_number=2,
        role="BUYER_AI",
        model="gpt-oss-120b",
        latency_ms=42,
        guardrail_status="PASSED",
        retry_used=False,
        request_id="req-123",
    )

    telemetry.shutdown_observability(status)
    mock_client.flush.assert_called_once()
    mock_client.shutdown.assert_called_once()

    monkeypatch.setattr(
        sentry_sdk, "capture_exception", MagicMock(side_effect=OSError("sentry down"))
    )
    telemetry.capture_exception_if_enabled(status, exc, request_id="req-123")

    mock_client.flush.side_effect = OSError("flush failed")
    telemetry.shutdown_observability(status)
