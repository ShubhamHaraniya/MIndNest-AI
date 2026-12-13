"""backend.core: merged from 17 files of the old `mindnest` package.

Sections below keep the original file names in their banners."""

import base64
import binascii
import hashlib
import hmac
import json
import secrets
import time
import httpx
import asyncio
import logging
import aiosmtplib
import io
import sys
import tarfile
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol, Annotated, BinaryIO
from urllib.parse import urlencode, quote
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import FastAPI, Request, APIRouter, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from pydantic import BaseModel, AfterValidator, EmailStr
from sqlalchemy import text
from uuid import UUID, uuid4
from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict
from email.message import EmailMessage
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.datastructures import MutableHeaders
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from redis.asyncio import Redis, from_url as redis_from_url
from cryptography.fernet import Fernet, InvalidToken
from collections.abc import AsyncIterator, Iterator, AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager, aclosing
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


# ==================================================================================================
# accounts/google_oauth.py
#
# Google OAuth 2.0 (authorization-code flow with PKCE), shared by sign-in and calendar sync.
#
# Nothing here touches the database. The API keeps the short-lived flow state in a signed cookie
# (`seal` / `unseal`), so no server-side state is needed between the redirect to Google and the
# callback.
# ==================================================================================================

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
ISSUERS = ("accounts.google.com", "https://accounts.google.com")
SIGN_IN_SCOPES = "openid email profile"


class GoogleError(Exception):
    """Something went wrong talking to Google, or Google's answer cannot be trusted.

    `permanent` is True when Google itself refused (for example the student removed MindNest in
    their Google account), so asking again cannot help; a network failure is not permanent."""

    def __init__(self, message: str = "", permanent: bool = False) -> None:
        super().__init__(message)
        self.permanent = permanent


# ------------------------------------------------------------------------------ signed state


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(secret: str, body: str) -> str:
    key = hashlib.sha256(("mindnest-oauth|" + secret).encode("utf-8")).digest()
    return _b64(hmac.new(key, body.encode("ascii"), hashlib.sha256).digest())


def seal(secret: str, data: dict[str, Any], ttl_seconds: int = 600, now: float | None = None) -> str:
    """Pack `data` into a tamper-proof string that stops working after `ttl_seconds`."""
    payload = dict(data, exp=int((now if now is not None else time.time()) + ttl_seconds))
    body = _b64(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    return f"{body}.{_sign(secret, body)}"


def unseal(secret: str, blob: str | None, now: float | None = None) -> dict[str, Any] | None:
    """The data from `seal`, or None if it was altered, malformed or has expired."""
    if not blob or blob.count(".") != 1:
        return None
    body, signature = blob.split(".")
    if not hmac.compare_digest(signature, _sign(secret, body)):
        return None
    try:
        payload = json.loads(_unb64(body))
    except (ValueError, binascii.Error):
        return None
    if not isinstance(payload, dict):
        return None
    exp = payload.get("exp")
    if not isinstance(exp, int | float) or exp < (now if now is not None else time.time()):
        return None
    return payload


# ------------------------------------------------------------------------------ the flow


def pkce_pair() -> tuple[str, str]:
    """A random code verifier and its S256 challenge."""
    verifier = secrets.token_urlsafe(64)
    challenge = _b64(hashlib.sha256(verifier.encode("ascii")).digest())
    return verifier, challenge


def authorize_url(
    *,
    client_id: str,
    redirect_uri: str,
    state: str,
    challenge: str,
    nonce: str,
    scope: str = SIGN_IN_SCOPES,
    extra: dict[str, str] | None = None,
) -> str:
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": scope,
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "prompt": "select_account",
        **(extra or {}),
    }
    return f"{AUTH_URL}?{urlencode(params)}"


@dataclass(frozen=True)
class GoogleProfile:
    subject: str
    email: str
    email_verified: bool
    name: str


def profile_from_id_token(
    id_token: str, *, client_id: str, nonce: str, now: float | None = None
) -> GoogleProfile:
    """Read and check the identity token Google returned.

    The token arrives straight from Google's token endpoint over HTTPS, so its signature does not
    need checking again (Google's documented guidance); what must be checked is that it was issued
    by Google, for this app, for this sign-in attempt, and has not expired.
    """
    parts = id_token.split(".")
    if len(parts) != 3:
        raise GoogleError("malformed identity token")
    try:
        claims = json.loads(_unb64(parts[1]))
    except (ValueError, binascii.Error) as exc:
        raise GoogleError("malformed identity token") from exc
    if not isinstance(claims, dict):
        raise GoogleError("malformed identity token")
    if claims.get("iss") not in ISSUERS:
        raise GoogleError("wrong issuer")
    audience = claims.get("aud")
    audiences = audience if isinstance(audience, list) else [audience]
    if client_id not in audiences:
        raise GoogleError("wrong audience")
    exp = claims.get("exp")
    if not isinstance(exp, int | float) or exp < (now if now is not None else time.time()):
        raise GoogleError("identity token expired")
    if not isinstance(claims.get("nonce"), str) or not hmac.compare_digest(
        claims["nonce"], nonce
    ):
        raise GoogleError("wrong nonce")
    subject, email = claims.get("sub"), claims.get("email")
    if not isinstance(subject, str) or not subject or not isinstance(email, str) or "@" not in email:
        raise GoogleError("identity token has no account")
    verified = claims.get("email_verified")
    return GoogleProfile(
        subject=subject,
        email=email.strip().lower(),
        email_verified=verified is True or verified == "true",
        name=str(claims.get("name") or "").strip(),
    )


