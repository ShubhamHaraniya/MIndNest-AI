"""backend.accounts: merged from 5 files of the old `mindnest` package.

Sections below keep the original file names in their banners."""

import asyncio
import json
import logging
import secrets
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from collections.abc import Mapping
from datetime import UTC, datetime, date
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from fastapi import APIRouter, Request, Response, Depends, Query, BackgroundTasks
from pydantic import BaseModel, Field, StringConstraints
from uuid import UUID
from sqlalchemy.exc import DBAPIError, IntegrityError
from urllib.parse import quote
from fastapi.responses import RedirectResponse

from backend.core import (
    make_engine,
    get_settings,
    hash_password,
    verify_password,
    AppError,
    USER_COLUMNS,
    Language,
    UserOut,
    reset_message,
    verification_message,
    Email,
    burn_password_check,
    hash_token,
    new_token,
    GoogleError,
    GoogleProfile,
    authorize_url,
    pkce_pair,
    profile_from_id_token,
    seal,
    unseal,
    google_enabled,
    google_redirect,
)
from backend.deps import (
    AuthUser,
    LimiterDep,
    UserDbDep,
    CurrentUser,
    StorageDep,
    MailerDep,
    clear_session_cookie,
    client_ip,
    set_session_cookie,
    GoogleDep,
)


# ==================================================================================================
# accounts/adminctl.py
#
# Make someone an admin (or stop them being one) from the command line.
#
# Admin rights are never granted through the website. Run this as the database owner:
#
#     docker compose -f config/compose.yaml run --rm migrate python -m backend.main admin grant you@example.com
#     docker compose -f config/compose.yaml run --rm migrate python -m backend.main admin revoke you@example.com
#     docker compose -f config/compose.yaml run --rm migrate python -m backend.main admin list
#
# The person must already have an account with a confirmed e-mail address.
# ==================================================================================================

async def set_admin(engine: AsyncEngine, email: str, value: bool) -> str:
    """Returns a short code: 'ok', 'not_found', 'unverified' or 'inactive'."""
    async with engine.begin() as conn:
        row = (
            (
                await conn.execute(
                    text("SELECT id, status, email_verified_at IS NOT NULL AS verified FROM users WHERE lower(email) = :e"),
                    {"e": email.strip().lower()},
                )
            )
            .mappings()
            .first()
        )
        if row is None:
            return "not_found"
        if value and row["status"] != "active":
            return "inactive"
        if value and not row["verified"]:
            return "unverified"
        await conn.execute(text("UPDATE users SET is_admin = :v WHERE id = :id"), {"v": value, "id": row["id"]})
        await conn.execute(
            text("INSERT INTO admin_audit_log (admin_id, action, target_user, detail) VALUES (NULL, :a, :u, '{}'::jsonb)"),
            {"a": "grant_admin" if value else "revoke_admin", "u": row["id"]},
        )
    return "ok"


async def list_admins(engine: AsyncEngine) -> list[str]:
    async with engine.connect() as conn:
        rows = await conn.execute(text("SELECT email FROM users WHERE is_admin ORDER BY email"))
        return [r[0] for r in rows]


MESSAGES = {
    "not_found": "No account has that e-mail address. They need to sign up first.",
    "unverified": "That account has not confirmed its e-mail address yet.",
    "inactive": "That account is not active.",
}


ADMINCTL_USAGE = """Make someone an admin (or stop them being one) from the command line.

Admin rights are never granted through the website. Run this as the database owner:

    docker compose -f config/compose.yaml run --rm migrate python -m backend.main admin grant you@example.com
    docker compose -f config/compose.yaml run --rm migrate python -m backend.main admin revoke you@example.com
    docker compose -f config/compose.yaml run --rm migrate python -m backend.main admin list

The person must already have an account with a confirmed e-mail address.
"""


async def adminctl_main(argv: list[str]) -> int:
    if not argv or argv[0] not in {"grant", "revoke", "list"} or (argv[0] != "list" and len(argv) != 2):
        print(ADMINCTL_USAGE)
        return 2
    engine = make_engine(get_settings().migration_database_url)
    try:
        if argv[0] == "list":
            for email in await list_admins(engine):
                print(email)
            return 0
        result = await set_admin(engine, argv[1], argv[0] == "grant")
        if result != "ok":
            print(MESSAGES[result])
            return 1
        print(f"Done: {argv[1]} is {'now' if argv[0] == 'grant' else 'no longer'} an admin.")
        return 0
    finally:
        await engine.dispose()


# ==================================================================================================
# accounts/routes_account.py
#
# Account security: change password, see and end other sign-ins, download your own data.
#
# Everything here acts on the signed-in user only. Passwords are checked and written through the
# same helpers the sign-in routes use; no secret (password hash, session token, provider key)
# ever leaves the server in a response.
# ==================================================================================================

router = APIRouter(prefix="/me", tags=["account"])


class PasswordChangeIn(BaseModel):
    current_password: Annotated[str, Field(min_length=1, max_length=128)]
    new_password: Annotated[str, Field(min_length=10, max_length=128)]


