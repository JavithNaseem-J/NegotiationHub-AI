"""Production-equivalent PostgreSQL 16 + AsyncPostgresSaver recovery and concurrency tests.

Run explicitly against an authorized disposable PostgreSQL instance:
    $env:TEST_POSTGRES_URL = "postgresql+psycopg://..."
    uv run --project apps/api pytest apps/api/tests_postgres -v
"""

from __future__ import annotations

import asyncio
import os
import sys
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from multiprocessing import get_context
from os import _exit
from pathlib import Path
from secrets import token_urlsafe
from threading import Barrier, Event, get_ident
from time import monotonic
from typing import Any, cast
from unittest.mock import patch

import psycopg
import pytest
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import event
from sqlalchemy.engine import Connection

from alembic import command
from app.ai.adapter import ModelAdapter, TurnContext, UpstreamLLMError
from app.ai.checkpointer import open_async_checkpointer
from app.ai.mock_adapter import MockModelAdapter
from app.api.dependencies import AppContainer
from app.api.routes_stream import _personas_for_rfq
from app.db.repository import (
    MAX_ABANDONED_LEASES,
    MAX_INFERENCE_ATTEMPTS,
    RfqBundle,
    StaleExecutionError,
)
from app.engine.graph import NegotiationEngine
from app.main import create_app
from app.settings import Settings

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


def _pg_dsn() -> str:
    dsn = os.environ.get("TEST_POSTGRES_URL", "").strip()
    if not dsn or not dsn.startswith("postgresql"):
        raise RuntimeError(
            "TEST_POSTGRES_URL must point to an authorized disposable PostgreSQL database."
        )
    return dsn


def _libpq_dsn(dsn: str) -> str:
    if dsn.startswith("postgresql+psycopg://"):
        return "postgresql://" + dsn.removeprefix("postgresql+psycopg://")
    return dsn


def _pg_settings(dsn: str, *, human_timeout_seconds: int = 180) -> Settings:
    settings_cls: Any = Settings
    cfg = cast(
        Settings,
        settings_cls(
            _env_file=None,
            database_url=dsn,
            llm_mode="mock",
            rate_limit_salt="r2-test-salt",
            ip_limit_per_hour=200,
            daily_demo_limit=500,
            human_timeout_seconds=human_timeout_seconds,
        ),
    )
    assert cfg.cerebras_api_key is None
    assert cfg.langfuse_secret_key is None
    assert cfg.sentry_dsn is None
    assert cfg.cron_secret is None
    return cfg