class GoogleClient:
    """Talks to Google's token endpoint. Tests replace this class with a fake."""

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 15.0,
    ) -> None:
        self.client_id = client_id
        self._secret = client_secret
        self._http = httpx.AsyncClient(timeout=timeout, transport=transport)

    @property
    def enabled(self) -> bool:
        return bool(self.client_id and self._secret)

    async def exchange_code(self, code: str, verifier: str, redirect_uri: str) -> dict[str, Any]:
        """Trade the one-time code for tokens. Raises GoogleError on any failure."""
        return await self._post(
            TOKEN_URL,
            {
                "code": code,
                "client_id": self.client_id,
                "client_secret": self._secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": verifier,
            },
        )

    async def refresh(self, refresh_token: str) -> dict[str, Any]:
        return await self._post(
            TOKEN_URL,
            {
                "refresh_token": refresh_token,
                "client_id": self.client_id,
                "client_secret": self._secret,
                "grant_type": "refresh_token",
            },
        )

    async def revoke(self, token: str) -> None:
        try:
            await self._http.post(REVOKE_URL, data={"token": token})
        except httpx.HTTPError:
            pass  # best effort: the student disconnected either way

    async def _post(self, url: str, data: dict[str, str]) -> dict[str, Any]:
        try:
            response = await self._http.post(url, data=data)
        except httpx.HTTPError as exc:
            raise GoogleError("could not reach Google") from exc
        if response.status_code != 200:
            raise GoogleError(
                f"Google refused the request ({response.status_code})",
                permanent=response.status_code in (400, 401),
            )
        try:
            body = response.json()
        except ValueError as exc:
            raise GoogleError("Google sent an unreadable answer") from exc
        if not isinstance(body, dict):
            raise GoogleError("Google sent an unreadable answer")
        return body

    async def aclose(self) -> None:
        await self._http.aclose()


# ==================================================================================================
# accounts/security.py
#
# Password hashing and opaque tokens.
#
# Passwords use argon2id. Hashing is deliberately slow (tens of milliseconds), so it runs in a
# worker thread to keep the event loop free. Session and email tokens are random strings; only
# their SHA-256 hash is stored, so a database leak does not reveal a usable token.
# ==================================================================================================

_hasher = PasswordHasher()
# Verified when the email is unknown, so "no such user" and "wrong password" take the same time.
_DUMMY_HASH = _hasher.hash("mindnest-timing-equalizer")


async def hash_password(password: str) -> str:
    return await asyncio.to_thread(_hasher.hash, password)


