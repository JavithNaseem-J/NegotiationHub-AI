"""Integration tests for SSE stream, live vendor reply/timeout, cleanup, and telemetry."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from secrets import token_urlsafe
from unittest.mock import MagicMock

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient

from alembic import command
from app.main import create_app
from app.settings import Settings
from app.telemetry import emit_json_log, init_observability, redact_sensitive


def _parse_sse_frames(raw_text: str) -> list[dict[str, str]]:
    frames: list[dict[str, str]] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip():
            continue
        frame: dict[str, str] = {}
        for line in block.splitlines():
            if line.startswith("id:"):
                frame["id"] = line.removeprefix("id:").strip()
            elif line.startswith("event:"):
                frame["event"] = line.removeprefix("event:").strip()
            elif line.startswith("data:"):
                frame["data"] = line.removeprefix("data:").strip()
        if frame:
            frames.append(frame)
    return frames


def _build_client(
    tmp_path: Path,
    *,
    db_name: str = "stream.db",
    clock_box: list[datetime] | None = None,
    cron_secret: str | None = None,
) -> TestClient:
    db_file = tmp_path / db_name
    db_url = f"sqlite:///{db_file.as_posix()}"
    alembic_cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(alembic_cfg, "head")

    settings = Settings(
        database_url=db_url,
        llm_mode="mock",
        cron_secret=cron_secret,
    )
    clock_fn = (lambda: clock_box[0]) if clock_box is not None else None
    client = TestClient(create_app(settings=settings, clock=clock_fn))
    client.headers["Authorization"] = f"Bearer buy_{token_urlsafe(32)}"
    return client


def test_sse_stream_replays_execution_and_supports_last_event_id(tmp_path: Path) -> None:
    with _build_client(tmp_path) as client:
        demo_key = client.get("/api/v1/demos").json()[0]["key"]
        launched = client.post(
            "/api/v1/rfqs/demo",
            headers={"Idempotency-Key": "sse-launch-1"},
            json={"scenarioKey": demo_key, "includeLiveHuman": False},
        )
        assert launched.status_code == 201
        rfq_id = launched.json()["id"]
        assert launched.json()["status"] == "Draft"

        assert client.post(f"/api/v1/rfqs/{rfq_id}/execute").status_code == 200
        with client.stream("GET", f"/api/v1/rfqs/{rfq_id}/stream") as stream_resp:
            assert stream_resp.status_code == 200
            assert stream_resp.headers["x-accel-buffering"] == "no"
            assert "no-cache" in stream_resp.headers["cache-control"]
            assert stream_resp.headers["content-type"].startswith("text/event-stream")
            body = "".join(stream_resp.iter_text())

        frames = _parse_sse_frames(body)
        assert {frame["event"] for frame in frames} == {"audit"}
        events = [json.loads(frame["data"]) for frame in frames]
        event_names = {item["eventType"] for item in events}
        assert {
            "RFQ_CREATED",
            "ROUND_RECORDED",
            "THREAD_STATUS_CHANGED",
            "RANKING_READY",
            "RFQ_STATUS_PENDINGAPPROVAL",
        }.issubset(event_names)
        rounds = [item["payload"] for item in events if item["eventType"] == "ROUND_RECORDED"]
        assert {"BUYER_AI", "VENDOR_AI"} <= {item["actor"] for item in rounds}
        assert all("guardrailStatus" in item and "guardrailViolations" in item for item in rounds)

        last_id = frames[-1]["id"]
        with client.stream(
            "GET",
            f"/api/v1/rfqs/{rfq_id}/stream",
            headers={"Last-Event-ID": last_id},
        ) as replay_resp:
            assert replay_resp.status_code == 200
            replay_body = "".join(replay_resp.iter_text())
        assert _parse_sse_frames(replay_body) == []


def test_live_vendor_reply_auth_timeout_conflict_and_cron_cleanup(tmp_path: Path) -> None:
    clock_box = [datetime(2026, 11, 28, 16, 0, tzinfo=UTC)]
    client = _build_client(
        tmp_path,
        db_name="human_api.db",
        clock_box=clock_box,
        cron_secret="cron-ok",
    )
    demo_key = client.get("/api/v1/demos").json()[0]["key"]

    launched = client.post(
        "/api/v1/rfqs/demo",
        headers={"Idempotency-Key": "human-launch-1"},
        json={"scenarioKey": demo_key, "includeLiveHuman": True},
    )
    assert launched.status_code == 201
    data = launched.json()
    thread_id = data["liveSeatThreadId"]
    seat_token = f"vnd_{token_urlsafe(32)}"
    rfq_id = data["id"]
    assert thread_id and seat_token
    invitation = client.post(
        f"/api/v1/rfqs/{rfq_id}/vendor-seats/{thread_id}/invitation",
        json={"expectedVersion": 0, "tokenDigest": sha256(seat_token.encode()).hexdigest()},
    )
    assert invitation.status_code == 200

    # Execution pauses at the human seat and SSE replays the result.
    assert client.post(f"/api/v1/rfqs/{rfq_id}/execute").status_code == 200
    with client.stream("GET", f"/api/v1/rfqs/{rfq_id}/stream") as stream_resp:
        paused_events = {
            json.loads(frame["data"])["eventType"]
            for frame in _parse_sse_frames("".join(stream_resp.iter_text()))
        }
    assert "HUMAN_TURN_OPENED" in paused_events
    path = f"/api/v1/vendor-seats/{thread_id}"
    vendor_headers = {"X-Vendor-Seat-Token": seat_token}
    current = client.get(path, headers=vendor_headers).json()
    offer = {
        "action": "OFFER",
        "unitPrice": 172.0,
        "deliveryDays": 10,
        "paymentTerms": "NET_30",
        "turnRef": current["turnRef"],
    }

    missing_tok = client.post(
        path + "/reply",
        json=offer,
    )
    assert missing_tok.status_code == 403
    assert missing_tok.json()["error"]["code"] == "INVALID_SEAT_TOKEN"

    wrong_tok = client.post(
        path + "/reply",
        headers={"X-Vendor-Seat-Token": "wrong-seat"},
        json=offer,
    )
    assert wrong_tok.status_code == 403
    assert wrong_tok.json()["error"]["code"] == "INVALID_SEAT_TOKEN"

    # Valid OFFER advances one buyer counter-turn cleanly
    counter = client.post(
        path + "/reply",
        headers=vendor_headers | {"Idempotency-Key": "counter"},
        json={
            **offer,
            "message": "Holding at $172 for 10-day delivery.",
        },
    )
    assert counter.status_code == 200
    checked_rounds = client.get(f"/api/v1/rfqs/{rfq_id}").json()["threads"]
    hu_thread = next(t for t in checked_rounds if t["id"] == thread_id)
    assert hu_thread["currentRound"] == 2
    assert hu_thread["status"] == "WaitingHuman"

    # Advancing clock +3m5s causes check-timeouts and late reply to enforce TimedOut + 409
    clock_box[0] = clock_box[0] + timedelta(minutes=3, seconds=5)
    timeout_res = client.post(f"/api/v1/rfqs/{rfq_id}/check-timeouts")
    assert timeout_res.status_code == 200
    assert timeout_res.json()["expiredThreadIds"] == [thread_id]
    assert timeout_res.json()["rfq"]["status"] == "PendingApproval"

    late_reply = client.post(
        path + "/reply",
        headers=vendor_headers | {"Idempotency-Key": "late"},
        json={
            "action": "OFFER",
            "unitPrice": 168.0,
            "deliveryDays": 9,
            "paymentTerms": "NET_30",
            "message": "Too late offer.",
            "turnRef": counter.json()["turnRef"],
        },
    )
    assert late_reply.status_code == 409
    assert late_reply.json()["error"]["code"] == "STATE_CONFLICT"

    checked = client.get(f"/api/v1/rfqs/{rfq_id}").json()
    assert checked["status"] == "PendingApproval"
    assert next(t for t in checked["threads"] if t["id"] == thread_id)["status"] == "TimedOut"

    approved = client.post(
        f"/api/v1/rfqs/{rfq_id}/decision",
        headers={"Idempotency-Key": "dec-after-timeout"},
        json={
            "decision": "APPROVE_RECOMMENDED",
            "reason": "Awarded after timeout",
            "expectedVersion": checked["version"],
        },
    )
    assert approved.status_code == 200
    with client.stream("GET", f"/api/v1/rfqs/{rfq_id}/stream") as final_stream:
        final_names = {
            json.loads(frame["data"])["eventType"]
            for frame in _parse_sse_frames("".join(final_stream.iter_text()))
        }
    assert "RFQ_STATUS_APPROVED" in final_names

    # Cleanup endpoint supports BOTH Vercel Cron GET Authorization Bearer and POST X-Cron-Secret
    denied_cron = client.get("/api/v1/internal/cleanup")
    assert denied_cron.status_code == 403
    ok_vercel_cron = client.get(
        "/api/v1/internal/cleanup",
        headers={"Authorization": "Bearer cron-ok"},
    )
    assert ok_vercel_cron.status_code == 200
    assert "deletedRows" in ok_vercel_cron.json()

    legacy_cron = client.build_request(
        "POST", "/api/v1/internal/cleanup", headers={"X-Cron-Secret": "cron-ok"}
    )
    del legacy_cron.headers["Authorization"]
    ok_post_cron = client.send(legacy_cron)
    assert ok_post_cron.status_code == 200


def test_telemetry_redacts_secrets_and_emits_structured_json(
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sanitized = redact_sensitive(
        {
            "rfqId": "rfq-9",
            "seat_token": "tok-12345",
            "apiKey": "key-value",
            "nested": [{"authorization": "Bearer abc.def.ghi"}],
            "err": "failed calling https://usr:pwd@db.example/neondb",
        }
    )
    assert sanitized["rfqId"] == "rfq-9"
    assert sanitized["seat_token"] == "[REDACTED]"
    assert sanitized["apiKey"] == "[REDACTED]"
    assert sanitized["nested"][0]["authorization"] == "[REDACTED]"
    assert "pwd" not in sanitized["err"]

    with caplog.at_level(logging.INFO, logger="aeris.audit"):
        line = emit_json_log(
            "vendor_reply",
            request_id="req-1",
            rfq_id="rfq-9",
            seat_token="do-not-leak",
        )
    parsed = json.loads(line)
    assert parsed["event"] == "vendor_reply"
    assert parsed["requestId"] == "req-1"
    assert parsed["rfqId"] == "rfq-9"
    assert parsed["seat_token"] == "[REDACTED]"
    assert "do-not-leak" not in line

    off_status = init_observability(Settings(llm_mode="mock"))
    assert off_status.langfuse_enabled is False
    assert off_status.sentry_enabled is False

    fake_langfuse = MagicMock()
    monkeypatch.setattr("app.telemetry.Langfuse", fake_langfuse)
    on_status = init_observability(
        Settings(
            llm_mode="mock",
            langfuse_public_key="lf-pub-local",
            langfuse_secret_key="lf-sec-local",
        )
    )
    assert on_status.langfuse_enabled is True
    fake_langfuse.assert_called_once()
    assert on_status.langfuse_client is fake_langfuse.return_value


def test_poll_buyer_events_short_circuits_and_authorizes(tmp_path: Path) -> None:
    from fastapi import FastAPI

    from app.api.dependencies import AppContainer
    from app.db.repository import InvalidBuyerCapabilityError

    with _build_client(tmp_path, db_name="poll.db") as client:
        demo_key = client.get("/api/v1/demos").json()[0]["key"]
        launched = client.post(
            "/api/v1/rfqs/demo",
            headers={"Idempotency-Key": "poll-launch"},
            json={"scenarioKey": demo_key},
        )
        rfq_id = launched.json()["id"]
        bearer = client.headers["Authorization"].removeprefix("Bearer ")
        digest = sha256(bearer.encode()).hexdigest()
        app_ref = client.app
        assert isinstance(app_ref, FastAPI)
        container: AppContainer = app_ref.state.container
        now = container.clock()

        status, events = container.repo.poll_buyer_events(rfq_id, digest, after_cursor=0, now=now)
        assert status == "Draft"
        assert len(events) == 1
        head = events[-1].cursor

        status_same, none_new = container.repo.poll_buyer_events(
            rfq_id, digest, after_cursor=head, now=now
        )
        assert status_same == "Draft"
        assert none_new == []

        with pytest.raises(InvalidBuyerCapabilityError):
            container.repo.poll_buyer_events(rfq_id, "wrong-digest", after_cursor=0, now=now)
