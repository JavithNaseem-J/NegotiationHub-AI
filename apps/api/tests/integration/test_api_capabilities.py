"""Security regressions for the anonymous owner and live vendor boundaries."""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from logging import INFO, getLogger
from pathlib import Path
from secrets import token_urlsafe
from threading import Barrier, Event
from typing import Any, cast
from unittest.mock import patch

import pytest
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Connection, event, select, update

from alembic import command
from app.ai.adapter import TurnContext
from app.ai.mock_adapter import MockModelAdapter
from app.api.dependencies import AppContainer
from app.api.schemas import serialize_vendor_seat
from app.db.models import AuditEventRecord, IdempotencyKeyRecord, RfqRecord, VendorThreadRecord
from app.db.repository import InvalidBuyerCapabilityError
from app.engine.graph import NegotiationEngine
from app.main import create_app
from app.settings import Settings


def _client(
    tmp_path: Path, clock: list[datetime], adapter: MockModelAdapter | None = None
) -> TestClient:
    url = f"sqlite:///{(tmp_path / 'security.db').as_posix()}"
    config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url)
    command.upgrade(config, "head")
    return TestClient(
        create_app(
            settings=Settings(database_url=url, llm_mode="mock"),
            clock=lambda: clock[0],
            model_adapter=adapter,
        )
    )


def _buyer() -> dict[str, str]:
    return {"Authorization": f"Bearer buy_{token_urlsafe(32)}"}


def _container(client: TestClient) -> AppContainer:
    return cast(AppContainer, cast(FastAPI, client.app).state.container)


def _launch(client: TestClient, headers: dict[str, str], key: str) -> tuple[str, str]:
    result = client.post(
        "/api/v1/rfqs/demo",
        headers=headers | {"Idempotency-Key": key},
        json={"scenarioKey": "ergonomic-chairs", "includeLiveHuman": True},
    )
    assert result.status_code == 201
    assert "liveSeatToken" not in result.json()
    assert result.headers["cache-control"] == "no-store"
    return result.json()["id"], result.json()["liveSeatThreadId"]


def _invite(
    client: TestClient,
    buyer: dict[str, str],
    rfq: str,
    seat: str,
    token: str | None,
    version: int,
) -> object:
    response = client.post(
        f"/api/v1/rfqs/{rfq}/vendor-seats/{seat}/invitation",
        headers=buyer,
        json={
            "expectedVersion": version,
            "tokenDigest": sha256(token.encode()).hexdigest() if token is not None else None,
        },
    )
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert set(response.json()) == {"seatId", "version", "expiresAt"}
    return response.json()


