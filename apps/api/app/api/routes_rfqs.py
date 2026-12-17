"""Core REST endpoints for health, demos, RFQ creation, decision, and No Deal rerun."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Header, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.dependencies import (
    AppContainer,
    BuyerDigest,
    BuyerOwner,
    ContainerDep,
    get_client_ip,
    make_error_response,
    scoped_idempotency_key,
)
from app.api.schemas import (
    CancelRfqRequest,
    CreateRfqRequest,
    DecisionRequest,
    DemoLaunchRequest,
    DemoScenarioResponse,
    HealthResponse,
    LaunchReceipt,
    RerunRequest,
    RfqDetailResponse,
    SeatInvitationRequest,
    SeatInvitationResponse,
    serialize_demo_scenario,
    serialize_launch_receipt,
    serialize_rfq_bundle,
)
from app.api.wire import ErrorEnvelope
from app.domain.demos import get_demo_scenario, list_demo_scenarios
from app.domain.guardrails import BuyerRules
from app.domain.scoring import ScoringWeights, resolve_weights

router = APIRouter()


async def _run_idempotent(
    *,
    container: AppContainer,
    request: Request,
    idempotency_key: str,
    endpoint: str,
    owner_digest: str,
    status_code: int,
    handler: Callable[[Session], RfqDetailResponse | LaunchReceipt],
) -> JSONResponse:
    if not idempotency_key.strip():
        return make_error_response(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Idempotency-Key header is required",
            request_id=getattr(request.state, "request_id", "unknown"),
        )

    clean_key = scoped_idempotency_key(owner_digest, idempotency_key.strip())
    raw_body = await request.body()

    def _run_tx() -> tuple[int, dict[str, object]]:
        with container.session_factory() as transaction:
            cached = container.repo.claim_idempotency(
                clean_key, endpoint, raw_body, now=container.clock(), transaction=transaction
            )
            if cached is not None:
                rfq_id = cached[1]["id"]
                container.repo.authorize_buyer(rfq_id, owner_digest, now=container.clock())
                if status_code == 201:
                    replay: RfqDetailResponse | LaunchReceipt = LaunchReceipt.model_validate(
                        cached[1]
                    )
                elif "closestRejectedOffers" not in cached[1]:
                    # Preserve the committed decision while projecting a pre-upgrade response.
                    replay = serialize_rfq_bundle(container.repo.get_rfq_bundle(rfq_id))
                else:
                    replay = RfqDetailResponse.model_validate(cached[1])
                return cached[0], replay.model_dump(mode="json", by_alias=True)
            result = handler(transaction)
            payload = result.model_dump(mode="json", by_alias=True)
            container.repo.complete_idempotency(
                clean_key,
                status_code=status_code,
                response_body=payload,
                transaction=transaction,
            )
            transaction.commit()
            return status_code, payload

    resp_status, resp_content = await asyncio.to_thread(_run_tx)
    return JSONResponse(status_code=resp_status, content=resp_content)


def _check_rate_limit(
    container: AppContainer, request: Request, transaction: Session | None
) -> None:
    container.rate_limiter.check_and_increment(
        get_client_ip(request),
        container.settings.rate_limit_salt,
        ip_limit_per_hour=container.settings.ip_limit_per_hour,
        daily_limit=container.settings.daily_demo_limit,
        now=container.clock(),
        transaction=transaction,
    )


@router.get("/health", response_model=HealthResponse, responses={503: {"model": HealthResponse}})
def get_health(container: ContainerDep) -> JSONResponse:
    """Return service liveness, database readiness (503 when degraded), and LLM mode."""
    db_ok = True
    try:
        with container.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        db_ok = False

    body = HealthResponse(
        status="ok" if db_ok else "degraded",
        database="ok" if db_ok else "degraded",
        llm_mode=getattr(container.model_adapter, "inference_mode", None),
    )
    return JSONResponse(
        status_code=200 if db_ok else 503,
        content=body.model_dump(mode="json", by_alias=True),
    )


@router.get("/demos", response_model=list[DemoScenarioResponse])
def get_demos() -> list[DemoScenarioResponse]:
    """List preloaded synthetic demo scenarios for 1-click launch."""
    return [serialize_demo_scenario(s) for s in list_demo_scenarios()]


@router.post(
    "/rfqs/demo",
    status_code=201,
    response_model=LaunchReceipt,
    responses={
        403: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        409: {"model": ErrorEnvelope},
        429: {"model": ErrorEnvelope},
    },
)
async def launch_demo_rfq(
    payload: DemoLaunchRequest,
    request: Request,
    container: ContainerDep,
    owner_digest: BuyerDigest,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1)],
) -> JSONResponse:
    """Create a preloaded Draft RFQ, ready for a separate execute request."""
    scenario = get_demo_scenario(payload.scenario_key)

    def _execute(transaction: Session) -> LaunchReceipt:
        _check_rate_limit(container, request, transaction)
        vendors: list[tuple[str, str, str]] = [
            (v.vendor_key, v.vendor_name, "AI") for v in scenario.vendors
        ]
        if payload.include_live_human:
            vendors.append(("live_partner", "Live Partner Seat", "LIVE_HUMAN"))

        rfq_id, _ = container.repo.create_rfq(
            item_name=scenario.item_name,
            quantity=scenario.quantity,
            buyer_rules=scenario.buyer_rules,
            preferred_payment_term=scenario.preferred_payment_term,
            scoring_preset=scenario.default_preset,
            weights=resolve_weights(scenario.default_preset),
            vendors=vendors,
            scenario_key=scenario.key,
            owner_digest=owner_digest,
            now=container.clock(),
            transaction=transaction,
        )
        return serialize_launch_receipt(
            container.repo.get_rfq_bundle(rfq_id, transaction=transaction),
        )

    return await _run_idempotent(
        container=container,
        request=request,
        idempotency_key=idempotency_key,
        endpoint="/api/v1/rfqs/demo",
        owner_digest=owner_digest,
        status_code=201,
        handler=_execute,
    )


@router.post(
    "/rfqs",
    status_code=201,
    response_model=LaunchReceipt,
    responses={
        403: {"model": ErrorEnvelope},
        409: {"model": ErrorEnvelope},
        413: {"model": ErrorEnvelope},
        429: {"model": ErrorEnvelope},
    },
)
async def create_custom_rfq(
    payload: CreateRfqRequest,
    request: Request,
    container: ContainerDep,
    owner_digest: BuyerDigest,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1)],
) -> JSONResponse:
    """Create a five-field Draft RFQ, ready for a separate execute request."""

    def _execute(transaction: Session) -> LaunchReceipt:
        _check_rate_limit(container, request, transaction)
        rules = BuyerRules(
            target_unit_price=payload.target_unit_price,
            max_unit_price=payload.max_unit_price,
            max_delivery_days=payload.max_delivery_days,
            allowed_payment_terms=tuple(payload.allowed_payment_terms),
        )
        custom = (
            ScoringWeights(
                price=payload.custom_weights.price,
                delivery=payload.custom_weights.delivery,
                payment=payload.custom_weights.payment,
            )
            if payload.custom_weights is not None
            else None
        )
        weights = resolve_weights(payload.scoring_preset, custom_weights=custom)
        vendors: list[tuple[str, str, str]] = [
            (v.vendor_key, v.resolved_name(), str(v.mode)) for v in payload.vendors
        ]
        rfq_id, _ = container.repo.create_rfq(
            item_name=payload.item_name,
            quantity=payload.quantity,
            buyer_rules=rules,
            preferred_payment_term=payload.preferred_payment_term,
            scoring_preset=payload.scoring_preset,
            weights=weights,
            vendors=vendors,
            owner_digest=owner_digest,
            now=container.clock(),
            transaction=transaction,
        )
        return serialize_launch_receipt(
            container.repo.get_rfq_bundle(rfq_id, transaction=transaction),
        )

    return await _run_idempotent(
        container=container,
        request=request,
        idempotency_key=idempotency_key,
        endpoint="/api/v1/rfqs",
        owner_digest=owner_digest,
        status_code=201,
        handler=_execute,
    )


@router.get(
    "/rfqs/{rfq_id}",
    response_model=RfqDetailResponse,
    responses={403: {"model": ErrorEnvelope}},
)
async def get_rfq(rfq_id: str, container: ContainerDep, _owner: BuyerOwner) -> RfqDetailResponse:
    """Expire due human turn deadlines first, then return hydrated RFQ details."""
    engine = container.build_engine()
    await engine.check_human_timeouts(rfq_id)
    bundle = await asyncio.to_thread(container.repo.get_rfq_bundle, rfq_id)
    return serialize_rfq_bundle(bundle)


@router.post(
    "/rfqs/{rfq_id}/owner/revoke",
    status_code=204,
    responses={403: {"model": ErrorEnvelope}},
)
def revoke_rfq_owner(rfq_id: str, container: ContainerDep, owner_digest: BuyerOwner) -> Response:
    container.repo.revoke_buyer(rfq_id, owner_digest, now=container.clock())
    return Response(status_code=204)


@router.post(
    "/rfqs/{rfq_id}/vendor-seats/{seat_id}/invitation",
    response_model=SeatInvitationResponse,
    responses={403: {"model": ErrorEnvelope}, 409: {"model": ErrorEnvelope}},
)
def set_vendor_invitation(
    rfq_id: str,
    seat_id: str,
    payload: SeatInvitationRequest,
    container: ContainerDep,
    owner_digest: BuyerOwner,
) -> SeatInvitationResponse:
    now = container.clock()
    seat = container.repo.set_invitation(
        rfq_id,
        owner_digest,
        seat_id,
        expected_version=payload.expected_version,
        token_digest=payload.token_digest,
        now=now,
    )
    return SeatInvitationResponse(
        seat_id=seat.id, version=seat.invite_version, expires_at=seat.seat_token_expires_at
    )


@router.post(
    "/rfqs/{rfq_id}/decision",
    response_model=RfqDetailResponse,
    responses={403: {"model": ErrorEnvelope}, 409: {"model": ErrorEnvelope}},
)
async def decide_rfq(
    rfq_id: str,
    payload: DecisionRequest,
    request: Request,
    container: ContainerDep,
    owner_digest: BuyerOwner,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1)],
) -> JSONResponse:
    """Record APPROVE_RECOMMENDED, SWITCH_AND_APPROVE, or REJECT_ALL decision (BR-03, BR-04)."""

    def _execute(transaction: Session) -> RfqDetailResponse:
        engine = container.build_engine()
        updated = engine.decide_rfq_sync(
            rfq_id,
            expected_version=payload.expected_version,
            decision=payload.decision,
            selected_thread_id=payload.selected_thread_id,
            reason=payload.reason,
            owner_digest=owner_digest,
            transaction=transaction,
        )
        return serialize_rfq_bundle(updated)

    return await _run_idempotent(
        container=container,
        request=request,
        idempotency_key=idempotency_key,
        endpoint=f"/api/v1/rfqs/{rfq_id}/decision",
        owner_digest=owner_digest,
        status_code=200,
        handler=_execute,
    )


@router.post(
    "/rfqs/{rfq_id}/cancel",
    response_model=RfqDetailResponse,
    responses={403: {"model": ErrorEnvelope}, 409: {"model": ErrorEnvelope}},
)
async def cancel_rfq(
    rfq_id: str,
    payload: CancelRfqRequest,
    request: Request,
    container: ContainerDep,
    owner_digest: BuyerOwner,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1)],
) -> JSONResponse:
    """Cancel an active Draft or Negotiating RFQ cleanly with an audit event."""

    def _execute(transaction: Session) -> RfqDetailResponse:
        engine = container.build_engine()
        updated = engine.cancel_rfq_sync(
            rfq_id,
            expected_version=payload.expected_version,
            reason=payload.reason,
            owner_digest=owner_digest,
            transaction=transaction,
        )
        return serialize_rfq_bundle(updated)

    return await _run_idempotent(
        container=container,
        request=request,
        idempotency_key=idempotency_key,
        endpoint=f"/api/v1/rfqs/{rfq_id}/cancel",
        owner_digest=owner_digest,
        status_code=200,
        handler=_execute,
    )


@router.post(
    "/rfqs/{rfq_id}/rerun",
    status_code=201,
    response_model=LaunchReceipt,
    responses={
        403: {"model": ErrorEnvelope},
        409: {"model": ErrorEnvelope},
        429: {"model": ErrorEnvelope},
    },
)
async def rerun_rfq(
    rfq_id: str,
    payload: RerunRequest,
    request: Request,
    container: ContainerDep,
    owner_digest: BuyerOwner,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1)],
) -> JSONResponse:
    """Clone an eligible NoDeal or Failed RFQ into a fresh linked Draft."""

    def _execute(transaction: Session) -> LaunchReceipt:
        _check_rate_limit(container, request, transaction)
        engine = container.build_engine()
        new_rfq_id, _ = engine.rerun_no_deal_sync(
            rfq_id,
            target_unit_price=payload.target_unit_price,
            max_unit_price=payload.max_unit_price,
            max_delivery_days=payload.max_delivery_days,
            scoring_preset=payload.scoring_preset,
            custom_weights=ScoringWeights.model_validate(payload.custom_weights.model_dump())
            if payload.custom_weights is not None
            else None,
            owner_digest=owner_digest,
            transaction=transaction,
        )
        return serialize_launch_receipt(
            container.repo.get_rfq_bundle(new_rfq_id, transaction=transaction),
        )

    return await _run_idempotent(
        container=container,
        request=request,
        idempotency_key=idempotency_key,
        endpoint=f"/api/v1/rfqs/{rfq_id}/rerun",
        owner_digest=owner_digest,
        status_code=201,
        handler=_execute,
    )
