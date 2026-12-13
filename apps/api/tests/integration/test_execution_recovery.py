"""Recovery evidence for the execution and observation boundary."""

import asyncio
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from multiprocessing import get_context
from os import _exit
from pathlib import Path
from secrets import token_urlsafe
from threading import Event
from typing import Any, cast
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.types import Message, Scope
from test_api_capabilities import _buyer, _client, _container, _invite, _launch

from app.ai.adapter import TurnContext
from app.ai.mock_adapter import MockModelAdapter
from app.api.dependencies import AppContainer
from app.api.routes_stream import _personas_for_rfq
from app.db.repository import EXECUTION_LEASE_SECONDS, StaleExecutionError
from app.engine.graph import NegotiationEngine
from app.main import create_app
from app.settings import Settings


def _launch_ai(client: TestClient, buyer: dict[str, str]) -> str:
    reply = client.post(
        "/api/v1/rfqs/demo",
        headers=buyer | {"Idempotency-Key": "recover-ai"},
        json={"scenarioKey": "ergonomic-chairs"},
    )
    assert reply.status_code == 201
    return str(reply.json()["id"])


def _assert_unique_history(snapshot: dict[str, Any]) -> None:
    keys = [
        (row["threadId"], row["roundNumber"], row["actor"])
        for row in snapshot["rounds"]
        if row["actor"] != "SYSTEM"
    ]
    audits = [
        (event["threadId"], event["payload"]["roundNumber"], event["payload"]["actor"])
        for event in snapshot["events"]
        if event["eventType"] == "ROUND_RECORDED"
    ]
    assert len(keys) == len(set(keys))
    assert Counter(audits) == Counter(keys)


class _HeldAdapter(MockModelAdapter):
    def __init__(self) -> None:
        super().__init__()
        self.started, self.release = Event(), Event()

    async def propose_turn(self, ctx: TurnContext) -> str:
        self.started.set()
        if not await asyncio.to_thread(self.release.wait, 12):
            raise RuntimeError("Fixture did not release the model")
        return await super().propose_turn(ctx)


async def _observe(app: FastAPI, path: str, authorization: str, *, disconnect: bool) -> list[bytes]:
    body_seen = asyncio.Event()
    bodies: list[bytes] = []
    sent_request = False
    scope: Scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": b"follow=true" if disconnect else b"",
        "headers": [(b"authorization", authorization.encode())],
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    }

    async def receive() -> Message:
        nonlocal sent_request
        if not sent_request:
            sent_request = True
            return {"type": "http.request", "body": b"", "more_body": False}
        if disconnect:
            await body_seen.wait()
            return {"type": "http.disconnect"}
        await asyncio.Future[None]()
        raise RuntimeError("A finite stream should close without another request message")

    async def send(message: Message) -> None:
        if message["type"] == "http.response.body" and message.get("body"):
            bodies.append(message["body"])
            body_seen.set()

    await asyncio.wait_for(app(scope, receive, send), 5)
    return bodies


