"""SSE streaming execution/replay, Live Human Vendor turns, and cron cleanup routes."""

from __future__ import annotations

import asyncio
import hmac
import json
from collections.abc import AsyncIterator
from re import fullmatch
from typing import Annotated, Literal, cast

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse

from app.api.dependencies import BuyerOwner, ContainerDep, make_error_response
from app.api.events import serialize_audit_event
from app.api.schemas import (
    RfqDetailResponse,
    serialize_rfq_bundle,
)
from app.api.wire import CamelModel, ErrorEnvelope, RfqStatus
from app.db.models import AuditEventRecord, RfqRecord, VendorThreadRecord
from app.db.repository import InvalidBuyerCapabilityError, InvalidEventCursorError
from app.domain.demos import VendorPersona, get_demo_scenario
from app.domain.guardrails import PaymentTerm
from app.engine.graph import execution_remaining
from app.telemetry import emit_json_log

router = APIRouter()
_TERMINAL_RFQ_STATUSES = frozenset(
    {"PendingApproval", "NoDeal", "Failed", "Approved", "Rejected", "Cancelled"}
)


class TimeoutCheckResponse(CamelModel):
    """Result of evaluating persisted human turn deadlines."""

    expired_thread_ids: list[str]
    rfq: RfqDetailResponse


class ExecutionResponse(CamelModel):
    status: RfqStatus
    work_remaining: bool


def _personas_for_rfq(
    bundle_rfq: RfqRecord, bundle_threads: list[VendorThreadRecord]
) -> dict[str, VendorPersona]:
    if bundle_rfq.scenario_key:
        try:
            scenario = get_demo_scenario(bundle_rfq.scenario_key)
            return {v.vendor_key: v for v in scenario.vendors}
        except KeyError:
            pass
    return {
        t.vendor_key: VendorPersona(
            vendor_key=t.vendor_key,
            vendor_name=t.vendor_name,
            style="cooperative",
            opening_unit_price=round(bundle_rfq.max_unit_price * 1.05, 2),
            floor_unit_price=round(bundle_rfq.target_unit_price * 1.02, 2),
            typical_delivery_days=max(1, bundle_rfq.max_delivery_days - 2),
            preferred_payment_terms=cast(PaymentTerm, bundle_rfq.preferred_payment_term),
        )
        for t in bundle_threads
        if t.mode == "AI"
    }


def _format_sse_frame(event: AuditEventRecord, opening_head: int) -> str:
    data = serialize_audit_event(event).model_dump(mode="json", by_alias=True)
    delivery: Literal["replay", "live"] = "replay" if event.cursor <= opening_head else "live"
    data["delivery"] = delivery
    return (
        f"id: v1:{event.rfq_id}:{event.cursor}\nevent: audit\n"
        f"data: {json.dumps(data, ensure_ascii=False)}\n\n"
    )


def _resume_cursor(rfq_id: str, after: int, last_event_id: str | None, head: int) -> int:
    if last_event_id is not None:
        prefix = f"v1:{rfq_id}:"
        if not last_event_id.startswith(prefix) or not fullmatch(
            r"[0-9]{1,10}", last_event_id[len(prefix) :]
        ):
            raise InvalidEventCursorError("Use a valid resume cursor for this RFQ")
        after = max(after, int(last_event_id[len(prefix) :]))
    if after > head:
        raise InvalidEventCursorError("Resume cursor exceeds the committed RFQ cursor")
    return after


@router.post(
    "/rfqs/{rfq_id}/execute",
    response_model=ExecutionResponse,
    responses={403: {"model": ErrorEnvelope}, 409: {"model": ErrorEnvelope}},
)
async def execute_rfq(
    rfq_id: str, container: ContainerDep, _owner: BuyerOwner
) -> ExecutionResponse:
    bundle = await asyncio.to_thread(container.repo.get_rfq_bundle, rfq_id)
    personas = _personas_for_rfq(bundle.rfq, bundle.threads)
    updated = await container.build_engine(personas_by_key=personas).execute_rfq(rfq_id)
    return ExecutionResponse(
        status=cast(RfqStatus, updated.rfq.status),
        work_remaining=execution_remaining(updated),
    )


