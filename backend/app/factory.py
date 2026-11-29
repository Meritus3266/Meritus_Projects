from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import admin_users, analytics, assistant, audit, health, me, reports
from app.core.config import Settings, get_settings
from app.core.errors import register_error_handlers
from app.core.ratelimit import SlidingWindowLimiter
from app.core.supabase import SupabaseClient
from app.services.assistant import AssistantInterpreter
from app.services.gemini import GeminiClassifier


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with httpx.AsyncClient(timeout=settings.request_timeout_seconds) as http:
            app.state.sb = SupabaseClient(settings, http)
            # The assistant needs the Gemini key and model; without them the endpoint answers 503.
            app.state.assistant = (
                AssistantInterpreter(GeminiClassifier(settings, http), settings.assistant_model)
                if settings.gemini_api_key and settings.gemini_model
                else None
            )
            yield

    app = FastAPI(
        title="Contact Reporting API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None,
        openapi_url=None if settings.is_production else "/openapi.json",
    )
    app.state.settings = settings
    app.state.assistant_limiter = SlidingWindowLimiter(settings.assistant_requests_per_minute)
    app.state.reanalysis_limiter = SlidingWindowLimiter(settings.reanalysis_requests_per_minute)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.frontend_origin],
        allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
        allow_credentials=False,
    )

    app.include_router(health.router)
    app.include_router(me.router, prefix="/api/v1")
    app.include_router(reports.router, prefix="/api/v1")
    app.include_router(analytics.router, prefix="/api/v1")
    app.include_router(assistant.router, prefix="/api/v1")
    app.include_router(admin_users.router, prefix="/api/v1")
    app.include_router(audit.router, prefix="/api/v1")
    register_error_handlers(app)
    return app