def test_stream_observes_draft_and_owned_execute_starts_run(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer = _buyer()
    with _client(tmp_path, clock) as client:
        rfq, _ = _launch(client, buyer, "recovery")
        base = f"/api/v1/rfqs/{rfq}"
        assert client.get(base + "/stream", headers=buyer).status_code == 200
        assert client.get(base, headers=buyer).json()["status"] == "Draft"
        assert client.post(base + "/execute").status_code == 403
        execution = client.post(base + "/execute", headers=buyer)
        assert execution.status_code == 200
        state = client.get(base, headers=buyer).json()
        assert state["status"] == "Negotiating"
        assert any(t["status"] == "WaitingHuman" for t in state["threads"])
        assert len(state["rounds"]) > 1


def test_buyer_walk_away_receipt_recovers_after_ranking_interruption(tmp_path: Path) -> None:
    class BuyerExitAdapter(MockModelAdapter):
        async def propose_turn(self, ctx: TurnContext) -> str:
            if ctx.role == "BUYER_AI" and not ctx.vendor_key and ctx.round_number == 2:
                return json.dumps(
                    {
                        "action": "WALK_AWAY",
                        "unit_price": None,
                        "delivery_days": None,
                        "payment_terms": None,
                        "message": "Buyer declines further negotiation.",
                    }
                )
            return await super().propose_turn(ctx)

    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer = _buyer()
    raw = f"vnd_{token_urlsafe(32)}"
    vendor = {"X-Vendor-Seat-Token": raw}
    with _client(tmp_path, clock, BuyerExitAdapter()) as client:
        rfq, seat = _launch(client, buyer, "walk-away-recovery")
        _invite(client, buyer, rfq, seat, raw, 0)
        base = f"/api/v1/rfqs/{rfq}"
        path = f"/api/v1/vendor-seats/{seat}"
        assert client.post(base + "/execute", headers=buyer).status_code == 200
        view = client.get(path, headers=vendor).json()
        payload = {
            "turnRef": view["turnRef"],
            "action": "OFFER",
            "unitPrice": 165,
            "deliveryDays": 10,
            "paymentTerms": "NET_30",
        }
        repo = _container(client).repo
        with (
            patch.object(repo, "append_event", side_effect=RuntimeError("Ranking interrupted")),
            pytest.raises(RuntimeError, match="Ranking interrupted"),
        ):
            client.post(
                path + "/reply",
                headers=vendor | {"Idempotency-Key": "exit-reply"},
                json=payload,
            )
        before = client.get(base, headers=buyer).json()
        assert next(t for t in before["threads"] if t["id"] == seat)["status"] == "WalkedAway"
        settings = _container(client).settings

    with TestClient(create_app(settings=settings, clock=lambda: clock[0])) as restarted:
        assert restarted.post(base + "/execute", headers=buyer).status_code == 200
        receipt = restarted.post(
            path + "/reply",
            headers=vendor | {"Idempotency-Key": "exit-reply"},
            json=payload,
        )
        assert receipt.status_code == 200
        assert receipt.json()["status"] == "WalkedAway"
        assert receipt.json()["turnRef"] is None
        assert receipt.json()["transcript"][-1]["action"] == "WALK_AWAY"
        final = restarted.get(base, headers=buyer).json()
        assert final["status"] == "PendingApproval"
        assert seat not in [offer["threadId"] for offer in final["rankedOffers"]]
        assert final["rounds"] == before["rounds"]
        _assert_unique_history(final)


def test_concurrent_starters_and_disconnected_observer_leave_execution_owned(
    tmp_path: Path,
) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer, adapter = _buyer(), _HeldAdapter()
    with _client(tmp_path, clock, adapter) as client, ThreadPoolExecutor(1) as pool:
        rfq = _launch_ai(client, buyer)
        base = f"/api/v1/rfqs/{rfq}"
        executing = pool.submit(client.post, base + "/execute", headers=buyer)
        try:
            assert adapter.started.wait(6)
            rival = client.post(base + "/execute", headers=buyer)
            assert rival.status_code == 409
            assert rival.json()["error"]["code"] == "IN_FLIGHT"

            async def observe_both() -> tuple[list[bytes], list[bytes]]:
                app = cast(FastAPI, client.app)
                first, second = await asyncio.gather(
                    _observe(app, base + "/stream", buyer["Authorization"], disconnect=True),
                    _observe(app, base + "/stream", buyer["Authorization"], disconnect=False),
                )
                return first, second

            disconnected, second = asyncio.run(observe_both())
            assert any(b"RFQ_CREATED" in message for message in disconnected)
            assert any(b"RFQ_CREATED" in message for message in second)
            assert not executing.done()
        finally:
            adapter.release.set()
        assert executing.result(timeout=12).status_code == 200
        final = client.get(base, headers=buyer).json()
        assert final["status"] == "PendingApproval"
        _assert_unique_history(final)


class _ExitDuringModel(MockModelAdapter):
    def __init__(self, boundary: str) -> None:
        super().__init__(fault_modes={"alpha_supply": "walk_away"} if boundary == "model" else None)
        self.boundary = boundary

    async def propose_turn(self, ctx: TurnContext) -> str:
        if ctx.role == "BUYER_AI" and (
            self.boundary == "model" or (self.boundary == "reply" and ctx.round_number == 2)
        ):
            await asyncio.sleep(0.1)
            _exit(37)
        return await super().propose_turn(ctx)


def _crash_worker(
    db_url: str,
    now: datetime,
    rfq: str,
    boundary: str,
    vendor_request: tuple[str, dict[str, str], dict[str, Any]] | None,
) -> None:
    app = create_app(
        settings=Settings(database_url=db_url, llm_mode="mock"),
        clock=lambda: now,
        model_adapter=_ExitDuringModel(boundary),
    )
    container = cast(AppContainer, app.state.container)
    if vendor_request is not None:
        path, headers, body = vendor_request
        with TestClient(app) as client:
            client.post(path, headers=headers, json=body)
        return
    bundle = container.repo.get_rfq_bundle(rfq)
    engine = container.build_engine(personas_by_key=_personas_for_rfq(bundle.rfq, bundle.threads))
    if boundary == "before_checkpoint":
        with patch.object(engine, "_run_owned", side_effect=lambda *args, **kwargs: _exit(37)):
            asyncio.run(engine.execute_rfq(rfq))
    elif boundary == "after_commit":
        vendor_turn = NegotiationEngine._execute_ai_vendor_turn

        async def exit_after_commit(engine: NegotiationEngine, **kwargs: Any) -> Any:
            await vendor_turn(engine, **kwargs)
            _exit(37)

        with patch.object(NegotiationEngine, "_execute_ai_vendor_turn", exit_after_commit):
            asyncio.run(engine.execute_rfq(rfq))
    else:
        asyncio.run(engine.execute_rfq(rfq))


def _run_crash(
    client: TestClient,
    now: datetime,
    rfq: str,
    boundary: str,
    vendor_request: tuple[str, dict[str, str], dict[str, Any]] | None = None,
) -> None:
    process = get_context("spawn").Process(
        target=_crash_worker,
        args=(_container(client).settings.database_url, now, rfq, boundary, vendor_request),
    )
    process.start()
    try:
        process.join(25)
        assert process.exitcode == 37
    finally:
        if process.is_alive():
            process.terminate()
            process.join(5)
        process.close()


@pytest.mark.parametrize("boundary", ["before_checkpoint", "model", "after_commit"])
def test_new_process_recovers_committed_progress(tmp_path: Path, boundary: str) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer = _buyer()
    with _client(tmp_path, clock) as client:
        rfq = _launch_ai(client, buyer)
        base = f"/api/v1/rfqs/{rfq}"
        _run_crash(client, clock[0], rfq, boundary)
        stalled = client.get(base, headers=buyer).json()
        assert stalled["status"] == "Negotiating"
        if boundary == "before_checkpoint":
            assert stalled["rounds"] == []
        else:
            assert stalled["rounds"]
        assert client.post(base + "/execute", headers=buyer).status_code == 409
    clock[0] += timedelta(seconds=EXECUTION_LEASE_SECONDS)
    with _client(tmp_path, clock) as restarted:
        response = restarted.post(base + "/execute", headers=buyer)
        assert response.status_code == 200
        assert response.json() == {"status": "PendingApproval", "workRemaining": False}
        final = restarted.get(base, headers=buyer).json()
        _assert_unique_history(final)
        assert {row["id"] for row in stalled["rounds"]} <= {row["id"] for row in final["rounds"]}
        if boundary == "model":
            sibling = next(t for t in stalled["threads"] if t["vendorKey"] == "alpha_supply")
            assert sibling["status"] == "WalkedAway"
            assert next(t for t in final["threads"] if t["id"] == sibling["id"]) == sibling
        assert sum(event["eventType"] == "RANKING_READY" for event in final["events"]) == 1
        assert sum(event["eventType"] == "RFQ_STATUS_NEGOTIATING" for event in final["events"]) == 1


def test_takeover_fences_old_writes_and_ignores_old_release(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer = _buyer()
    with _client(tmp_path, clock) as client:
        rfq = _launch_ai(client, buyer)
        repo = _container(client).repo
        old = repo.claim_execution(rfq, now=clock[0])
        assert old is not None
        clock[0] += timedelta(seconds=EXECUTION_LEASE_SECONDS)
        with pytest.raises(StaleExecutionError), repo.execution_write(old, now=clock[0]):
            pytest.fail("An expired holder reached the write transaction")
        current = repo.claim_execution(rfq, now=clock[0])
        assert current is not None and current.generation > old.generation
        repo.release_execution(old)
        with pytest.raises(StaleExecutionError), repo.execution_write(old, now=clock[0]):
            pytest.fail("A stale generation reached the write transaction")
        with repo.execution_write(current, now=clock[0]) as txn:
            assert (
                repo.get_rfq_bundle(rfq, transaction=txn).rfq.execution_generation
                == current.generation
            )


@pytest.mark.parametrize("continuation", ["buyer", "vendor"])
def test_recover_reply_committed_before_process_death(tmp_path: Path, continuation: str) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer = _buyer()
    raw = f"vnd_{token_urlsafe(32)}"
    vendor = {"X-Vendor-Seat-Token": raw}
    with _client(tmp_path, clock) as client:
        rfq, seat = _launch(client, buyer, "recover-vendor")
        base = f"/api/v1/rfqs/{rfq}"
        path = f"/api/v1/vendor-seats/{seat}"
        _invite(client, buyer, rfq, seat, raw, 0)
        assert client.post(base + "/execute", headers=buyer).status_code == 200
        turn = client.get(path, headers=vendor).json()["turnRef"]
        reply_headers = vendor | {"Idempotency-Key": "interrupted"}
        offer = {
            "action": "OFFER",
            "turnRef": turn,
            "unitPrice": 172,
            "deliveryDays": 10,
            "paymentTerms": "NET_30",
        }
        _run_crash(client, clock[0], rfq, "reply", (path + "/reply", reply_headers, offer))
        assert client.get(path, headers=vendor).json()["status"] == "ProcessingHuman"
        assert client.post(path + "/reply", headers=reply_headers, json=offer).status_code == 409
    clock[0] += timedelta(minutes=4)
    with _client(tmp_path, clock) as restarted:
        if continuation == "buyer":
            result = restarted.post(base + "/execute", headers=buyer)
            assert result.status_code == 200
        receipt = restarted.post(path + "/reply", headers=reply_headers, json=offer)
        assert receipt.status_code == 200
        assert (
            restarted.post(path + "/reply", headers=reply_headers, json=offer).json()
            == receipt.json()
        )
        assert receipt.json()["turnRef"] != turn
        assert receipt.json()["status"] == "WaitingHuman"
        assert datetime.fromisoformat(receipt.json()["turnDeadlineAt"]) == clock[0] + timedelta(
            minutes=3
        )
        final = restarted.get(base, headers=buyer).json()
        assert sum(row["actor"] == "HUMAN_VENDOR" for row in final["rounds"]) == 1
        assert all(row["action"] != "TIMEOUT" for row in final["rounds"])
        _assert_unique_history(final)


class _SlowAdapter(MockModelAdapter):
    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    async def propose_turn(self, ctx: TurnContext) -> str:
        self.calls += 1
        await asyncio.sleep(10)
        return await super().propose_turn(ctx)


def test_interrupted_actor_budget_terminates_explicitly(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer, adapter = _buyer(), _SlowAdapter()
    with _client(tmp_path, clock, adapter) as client:
        rfq = _launch_ai(client, buyer)
        base = f"/api/v1/rfqs/{rfq}"
        with patch("app.engine.graph.EXECUTION_SLICE_SECONDS", 0.4):
            for _ in range(3):
                result = client.post(base + "/execute", headers=buyer)
                assert result.json() == {"status": "Negotiating", "workRemaining": True}
        assert adapter.calls == 9
        assert client.post(base + "/execute", headers=buyer).json() == {
            "status": "Failed",
            "workRemaining": False,
        }
        snapshot = client.get(base, headers=buyer).json()
        events = [e for e in snapshot["events"] if e["eventType"] == "THREAD_ERROR"]
        assert len(events) == 3
        assert all("budget exhausted" in event["payload"]["error"] for event in events)
        assert adapter.calls == 9
        _assert_unique_history(snapshot)


def test_repeated_abandonment_before_first_checkpoint_is_bounded(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer = _buyer()
    with _client(tmp_path, clock) as client:
        rfq = _launch_ai(client, buyer)
        base = f"/api/v1/rfqs/{rfq}"
        for _ in range(3):
            assert _container(client).repo.claim_execution(rfq, now=clock[0]) is not None
            clock[0] += timedelta(seconds=EXECUTION_LEASE_SECONDS)
        result = client.post(base + "/execute", headers=buyer)
        assert result.json() == {"status": "Failed", "workRemaining": False}
        snapshot = client.get(base, headers=buyer).json()
        assert snapshot["rounds"] == []
        errors = [event for event in snapshot["events"] if event["eventType"] == "THREAD_ERROR"]
        assert len(errors) == 3
        assert all("lease recovery budget" in event["payload"]["error"] for event in errors)


def test_ranking_audit_rolls_back_with_status_and_can_retry(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer = _buyer()
    with _client(tmp_path, clock) as client:
        rfq = _launch_ai(client, buyer)
        base = f"/api/v1/rfqs/{rfq}"
        repo = _container(client).repo
        transition = repo.transition_rfq_status

        def interrupt_ranking(*args: Any, **kwargs: Any) -> Any:
            if kwargs["new_status"] == "PendingApproval":
                raise RuntimeError("Fixture interrupted the ranking commit")
            return transition(*args, **kwargs)

        with (
            patch.object(repo, "transition_rfq_status", side_effect=interrupt_ranking),
            pytest.raises(RuntimeError, match="Fixture interrupted the ranking"),
        ):
            client.post(base + "/execute", headers=buyer)
        before = client.get(base, headers=buyer).json()
        assert before["status"] == "Negotiating"
        assert all(event["eventType"] != "RANKING_READY" for event in before["events"])
        assert client.post(base + "/execute", headers=buyer).json()["status"] == "PendingApproval"
        after = client.get(base, headers=buyer).json()
        assert after["rounds"] == before["rounds"]
        assert sum(event["eventType"] == "RANKING_READY" for event in after["events"]) == 1
        _assert_unique_history(after)


def test_round_and_audit_roll_back_if_projection_write_is_interrupted(tmp_path: Path) -> None:
    clock = [datetime(2026, 12, 1, tzinfo=UTC)]
    buyer = _buyer()
    with _client(tmp_path, clock) as client:
        rfq = _launch_ai(client, buyer)
        base = f"/api/v1/rfqs/{rfq}"
        repo = _container(client).repo
        update_thread = repo.update_thread
        affected = next(
            thread.id
            for thread in repo.get_rfq_bundle(rfq).threads
            if thread.vendor_key == "alpha_supply"
        )

        def interrupt_projection(thread_id: str, **kwargs: Any) -> Any:
            if thread_id == affected:
                raise RuntimeError("Fixture interrupted the turn projection")
            return update_thread(thread_id, **kwargs)

        with (
            patch.object(repo, "update_thread", side_effect=interrupt_projection),
            pytest.raises(RuntimeError, match="Fixture interrupted the turn projection"),
        ):
            client.post(base + "/execute", headers=buyer)
        snapshot = client.get(base, headers=buyer).json()
        assert all(round_["threadId"] != affected for round_ in snapshot["rounds"])
        assert all(event["threadId"] != affected for event in snapshot["events"])
        assert client.post(base + "/execute", headers=buyer).json()["status"] == "PendingApproval"
        final = client.get(base, headers=buyer).json()
        _assert_unique_history(final)
