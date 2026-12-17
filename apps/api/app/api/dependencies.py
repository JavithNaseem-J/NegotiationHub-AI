"""FastAPI dependency container, reverse-proxy IP extraction, and uniform errors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from hashlib import sha256
from re import fullmatch
from typing import Annotated, Any

from fastapi import Depends, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from langgraph.checkpoint.base import BaseCheckpointSaver
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.ai.adapter import ModelAdapter
from app.api.schemas import serialize_vendor_seat
from app.api.wire import ErrorDetail, ErrorEnvelope
from app.db.models import utc_now
from app.db.repository import AuditRepository, InvalidBuyerCapabilityError, RateLimiter
from app.domain.demos import VendorPersona
from app.engine.graph import NegotiationEngine
from app.settings import Settings
from app.telemetry import ObservabilityStatus


@dataclass(slots=True)
class AppContainer:
    """Shared backend dependencies bound to FastAPI app.state."""

    settings: Settings
    engine: Engine
    session_factory: sessionmaker[Session]
    repo: AuditRepository
    rate_limiter: RateLimiter
    model_adapter: ModelAdapter
    checkpointer: BaseCheckpointSaver[Any] | None = None
    clock: Callable[[], datetime] = utc_now
    observability: ObservabilityStatus = field(
        default_factory=lambda: ObservabilityStatus(langfuse_enabled=False, sentry_enabled=False)
    )

    def build_engine(
        self,
        *,
        personas_by_key: dict[str, VendorPersona] | None = None,
    ) -> NegotiationEngine:
        """Create a NegotiationEngine sharing repo, adapter, checkpointer, and clock."""
        return NegotiationEngine(
            repo=self.repo,
            model_adapter=self.model_adapter,
            checkpointer=self.checkpointer,
            personas_by_key=personas_by_key,
            max_rounds=self.settings.max_rounds,
            human_timeout_seconds=self.settings.human_timeout_seconds,
            clock=self.clock,
            observability=self.observability,
            vendor_receipt=lambda bundle, seat_id: serialize_vendor_seat(
                bundle, seat_id
            ).model_dump(mode="json", by_alias=True),
        )


def get_container(request: Request) -> AppContainer:
    """Retrieve AppContainer from FastAPI request state."""
    container: AppContainer = request.app.state.container
    return container


ContainerDep = Annotated[AppContainer, Depends(get_container)]


def buyer_digest(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
    ],
) -> str:
    """Read a buyer bearer capability and pass only its digest into application code."""
    if credentials is None or not fullmatch(r"buy_[A-Za-z0-9_-]{43}", credentials.credentials):
        raise InvalidBuyerCapabilityError()
    return sha256(credentials.credentials.encode()).hexdigest()


BuyerDigest = Annotated[str, Depends(buyer_digest)]


def require_buyer(rfq_id: str, digest: BuyerDigest, container: ContainerDep) -> str:
    container.repo.authorize_buyer(rfq_id, digest, now=container.clock())
    return digest


BuyerOwner = Annotated[str, Depends(require_buyer)]


def scoped_idempotency_key(scope: str, key: str) -> str:
    """Keep caller-supplied keys opaque at rest and isolated by capability."""
    return sha256(f"{scope}:{key}".encode()).hexdigest()


def get_client_ip(request: Request) -> str:
    """Extract rightmost proxy-appended IP so client headers cannot spoof IP quotas."""
    vercel_ip = request.headers.get("x-vercel-forwarded-for")
    if vercel_ip:
        return vercel_ip.split(",")[-1].strip()
    real_ip = request.headers.get("x-real-ip")
    if real_ip:
        return real_ip.strip()
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


def make_error_response(
    *,
    status_code: int,
    code: str,
    message: str,
    request_id: str,
    details: Any = None,
) -> JSONResponse:
    """Build uniform API error envelope `{ error: { code, message, details, requestId } }`."""
    envelope = ErrorEnvelope(
        error=ErrorDetail(code=code, message=message, details=details, request_id=request_id)
    )
    return JSONResponse(
        status_code=status_code,
        headers={"Cache-Control": "no-store"},
        content=envelope.model_dump(mode="json", by_alias=True),
    )
