"""The FastAPI application.

`create_app` builds the app; `app` is the instance uvicorn serves. Tests call
`create_app` with fake health checks so no real services are needed.
"""

import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from legal_document_intelligence_platform.api.health import (
    Check,
    HealthReport,
    default_checks,
    run_checks,
)
from legal_document_intelligence_platform.core.config import Settings
from legal_document_intelligence_platform.core.logging import (
    bind_context,
    clear_context,
    configure_logging,
    get_logger,
)
from legal_document_intelligence_platform.storage.s3 import S3ObjectStore

REQUEST_ID_HEADER = "X-Request-ID"
# The Vite dev server. Production serves the SPA from the same origin, so needs no CORS.
DEV_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]


def create_app(settings: Settings | None = None, checks: dict[str, Check] | None = None) -> FastAPI:
    from fastapi.middleware.cors import CORSMiddleware

    settings = settings or Settings()
    configure_logging(settings.log_level)
    health_checks = checks if checks is not None else default_checks(settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        # Real services only (tests pass fake checks): make sure the bucket exists.
        # A failure is logged, not fatal: /health will report it.
        if checks is None:
            try:
                S3ObjectStore.from_settings(settings).ensure_bucket()
            except Exception as error:
                get_logger().warning("bucket_setup_failed", error_type=type(error).__name__)
        yield

    app = FastAPI(title="Legal document intelligence platform", version="0.1.0", lifespan=lifespan)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=DEV_ORIGINS,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", REQUEST_ID_HEADER],
        expose_headers=[REQUEST_ID_HEADER],
    )

    @app.middleware("http")
    async def request_id(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # Accept a caller's id only if it looks like one; never echo arbitrary text.
        incoming = request.headers.get(REQUEST_ID_HEADER, "")
        rid = (
            incoming
            if 8 <= len(incoming) <= 64
            and incoming.isascii()
            and incoming.replace("-", "").isalnum()
            else uuid.uuid4().hex
        )
        request.state.request_id = rid
        clear_context()
        bind_context(request_id=rid)
        response = await call_next(request)
        response.headers[REQUEST_ID_HEADER] = rid
        return response

    @app.exception_handler(Exception)
    async def unhandled(request: Request, error: Exception) -> JSONResponse:
        # Log the detail; tell the caller only the id, so they can quote it in a report.
        rid = getattr(request.state, "request_id", "unknown")
        get_logger().error("unhandled_error", error_type=type(error).__name__, exc_info=error)
        return JSONResponse(
            {"error": "internal_error", "request_id": rid},
            status_code=500,
            headers={REQUEST_ID_HEADER: rid},
        )

    @app.get("/health", response_model=HealthReport)
    def health(response: Response) -> HealthReport:
        report = run_checks(health_checks)
        if report.status != "ok":
            response.status_code = 503
        return report

    return app


app = create_app()
