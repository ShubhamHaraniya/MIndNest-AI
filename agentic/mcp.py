"""agentic.mcp: merged from 8 files of the old `mindnest` package.

Sections below keep the original file names in their banners."""

import re
import base64
import hashlib
import hmac
import json
import secrets
import time
import asyncio
import logging
import httpx
import uvicorn
from datetime import date, datetime, timedelta
from datetime import time as dt_time
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from pydantic import BaseModel, ConfigDict, Field, field_validator
from collections.abc import Mapping, Iterable, Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from backend.core import (
    Settings,
    user_session,
    GoogleClient,
    GoogleError,
    VaultError,
    decrypt,
    make_engine,
    make_session_factory,
    get_settings,
)


# ==================================================================================================
# calendar/mcp_server/__init__.py
#
# MindNest's own MCP server for Google Calendar.
# ==================================================================================================

# ==================================================================================================
# calendar/events.py
#
# One calendar event, as MindNest describes it, and how it becomes a Google Calendar event.
#
# The API and the calendar MCP server share this model. The API only ever sends this narrow shape
# (never a raw Google event), and the server turns it into Google's format itself, so nothing that
# reaches Google can carry guests, video-call links or other fields MindNest does not mean to set.
# ==================================================================================================

TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
SOURCE = re.compile(r"^[A-Za-z0-9_-]{0,64}$")
MIN_MINUTES = 5
MAX_MINUTES = 24 * 60
DEFAULT_MINUTES = 60


