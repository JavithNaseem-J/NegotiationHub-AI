"""Capability-bound vendor reads and replies with an explicit publication boundary."""

import asyncio
from re import fullmatch
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader

from app.api.dependencies import ContainerDep, make_error_response, scoped_idempotency_key
from app.api.schemas import (
    ScopedHumanReplyRequest,
    VendorSeatResponse,
    serialize_vendor_seat,
)
from app.api.wire import ErrorEnvelope
from app.db.models import VendorThreadRecord
from app.db.repository import (
    ConflictError,
    InFlightIdempotencyError,
    InvalidSeatTokenError,
    NotFoundError,
    ReplyIntent,
)
from app.engine.graph import human_timeouts_pending
from app.telemetry import emit_json_log

router = APIRouter(responses={403: {"model": ErrorEnvelope}})
_vendor_capability = APIKeyHeader(
    name="X-Vendor-Seat-Token", scheme_name="VendorSeatCapability", auto_error=False
)


def _require_seat(
    seat_id: str,
    container: ContainerDep,
    token: Annotated[str | None, Depends(_vendor_capability)],
) -> VendorThreadRecord:
    if token is None or not fullmatch(r"vnd_[A-Za-z0-9_-]{43}", token):
        raise InvalidSeatTokenError("Invalid or inactive human vendor seat")
    return container.repo.verify_seat_token(seat_id, token, now=container.clock())


VendorSeat = Annotated[VendorThreadRecord, Depends(_require_seat)]


@router.get("/vendor-seats/{seat_id}", response_model=VendorSeatResponse)
async def get_vendor_seat(container: ContainerDep, seat: VendorSeat) -> VendorSeatResponse:
    """Hydrate one seat and reconcile its deadline without returning buyer data."""
    try:
        bundle = await asyncio.to_thread(
            container.repo.get_rfq_bundle, seat.rfq_id, vendor_seat_id=seat.id
        )
        if human_timeouts_pending(bundle, container.clock()):
            await container.build_engine().check_human_timeouts(seat.rfq_id)
            bundle = await asyncio.to_thread(
                container.repo.get_rfq_bundle, seat.rfq_id, vendor_seat_id=seat.id
            )
    except NotFoundError:
        raise InvalidSeatTokenError("Invalid or inactive human vendor seat") from None
    return serialize_vendor_seat(bundle, seat.id)


@router.post(
    "/vendor-seats/{seat_id}/reply",
    response_model=VendorSeatResponse,
    responses={202: {"model": VendorSeatResponse}, 409: {"model": ErrorEnvelope}},
)
async def submit_vendor_reply(
    payload: ScopedHumanReplyRequest,
    request: Request,
    container: ContainerDep,
    seat: VendorSeat,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1)],
) -> JSONResponse:
    if not idempotency_key.strip():
        return make_error_response(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Idempotency-Key header is required",
            request_id=request.state.request_id,
        )
    key = scoped_idempotency_key(
        f"seat:{seat.id}:{seat.invite_version}:{seat.seat_token_hash}", idempotency_key.strip()
    )
    intent = ReplyIntent(key, f"/api/v1/vendor-seats/{seat.id}/reply", await request.body())
    cached = await asyncio.to_thread(container.repo.read_reply, intent, now=container.clock())
    if cached is not None:
        return JSONResponse(status_code=cached[0], content=cached[1])
    try:
        bundle = await container.build_engine().submit_human_reply(
            seat.rfq_id,
            seat.id,
            action=payload.action,
            unit_price=payload.unit_price,
            delivery_days=payload.delivery_days,
            payment_terms=payload.payment_terms,
            message=payload.message,
            turn_ref=str(payload.turn_ref),
            invite_digest=seat.seat_token_hash,
            invite_version=seat.invite_version,
            intent=intent,
        )
    except InFlightIdempotencyError:
        raise
    except ConflictError:
        raise ConflictError("This vendor turn is no longer open") from None
    except NotFoundError:
        raise InvalidSeatTokenError("Invalid or inactive human vendor seat") from None
    receipt = await asyncio.to_thread(container.repo.read_reply, intent, now=container.clock())
    if receipt is None:
        body = serialize_vendor_seat(bundle, seat.id).model_dump(mode="json", by_alias=True)
        return JSONResponse(content=body, status_code=202)
    emit_json_log(
        "human_vendor_reply",
        request_id=request.state.request_id,
        rfq_id=seat.rfq_id,
        threadId=seat.id,
        action=payload.action,
    )
    return JSONResponse(status_code=receipt[0], content=receipt[1])