class SessionOut(BaseModel):
    id: str
    device: str
    created_at: datetime
    last_seen_at: datetime
    current: bool


class SessionsOut(BaseModel):
    items: list[SessionOut]


class SecurityOut(BaseModel):
    """What the Security tab needs to decide which options to show."""

    has_password: bool
    email_verified: bool


class SignedOutOut(BaseModel):
    signed_out: int


def _device_label(user_agent: str | None) -> str:
    """A short, readable device name. The raw header is long and not meant for people."""
    agent = (user_agent or "").lower()
    if not agent:
        return "unknown"
    browser = "browser"
    # Order matters: Edge and Opera also say "chrome", Chrome also says "safari".
    for needle, name in (
        ("edg/", "Edge"),
        ("opr/", "Opera"),
        ("firefox", "Firefox"),
        ("chrome", "Chrome"),
        ("safari", "Safari"),
    ):
        if needle in agent:
            browser = name
            break
    system = ""
    for needle, name in (
        ("android", "Android"),
        ("iphone", "iPhone"),
        ("ipad", "iPad"),
        ("windows", "Windows"),
        ("mac os", "macOS"),
        ("linux", "Linux"),
    ):
        if needle in agent:
            system = name
            break
    return f"{browser} · {system}" if system else browser


@router.get("/security", response_model=SecurityOut)
async def security_summary(user: AuthUser, request: Request) -> SecurityOut:
    async with request.app.state.session_factory() as session, session.begin():
        has_password = bool(
            (
                await session.execute(
                    text("SELECT password_hash IS NOT NULL FROM users WHERE id = :id"),
                    {"id": user.id},
                )
            ).scalar_one()
        )
    return SecurityOut(has_password=has_password, email_verified=user.email_verified)


@router.post("/password", status_code=204)
async def change_password(
    body: PasswordChangeIn, user: AuthUser, request: Request, limiter: LimiterDep
) -> Response:
    """Change the password and sign out every other device, keeping this one signed in."""
    await limiter.check(f"pwchange:{user.id}", 8, 900)
    if body.new_password == body.current_password:
        raise AppError(
            422, "password_unchanged", "The new password must be different from the current one."
        )
    async with request.app.state.session_factory() as session, session.begin():
        current_hash = (
            await session.execute(
                text("SELECT password_hash FROM users WHERE id = :id"), {"id": user.id}
            )
        ).scalar_one()
        if current_hash is None:
            # A Google-only account has nothing to verify against.
            raise AppError(
                409,
                "no_password_set",
                "This account signs in with Google. Use “Forgot password” on the sign-in page to add one.",
            )
        if not await verify_password(current_hash, body.current_password):
            raise AppError(403, "wrong_password", "The current password is not correct.")
        new_hash = await hash_password(body.new_password)
        await session.execute(
            text("UPDATE users SET password_hash = :ph, updated_at = now() WHERE id = :id"),
            {"ph": new_hash, "id": user.id},
        )
        await session.execute(
            text("DELETE FROM sessions WHERE user_id = :uid AND id <> :sid"),
            {"uid": user.id, "sid": user.session_id},
        )
        # Any unused reset link was issued for the old password; it must not outlive the change.
        await session.execute(
            text(
                "UPDATE email_tokens SET used_at = now() "
                "WHERE user_id = :uid AND kind = 'reset_password' AND used_at IS NULL"
            ),
            {"uid": user.id},
        )
    return Response(status_code=204)


@router.get("/sessions", response_model=SessionsOut)
async def list_sessions(user: AuthUser, request: Request) -> SessionsOut:
    async with request.app.state.session_factory() as session, session.begin():
        rows = (
            (
                await session.execute(
                    text(
                        "SELECT id, user_agent, created_at, last_seen_at FROM sessions "
                        "WHERE user_id = :uid AND expires_at > now() "
                        "ORDER BY last_seen_at DESC LIMIT 50"
                    ),
                    {"uid": user.id},
                )
            )
            .mappings()
            .all()
        )
    return SessionsOut(
        items=[
            SessionOut(
                id=str(r["id"]),
                device=_device_label(r["user_agent"]),
                created_at=r["created_at"],
                last_seen_at=r["last_seen_at"],
                current=r["id"] == user.session_id,
            )
            for r in rows
        ]
    )


@router.post("/sessions/sign-out-others", response_model=SignedOutOut)
async def sign_out_others(user: AuthUser, request: Request) -> SignedOutOut:
    async with request.app.state.session_factory() as session, session.begin():
        result = await session.execute(
            text("DELETE FROM sessions WHERE user_id = :uid AND id <> :sid"),
            {"uid": user.id, "sid": user.session_id},
        )
    return SignedOutOut(signed_out=int(result.rowcount or 0))  # type: ignore[attr-defined]


