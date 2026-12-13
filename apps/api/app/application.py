"""FastAPI application factory, lifespan async checkpointer, security headers, and errors."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.ai.adapter import CerebrasAdapter, ModelAdapter, UpstreamLLMError
from app.ai.checkpointer import open_async_checkpointer
from app.ai.mock_adapter import MockModelAdapter
from app.api.dependencies import AppContainer, make_error_response
from app.api.routes_rfqs import router as rfqs_router
from app.api.routes_stream import router as stream_router
from app.api.routes_vendor import router as vendor_router
from app.api.wire import ErrorEnvelope
from app.db.models import create_db_engine, utc_now
from app.db.repository import (
    AuditRepository,
    ConflictError,
    IdempotencyMismatchError,
    ImmutableRfqError,
    InFlightIdempotencyError,
    InvalidBuyerCapabilityError,
    InvalidEventCursorError,
    InvalidSeatTokenError,
    NotFoundError,
    RateLimiter,
    RateLimitExceededError,
)
from app.settings import Settings, load_runtime_settings
from app.telemetry import (
    capture_exception_if_enabled,
    emit_json_log,
    init_observability,
    reset_current_request_id,
    set_current_request_id,
    shutdown_observability,
)

MAX_BODY_BYTES = 32_768

_EXCEPTION_MAP: list[tuple[type[Exception], int, str]] = [
    (ImmutableRfqError, 409, "RFQ_IMMUTABLE"),
    (InFlightIdempotencyError, 409, "IN_FLIGHT"),
    (ConflictError, 409, "STATE_CONFLICT"),
    (IdempotencyMismatchError, 422, "IDEMPOTENCY_KEY_REUSED"),
    (InvalidEventCursorError, 422, "INVALID_EVENT_CURSOR"),
    (InvalidBuyerCapabilityError, 403, "INVALID_BUYER_CAPABILITY"),
    (InvalidSeatTokenError, 403, "INVALID_SEAT_TOKEN"),
    (NotFoundError, 404, "RFQ_NOT_FOUND"),
    (RateLimitExceededError, 429, "RATE_LIMIT_EXCEEDED"),
    (UpstreamLLMError, 502, "UPSTREAM_LLM_UNAVAILABLE"),
    (KeyError, 404, "RFQ_NOT_FOUND"),
    (ValueError, 422, "VALIDATION_ERROR"),
]


def selector_loop_factory() -> asyncio.AbstractEventLoop:
    """Return a SelectorEventLoop so psycopg async works cleanly with uvicorn on Windows."""
    return asyncio.SelectorEventLoop()


def _resolve_adapter(settings: Settings, override: ModelAdapter | None) -> ModelAdapter:
    if override is not None:
        return override
    if settings.llm_mode == "cerebras":
        if settings.cerebras_api_key:
            return CerebrasAdapter(
                api_key=settings.cerebras_api_key,
                model=settings.cerebras_model,
                base_url=settings.cerebras_base_url,
            )
        if settings.app_env.lower() == "production":
            raise RuntimeError(
                "CEREBRAS_API_KEY is required when MODEL_MODE=cerebras in production"
            )
        emit_json_log(
            "llm_fallback_mock",
            configuredMode=settings.llm_mode,
            reason="missing_cerebras_api_key",
        )
    return MockModelAdapter()


def _register_middlewares(api: FastAPI) -> None:
    @api.middleware("http")
    async def security_and_body_limit(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = str(uuid4())
        request.state.request_id = request_id
        req_token = set_current_request_id(request_id)

        try:
            content_len = request.headers.get("content-length")
            if content_len and content_len.isdigit() and int(content_len) > MAX_BODY_BYTES:
                return make_error_response(
                    status_code=413,
                    code="PAYLOAD_TOO_LARGE",
                    message="Request payload exceeds 32 KB limit",
                    request_id=request_id,
                )

            if request.method in {"POST", "PUT", "PATCH"}:
                raw_body = await request.body()
                if len(raw_body) > MAX_BODY_BYTES:
                    return make_error_response(
                        status_code=413,
                        code="PAYLOAD_TOO_LARGE",
                        message="Request payload exceeds 32 KB limit",
                        request_id=request_id,
                    )

            response = await call_next(request)
            response.headers["X-Request-Id"] = request_id
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; frame-ancestors 'none'"
            )
            response.headers.setdefault("Cache-Control", "no-store")
            return response
        finally:
            reset_current_request_id(req_token)


def _register_exception_handlers(api: FastAPI) -> None:
    @api.exception_handler(StarletteHTTPException)
    async def http_error_handler(request: Request, exc: StarletteHTTPException) -> Response:
        code, message = {
            404: ("ROUTE_NOT_FOUND", "Route is unavailable"),
            405: ("METHOD_NOT_ALLOWED", "Method is not allowed for this route"),
        }.get(exc.status_code, ("HTTP_ERROR", "Request could not be served"))
        response = make_error_response(
            status_code=exc.status_code,
            code=code,
            message=message,
            request_id=getattr(request.state, "request_id", str(uuid4())),
        )
        if exc.headers:
            response.headers.update(exc.headers)
        return response

    @api.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request,
        exc: RequestValidationError,
    ) -> Response:
        req_id = getattr(request.state, "request_id", str(uuid4()))
        clean_details: list[dict[str, Any]] = [
            {"loc": err.get("loc"), "msg": err.get("msg"), "type": err.get("type")}
            for err in exc.errors()
        ]
        return make_error_response(
            status_code=422,
            code="VALIDATION_ERROR",
            message="Request payload failed validation",
            details=clean_details,
            request_id=req_id,
        )

    for exc_type, status_code, error_code in _EXCEPTION_MAP:

        def _make_handler(code: str, status: int) -> Any:
            async def _handler(request: Request, exc: Exception) -> Response:
                req_id = getattr(request.state, "request_id", str(uuid4()))
                if code == "UPSTREAM_LLM_UNAVAILABLE":
                    msg = "Model provider unavailable."
                else:
                    msg = str(exc.args[0]) if isinstance(exc, KeyError) and exc.args else str(exc)
                retry_after = (
                    exc.retry_after_seconds if isinstance(exc, RateLimitExceededError) else None
                )
                details = {"retryAfterSeconds": retry_after} if retry_after is not None else None
                response = make_error_response(
                    status_code=status,
                    code=code,
                    message=msg,
                    details=details,
                    request_id=req_id,
                )
                if retry_after is not None:
                    response.headers["Retry-After"] = str(retry_after)
                return response

            return _handler

        api.add_exception_handler(exc_type, _make_handler(error_code, status_code))

    @api.exception_handler(SQLAlchemyError)
    async def db_error_handler(request: Request, exc: SQLAlchemyError) -> Response:
        req_id = getattr(request.state, "request_id", str(uuid4()))
        emit_json_log("db_error", request_id=req_id, error=type(exc).__name__)
        capture_exception_if_enabled(api.state.container.observability, exc, request_id=req_id)
        return make_error_response(
            status_code=503,
            code="DB_UNAVAILABLE",
            message="Database temporarily unavailable",
            request_id=req_id,
        )

    @api.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception) -> Response:
        req_id = getattr(request.state, "request_id", str(uuid4()))
        emit_json_log("unhandled_error", request_id=req_id, error=type(exc).__name__)
        capture_exception_if_enabled(api.state.container.observability, exc, request_id=req_id)
        return make_error_response(
            status_code=500,
            code="INTERNAL_ERROR",
            message="An unexpected internal error occurred",
            request_id=req_id,
        )


def create_app(
    *,
    settings: Settings | None = None,
    model_adapter: ModelAdapter | None = None,
    clock: Callable[[], datetime] | None = None,
) -> FastAPI:
    """Create and configure FastAPI app with lifespan AsyncPostgresSaver, headers, and routes."""
    cfg = settings if settings is not None else load_runtime_settings()
    observability = init_observability(cfg)
    engine = create_db_engine(cfg.database_url)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    adapter = _resolve_adapter(cfg, model_adapter)

    container = AppContainer(
        settings=cfg,
        engine=engine,
        session_factory=session_factory,
        repo=AuditRepository(session_factory),
        rate_limiter=RateLimiter(session_factory),
        model_adapter=adapter,
        checkpointer=InMemorySaver(),
        clock=clock if clock is not None else utc_now,
        observability=observability,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            async with open_async_checkpointer(cfg.database_url) as saver:
                container.checkpointer = saver
                yield
        finally:
            if isinstance(adapter, CerebrasAdapter):
                await adapter.aclose()
            shutdown_observability(observability)

    api = FastAPI(
        title="Aeris Procurement Negotiation API",
        version="0.1.0",
        lifespan=lifespan,
        responses={422: {"model": ErrorEnvelope}, 500: {"model": ErrorEnvelope}},
    )
    api.state.container = container
    api.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins(),
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=[
            "Content-Type",
            "Idempotency-Key",
            "Last-Event-ID",
            "X-Cron-Secret",
            "X-Vendor-Seat-Token",
            "Authorization",
        ],
    )
    _register_middlewares(api)
    _register_exception_handlers(api)
    api.include_router(rfqs_router, prefix="/api/v1")
    api.include_router(stream_router, prefix="/api/v1")
    api.include_router(vendor_router, prefix="/api/v1")
    return api
