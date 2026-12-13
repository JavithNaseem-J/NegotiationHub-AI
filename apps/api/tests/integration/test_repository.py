"""Integration tests for AuditRepository, idempotency, locking, and RateLimiter."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

from alembic import command
from app.db.models import create_db_engine, normalize_db_url
from app.db.repository import (
    AuditRepository,
    ConflictError,
    IdempotencyMismatchError,
    ImmutableRfqError,
    InFlightIdempotencyError,
    InvalidSeatTokenError,
    NotFoundError,
    RateLimiter,
    RateLimitExceededError,
)
from app.domain.guardrails import BuyerRules
from app.domain.scoring import ScoringPreset, resolve_weights


def _setup_repo(tmp_path: Path) -> tuple[AuditRepository, RateLimiter]:
    db_file = tmp_path / "test_repo.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    alembic_cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(alembic_cfg, "head")

    engine = create_db_engine(db_url)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    return AuditRepository(session_factory), RateLimiter(session_factory)


def test_create_rfq_seat_token_and_immutable_approval_lock(tmp_path: Path) -> None:
    repo, _ = _setup_repo(tmp_path)
    rules = BuyerRules(
        target_unit_price=160.0,
        max_unit_price=180.0,
        max_delivery_days=14,
        allowed_payment_terms=("NET_30", "NET_15"),
    )
    weights = resolve_weights(ScoringPreset.BALANCED)

    rfq_id, seat_tokens = repo.create_rfq(
        item_name="Ergonomic Chairs",
        quantity=200,
        buyer_rules=rules,
        preferred_payment_term="NET_30",
        scoring_preset=ScoringPreset.BALANCED,
        weights=weights,
        vendors=[
            ("alpha_supply", "Alpha Supply", "AI"),
            ("human_vendor", "Human Demo Vendor", "LIVE_HUMAN"),
        ],
    )
    assert len(seat_tokens) == 1
    human_thread_id, raw_token = next(iter(seat_tokens.items()))

    repo.verify_seat_token(human_thread_id, raw_token)
    with pytest.raises(InvalidSeatTokenError):
        repo.verify_seat_token(human_thread_id, "wrong-token")

    bundle = repo.get_rfq_bundle(rfq_id)
    assert bundle.rfq.status == "Draft"
    assert len(bundle.threads) == 2

    repo.transition_rfq_status(rfq_id, expected_version=1, new_status="PendingApproval")
    with pytest.raises(ConflictError):
        repo.transition_rfq_status(rfq_id, expected_version=1, new_status="Approved")

    repo.transition_rfq_status(
        rfq_id,
        expected_version=2,
        new_status="Approved",
        winning_thread_id=human_thread_id,
        decision_reason="Best balanced offer",
    )
    with pytest.raises(ImmutableRfqError):
        repo.transition_rfq_status(rfq_id, expected_version=3, new_status="Rejected")


def test_live_human_deadline_expiry_and_concurrent_reply_race(tmp_path: Path) -> None:
    repo, _ = _setup_repo(tmp_path)
    rules = BuyerRules(
        target_unit_price=100.0,
        max_unit_price=120.0,
        max_delivery_days=10,
        allowed_payment_terms=("NET_30",),
    )
    rfq_id, seat_tokens = repo.create_rfq(
        item_name="Labels",
        quantity=500,
        buyer_rules=rules,
        preferred_payment_term="NET_30",
        scoring_preset=ScoringPreset.BALANCED,
        weights=resolve_weights(ScoringPreset.BALANCED),
        vendors=[("hv", "Human Vendor", "LIVE_HUMAN"), ("ai", "AI Vendor", "AI")],
    )
    thread_id = next(iter(seat_tokens))
    t0 = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
    repo.set_human_deadline(thread_id, expected_version=1, deadline=t0 + timedelta(minutes=3))

    expired = repo.expire_due_human_threads(rfq_id, now=t0 + timedelta(minutes=3, seconds=1))
    assert expired == [thread_id]

    with pytest.raises(ConflictError):
        repo.update_thread(
            thread_id,
            expected_version=2,
            status="Converged",
        )


def test_idempotency_claim_replay_conflict_and_payload_mismatch(tmp_path: Path) -> None:
    repo, _ = _setup_repo(tmp_path)
    body_a = b'{"scenario":"chairs"}'
    body_b = b'{"scenario":"boxes"}'

    assert repo.claim_idempotency("key-1", "/api/v1/rfqs/demo", body_a) is None

    with pytest.raises(InFlightIdempotencyError):
        repo.claim_idempotency("key-1", "/api/v1/rfqs/demo", body_a)

    with pytest.raises(IdempotencyMismatchError):
        repo.claim_idempotency("key-1", "/api/v1/rfqs/demo", body_b)

    repo.complete_idempotency(
        "key-1",
        status_code=201,
        response_body={"rfqId": "123", "liveSeatToken": "raw-token-not-stored"},
    )
    replayed = repo.claim_idempotency("key-1", "/api/v1/rfqs/demo", body_a)
    assert replayed == (201, {"rfqId": "123", "liveSeatToken": None})

    # Released IN_PROGRESS claim allows clean retry
    assert repo.claim_idempotency("key-rel", "/api/v1/rfqs/demo", body_a) is None
    repo.release_idempotency("key-rel")
    assert repo.claim_idempotency("key-rel", "/api/v1/rfqs/demo", body_a) is None


def test_rate_limiter_enforces_ip_and_daily_caps(tmp_path: Path) -> None:
    repo, limiter = _setup_repo(tmp_path)
    now = datetime(2026, 11, 28, 14, 0, tzinfo=UTC)

    limiter.check_and_increment("1.2.3.4", "salt", ip_limit_per_hour=2, daily_limit=5, now=now)
    limiter.check_and_increment("1.2.3.4", "salt", ip_limit_per_hour=2, daily_limit=5, now=now)
    with pytest.raises(RateLimitExceededError) as hourly:
        limiter.check_and_increment("1.2.3.4", "salt", ip_limit_per_hour=2, daily_limit=5, now=now)
    assert hourly.value.retry_after_seconds == 3600
    near_hour_end = now.replace(minute=59, second=59, microsecond=200_000)
    with pytest.raises(RateLimitExceededError) as hourly_boundary:
        limiter.check_and_increment(
            "1.2.3.4", "salt", ip_limit_per_hour=2, daily_limit=5, now=near_hour_end
        )
    assert hourly_boundary.value.retry_after_seconds == 1

    # Different IP still limited by global daily cap
    limiter.check_and_increment("5.6.7.8", "salt", ip_limit_per_hour=5, daily_limit=3, now=now)
    with pytest.raises(RateLimitExceededError) as daily:
        limiter.check_and_increment("5.6.7.8", "salt", ip_limit_per_hour=5, daily_limit=3, now=now)
    assert daily.value.retry_after_seconds == 10 * 3600
    near_day_end = now.replace(hour=23, minute=59, second=59, microsecond=200_000)
    with pytest.raises(RateLimitExceededError) as daily_boundary:
        limiter.check_and_increment(
            "5.6.7.8", "salt", ip_limit_per_hour=5, daily_limit=3, now=near_day_end
        )
    assert daily_boundary.value.retry_after_seconds == 1

    # Retention cleanup removes expired records safely
    deleted = repo.purge_expired_data(now=now + timedelta(days=31))
    assert deleted >= 1


def test_rounds_events_replay_and_db_url_normalization(tmp_path: Path) -> None:
    assert (
        normalize_db_url("postgres://ep-demo-pooler.example.internal/neondb")
        == "postgresql+psycopg://ep-demo-pooler.example.internal/neondb"
    )
    assert (
        normalize_db_url("postgresql://ep-demo-pooler.example.internal/neondb")
        == "postgresql+psycopg://ep-demo-pooler.example.internal/neondb"
    )
    pg_engine = create_db_engine("postgres://ep-demo-pooler.example.internal/neondb")
    assert isinstance(pg_engine.pool, NullPool)
    pg_engine.dispose()

    repo, _ = _setup_repo(tmp_path)
    rules = BuyerRules(
        target_unit_price=50.0,
        max_unit_price=60.0,
        max_delivery_days=7,
        allowed_payment_terms=("NET_30",),
    )
    with pytest.raises(ValueError):
        repo.create_rfq(
            item_name="Invalid Dual Human",
            quantity=10,
            buyer_rules=rules,
            preferred_payment_term="NET_30",
            scoring_preset=ScoringPreset.BALANCED,
            weights=resolve_weights(ScoringPreset.BALANCED),
            vendors=[
                ("h1", "Human One", "LIVE_HUMAN"),
                ("h2", "Human Two", "LIVE_HUMAN"),
            ],
        )

    with pytest.raises(ValueError):
        repo.create_rfq(
            item_name="Duplicate Key",
            quantity=10,
            buyer_rules=rules,
            preferred_payment_term="NET_30",
            scoring_preset=ScoringPreset.BALANCED,
            weights=resolve_weights(ScoringPreset.BALANCED),
            vendors=[("dup", "Dup One", "AI"), ("dup", "Dup Two", "AI")],
        )

    rfq_id, _ = repo.create_rfq(
        item_name="Monitor Arms",
        quantity=40,
        buyer_rules=rules,
        preferred_payment_term="NET_30",
        scoring_preset=ScoringPreset.BALANCED,
        weights=resolve_weights(ScoringPreset.BALANCED),
        vendors=[("v1", "Vendor One", "AI")],
    )
    bundle = repo.get_rfq_bundle(rfq_id)
    thread = bundle.threads[0]
    assert thread.status == "Active"

    updated = repo.update_thread(
        thread.id,
        expected_version=thread.version,
        status="Converged",
        current_round=2,
        latest_unit_price=52.0,
        latest_delivery_days=5,
        latest_payment_terms="NET_30",
        latest_message="Agreed at $52",
        price_score=80.0,
        delivery_score=90.0,
        payment_score=100.0,
        composite_score=86.5,
        clear_deadline=True,
    )
    assert updated.version == 2
    assert updated.composite_score == 86.5

    repo.record_round(
        rfq_id=rfq_id,
        thread_id=thread.id,
        round_number=1,
        actor="VENDOR_AI",
        action="COUNTER_OFFER",
        unit_price=52.0,
        delivery_days=5,
        payment_terms="NET_30",
        message="Best offer",
    )
    event_id = repo.append_event(rfq_id, "NEGOTIATION_COMPLETED", {"winner": thread.id})
    replay = repo.list_events_after(rfq_id, after_id=0)
    assert [ev.event_type for ev in replay] == [
        "RFQ_CREATED",
        "THREAD_STATUS_CHANGED",
        "ROUND_RECORDED",
        "NEGOTIATION_COMPLETED",
    ]
    assert repo.list_events_after(rfq_id, after_id=event_id) == []

    with pytest.raises(NotFoundError):
        repo.get_rfq_bundle("missing-rfq")
    with pytest.raises(InvalidSeatTokenError):
        repo.verify_seat_token("missing-thread", "tok")