@router.get("/export")
async def export_my_data(user: AuthUser, db: UserDbDep, limiter: LimiterDep) -> Response:
    """A JSON copy of the user's own profile, courses and file list.

    File contents, chat history and provider keys are not included: files stay downloadable from
    the library, and keys are write-only by design.
    """
    await limiter.check(f"export:{user.id}", 5, 3600)
    async with db.session() as session:
        subjects = (
            (
                await session.execute(
                    text(
                        "SELECT id, name, course_code, semester, description, archived_at, created_at "
                        "FROM subjects WHERE owner_id = :uid ORDER BY created_at"
                    ),
                    {"uid": user.id},
                )
            )
            .mappings()
            .all()
        )
        materials = (
            (
                await session.execute(
                    text(
                        "SELECT id, subject_id, kind, filename, mime_type, size_bytes, status, created_at "
                        "FROM materials WHERE owner_id = :uid AND deleted_at IS NULL "
                        "ORDER BY created_at"
                    ),
                    {"uid": user.id},
                )
            )
            .mappings()
            .all()
        )

    def plain(row: Mapping[Any, Any]) -> dict[str, Any]:
        """JSON-safe values: dates as ISO text, ids as strings."""
        out: dict[str, Any] = {}
        for raw_key, value in row.items():
            key = str(raw_key)
            if isinstance(value, datetime):
                out[key] = value.isoformat()
            elif value is None or isinstance(value, bool | int | str):
                out[key] = value
            else:
                out[key] = str(value)
        return out

    payload = {
        "exported_at": datetime.now(UTC).isoformat(),
        "profile": {
            "email": user.email,
            "display_name": user.display_name,
            "timezone": user.timezone,
            "ui_language": user.ui_language,
        },
        "subjects": [plain(r) for r in subjects],
        "materials": [plain(r) for r in materials],
    }
    filename = "mindnest-my-data.json"
    return Response(
        content=json.dumps(payload, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"},
    )

# ---- from routes_me: The signed-in user's own profile and onboarding progress.

me_router = APIRouter(tags=["me"])


class MeUpdate(BaseModel):
    """Only the fields that are present are changed. answer_language may be null, which means
    "reply in the language of the question"."""

    display_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)] | None = None
    timezone: Annotated[str, Field(max_length=64)] | None = None
    ui_language: Language | None = None
    answer_language: Language | None = None
    onboarding_step: Annotated[int, Field(ge=0, le=5)] | None = None
    onboarding_completed: bool | None = None
    mask_personal_data: bool | None = None
    detailed_traces: bool | None = None
    rag_mode: Literal["dense", "hybrid", "hybrid_rerank", "self_rag"] | None = None
    institution_name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] | None = None


_NULLABLE = {"answer_language", "rag_mode"}


@me_router.patch("/me", response_model=UserOut)
async def update_me(body: MeUpdate, user: AuthUser, db: UserDbDep) -> UserOut:
    changes = body.model_dump(exclude_unset=True)
    for key, value in changes.items():
        if value is None and key not in _NULLABLE:
            raise AppError(422, "validation_error", f"{key} cannot be null.")
    if "institution_name" in changes:
        # Collapse runs of spaces so "IIT  Delhi" and "IIT Delhi" are one college.
        changes["institution_name"] = " ".join(str(changes["institution_name"]).split())
    if "timezone" in changes:
        try:
            ZoneInfo(changes["timezone"])
        except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
            raise AppError(422, "invalid_timezone", "Unknown timezone.") from exc
    if not changes:
        return user

    assignments: list[str] = []
    params: dict[str, object] = {"id": user.id}
    columns = (
        "display_name",
        "timezone",
        "ui_language",
        "answer_language",
        "onboarding_step",
        "mask_personal_data",
        "detailed_traces",
        "rag_mode",
        "institution_name",
    )
    for column in columns:
        if column in changes:
            assignments.append(f"{column} = :{column}")
            params[column] = changes[column]
    if "onboarding_completed" in changes:
        assignments.append(
            "onboarding_completed_at = COALESCE(onboarding_completed_at, now())"
            if changes["onboarding_completed"]
            else "onboarding_completed_at = NULL"
        )
    assignments.append("updated_at = now()")

    async with db.session() as session:
        row = (
            (
                await session.execute(
                    text(
                        f"UPDATE users u SET {', '.join(assignments)} "
                        f"WHERE u.id = :id RETURNING {USER_COLUMNS}"
                    ),
                    params,
                )
            )
            .mappings()
            .one()
        )
    return UserOut(**row)


# ==================================================================================================
# accounts/routes_admin.py
#
# The admin screens: how the service is doing, who is using it, and what has been reported.
#
# Every route needs an admin account, and every query goes through a database function that checks
# that again. Admins see counts, names and e-mail addresses (to help with accounts) and the names and
# report reasons of reported files. They cannot read any student's materials, chats, quizzes,
# drafts or keys, and every change they make is written to an audit log.
# ==================================================================================================

router_admin = APIRouter(prefix="/admin", tags=["admin"])
logger = logging.getLogger("mindnest.admin")

Reason = Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]


async def require_admin(user: AuthUser, db: UserDbDep) -> CurrentUser:
    async with db.session() as session:
        allowed = (await session.execute(text("SELECT app_is_admin()"))).scalar_one()
    if not allowed:
        raise AppError(403, "forbidden", "This page is for administrators.")
    return user


AdminUser = Annotated[CurrentUser, Depends(require_admin)]


