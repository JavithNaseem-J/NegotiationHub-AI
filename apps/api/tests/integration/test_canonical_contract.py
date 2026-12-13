"""Contract tests for snapshot hydration and cursor-based observation."""

import json
import sqlite3
from codecs import getincrementaldecoder
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, get_ident
from typing import Any
from unittest.mock import patch

import pytest
from alembic.config import Config
from pydantic import BaseModel
from sqlalchemy import event, select
from sqlalchemy.engine import Connection
from test_api_capabilities import _buyer, _client, _container, _launch
from test_api_stream import _parse_sse_frames

from alembic import command
from app.api.events import AuditEvent
from app.api.routes_stream import ExecutionResponse
from app.api.schemas import (
    DecisionRequest,
    LaunchReceipt,
    OfferComparison,
    RankedOfferResponse,
    RejectedOfferResponse,
    RerunRequest,
    RfqDetailResponse,
    VendorSeatResponse,
)
from app.api.wire import ErrorEnvelope
from app.db.models import IdempotencyKeyRecord
from app.db.repository import ImmutableRfqError, RfqBundle


def test_launch_snapshot_and_sse_have_a_shared_committed_cursor(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer = _buyer()
    with _client(tmp_path, clock) as client:
        rfq, _ = _launch(client, buyer, "canonical")
        base = f"/api/v1/rfqs/{rfq}"
        receipt = client.post(
            "/api/v1/rfqs/demo",
            headers=buyer | {"Idempotency-Key": "canonical"},
            json={"scenarioKey": "ergonomic-chairs", "includeLiveHuman": True},
        )
        assert set(receipt.json()) == {
            "id",
            "status",
            "parentRfqId",
            "itemName",
            "maxUnitPrice",
            "liveSeatThreadId",
            "liveSeatInviteVersion",
        }
        before = client.get(base, headers=buyer).json()
        assert before["lastEventCursor"] == 1
        assert client.post(base + "/execute", headers=buyer).json()["workRemaining"] is False
        snapshot = client.get(base, headers=buyer).json()
        response = client.get(base + "/stream", headers=buyer)
        assert response.headers["content-type"].startswith("text/event-stream")
        frames = _parse_sse_frames(response.text)
        assert all(frame["event"] == "audit" for frame in frames)
        events = [json.loads(frame["data"]) for frame in frames]
        assert len(events) == snapshot["lastEventCursor"]
        assert events[0]["eventType"] == "RFQ_CREATED"
        assert events[0]["payload"]["itemName"] == receipt.json()["itemName"]
        assert all(event.pop("delivery") == "replay" for event in events)
        assert events == snapshot["events"]
        assert set(events[0]) == {
            "eventId",
            "cursor",
            "rfqId",
            "threadId",
            "eventType",
            "createdAt",
            "payload",
        }
        assert [event["cursor"] for event in events] == list(range(1, len(events) + 1))
        reply = client.get(base + "/stream", headers=buyer | {"Last-Event-ID": frames[0]["id"]})
        assert _parse_sse_frames(reply.text) == frames[1:]


def test_replay_validates_cursor_scope_and_rejects_legacy_cursor(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer = _buyer()
    with _client(tmp_path, clock) as client:
        first, _ = _launch(client, buyer, "first")
        second, _ = _launch(client, buyer, "second")
        base = f"/api/v1/rfqs/{first}/stream"
        cross = client.get(base, headers=buyer | {"Last-Event-ID": f"v1:{second}:1"})
        assert cross.status_code == 422
        assert cross.json()["error"]["code"] == "INVALID_EVENT_CURSOR"
        assert client.get(base + "?after=2", headers=buyer).status_code == 422
        assert client.get(base + "?after_id=1", headers=buyer).status_code == 422
        assert client.get(base + "?after=1", headers=buyer).text == ""


def test_wire_fixtures_and_openapi_match_the_contract(tmp_path: Path) -> None:
    fixture_path = Path(__file__).resolve().parents[4] / "docs/design/fixtures/core-api-v1.json"
    examples = json.loads(fixture_path.read_text(encoding="utf-8"))
    models: dict[str, type[BaseModel]] = {
        "launchReceipt": LaunchReceipt,
        "buyerSnapshot": RfqDetailResponse,
        "executionResponse": ExecutionResponse,
        "vendorView": VendorSeatResponse,
        "invalidCursor": ErrorEnvelope,
        "rerunExample": RerunRequest,
    }
    for key, model in models.items():
        assert (
            model.model_validate(examples[key]).model_dump(mode="json", by_alias=True)
            == examples[key]
        )

    comparison_models: dict[str, type[BaseModel]] = {
        "rankedOffer": RankedOfferResponse,
        "missingRoundOne": OfferComparison,
        "closestRejectedOffer": RejectedOfferResponse,
    }
    for key, model in comparison_models.items():
        sample = examples["comparisonExamples"][key]
        assert model.model_validate(sample).model_dump(mode="json", by_alias=True) == sample
    for key in ("approveRecommended", "switchAndApprove", "rejectAll"):
        sample = examples["decisionExamples"][key]
        assert (
            DecisionRequest.model_validate(sample).model_dump(mode="json", by_alias=True) == sample
        )
    stale = examples["decisionExamples"]["staleVersion"]
    assert ErrorEnvelope.model_validate(stale).model_dump(mode="json", by_alias=True) == stale

    for key in ("replay", "liveLifecycle", "liveRound", "liveDecision"):
        frame = _parse_sse_frames(examples["sse"][key])[0]
        message = json.loads(frame["data"])
        assert message.pop("delivery") == ("replay" if key == "replay" else "live")
        assert AuditEvent.model_validate(message).model_dump(mode="json", by_alias=True) == message
    assert examples["sse"]["heartbeat"] == ": heartbeat\n\n"

    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    with _client(tmp_path, clock) as client:
        spec = client.get("/openapi.json").json()
        paths = spec["paths"]
        stream = paths["/api/v1/rfqs/{rfq_id}/stream"]["get"]
        assert set(stream["responses"]["200"]["content"]) == {"text/event-stream"}
        assert stream["security"] == [{"HTTPBearer": []}]
        assert stream["x-sse-data-schema"]["allOf"][0]["$ref"] == "#/components/schemas/AuditEvent"
        assert (
            spec["components"]["schemas"]["AuditEvent"]["discriminator"]["propertyName"]
            == "eventType"
        )
        assert stream["responses"]["422"]["content"]["application/json"]["schema"]["$ref"].endswith(
            "/ErrorEnvelope"
        )
        assert "expectedVersion" in spec["components"]["schemas"]["DecisionRequest"]["required"]
        assert (
            "closestRejectedOffers"
            in spec["components"]["schemas"]["RfqDetailResponse"]["required"]
        )
        assert (
            "closestRejectedOffers"
            not in spec["components"]["schemas"]["VendorSeatResponse"]["properties"]
        )
        launch = paths["/api/v1/rfqs/demo"]["post"]["responses"]["201"]
        assert launch["content"]["application/json"]["schema"]["$ref"].endswith("/LaunchReceipt")
        vendor_reply = paths["/api/v1/vendor-seats/{seat_id}/reply"]["post"]
        assert vendor_reply["security"] == [{"VendorSeatCapability": []}]
        assert next(
            parameter
            for parameter in vendor_reply["parameters"]
            if parameter["name"] == "Idempotency-Key"
        )["required"]
        accepts = vendor_reply["responses"]
        assert accepts["202"]["content"]["application/json"]["schema"]["$ref"].endswith(
            "/VendorSeatResponse"
        )
        missing = client.get("/api/v1/unavailable")
        assert missing.status_code == 404
        assert set(missing.json()["error"]) == {"code", "message", "details", "requestId"}
        assert missing.json()["error"]["code"] == "ROUTE_NOT_FOUND"
        bad_method = client.put("/api/v1/rfqs/demo")
        assert bad_method.status_code == 405 and "POST" in bad_method.headers["allow"]


def test_concurrent_writes_and_rollback_keep_the_cursor_gapless(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer = _buyer()
    with _client(tmp_path, clock) as client:
        first, _ = _launch(client, buyer, "first")
        second, _ = _launch(client, buyer, "second")
        container = _container(client)
        repo = container.repo
        inserted, release, competing = Event(), Event(), Event()

        def held_write() -> int:
            with container.session_factory.begin() as txn:
                event_id = repo.append_event(first, "FIRST_WRITE", {}, transaction=txn)
                inserted.set()
                assert release.wait(8)
                return event_id

        def competing_write() -> int:
            competing.set()
            return repo.append_event(first, "SECOND_WRITE", {})

        with ThreadPoolExecutor(2) as pool:
            holding = pool.submit(held_write)
            try:
                assert inserted.wait(6)
                waiting = pool.submit(competing_write)
                assert competing.wait(6) and not waiting.done()
                assert repo.observation_head(first) == ("Draft", 1)
                assert repo.list_events_after_cursor(first, 1) == []
            finally:
                release.set()
            first_id, second_id = holding.result(timeout=6), waiting.result(timeout=6)
        with pytest.raises(RuntimeError), container.session_factory.begin() as txn:
            repo.append_event(first, "ROLLED_BACK", {}, transaction=txn)
            raise RuntimeError("abort fixture transaction")
        assert repo.observation_head(first) == ("Draft", 3)
        repo.append_event(first, "THIRD_WRITE", {})
        tail = repo.list_events_after_cursor(first, 1)
        assert [(e.id, e.cursor) for e in tail[:2]] == [(first_id, 2), (second_id, 3)]
        assert tail[-1].cursor == 4 and tail[-1].event_type == "THIRD_WRITE"
        assert repo.observation_head(second) == ("Draft", 1)


def test_hydration_does_not_mix_commits_across_projection_queries(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer = _buyer()
    with _client(tmp_path, clock) as client:
        rfq, seat = _launch(client, buyer, "coherent")
        container = _container(client)
        with container.engine.connect() as conn:
            assert conn.exec_driver_sql("PRAGMA journal_mode=WAL").scalar() == "wal"
        repo = container.repo
        selected, release = Event(), Event()
        reader: list[int] = []

        def pause_after_rfq(
            _conn: Connection,
            _cursor: Any,
            statement: str,
            _params: Any,
            _context: Any,
            _executemany: bool,
        ) -> None:
            if reader == [get_ident()] and "FROM rfqs" in statement and not selected.is_set():
                selected.set()
                assert release.wait(8)

        def read_snapshot() -> RfqBundle:
            reader.append(get_ident())
            return repo.get_rfq_bundle(rfq)

        event.listen(container.engine, "after_cursor_execute", pause_after_rfq)
        try:
            with ThreadPoolExecutor(1) as pool:
                reading = pool.submit(read_snapshot)
                try:
                    assert selected.wait(6)
                    with container.session_factory.begin() as txn:
                        repo.transition_rfq_status(
                            rfq, expected_version=1, new_status="Negotiating", transaction=txn
                        )
                        repo.record_round(
                            rfq_id=rfq,
                            thread_id=seat,
                            round_number=1,
                            actor="BUYER_AI",
                            action="COUNTER_OFFER",
                            transaction=txn,
                        )
                        repo.set_human_deadline(
                            seat,
                            expected_version=1,
                            current_round=1,
                            deadline=clock[0],
                            transaction=txn,
                        )
                finally:
                    release.set()
                old = reading.result(timeout=8)
        finally:
            event.remove(container.engine, "after_cursor_execute", pause_after_rfq)
        current = repo.get_rfq_bundle(rfq)
        assert old.rfq.status == "Draft" and old.rfq.last_event_cursor == 1
        assert old.rounds == [] and len(old.events) == 1
        assert {t.status for t in old.threads} == {"Active"}
        assert current.rfq.status == "Negotiating"
        assert current.rfq.last_event_cursor == current.events[-1].cursor == 5
        assert len(current.rounds) == 1
        assert any(t.status == "WaitingHuman" for t in current.threads)


def test_replay_after_an_incomplete_utf8_frame_is_deduplicable(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer = _buyer()
    with _client(tmp_path, clock) as client:
        launched = client.post(
            "/api/v1/rfqs",
            headers=buyer | {"Idempotency-Key": "utf8"},
            json={
                "itemName": "Café Tools",
                "quantity": 10,
                "targetUnitPrice": 160,
                "maxUnitPrice": 180,
                "maxDeliveryDays": 10,
                "preferredPaymentTerm": "NET_30",
                "allowedPaymentTerms": ["NET_30"],
                "vendors": [{"vendorKey": "one"}, {"vendorKey": "two"}],
            },
        )
        assert launched.status_code == 201
        rfq = launched.json()["id"]
        stream = f"/api/v1/rfqs/{rfq}/stream"
        original = client.get(stream, headers=buyer).content
        split = original.index("é".encode()) + 1
        decoder = getincrementaldecoder("utf-8")()
        partial = decoder.decode(original[:split])
        assert "\n\n" not in partial
        assert "\ufffd" not in partial
        assert partial + decoder.decode(original[split:], final=True) == original.decode()
        fresh = client.get(stream + "?after=0", headers=buyer).content
        assert fresh == original
        frame = _parse_sse_frames(fresh.decode())[0]
        event = json.loads(frame["data"])
        duplicate = json.loads(_parse_sse_frames(original.decode())[0]["data"])
        assert (event["rfqId"], event["eventId"]) == (duplicate["rfqId"], duplicate["eventId"])
        assert client.get(stream, headers=buyer | {"Last-Event-ID": frame["id"]}).text == ""


def test_transport_heartbeat_and_new_activity_do_not_reclassify_replay(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer = _buyer()
    with _client(tmp_path, clock) as client:
        rfq, _ = _launch(client, buyer, "follow")
        path = f"/api/v1/rfqs/{rfq}/stream?follow=true"
        repo = _container(client).repo
        polled = Event()
        calls = 0
        native = repo.list_events_after_cursor

        def observed(rfq_id: str, cursor: int) -> list[Any]:
            nonlocal calls
            calls += 1
            if calls == 9:
                polled.set()
            return native(rfq_id, cursor)

        with (
            patch.object(repo, "list_events_after_cursor", side_effect=observed),
            ThreadPoolExecutor(1) as pool,
        ):
            stream = pool.submit(client.get, path, headers=buyer)
            assert polled.wait(5)
            repo.transition_rfq_status(rfq, expected_version=1, new_status="NoDeal")
            response = stream.result(timeout=7)
        assert ": heartbeat\n\n" in response.text
        frames = _parse_sse_frames(response.text)
        durable = [json.loads(frame["data"]) for frame in frames]
        assert [(event["cursor"], event["delivery"]) for event in durable] == [
            (1, "replay"),
            (2, "live"),
        ]
        with pytest.raises(ImmutableRfqError):
            repo.transition_rfq_status(rfq, expected_version=2, new_status="Negotiating")
        assert repo.observation_head(rfq) == ("NoDeal", 2)


def test_migration_backfills_per_rfq_history_and_keeps_old_ids(tmp_path: Path) -> None:
    path = tmp_path / "prior.db"
    config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{path.as_posix()}")
    command.upgrade(config, "003_durable_execution")
    with sqlite3.connect(path) as connection:
        for rfq in ("old-a", "old-b"):
            connection.execute(
                """
                INSERT INTO rfqs (
                    id,item_name,quantity,target_unit_price,max_unit_price,max_delivery_days,
                    preferred_payment_term,allowed_payment_terms,scoring_preset,
                    weight_price,weight_delivery,weight_payment,status,version,created_at,updated_at,
                    expires_at
                ) VALUES (?, 'Tools', 10, 160, 180, 10, 'NET_30', '["NET_30"]',
                          'BALANCED', 50, 30, 20, 'Draft', 1, '2026-12-01', '2026-12-01',
                          '2026-12-31')
                """,
                (rfq,),
            )
        connection.executemany(
            """
            INSERT INTO audit_events (id, rfq_id, event_type, payload, created_at)
            VALUES (?, ?, 'OLD_EVENT', '{"historical": true}', '2026-12-01')
            """,
            [(10, "old-a"), (11, "old-b"), (12, "old-a")],
        )
    command.upgrade(config, "head")
    with sqlite3.connect(path) as connection:
        assert connection.execute(
            "SELECT id, cursor, payload FROM audit_events ORDER BY id"
        ).fetchall() == [
            (10, 1, '{"historical": true}'),
            (11, 1, '{"historical": true}'),
            (12, 2, '{"historical": true}'),
        ]
        assert connection.execute("SELECT last_event_cursor FROM rfqs ORDER BY id").fetchall() == [
            (2,),
            (1,),
        ]
    command.downgrade(config, "003_durable_execution")
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT id FROM audit_events ORDER BY id").fetchall() == [
            (10,),
            (11,),
            (12,),
        ]


def test_owned_cached_pre_upgrade_responses_replay_in_canonical_shape(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer = _buyer()
    with _client(tmp_path, clock) as client:
        headers = buyer | {"Idempotency-Key": "legacy-launch"}
        scenario = {"scenarioKey": "ergonomic-chairs"}
        receipt = client.post("/api/v1/rfqs/demo", headers=headers, json=scenario).json()
        base = f"/api/v1/rfqs/{receipt['id']}"
        initial = client.get(base, headers=buyer).json()
        initial.pop("lastEventCursor")
        container = _container(client)
        with container.session_factory.begin() as txn:
            launch_cache = txn.scalars(select(IdempotencyKeyRecord)).one()
            launch_cache.response_body = initial
        assert client.post("/api/v1/rfqs/demo", headers=headers, json=scenario).json() == receipt

        assert client.post(base + "/execute", headers=buyer).status_code == 200
        decision_headers = buyer | {"Idempotency-Key": "legacy-decision"}
        decision = {
            "decision": "REJECT_ALL",
            "expectedVersion": client.get(base, headers=buyer).json()["version"],
        }
        final = client.post(base + "/decision", headers=decision_headers, json=decision).json()
        old = {
            key: value
            for key, value in final.items()
            if key not in {"lastEventCursor", "closestRejectedOffers"}
        }
        with container.session_factory.begin() as txn:
            decision_cache = txn.scalars(
                select(IdempotencyKeyRecord).where(
                    IdempotencyKeyRecord.endpoint == base + "/decision"
                )
            ).one()
            decision_cache.response_body = old
        replay = client.post(base + "/decision", headers=decision_headers, json=decision)
        assert replay.status_code == 200 and replay.json() == final
        transitions = [e for e in final["events"] if e["eventType"] == "RFQ_STATUS_REJECTED"]
        assert len(transitions) == 1


def test_legacy_events_preserve_ids_and_withhold_untyped_private_payloads(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer = _buyer()
    with _client(tmp_path, clock) as client:
        rfq, seat = _launch(client, buyer, "legacy-events")
        repo = _container(client).repo
        legacy = repo.append_event(rfq, "UNRECOGNIZED_EVENT", {"internal": "private-fixture"})
        provider = repo.append_event(
            rfq,
            "THREAD_ERROR",
            {"vendor_key": "live", "error": "provider-private-fixture", "raw_completions": {}},
            thread_id=seat,
        )
        snapshot = client.get(f"/api/v1/rfqs/{rfq}", headers=buyer)
        assert "private-fixture" not in snapshot.text
        unknown, error = snapshot.json()["events"][-2:]
        assert unknown["eventId"] == legacy and unknown["eventType"] == "LEGACY_EVENT"
        assert unknown["payload"] == {"originalType": "UNRECOGNIZED_EVENT"}
        assert error["eventId"] == provider
        assert error["payload"] == {"vendorKey": "live", "error": "Model provider unavailable."}
        assert repo.list_events_after_cursor(rfq, 1)[0].payload == {"internal": "private-fixture"}