@router.get(
    "/rfqs/{rfq_id}/stream",
    response_class=StreamingResponse,
    responses={
        200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}},
        403: {"model": ErrorEnvelope},
    },
    openapi_extra={
        "x-sse-data-schema": {
            "allOf": [
                {"$ref": "#/components/schemas/AuditEvent"},
                {
                    "type": "object",
                    "required": ["delivery"],
                    "properties": {"delivery": {"enum": ["replay", "live"]}},
                },
            ]
        }
    },
)
async def stream_rfq_events(
    rfq_id: str,
    request: Request,
    container: ContainerDep,
    owner_digest: BuyerOwner,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
    after: int = Query(default=0, ge=0, le=2_147_483_647),
    follow: bool = Query(default=False),
) -> StreamingResponse:
    """Observe incremental committed events. Execution is owned by POST /execute."""
    if "after_id" in request.query_params:
        raise InvalidEventCursorError("Legacy audit IDs cannot resume a stream. Hydrate the RFQ.")
    _, opening_head = await asyncio.to_thread(container.repo.observation_head, rfq_id)
    cursor = _resume_cursor(rfq_id, after, last_event_id, opening_head)
    is_sqlite = container.engine.dialect.name == "sqlite"
    poll_interval = 0.25 if is_sqlite else 0.5
    max_polls = 20 if is_sqlite else 10

    async def _generator() -> AsyncIterator[str]:
        nonlocal cursor
        polls = 0
        now = container.clock()
        if is_sqlite:
            try:
                await asyncio.to_thread(
                    container.repo.authorize_buyer, rfq_id, owner_digest, now=now
                )
            except InvalidBuyerCapabilityError:
                return
        loop = asyncio.get_running_loop()
        recheck_at = loop.time() + 1

        def _poll_sqlite(recheck: bool, after_cur: int) -> tuple[str, list[AuditEventRecord]]:
            if recheck:
                container.repo.authorize_buyer(rfq_id, owner_digest, now=container.clock())
            status_val, _ = container.repo.observation_head(rfq_id)
            events_list = container.repo.list_events_after_cursor(rfq_id, after_cur)
            return status_val, events_list

        while True:
            try:
                if is_sqlite:
                    recheck_needed = loop.time() >= recheck_at
                    status, new_events = await asyncio.to_thread(
                        _poll_sqlite, recheck_needed, cursor
                    )
                    if recheck_needed:
                        recheck_at = loop.time() + 1
                else:
                    status, new_events = await asyncio.to_thread(
                        container.repo.poll_buyer_events,
                        rfq_id,
                        owner_digest,
                        after_cursor=cursor,
                        now=container.clock(),
                    )
            except InvalidBuyerCapabilityError:
                return
            terminal = status in _TERMINAL_RFQ_STATUSES
            for ev in new_events:
                yield _format_sse_frame(ev, opening_head)
                cursor = ev.cursor
            if not follow or terminal or polls >= max_polls:
                return
            polls += 1
            if polls % (8 if is_sqlite else 4) == 0:
                yield ": heartbeat\n\n"
            await asyncio.sleep(poll_interval)

    return StreamingResponse(
        _generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store, no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post(
    "/rfqs/{rfq_id}/check-timeouts",
    response_model=TimeoutCheckResponse,
    responses={403: {"model": ErrorEnvelope}, 409: {"model": ErrorEnvelope}},
)
async def check_rfq_timeouts(
    rfq_id: str,
    request: Request,
    container: ContainerDep,
    _owner: BuyerOwner,
) -> TimeoutCheckResponse:
    """Expire due 3-minute human vendor deadlines and resume paused graphs cleanly."""
    await asyncio.to_thread(container.repo.get_rfq_bundle, rfq_id)
    engine = container.build_engine()
    expired = await engine.check_human_timeouts(rfq_id)
    bundle = await asyncio.to_thread(container.repo.get_rfq_bundle, rfq_id)
    if expired:
        emit_json_log(
            "human_turn_timeout",
            request_id=getattr(request.state, "request_id", None),
            rfq_id=rfq_id,
            expiredThreadIds=expired,
        )
    return TimeoutCheckResponse(
        expired_thread_ids=expired,
        rfq=serialize_rfq_bundle(bundle),
    )


def _extract_cron_token(auth_header: str | None, legacy_header: str | None) -> str | None:
    if auth_header and auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    if legacy_header:
        return legacy_header.strip()
    return None


@router.get("/internal/cleanup", responses={403: {"model": ErrorEnvelope}})
@router.post("/internal/cleanup", include_in_schema=False)
def run_retention_cleanup(
    request: Request,
    container: ContainerDep,
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
    cron_secret: Annotated[str | None, Header(alias="X-Cron-Secret")] = None,
) -> JSONResponse:
    """Run 30-day retention & checkpoint cleanup for Vercel Cron (Bearer) or internal triggers."""
    expected = container.settings.cron_secret
    presented = _extract_cron_token(authorization, cron_secret)
    request_id = getattr(request.state, "request_id", "unknown")
    if not expected or not presented or not hmac.compare_digest(expected, presented):
        return make_error_response(
            status_code=403,
            code="INVALID_CRON_SECRET",
            message="Missing or invalid cron authorization secret",
            request_id=request_id,
        )

    deleted = container.repo.purge_expired_data(now=container.clock())
    emit_json_log("retention_cleanup", request_id=request_id, deletedRows=deleted)
    return JSONResponse(status_code=200, content={"deletedRows": deleted})