def _verify(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


async def verify_password(password_hash: str | None, password: str) -> bool:
    """False for a wrong password and for an account that has none (it signs in with Google);
    both take the same time, so the answer does not reveal which kind of account this is."""
    return await asyncio.to_thread(_verify, password_hash or _DUMMY_HASH, password) and bool(password_hash)


async def burn_password_check(password: str) -> None:
    """Spend the time of a real verification without any user behind it."""
    await asyncio.to_thread(_verify, _DUMMY_HASH, password)


def new_token() -> str:
    """256 bits of randomness, safe for cookies and URLs."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# ==================================================================================================
# api/errors.py
#
# One error envelope for every failure: code, message, details, request_id.
# ==================================================================================================

class AppError(Exception):
    """A failure with a stable, machine-readable code the web app can switch on."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: Any = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details
        self.headers = headers


def error_response(
    request: Request,
    status_code: int,
    code: str,
    message: str,
    details: Any = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "code": code,
            "message": message,
            "details": details,
            "request_id": getattr(request.state, "request_id", None),
        },
        headers=headers,
    )


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def app_error(request: Request, exc: AppError) -> JSONResponse:
        return error_response(
            request, exc.status_code, exc.code, exc.message, exc.details, exc.headers
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return error_response(request, exc.status_code, f"http_{exc.status_code}", str(exc.detail))

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        return error_response(
            request,
            422,
            "validation_error",
            "The request did not match the expected shape.",
            jsonable_encoder(exc.errors()),
        )

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        return error_response(request, 500, "internal_error", "Something went wrong on our side.")


# ==================================================================================================
# api/health.py
#
# Liveness and readiness probes.
# ==================================================================================================

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"]
    service: str
    version: str


class ReadyResponse(BaseModel):
    status: Literal["ok"]
    database: Literal["ok"]


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    """Liveness: the process is up. Does not touch any dependency."""
    return HealthResponse(status="ok", service="mindnest-api", version="0.1.0")


@router.get("/ready", response_model=ReadyResponse)
async def ready(request: Request) -> ReadyResponse:
    """Readiness: the database accepts connections."""
    try:
        async with request.app.state.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Database is not reachable.") from exc
    return ReadyResponse(status="ok", database="ok")


# ==================================================================================================
# api/jobs.py
#
# Handing work to the Celery worker.
# ==================================================================================================

class IngestQueue(Protocol):
    async def enqueue_ingestion(self, material_id: UUID, owner_id: UUID) -> None: ...

    async def enqueue_quiz_generation(self, quiz_id: UUID, owner_id: UUID) -> None: ...

    async def enqueue_attempt_grading(self, attempt_id: UUID, owner_id: UUID) -> None: ...

    async def enqueue_assignment_run(self, run_id: UUID, owner_id: UUID) -> None: ...

    async def enqueue_chat_attachment(self, attachment_id: UUID, owner_id: UUID) -> None: ...


class CeleryQueue:
    async def enqueue_ingestion(self, material_id: UUID, owner_id: UUID) -> None:
        from backend.worker import celery_app

        # send_task blocks on Redis, so keep it off the event loop.
        await asyncio.to_thread(
            celery_app.send_task,
            "mindnest.ingest_material",
            args=[str(material_id), str(owner_id)],
        )

    async def enqueue_quiz_generation(self, quiz_id: UUID, owner_id: UUID) -> None:
        from backend.worker import celery_app

        await asyncio.to_thread(
            celery_app.send_task,
            "mindnest.generate_quiz",
            args=[str(quiz_id), str(owner_id)],
        )

    async def enqueue_attempt_grading(self, attempt_id: UUID, owner_id: UUID) -> None:
        from backend.worker import celery_app

        await asyncio.to_thread(
            celery_app.send_task,
            "mindnest.grade_attempt",
            args=[str(attempt_id), str(owner_id)],
        )

    async def enqueue_assignment_run(self, run_id: UUID, owner_id: UUID) -> None:
        from backend.worker import celery_app

        await asyncio.to_thread(
            celery_app.send_task,
            "mindnest.assignment_help",
            args=[str(run_id), str(owner_id)],
        )

    async def enqueue_chat_attachment(self, attachment_id: UUID, owner_id: UUID) -> None:
        from backend.worker import celery_app

        await asyncio.to_thread(
            celery_app.send_task,
            "mindnest.read_chat_attachment",
            args=[str(attachment_id), str(owner_id)],
        )


# ==================================================================================================
# core/settings.py
#
# Application settings, read from environment variables and an optional config/.env file.
# ==================================================================================================

# Local settings live in config/.env (copy config/.env.example). The path does not depend on the folder
# a command is started from; in the Docker images the file is absent and Compose supplies the values.
ENV_FILE = Path(__file__).resolve().parent.parent / "config" / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    app_name: str = "MindNest AI"
    environment: str = "development"

    # Runtime connection: the app role, which is subject to row-level security.
    database_url: str = "postgresql+asyncpg://mindnest_app:mindnest_app@localhost:5432/mindnest"
    # Owner connection: used only by migrations and test fixtures.
    migration_database_url: str = "postgresql+asyncpg://mindnest:mindnest@localhost:5432/mindnest"

    redis_url: str = "redis://localhost:6379/0"

    s3_endpoint_url: str = "http://localhost:9000"
    s3_access_key: str = "mindnest"
    s3_secret_key: str = "mindnest-secret"
    s3_bucket: str = "mindnest-materials"

    model_service_url: str = "http://localhost:8100"
    # Must match the vector(1024) column in migration 0001 (BGE-M3 dense vectors).
    embedding_dim: int = 1024

    cors_origins: list[str] = ["http://localhost:3000"]

    # Where links in emails point. The web app proxies /api to the API, so one origin serves both.
    web_base_url: str = "http://localhost:3000"

    # Outgoing mail. Development uses Mailpit (web UI at http://localhost:8025), which accepts
    # any mail over plain SMTP and never delivers it.
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    mail_from: str = "MindNest AI <no-reply@mindnest.local>"
    # A real mail provider needs a login and an encrypted connection. "starttls" suits port 587,
    # "tls" suits port 465, "none" is for Mailpit in development.
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_security: str = "none"

    # Uploads and ingestion (M2).
    max_upload_mb: int = 50
    max_ocr_pages: int = 100
    ocr_languages: str = "eng+hin+guj"
    # BGE-M3 reads at most 512 tokens; Hindi and Gujarati use more tokens per character than
    # English, so chunks stay well under that limit in characters.
    chunk_max_chars: int = 800
    chunk_overlap_chars: int = 120
    embed_batch_size: int = 16

    # Chat (M3).
    retrieval_candidates: int = 30
    retrieval_top_k: int = 6
    # How the word-search side of retrieval orders its matches: "bm25" (see rag/retrieve.py;
    # measured better in the Lab) or "ts_rank_cd" (Postgres's own cover-density rank).
    retrieval_keyword_ranker: str = "bm25"
    # Conversation memory: the last K turns (one turn = a question and its answer) are sent word for
    # word; everything older is folded into a rolling summary that is rewritten once at least
    # memory_summary_trigger older messages have not been summarised yet.
    memory_recent_turns: int = 6
    memory_summary: bool = True
    memory_summary_trigger: int = 4
    memory_summary_max_chars: int = 1500

    # How the chat answers from the student's notes: "dense" (meaning search), "hybrid" (meaning +
    # word search), "hybrid_rerank" (hybrid, then a reranker) or "self_rag" (hybrid + reranker, retried
    # with a rewritten question, then a hypothetical answer (HyDE), and finally answered from general
    # knowledge with a notice). Each student can choose another default in Settings, and each message
    # can override it. Self RAG tries again while the best passage's reranker score (0..1) is below
    # rag_self_threshold.
    rag_mode: str = "self_rag"
    rag_self_threshold: float = 0.5
    # When two files are versions of one document (same name apart from a version or year), only the
    # newest, by the files' own metadata, is used.
    rag_version_handler: bool = True
    # One helper model call (rewrite, paraphrase, judge, summary) may take this long.
    rag_helper_timeout_seconds: float = 20.0

    # Execution traces (only stored when the student switches "detailed traces" on).
    trace_max_spans: int = 400
    trace_text_chars: int = 400
    trace_retention_days: int = 30
    chat_rate_per_minute: int = 20
    llm_timeout_seconds: float = 120.0
    # Encrypts the API keys users paste into Settings (Fernet, key derived from this value).
    # The default is for local development only; the API refuses to start outside development
    # until it is changed. Changing it later makes every stored key unreadable.
    secret_key: str = "dev-only-secret-change-me"

    # Agents (LangGraph). One run is one student message; these keep a run from looping or hanging.
    agent_max_steps: int = 60  # LangGraph recursion limit: graph steps in one run
    agent_max_output_tokens: int = 4096
    agent_run_timeout_seconds: float = 180.0
    agent_max_tool_calls: int = 8
    # The critic reads each answer against its sources and fixes what they do not support.
    agent_critic: bool = True
    agent_critic_timeout_seconds: float = 45.0
    # LangSmith traces. Off unless agent_tracing is true AND a key is set. Traces hold MASKED text
    # only (personal data and key-shaped strings are removed before anything leaves the server).
    # Leave the standard LANGSMITH_TRACING variable unset: the app never relies on it.
    agent_tracing: bool = False
    langsmith_api_key: str = ""
    langsmith_endpoint: str = "https://api.smith.langchain.com"
    langsmith_project: str = "mindnest-ai"

    # NeMo Guardrails around every chat run: rules on the message, on each tool call and result,
    # and on the answer. The student's own model is asked only about messages the rules cannot
    # settle (a possible jailbreak, a possible self-harm message), with this timeout.
    guardrails_enabled: bool = True
    guardrails_judge: bool = True
    guardrails_judge_timeout_seconds: float = 8.0

    # Sign in with Google. Leave the client id empty to switch the button off. Create the OAuth
    # client in Google Cloud Console (see ops/docs/runbooks/google-oauth.md); its redirect URI must be
    # exactly google_redirect_uri.
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = ""  # empty = {web_base_url}/api/v1/auth/google/callback
    # Google Calendar sync uses the same OAuth client with a second redirect URI.
    google_calendar_redirect_uri: str = ""  # empty = {web_base_url}/api/v1/integrations/google-calendar/callback
    # The calendar MCP server: the only service that talks to Google Calendar. The API sends it
    # one short-lived token per call (see agentic.mcp).
    calendar_mcp_url: str = "http://calendar-mcp:8765/mcp"
    calendar_mcp_token_ttl_seconds: float = 60.0
    calendar_mcp_timeout_seconds: float = 45.0

    # The Evaluation Lab's Agent tab runs the scripted suite against this very API as the signed-in
    # student (over loopback, with their own session). The suite and its test documents are
    # copied into the image under agent_eval_dir.
    agent_eval_api_url: str = "http://127.0.0.1:8000/api/v1"
    agent_eval_dir: str = "agentic/evals"
    # The RAG ablation lab's own documents and questions (rag/evals), copied into the image under this folder.
    rag_eval_dir: str = "rag/evals"

    session_cookie_name: str = "mindnest_session"
    session_ttl_days: int = 14
    verify_token_ttl_hours: int = 48
    reset_token_ttl_minutes: int = 60


def tracing_enabled(settings: Settings) -> bool:
    return bool(settings.agent_tracing and settings.langsmith_api_key)


def google_enabled(settings: Settings) -> bool:
    return bool(settings.google_client_id and settings.google_client_secret)


def google_redirect(settings: Settings) -> str:
    return settings.google_redirect_uri or f"{settings.web_base_url.rstrip('/')}/api/v1/auth/google/callback"


def google_calendar_redirect(settings: Settings) -> str:
    return settings.google_calendar_redirect_uri or (
        f"{settings.web_base_url.rstrip('/')}/api/v1/integrations/google-calendar/callback"
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()


# ==================================================================================================
# api/mailer.py
#
# Outgoing email. Development sends to Mailpit; swap SmtpMailer for a provider later.
# ==================================================================================================

logger = logging.getLogger("mindnest.mail")


class Mailer(Protocol):
    async def send(self, to: str, subject: str, body: str) -> None: ...


class SmtpMailer:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def send(self, to: str, subject: str, body: str) -> None:
        """Send one message. A mail failure is logged, never raised: the account action that
        triggered it has already succeeded, and the user can ask for another email."""
        message = EmailMessage()
        message["From"] = self._settings.mail_from
        message["To"] = to
        message["Subject"] = subject
        message.set_content(body)
        try:
            await aiosmtplib.send(
                message,
                hostname=self._settings.smtp_host,
                port=self._settings.smtp_port,
                username=self._settings.smtp_user or None,
                password=self._settings.smtp_password or None,
                start_tls=self._settings.smtp_security == "starttls",
                use_tls=self._settings.smtp_security == "tls",
                timeout=10,
            )
        except Exception:
            logger.warning("Could not send email to %s", to, exc_info=True)


def verification_message(link: str) -> tuple[str, str]:
    return (
        "Verify your email for MindNest AI",
        "Welcome to MindNest AI.\n\n"
        f"Confirm your email address by opening this link:\n{link}\n\n"
        "The link works once and expires in 48 hours. "
        "If you did not create an account, you can ignore this message.\n",
    )


def reset_message(link: str) -> tuple[str, str]:
    return (
        "Reset your MindNest AI password",
        "Someone asked to reset the password for this MindNest AI account.\n\n"
        f"Choose a new password here:\n{link}\n\n"
        "The link works once and expires in 60 minutes. "
        "If this was not you, ignore this message; your password has not changed.\n",
    )


# ==================================================================================================
# api/middleware.py
#
# Request-scoped middleware.
# ==================================================================================================

class RequestIdMiddleware(BaseHTTPMiddleware):
    """Attach a request id to the request state and to the x-request-id response header."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        request_id = request.headers.get("x-request-id") or uuid4().hex
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["x-request-id"] = request_id
        return response


class SecurityHeadersMiddleware:
    """Safe defaults on every API response, including streamed ones.

    The web app sets its own stricter headers for pages; these cover the API when it is reached
    directly. Anything a route sets itself (for example a download's Content-Disposition) is kept.
    """

    def __init__(self, app: ASGIApp, *, hsts: bool) -> None:
        self.app = app
        self.hsts = hsts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        # Swagger UI (development only) loads scripts from a CDN, so it gets no CSP.
        is_docs = scope.get("path", "").startswith("/api/docs")

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("X-Content-Type-Options", "nosniff")
                headers.setdefault("X-Frame-Options", "DENY")
                headers.setdefault("Referrer-Policy", "no-referrer")
                headers.setdefault("Cache-Control", "no-store")
                headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
                if not is_docs:
                    headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
                if self.hsts:
                    headers.setdefault("Strict-Transport-Security", "max-age=31536000")
            await send(message)

        await self.app(scope, receive, send_with_headers)


# ==================================================================================================
# api/ratelimit.py
#
# Fixed-window rate limiting backed by Redis.
#
# The limiter fails open: if Redis is unreachable, requests go through and a warning is logged.
# Availability of sign-in matters more than throttling during a Redis outage.
# ==================================================================================================

logger_ratelimit = logging.getLogger("mindnest.ratelimit")


class Limiter(Protocol):
    async def check(self, key: str, limit: int, window_seconds: int) -> None:
        """Count one hit for key; raise AppError(429) when it is over the limit."""
        ...


class RedisLimiter:
    def __init__(self, url: str) -> None:
        self._client: Redis = redis_from_url(url, socket_connect_timeout=1, socket_timeout=1)

    async def check(self, key: str, limit: int, window_seconds: int) -> None:
        now = int(time.time())
        bucket = now // window_seconds
        redis_key = f"rl:{key}:{bucket}"
        try:
            count = await self._client.incr(redis_key)
            if count == 1:
                await self._client.expire(redis_key, window_seconds + 1)
        except Exception:
            logger_ratelimit.warning("Rate limiter unavailable; allowing request", exc_info=True)
            return
        if count > limit:
            retry_after = max(1, (bucket + 1) * window_seconds - now)
            raise AppError(
                429,
                "rate_limited",
                "Too many attempts. Please wait a little and try again.",
                headers={"Retry-After": str(retry_after)},
            )

    async def aclose(self) -> None:
        await self._client.aclose()


# ==================================================================================================
# api/schemas.py
#
# Request and response shapes shared by several routes.
# ==================================================================================================

Language = Literal["en", "hi", "gu"]
Email = Annotated[EmailStr, AfterValidator(lambda value: value.strip().lower())]


class UserOut(BaseModel):
    id: UUID
    email: str
    display_name: str
    email_verified: bool
    timezone: str
    ui_language: Language
    answer_language: Language | None
    onboarding_step: int
    onboarding_completed: bool
    mask_personal_data: bool
    # Keep the timed stages of every answer (retrieval, models, tools) so they can be inspected.
    detailed_traces: bool = False
    # The student's own default way of searching their notes (None = the server's default).
    rag_mode: str | None = None
    is_admin: bool = False
    # Self-declared; "My college" in the Materials Library is everyone who typed the same name.
    institution_name: str = ""


# Column list that maps one-to-one onto UserOut. The table must be aliased as "u".
USER_COLUMNS = """
  u.id, u.email, u.display_name, (u.email_verified_at IS NOT NULL) AS email_verified,
  u.timezone, u.ui_language, u.answer_language, u.onboarding_step,
  (u.onboarding_completed_at IS NOT NULL) AS onboarding_completed,
  u.mask_personal_data, u.detailed_traces, u.rag_mode, u.is_admin, u.institution_name
"""


# ==================================================================================================
# core/vault.py
#
# Encrypting secrets that must be read back later (AI provider keys, Google refresh tokens).
#
# Fernet (AES-128-CBC with an HMAC) from the `cryptography` package. The encryption key is
# derived from SECRET_KEY, so a database dump alone cannot be used to read anyone's secrets.
# Shared by the API and the calendar MCP server, which both hold SECRET_KEY.
# ==================================================================================================

DEV_SECRET = "dev-only-secret-change-me"


class VaultError(Exception):
    """The secret cannot be read, usually because SECRET_KEY changed after it was saved."""


@lru_cache
def _fernet(secret: str) -> Fernet:
    digest = hashlib.sha256(secret.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt(secret: str, plaintext: str) -> str:
    return _fernet(secret).encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt(secret: str, ciphertext: str) -> str:
    try:
        return _fernet(secret).decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise VaultError("the saved secret can no longer be read") from exc


# ==================================================================================================
# api/vault.py
#
# Encrypting the AI provider keys and Google tokens users save.
#
# The work is done in mindnest.core.vault (shared with the calendar MCP server); this module turns
# its error into the API's own error type.
# ==================================================================================================

def encrypt_vault(secret: str, plaintext: str) -> str:
    return encrypt(secret, plaintext)


def decrypt_vault(secret: str, ciphertext: str) -> str:
    try:
        return decrypt(secret, ciphertext)
    except VaultError as exc:
        # Happens when SECRET_KEY changed after the key was saved.
        raise AppError(
            409, "key_unreadable", "The saved key can no longer be read. Please save it again."
        ) from exc


def key_hint(api_key: str) -> str:
    return api_key[-4:]


# ==================================================================================================
# core/db.py
#
# Database helpers. Every user-facing query must run through user_session().
# ==================================================================================================

def make_engine(url: str) -> AsyncEngine:
    return create_async_engine(url, pool_pre_ping=True)


def make_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


@asynccontextmanager
async def user_session(
    factory: async_sessionmaker[AsyncSession], user_id: UUID
) -> AsyncIterator[AsyncSession]:
    """Open a transaction whose row-level security context is the given user.

    The setting is transaction-local (the third argument of set_config is true), so it
    cannot leak to the next request that reuses the pooled connection. The transaction
    commits when the block exits normally and rolls back on an exception.
    """
    async with factory() as session, session.begin():
        await session.execute(
            text("SELECT set_config('app.user_id', :uid, true)"), {"uid": str(user_id)}
        )
        yield session


def as_json(value: Any) -> Any:
    """jsonb read through a raw text() query arrives as a JSON string; decode it to Python."""
    return json.loads(value) if isinstance(value, str) else value


# ==================================================================================================
# core/storage.py
#
# Object storage for uploaded files (S3-compatible: RustFS locally, any S3 service later).
# ==================================================================================================

class ObjectStorage(Protocol):
    def put(self, key: str, data: BinaryIO, content_type: str | None = None) -> None: ...

    def get_bytes(self, key: str) -> bytes: ...

    def iter_bytes(self, key: str, chunk_size: int = 65536) -> Iterator[bytes]: ...

    def delete(self, key: str) -> None: ...


class S3Storage:
    """Thin wrapper over boto3. The client is created on first use so importing this module,
    and starting the app, never needs the storage service to be up."""

    def __init__(self, endpoint_url: str, access_key: str, secret_key: str, bucket: str) -> None:
        self._endpoint_url = endpoint_url
        self._access_key = access_key
        self._secret_key = secret_key
        self._bucket = bucket
        self._client: Any = None
        self._bucket_ready = False

    def _s3(self) -> Any:
        if self._client is None:
            import boto3
            from botocore.config import Config

            self._client = boto3.client(
                "s3",
                endpoint_url=self._endpoint_url,
                aws_access_key_id=self._access_key,
                aws_secret_access_key=self._secret_key,
                region_name="us-east-1",
                # Path-style addressing: self-hosted S3 servers have no wildcard DNS.
                config=Config(
                    s3={"addressing_style": "path"},
                    retries={"max_attempts": 3},
                    # Newer boto3 adds checksum trailers that many S3-compatible servers
                    # reject; only send them when the server requires them.
                    request_checksum_calculation="when_required",
                    response_checksum_validation="when_required",
                ),
            )
        return self._client

    def _ensure_bucket(self) -> None:
        if self._bucket_ready:
            return
        from botocore.exceptions import ClientError

        client = self._s3()
        try:
            client.head_bucket(Bucket=self._bucket)
        except ClientError:
            client.create_bucket(Bucket=self._bucket)
        self._bucket_ready = True

    def put(self, key: str, data: BinaryIO, content_type: str | None = None) -> None:
        self._ensure_bucket()
        extra = {"ContentType": content_type} if content_type else {}
        self._s3().upload_fileobj(data, self._bucket, key, ExtraArgs=extra)

    def get_bytes(self, key: str) -> bytes:
        body = self._s3().get_object(Bucket=self._bucket, Key=key)["Body"]
        data: bytes = body.read()
        return data

    def iter_bytes(self, key: str, chunk_size: int = 65536) -> Iterator[bytes]:
        body = self._s3().get_object(Bucket=self._bucket, Key=key)["Body"]
        yield from body.iter_chunks(chunk_size)

    def delete(self, key: str) -> None:
        self._s3().delete_object(Bucket=self._bucket, Key=key)


class MemoryStorage:
    """In-memory stand-in for tests."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put(self, key: str, data: BinaryIO, content_type: str | None = None) -> None:
        self.objects[key] = data.read()

    def get_bytes(self, key: str) -> bytes:
        return self.objects[key]

    def iter_bytes(self, key: str, chunk_size: int = 65536) -> Iterator[bytes]:
        stream = io.BytesIO(self.objects[key])
        while chunk := stream.read(chunk_size):
            yield chunk

    def delete(self, key: str) -> None:
        self.objects.pop(key, None)


# ==================================================================================================
# core/storagesync.py
#
# Copy every stored file to or from one tar stream, for backups.
#
#     python -m backend.main storage export  > files.tar     (all objects -> tar on stdout)
#     python -m backend.main storage import  < files.tar     (tar on stdin -> bucket)
#
# Works with any S3-compatible storage the app is configured for, so one backup script serves both
# the bundled storage and a hosted bucket. Nothing is written to disk: object names are only ever
# used as storage keys, never as file paths.
# ==================================================================================================

def safe_key(name: str) -> bool:
    """Object keys are plain relative names. Refuse anything that looks like a path trick."""
    if not name or name.startswith("/") or "\\" in name or "\x00" in name:
        return False
    return all(part not in ("", ".", "..") for part in name.split("/"))


def export_objects(client: Any, bucket: str, out: BinaryIO) -> int:
    """Stream every object in the bucket into a tar written to `out`. Returns the object count."""
    count = 0
    with tarfile.open(fileobj=out, mode="w|") as tar:
        paginator = client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=bucket):
            for item in page.get("Contents", []):
                key = item["Key"]
                response = client.get_object(Bucket=bucket, Key=key)
                info = tarfile.TarInfo(name=key)
                info.size = int(response["ContentLength"])
                info.mtime = int(item["LastModified"].timestamp()) if "LastModified" in item else 0
                info.mode = 0o600
                tar.addfile(info, fileobj=response["Body"])
                count += 1
    return count


def import_objects(client: Any, bucket: str, source: BinaryIO) -> int:
    """Upload every file in the tar stream `source` to the bucket. Returns the object count."""
    count = 0
    with tarfile.open(fileobj=source, mode="r|") as tar:
        for member in tar:
            if not member.isfile():
                continue
            if not safe_key(member.name):
                raise ValueError(f"refusing unsafe object name in backup: {member.name!r}")
            handle = tar.extractfile(member)
            if handle is None:  # pragma: no cover - isfile() already checked
                continue
            client.upload_fileobj(handle, bucket, member.name)
            count += 1
    return count


def storagesync_main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[1] not in {"export", "import"}:
        print("usage: python -m backend.main storage export|import", file=sys.stderr)
        return 2
    settings = get_settings()
    storage = S3Storage(
        settings.s3_endpoint_url, settings.s3_access_key, settings.s3_secret_key, settings.s3_bucket
    )
    storage._ensure_bucket()  # a fresh storage volume has no bucket yet
    client = storage._s3()
    if argv[1] == "export":
        count = export_objects(client, settings.s3_bucket, sys.stdout.buffer)
        sys.stdout.buffer.flush()
    else:
        count = import_objects(client, settings.s3_bucket, sys.stdin.buffer)
    print(f"{count} file(s) {'exported' if argv[1] == 'export' else 'imported'}", file=sys.stderr)
    return 0


# ==================================================================================================
# llm/providers.py
#
# Talking to the AI providers. Every provider is called over plain HTTPS with httpx and the
# reply is streamed back as text pieces, so no vendor SDK is needed.
#
# The user's own API key is passed in for each call and is never logged or stored here.
# ==================================================================================================

logger_llm = logging.getLogger("mindnest.llm")

ProviderId = Literal["anthropic", "gemini", "openai", "groq"]


@dataclass(frozen=True)
class ProviderInfo:
    id: ProviderId
    label: str
    # Suggestions only; any model name the provider accepts can be typed in Settings.
    # Checked against each provider's own model list on 2026-10-28; these change often.
    models: tuple[str, ...]
    default_model: str
    key_url: str


PROVIDERS: dict[str, ProviderInfo] = {
    "anthropic": ProviderInfo(
        "anthropic",
        "Anthropic Claude",
        ("claude-sonnet-5-5", "claude-haiku-5-5", "claude-opus-5-5"),
        "claude-sonnet-5-5",
        "https://console.anthropic.com/settings/keys",
    ),
    "gemini": ProviderInfo(
        "gemini",
        "Google Gemini",
        ("gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-3.1-pro-preview"),
        "gemini-3.8-flash",
        "https://aistudio.google.com/apikey",
    ),
    "openai": ProviderInfo(
        "openai",
        "OpenAI",
        ("gpt-6-luna", "gpt-6.1-terra", "gpt-5.4-mini"),
        "gpt-6-luna",
        "https://platform.openai.com/api-keys",
    ),
    "groq": ProviderInfo(
        "groq",
        "Groq",
        ("openai/gpt-oss-20b", "openai/gpt-oss-120b"),
        "openai/gpt-oss-20b",
        "https://console.groq.com/keys",
    ),
}

Role = Literal["user", "assistant"]


@dataclass(frozen=True)
class ChatMessage:
    role: Role
    content: str


class LLMError(Exception):
    """A provider call failed. `code` is stable and safe to show to the user."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class LLM(Protocol):
    async def list_models(self, provider: str, api_key: str) -> list[str]: ...

    def stream(
        self,
        provider: str,
        api_key: str,
        model: str,
        system: str,
        messages: list[ChatMessage],
    ) -> AsyncGenerator[str, None]: ...


_NOT_CHAT = ("embed", "whisper", "tts", "dall", "image", "moderation", "audio", "realtime",
             "transcribe", "orpheus", "guard", "rerank", "aqa", "imagen", "veo")
_OPENAI_CHAT = re.compile(r"^(gpt|o\d|chatgpt)")


def _chat_model_ids(provider: str, payload: Any) -> list[str]:
    """Pick the text-chat models out of a provider's model list."""
    ids: list[str] = []
    if provider == "gemini":
        for model in payload.get("models", []):
            name = str(model.get("name", "")).removeprefix("models/")
            if "generateContent" in model.get("supportedGenerationMethods", []):
                ids.append(name)
    else:
        for model in payload.get("data", []):
            ids.append(str(model.get("id", "")))
    keep = [i for i in ids if i and not any(word in i.lower() for word in _NOT_CHAT)]
    if provider == "openai":
        keep = [i for i in keep if _OPENAI_CHAT.match(i)]
    return sorted(set(keep))


def _status_to_code(status: int) -> str:
    if status in (401, 403):
        return "invalid_key"
    if status == 429:
        return "rate_limited"
    if status in (400, 404, 422):
        return "bad_request"
    if status >= 500:
        return "provider_unavailable"
    return "provider_error"


async def _sse_data(response: httpx.Response) -> AsyncIterator[str]:
    """The `data:` payloads of a server-sent-events response."""
    async for line in response.aiter_lines():
        if line.startswith("data:"):
            yield line[5:].strip()


def _anthropic_request(
    api_key: str, model: str, system: str, messages: list[ChatMessage]
) -> tuple[str, dict[str, str], dict[str, Any]]:
    return (
        "https://api.anthropic.com/v1/messages",
        {"x-api-key": api_key, "anthropic-version": "2023-06-01"},
        {
            "model": model,
            "max_tokens": 4096,
            "system": system,
            "stream": True,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
        },
    )


def _openai_style_request(
    base_url: str, api_key: str, model: str, system: str, messages: list[ChatMessage]
) -> tuple[str, dict[str, str], dict[str, Any]]:
    return (
        f"{base_url}/chat/completions",
        {"authorization": f"Bearer {api_key}"},
        {
            "model": model,
            "stream": True,
            "messages": [{"role": "system", "content": system}]
            + [{"role": m.role, "content": m.content} for m in messages],
        },
    )


def _gemini_request(
    api_key: str, model: str, system: str, messages: list[ChatMessage]
) -> tuple[str, dict[str, str], dict[str, Any]]:
    return (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{quote(model.removeprefix('models/'), safe='')}:streamGenerateContent?alt=sse",
        # The key goes in a header, not the URL, so it cannot end up in access logs.
        {"x-goog-api-key": api_key},
        {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [
                {"role": "user" if m.role == "user" else "model", "parts": [{"text": m.content}]}
                for m in messages
            ],
        },
    )


def _pieces(provider: str, payload: str) -> list[str]:
    """Text carried by one streamed JSON payload. Raises LLMError for error payloads."""
    if payload == "[DONE]" or not payload:
        return []
    try:
        data = json.loads(payload)
    except ValueError:
        return []
    if not isinstance(data, dict):
        return []

    if provider == "anthropic":
        kind = data.get("type")
        if kind == "error":
            error_type = (data.get("error") or {}).get("type", "")
            raise LLMError("rate_limited" if "rate_limit" in error_type else "provider_error")
        if kind == "content_block_delta":
            delta = data.get("delta") or {}
            if delta.get("type") == "text_delta":
                return [str(delta.get("text", ""))]
        return []

    if provider == "gemini":
        if (data.get("promptFeedback") or {}).get("blockReason"):
            raise LLMError("blocked")
        out: list[str] = []
        for candidate in data.get("candidates") or []:
            for part in (candidate.get("content") or {}).get("parts") or []:
                if isinstance(part.get("text"), str):
                    out.append(part["text"])
        return out

    # OpenAI and Groq share one format.
    if data.get("error"):
        raise LLMError("provider_error")
    out = []
    for choice in data.get("choices") or []:
        content = (choice.get("delta") or {}).get("content")
        if isinstance(content, str) and content:
            out.append(content)
    return out


class HttpLLM:
    def __init__(self, timeout: float = 120.0, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=10.0), transport=transport
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def list_models(self, provider: str, api_key: str) -> list[str]:
        """The chat models this particular key can use, straight from the provider, so the
        suggestions never go stale and never offer a model the account cannot access."""
        if provider == "anthropic":
            url = "https://api.anthropic.com/v1/models?limit=100"
            headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
        elif provider == "gemini":
            url = "https://generativelanguage.googleapis.com/v1beta/models?pageSize=200"
            headers = {"x-goog-api-key": api_key}
        elif provider == "openai":
            url = "https://api.openai.com/v1/models"
            headers = {"authorization": f"Bearer {api_key}"}
        elif provider == "groq":
            url = "https://api.groq.com/openai/v1/models"
            headers = {"authorization": f"Bearer {api_key}"}
        else:
            raise LLMError("unknown_provider")
        try:
            response = await self._client.get(url, headers=headers)
        except httpx.TimeoutException as exc:
            raise LLMError("timeout") from exc
        except httpx.HTTPError as exc:
            raise LLMError("provider_unavailable") from exc
        if response.status_code >= 400:
            logger_llm.warning("%s model list returned HTTP %s", provider, response.status_code)
            raise LLMError(_status_to_code(response.status_code))
        try:
            return _chat_model_ids(provider, response.json())
        except (ValueError, AttributeError, TypeError) as exc:
            raise LLMError("provider_error") from exc

    async def stream(
        self,
        provider: str,
        api_key: str,
        model: str,
        system: str,
        messages: list[ChatMessage],
    ) -> AsyncGenerator[str, None]:
        if provider == "anthropic":
            url, headers, body = _anthropic_request(api_key, model, system, messages)
        elif provider == "gemini":
            url, headers, body = _gemini_request(api_key, model, system, messages)
        elif provider == "openai":
            url, headers, body = _openai_style_request(
                "https://api.openai.com/v1", api_key, model, system, messages
            )
        elif provider == "groq":
            url, headers, body = _openai_style_request(
                "https://api.groq.com/openai/v1", api_key, model, system, messages
            )
        else:
            raise LLMError("unknown_provider")

        try:
            async with self._client.stream("POST", url, headers=headers, json=body) as response:
                if response.status_code >= 400:
                    detail = (await response.aread())[:300].decode("utf-8", "replace")
                    # The provider's message (never the key) helps debugging a wrong model name.
                    logger_llm.warning("%s returned HTTP %s: %s", provider, response.status_code, detail)
                    raise LLMError(_status_to_code(response.status_code))
                async for payload in _sse_data(response):
                    for piece in _pieces(provider, payload):
                        if piece:
                            yield piece
        except httpx.TimeoutException as exc:
            raise LLMError("timeout") from exc
        except httpx.HTTPError as exc:
            raise LLMError("provider_unavailable") from exc


# ==================================================================================================
# llm/calls.py
#
# Calls to the student's own AI provider that background jobs share (quizzes, assignments).
# ==================================================================================================

type Sleep = Callable[[float], Awaitable[None]]

RATE_LIMIT_BACKOFF = (10.0, 30.0, 60.0)

logger_jobs = logging.getLogger("mindnest.jobs")


class JobFailed(Exception):
    """A background job could not finish. `code` is short and safe to show in the student's language."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


async def collect(
    llm: LLM, provider: str, api_key: str, model: str, system: str, user: str,
    sleep: Sleep, backoff: tuple[float, ...],
) -> str:
    """One provider call, collected into text. A rate-limited call is retried after a pause."""
    attempt = 0
    while True:
        try:
            pieces: list[str] = []
            async with aclosing(
                llm.stream(provider, api_key, model, system, [ChatMessage("user", user)])
            ) as stream:
                async for piece in stream:
                    pieces.append(piece)
            reply = "".join(pieces)
            if not reply.strip():
                raise LLMError("empty_response")
            return reply
        except LLMError as exc:
            if exc.code == "rate_limited" and attempt < len(backoff):
                await sleep(backoff[attempt])
                attempt += 1
                continue
            raise


async def key_for(session: AsyncSession, settings: Settings, provider: str | None) -> tuple[str, str, str]:
    """(provider, model, decrypted key) of the student's saved key."""
    row = (
        (
            await session.execute(
                text(
                    "SELECT provider, model, ciphertext FROM provider_keys "
                    "WHERE (CAST(:p AS text) IS NULL OR provider = :p) "
                    "ORDER BY updated_at DESC LIMIT 1"
                ),
                {"p": provider},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise JobFailed("no_provider_key")
    name = str(row["provider"])
    if name not in PROVIDERS:
        raise JobFailed("unknown_provider")
    try:
        key = decrypt_vault(settings.secret_key, row["ciphertext"])
    except Exception as exc:
        raise JobFailed("key_unreadable") from exc
    return name, str(row["model"] or PROVIDERS[name].default_model), key


# --- moved here from planner.logic so that other features can share it

def local_zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


# --- moved here from planner.logic so that other features can share it

def local_today(timezone: str, now: datetime) -> date:
    """The calendar date it is for the student right now."""
    return now.astimezone(local_zone(timezone)).date()
