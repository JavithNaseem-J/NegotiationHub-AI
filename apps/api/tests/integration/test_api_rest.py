"""Integration tests for FastAPI core REST routes, schemas, CORS, and error envelopes."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from secrets import token_urlsafe
from time import perf_counter
from typing import Literal, cast

import pytest
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from alembic import command
from app.api.dependencies import AppContainer
from app.db.models import AuditEventRecord, NegotiationRoundRecord
from app.main import create_app
from app.settings import Settings


def _make_client(
    tmp_path: Path,
    *,
    ip_limit_per_hour: int = 30,
    daily_demo_limit: int = 200,
) -> TestClient:
    db_file = tmp_path / "api_rest.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    alembic_cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(alembic_cfg, "head")

    settings = Settings(
        database_url=db_url,
        llm_mode="mock",
        allowed_origins="http://localhost:5173,https://app.example.com",
        ip_limit_per_hour=ip_limit_per_hour,
        daily_demo_limit=daily_demo_limit,
    )
    client = TestClient(create_app(settings=settings))
    client.headers["Authorization"] = f"Bearer buy_{token_urlsafe(32)}"
    return client


def test_health_demos_cors_and_security_headers(tmp_path: Path) -> None:
    client = _make_client(tmp_path)

    health = client.get("/api/v1/health", headers={"Origin": "http://localhost:5173"})
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert health.json()["database"] == "ok"
    assert health.json()["llmMode"] == "mock"
    assert health.headers["x-content-type-options"] == "nosniff"
    assert health.headers["x-frame-options"] == "DENY"
    assert "strict-transport-security" in health.headers
    assert "content-security-policy" in health.headers
    assert "x-request-id" in health.headers
    assert health.headers["access-control-allow-origin"] == "http://localhost:5173"

    blocked_cors = client.get("/api/v1/demos", headers={"Origin": "https://evil.example"})
    assert blocked_cors.status_code == 200
    assert "access-control-allow-origin" not in blocked_cors.headers
    demos = blocked_cors.json()
    assert len(demos) >= 1
    assert "itemName" in demos[0]

    # Pointing engine to missing SQLite path returns 503 DB degraded
    bad_settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'nonexistent_dir' / 'x.db').as_posix()}"
    )
    bad_client = TestClient(create_app(settings=bad_settings))
    degraded = bad_client.get("/api/v1/health")
    assert degraded.status_code == 503
    assert degraded.json()["status"] == "degraded"


@pytest.mark.parametrize("configured", ["mock", "cerebras"])
def test_health_reports_effective_adapter_without_credentials(
    configured: Literal["mock", "cerebras"],
) -> None:
    settings = Settings(database_url="sqlite://", llm_mode=configured, cerebras_api_key=None)
    with TestClient(create_app(settings=settings)) as client:
        assert client.get("/api/v1/health").json()["llmMode"] == "mock"


def test_saved_rfq_mode_survives_adapter_change(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    draft = client.post(
        "/api/v1/rfqs/demo",
        headers={"Idempotency-Key": "record-mode"},
        json={"scenarioKey": "ergonomic-chairs"},
    )
    assert draft.status_code == 201
    base = f"/api/v1/rfqs/{draft.json()['id']}"
    assert client.post(base + "/execute").status_code == 200
    assert client.get(base).json()["inferenceMode"] == "mock"

    url = f"sqlite:///{(tmp_path / 'api_rest.db').as_posix()}"
    settings = Settings(database_url=url, llm_mode="cerebras", cerebras_api_key="test-placeholder")
    with TestClient(create_app(settings=settings)) as reopened:
        assert reopened.get("/api/v1/health").json()["llmMode"] == "cerebras"
        saved = reopened.get(base, headers=dict(client.headers))
        assert saved.status_code == 200
        assert saved.json()["inferenceMode"] == "mock"


@pytest.mark.parametrize(
    ("scenario_key", "expected_status"),
    [
        ("ergonomic-chairs", "PendingApproval"),
        ("corrugated-packaging", "PendingApproval"),
        ("warehouse-scanners", "PendingApproval"),
        ("developer-laptops", "PendingApproval"),
        ("industrial-label-rolls", "PendingApproval"),
        ("rush-safety-gloves", "NoDeal"),
    ],
)
def test_demo_catalog_outcomes(tmp_path: Path, scenario_key: str, expected_status: str) -> None:
    with _make_client(tmp_path) as client:
        catalog = client.get("/api/v1/demos", headers={"Authorization": ""})
        assert catalog.status_code == 200
        demos = {demo["key"]: demo for demo in catalog.json()}
        assert scenario_key in demos
        assert len(catalog.json()) == len(demos) == 6
        demo = demos[scenario_key]

        started = perf_counter()
        draft = client.post(
            "/api/v1/rfqs/demo",
            headers={"Idempotency-Key": scenario_key},
            json={"scenarioKey": scenario_key},
        )
        assert draft.status_code == 201
        assert draft.json()["status"] == "Draft"
        base = f"/api/v1/rfqs/{draft.json()['id']}"
        execution = client.post(f"{base}/execute")
        assert execution.status_code == 200
        assert execution.json()["workRemaining"] is False
        response = client.get(base)
        elapsed = perf_counter() - started
        assert response.status_code == 200
        snapshot = response.json()
        assert snapshot["status"] == expected_status
        assert snapshot["scenarioKey"] == scenario_key
        assert snapshot["inferenceMode"] == "mock"
        assert snapshot["scoringPreset"] == demo["defaultPreset"]
        assert snapshot["quantity"] == demo["quantity"]
        assert snapshot["winningThreadId"] is None
        assert {t["vendorKey"] for t in snapshot["threads"]} == {
            v["vendorKey"] for v in demo["vendors"]
        }

        rounds = {row["id"]: row for row in snapshot["rounds"]}
        assert rounds
        assert max(row["roundNumber"] for row in rounds.values()) <= 5
        assert any(event["eventType"] == "ROUND_RECORDED" for event in snapshot["events"])
        ranked = snapshot["rankedOffers"]
        if expected_status == "NoDeal":
            assert ranked == []
            assert {t["status"] for t in snapshot["threads"]} == {"WalkedAway"}
            blocked_threads = {
                row["threadId"]
                for row in rounds.values()
                if "EXCEEDS_MAX_BUDGET" in row["guardrailViolations"]
            }
            assert blocked_threads == {t["id"] for t in snapshot["threads"]}
            print(f"{scenario_key}: NoDeal, all {len(blocked_threads)} blocked, {elapsed:.2f}s")
            return

        assert ranked
        assert [offer["rank"] for offer in ranked] == list(range(1, len(ranked) + 1))
        scores = [offer["compositeScore"] for offer in ranked]
        assert scores == sorted(scores, reverse=True)
        for offer in ranked:
            assert offer["unitPrice"] <= demo["maxUnitPrice"]
            assert offer["deliveryDays"] <= demo["maxDeliveryDays"]
            assert offer["paymentTerms"] in demo["allowedPaymentTerms"]
            comparison = offer["comparison"]
            final = comparison["finalOffer"]
            assert rounds[final["roundId"]]["threadId"] == offer["threadId"]
            assert rounds[final["roundId"]]["guardrailStatus"] == "PASSED"
            first = comparison["roundOne"]
            assert first["roundNumber"] == 1
            assert rounds[first["roundId"]]["threadId"] == offer["threadId"]
            assert comparison["unitPriceSavings"] == pytest.approx(
                first["unitPrice"] - final["unitPrice"], abs=0.01
            )
        if scenario_key == "developer-laptops":
            assert ranked[0]["vendorKey"] == "circuit_direct"
            premium = next(t["id"] for t in snapshot["threads"] if t["vendorKey"] == "vertex_pro")
            assert all(offer["threadId"] != premium for offer in ranked)
            assert any(
                row["threadId"] == premium and "EXCEEDS_MAX_BUDGET" in row["guardrailViolations"]
                for row in rounds.values()
            )
        if scenario_key == "industrial-label-rolls":
            net_60, net_30 = ranked
            assert net_60["paymentTerms"] == "NET_60"
            assert net_30["paymentTerms"] == "NET_30"
            assert net_60["unitPrice"] == net_30["unitPrice"]
            assert net_60["deliveryDays"] == net_30["deliveryDays"]

        winner = ranked[0]
        comparison = winner["comparison"]
        savings_pct = 100 * comparison["unitPriceSavings"] / comparison["roundOne"]["unitPrice"]
        print(
            f"{scenario_key}: {expected_status}, {winner['vendorKey']}, "
            f"{savings_pct:.2f}% savings, {comparison['utilityImprovementPoints']:.2f} utility "
            f"points, {elapsed:.2f}s"
        )


@pytest.mark.parametrize(("mode", "expected"), [("cerebras", "mixed"), (None, None)])
def test_saved_rfq_handles_mixed_and_legacy_inference(
    tmp_path: Path, mode: str | None, expected: str | None
) -> None:
    client = _make_client(tmp_path)
    draft = client.post(
        "/api/v1/rfqs/demo",
        headers={"Idempotency-Key": "history-mode"},
        json={"scenarioKey": "ergonomic-chairs"},
    )
    base = f"/api/v1/rfqs/{draft.json()['id']}"
    assert client.post(base + "/execute").status_code == 200
    container = cast(AppContainer, cast(FastAPI, client.app).state.container)
    with container.session_factory.begin() as session:
        event = session.scalars(
            select(AuditEventRecord).where(
                AuditEventRecord.rfq_id == draft.json()["id"],
                AuditEventRecord.event_type == "ROUND_RECORDED",
            )
        ).first()
        assert event is not None
        payload = dict(event.payload)
        payload.pop("inference_mode")
        if mode is not None:
            payload["inference_mode"] = mode
        event.payload = payload
    assert client.get(base).json()["inferenceMode"] == expected


def test_demo_launch_idempotency_replay_without_burning_quota(tmp_path: Path) -> None:
    client = _make_client(tmp_path, ip_limit_per_hour=1, daily_demo_limit=5)
    demo_key = client.get("/api/v1/demos").json()[0]["key"]

    # Missing mandatory Idempotency-Key fails with 422 VALIDATION_ERROR
    no_key = client.post(
        "/api/v1/rfqs/demo",
        json={"scenarioKey": demo_key, "includeLiveHuman": False},
    )
    assert no_key.status_code == 422
    assert no_key.json()["error"]["code"] == "VALIDATION_ERROR"

    first = client.post(
        "/api/v1/rfqs/demo",
        json={"scenarioKey": demo_key, "includeLiveHuman": True},
        headers={"Idempotency-Key": "demo-idem-1"},
    )
    assert first.status_code == 201
    body1 = first.json()
    assert body1["status"] == "Draft"
    assert body1["liveSeatThreadId"]
    assert "seatTokenHash" not in first.text
    assert "liveSeatToken" not in body1

    # Replaying an owner's exact intent works at ip_limit=1 and returns a secret-free response.
    replay = client.post(
        "/api/v1/rfqs/demo",
        json={"scenarioKey": demo_key, "includeLiveHuman": True},
        headers={"Idempotency-Key": "demo-idem-1"},
    )
    assert replay.status_code == 201
    assert replay.json()["id"] == body1["id"]
    assert replay.json() == body1

    mismatch = client.post(
        "/api/v1/rfqs/demo",
        json={"scenarioKey": demo_key, "includeLiveHuman": False},
        headers={"Idempotency-Key": "demo-idem-1"},
    )
    assert mismatch.status_code == 422
    assert mismatch.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"

    missing = client.get("/api/v1/rfqs/does-not-exist")
    assert missing.status_code == 403
    err = missing.json()["error"]
    assert err["code"] == "INVALID_BUYER_CAPABILITY"
    assert "requestId" in err
    other_owner = {"Authorization": f"Bearer buy_{token_urlsafe(32)}"}
    existing = client.get(f"/api/v1/rfqs/{body1['id']}", headers=other_owner)
    unknown = client.get("/api/v1/rfqs/does-not-exist", headers=other_owner)
    assert existing.status_code == unknown.status_code == 403
    assert existing.json()["error"]["code"] == unknown.json()["error"]["code"] == err["code"]
    assert existing.json()["error"]["message"] == unknown.json()["error"]["message"]


def test_custom_rfq_validation_stream_decision_and_rerun_flow(tmp_path: Path) -> None:
    client = _make_client(tmp_path)

    # Single vendor rejected (< 2 minimum) and oversized payload rejected (> 32 KB)
    bad_payload = client.post(
        "/api/v1/rfqs",
        headers={"Idempotency-Key": "bad-1"},
        json={
            "itemName": "Standing Desks",
            "quantity": 50,
            "targetUnitPrice": 400.0,
            "maxUnitPrice": 350.0,
            "maxDeliveryDays": 10,
            "preferredPaymentTerm": "NET_30",
            "allowedPaymentTerms": ["NET_30"],
            "scoringPreset": "BALANCED",
            "vendors": [{"vendorKey": "v1", "vendorName": "Desk Co", "mode": "AI"}],
        },
    )
    assert bad_payload.status_code == 422
    assert bad_payload.json()["error"]["code"] == "VALIDATION_ERROR"

    huge = client.post(
        "/api/v1/rfqs",
        headers={"Idempotency-Key": "huge-1"},
        json={"itemName": "x" * 35_000},
    )
    assert huge.status_code == 413
    assert huge.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"

    valid_rfq = client.post(
        "/api/v1/rfqs",
        headers={"Idempotency-Key": "rfq-create-1"},
        json={
            "itemName": "Monitor Stands\x00",
            "quantity": 80,
            "targetUnitPrice": 70.0,
            "maxUnitPrice": 90.0,
            "maxDeliveryDays": 12,
            "preferredPaymentTerm": "NET_30",
            "allowedPaymentTerms": ["NET_30", "NET_15"],
            "scoringPreset": "CUSTOM",
            "customWeights": {"price": 50, "delivery": 30, "payment": 20},
            "vendors": [
                {"vendorKey": "v1", "mode": "AI"},
                {"vendorKey": "v2", "vendorName": "Ergo Direct", "mode": "AI"},
            ],
        },
    )
    assert valid_rfq.status_code == 201
    rfq = valid_rfq.json()
    assert rfq["itemName"] == "Monitor Stands"
    assert rfq["status"] == "Draft"

    # A Draft decision fails and rolls back the idempotency claim.
    early_decision = client.post(
        f"/api/v1/rfqs/{rfq['id']}/decision",
        headers={"Idempotency-Key": "dec-1"},
        json={"decision": "REJECT_ALL", "reason": "Too early", "expectedVersion": 1},
    )
    assert early_decision.status_code == 409
    assert early_decision.json()["error"]["code"] == "STATE_CONFLICT"

    # Execute separately, then replay the committed negotiation stream.
    assert client.post(f"/api/v1/rfqs/{rfq['id']}/execute").status_code == 200
    with client.stream("GET", f"/api/v1/rfqs/{rfq['id']}/stream") as stream_resp:
        assert stream_resp.status_code == 200
        _ = "".join(stream_resp.iter_text())

    ready = client.get(f"/api/v1/rfqs/{rfq['id']}").json()
    assert ready["status"] == "PendingApproval"
    assert len(ready["rankedOffers"]) == 2
    top_thread_id = ready["rankedOffers"][0]["threadId"]

    # Same Idempotency-Key "dec-1" was cleanly released when Draft check errored!
    no_deal = client.post(
        f"/api/v1/rfqs/{rfq['id']}/decision",
        headers={"Idempotency-Key": "dec-1"},
        json={
            "decision": "REJECT_ALL",
            "reason": "Need lower max ceiling",
            "expectedVersion": ready["version"],
        },
    )
    assert no_deal.status_code == 200
    assert no_deal.json()["status"] == "Rejected"

    locked = client.post(
        f"/api/v1/rfqs/{rfq['id']}/decision",
        headers={"Idempotency-Key": "dec-locked"},
        json={
            "decision": "SWITCH_AND_APPROVE",
            "selectedThreadId": top_thread_id,
            "reason": "Too late",
            "expectedVersion": no_deal.json()["version"],
        },
    )
    assert locked.status_code == 409
    assert locked.json()["error"]["code"] == "RFQ_IMMUTABLE"

    rejected_rerun = client.post(
        f"/api/v1/rfqs/{rfq['id']}/rerun",
        headers={"Idempotency-Key": "rerun-rejected"},
        json={"maxUnitPrice": 84.0},
    )
    assert rejected_rerun.status_code == 409

    blocked = client.post(
        "/api/v1/rfqs",
        headers={"Idempotency-Key": "recovery-parent"},
        json={
            "itemName": "Monitor Stands",
            "quantity": 80,
            "targetUnitPrice": 70.0,
            "maxUnitPrice": 70.0,
            "maxDeliveryDays": 12,
            "preferredPaymentTerm": "NET_30",
            "allowedPaymentTerms": ["NET_30", "NET_15"],
            "vendors": [{"vendorKey": "v1"}, {"vendorKey": "v2"}],
        },
    )
    assert blocked.status_code == 201
    rfq = blocked.json()
    assert client.post(f"/api/v1/rfqs/{rfq['id']}/execute").status_code == 200
    assert client.get(f"/api/v1/rfqs/{rfq['id']}").json()["status"] == "NoDeal"
    rerun = client.post(
        f"/api/v1/rfqs/{rfq['id']}/rerun",
        headers={"Idempotency-Key": "rerun-1"},
        json={"maxUnitPrice": 84.0},
    )
    assert rerun.status_code == 201
    rfq2 = rerun.json()
    assert rfq2["parentRfqId"] == rfq["id"]
    assert rfq2["maxUnitPrice"] == 84.0

    assert client.post(f"/api/v1/rfqs/{rfq2['id']}/execute").status_code == 200
    with client.stream("GET", f"/api/v1/rfqs/{rfq2['id']}/stream") as stream_resp2:
        _ = "".join(stream_resp2.iter_text())
    ready2 = client.get(f"/api/v1/rfqs/{rfq2['id']}").json()
    assert ready2["status"] == "PendingApproval"

    approved = client.post(
        f"/api/v1/rfqs/{rfq2['id']}/decision",
        headers={"Idempotency-Key": "dec-2"},
        json={
            "decision": "APPROVE_RECOMMENDED",
            "reason": "Approved Attempt 2 winner",
            "expectedVersion": ready2["version"],
        },
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "Approved"
    assert approved.json()["winningThreadId"] == ready2["rankedOffers"][0]["threadId"]


def test_rate_limit_429_retry_after_and_rightmost_proxy_ip(tmp_path: Path) -> None:
    client = _make_client(tmp_path, ip_limit_per_hour=1, daily_demo_limit=5)
    cast(FastAPI, client.app).state.container.clock = lambda: datetime(
        2026, 11, 28, 14, 59, tzinfo=UTC
    )
    demo_key = client.get("/api/v1/demos").json()[0]["key"]

    ok = client.post(
        "/api/v1/rfqs/demo",
        headers={
            "Idempotency-Key": "rl-1",
            "X-Forwarded-For": "spoof-a, 203.0.113.10",
        },
        json={"scenarioKey": demo_key},
    )
    assert ok.status_code == 201

    # Rotating spoofed leftmost IP still matches real rightmost proxy IP and hits 429
    limited = client.post(
        "/api/v1/rfqs/demo",
        headers={
            "Idempotency-Key": "rl-2",
            "X-Forwarded-For": "spoof-b, 203.0.113.10",
        },
        json={"scenarioKey": demo_key},
    )
    assert limited.status_code == 429
    err = limited.json()["error"]
    assert err["code"] == "RATE_LIMIT_EXCEEDED"
    assert err["details"]["retryAfterSeconds"] == 60
    assert limited.headers["retry-after"] == "60"


def test_cancel_rfq_transitions_draft_and_blocks_repeat_or_pending_approval(
    tmp_path: Path,
) -> None:
    client = _make_client(tmp_path)
    demos = client.get("/api/v1/demos").json()
    demo_key = demos[0]["key"]

    created = client.post(
        "/api/v1/rfqs/demo",
        headers={"Idempotency-Key": "cancel-create-1"},
        json={"scenarioKey": demo_key},
    )
    assert created.status_code == 201
    rfq_id = created.json()["id"]

    stale = client.post(
        f"/api/v1/rfqs/{rfq_id}/cancel",
        headers={"Idempotency-Key": "cancel-stale"},
        json={"expectedVersion": 99},
    )
    assert stale.status_code == 409

    cancelled = client.post(
        f"/api/v1/rfqs/{rfq_id}/cancel",
        headers={"Idempotency-Key": "cancel-ok-1"},
        json={"expectedVersion": 1, "reason": "Requirements changed"},
    )
    assert cancelled.status_code == 200
    body = cancelled.json()
    assert body["status"] == "Cancelled"
    assert body["decisionReason"] == "Requirements changed"
    assert body["version"] == 2

    replayed = client.post(
        f"/api/v1/rfqs/{rfq_id}/cancel",
        headers={"Idempotency-Key": "cancel-ok-1"},
        json={"expectedVersion": 1, "reason": "Requirements changed"},
    )
    assert replayed.status_code == 200
    assert replayed.json()["status"] == "Cancelled"

    repeat_new_key = client.post(
        f"/api/v1/rfqs/{rfq_id}/cancel",
        headers={"Idempotency-Key": "cancel-ok-2"},
        json={"expectedVersion": 2},
    )
    assert repeat_new_key.status_code == 409

    # PendingApproval RFQs must use /decision rather than /cancel.
    second = client.post(
        "/api/v1/rfqs/demo",
        headers={"Idempotency-Key": "cancel-create-2"},
        json={"scenarioKey": demo_key},
    )
    assert second.status_code == 201
    second_id = second.json()["id"]
    executed = client.post(f"/api/v1/rfqs/{second_id}/execute")
    assert executed.status_code == 200
    assert executed.json()["status"] == "PendingApproval"

    detail = client.get(f"/api/v1/rfqs/{second_id}").json()
    conflict = client.post(
        f"/api/v1/rfqs/{second_id}/cancel",
        headers={"Idempotency-Key": "cancel-pending"},
        json={"expectedVersion": detail["version"]},
    )
    assert conflict.status_code == 409


def test_http_request_id_persists_to_audit_events_and_rounds(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    demo_key = client.get("/api/v1/demos").json()[0]["key"]

    created = client.post(
        "/api/v1/rfqs/demo",
        headers={"Idempotency-Key": "reqid-create"},
        json={"scenarioKey": demo_key},
    )
    assert created.status_code == 201
    create_req_id = created.headers["X-Request-Id"]
    rfq_id = created.json()["id"]

    executed = client.post(f"/api/v1/rfqs/{rfq_id}/execute")
    assert executed.status_code == 200
    exec_req_id = executed.headers["X-Request-Id"]

    container = cast(AppContainer, cast(FastAPI, client.app).state.container)
    with container.session_factory() as session:
        audits = session.scalars(
            select(AuditEventRecord)
            .where(AuditEventRecord.rfq_id == rfq_id)
            .order_by(AuditEventRecord.id)
        ).all()
        rounds = session.scalars(
            select(NegotiationRoundRecord).where(NegotiationRoundRecord.rfq_id == rfq_id)
        ).all()

    assert audits[0].event_type == "RFQ_CREATED"
    assert audits[0].request_id == create_req_id
    assert rounds
    assert all(row.request_id == exec_req_id for row in rounds)


def test_production_cerebras_without_key_fails_loudly_and_token_usage_persists(
    tmp_path: Path,
) -> None:
    prod_missing = Settings(
        database_url=f"sqlite:///{(tmp_path / 'prod.db').as_posix()}",
        app_env="production",
        llm_mode="cerebras",
        cerebras_api_key=None,
    )
    with pytest.raises(RuntimeError, match="CEREBRAS_API_KEY"):
        create_app(settings=prod_missing)

    from app.ai.adapter import TokenUsage, TurnContext, TurnOutput
    from app.ai.mock_adapter import MockModelAdapter

    class _MeteredMockAdapter:
        inference_mode = "cerebras"

        def __init__(self) -> None:
            self._inner = MockModelAdapter()

        async def propose_turn(self, ctx: TurnContext) -> str:
            return await self._inner.propose_turn(ctx)

        async def propose_turn_with_usage(self, ctx: TurnContext) -> TurnOutput:
            raw = await self._inner.propose_turn(ctx)
            return TurnOutput(
                raw=raw,
                usage=TokenUsage(prompt_tokens=60, completion_tokens=30, total_tokens=90),
            )

    db_url = f"sqlite:///{(tmp_path / 'usage.db').as_posix()}"
    alembic_cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(alembic_cfg, "head")
    app = create_app(
        settings=Settings(database_url=db_url, llm_mode="mock"),
        model_adapter=_MeteredMockAdapter(),
    )
    with TestClient(app) as client:
        client.headers["Authorization"] = f"Bearer buy_{token_urlsafe(32)}"
        demo_key = client.get("/api/v1/demos").json()[0]["key"]
        created = client.post(
            "/api/v1/rfqs/demo",
            headers={"Idempotency-Key": "usage-launch"},
            json={"scenarioKey": demo_key},
        )
        rfq_id = created.json()["id"]
        assert client.post(f"/api/v1/rfqs/{rfq_id}/execute").status_code == 200
        detail = client.get(f"/api/v1/rfqs/{rfq_id}").json()
        assert detail["tokenUsage"]["totalTokens"] > 0
        assert (
            detail["tokenUsage"]["promptTokens"] + detail["tokenUsage"]["completionTokens"]
            == detail["tokenUsage"]["totalTokens"]
        )