def _json(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


# ------------------------------------------------------------------------------ schemas


class SeriesPoint(BaseModel):
    day: date
    signups: int
    active_users: int


class OverviewOut(BaseModel):
    totals: dict[str, int]
    series: list[SeriesPoint]


class AdminUserOut(BaseModel):
    id: UUID
    email: str
    display_name: str
    status: Literal["active", "suspended"]
    email_verified: bool
    is_admin: bool
    has_google: bool
    created_at: datetime
    last_seen_at: datetime | None
    subjects: int
    materials: int
    storage_bytes: int
    messages_30d: int


class UsersOut(BaseModel):
    items: list[AdminUserOut]
    total: int


class StatusIn(BaseModel):
    status: Literal["active", "suspended"]
    reason: Reason = ""


class StatusOut(BaseModel):
    status: Literal["active", "suspended"]


class ReportedItemOut(BaseModel):
    item_id: UUID
    group_id: UUID
    group_name: str
    filename: str
    kind: str
    size_bytes: int | None
    status: Literal["active", "hidden"]
    shared_by_name: str
    shared_by_email: str
    reports: int
    last_report_at: datetime | None
    reasons: dict[str, int]
    notes: list[str]
    created_at: datetime


class RemoveIn(BaseModel):
    reason: Reason = ""


class SecurityRow(BaseModel):
    kind: str
    events: int
    students: int


class AuditRow(BaseModel):
    id: UUID
    admin_name: str | None
    action: str
    target_email: str | None
    detail: dict[str, Any]
    created_at: datetime


# ------------------------------------------------------------------------------ routes


@router_admin.get("/overview", response_model=OverviewOut)
async def overview(_admin: AdminUser, db: UserDbDep, days: Annotated[int, Query(ge=7, le=90)] = 30) -> OverviewOut:
    async with db.session() as session:
        totals = _json((await session.execute(text("SELECT app_admin_overview()"))).scalar_one())
        rows = (await session.execute(text("SELECT * FROM app_admin_signups(:d)"), {"d": days})).mappings().all()
    return OverviewOut(totals={k: int(v) for k, v in totals.items()}, series=[SeriesPoint(**r) for r in rows])


def _like(query: str) -> str:
    """Search text with the LIKE wildcards made literal."""
    return query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@router_admin.get("/users", response_model=UsersOut)
async def users(
    _admin: AdminUser,
    db: UserDbDep,
    q: Annotated[str, Query(max_length=100)] = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0, le=100000)] = 0,
) -> UsersOut:
    async with db.session() as session:
        rows = (
            (
                await session.execute(
                    text("SELECT * FROM app_admin_users(:q, :l, :o)"),
                    {"q": _like(q.strip()), "l": limit, "o": offset},
                )
            )
            .mappings()
            .all()
        )
    total = int(rows[0]["total"]) if rows else 0
    return UsersOut(items=[AdminUserOut(**{k: v for k, v in r.items() if k != "total"}) for r in rows], total=total)


@router_admin.post("/users/{user_id}/status", response_model=StatusOut)
async def set_status(user_id: UUID, body: StatusIn, _admin: AdminUser, db: UserDbDep) -> StatusOut:
    try:
        async with db.session() as session:
            result = (
                await session.execute(
                    text("SELECT app_admin_set_status(:u, :s, :r)"),
                    {"u": user_id, "s": body.status, "r": body.reason},
                )
            ).scalar_one()
    except DBAPIError as exc:
        if "admin account" in str(exc):
            raise AppError(409, "admin_account", "Admin accounts cannot be changed here.") from exc
        raise
    if result is None:
        raise AppError(404, "not_found", "No such account.")
    return StatusOut(status=result)


@router_admin.get("/reports", response_model=list[ReportedItemOut])
async def reports(_admin: AdminUser, db: UserDbDep) -> list[ReportedItemOut]:
    async with db.session() as session:
        rows = (await session.execute(text("SELECT * FROM app_admin_reports()"))).mappings().all()
    return [
        ReportedItemOut(**{**r, "reasons": _json(r["reasons"]), "notes": _json(r["notes"])}) for r in rows
    ]


@router_admin.post("/reports/{item_id}/remove", status_code=204)
async def remove_reported(
    item_id: UUID, body: RemoveIn, _admin: AdminUser, db: UserDbDep, storage: StorageDep
) -> Response:
    async with db.session() as session:
        key = (
            await session.execute(
                text("SELECT app_admin_remove_item(:i, :r)"), {"i": item_id, "r": body.reason}
            )
        ).scalar_one()
    if key is None:
        raise AppError(404, "not_found", "That file no longer exists.")
    try:
        await asyncio.to_thread(storage.delete, key)
    except Exception:
        logger.warning("could not delete stored file %s", key, exc_info=True)
    return Response(status_code=204)


@router_admin.post("/reports/{item_id}/dismiss", status_code=204)
async def dismiss_reports(item_id: UUID, _admin: AdminUser, db: UserDbDep) -> Response:
    async with db.session() as session:
        found = (await session.execute(text("SELECT app_admin_dismiss_reports(:i)"), {"i": item_id})).scalar_one()
    if not found:
        raise AppError(404, "not_found", "That file no longer exists.")
    return Response(status_code=204)