def test_cancelling_waiting_vendor_closes_turn_without_later_timeout(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer = _buyer()
    raw = f"vnd_{token_urlsafe(32)}"
    vendor = {"X-Vendor-Seat-Token": raw}
    with _client(tmp_path, clock) as client:
        rfq, seat = _launch(client, buyer, "cancel-waiting-launch")
        _invite(client, buyer, rfq, seat, raw, 0)
        base = f"/api/v1/rfqs/{rfq}"
        path = f"/api/v1/vendor-seats/{seat}"
        assert client.post(base + "/execute", headers=buyer).status_code == 200
        waiting = client.get(path, headers=vendor).json()
        assert waiting["status"] == "WaitingHuman"
        assert waiting["turnRef"]

        version = client.get(base, headers=buyer).json()["version"]
        cancelled = client.post(
            base + "/cancel",
            headers=buyer | {"Idempotency-Key": "cancel-waiting"},
            json={"expectedVersion": version},
        )
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "Cancelled"
        assert (
            next(t for t in cancelled.json()["threads"] if t["id"] == seat)["status"] == "Cancelled"
        )
        closed = client.get(path, headers=vendor)
        assert closed.status_code == 200
        assert closed.json()["status"] == "Cancelled"
        assert closed.json()["turnRef"] is None
        assert closed.json()["turnDeadlineAt"] is None
        assert (
            client.post(
                path + "/reply",
                headers=vendor | {"Idempotency-Key": "late-after-cancel"},
                json={"action": "WALK_AWAY", "turnRef": waiting["turnRef"]},
            ).status_code
            == 409
        )

        cursor = cancelled.json()["lastEventCursor"]
        clock[0] += timedelta(minutes=3, seconds=1)
        assert client.get(path, headers=vendor).json()["status"] == "Cancelled"
        checked = client.post(base + "/check-timeouts", headers=buyer)
        assert checked.status_code == 200
        assert checked.json()["expiredThreadIds"] == []
        final = client.get(base, headers=buyer).json()
        assert final["status"] == "Cancelled"
        assert final["lastEventCursor"] == cursor
        assert all(row["action"] != "TIMEOUT" for row in final["rounds"])

        # Existing records cancelled by older code can still contain an open turn.
        with _container(client).session_factory.begin() as session:
            session.execute(
                update(VendorThreadRecord)
                .where(VendorThreadRecord.id == seat)
                .values(
                    status="WaitingHuman",
                    turn_ref=waiting["turnRef"],
                    turn_deadline_at=datetime.fromisoformat(waiting["turnDeadlineAt"]),
                )
            )
        legacy_view = client.get(path, headers=vendor).json()
        assert legacy_view["status"] == "Cancelled"
        assert legacy_view["turnRef"] is None
        assert legacy_view["turnDeadlineAt"] is None
        legacy_buyer = client.get(base, headers=buyer).json()
        assert next(t for t in legacy_buyer["threads"] if t["id"] == seat)["status"] == "Cancelled"
        assert legacy_buyer["lastEventCursor"] == cursor
        assert all(row["action"] != "TIMEOUT" for row in legacy_buyer["rounds"])


def test_buyer_operations_require_resource_owner_and_cache_is_scoped(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer, other = _buyer(), _buyer()
    vendor_token = f"vnd_{token_urlsafe(32)}"
    with _client(tmp_path, clock) as client:
        denied_launch = client.post(
            "/api/v1/rfqs/demo",
            headers={"Idempotency-Key": "shared-launch"},
            json={"scenarioKey": "ergonomic-chairs"},
        )
        assert denied_launch.status_code == 403
        rfq, seat = _launch(client, buyer, "shared-launch")
        assert _launch(client, buyer, "shared-launch") == (rfq, seat)
        assert _launch(client, other, "shared-launch")[0] != rfq
        base = f"/api/v1/rfqs/{rfq}"
        for headers in (
            {},
            other,
            {"Authorization": f"Bearer {vendor_token}"},
            {"X-Vendor-Seat-Token": vendor_token},
        ):
            for method, path, payload in (
                ("GET", "", None),
                ("GET", "/stream", None),
                ("POST", "/execute", None),
                ("POST", "/check-timeouts", None),
                ("POST", "/decision", {"decision": "REJECT_ALL"}),
                ("POST", "/rerun", {}),
                ("POST", f"/vendor-seats/{seat}/invitation", {"expectedVersion": 0}),
                ("POST", "/owner/revoke", None),
            ):
                denied = client.request(method, base + path, headers=headers, json=payload)
                assert denied.status_code == 403
                assert denied.json()["error"]["code"] == "INVALID_BUYER_CAPABILITY"
                assert denied.headers["cache-control"] == "no-store"
        assert client.post(base + "/execute", headers=buyer).status_code == 200
        assert client.get(base + "/stream", headers=buyer).status_code == 200
        # The live seat times out before the buyer can decide.
        clock[0] += timedelta(minutes=4)
        assert client.post(base + "/check-timeouts", headers=buyer).status_code == 200
        decision_body = {
            "decision": "REJECT_ALL",
            "expectedVersion": client.get(base, headers=buyer).json()["version"],
        }
        decision_headers = buyer | {"Idempotency-Key": "decision"}
        assert (
            client.post(
                base + "/decision", headers=decision_headers, json=decision_body
            ).status_code
            == 200
        )
        locked_invitation = client.post(
            base + f"/vendor-seats/{seat}/invitation",
            headers=buyer,
            json={"expectedVersion": 0, "tokenDigest": sha256(vendor_token.encode()).hexdigest()},
        )
        assert locked_invitation.status_code == 409
        assert locked_invitation.json()["error"]["code"] == "RFQ_IMMUTABLE"
        assert client.post(base + "/owner/revoke", headers=buyer).status_code == 204
        assert (
            client.post(
                base + "/decision", headers=decision_headers, json=decision_body
            ).status_code
            == 403
        )
        clock[0] += timedelta(days=31)
        other_rfq = client.post(
            "/api/v1/rfqs/demo",
            headers=other | {"Idempotency-Key": "new"},
            json={"scenarioKey": "ergonomic-chairs"},
        )
        clock[0] += timedelta(days=30)
        assert (
            client.get(f"/api/v1/rfqs/{other_rfq.json()['id']}", headers=other).status_code == 403
        )


def test_vendor_invitation_retry_rotation_and_isolation(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer, other = _buyer(), _buyer()
    raw, rotated = (f"vnd_{token_urlsafe(32)}" for _ in range(2))
    vendor = {"X-Vendor-Seat-Token": raw}
    new_vendor = {"X-Vendor-Seat-Token": rotated}
    with _client(tmp_path, clock) as client:
        rfq, seat = _launch(client, buyer, "first")
        other_rfq, other_seat = _launch(client, other, "second")
        path = f"/api/v1/vendor-seats/{seat}"
        assert client.get(path, headers=vendor).status_code == 403
        first = _invite(client, buyer, rfq, seat, raw, 0)
        clock[0] += timedelta(minutes=1)
        assert _invite(client, buyer, rfq, seat, raw, 0) == first
        assert client.get(path, headers=vendor).status_code == 200
        assert client.get(path).status_code == 403
        assert client.get(path, headers=new_vendor).status_code == 403
        assert client.get(f"/api/v1/vendor-seats/{other_seat}", headers=vendor).status_code == 403
        assert client.get(f"/api/v1/vendor-seats/{other_seat}", headers=buyer).status_code == 403
        reused = client.post(
            f"/api/v1/rfqs/{other_rfq}/vendor-seats/{other_seat}/invitation",
            headers=other,
            json={"expectedVersion": 0, "tokenDigest": sha256(raw.encode()).hexdigest()},
        )
        assert reused.status_code == 409
        same_as_current = client.post(
            f"/api/v1/rfqs/{rfq}/vendor-seats/{seat}/invitation",
            headers=buyer,
            json={"expectedVersion": 1, "tokenDigest": sha256(raw.encode()).hexdigest()},
        )
        assert same_as_current.status_code == 409
        wrong_rfq = client.post(
            f"/api/v1/rfqs/{other_rfq}/vendor-seats/{seat}/invitation",
            headers=other,
            json={"expectedVersion": 1, "tokenDigest": None},
        )
        assert wrong_rfq.status_code == 403
        _invite(client, buyer, rfq, seat, rotated, 1)
        outdated = client.post(
            f"/api/v1/rfqs/{rfq}/vendor-seats/{seat}/invitation",
            headers=buyer,
            json={"expectedVersion": 0, "tokenDigest": sha256(raw.encode()).hexdigest()},
        )
        assert outdated.status_code == 409
        assert client.get(path, headers=vendor).status_code == 403
        assert client.get(path, headers=new_vendor).status_code == 200
        _invite(client, buyer, rfq, seat, None, 2)
        assert client.get(path, headers=new_vendor).status_code == 403
        _invite(client, buyer, rfq, seat, raw, 3)
        clock[0] += timedelta(hours=24)
        assert client.get(path, headers=vendor).status_code == 403
        with _container(client).session_factory() as session:
            rows = list(session.scalars(select(IdempotencyKeyRecord)))
            assert rows
            persisted = str([(r.idempotency_key, r.response_body) for r in rows])
            assert raw not in persisted and rotated not in persisted
            assert buyer["Authorization"] not in persisted


def test_scoped_reply_idempotency_stale_turn_and_legacy_path(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer = _buyer()
    raw = f"vnd_{token_urlsafe(32)}"
    vendor = {"X-Vendor-Seat-Token": raw}
    with _client(tmp_path, clock) as client:
        rfq, seat = _launch(client, buyer, "first")
        _invite(client, buyer, rfq, seat, raw, 0)
        base = f"/api/v1/rfqs/{rfq}"
        assert client.post(base + "/execute", headers=buyer).status_code == 200
        assert client.get(base + "/stream", headers=buyer).status_code == 200
        path = f"/api/v1/vendor-seats/{seat}"
        state = client.get(path, headers=vendor)
        assert state.status_code == 200
        assert set(state.json()) == {
            "seatId",
            "vendorName",
            "itemName",
            "quantity",
            "status",
            "round",
            "turnRef",
            "turnDeadlineAt",
            "buyerOffer",
            "transcript",
        }
        assert set(state.json()["buyerOffer"]) == {"unitPrice", "deliveryDays", "paymentTerms"}
        assert set(state.json()["transcript"][0]) == {
            "round",
            "actor",
            "action",
            "offer",
            "message",
            "outcome",
        }
        assert state.headers["cache-control"] == "no-store"
        offer = {
            "action": "OFFER",
            "turnRef": state.json()["turnRef"],
            "unitPrice": 172,
            "deliveryDays": 10,
            "paymentTerms": "NET_30",
        }
        legacy = client.post(base + f"/vendors/{seat}/reply", headers=vendor, json=offer)
        assert legacy.status_code == 404
        assert client.post(path + "/reply", headers=vendor, json=offer).status_code == 422
        reply_headers = vendor | {"Idempotency-Key": "reply"}
        first = client.post(path + "/reply", headers=reply_headers, json=offer)
        assert first.status_code == 200
        assert set(first.json()) == set(state.json())
        assert first.json()["turnRef"] != offer["turnRef"]
        assert (
            client.post(path + "/reply", headers=reply_headers, json=offer).json() == first.json()
        )
        wrong = client.post(path + "/reply", headers=reply_headers, json=offer | {"unitPrice": 173})
        assert wrong.status_code == 422
        stale = client.post(
            path + "/reply", headers=vendor | {"Idempotency-Key": "stale"}, json=offer
        )
        assert stale.status_code == 409
        snapshot = client.get(base, headers=buyer).json()
        assert sum(r["actor"] == "HUMAN_VENDOR" for r in snapshot["rounds"]) == 1
        _invite(client, buyer, rfq, seat, None, 1)
        assert client.post(path + "/reply", headers=reply_headers, json=offer).status_code == 403


@pytest.mark.parametrize("stage", ["Draft", "WaitingHuman", "TimedOut"])
def test_vendor_poll_reads_only_its_history_without_building_the_engine(
    tmp_path: Path, stage: str
) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer = _buyer()
    raw = f"vnd_{token_urlsafe(32)}"
    with _client(tmp_path, clock) as client:
        rfq, seat = _launch(client, buyer, "poll-budget")
        _invite(client, buyer, rfq, seat, raw, 0)
        if stage != "Draft":
            assert client.post(f"/api/v1/rfqs/{rfq}/execute", headers=buyer).status_code == 200
        if stage == "TimedOut":
            clock[0] += timedelta(minutes=3)
            assert (
                client.get(
                    f"/api/v1/vendor-seats/{seat}", headers={"X-Vendor-Seat-Token": raw}
                ).json()["status"]
                == "TimedOut"
            )
        container = _container(client)
        expected = serialize_vendor_seat(container.repo.get_rfq_bundle(rfq), seat).model_dump(
            mode="json", by_alias=True
        )
        statements: list[str] = []

        def count_selects(
            conn: Connection,
            cursor: Any,
            statement: str,
            parameters: Any,
            context: Any,
            executemany: bool,
        ) -> None:
            if statement.lstrip().upper().startswith("SELECT"):
                statements.append(statement)

        original_compile = NegotiationEngine._compile_graph
        event.listen(container.engine, "before_cursor_execute", count_selects)
        try:
            with patch.object(
                NegotiationEngine, "_compile_graph", autospec=True, side_effect=original_compile
            ) as compile_graph:
                response = client.get(
                    f"/api/v1/vendor-seats/{seat}", headers={"X-Vendor-Seat-Token": raw}
                )
                assert response.status_code == 200
                assert response.json() == expected
                assert len(statements) <= 4, f"Supplier poll performed {len(statements)} SELECTs"
                compile_graph.assert_not_called()
        finally:
            event.remove(container.engine, "before_cursor_execute", count_selects)
        assert not any("audit_events" in sql for sql in statements)
        round_reads = [sql for sql in statements if "FROM negotiation_rounds" in sql]
        assert len(round_reads) == 1
        assert "negotiation_rounds.thread_id =" in round_reads[0]


def test_fifth_round_timeout_stays_in_fifth_round_transcript(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer = _buyer()
    raw = f"vnd_{token_urlsafe(32)}"
    with _client(tmp_path, clock) as client:
        rfq, seat = _launch(client, buyer, "fifth-round-timeout")
        _invite(client, buyer, rfq, seat, raw, 0)
        assert client.post(f"/api/v1/rfqs/{rfq}/execute", headers=buyer).status_code == 200

        # Recreate a persisted fifth-round waiting turn without replaying prior offers.
        with _container(client).session_factory.begin() as session:
            session.execute(
                update(VendorThreadRecord)
                .where(VendorThreadRecord.id == seat)
                .values(current_round=5)
            )
        clock[0] += timedelta(minutes=3)
        response = client.get(f"/api/v1/vendor-seats/{seat}", headers={"X-Vendor-Seat-Token": raw})
        assert response.status_code == 200
        assert response.json()["transcript"][-1]["action"] == "TIMEOUT"
        assert response.json()["transcript"][-1]["round"] == 5

        bundle = _container(client).repo.get_rfq_bundle(rfq)
        timeout = next(
            row for row in bundle.rounds if row.thread_id == seat and row.action == "TIMEOUT"
        )
        assert timeout.round_number == 5
        event = next(row for row in bundle.events if row.event_type == "HUMAN_TIMEOUT")
        assert event.payload["round_number"] == 5


def test_vendor_read_recovers_interrupted_timeout_ranking_after_restart(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer = _buyer()
    raw = f"vnd_{token_urlsafe(32)}"
    vendor = {"X-Vendor-Seat-Token": raw}
    with _client(tmp_path, clock) as client:
        rfq, seat = _launch(client, buyer, "timeout-recovery")
        _invite(client, buyer, rfq, seat, raw, 0)
        base = f"/api/v1/rfqs/{rfq}"
        path = f"/api/v1/vendor-seats/{seat}"
        assert client.post(base + "/execute", headers=buyer).status_code == 200
        clock[0] += timedelta(minutes=3)
        container = _container(client)
        with (
            patch.object(
                container.repo, "append_event", side_effect=RuntimeError("Ranking interrupted")
            ),
            pytest.raises(RuntimeError, match="Ranking interrupted"),
        ):
            client.get(path, headers=vendor)
        before = container.repo.get_rfq_bundle(rfq)
        assert before.rfq.status == "Negotiating"
        assert next(t for t in before.threads if t.id == seat).status == "TimedOut"
        assert sum(row.action == "TIMEOUT" for row in before.rounds) == 1
        settings = container.settings
    with TestClient(create_app(settings=settings, clock=lambda: clock[0])) as restarted:
        for _ in range(2):
            response = restarted.get(path, headers=vendor)
            assert response.status_code == 200
            assert response.json()["status"] == "TimedOut"
            assert response.json()["turnRef"] is None
            assert response.json()["transcript"][-1]["action"] == "TIMEOUT"
        final = restarted.get(base, headers=buyer).json()
        assert final["status"] == "PendingApproval"
        assert sum(row["action"] == "TIMEOUT" for row in final["rounds"]) == 1
        assert sum(row["eventType"] == "RANKING_READY" for row in final["events"]) == 1
        assert seat not in [row["threadId"] for row in final["rankedOffers"]]


@pytest.mark.parametrize("vendor_read", [False, True])
def test_reply_and_timeout_cannot_both_consume_one_turn(tmp_path: Path, vendor_read: bool) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer = _buyer()
    raw = f"vnd_{token_urlsafe(32)}"
    vendor = {"X-Vendor-Seat-Token": raw}
    with _client(tmp_path, clock) as client:
        rfq, seat = _launch(client, buyer, "race")
        _invite(client, buyer, rfq, seat, raw, 0)
        base = f"/api/v1/rfqs/{rfq}"
        path = f"/api/v1/vendor-seats/{seat}"
        assert client.post(base + "/execute", headers=buyer).status_code == 200
        assert client.get(base + "/stream", headers=buyer).status_code == 200
        turn_ref = client.get(path, headers=vendor).json()["turnRef"]
        clock[0] += timedelta(minutes=3)
        barrier = Barrier(2)

        def reply() -> int:
            barrier.wait(timeout=5)
            return client.post(
                path + "/reply",
                headers=vendor | {"Idempotency-Key": "race"},
                json={"action": "WALK_AWAY", "turnRef": turn_ref},
            ).status_code

        def expire() -> int:
            barrier.wait(timeout=5)
            if vendor_read:
                return client.get(path, headers=vendor).status_code
            return client.post(base + "/check-timeouts", headers=buyer).status_code

        with ThreadPoolExecutor(2) as pool:
            replying, expiring = pool.submit(reply), pool.submit(expire)
            assert replying.result() == 409
            assert expiring.result() == 200
        snapshot = client.get(base, headers=buyer).json()
        assert sum(r["action"] == "TIMEOUT" for r in snapshot["rounds"]) == 1
        assert sum(e["eventType"] == "RANKING_READY" for e in snapshot["events"]) == 1
        assert all(r["actor"] != "HUMAN_VENDOR" for r in snapshot["rounds"])


class _BuyerProseProbe(MockModelAdapter):
    async def propose_turn(self, ctx: TurnContext) -> str:
        result = await super().propose_turn(ctx)
        if ctx.role == "BUYER_AI" and ctx.persona is None:
            payload = json.loads(result)
            payload["message"] = f"Internal review marker {ctx.buyer_rules.max_unit_price:.2f}"
            return json.dumps(payload)
        return result


def test_vendor_messages_use_published_terms_and_templates(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer = _buyer()
    raw = f"vnd_{token_urlsafe(32)}"
    vendor = {"X-Vendor-Seat-Token": raw}
    with _client(tmp_path, clock, _BuyerProseProbe()) as client:
        rfq, seat = _launch(client, buyer, "prose")
        _invite(client, buyer, rfq, seat, raw, 0)
        base = f"/api/v1/rfqs/{rfq}"
        path = f"/api/v1/vendor-seats/{seat}"
        assert client.post(base + "/execute", headers=buyer).status_code == 200
        assert client.get(base + "/stream", headers=buyer).status_code == 200
        assert "Internal review marker 180.00" in client.get(base, headers=buyer).text
        view = client.get(path, headers=vendor)
        assert view.status_code == 200
        assert "Internal review marker" not in view.text
        assert "180.0" not in view.text
        assert view.json()["transcript"][0]["message"] == "Buyer sent a counteroffer."
        logger = getLogger("aeris.audit")
        with (
            caplog.at_level(INFO, logger=logger.name),
            patch.object(logger, "handlers", [caplog.handler]),
        ):
            blocked = client.post(
                path + "/reply",
                headers=vendor | {"Idempotency-Key": "blocked"},
                json={
                    "action": "OFFER",
                    "turnRef": view.json()["turnRef"],
                    "unitPrice": 500,
                    "deliveryDays": 20,
                    "paymentTerms": "UPFRONT",
                },
            )
        assert blocked.status_code == 200
        assert "Internal review marker" not in blocked.text
        assert "180.0" not in blocked.text and "guardrailViolations" not in blocked.text
        assert any(
            item["actor"] == "VENDOR" and item["outcome"] == "NOT_ACCEPTED"
            for item in blocked.json()["transcript"]
        )
        logs = caplog.text
        assert "human_vendor_reply" in logs
        assert "Internal review marker" not in logs
        assert raw not in logs and buyer["Authorization"] not in logs


class _BuyerCounterAtPriceCeiling(MockModelAdapter):
    async def propose_turn(self, ctx: TurnContext) -> str:
        return json.dumps(
            {
                "action": "COUNTER_OFFER",
                "unit_price": (
                    ctx.buyer_rules.max_unit_price
                    if ctx.role == "BUYER_AI"
                    else ctx.buyer_rules.target_unit_price
                ),
                "delivery_days": 5,
                "payment_terms": "NET_30",
                "message": "Offer for the requested supplies.",
            }
        )


def test_rounded_over_ceiling_counter_stays_out_of_vendor_view_and_ranking(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer = _buyer()
    vendor_credential = f"vnd_{token_urlsafe(32)}"
    with _client(tmp_path, clock, _BuyerCounterAtPriceCeiling()) as client:
        draft = client.post(
            "/api/v1/rfqs",
            headers=buyer | {"Idempotency-Key": "fractional-cent-ceiling"},
            json={
                "itemName": "Office supplies",
                "quantity": 100,
                "targetUnitPrice": 1.0,
                "maxUnitPrice": 1.006,
                "maxDeliveryDays": 10,
                "preferredPaymentTerm": "NET_30",
                "allowedPaymentTerms": ["NET_30"],
                "vendors": [
                    {"vendorKey": "simulated"},
                    {"vendorKey": "live", "mode": "LIVE_HUMAN"},
                ],
            },
        )
        assert draft.status_code == 201
        rfq = draft.json()["id"]
        seat = draft.json()["liveSeatThreadId"]
        _invite(client, buyer, rfq, seat, vendor_credential, 0)

        base = f"/api/v1/rfqs/{rfq}"
        assert client.post(base + "/execute", headers=buyer).status_code == 200
        vendor_view = client.get(
            f"/api/v1/vendor-seats/{seat}",
            headers={"X-Vendor-Seat-Token": vendor_credential},
        )
        assert vendor_view.status_code == 200
        view = vendor_view.json()
        assert view["buyerOffer"] is None
        assert view["transcript"]
        assert all(entry["offer"] is None for entry in view["transcript"])

        response = client.get(base, headers=buyer)
        assert response.status_code == 200
        snapshot = response.json()
        assert snapshot["status"] == "NoDeal"
        assert snapshot["rankedOffers"] == []
        buyer_rounds = [rnd for rnd in snapshot["rounds"] if rnd["actor"] == "BUYER_AI"]
        assert len(buyer_rounds) == 2
        for rnd in buyer_rounds:
            assert rnd["action"] == "BLOCKED"
            assert rnd["guardrailStatus"] == "BLOCKED"
            assert rnd["guardrailViolations"] == ["EXCEEDS_MAX_BUDGET"]
            assert rnd["unitPrice"] is None


def test_launch_atomicity_and_buyer_sse_preflight(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer = _buyer()
    with _client(tmp_path, clock) as client:
        container = _container(client)
        # A write failure after RFQ insertion must roll back the RFQ, quota, and claim together.
        with (
            patch.object(container.repo, "complete_idempotency", side_effect=RuntimeError),
            pytest.raises(RuntimeError),
        ):
            client.post(
                "/api/v1/rfqs/demo",
                headers=buyer | {"Idempotency-Key": "atomic"},
                json={"scenarioKey": "ergonomic-chairs", "includeLiveHuman": True},
            )
        with container.session_factory() as session:
            assert session.scalars(select(RfqRecord.id)).all() == []
            assert session.scalars(select(IdempotencyKeyRecord.idempotency_key)).all() == []
        rfq, seat = _launch(client, buyer, "atomic")
        assert _launch(client, buyer, "atomic") == (rfq, seat)
        stream = f"/api/v1/rfqs/{rfq}/stream"
        preflight = client.options(
            stream,
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "Authorization, Last-Event-ID",
            },
        )
        assert preflight.status_code == 200
        assert "authorization" in preflight.headers["access-control-allow-headers"].lower()
        assert "last-event-id" in preflight.headers["access-control-allow-headers"].lower()
        assert "access-control-allow-credentials" not in preflight.headers
        response = client.get(stream, headers=buyer | {"Origin": "http://localhost:5173"})
        assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
        assert response.headers["content-type"].startswith("text/event-stream")
        assert "no-store" in response.headers["cache-control"]
        assert "set-cookie" not in response.headers
        raw = f"vnd_{token_urlsafe(32)}"
        _invite(client, buyer, rfq, seat, raw, 0)
        assert client.post(f"/api/v1/rfqs/{rfq}/owner/revoke", headers=buyer).status_code == 204
        denied_replay = client.post(
            "/api/v1/rfqs/demo",
            headers=buyer | {"Idempotency-Key": "atomic"},
            json={"scenarioKey": "ergonomic-chairs", "includeLiveHuman": True},
        )
        assert denied_replay.status_code == 403
        assert (
            client.get(
                f"/api/v1/vendor-seats/{seat}",
                headers={"X-Vendor-Seat-Token": raw},
            ).status_code
            == 403
        )


class _HoldSecondBuyerTurn(MockModelAdapter):
    def __init__(self) -> None:
        super().__init__()
        self.started = Event()
        self.release = Event()

    async def propose_turn(self, ctx: TurnContext) -> str:
        if ctx.role == "BUYER_AI" and ctx.persona is None and ctx.round_number == 2:
            self.started.set()
            if not await asyncio.to_thread(self.release.wait, 8):
                raise RuntimeError("Test did not release the buyer turn")
        return await super().propose_turn(ctx)


def test_inflight_reply_owns_turn_before_model_call(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer = _buyer()
    raw = f"vnd_{token_urlsafe(32)}"
    vendor = {"X-Vendor-Seat-Token": raw}
    adapter = _HoldSecondBuyerTurn()
    with _client(tmp_path, clock, adapter) as client:
        rfq, seat = _launch(client, buyer, "hold")
        _invite(client, buyer, rfq, seat, raw, 0)
        base = f"/api/v1/rfqs/{rfq}"
        path = f"/api/v1/vendor-seats/{seat}"
        assert client.post(base + "/execute", headers=buyer).status_code == 200
        assert client.get(base + "/stream", headers=buyer).status_code == 200
        state = client.get(path, headers=vendor).json()
        body = {
            "action": "OFFER",
            "turnRef": state["turnRef"],
            "unitPrice": 172,
            "deliveryDays": 10,
            "paymentTerms": "NET_30",
        }
        clock[0] += timedelta(minutes=2, seconds=55)
        with ThreadPoolExecutor(1) as pool:
            submitted = pool.submit(
                client.post,
                path + "/reply",
                headers=vendor | {"Idempotency-Key": "hold"},
                json=body,
            )
            try:
                assert adapter.started.wait(timeout=5)
                repeated = client.post(
                    path + "/reply", headers=vendor | {"Idempotency-Key": "hold"}, json=body
                )
                assert repeated.status_code == 409
                assert repeated.json()["error"]["code"] == "IN_FLIGHT"
                clock[0] += timedelta(seconds=10)
                timeout = client.post(base + "/check-timeouts", headers=buyer).json()
                assert timeout["expiredThreadIds"] == []
                other_key = client.post(
                    path + "/reply", headers=vendor | {"Idempotency-Key": "other"}, json=body
                )
                assert other_key.status_code == 409
                processing = client.get(path, headers=vendor).json()
                assert processing["status"] == "ProcessingHuman"
                assert processing["turnRef"] is None and processing["turnDeadlineAt"] is None
            finally:
                adapter.release.set()
            first = submitted.result()
        assert first.status_code == 200
        assert first.json()["turnRef"] != state["turnRef"]
        assert datetime.fromisoformat(first.json()["turnDeadlineAt"]) == clock[0] + timedelta(
            minutes=3
        )


def test_cancellation_closes_processing_reply_and_releases_its_key(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer = _buyer()
    raw = f"vnd_{token_urlsafe(32)}"
    vendor = {"X-Vendor-Seat-Token": raw}
    adapter = _HoldSecondBuyerTurn()
    with _client(tmp_path, clock, adapter) as client:
        rfq, seat = _launch(client, buyer, "cancel-processing-launch")
        _invite(client, buyer, rfq, seat, raw, 0)
        base = f"/api/v1/rfqs/{rfq}"
        path = f"/api/v1/vendor-seats/{seat}"
        assert client.post(base + "/execute", headers=buyer).status_code == 200
        turn_ref = client.get(path, headers=vendor).json()["turnRef"]
        body = {
            "action": "OFFER",
            "turnRef": turn_ref,
            "unitPrice": 172,
            "deliveryDays": 10,
            "paymentTerms": "NET_30",
        }
        with ThreadPoolExecutor(1) as pool:
            submitted = pool.submit(
                client.post,
                path + "/reply",
                headers=vendor | {"Idempotency-Key": "cancel-processing"},
                json=body,
            )
            try:
                assert adapter.started.wait(timeout=5)
                version = client.get(base, headers=buyer).json()["version"]
                cancelled = client.post(
                    base + "/cancel",
                    headers=buyer | {"Idempotency-Key": "cancel-processing-rfq"},
                    json={"expectedVersion": version},
                )
                assert cancelled.status_code == 200
                assert client.get(path, headers=vendor).json()["status"] == "Cancelled"
            finally:
                adapter.release.set()
            assert submitted.result().status_code == 409
        retry = client.post(
            path + "/reply",
            headers=vendor | {"Idempotency-Key": "cancel-processing"},
            json=body,
        )
        assert retry.status_code == 409
        assert retry.json()["error"]["code"] == "STATE_CONFLICT"


def test_open_buyer_stream_rechecks_revocation(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer = _buyer()
    with _client(tmp_path, clock) as client:
        rfq, _ = _launch(client, buyer, "stream")
        path = f"/api/v1/rfqs/{rfq}"
        assert client.post(path + "/execute", headers=buyer).status_code == 200
        assert client.get(path + "/stream", headers=buyer).status_code == 200
        repo = _container(client).repo
        active, denied = Event(), Event()
        list_events, authorize = repo.list_events_after_cursor, repo.authorize_buyer

        def observed_events(rfq_id: str, after_id: int = 0) -> list[AuditEventRecord]:
            events = list_events(rfq_id, after_id)
            active.set()
            return events

        def observed_auth(rfq_id: str, digest: str, *, now: datetime) -> None:
            try:
                authorize(rfq_id, digest, now=now)
            except InvalidBuyerCapabilityError:
                denied.set()
                raise

        with (
            patch.object(repo, "list_events_after_cursor", side_effect=observed_events),
            patch.object(repo, "authorize_buyer", side_effect=observed_auth),
            ThreadPoolExecutor(1) as pool,
        ):
            stream = pool.submit(client.get, path + "/stream?follow=true", headers=buyer)
            assert active.wait(timeout=5)
            assert client.post(path + "/owner/revoke", headers=buyer).status_code == 204
            assert stream.result(timeout=8).status_code == 200
            assert denied.is_set()
