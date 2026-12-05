import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from erp.config import load_config
from erp.models.tanancy.setting import DEFAULT_SETTINGS


def create_app() -> FastAPI:
    load_config()
    from erp.routes.admin.routes import router as admin_router
    from erp.routes.auth.routes import router as auth_router

    application = FastAPI()
    origins = [
        origin.strip()
        for origin in os.environ.get(
            "CORS_ORIGINS", ",".join(DEFAULT_SETTINGS["api.cors_origins"])
        ).split(",")
        if origin.strip()
    ]
    application.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.include_router(auth_router)
    application.include_router(admin_router)

    @application.on_event("startup")
    def initialize_settings() -> None:
        from erp.db import get_session_factory
        from erp.models.tanancy.setting import ensure_default_settings

        with get_session_factory()() as session:
            ensure_default_settings(session)
            session.commit()

    @application.get("/health")
    def health():
        return {"ok": True}

    return application


app = create_app()