def _reset_pg_db(dsn: str) -> None:
    alembic_cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", dsn)
    command.upgrade(alembic_cfg, "head")
    with psycopg.connect(_libpq_dsn(dsn), autocommit=True) as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT tablename
            FROM pg_tables
            WHERE schemaname = 'public'
              AND tablename <> 'alembic_version'
            ORDER BY tablename
            """
        )
        tables = [row[0] for row in cur.fetchall()]
        if tables:
            quoted = ", ".join(f'"{t}"' for t in tables)
            cur.execute(f"TRUNCATE TABLE {quoted} RESTART IDENTITY CASCADE")


@pytest.fixture(autouse=True)
def _clean_postgres() -> Iterator[None]:
    _reset_pg_db(_pg_dsn())
    yield


@contextmanager
def _pg_client(
    clock_box: list[datetime] | None = None,
    adapter: ModelAdapter | None = None,
) -> Iterator[TestClient]:
    dsn = _pg_dsn()
    clock_fn = (lambda: clock_box[0]) if clock_box is not None else None
    app = create_app(
        settings=_pg_settings(dsn),
        model_adapter=adapter,
        clock=clock_fn,
    )
    with TestClient(app) as client:
        yield client


def _container(client: TestClient) -> AppContainer:
    return cast(AppContainer, cast(FastAPI, client.app).state.container)


def _buyer() -> dict[str, str]:
    return {"Authorization": f"Bearer buy_{token_urlsafe(32)}"}


def _launch_demo(
    client: TestClient,
    buyer: dict[str, str],
    key: str,
    *,
    include_live_human: bool = False,
) -> tuple[str, str | None]:
    resp = client.post(
        "/api/v1/rfqs/demo",
        headers=buyer | {"Idempotency-Key": key},
        json={"scenarioKey": "ergonomic-chairs", "includeLiveHuman": include_live_human},
    )
    assert resp.status_code == 201
    body = resp.json()
    return str(body["id"]), cast("str | None", body["liveSeatThreadId"])


def _invite(
    client: TestClient,
    buyer: dict[str, str],
    rfq_id: str,
    seat_id: str,
    raw_token: str,
    expected_version: int = 0,
) -> None:
    resp = client.post(
        f"/api/v1/rfqs/{rfq_id}/vendor-seats/{seat_id}/invitation",
        headers=buyer,
        json={
            "expectedVersion": expected_version,
            "tokenDigest": sha256(raw_token.encode()).hexdigest(),
        },
    )
    assert resp.status_code == 200


def _expire_lease_in_pg(dsn: str, rfq_id: str) -> None:
    with psycopg.connect(_libpq_dsn(dsn), autocommit=True) as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE rfqs SET execution_lease_until = clock_timestamp() - interval '5 seconds' "
            "WHERE id = %s",
            (rfq_id,),
        )


def _assert_unique_history(snapshot: dict[str, Any]) -> None:
    round_keys = [
        (row["threadId"], row["roundNumber"], row["actor"])
        for row in snapshot["rounds"]
        if row["actor"] != "SYSTEM"
    ]
    audit_keys = [
        (event["threadId"], event["payload"]["roundNumber"], event["payload"]["actor"])
        for event in snapshot["events"]
        if event["eventType"] == "ROUND_RECORDED"
    ]
    assert len(round_keys) == len(set(round_keys))
    assert Counter(audit_keys) == Counter(round_keys)


class _HeldAdapter(MockModelAdapter):
    def __init__(self) -> None:
        super().__init__()
        self.started, self.release = Event(), Event()

    async def propose_turn(self, ctx: TurnContext) -> str:
        self.started.set()
        if not await asyncio.to_thread(self.release.wait, 15):
            raise RuntimeError("Fixture did not release model call")
        return await super().propose_turn(ctx)


class _CrashAdapter(MockModelAdapter):
    def __init__(self, boundary: str, dsn: str) -> None:
        super().__init__(fault_modes={"alpha_supply": "walk_away"} if boundary == "model" else None)
        self.boundary = boundary
        self.dsn = dsn

    def _completed_sibling_committed(self, rfq_id: str) -> bool:
        with psycopg.connect(
            _libpq_dsn(self.dsn), options="-c default_transaction_read_only=on"
        ) as conn:
            row = conn.execute(
                "SELECT status FROM vendor_threads WHERE rfq_id = %s AND vendor_key = %s",
                (rfq_id, "alpha_supply"),
            ).fetchone()
        return row == ("WalkedAway",)

    async def propose_turn(self, ctx: TurnContext) -> str:
        if ctx.role == "BUYER_AI" and (
            self.boundary == "model" or (self.boundary == "reply" and ctx.round_number == 2)
        ):
            if self.boundary == "model":
                deadline = monotonic() + 20
                while not await asyncio.to_thread(self._completed_sibling_committed, ctx.rfq_id):
                    if monotonic() >= deadline:
                        raise RuntimeError("Completed sibling was not committed before crash")
                    await asyncio.sleep(0.1)
            else:
                await asyncio.sleep(0.05)
            _exit(37)
        return await super().propose_turn(ctx)


class _ExhaustingAdapter(MockModelAdapter):
    def __init__(self, failing_vendor: str = "alpha_supply") -> None:
        super().__init__()
        self.failing_vendor = failing_vendor
        self.fail_calls = 0

    async def propose_turn(self, ctx: TurnContext) -> str:
        if ctx.vendor_key == self.failing_vendor:
            self.fail_calls += 1
            raise UpstreamLLMError("Simulated provider timeout")
        return await super().propose_turn(ctx)


class _SlowAdapter(MockModelAdapter):
    def __init__(self, delay_seconds: float = 0.5) -> None:
        super().__init__()
        self.delay_seconds = delay_seconds
        self.calls = 0

    async def propose_turn(self, ctx: TurnContext) -> str:
        self.calls += 1
        await asyncio.sleep(self.delay_seconds)
        return await super().propose_turn(ctx)


def _pg_crash_worker(
    dsn: str,
    now: datetime,
    rfq_id: str,
    boundary: str,
    vendor_request: tuple[str, dict[str, str], dict[str, Any]] | None,
) -> None:
    app = create_app(
        settings=_pg_settings(dsn),
        clock=lambda: now,
        model_adapter=_CrashAdapter(boundary, dsn),
    )
    container = cast(AppContainer, app.state.container)
    if vendor_request is not None:
        path, headers, body = vendor_request
        with TestClient(app) as client:
            client.post(path, headers=headers, json=body)
        return

    async def _run_with_pg_checkpointer() -> None:
        async with open_async_checkpointer(dsn) as saver:
            container.checkpointer = saver
            bundle = container.repo.get_rfq_bundle(rfq_id)
            engine = container.build_engine(
                personas_by_key=_personas_for_rfq(bundle.rfq, bundle.threads)
            )
            if boundary == "before_checkpoint":
                with patch.object(engine, "_run_owned", side_effect=lambda *_, **__: _exit(37)):
                    await engine.execute_rfq(rfq_id)
            elif boundary == "after_commit":
                orig_turn = NegotiationEngine._execute_ai_vendor_turn

                async def _exit_after_commit(eng: NegotiationEngine, **kwargs: Any) -> Any:
                    await orig_turn(eng, **kwargs)
                    _exit(37)

                with patch.object(NegotiationEngine, "_execute_ai_vendor_turn", _exit_after_commit):
                    await engine.execute_rfq(rfq_id)
            else:
                await engine.execute_rfq(rfq_id)

    asyncio.run(_run_with_pg_checkpointer())


def _spawn_pg_crash(
    dsn: str,
    now: datetime,
    rfq_id: str,
    boundary: str,
    vendor_request: tuple[str, dict[str, str], dict[str, Any]] | None = None,
) -> None:
    proc = get_context("spawn").Process(
        target=_pg_crash_worker,
        args=(dsn, now, rfq_id, boundary, vendor_request),
    )
    proc.start()
    try:
        proc.join(35)
        assert proc.exitcode == 37
    finally:
        if proc.is_alive():
            proc.terminate()
            proc.join(5)
        proc.close()


def test_pg_checkpoint_recovery_across_app_lifespans_and_purge() -> None:
    """Verify real AsyncPostgresSaver persistence across independent app lifespans and cleanup."""
    dsn = _pg_dsn()
    clock = [datetime(2026, 12, 2, 10, 0, tzinfo=UTC)]
    buyer = _buyer()
    raw_seat = f"vnd_{token_urlsafe(32)}"
    vendor_headers = {"X-Vendor-Seat-Token": raw_seat}

    with _pg_client(clock) as client1:
        rfq_id, seat_id = _launch_demo(client1, buyer, "pg-cp-1", include_live_human=True)
        assert seat_id is not None
        _invite(client1, buyer, rfq_id, seat_id, raw_seat, 0)
        assert client1.post(f"/api/v1/rfqs/{rfq_id}/execute", headers=buyer).status_code == 200

    with psycopg.connect(_libpq_dsn(dsn)) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) FROM checkpoints WHERE thread_id LIKE %s",
            (f"{rfq_id}:execution:%",),
        )
        cp_count = cur.fetchone()
        assert cp_count is not None and cp_count[0] >= 1

    # App instance 2 resumes the interrupted graph via persisted PostgreSQL checkpoint.
    with _pg_client(clock) as client2:
        seat_view = client2.get(f"/api/v1/vendor-seats/{seat_id}", headers=vendor_headers).json()
        assert seat_view["status"] == "WaitingHuman"
        reply1 = client2.post(
            f"/api/v1/vendor-seats/{seat_id}/reply",
            headers=vendor_headers | {"Idempotency-Key": "pg-reply-1"},
            json={
                "action": "OFFER",
                "unitPrice": 172.0,
                "deliveryDays": 10,
                "paymentTerms": "NET_30",
                "message": "Round 1 PG offer",
                "turnRef": seat_view["turnRef"],
            },
        )
        assert reply1.status_code == 200
        assert reply1.json()["round"] == 2
        assert reply1.json()["status"] == "WaitingHuman"
        turn_ref_2 = reply1.json()["turnRef"]

    # App instance 3 resumes again from the updated checkpoint and settles cleanly.
    with _pg_client(clock) as client3:
        reply2 = client3.post(
            f"/api/v1/vendor-seats/{seat_id}/reply",
            headers=vendor_headers | {"Idempotency-Key": "pg-reply-2"},
            json={"action": "WALK_AWAY", "turnRef": turn_ref_2},
        )
        assert reply2.status_code == 200
        assert reply2.json()["status"] == "WalkedAway"
        snap = client3.get(f"/api/v1/rfqs/{rfq_id}", headers=buyer).json()
        assert snap["status"] == "PendingApproval"
        _assert_unique_history(snap)

        # Verify PostgreSQL retention cleanup also deletes AsyncPostgresSaver tables.
        purged = _container(client3).repo.purge_expired_data(now=clock[0] + timedelta(days=31))
        assert purged >= 1

    with psycopg.connect(_libpq_dsn(dsn)) as conn, conn.cursor() as cur:
        for tbl in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
            cur.execute(
                f"SELECT COUNT(*) FROM {tbl} WHERE thread_id LIKE %s",
                (f"{rfq_id}%",),
            )
            row = cur.fetchone()
            assert row == (0,)


@pytest.mark.parametrize("boundary", ["before_checkpoint", "model", "after_commit"])
def test_pg_process_termination_and_completed_thread_preservation(boundary: str) -> None:
    """Verify OS process death recovery via PG AsyncPostgresSaver and sibling preservation."""
    dsn = _pg_dsn()
    clock = [datetime(2026, 12, 2, 10, 0, tzinfo=UTC)]
    buyer = _buyer()

    with _pg_client(clock) as client:
        rfq_id, _ = _launch_demo(client, buyer, f"pg-crash-{boundary}")
        _spawn_pg_crash(dsn, clock[0], rfq_id, boundary)
        stalled = client.get(f"/api/v1/rfqs/{rfq_id}", headers=buyer).json()
        assert stalled["status"] == "Negotiating"
        if boundary == "before_checkpoint":
            assert stalled["rounds"] == []
        else:
            assert stalled["rounds"]
        assert client.post(f"/api/v1/rfqs/{rfq_id}/execute", headers=buyer).status_code == 409

    _expire_lease_in_pg(dsn, rfq_id)
    with _pg_client(clock) as recovered:
        res = recovered.post(f"/api/v1/rfqs/{rfq_id}/execute", headers=buyer)
        assert res.status_code == 200
        assert res.json() == {"status": "PendingApproval", "workRemaining": False}
        final = recovered.get(f"/api/v1/rfqs/{rfq_id}", headers=buyer).json()
        _assert_unique_history(final)
        assert {r["id"] for r in stalled["rounds"]} <= {r["id"] for r in final["rounds"]}
        if boundary == "model":
            sibling = next(t for t in stalled["threads"] if t["vendorKey"] == "alpha_supply")
            assert sibling["status"] == "WalkedAway"
            assert next(t for t in final["threads"] if t["id"] == sibling["id"]) == sibling
        assert sum(e["eventType"] == "RANKING_READY" for e in final["events"]) == 1
        assert sum(e["eventType"] == "RFQ_STATUS_NEGOTIATING" for e in final["events"]) == 1


@pytest.mark.parametrize("continuation", ["buyer", "vendor"])
def test_pg_recover_accepted_human_reply_after_process_crash(continuation: str) -> None:
    """Verify claimed human reply finishes via PG checkpoint/state without duplicate turns."""
    dsn = _pg_dsn()
    clock = [datetime(2026, 12, 2, 10, 0, tzinfo=UTC)]
    buyer = _buyer()
    raw_seat = f"vnd_{token_urlsafe(32)}"
    vendor_headers = {"X-Vendor-Seat-Token": raw_seat}

    with _pg_client(clock) as client:
        rfq_id, seat_id = _launch_demo(
            client, buyer, f"pg-rep-{continuation}", include_live_human=True
        )
        assert seat_id is not None
        _invite(client, buyer, rfq_id, seat_id, raw_seat, 0)
        assert client.post(f"/api/v1/rfqs/{rfq_id}/execute", headers=buyer).status_code == 200
        path = f"/api/v1/vendor-seats/{seat_id}"
        turn_ref = client.get(path, headers=vendor_headers).json()["turnRef"]
        reply_headers = vendor_headers | {"Idempotency-Key": "pg-crash-reply"}
        offer = {
            "action": "OFFER",
            "turnRef": turn_ref,
            "unitPrice": 172.0,
            "deliveryDays": 10,
            "paymentTerms": "NET_30",
        }
        _spawn_pg_crash(dsn, clock[0], rfq_id, "reply", (path + "/reply", reply_headers, offer))
        assert client.get(path, headers=vendor_headers).json()["status"] == "ProcessingHuman"
        assert client.post(path + "/reply", headers=reply_headers, json=offer).status_code == 409

    _expire_lease_in_pg(dsn, rfq_id)
    with _pg_client(clock) as restarted:
        if continuation == "buyer":
            exec_res = restarted.post(f"/api/v1/rfqs/{rfq_id}/execute", headers=buyer)
            assert exec_res.status_code == 200
        else:
            retry = restarted.post(path + "/reply", headers=reply_headers, json=offer)
            assert retry.status_code == 200
            assert retry.json()["round"] == 2
        snap = restarted.get(f"/api/v1/rfqs/{rfq_id}", headers=buyer).json()
        _assert_unique_history(snap)
        human_rounds = [r for r in snap["rounds"] if r["actor"] == "HUMAN_VENDOR"]
        assert len(human_rounds) == 1 and human_rounds[0]["roundNumber"] == 1
        seat_row = next(t for t in snap["threads"] if t["id"] == seat_id)
        assert seat_row["currentRound"] == 2 and seat_row["status"] == "WaitingHuman"
        replay = restarted.post(path + "/reply", headers=reply_headers, json=offer)
        assert replay.status_code == 200
        assert replay.json()["round"] == 2


def test_pg_concurrent_execution_claims() -> None:
    """Verify two concurrent /execute callers yield 200 + 409 IN_FLIGHT on PostgreSQL."""
    clock = [datetime(2026, 12, 2, 10, 0, tzinfo=UTC)]
    buyer = _buyer()
    adapter = _HeldAdapter()

    with _pg_client(clock, adapter) as client1, _pg_client(clock, adapter) as client2:
        rfq_id, _ = _launch_demo(client1, buyer, "pg-exec-race")
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(client1.post, f"/api/v1/rfqs/{rfq_id}/execute", headers=buyer)
            assert adapter.started.wait(10)
            second = client2.post(f"/api/v1/rfqs/{rfq_id}/execute", headers=buyer)
            assert second.status_code == 409
            assert second.json()["error"]["code"] == "IN_FLIGHT"
            adapter.release.set()
            res1 = first.result(timeout=60)
        assert res1.status_code == 200
        snap = client1.get(f"/api/v1/rfqs/{rfq_id}", headers=buyer).json()
        assert snap["status"] == "PendingApproval"
        assert sum(e["eventType"] == "RFQ_STATUS_NEGOTIATING" for e in snap["events"]) == 1
        _assert_unique_history(snap)


def test_pg_expired_lease_takeover_and_stale_owner_rejection() -> None:
    """Verify PostgreSQL lease fencing rejects stale generation writes and releases."""
    dsn = _pg_dsn()
    clock = [datetime(2026, 12, 2, 10, 0, tzinfo=UTC)]
    buyer = _buyer()

    with _pg_client(clock) as client:
        rfq_id, _ = _launch_demo(client, buyer, "pg-stale-lease")
        repo = _container(client).repo
        old_lease = repo.claim_execution(rfq_id, now=clock[0])
        assert old_lease is not None and old_lease.generation == 1

        _expire_lease_in_pg(dsn, rfq_id)
        with pytest.raises(StaleExecutionError), repo.execution_write(old_lease, now=clock[0]):
            pytest.fail("Expired PostgreSQL lease entered execution_write")

        new_lease = repo.claim_execution(rfq_id, now=clock[0])
        assert new_lease is not None
        assert new_lease.generation == 2 and new_lease.abandons == 1

        # Stale release must not clear generation 2's lease.
        repo.release_execution(old_lease)
        with pytest.raises(StaleExecutionError), repo.execution_write(old_lease, now=clock[0]):
            pytest.fail("Stale generation entered execution_write after takeover")
        with repo.execution_write(new_lease, now=clock[0]) as txn:
            bundle = repo.get_rfq_bundle(rfq_id, transaction=txn)
            assert bundle.rfq.execution_generation == 2
            assert any(e.event_type == "EXECUTION_RESUMED" for e in bundle.events)


def test_pg_atomic_turn_audit_thread_and_ranking_updates() -> None:
    """Verify failed projection/ranking writes roll back rounds, audits, and cursors."""
    clock = [datetime(2026, 12, 2, 10, 0, tzinfo=UTC)]
    buyer = _buyer()

    with _pg_client(clock) as client:
        rfq_id, _ = _launch_demo(client, buyer, "pg-atomic")
        container = _container(client)
        repo = container.repo
        before = repo.get_rfq_bundle(rfq_id)
        engine = container.build_engine(
            personas_by_key=_personas_for_rfq(before.rfq, before.threads)
        )

        # Fail during thread update after record_round in the same transaction.
        with (
            patch.object(
                repo, "update_thread", side_effect=RuntimeError("Injected projection fault")
            ),
            pytest.raises(RuntimeError, match="Injected projection fault"),
        ):
            asyncio.run(engine.execute_rfq(rfq_id))

        after_turn_fail = repo.get_rfq_bundle(rfq_id)
        assert after_turn_fail.rounds == []
        assert after_turn_fail.rfq.last_event_cursor == 2
        assert [e.event_type for e in after_turn_fail.events] == [
            "RFQ_CREATED",
            "RFQ_STATUS_NEGOTIATING",
        ]
        assert {t.status for t in after_turn_fail.threads} == {"Active"}

        # Fail during final ranking status transition and verify retry recovers cleanly.
        orig_transition = repo.transition_rfq_status

        def _fail_on_pending(*args: Any, **kwargs: Any) -> Any:
            if kwargs.get("new_status") == "PendingApproval":
                raise RuntimeError("Injected ranking fault")
            return orig_transition(*args, **kwargs)

        with (
            patch.object(repo, "transition_rfq_status", side_effect=_fail_on_pending),
            pytest.raises(RuntimeError, match="Injected ranking fault"),
        ):
            asyncio.run(engine.execute_rfq(rfq_id))

        after_rank_fail = repo.get_rfq_bundle(rfq_id)
        assert after_rank_fail.rfq.status == "Negotiating"
        assert sum(e.event_type == "RANKING_READY" for e in after_rank_fail.events) == 0

        res = client.post(f"/api/v1/rfqs/{rfq_id}/execute", headers=buyer)
        assert res.status_code == 200
        assert res.json() == {"status": "PendingApproval", "workRemaining": False}
        final = client.get(f"/api/v1/rfqs/{rfq_id}", headers=buyer).json()
        assert sum(e["eventType"] == "RANKING_READY" for e in final["events"]) == 1
        _assert_unique_history(final)


def test_pg_concurrent_audit_cursor_allocation_and_rollback() -> None:
    """Verify concurrent PG writers serialize cursor allocation without gaps or duplicates."""
    clock = [datetime(2026, 12, 2, 10, 0, tzinfo=UTC)]
    buyer = _buyer()

    with _pg_client(clock) as client:
        first_rfq, _ = _launch_demo(client, buyer, "pg-cursor-1")
        second_rfq, _ = _launch_demo(client, buyer, "pg-cursor-2")
        container = _container(client)
        repo = container.repo
        inserted, release, competing = Event(), Event(), Event()

        def held_write() -> int:
            with container.session_factory.begin() as txn:
                eid = repo.append_event(first_rfq, "FIRST_WRITE", {}, transaction=txn)
                inserted.set()
                assert release.wait(10)
                return eid

        def competing_write() -> int:
            competing.set()
            return repo.append_event(first_rfq, "SECOND_WRITE", {})

        with ThreadPoolExecutor(max_workers=2) as pool:
            holding = pool.submit(held_write)
            try:
                assert inserted.wait(10)
                waiting = pool.submit(competing_write)
                assert competing.wait(10)
                # Under PostgreSQL row-level locking on rfqs, second writer waits until commit.
                assert repo.observation_head(first_rfq) == ("Draft", 1)
                assert repo.list_events_after_cursor(first_rfq, 1) == []
                assert not waiting.done()
            finally:
                release.set()
            id1, id2 = holding.result(timeout=10), waiting.result(timeout=10)

        with pytest.raises(RuntimeError), container.session_factory.begin() as txn:
            repo.append_event(first_rfq, "ROLLED_BACK", {}, transaction=txn)
            raise RuntimeError("Abort fixture")

        assert repo.observation_head(first_rfq) == ("Draft", 3)
        repo.append_event(first_rfq, "THIRD_WRITE", {})
        tail = repo.list_events_after_cursor(first_rfq, 1)
        assert [(e.id, e.cursor) for e in tail] == [(id1, 2), (id2, 3), (tail[-1].id, 4)]
        assert tail[-1].event_type == "THIRD_WRITE"
        assert repo.observation_head(second_rfq) == ("Draft", 1)


def test_pg_consistent_snapshots_under_concurrent_writes() -> None:
    """Verify PostgreSQL REPEATABLE READ prevents mixed pre/post-commit projections."""
    clock = [datetime(2026, 12, 2, 10, 0, tzinfo=UTC)]
    buyer = _buyer()

    with _pg_client(clock) as client:
        rfq_id, seat_id = _launch_demo(client, buyer, "pg-repeatable", include_live_human=True)
        assert seat_id is not None
        container = _container(client)
        repo = container.repo
        selected, release = Event(), Event()
        reader_tid: list[int] = []

        def pause_after_rfq(
            _conn: Connection,
            _cursor: Any,
            statement: str,
            _params: Any,
            _context: Any,
            _executemany: bool,
        ) -> None:
            if reader_tid == [get_ident()] and "FROM rfqs" in statement and not selected.is_set():
                selected.set()
                assert release.wait(10)

        def read_snapshot() -> RfqBundle:
            reader_tid.append(get_ident())
            return repo.get_rfq_bundle(rfq_id)

        event.listen(container.engine, "after_cursor_execute", pause_after_rfq)
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                reading = pool.submit(read_snapshot)
                try:
                    assert selected.wait(10)
                    with container.session_factory.begin() as txn:
                        repo.transition_rfq_status(
                            rfq_id, expected_version=1, new_status="Negotiating", transaction=txn
                        )
                        repo.record_round(
                            rfq_id=rfq_id,
                            thread_id=seat_id,
                            round_number=1,
                            actor="BUYER_AI",
                            action="COUNTER_OFFER",
                            transaction=txn,
                        )
                        repo.set_human_deadline(
                            seat_id,
                            expected_version=1,
                            current_round=1,
                            deadline=clock[0] + timedelta(minutes=3),
                            transaction=txn,
                        )
                finally:
                    release.set()
                old = reading.result(timeout=10)
        finally:
            event.remove(container.engine, "after_cursor_execute", pause_after_rfq)

        current = repo.get_rfq_bundle(rfq_id)
        assert old.rfq.status == "Draft" and old.rfq.last_event_cursor == 1
        assert old.rounds == [] and len(old.events) == 1
        assert {t.status for t in old.threads} == {"Active"}
        assert current.rfq.status == "Negotiating"
        assert current.rfq.last_event_cursor == current.events[-1].cursor == 5
        assert len(current.rounds) == 1
        assert any(t.status == "WaitingHuman" for t in current.threads)


def test_pg_cancelling_waiting_vendor_prevents_late_timeout() -> None:
    clock = [datetime(2026, 12, 2, 10, 0, tzinfo=UTC)]
    buyer = _buyer()
    raw_seat = f"vnd_{token_urlsafe(32)}"
    vendor_headers = {"X-Vendor-Seat-Token": raw_seat}

    with _pg_client(clock) as client:
        rfq_id, seat_id = _launch_demo(client, buyer, "pg-cancel-waiting", include_live_human=True)
        assert seat_id is not None
        _invite(client, buyer, rfq_id, seat_id, raw_seat)
        base = f"/api/v1/rfqs/{rfq_id}"
        seat_path = f"/api/v1/vendor-seats/{seat_id}"
        assert client.post(base + "/execute", headers=buyer).status_code == 200
        waiting = client.get(seat_path, headers=vendor_headers).json()
        assert waiting["status"] == "WaitingHuman"
        assert waiting["turnRef"] is not None

        version = client.get(base, headers=buyer).json()["version"]
        cancelled = client.post(
            base + "/cancel",
            headers=buyer | {"Idempotency-Key": "pg-cancel-waiting-request"},
            json={"expectedVersion": version},
        )
        assert cancelled.status_code == 200, cancelled.json()
        assert cancelled.json()["status"] == "Cancelled"
        cursor = cancelled.json()["lastEventCursor"]
        closed = client.get(seat_path, headers=vendor_headers).json()
        assert closed["status"] == "Cancelled"
        assert closed["turnRef"] is None
        assert closed["turnDeadlineAt"] is None

        clock[0] += timedelta(minutes=3, seconds=1)
        checked = client.post(base + "/check-timeouts", headers=buyer)
        assert checked.status_code == 200
        assert checked.json()["expiredThreadIds"] == []
        final = client.get(base, headers=buyer).json()
        assert final["lastEventCursor"] == cursor
        assert all(row["action"] != "TIMEOUT" for row in final["rounds"])


def test_pg_fifth_round_timeout_records_fifth_round() -> None:
    clock = [datetime(2026, 12, 2, 10, 0, tzinfo=UTC)]
    buyer = _buyer()
    raw_seat = f"vnd_{token_urlsafe(32)}"
    vendor_headers = {"X-Vendor-Seat-Token": raw_seat}

    with _pg_client(clock) as client:
        rfq_id, seat_id = _launch_demo(client, buyer, "pg-round-five", include_live_human=True)
        assert seat_id is not None
        _invite(client, buyer, rfq_id, seat_id, raw_seat)
        assert client.post(f"/api/v1/rfqs/{rfq_id}/execute", headers=buyer).status_code == 200
        repo = _container(client).repo
        seat = next(
            thread for thread in repo.get_rfq_bundle(rfq_id).threads if thread.id == seat_id
        )
        repo.set_human_deadline(
            seat_id,
            expected_version=seat.version,
            deadline=clock[0] + timedelta(minutes=3),
            current_round=5,
            now=clock[0],
        )

        clock[0] += timedelta(minutes=3, seconds=1)
        view = client.get(f"/api/v1/vendor-seats/{seat_id}", headers=vendor_headers)
        assert view.status_code == 200
        assert view.json()["status"] == "TimedOut"
        assert view.json()["transcript"][-1]["action"] == "TIMEOUT"
        assert view.json()["transcript"][-1]["round"] == 5
        snapshot = client.get(f"/api/v1/rfqs/{rfq_id}", headers=buyer).json()
        timeout_rounds = [row for row in snapshot["rounds"] if row["action"] == "TIMEOUT"]
        assert len(timeout_rounds) == 1
        assert timeout_rounds[0]["roundNumber"] == 5
        timeout_events = [
            event for event in snapshot["events"] if event["eventType"] == "HUMAN_TIMEOUT"
        ]
        assert len(timeout_events) == 1
        assert timeout_events[0]["payload"]["roundNumber"] == 5


def test_pg_human_reply_versus_timeout_races() -> None:
    """Verify mutual exclusion between human reply and timeout across independent PG clients."""
    clock = [datetime(2026, 12, 2, 10, 0, tzinfo=UTC)]
    buyer = _buyer()
    raw_seat = f"vnd_{token_urlsafe(32)}"
    vendor_headers = {"X-Vendor-Seat-Token": raw_seat}

    with _pg_client(clock) as client1, _pg_client(clock) as client2:
        rfq_id, seat_id = _launch_demo(client1, buyer, "pg-timeout-race", include_live_human=True)
        assert seat_id is not None
        _invite(client1, buyer, rfq_id, seat_id, raw_seat, 0)
        assert client1.post(f"/api/v1/rfqs/{rfq_id}/execute", headers=buyer).status_code == 200
        turn_ref = client1.get(f"/api/v1/vendor-seats/{seat_id}", headers=vendor_headers).json()[
            "turnRef"
        ]
        clock[0] += timedelta(minutes=3, seconds=1)
        barrier = Barrier(2)

        def do_reply() -> int:
            barrier.wait(timeout=10)
            return client1.post(
                f"/api/v1/vendor-seats/{seat_id}/reply",
                headers=vendor_headers | {"Idempotency-Key": "pg-race-reply"},
                json={"action": "WALK_AWAY", "turnRef": turn_ref},
            ).status_code

        def do_timeout() -> int:
            barrier.wait(timeout=10)
            return client2.post(f"/api/v1/rfqs/{rfq_id}/check-timeouts", headers=buyer).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            reply_fut, timeout_fut = pool.submit(do_reply), pool.submit(do_timeout)
            assert reply_fut.result(timeout=15) == 409
            assert timeout_fut.result(timeout=15) == 200

        snap = client1.get(f"/api/v1/rfqs/{rfq_id}", headers=buyer).json()
        assert sum(r["action"] == "TIMEOUT" for r in snap["rounds"]) == 1
        assert sum(e["eventType"] == "RANKING_READY" for e in snap["events"]) == 1
        assert all(r["actor"] != "HUMAN_VENDOR" for r in snap["rounds"])

    # Also verify an accepted reply in ProcessingHuman is never overwritten by check-timeouts.
    raw_seat2 = f"vnd_{token_urlsafe(32)}"
    with _pg_client(clock) as client3:
        rfq2, seat2 = _launch_demo(client3, buyer, "pg-claimed-safe", include_live_human=True)
        assert seat2 is not None
        _invite(client3, buyer, rfq2, seat2, raw_seat2, 0)
        assert client3.post(f"/api/v1/rfqs/{rfq2}/execute", headers=buyer).status_code == 200
        repo = _container(client3).repo
        bundle = repo.get_rfq_bundle(rfq2)
        seat_row = next(t for t in bundle.threads if t.id == seat2)
        with _container(client3).session_factory.begin() as txn:
            repo.claim_human_turn(
                seat_row,
                now=clock[0],
                invite_digest=seat_row.seat_token_hash,
                invite_version=seat_row.invite_version,
                pending_reply_key=None,
                transaction=txn,
            )
        clock[0] += timedelta(minutes=5)
        expired = repo.expire_due_human_threads(rfq2, now=clock[0])
        assert expired == []
        assert (
            next(t for t in repo.get_rfq_bundle(rfq2).threads if t.id == seat2).status
            == "ProcessingHuman"
        )


@pytest.mark.parametrize("same_intent", [False, True])
def test_pg_concurrent_buyer_decisions(same_intent: bool) -> None:
    """Verify PostgreSQL row locking and idempotency serialization on concurrent buyer decisions."""
    clock = [datetime(2026, 12, 2, 10, 0, tzinfo=UTC)]
    buyer = _buyer()

    with _pg_client(clock) as client1, _pg_client(clock) as client2:
        rfq_id, _ = _launch_demo(client1, buyer, f"pg-dec-{same_intent}")
        assert client1.post(f"/api/v1/rfqs/{rfq_id}/execute", headers=buyer).status_code == 200
        ready = client1.get(f"/api/v1/rfqs/{rfq_id}", headers=buyer).json()
        assert ready["status"] == "PendingApproval"
        ver = ready["version"]
        barrier = Barrier(2)

        def decide(client: TestClient, action: str, key: str) -> Response:
            barrier.wait(timeout=10)
            return client.post(
                f"/api/v1/rfqs/{rfq_id}/decision",
                headers=buyer | {"Idempotency-Key": key},
                json={"decision": action, "expectedVersion": ver},
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            if same_intent:
                f1 = pool.submit(decide, client1, "REJECT_ALL", "same-key")
                f2 = pool.submit(decide, client2, "REJECT_ALL", "same-key")
            else:
                f1 = pool.submit(decide, client1, "REJECT_ALL", "dec-reject")
                f2 = pool.submit(decide, client2, "APPROVE_RECOMMENDED", "dec-approve")
            responses = [f1.result(timeout=15), f2.result(timeout=15)]

        statuses = sorted(r.status_code for r in responses)
        assert statuses == ([200, 200] if same_intent else [200, 409])
        if same_intent:
            assert responses[0].content == responses[1].content
        else:
            loser = next(r for r in responses if r.status_code == 409)
            assert loser.json()["error"]["code"] == "RFQ_IMMUTABLE"
        winner = next(r.json() for r in responses if r.status_code == 200)
        events = [
            e
            for e in winner["events"]
            if e["eventType"] in {"RFQ_STATUS_APPROVED", "RFQ_STATUS_REJECTED"}
        ]
        assert len(events) == 1
        assert events[0]["cursor"] == winner["lastEventCursor"]


def test_pg_retry_budget_exhaustion_and_explicit_terminal_outcomes() -> None:
    """Verify actor inference attempt caps and abandoned lease exhaustion on PostgreSQL."""
    dsn = _pg_dsn()
    clock = [datetime(2026, 12, 2, 10, 0, tzinfo=UTC)]
    buyer = _buyer()

    # 1a. UpstreamLLMError on one vendor isolates that thread to Error while siblings rank.
    failing_adapter = _ExhaustingAdapter("alpha_supply")
    with _pg_client(clock, failing_adapter) as client:
        rfq1, _ = _launch_demo(client, buyer, "pg-inf-isolate")
        res = client.post(f"/api/v1/rfqs/{rfq1}/execute", headers=buyer)
        assert res.status_code == 200 and res.json() == {
            "status": "PendingApproval",
            "workRemaining": False,
        }
        snap1 = client.get(f"/api/v1/rfqs/{rfq1}", headers=buyer).json()
        err_thread = next(t for t in snap1["threads"] if t["vendorKey"] == "alpha_supply")
        assert err_thread["status"] == "Error"
        assert failing_adapter.fail_calls == 1
        assert any(e["eventType"] == "THREAD_ERROR" for e in snap1["events"])
        _assert_unique_history(snap1)

    # 1b. Repeatedly interrupted inference hits MAX_INFERENCE_ATTEMPTS -> explicit Failed outcome.
    # The model must remain slower than the slice after hosted DB round trips.
    slow_adapter = _SlowAdapter(delay_seconds=5.0)
    with (
        _pg_client(clock, slow_adapter) as client,
        patch("app.engine.graph.EXECUTION_SLICE_SECONDS", 3.0),
    ):
        rfq_budget, _ = _launch_demo(client, buyer, "pg-inf-budget")
        final_exec: dict[str, Any] = {}
        for _ in range(MAX_INFERENCE_ATTEMPTS * 3 + 3):
            exec_res = client.post(f"/api/v1/rfqs/{rfq_budget}/execute", headers=buyer)
            assert exec_res.status_code == 200
            final_exec = exec_res.json()
            if not final_exec["workRemaining"]:
                break
        assert final_exec == {"status": "Failed", "workRemaining": False}
        snap_budget = client.get(f"/api/v1/rfqs/{rfq_budget}", headers=buyer).json()
        assert snap_budget["status"] == "Failed"
        assert {t["status"] for t in snap_budget["threads"]} == {"Error"}
        budget_errors = [
            e
            for e in snap_budget["events"]
            if e["eventType"] == "THREAD_ERROR"
            and e["payload"]["error"] == "Model attempt budget exhausted for this actor turn"
        ]
        assert len(budget_errors) == 3
        with psycopg.connect(_libpq_dsn(dsn)) as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT inference_attempts FROM vendor_threads WHERE rfq_id = %s "
                "ORDER BY vendor_key",
                (rfq_budget,),
            )
            assert [row[0] for row in cur.fetchall()] == [MAX_INFERENCE_ATTEMPTS] * 3
        # A timed-out slice may end after the attempt is charged but before model dispatch.
        assert 0 < slow_adapter.calls <= MAX_INFERENCE_ATTEMPTS * 3

    # 2. Repeated abandoned execution leases hit MAX_ABANDONED_LEASES and terminate as Failed.
    with _pg_client(clock) as client:
        rfq2, _ = _launch_demo(client, buyer, "pg-lease-exhaust")
        repo = _container(client).repo
        for _ in range(MAX_ABANDONED_LEASES):
            lease = repo.claim_execution(rfq2, now=clock[0])
            assert lease is not None
            _expire_lease_in_pg(dsn, rfq2)
        with psycopg.connect(_libpq_dsn(dsn)) as conn, conn.cursor() as cur:
            cur.execute("SELECT execution_abandons FROM rfqs WHERE id = %s", (rfq2,))
            assert cur.fetchone() == (MAX_ABANDONED_LEASES - 1,)
        res2 = client.post(f"/api/v1/rfqs/{rfq2}/execute", headers=buyer)
        assert res2.status_code == 200
        assert res2.json() == {"status": "Failed", "workRemaining": False}
        snap2 = client.get(f"/api/v1/rfqs/{rfq2}", headers=buyer).json()
        assert snap2["status"] == "Failed"
        resumed = [e for e in snap2["events"] if e["eventType"] == "EXECUTION_RESUMED"]
        assert resumed[-1]["payload"]["abandonedLeases"] == MAX_ABANDONED_LEASES
        assert any(
            e["eventType"] == "THREAD_ERROR"
            and e["payload"]["error"] == "Execution lease recovery budget exhausted"
            for e in snap2["events"]
        )
        assert any(e["eventType"] == "RFQ_FAILED" for e in snap2["events"])
        with psycopg.connect(_libpq_dsn(dsn)) as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT execution_generation, execution_abandons, execution_lease_until "
                "FROM rfqs WHERE id = %s",
                (rfq2,),
            )
            assert cur.fetchone() == (MAX_ABANDONED_LEASES + 1, 0, None)
