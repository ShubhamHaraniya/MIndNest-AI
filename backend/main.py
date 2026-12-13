"""backend.main: merged from 1 files of the old `mindnest` package.

Sections below keep the original file names in their banners."""

import asyncio
import logging
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from agentic.safety import get_guardrails, PiiRedactingFilter
from agentic.runtime import build_chat_model, flush_traces, lock_down_global_tracing
from backend.core import (
    make_engine,
    make_session_factory,
    GoogleClient,
    get_settings,
    S3Storage,
    register_error_handlers,
    RequestIdMiddleware,
    SecurityHeadersMiddleware,
    CeleryQueue,
    HttpLLM,
    SmtpMailer,
    RedisLimiter,
    DEV_SECRET,
    storagesync_main,
)
from agentic.mcp import CalendarGateway
from backend.accounts import adminctl_main
from rag.retrieve import HttpModelClient
from backend import (
    accounts,
    assignments,
    calendars,
    chat,
    core,
    dashboard,
    groups,
    library,
    llm,
    planner,
    quizzes,
    subjects,
)
from agentic import evaluation as agent_evaluation
from rag import evaluation as rag_evaluation, routes as rag_routes


# ==================================================================================================
# api/main.py
#
# FastAPI application factory.
# ==================================================================================================

def _configure_logging() -> None:
    """Show the app's own INFO lines (chat timings) next to uvicorn's, without turning on every
    library's logging."""
    own = logging.getLogger("mindnest")
    if not own.handlers:
        handler = logging.StreamHandler()
        handler.addFilter(PiiRedactingFilter())  # no API keys or personal data reach the logs
        handler.setFormatter(logging.Formatter("%(levelname)s:     %(name)s: %(message)s"))
        own.addHandler(handler)
        own.setLevel(logging.INFO)
        own.propagate = False


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Engines connect lazily, so the app starts even if the database is down;
    # /api/v1/ready reports the real state.
    _configure_logging()
    lock_down_global_tracing()  # only the masked per-run tracer may send traces
    settings = get_settings()
    if settings.environment != "development" and settings.secret_key == DEV_SECRET:
        raise RuntimeError("SECRET_KEY must be changed from its development default.")
    engine = make_engine(settings.database_url)
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)
    app.state.mailer = SmtpMailer(get_settings())
    limiter = RedisLimiter(get_settings().redis_url)
    app.state.limiter = limiter
    app.state.storage = S3Storage(
        settings.s3_endpoint_url, settings.s3_access_key, settings.s3_secret_key, settings.s3_bucket
    )
    app.state.queue = CeleryQueue()
    llm = HttpLLM(settings.llm_timeout_seconds)
    models = HttpModelClient(settings.model_service_url)
    app.state.llm = llm
    app.state.chat_models = build_chat_model
    google = GoogleClient(settings.google_client_id, settings.google_client_secret)
    app.state.google = google
    app.state.calendar_gateway = CalendarGateway(settings)
    if settings.guardrails_enabled:
        guard = get_guardrails(settings.guardrails_judge_timeout_seconds)
        guard.warm()  # build NeMo now so the first student's message does not wait for it
        app.state.guardrails = guard
    app.state.models = models
    try:
        yield
    finally:
        flush_traces()
        await llm.aclose()
        await models.aclose()
        await google.aclose()
        await limiter.aclose()
        await engine.dispose()


def create_app() -> FastAPI:
    settings = get_settings()
    development = settings.environment == "development"
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        lifespan=lifespan,
        # The interactive docs and the schema describe every endpoint: handy while developing,
        # but not something to hand to the internet.
        docs_url="/api/docs" if development else None,
        redoc_url=None,
        openapi_url="/api/v1/openapi.json" if development else None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(SecurityHeadersMiddleware, hsts=not development)
    register_error_handlers(app)
    app.include_router(core.router, prefix="/api/v1")
    app.include_router(accounts.router_auth, prefix="/api/v1")
    app.include_router(accounts.router_admin, prefix="/api/v1")
    app.include_router(calendars.router, prefix="/api/v1")
    app.include_router(groups.router, prefix="/api/v1")
    app.include_router(groups.router_collab, prefix="/api/v1")
    app.include_router(library.router, prefix="/api/v1")
    app.include_router(accounts.router_google, prefix="/api/v1")
    app.include_router(accounts.me_router, prefix="/api/v1")
    app.include_router(accounts.router, prefix="/api/v1")
    app.include_router(subjects.router, prefix="/api/v1")
    app.include_router(rag_routes.router, prefix="/api/v1")
    app.include_router(dashboard.stats_router, prefix="/api/v1")
    app.include_router(dashboard.router, prefix="/api/v1")
    app.include_router(subjects.router_courses, prefix="/api/v1")
    app.include_router(subjects.router_course_tabs, prefix="/api/v1")
    app.include_router(dashboard.notifications_router, prefix="/api/v1")
    app.include_router(rag_routes.search_router, prefix="/api/v1")
    app.include_router(llm.router, prefix="/api/v1")
    app.include_router(rag_routes.router_models, prefix="/api/v1")
    app.include_router(chat.router, prefix="/api/v1")
    app.include_router(chat.router_extras, prefix="/api/v1")
    app.include_router(agent_evaluation.router, prefix="/api/v1")
    app.include_router(rag_evaluation.router, prefix="/api/v1")
    app.include_router(assignments.router, prefix="/api/v1")
    app.include_router(assignments.router_workspace, prefix="/api/v1")
    app.include_router(planner.router, prefix="/api/v1")
    app.include_router(calendars.router_events, prefix="/api/v1")
    app.include_router(calendars.google_router, prefix="/api/v1")
    app.include_router(quizzes.router, prefix="/api/v1")
    app.include_router(quizzes.router_exam, prefix="/api/v1")
    return app


app = create_app()


if __name__ == "__main__":
    # Command line for the people who run the app (the web server itself starts with uvicorn):
    #   python -m backend.main storage export|import    copy every stored file to or from a tar stream
    #   python -m backend.main admin grant|revoke|list  make someone an admin (see ADMINCTL_USAGE)
    command, *rest = sys.argv[1:] or [""]
    if command == "storage":
        sys.exit(storagesync_main(["storagesync", *rest]))
    if command == "admin":
        sys.exit(asyncio.run(adminctl_main(rest)))
    print("usage: python -m backend.main storage export|import | admin grant|revoke|list", file=sys.stderr)
    sys.exit(2)
