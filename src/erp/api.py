import os
import re
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from erp.config import load_config

API_PREFIX = "/api/v1"
_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


def _cors_origins() -> list[str]:
    if "CORS_ORIGINS" not in os.environ:
        raise RuntimeError("Set CORS_ORIGINS in .env (use an empty value to disable browser access)")
    configured = os.environ["CORS_ORIGINS"]
    origins = (origin.strip().rstrip("/") for origin in configured.split(","))
    return list(dict.fromkeys(origin for origin in origins if origin))


def create_app() -> FastAPI:
    load_config()
    from erp.routes.admin.routes import router as admin_router
    from erp.routes.auth.routes import router as auth_router

    application = FastAPI(
        title="TrueQty ERP API",
        version="1.0.0",
        description="Versioned REST API for TrueQty ERP.",
        openapi_url=f"{API_PREFIX}/openapi.json",
        docs_url=f"{API_PREFIX}/docs",
        redoc_url=f"{API_PREFIX}/redoc",
    )
    origins = _cors_origins()
    application.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization", "Content-Type", "Idempotency-Key", "X-Request-ID"
        ],
        expose_headers=["X-Request-ID"],
        max_age=600,
    )
    application.include_router(auth_router)
    application.include_router(admin_router)
    application.include_router(auth_router, prefix=API_PREFIX)
    application.include_router(admin_router, prefix=API_PREFIX)

    @application.middleware("http")
    async def add_response_headers(request: Request, call_next):
        supplied_id = request.headers.get("x-request-id", "")
        request_id = supplied_id if _REQUEST_ID.fullmatch(supplied_id) else uuid4().hex
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
        return response

    @application.on_event("startup")
    def initialize_settings() -> None:
        from erp.db import get_session_factory
        from erp.models.tenancy.setting import ensure_default_settings

        with get_session_factory()() as session:
            ensure_default_settings(session)
            session.commit()

    @application.on_event("shutdown")
    def dispose_database_pools() -> None:
        from erp.db import dispose_global_engine
        from erp.tenant_db import dispose_tenant_engines

        dispose_tenant_engines()
        dispose_global_engine()

    @application.get("/health")
    @application.get(f"{API_PREFIX}/health")
    def health():
        return {"ok": True}

    return application


app = create_app()