# ------------------------------------------------------------------ materials library


class LibraryQueueRow(BaseModel):
    id: UUID
    title: str
    filename: str
    doc_type: str
    visibility: Literal["private", "institution", "public"]
    status: Literal["draft", "pending_review", "published", "rejected", "held", "taken_down"]
    rights: str
    institution: str
    author: str
    owner_name: str
    reports: int
    reasons: list[str]
    notes: list[str]
    # Copies students added to their own courses (a takedown pulls these out of the retrieval index).
    imports: int
    created_at: datetime


class LibraryDecisionIn(BaseModel):
    note: Reason = ""


@router_admin.get("/library", response_model=list[LibraryQueueRow])
async def library_queue(_admin: AdminUser, db: UserDbDep) -> list[LibraryQueueRow]:
    """Public items waiting for review, items held back by reports, and anything with a report."""
    async with db.session() as session:
        rows = (await session.execute(text("SELECT * FROM app_admin_library_queue()"))).mappings().all()
    return [
        LibraryQueueRow(**{**r, "reasons": _json(r["reasons"]), "notes": _json(r["notes"])}) for r in rows
    ]


@router_admin.post("/library/{item_id}/{action}", status_code=204)
async def library_decide(
    item_id: UUID,
    action: Literal["approve", "reject", "takedown"],
    body: LibraryDecisionIn,
    _admin: AdminUser,
    db: UserDbDep,
    storage: StorageDep,
) -> Response:
    async with db.session() as session:
        keys = (
            await session.execute(
                text("SELECT app_admin_library_decide(:i, :a, :n)"),
                {"i": item_id, "a": action, "n": body.note},
            )
        ).scalar_one()
    if keys is None:
        raise AppError(404, "not_found", "That file no longer exists.")
    for key in keys:
        try:
            await asyncio.to_thread(storage.delete, key)
        except Exception:
            logger.warning("could not delete stored file %s", key, exc_info=True)
    return Response(status_code=204)


@router_admin.get("/security", response_model=list[SecurityRow])
async def security(
    _admin: AdminUser, db: UserDbDep, days: Annotated[int, Query(ge=1, le=90)] = 7
) -> list[SecurityRow]:
    async with db.session() as session:
        rows = (await session.execute(text("SELECT * FROM app_admin_security(:d)"), {"d": days})).mappings().all()
    return [SecurityRow(**r) for r in rows]


@router_admin.get("/audit", response_model=list[AuditRow])
async def audit(_admin: AdminUser, db: UserDbDep, limit: Annotated[int, Query(ge=1, le=200)] = 50) -> list[AuditRow]:
    async with db.session() as session:
        rows = (await session.execute(text("SELECT * FROM app_admin_audit(:l)"), {"l": limit})).mappings().all()
    return [AuditRow(**{**r, "detail": _json(r["detail"])}) for r in rows]


# ==================================================================================================
# accounts/routes_auth.py
#
# Sign-up, sign-in, sign-out, email verification and password reset.
# ==================================================================================================

router_auth = APIRouter(prefix="/auth", tags=["auth"])

DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Password = Annotated[str, Field(min_length=10, max_length=128)]


class SignupIn(BaseModel):
    email: Email
    password: Password
    display_name: DisplayName
    ui_language: Language = "en"


class LoginIn(BaseModel):
    email: Email
    password: Annotated[str, Field(min_length=1, max_length=128)]


class TokenIn(BaseModel):
    token: Annotated[str, Field(min_length=10, max_length=200)]


class ForgotIn(BaseModel):
    email: Email


class ResetIn(BaseModel):
    token: Annotated[str, Field(min_length=10, max_length=200)]
    new_password: Password


class StatusOut_auth(BaseModel):
    status: str = "ok"


async def _load_user(session: AsyncSession, user_id) -> UserOut:  # type: ignore[no-untyped-def]
    row = (
        (
            await session.execute(
                text(f"SELECT {USER_COLUMNS} FROM users u WHERE u.id = :id"), {"id": user_id}
            )
        )
        .mappings()
        .one()
    )
    return UserOut(**row)


async def _create_session(session: AsyncSession, user_id, request: Request) -> str:  # type: ignore[no-untyped-def]
    token = new_token()
    await session.execute(
        text(
            "INSERT INTO sessions (user_id, token_hash, expires_at, user_agent) "
            "VALUES (:uid, :hash, now() + make_interval(days => :days), :ua)"
        ),
        {
            "uid": user_id,
            "hash": hash_token(token),
            "days": get_settings().session_ttl_days,
            "ua": (request.headers.get("user-agent") or "")[:255] or None,
        },
    )
    return token