class EventIn(BaseModel):
    """What the student asked for. Without `start_time` the event is an all-day event."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    summary: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    day: date
    start_time: str = Field(default="", description="HH:MM on a 24-hour clock; empty for an all-day event.")
    minutes: int = Field(default=DEFAULT_MINUTES, ge=MIN_MINUTES, le=MAX_MINUTES)
    timezone: str = Field(default="UTC", max_length=64)
    transparent: bool = Field(default=False, description="True: shown on the calendar without blocking the time.")
    source_type: str = Field(default="", max_length=20)
    source_id: str = Field(default="", max_length=64)

    @field_validator("start_time")
    @classmethod
    def _time(cls, value: str) -> str:
        if value and not TIME.match(value):
            raise ValueError("start_time must look like 18:30")
        return value

    @field_validator("timezone")
    @classmethod
    def _zone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
            raise ValueError("unknown time zone") from exc
        return value

    @field_validator("source_type", "source_id")
    @classmethod
    def _source(cls, value: str) -> str:
        if not SOURCE.match(value):
            raise ValueError("source ids may only hold letters, digits, - and _")
        return value

    @property
    def all_day(self) -> bool:
        return not self.start_time


def google_body(event: EventIn) -> dict[str, Any]:
    """The Google Calendar API body for an event."""
    if event.all_day:
        start: dict[str, str] = {"date": event.day.isoformat()}
        # Google's end date is exclusive: a one-day event ends the next day.
        end: dict[str, str] = {"date": (event.day + timedelta(days=1)).isoformat()}
    else:
        hour, minute = (int(part) for part in event.start_time.split(":"))
        begins = datetime(event.day.year, event.day.month, event.day.day, hour, minute)
        finishes = begins + timedelta(minutes=event.minutes)
        start = {"dateTime": begins.isoformat(timespec="seconds"), "timeZone": event.timezone}
        end = {"dateTime": finishes.isoformat(timespec="seconds"), "timeZone": event.timezone}
    private = {"mindnest": "1"}
    if event.source_type:
        private["source"] = event.source_type
    if event.source_id:
        private["id"] = event.source_id
    return {
        "summary": event.summary,
        "description": event.description,
        "start": start,
        "end": end,
        "transparency": "transparent" if event.transparent else "opaque",
        "extendedProperties": {"private": private},
    }


def read_event(raw: dict[str, Any]) -> dict[str, Any]:
    """A Google event, reduced to what MindNest shows and edits."""
    start = raw.get("start") or {}
    end = raw.get("end") or {}
    all_day = "date" in start
    private = (raw.get("extendedProperties") or {}).get("private") or {}
    day = str(start.get("date") or str(start.get("dateTime", ""))[:10])
    start_time = "" if all_day else str(start.get("dateTime", ""))[11:16]
    minutes = DEFAULT_MINUTES
    if not all_day:
        try:
            minutes = int(
                (datetime.fromisoformat(str(end["dateTime"])) - datetime.fromisoformat(str(start["dateTime"])))
                .total_seconds() // 60
            )
        except (KeyError, ValueError):
            minutes = DEFAULT_MINUTES
    return {
        "id": str(raw.get("id", "")),
        "summary": str(raw.get("summary", "") or "")[:200],
        "description": str(raw.get("description", "") or "")[:2000],
        "day": day,
        "start_time": start_time,
        "minutes": minutes,
        "all_day": all_day,
        "status": str(raw.get("status", "confirmed")),
        "link": str(raw.get("htmlLink", "") or ""),
        "timezone": str(start.get("timeZone", "") or ""),
        "mindnest": bool(private.get("mindnest")),
        "transparent": raw.get("transparency") == "transparent",
        "source_type": str(private.get("source", "") or "")[:20],
        "source_id": str(private.get("id", "") or "")[:64],
    }


class Op(BaseModel):
    """One change in a batch (used by the Calendar page's sync)."""

    model_config = ConfigDict(extra="forbid")

    action: Literal["create", "update", "delete"]
    event_id: str = Field(default="", max_length=200)
    event: EventIn | None = None
    # For an update: if Google no longer has the event (the student deleted it), add it again.
    recreate_missing: bool = False
    # For a create: asking twice with the same key never adds two events (the key names the event).
    request_key: str = Field(default="", max_length=200)


class EventEdits(BaseModel):
    """Changes a student makes to a proposed event before approving it. Only what was sent is
    changed; `start_time` of "" turns a timed event into an all-day one."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    summary: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    day: date | None = None
    start_time: str | None = None
    minutes: int | None = Field(default=None, ge=MIN_MINUTES, le=MAX_MINUTES)

    @field_validator("start_time")
    @classmethod
    def _time(cls, value: str | None) -> str | None:
        if value and not TIME.match(value):
            raise ValueError("start_time must look like 18:30")
        return value


def apply_edits(event: EventIn, edits: EventEdits | None) -> EventIn:
    """The event with the student's edits applied (validated again as a whole)."""
    if edits is None:
        return event
    changed = {k: v for k, v in edits.model_dump(exclude_unset=True).items() if v is not None}
    return EventIn.model_validate({**event.model_dump(), **changed})


# ==================================================================================================
# calendar/mcp_token.py
#
# Short-lived, single-purpose tokens the API hands to the calendar MCP server.
#
# Every call to the calendar server carries its own token. The token says WHO (the student), WHAT
# (one tool) and, by a hash, exactly WHICH arguments, and it stops working after about a minute. So a
# token that leaks, or a server that is tricked, cannot be used to read someone else's calendar, to
# call a different tool, or to change the arguments the student approved.
#
# A token is `<payload>.<signature>`: the payload is JSON in base64url, the signature is HMAC-SHA256
# over it. The key is derived from SECRET_KEY with its own label, so it is never the same key that
# encrypts stored secrets or signs cookies.
# ==================================================================================================

AUDIENCE = "mindnest-calendar-mcp"
DEFAULT_TTL = 60.0
MAX_TTL = 300.0


class TokenError(Exception):
    """The token is missing, forged, expired, for another tool, or already used."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Claims:
    user_id: str
    tool: str
    args_hash: str
    expires_at: float
    token_id: str


def _key(secret_key: str) -> bytes:
    return hmac.new(secret_key.encode("utf-8"), b"mindnest/calendar-mcp/v1", hashlib.sha256).digest()


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def args_hash(args: Mapping[str, Any]) -> str:
    """A fingerprint of a tool's arguments. Both sides compute it from the same JSON-able values."""
    canonical = json.dumps(args, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def mint(
    secret_key: str, user_id: str, tool: str, args: Mapping[str, Any], *, ttl: float = DEFAULT_TTL,
    now: float | None = None,
) -> str:
    issued = time.time() if now is None else now
    payload = {
        "aud": AUDIENCE, "sub": str(user_id), "tool": tool, "h": args_hash(args),
        "exp": issued + min(max(ttl, 1.0), MAX_TTL), "jti": secrets.token_hex(8),
    }
    body = _b64(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signature = _b64(hmac.new(_key(secret_key), body.encode("ascii"), hashlib.sha256).digest())
    return f"{body}.{signature}"


def verify(secret_key: str, token: str | None, *, now: float | None = None) -> Claims:
    """Check the signature, the audience and the expiry. Which tool and arguments it is for is
    checked separately, by `check_call`, once the server knows them."""
    if not token or token.count(".") != 1:
        raise TokenError("missing_token")
    body, _, signature = token.partition(".")
    try:
        expected = _b64(hmac.new(_key(secret_key), body.encode("ascii"), hashlib.sha256).digest())
    except UnicodeEncodeError as exc:
        raise TokenError("bad_token") from exc
    if not hmac.compare_digest(signature, expected):
        raise TokenError("bad_token")
    try:
        data = json.loads(_unb64(body))
        claims = Claims(str(data["sub"]), str(data["tool"]), str(data["h"]), float(data["exp"]), str(data["jti"]))
        audience = data["aud"]
    except (ValueError, KeyError, TypeError) as exc:
        raise TokenError("bad_token") from exc
    if audience != AUDIENCE:
        raise TokenError("bad_token")
    if (time.time() if now is None else now) >= claims.expires_at:
        raise TokenError("expired_token")
    return claims


def check_call(claims: Claims, tool: str, args: Mapping[str, Any]) -> None:
    """The token must be for exactly this tool and exactly these arguments."""
    if claims.tool != tool:
        raise TokenError("wrong_tool")
    if not hmac.compare_digest(claims.args_hash, args_hash(args)):
        raise TokenError("wrong_arguments")


class ReplayGuard:
    """Remembers token ids already used, so one token works once. Kept in memory: with several
    server copies a token could be replayed once per copy within its minute, which the argument
    hash and the event id (see create_event) still make harmless."""

    def __init__(self, max_items: int = 5000) -> None:
        self._seen: dict[str, float] = {}
        self._max = max_items

    def use(self, claims: Claims, *, now: float | None = None) -> None:
        moment = time.time() if now is None else now
        if len(self._seen) >= self._max:
            self._seen = {k: v for k, v in self._seen.items() if v > moment}
            if len(self._seen) >= self._max:
                raise TokenError("busy")
        if claims.token_id in self._seen:
            raise TokenError("replayed_token")
        self._seen[claims.token_id] = claims.expires_at


# ==================================================================================================
# calendar/gateway.py
#
# The API's way to Google Calendar: ask the calendar MCP server.
#
# The API holds no Google Calendar code of its own. Each call opens a short Model Context Protocol
# session to the calendar server and sends a token made for exactly that call: this student, this
# tool, these arguments, valid about a minute (see mindnest.calendar.mcp_token). The Calendar page and
# the chat's calendar agent both use this class.
# ==================================================================================================

logger = logging.getLogger("mindnest.calendar")


class CalendarToolError(Exception):
    """The calendar server could not do it. `code` is a stable word such as `gcal_reconnect`,
    `gcal_not_connected`, `not_found`, `rate_limited`, `google_403` or `calendar_unavailable`."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class CalendarGateway:
    def __init__(self, settings: Settings, url: str | None = None) -> None:
        self.settings = settings
        self.url = url or settings.calendar_mcp_url

    async def call(self, user_id: UUID | str, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        token = mint(
            self.settings.secret_key, str(user_id), tool, args, ttl=self.settings.calendar_mcp_token_ttl_seconds
        )
        timeout = self.settings.calendar_mcp_timeout_seconds
        try:
            async with asyncio.timeout(timeout):
                async with httpx.AsyncClient(
                    headers={"Authorization": f"Bearer {token}"}, timeout=timeout
                ) as http:
                    async with streamable_http_client(self.url, http_client=http) as (read, write, _):
                        async with ClientSession(read, write) as session:
                            await session.initialize()
                            result = await session.call_tool(tool, args)
        except Exception as exc:  # the server is down, refused the token, or took too long
            logger.warning("calendar server call %s failed: %s", tool, type(exc).__name__)
            raise CalendarToolError("calendar_unavailable") from exc
        if result.isError:
            logger.warning("calendar server call %s answered with an error", tool)
            raise CalendarToolError("calendar_error")
        data = _payload(result)
        if not data.get("ok"):
            raise CalendarToolError(str(data.get("error") or "calendar_error"))
        return data

    # --- typed helpers ------------------------------------------------------------------------
    async def status(self, user_id: UUID | str) -> dict[str, Any]:
        return await self.call(user_id, "calendar_status", {})

    async def ensure_calendar(self, user_id: UUID | str) -> dict[str, Any]:
        return await self.call(user_id, "ensure_calendar", {})

    async def list_events(
        self, user_id: UUID | str, start: str, end: str, timezone: str, limit: int = 50
    ) -> list[dict[str, Any]]:
        data = await self.call(
            user_id, "list_events", {"start": start, "end": end, "timezone": timezone, "limit": limit}
        )
        return list(data.get("events", []))

    async def get_event(self, user_id: UUID | str, event_id: str) -> dict[str, Any]:
        return dict((await self.call(user_id, "get_event", {"event_id": event_id}))["event"])

    async def create_event(self, user_id: UUID | str, request_key: str, event: EventIn) -> dict[str, Any]:
        data = await self.call(
            user_id, "create_event", {"request_key": request_key, "event": event.model_dump(mode="json")}
        )
        return dict(data["event"])

    async def update_event(self, user_id: UUID | str, event_id: str, event: EventIn) -> dict[str, Any]:
        data = await self.call(
            user_id, "update_event", {"event_id": event_id, "event": event.model_dump(mode="json")}
        )
        return dict(data["event"])

    async def delete_event(self, user_id: UUID | str, event_id: str) -> None:
        await self.call(user_id, "delete_event", {"event_id": event_id})

    async def apply_changes(self, user_id: UUID | str, ops: list[Op]) -> list[dict[str, Any]]:
        data = await self.call(user_id, "apply_changes", {"ops": [op.model_dump(mode="json") for op in ops]})
        return list(data["results"])

    async def remove_calendar(self, user_id: UUID | str) -> None:
        await self.call(user_id, "remove_calendar", {})


def _payload(result: Any) -> dict[str, Any]:
    structured = getattr(result, "structuredContent", None)
    if isinstance(structured, dict):
        inner = structured.get("result")
        return inner if isinstance(inner, dict) and "ok" in inner and "ok" not in structured else structured
    for block in getattr(result, "content", None) or []:
        text = getattr(block, "text", None)
        if isinstance(text, str):
            try:
                data = json.loads(text)
            except ValueError:
                continue
            if isinstance(data, dict):
                return data
    return {"ok": False, "error": "calendar_error"}


# ==================================================================================================
# calendar/google.py
#
# A small client for the Google Calendar API (only what MindNest uses).
#
# MindNest asks for the narrow `calendar.app.created` permission: it can make its own calendar
# and manage events on that calendar, and cannot see or change anything else in the student's
# Google Calendar.
# ==================================================================================================

API = "https://www.googleapis.com/calendar/v3"
SCOPE = "https://www.googleapis.com/auth/calendar.app.created"


class CalendarApiError(Exception):
    def __init__(self, status: int, reason: str = "") -> None:
        super().__init__(f"Google Calendar answered {status} {reason}".strip())
        self.status = status
        self.reason = reason

    @property
    def missing(self) -> bool:
        return self.status in (404, 410)

    @property
    def duplicate(self) -> bool:
        """An event with the id we chose already exists (a repeated request)."""
        return self.status == 409

    @property
    def rate_limited(self) -> bool:
        return self.status == 429 or self.reason in ("rateLimitExceeded", "userRateLimitExceeded")

    @property
    def unauthorized(self) -> bool:
        return self.status == 401


class CalendarApi:
    """Tests replace this class with a fake that records calls."""

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None, timeout: float = 15.0) -> None:
        self._http = httpx.AsyncClient(timeout=timeout, transport=transport)

    async def _call(
        self, method: str, url: str, token: str, body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        try:
            response = await self._http.request(
                method, url, json=body, params=params, headers={"authorization": f"Bearer {token}"}
            )
        except httpx.HTTPError as exc:
            raise CalendarApiError(0, "network") from exc
        if response.status_code >= 400:
            reason = ""
            try:
                errors = response.json().get("error", {}).get("errors", [])
                reason = str(errors[0].get("reason", "")) if errors else ""
            except (ValueError, AttributeError, IndexError):
                pass
            raise CalendarApiError(response.status_code, reason)
        if response.status_code == 204 or not response.content:
            return {}
        try:
            data = response.json()
        except ValueError as exc:
            raise CalendarApiError(502, "unreadable") from exc
        return data if isinstance(data, dict) else {}

    async def create_calendar(self, token: str, name: str) -> str:
        data = await self._call("POST", f"{API}/calendars", token, {"summary": name})
        calendar_id = data.get("id")
        if not isinstance(calendar_id, str) or not calendar_id:
            raise CalendarApiError(502, "no calendar id")
        return calendar_id

    async def create_event(self, token: str, calendar_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """Add an event and return Google's answer (it holds `id` and `htmlLink`). If `body` has an
        `id` of our own choosing and that id exists already, Google answers 409."""
        data = await self._call("POST", f"{API}/calendars/{_q(calendar_id)}/events", token, body)
        if not isinstance(data.get("id"), str) or not data["id"]:
            raise CalendarApiError(502, "no event id")
        return data

    async def insert_event(self, token: str, calendar_id: str, body: dict[str, Any]) -> str:
        return str((await self.create_event(token, calendar_id, body))["id"])

    async def get_event(self, token: str, calendar_id: str, event_id: str) -> dict[str, Any]:
        return await self._call("GET", f"{API}/calendars/{_q(calendar_id)}/events/{_q(event_id)}", token)

    async def list_events(
        self, token: str, calendar_id: str, time_min: str, time_max: str, limit: int = 50
    ) -> list[dict[str, Any]]:
        """Events that overlap [time_min, time_max) (RFC 3339 with an offset), in start order."""
        data = await self._call(
            "GET", f"{API}/calendars/{_q(calendar_id)}/events", token,
            params={
                "timeMin": time_min, "timeMax": time_max, "singleEvents": "true",
                "orderBy": "startTime", "maxResults": max(1, min(limit, 250)),
            },
        )
        items = data.get("items")
        return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []

    async def patch_event(
        self, token: str, calendar_id: str, event_id: str, body: dict[str, Any]
    ) -> dict[str, Any]:
        return await self._call(
            "PATCH", f"{API}/calendars/{_q(calendar_id)}/events/{_q(event_id)}", token, body
        )

    async def delete_event(self, token: str, calendar_id: str, event_id: str) -> None:
        await self._call("DELETE", f"{API}/calendars/{_q(calendar_id)}/events/{_q(event_id)}", token)

    async def delete_calendar(self, token: str, calendar_id: str) -> None:
        await self._call("DELETE", f"{API}/calendars/{_q(calendar_id)}", token)

    async def aclose(self) -> None:
        await self._http.aclose()


def _q(value: str) -> str:
    from urllib.parse import quote

    return quote(value, safe="")


# ==================================================================================================
# calendar/sync.py
#
# Which MindNest items to put on the student's Google Calendar, and what the events look like.
#
# Pure functions. The student approves every change before anything is sent; this module only
# works out what the changes would be. Event text comes from the student's own data in the
# database, never from the browser.
# ==================================================================================================

SOURCE_TYPES = ("exam", "assignment", "task", "event")
MAX_SYNC_ITEMS = 40
CALENDAR_NAME = "MindNest AI"

LABELS = {
    "en": {"exam": "Exam", "assignment": "Due", "task": "Study"},
    "hi": {"exam": "परीक्षा", "assignment": "जमा करना", "task": "अध्ययन"},
    "gu": {"exam": "પરીક્ષા", "assignment": "સબમિટ કરવું", "task": "અભ્યાસ"},
}

Action = Literal["create", "update", "delete"]


@dataclass(frozen=True)
class Candidate:
    source_type: str
    source_id: str
    day: date
    summary: str
    description: str = ""
    # Only the student's own events have a time of day; everything else is an all-day marker that
    # does not block time.
    start_time: str = ""
    minutes: int = 60
    timezone: str = "UTC"
    transparent: bool = True

    @property
    def key(self) -> tuple[str, str]:
        return (self.source_type, self.source_id)

    @property
    def fingerprint(self) -> str:
        parts: list[Any] = [self.summary, self.day.isoformat(), self.description]
        if self.source_type == "event":  # other kinds keep the fingerprints they already have
            parts += [self.start_time, self.minutes, self.timezone, self.transparent]
        raw = json.dumps(parts, ensure_ascii=False)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]

    @property
    def request_key(self) -> str:
        """Names this version of this item, so sending it twice never adds two events to Google."""
        return f"gcal:{self.source_type}:{self.source_id}:{self.fingerprint}"


@dataclass(frozen=True)
class Synced:
    day: date
    fingerprint: str
    event_id: str


@dataclass(frozen=True)
class Change:
    action: Action
    source_type: str
    source_id: str
    day: date
    summary: str
    event_id: str | None = None
    candidate: Candidate | None = None

    @property
    def key(self) -> tuple[str, str]:
        return (self.source_type, self.source_id)


def label(language: str, source_type: str) -> str:
    return LABELS.get(language, LABELS["en"])[source_type]


def summary_for(language: str, source_type: str, title: str, minutes: int | None = None) -> str:
    text = f"{label(language, source_type)}: {title.strip()}"
    if minutes:
        text += f" ({minutes} min)"
    return text[:200]


def event_body(candidate: Candidate, link: str) -> dict[str, Any]:
    """The Google Calendar event for one item: an all-day event that does not block time."""
    return google_body(event_in(candidate, link))


def event_in(candidate: Candidate, link: str) -> EventIn:
    """The same event in MindNest's own shape, which is what the calendar server is sent."""
    description = candidate.description.strip()
    description = f"{description}\n\n{link}" if description else link
    return EventIn(
        summary=candidate.summary, description=description[:2000], day=candidate.day,
        start_time=candidate.start_time, minutes=candidate.minutes, timezone=candidate.timezone,
        transparent=candidate.transparent, source_type=candidate.source_type, source_id=candidate.source_id,
    )


def diff(
    candidates: Iterable[Candidate], synced: Mapping[tuple[str, str], Synced], today: date
) -> list[Change]:
    """What would change on the calendar.

    A candidate that was never sent is a create; one that was sent but now reads differently is an
    update; one that was sent and is no longer wanted (deleted, finished, skipped) is a delete.
    Events for days already past are left alone.
    """
    changes: list[Change] = []
    wanted: set[tuple[str, str]] = set()
    for candidate in candidates:
        wanted.add(candidate.key)
        sent = synced.get(candidate.key)
        if sent is None:
            changes.append(Change("create", *candidate.key, candidate.day, candidate.summary, None, candidate))
        elif sent.fingerprint != candidate.fingerprint:
            changes.append(
                Change("update", *candidate.key, candidate.day, candidate.summary, sent.event_id, candidate)
            )
    for key, sent in synced.items():
        if key not in wanted and sent.day >= today:
            changes.append(Change("delete", *key, sent.day, "", sent.event_id, None))
    changes.sort(key=lambda c: (c.day, c.source_type, c.source_id))
    return changes


# ==================================================================================================
# calendar/mcp_server/server.py
#
# The calendar MCP server: the one place MindNest talks to Google Calendar.
#
# Why a separate server: the chat agents (and the Calendar page) never see a Google token. They ask
# this server, over the Model Context Protocol, to do one thing, and prove the student wants it with
# a short-lived token made for exactly that call (see mindnest.calendar.mcp_token). The server then reads
# the student's saved Google permission from the database (row-level security limited to that
# student), gets a fresh access token from Google, and makes the Google Calendar call itself.
#
# Google's permission is `calendar.app.created`: MindNest's own calendar named "MindNest AI", and
# nothing else in the student's Google Calendar.
#
# Every tool answers with a JSON object: {"ok": true, ...} or {"ok": false, "error": "<code>"}.
# ==================================================================================================

logger_calendar_mcp = logging.getLogger("mindnest.calendar_mcp")

type SessionFactory = async_sessionmaker[AsyncSession]
CONCURRENCY = 4
MAX_RANGE_DAYS = 93


class Problem(Exception):
    """Something the caller should hear about, as a stable code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def event_id_for(user_id: str, request_key: str) -> str:
    """The Google event id for a request. Google accepts our own ids made of the characters
    0-9 and a-v; a SHA-1 in hex fits. The same request therefore always names the same event, so
    asking twice never adds two."""
    return hashlib.sha1(f"{user_id}:{request_key}".encode()).hexdigest()  # noqa: S324 (an id, not security)


class CalendarService:
    """The tools' logic. Kept apart from the MCP wiring so it can be tested directly."""

    def __init__(
        self, settings: Settings, factory: SessionFactory, google: GoogleClient, calendar: CalendarApi,
        replay: ReplayGuard | None = None,
    ) -> None:
        self.settings = settings
        self.factory = factory
        self.google = google
        self.calendar = calendar
        self.replay = replay or ReplayGuard()

    # --- who is asking ------------------------------------------------------------------------
    def authorize(self, authorization: str | None, tool: str, args: dict[str, Any]) -> UUID:
        scheme, _, token = (authorization or "").partition(" ")
        if scheme.lower() != "bearer":
            raise Problem("forbidden")
        try:
            claims = verify(self.settings.secret_key, token.strip())
            check_call(claims, tool, args)
            self.replay.use(claims)
            return UUID(claims.user_id)
        except (TokenError, ValueError) as exc:
            logger_calendar_mcp.warning("calendar call refused: %s", getattr(exc, "code", "bad_user"))
            raise Problem("forbidden") from exc

    # --- the student's saved Google permission -----------------------------------------------
    async def _link(self, user_id: UUID) -> dict[str, Any]:
        async with user_session(self.factory, user_id) as session:
            row = (
                await session.execute(
                    text("SELECT refresh_token_enc, calendar_id, needs_reconnect FROM google_calendar_links")
                )
            ).mappings().first()
        if row is None:
            raise Problem("gcal_not_connected")
        if row["needs_reconnect"]:
            raise Problem("gcal_reconnect")
        return dict(row)

    async def _needs_reconnect(self, user_id: UUID) -> None:
        async with user_session(self.factory, user_id) as session:
            await session.execute(text("UPDATE google_calendar_links SET needs_reconnect = true"))

    async def _access_token(self, user_id: UUID, link: dict[str, Any]) -> str:
        try:
            refresh = decrypt(self.settings.secret_key, link["refresh_token_enc"])
        except VaultError:
            await self._needs_reconnect(user_id)
            raise Problem("gcal_reconnect") from None
        try:
            access = str((await self.google.refresh(refresh)).get("access_token") or "")
        except GoogleError as exc:
            if exc.permanent:  # Google itself refused: the student has to connect again
                await self._needs_reconnect(user_id)
                raise Problem("gcal_reconnect") from None
            raise Problem("google_unavailable") from None
        if not access:
            raise Problem("google_unavailable")
        return access

    async def _session(self, user_id: UUID, need_calendar: bool = True) -> tuple[str, str]:
        link = await self._link(user_id)
        calendar_id = str(link["calendar_id"] or "")
        if need_calendar and not calendar_id:
            raise Problem("gcal_not_connected")
        return await self._access_token(user_id, link), calendar_id

    async def _google(self, user_id: UUID, call: Callable[[], Awaitable[Any]]) -> Any:
        """Run one Google call, turning its failures into codes."""
        try:
            return await call()
        except CalendarApiError as exc:
            if exc.unauthorized:
                await self._needs_reconnect(user_id)
                raise Problem("gcal_reconnect") from None
            if exc.rate_limited:
                raise Problem("rate_limited") from None
            if exc.missing:
                raise Problem("not_found") from None
            if exc.status == 0:
                raise Problem("google_unavailable") from None
            raise Problem(f"google_{exc.status}") from None

    # --- tools --------------------------------------------------------------------------------
    async def status(self, user_id: UUID) -> dict[str, Any]:
        async with user_session(self.factory, user_id) as session:
            row = (
                await session.execute(text("SELECT calendar_id, needs_reconnect FROM google_calendar_links"))
            ).mappings().first()
        if row is None:
            return {"ok": True, "connected": False, "needs_reconnect": False, "has_calendar": False}
        return {"ok": True, "connected": True, "needs_reconnect": bool(row["needs_reconnect"]),
                "has_calendar": bool(row["calendar_id"])}

    async def ensure_calendar(self, user_id: UUID) -> dict[str, Any]:
        """Make MindNest's own calendar in the student's Google Calendar, once."""
        link = await self._link(user_id)
        if link["calendar_id"]:
            return {"ok": True, "calendar_id": link["calendar_id"], "created": False}
        access = await self._access_token(user_id, link)
        calendar_id = await self._google(user_id, lambda: self.calendar.create_calendar(access, CALENDAR_NAME))
        async with user_session(self.factory, user_id) as session:
            await session.execute(
                text("UPDATE google_calendar_links SET calendar_id = :c"), {"c": calendar_id}
            )
        return {"ok": True, "calendar_id": calendar_id, "created": True}

    async def list_events(self, user_id: UUID, start: str, end: str, timezone: str, limit: int) -> dict[str, Any]:
        try:
            first, last, zone = date.fromisoformat(start), date.fromisoformat(end), ZoneInfo(timezone)
        except (ValueError, ZoneInfoNotFoundError):
            raise Problem("invalid_request") from None
        if last < first or (last - first).days > MAX_RANGE_DAYS:
            raise Problem("invalid_request")
        access, calendar_id = await self._session(user_id)
        time_min = datetime.combine(first, dt_time.min, tzinfo=zone).isoformat()
        time_max = datetime.combine(last + timedelta(days=1), dt_time.min, tzinfo=zone).isoformat()
        raw = await self._google(
            user_id, lambda: self.calendar.list_events(access, calendar_id, time_min, time_max, limit)
        )
        events = [read_event(e) for e in raw if e.get("status") != "cancelled"]
        return {"ok": True, "events": events}

    async def get_event(self, user_id: UUID, event_id: str) -> dict[str, Any]:
        access, calendar_id = await self._session(user_id)
        raw = await self._google(user_id, lambda: self.calendar.get_event(access, calendar_id, event_id))
        if raw.get("status") == "cancelled":
            raise Problem("not_found")
        return {"ok": True, "event": read_event(raw)}

    async def create_event(self, user_id: UUID, request_key: str, event: EventIn) -> dict[str, Any]:
        access, calendar_id = await self._session(user_id)
        return await self._create(user_id, access, calendar_id, request_key, event)

    async def _create(
        self, user_id: UUID, access: str, calendar_id: str, request_key: str, event: EventIn
    ) -> dict[str, Any]:
        body = google_body(event)
        if request_key:
            body["id"] = event_id_for(str(user_id), request_key)
        try:
            raw = await self.calendar.create_event(access, calendar_id, body)
            return {"ok": True, "event": read_event(raw), "already_existed": False}
        except CalendarApiError as exc:
            if not (exc.duplicate and request_key):
                return await self._fail(user_id, exc)
        # The same request was already made: return that event instead of adding a second one.
        existing = await self._google(
            user_id, lambda: self.calendar.get_event(access, calendar_id, body["id"])
        )
        if existing.get("status") != "cancelled":
            return {"ok": True, "event": read_event(existing), "already_existed": True}
        # The student deleted it in Google since; Google keeps a deleted event's id, so add it
        # again without one.
        del body["id"]
        raw = await self._google(user_id, lambda: self.calendar.create_event(access, calendar_id, body))
        return {"ok": True, "event": read_event(raw), "already_existed": False}

    async def _fail(self, user_id: UUID, exc: CalendarApiError) -> dict[str, Any]:
        """Re-raise a Google failure as a Problem (it knows the codes)."""
        async def boom() -> None:
            raise exc

        await self._google(user_id, boom)
        raise AssertionError("unreachable")  # pragma: no cover

    async def update_event(self, user_id: UUID, event_id: str, event: EventIn) -> dict[str, Any]:
        access, calendar_id = await self._session(user_id)
        raw = await self._google(
            user_id, lambda: self.calendar.patch_event(access, calendar_id, event_id, google_body(event))
        )
        return {"ok": True, "event": read_event(raw) if raw else {"id": event_id}}

    async def delete_event(self, user_id: UUID, event_id: str) -> dict[str, Any]:
        access, calendar_id = await self._session(user_id)
        try:
            await self._google(user_id, lambda: self.calendar.delete_event(access, calendar_id, event_id))
        except Problem as problem:
            if problem.code != "not_found":
                raise
            return {"ok": True, "event_id": event_id, "already_gone": True}
        return {"ok": True, "event_id": event_id, "already_gone": False}

    async def apply_changes(self, user_id: UUID, ops: list[Op]) -> dict[str, Any]:
        """A batch of approved changes. One failure does not stop the others; a lost permission
        stops the whole batch (every call would fail the same way)."""
        if len(ops) > MAX_SYNC_ITEMS:
            raise Problem("invalid_request")
        access, calendar_id = await self._session(user_id)
        gate = asyncio.Semaphore(CONCURRENCY)
        results: list[dict[str, Any]] = [{} for _ in ops]

        async def one(index: int, op: Op) -> None:
            async with gate:
                try:
                    results[index] = {"index": index, **await self._apply(user_id, access, calendar_id, op)}
                except Problem as problem:
                    results[index] = {"index": index, "ok": False, "error": problem.code}

        await asyncio.gather(*(one(i, op) for i, op in enumerate(ops)))
        return {"ok": True, "results": results}

    async def _apply(self, user_id: UUID, access: str, calendar_id: str, op: Op) -> dict[str, Any]:
        if op.action == "delete":
            if not op.event_id:
                raise Problem("invalid_request")
            try:
                await self._google(user_id, lambda: self.calendar.delete_event(access, calendar_id, op.event_id))
            except Problem as problem:
                if problem.code != "not_found":  # already gone is fine
                    raise
            return {"ok": True, "event_id": None}
        if op.event is None:
            raise Problem("invalid_request")
        body = google_body(op.event)
        if op.action == "update" and op.event_id:
            try:
                await self._google(
                    user_id, lambda: self.calendar.patch_event(access, calendar_id, op.event_id, body)
                )
                return {"ok": True, "event_id": op.event_id}
            except Problem as problem:
                if problem.code != "not_found" or not op.recreate_missing:
                    raise
        if op.request_key:
            # Named by its key, so a retry after a timeout finds the event Google already made.
            done = await self._create(user_id, access, calendar_id, op.request_key, op.event)
            return {"ok": True, "event_id": str(done["event"]["id"])}
        raw = await self._google(user_id, lambda: self.calendar.create_event(access, calendar_id, body))
        return {"ok": True, "event_id": str(raw["id"])}

    async def remove_calendar(self, user_id: UUID) -> dict[str, Any]:
        """Delete MindNest's calendar (and so every event on it) from the student's Google Calendar."""
        link = await self._link(user_id)
        if not link["calendar_id"]:
            return {"ok": True, "removed": False}
        access = await self._access_token(user_id, link)
        try:
            await self._google(user_id, lambda: self.calendar.delete_calendar(access, str(link["calendar_id"])))
        except Problem as problem:
            if problem.code != "not_found":
                raise
        async with user_session(self.factory, user_id) as session:
            await session.execute(text("UPDATE google_calendar_links SET calendar_id = NULL"))
        return {"ok": True, "removed": True}


# --------------------------------------------------------------------------------------- MCP


def build_mcp(service: CalendarService) -> FastMCP:
    # This server is reached by the API over an internal network and every request must carry a
    # signed, single-use token, so browser-oriented host checking is switched off (it would only
    # reject the service's own hostname inside Docker).
    mcp = FastMCP(
        "MindNest Calendar",
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )

    def header(ctx: Context) -> str | None:  # type: ignore[type-arg]
        request = ctx.request_context.request
        return None if request is None else request.headers.get("authorization")

    async def run(
        ctx: Context, tool: str, args: dict[str, Any],  # type: ignore[type-arg]
        work: Callable[[UUID], Awaitable[dict[str, Any]]],
    ) -> dict[str, Any]:
        try:
            user_id = service.authorize(header(ctx), tool, args)
            result = await work(user_id)
        except Problem as problem:
            return {"ok": False, "error": problem.code}
        except Exception:
            logger_calendar_mcp.exception("calendar tool %s failed", tool)
            return {"ok": False, "error": "internal"}
        logger_calendar_mcp.info("calendar tool %s ok", tool)
        return result

    @mcp.tool(description="Is Google Calendar connected for this student?")
    async def calendar_status(ctx: Context) -> dict[str, Any]:  # type: ignore[type-arg]
        return await run(ctx, "calendar_status", {}, service.status)

    @mcp.tool(description="Create MindNest's own calendar in the student's Google Calendar if it does not exist yet.")
    async def ensure_calendar(ctx: Context) -> dict[str, Any]:  # type: ignore[type-arg]
        return await run(ctx, "ensure_calendar", {}, service.ensure_calendar)

    @mcp.tool(description="List events on MindNest's calendar between two days (YYYY-MM-DD), in the student's time zone.")
    async def list_events(
        start: str, end: str, timezone: str, limit: int, ctx: Context  # type: ignore[type-arg]
    ) -> dict[str, Any]:
        args = {"start": start, "end": end, "timezone": timezone, "limit": limit}
        return await run(ctx, "list_events", args, lambda u: service.list_events(u, start, end, timezone, limit))

    @mcp.tool(description="Read one event on MindNest's calendar.")
    async def get_event(event_id: str, ctx: Context) -> dict[str, Any]:  # type: ignore[type-arg]
        return await run(ctx, "get_event", {"event_id": event_id}, lambda u: service.get_event(u, event_id))

    @mcp.tool(description="Add an event to MindNest's calendar. The same request_key never adds two events.")
    async def create_event(request_key: str, event: EventIn, ctx: Context) -> dict[str, Any]:  # type: ignore[type-arg]
        args = {"request_key": request_key, "event": event.model_dump(mode="json")}
        return await run(ctx, "create_event", args, lambda u: service.create_event(u, request_key, event))

    @mcp.tool(description="Change an event on MindNest's calendar.")
    async def update_event(event_id: str, event: EventIn, ctx: Context) -> dict[str, Any]:  # type: ignore[type-arg]
        args = {"event_id": event_id, "event": event.model_dump(mode="json")}
        return await run(ctx, "update_event", args, lambda u: service.update_event(u, event_id, event))

    @mcp.tool(description="Remove an event from MindNest's calendar.")
    async def delete_event(event_id: str, ctx: Context) -> dict[str, Any]:  # type: ignore[type-arg]
        return await run(ctx, "delete_event", {"event_id": event_id}, lambda u: service.delete_event(u, event_id))

    @mcp.tool(description="Apply a batch of approved changes (create, update, delete) to MindNest's calendar.")
    async def apply_changes(ops: list[Op], ctx: Context) -> dict[str, Any]:  # type: ignore[type-arg]
        args = {"ops": [op.model_dump(mode="json") for op in ops]}
        return await run(ctx, "apply_changes", args, lambda u: service.apply_changes(u, ops))

    @mcp.tool(description="Delete MindNest's calendar from the student's Google Calendar, with all its events.")
    async def remove_calendar(ctx: Context) -> dict[str, Any]:  # type: ignore[type-arg]
        return await run(ctx, "remove_calendar", {}, service.remove_calendar)

    return mcp


class GuardedApp:
    """The MCP app behind a gate: no request without a valid, unexpired token reaches it
    (`/health` excepted). Which tool and arguments a token is for is checked inside each tool."""

    def __init__(self, inner: ASGIApp, secret_key: str) -> None:
        self.inner = inner
        self.secret_key = secret_key

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.inner(scope, receive, send)
            return
        if scope["path"] == "/health":
            await PlainTextResponse("ok")(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        scheme, _, token = headers.get("authorization", "").partition(" ")
        try:
            if scheme.lower() != "bearer":
                raise TokenError("missing_token")
            verify(self.secret_key, token.strip())
        except TokenError as exc:
            response = JSONResponse({"error": exc.code}, status_code=401, headers={"WWW-Authenticate": "Bearer"})
            await response(scope, receive, send)
            return
        await self.inner(scope, receive, send)


def create_app(service: CalendarService) -> ASGIApp:
    return GuardedApp(build_mcp(service).streamable_http_app(), service.settings.secret_key)


# ==================================================================================================
# calendar/mcp_server/__main__.py
#
# Run the calendar MCP server:  python -m agentic.mcp
# ==================================================================================================

PORT = 8765


async def main() -> None:
    settings = get_settings()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    engine = make_engine(settings.database_url)
    google = GoogleClient(settings.google_client_id, settings.google_client_secret)
    calendar = CalendarApi()
    service = CalendarService(settings, make_session_factory(engine), google, calendar)
    server = uvicorn.Server(uvicorn.Config(create_app(service), host="0.0.0.0", port=PORT, log_level="info"))  # noqa: S104
    try:
        await server.serve()
    finally:
        await google.aclose()
        await calendar.aclose()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