async def _issue_email_token(session: AsyncSession, user_id, kind: str) -> str:  # type: ignore[no-untyped-def]
    """Create a fresh single-use token and retire any earlier unused ones of the same kind."""
    settings = get_settings()
    await session.execute(
        text(
            "UPDATE email_tokens SET used_at = now() "
            "WHERE user_id = :uid AND kind = :kind AND used_at IS NULL"
        ),
        {"uid": user_id, "kind": kind},
    )
    token = new_token()
    if kind == "verify_email":
        ttl_sql, ttl = "make_interval(hours => :ttl)", settings.verify_token_ttl_hours
    else:
        ttl_sql, ttl = "make_interval(mins => :ttl)", settings.reset_token_ttl_minutes
    await session.execute(
        text(
            "INSERT INTO email_tokens (user_id, kind, token_hash, expires_at) "
            f"VALUES (:uid, :kind, :hash, now() + {ttl_sql})"
        ),
        {"uid": user_id, "kind": kind, "hash": hash_token(token), "ttl": ttl},
    )
    return token


async def _consume_email_token(session: AsyncSession, token: str, kind: str):  # type: ignore[no-untyped-def]
    """Mark a token used and return its user id. The single UPDATE makes it race-safe:
    two requests with the same token cannot both succeed."""
    user_id = (
        await session.execute(
            text(
                "UPDATE email_tokens SET used_at = now() "
                "WHERE token_hash = :hash AND kind = :kind "
                "AND used_at IS NULL AND expires_at > now() RETURNING user_id"
            ),
            {"hash": hash_token(token), "kind": kind},
        )
    ).scalar_one_or_none()
    if user_id is None:
        raise AppError(
            400, "invalid_token", "This link is invalid or has expired. Please request a new one."
        )
    return user_id


@router_auth.post("/signup", status_code=201, response_model=UserOut)
async def signup(
    body: SignupIn,
    request: Request,
    response: Response,
    background: BackgroundTasks,
    mailer: MailerDep,
    limiter: LimiterDep,
) -> UserOut:
    await limiter.check(f"signup:{client_ip(request)}", 10, 3600)
    password_hash = await hash_password(body.password)
    try:
        async with request.app.state.session_factory() as session, session.begin():
            user_id = (
                await session.execute(
                    text(
                        "INSERT INTO users (email, password_hash, display_name, ui_language) "
                        "VALUES (:email, :ph, :name, :lang) RETURNING id"
                    ),
                    {
                        "email": body.email,
                        "ph": password_hash,
                        "name": body.display_name,
                        "lang": body.ui_language,
                    },
                )
            ).scalar_one()
            session_token = await _create_session(session, user_id, request)
            verify_token = await _issue_email_token(session, user_id, "verify_email")
            user = await _load_user(session, user_id)
    except IntegrityError as exc:
        raise AppError(
            409, "email_taken", "An account with this email already exists. Try signing in."
        ) from exc

    link = f"{get_settings().web_base_url}/verify-email?token={verify_token}"
    subject, text_body = verification_message(link)
    background.add_task(mailer.send, body.email, subject, text_body)
    set_session_cookie(response, session_token)
    return user


@router_auth.post("/login", response_model=UserOut)
async def login(
    body: LoginIn, request: Request, response: Response, limiter: LimiterDep
) -> UserOut:
    await limiter.check(f"login:ip:{client_ip(request)}", 30, 900)
    await limiter.check(f"login:email:{body.email}", 10, 900)
    invalid = AppError(401, "invalid_credentials", "Email or password is incorrect.")
    async with request.app.state.session_factory() as session, session.begin():
        row = (
            (
                await session.execute(
                    text(
                        "SELECT id, password_hash FROM users "
                        "WHERE lower(email) = :email AND status = 'active'"
                    ),
                    {"email": body.email},
                )
            )
            .mappings()
            .first()
        )
        if row is None:
            await burn_password_check(body.password)
            raise invalid
        if not await verify_password(row["password_hash"], body.password):
            raise invalid
        token = await _create_session(session, row["id"], request)
        user = await _load_user(session, row["id"])
    set_session_cookie(response, token)
    return user


@router_auth.post("/logout", status_code=204)
async def logout(request: Request) -> Response:
    """Public on purpose: signing out must work even when the session already expired."""
    token = request.cookies.get(get_settings().session_cookie_name)
    if token:
        async with request.app.state.session_factory() as session, session.begin():
            await session.execute(
                text("DELETE FROM sessions WHERE token_hash = :hash"), {"hash": hash_token(token)}
            )
    response = Response(status_code=204)
    clear_session_cookie(response)
    return response


@router_auth.get("/me", response_model=UserOut)
async def me(user: AuthUser) -> UserOut:
    return user


@router_auth.post("/verify-email", status_code=204)
async def verify_email(body: TokenIn, request: Request) -> Response:
    """Public so the link works from any browser, including one that is not signed in."""
    async with request.app.state.session_factory() as session, session.begin():
        user_id = await _consume_email_token(session, body.token, "verify_email")
        await session.execute(
            text("UPDATE users SET email_verified_at = COALESCE(email_verified_at, now()) WHERE id = :id"),
            {"id": user_id},
        )
    return Response(status_code=204)


@router_auth.post("/resend-verification", status_code=204)
async def resend_verification(
    user: AuthUser,
    request: Request,
    background: BackgroundTasks,
    mailer: MailerDep,
    limiter: LimiterDep,
) -> Response:
    await limiter.check(f"resend:{user.id}", 3, 3600)
    if user.email_verified:
        return Response(status_code=204)
    async with request.app.state.session_factory() as session, session.begin():
        token = await _issue_email_token(session, user.id, "verify_email")
    link = f"{get_settings().web_base_url}/verify-email?token={token}"
    subject, text_body = verification_message(link)
    background.add_task(mailer.send, user.email, subject, text_body)
    return Response(status_code=204)


@router_auth.post("/forgot-password", status_code=202, response_model=StatusOut_auth)
async def forgot_password(
    body: ForgotIn,
    request: Request,
    background: BackgroundTasks,
    mailer: MailerDep,
    limiter: LimiterDep,
) -> StatusOut_auth:
    """Always answers the same way, so it cannot be used to discover which emails have accounts."""
    await limiter.check(f"forgot:ip:{client_ip(request)}", 10, 3600)
    await limiter.check(f"forgot:email:{body.email}", 3, 3600)
    async with request.app.state.session_factory() as session, session.begin():
        user_id = (
            await session.execute(
                text("SELECT id FROM users WHERE lower(email) = :email AND status = 'active'"),
                {"email": body.email},
            )
        ).scalar_one_or_none()
        if user_id is not None:
            token = await _issue_email_token(session, user_id, "reset_password")
    if user_id is not None:
        link = f"{get_settings().web_base_url}/reset-password?token={token}"
        subject, text_body = reset_message(link)
        background.add_task(mailer.send, body.email, subject, text_body)
    return StatusOut_auth()


@router_auth.post("/reset-password", status_code=204)
async def reset_password(body: ResetIn, request: Request) -> Response:
    password_hash = await hash_password(body.new_password)
    async with request.app.state.session_factory() as session, session.begin():
        user_id = await _consume_email_token(session, body.token, "reset_password")
        await session.execute(
            text(
                "UPDATE users SET password_hash = :ph, updated_at = now(), "
                "email_verified_at = COALESCE(email_verified_at, now()) WHERE id = :id"
            ),
            {"ph": password_hash, "id": user_id},
        )
        # A reset signs the account out everywhere, in case the old password was stolen.
        await session.execute(text("DELETE FROM sessions WHERE user_id = :id"), {"id": user_id})
    return Response(status_code=204)


# ==================================================================================================
# accounts/routes_google.py
#
# Sign in with Google.
#
# The browser is sent to Google, signs in there, and comes back to /auth/google/callback with a
# one-time code. Three things protect the round trip: a random `state` (so the callback can only
# complete a sign-in this browser started), PKCE (so a stolen code is useless) and a `nonce` inside
# Google's identity token (so an old token cannot be replayed). All three live in one signed,
# short-lived, HttpOnly cookie.
#
# An existing account is linked only when Google says the email is verified. If the account's own
# email was never confirmed, its password is removed on linking, so someone who registered an email
# they do not own cannot keep a way in after the real owner signs in with Google.
# ==================================================================================================

router_google = APIRouter(prefix="/auth", tags=["auth"])
logger_google = logging.getLogger("mindnest.google")

FLOW_COOKIE = "mindnest_oauth"
FLOW_PATH = "/api/v1/auth/google"
Lang = Literal["en", "hi", "gu"]


class ProvidersOut(BaseModel):
    google: bool


@router_google.get("/providers", response_model=ProvidersOut)
async def providers() -> ProvidersOut:
    """Tells the sign-in page whether to show the Google button."""
    return ProvidersOut(google=google_enabled(get_settings()))


def safe_next(value: str | None, fallback: str = "/dashboard") -> str:
    """Only same-site paths: a crafted link must not send a signed-in student elsewhere."""
    if not value or not value.startswith("/") or value.startswith("//") or "\\" in value:
        return fallback
    if any(ord(char) < 32 for char in value) or len(value) > 300:
        return fallback
    return value


def _flow_cookie(response: Response, value: str, max_age: int) -> None:
    response.set_cookie(
        FLOW_COOKIE,
        value,
        max_age=max_age,
        httponly=True,
        samesite="lax",  # sent on the top-level redirect back from Google
        secure=get_settings().environment != "development",
        path=FLOW_PATH,
    )


def _fail(code: str) -> RedirectResponse:
    response = RedirectResponse(
        f"{get_settings().web_base_url.rstrip('/')}/login?error={quote(code)}", status_code=303
    )
    response.delete_cookie(FLOW_COOKIE, path=FLOW_PATH)
    return response


@router_google.get("/google/start")
async def google_start(
    request: Request,
    limiter: LimiterDep,
    next: Annotated[str | None, Query(max_length=300)] = None,
    lang: Lang = "en",
) -> Response:
    settings = get_settings()
    if not google_enabled(settings):
        raise AppError(503, "google_not_configured", "Sign in with Google is not set up yet.")
    await limiter.check(f"google:start:{client_ip(request)}", 30, 900)
    verifier, challenge = pkce_pair()
    state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    url = authorize_url(
        client_id=settings.google_client_id,
        redirect_uri=google_redirect(settings),
        state=state,
        challenge=challenge,
        nonce=nonce,
    )
    response = RedirectResponse(url, status_code=303)
    blob = seal(
        settings.secret_key,
        {"s": state, "v": verifier, "n": nonce, "next": safe_next(next), "lang": lang},
    )
    _flow_cookie(response, blob, 600)
    return response


async def _sign_in_or_link(
    session: AsyncSession, profile: GoogleProfile, lang: str
) -> tuple[Any, str]:
    """Return (user id, how): 'existing', 'linked' or 'created'. Raises AppError to refuse."""
    row = (
        (
            await session.execute(
                text(
                    "SELECT i.user_id, u.status FROM user_identities i "
                    "JOIN users u ON u.id = i.user_id "
                    "WHERE i.provider = 'google' AND i.subject = :sub"
                ),
                {"sub": profile.subject},
            )
        )
        .mappings()
        .first()
    )
    if row is not None:
        if row["status"] != "active":
            raise AppError(403, "google_disabled", "This account is not active.")
        await session.execute(
            text(
                "UPDATE user_identities SET last_login_at = now(), email = :email "
                "WHERE provider = 'google' AND subject = :sub"
            ),
            {"sub": profile.subject, "email": profile.email},
        )
        return row["user_id"], "existing"

    if not profile.email_verified:
        raise AppError(403, "google_unverified", "Google has not verified this email address.")

    owner = (
        (
            await session.execute(
                text(
                    "SELECT id, status, email_verified_at FROM users "
                    "WHERE lower(email) = :email FOR UPDATE"
                ),
                {"email": profile.email},
            )
        )
        .mappings()
        .first()
    )
    how = "linked"
    if owner is not None:
        if owner["status"] != "active":
            raise AppError(403, "google_disabled", "This account is not active.")
        user_id = owner["id"]
        if owner["email_verified_at"] is None:
            # Whoever registered this address never proved they own it. Google just proved the
            # real owner does, so remove the password and every open session.
            await session.execute(
                text(
                    "UPDATE users SET password_hash = NULL, email_verified_at = now(), "
                    "updated_at = now() WHERE id = :id"
                ),
                {"id": user_id},
            )
            await session.execute(text("DELETE FROM sessions WHERE user_id = :id"), {"id": user_id})
    else:
        name = profile.name or profile.email.split("@")[0]
        user_id = (
            await session.execute(
                text(
                    "INSERT INTO users (email, password_hash, display_name, ui_language, "
                    "email_verified_at) VALUES (:email, NULL, :name, :lang, now()) RETURNING id"
                ),
                {"email": profile.email, "name": name[:80], "lang": lang},
            )
        ).scalar_one()
        how = "created"
    await session.execute(
        text(
            "INSERT INTO user_identities (user_id, provider, subject, email, last_login_at) "
            "VALUES (:uid, 'google', :sub, :email, now())"
        ),
        {"uid": user_id, "sub": profile.subject, "email": profile.email},
    )
    return user_id, how


@router_google.get("/google/callback")
async def google_callback(
    request: Request,
    google: GoogleDep,
    limiter: LimiterDep,
    code: Annotated[str | None, Query(max_length=2048)] = None,
    state: Annotated[str | None, Query(max_length=256)] = None,
    error: Annotated[str | None, Query(max_length=100)] = None,
) -> Response:
    settings = get_settings()
    if not google_enabled(settings):
        return _fail("google_not_configured")
    await limiter.check(f"google:callback:{client_ip(request)}", 30, 900)
    flow = unseal(settings.secret_key, request.cookies.get(FLOW_COOKIE))
    expected = flow.get("s") if flow else None
    # The state check comes first: without it this callback could be used to log a victim's
    # browser into the attacker's account.
    if (
        flow is None
        or not isinstance(expected, str)
        or not state
        or not secrets.compare_digest(state, expected)
    ):
        return _fail("google_failed")
    if error or not code:
        return _fail("google_cancelled")

    try:
        tokens = await google.exchange_code(code, str(flow["v"]), google_redirect(settings))
        profile = profile_from_id_token(
            str(tokens.get("id_token") or ""),
            client_id=settings.google_client_id,
            nonce=str(flow["n"]),
        )
    except GoogleError as exc:
        logger_google.warning("google sign-in failed: %s", exc)
        return _fail("google_failed")

    lang = flow.get("lang") if flow.get("lang") in ("en", "hi", "gu") else "en"
    try:
        async with request.app.state.session_factory() as session, session.begin():
            user_id, how = await _sign_in_or_link(session, profile, str(lang))
            token = await _create_session(session, user_id, request)
            user = await _load_user(session, user_id)
    except AppError as exc:
        return _fail(exc.code)
    except IntegrityError:
        return _fail("google_failed")

    logger_google.info("google sign-in: %s", how)
    base = settings.web_base_url.rstrip("/")
    target = safe_next(str(flow.get("next"))) if user.onboarding_completed else "/onboarding"
    response = RedirectResponse(f"{base}{target}", status_code=303)
    response.delete_cookie(FLOW_COOKIE, path=FLOW_PATH)
    set_session_cookie(response, token)
    return response
