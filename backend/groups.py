"""backend.groups: merged from 3 files of the old `mindnest` package.

Sections below keep the original file names in their banners."""

import re
import secrets
import asyncio
import io
import logging
from collections.abc import Iterable
from datetime import datetime, timedelta, UTC, date
from typing import Literal, Annotated, Any
from urllib.parse import quote
from uuid import UUID, uuid4
from fastapi import APIRouter, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, StringConstraints, Field
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from rag.ingest import ALLOWED_TYPES, extension_of, looks_like
from backend.deps import AuthUser, LimiterDep, QueueDep, StorageDep, UserDbDep, client_ip
from backend.core import AppError, local_zone


# ==================================================================================================
# groups/logic.py
#
# Rules for study groups: join codes and limits. Pure functions, no database.
# ==================================================================================================

# No 0/O/1/I/L, so a code read aloud or from a screenshot is hard to get wrong.
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 10

MAX_GROUPS_PER_USER = 10
MAX_MEMBERS = 500
MAX_ITEMS = 500
# Different students who report a file before it is hidden until the group owner decides.
HIDE_AT_REPORTS = 3

REPORT_REASONS = ("copyright", "inappropriate", "wrong_content", "other")

_SEPARATORS = re.compile(r"[\s\-_.]+")


def new_join_code() -> str:
    """A random code: about 50 bits, so guessing one is not realistic even with many tries."""
    return "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))


def normalize_code(raw: str) -> str | None:
    """What a student typed, as a stored code, or None if it cannot be a code.

    Spaces and dashes are ignored and case does not matter, so "abcde-fgh23" and "ABCDEFGH23" match.
    """
    cleaned = _SEPARATORS.sub("", raw or "").upper()
    if len(cleaned) != CODE_LENGTH or any(ch not in ALPHABET for ch in cleaned):
        return None
    return cleaned


def display_code(code: str) -> str:
    """ABCDE-FGH23 style, for reading and sharing."""
    return f"{code[: CODE_LENGTH // 2]}-{code[CODE_LENGTH // 2 :]}"


# ------------------------------------------------------------------ roles and what each may do

ROLES = ("owner", "admin", "member")
INVITE_ROLES = ("admin", "member")


def is_admin(role: str | None) -> bool:
    """Owners and admins run the group: invite, remove members, hide or restore files, and
    moderate notes, discussions and sessions."""
    return role in ("owner", "admin")


def can_remove_member(actor: str | None, target: str | None) -> bool:
    """An owner removes admins and members, an admin removes members; nobody removes the owner."""
    if actor == "owner":
        return target in ("admin", "member")
    if actor == "admin":
        return target == "member"
    return False


def can_set_role(actor: str | None, target: str | None, new_role: str) -> bool:
    """Only the owner makes someone an admin or takes it back, and the owner's own role is fixed."""
    return actor == "owner" and target in ("admin", "member") and new_role in INVITE_ROLES


def can_change(role: str | None, is_author: bool) -> bool:
    """Edit or delete a note, post or session: its author, or a group admin."""
    return is_author or is_admin(role)


# ------------------------------------------------------------------ invitations

INVITE_DAYS = 14
MAX_PENDING_INVITES = 50
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,189}\.[^@\s.]{2,}$")


def normalize_email(raw: str) -> str | None:
    """An email address as it is compared (lower case), or None if it cannot be one."""
    cleaned = (raw or "").strip().lower()
    if len(cleaned) > 254 or not _EMAIL.match(cleaned):
        return None
    return cleaned


# ------------------------------------------------------------------ notes, discussions, sessions

MAX_NOTES = 300
MAX_THREADS = 300
MAX_POSTS_PER_THREAD = 500
MAX_SESSIONS = 200
MIN_SESSION_MINUTES, MAX_SESSION_MINUTES = 15, 720
RSVPS = ("going", "maybe", "declined")

SessionState = Literal["upcoming", "ongoing", "past", "cancelled"]


def session_state(starts_at: datetime, minutes: int, status: str, now: datetime) -> SessionState:
    """Where a study session is in time. A cancelled session stays cancelled whatever the clock says."""
    if status == "cancelled":
        return "cancelled"
    if now < starts_at:
        return "upcoming"
    if now < starts_at + timedelta(minutes=minutes):
        return "ongoing"
    return "past"


def rsvp_counts(responses: Iterable[str]) -> dict[str, int]:
    """How many said going, maybe and declined (all three keys always present)."""
    counts = dict.fromkeys(RSVPS, 0)
    for response in responses:
        if response in counts:
            counts[response] += 1
    return counts


def excerpt(text: str, limit: int = 160) -> str:
    """The start of a note or post, on one line, for lists."""
    flat = " ".join((text or "").split())
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


# ==================================================================================================
# groups/routes.py
#
# Study groups: a private library shared only among a college class or friends.
#
# A student joins with a code the group owner hands out. Files are copied into the group (so the
# original can change or go away), and a member can copy one into their own subject, where it goes
# through the usual ingestion like any upload. Row-level security (migration 0011) is what keeps a
# group's rows from anyone who is not a member; the checks here give clear errors on top of that.
# ==================================================================================================

router = APIRouter(tags=["groups"])
logger = logging.getLogger("mindnest.groups")

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=80)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]
Kind = Literal["material", "past_paper", "note", "assignment"]
Reason = Literal["copyright", "inappropriate", "wrong_content", "other"]
Rights = Literal["own_work", "permitted", "open_licence"]
Credit = Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)]


# ------------------------------------------------------------------------------ schemas


class GroupOut(BaseModel):
    id: UUID
    name: str
    description: str
    role: Literal["owner", "admin", "member"]
    member_count: int
    item_count: int
    # Only the owner sees (and hands out) the code.
    join_code: str | None
    created_at: datetime


class PersonOut(BaseModel):
    user_id: UUID
    display_name: str
    role: Literal["owner", "admin", "member"]
    joined_at: datetime
    is_me: bool


class GroupDetail(GroupOut):
    members: list[PersonOut]


class GroupIn(BaseModel):
    name: Name
    description: Description = ""


class GroupPatch(BaseModel):
    name: Name | None = None
    description: Description | None = None


class RoleIn(BaseModel):
    role: Literal["admin", "member"]


class JoinIn(BaseModel):
    code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]


class ItemOut(BaseModel):
    id: UUID
    filename: str
    kind: Kind
    mime_type: str | None
    size_bytes: int | None
    note: str
    status: Literal["active", "hidden"]
    shared_by_name: str
    mine: bool
    # Where it came from: the course it was filed under, who wrote it, which institution, and why
    # the sharer may pass it on.
    course_name: str | None = None
    author: str = ""
    institution: str = ""
    rights: Rights = "own_work"
    # What this member may do with it.
    can_remove: bool = False
    can_report: bool = False
    reported_by_me: bool
    # How many members reported it. Only the group owner is told.
    reports: int | None
    created_at: datetime


class ShareIn(BaseModel):
    material_id: UUID
    note: Note = ""
    author: Credit = ""
    institution: Credit = ""
    rights: Rights = "own_work"
    # The student confirms they may share this file (their own notes, or material they are allowed to pass on).
    confirm_rights: bool


class AddIn(BaseModel):
    subject_id: UUID


class AddedOut(BaseModel):
    material_id: UUID
    subject_id: UUID


class ReportIn(BaseModel):
    reason: Reason
    note: Note = ""


class ReportOut(BaseModel):
    hidden: bool


class ShareableOut(BaseModel):
    id: UUID
    filename: str
    kind: Kind
    size_bytes: int | None
    subject_name: str


# ------------------------------------------------------------------------------ helpers

_GROUP_SQL = """
  SELECT g.id, g.name, g.description, g.created_at,
         (SELECT m.role FROM group_members m WHERE m.group_id = g.id AND m.user_id = :me) AS role,
         (SELECT count(*) FROM group_members m WHERE m.group_id = g.id) AS member_count,
         (SELECT count(*) FROM shared_items s WHERE s.group_id = g.id AND s.status = 'active') AS item_count,
         CASE WHEN EXISTS (SELECT 1 FROM group_members m
                           WHERE m.group_id = g.id AND m.user_id = :me AND m.role = 'owner')
              THEN g.join_code END AS join_code
  FROM groups g
"""


def _group_out(row: dict) -> GroupOut:  # type: ignore[type-arg]
    return GroupOut(
        id=row["id"], name=row["name"], description=row["description"], role=row["role"],
        member_count=row["member_count"], item_count=row["item_count"],
        join_code=display_code(row["join_code"]) if row["join_code"] else None,
        created_at=row["created_at"],
    )


async def _group(session: AsyncSession, group_id: UUID, me: UUID) -> GroupOut:
    row = (
        (await session.execute(text(f"{_GROUP_SQL} WHERE g.id = :id"), {"id": group_id, "me": me}))
        .mappings()
        .first()
    )
    if row is None:
        raise AppError(404, "not_found", "Group not found.")
    return _group_out(dict(row))


async def _owner_group(session: AsyncSession, group_id: UUID, me: UUID) -> GroupOut:
    group = await _group(session, group_id, me)
    if group.role != "owner":
        raise AppError(403, "owner_only", "Only the group owner can do that.")
    return group


async def _admin_group(session: AsyncSession, group_id: UUID, me: UUID) -> GroupOut:
    group = await _group(session, group_id, me)
    if not is_admin(group.role):
        raise AppError(403, "admin_only", "Only a group owner or admin can do that.")
    return group


async def _people(session: AsyncSession, group_id: UUID, me: UUID) -> list[PersonOut]:
    rows = (
        (await session.execute(text("SELECT * FROM app_group_people(:g)"), {"g": group_id}))
        .mappings()
        .all()
    )
    return [
        PersonOut(
            user_id=r["user_id"], display_name=r["display_name"], role=r["role"],
            joined_at=r["joined_at"], is_me=r["user_id"] == me,
        )
        for r in rows
    ]


async def _forget_files(storage: StorageDep, keys: list[str]) -> None:
    for key in keys:
        try:
            await asyncio.to_thread(storage.delete, key)
        except Exception:
            logger.warning("could not delete stored file %s", key, exc_info=True)


def _disposition(filename: str) -> str:
    ascii_name = re.sub(r"[^A-Za-z0-9._ -]", "_", filename) or "file"
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"


# ------------------------------------------------------------------------------ groups


@router.get("/groups", response_model=list[GroupOut])
async def list_groups(user: AuthUser, db: UserDbDep) -> list[GroupOut]:
    async with db.session() as session:
        rows = (
            (await session.execute(text(f"{_GROUP_SQL} ORDER BY g.created_at DESC"), {"me": user.id}))
            .mappings()
            .all()
        )
    return [_group_out(dict(r)) for r in rows]


async def _my_group_count(session: AsyncSession) -> int:
    return int((await session.execute(text("SELECT count(*) FROM groups"))).scalar_one())


@router.post("/groups", status_code=201, response_model=GroupOut)
async def create_group(body: GroupIn, user: AuthUser, db: UserDbDep, limiter: LimiterDep) -> GroupOut:
    await limiter.check(f"group:create:{user.id}", 10, 3600)
    async with db.session() as session:
        if await _my_group_count(session) >= MAX_GROUPS_PER_USER:
            raise AppError(409, "too_many_groups", "You are in the most groups allowed.")
    for _ in range(5):
        try:
            async with db.session() as session:
                gid = (
                    await session.execute(
                        text("SELECT app_create_group(:n, :d, :c)"),
                        {"n": body.name, "d": body.description, "c": new_join_code()},
                    )
                ).scalar_one()
                return await _group(session, gid, user.id)
        except (IntegrityError, DBAPIError) as exc:
            if "groups_join_code_idx" not in str(exc):
                raise
    raise AppError(503, "try_again", "Could not make a group just now. Please try again.")


@router.post("/groups/join", response_model=GroupOut)
async def join_group(
    body: JoinIn, request: Request, user: AuthUser, db: UserDbDep, limiter: LimiterDep
) -> GroupOut:
    # Guessing codes is the only attack here, so both the student and the address are limited.
    await limiter.check(f"group:join:{user.id}", 10, 900)
    await limiter.check(f"group:join:ip:{client_ip(request)}", 40, 3600)
    code = normalize_code(body.code)
    if code is None:
        raise AppError(404, "group_not_found", "That code does not match a group.")
    async with db.session() as session:
        if await _my_group_count(session) >= MAX_GROUPS_PER_USER:
            raise AppError(409, "too_many_groups", "You are in the most groups allowed.")
    full = False
    async with db.session() as session:
        before = {r[0] for r in (await session.execute(text("SELECT group_id FROM group_members"))).all()}
        gid = (await session.execute(text("SELECT app_join_group(:c)"), {"c": code})).scalar_one()
        if gid is None:
            raise AppError(404, "group_not_found", "That code does not match a group.")
        members = (
            await session.execute(text("SELECT count(*) FROM group_members WHERE group_id = :g"), {"g": gid})
        ).scalar_one()
        if gid not in before and members > MAX_MEMBERS:
            await session.execute(
                text("DELETE FROM group_members WHERE group_id = :g AND user_id = :u"),
                {"g": gid, "u": user.id},
            )
            full = True
        else:
            group = await _group(session, gid, user.id)
    if full:
        raise AppError(409, "group_full", "That group is full.")
    return group


@router.get("/groups/{group_id}", response_model=GroupDetail)
async def get_group(group_id: UUID, user: AuthUser, db: UserDbDep) -> GroupDetail:
    async with db.session() as session:
        group = await _group(session, group_id, user.id)
        members = await _people(session, group_id, user.id)
    return GroupDetail(**group.model_dump(), members=members)


@router.patch("/groups/{group_id}", response_model=GroupOut)
async def update_group(group_id: UUID, body: GroupPatch, user: AuthUser, db: UserDbDep) -> GroupOut:
    changes = body.model_dump(exclude_unset=True)
    if "name" in changes and changes["name"] is None:
        raise AppError(422, "validation_error", "A group needs a name.")
    async with db.session() as session:
        await _owner_group(session, group_id, user.id)
        if changes:
            sets = ", ".join(f"{column} = :{column}" for column in changes)
            await session.execute(text(f"UPDATE groups SET {sets} WHERE id = :id"), {**changes, "id": group_id})
        return await _group(session, group_id, user.id)


@router.post("/groups/{group_id}/code", response_model=GroupOut)
async def new_code(group_id: UUID, user: AuthUser, db: UserDbDep, limiter: LimiterDep) -> GroupOut:
    """Retire the old code and make a new one (for example after it was shared too widely)."""
    await limiter.check(f"group:code:{user.id}", 20, 3600)
    for _ in range(5):
        try:
            async with db.session() as session:
                await _owner_group(session, group_id, user.id)
                await session.execute(
                    text("UPDATE groups SET join_code = :c WHERE id = :id"),
                    {"c": new_join_code(), "id": group_id},
                )
                return await _group(session, group_id, user.id)
        except IntegrityError:
            continue
    raise AppError(503, "try_again", "Could not make a new code just now. Please try again.")


@router.delete("/groups/{group_id}", status_code=204)
async def delete_group(group_id: UUID, user: AuthUser, db: UserDbDep, storage: StorageDep) -> Response:
    async with db.session() as session:
        await _owner_group(session, group_id, user.id)
        keys = [
            r[0]
            for r in (
                await session.execute(
                    text("SELECT storage_key FROM shared_items WHERE group_id = :g"), {"g": group_id}
                )
            ).all()
        ]
        await session.execute(text("DELETE FROM groups WHERE id = :id"), {"id": group_id})
    await _forget_files(storage, keys)
    return Response(status_code=204)


async def _leave(session: AsyncSession, group_id: UUID, member_id: UUID) -> list[str]:
    """Remove a member and everything they shared here. Returns the stored files to delete."""
    keys = [
        r[0]
        for r in (
            await session.execute(
                text("DELETE FROM shared_items WHERE group_id = :g AND shared_by = :u RETURNING storage_key"),
                {"g": group_id, "u": member_id},
            )
        ).all()
    ]
    await session.execute(
        text("DELETE FROM group_members WHERE group_id = :g AND user_id = :u"), {"g": group_id, "u": member_id}
    )
    return keys


@router.post("/groups/{group_id}/leave", status_code=204)
async def leave_group(group_id: UUID, user: AuthUser, db: UserDbDep, storage: StorageDep) -> Response:
    async with db.session() as session:
        group = await _group(session, group_id, user.id)
        if group.role == "owner":
            raise AppError(409, "owner_cannot_leave", "The owner can delete the group instead of leaving it.")
        keys = await _leave(session, group_id, user.id)
    await _forget_files(storage, keys)
    return Response(status_code=204)


@router.delete("/groups/{group_id}/members/{member_id}", status_code=204)
async def remove_member(
    group_id: UUID, member_id: UUID, user: AuthUser, db: UserDbDep, storage: StorageDep
) -> Response:
    """An owner removes admins and members; an admin removes members. Their files go with them."""
    async with db.session() as session:
        group = await _group(session, group_id, user.id)
        if member_id == user.id:
            raise AppError(409, "owner_cannot_leave", "Use Leave to leave a group; the owner can delete it instead.")
        target = next((p for p in await _people(session, group_id, user.id) if p.user_id == member_id), None)
        if target is None:
            raise AppError(404, "not_found", "Member not found.")
        if not can_remove_member(group.role, target.role):
            raise AppError(403, "not_allowed", "You cannot remove this member.")
        keys = await _leave(session, group_id, member_id)
    await _forget_files(storage, keys)
    return Response(status_code=204)


@router.patch("/groups/{group_id}/members/{member_id}", response_model=PersonOut)
async def set_member_role(group_id: UUID, member_id: UUID, body: RoleIn, user: AuthUser, db: UserDbDep) -> PersonOut:
    """The owner makes a member an admin, or an admin an ordinary member again."""
    async with db.session() as session:
        group = await _group(session, group_id, user.id)
        target = next((p for p in await _people(session, group_id, user.id) if p.user_id == member_id), None)
        if target is None:
            raise AppError(404, "not_found", "Member not found.")
        if not can_set_role(group.role, target.role, body.role):
            raise AppError(403, "owner_only", "Only the group owner can change roles, and not the owner's own.")
        await session.execute(
            text("SELECT app_set_member_role(:g, :u, :r)"), {"g": group_id, "u": member_id, "r": body.role}
        )
        changed = next(p for p in await _people(session, group_id, user.id) if p.user_id == member_id)
    return changed


# ------------------------------------------------------------------------------ the library

_ITEM_SQL = """
  SELECT s.id, s.filename, s.kind, s.mime_type, s.size_bytes, s.note, s.status, s.created_at,
         s.shared_by, s.course_name, s.author, s.institution, s.rights,
         EXISTS (SELECT 1 FROM shared_item_reports r WHERE r.item_id = s.id AND r.reporter_id = :me) AS reported_by_me,
         (SELECT count(*) FROM shared_item_reports r WHERE r.item_id = s.id) AS report_count
  FROM shared_items s
"""


def _items_out(rows: list, names: dict[UUID, str], me: UUID, moderator: bool) -> list[ItemOut]:  # type: ignore[type-arg]
    return [
        ItemOut(
            id=r["id"], filename=r["filename"], kind=r["kind"], mime_type=r["mime_type"],
            size_bytes=r["size_bytes"], note=r["note"], status=r["status"],
            shared_by_name=names.get(r["shared_by"], ""), mine=r["shared_by"] == me,
            course_name=r["course_name"], author=r["author"], institution=r["institution"], rights=r["rights"],
            can_remove=r["shared_by"] == me or moderator,
            can_report=r["shared_by"] != me and not r["reported_by_me"],
            reported_by_me=r["reported_by_me"],
            reports=int(r["report_count"]) if moderator else None, created_at=r["created_at"],
        )
        for r in rows
    ]


@router.get("/shareable-materials", response_model=list[ShareableOut])
async def shareable(_user: AuthUser, db: UserDbDep) -> list[ShareableOut]:
    """The student's own files they could put in a group."""
    async with db.session() as session:
        rows = (
            (
                await session.execute(
                    text(
                        "SELECT m.id, m.filename, m.kind, m.size_bytes, s.name AS subject_name "
                        "FROM materials m JOIN subjects s ON s.id = m.subject_id "
                        "WHERE m.deleted_at IS NULL ORDER BY s.name, m.filename LIMIT 300"
                    )
                )
            )
            .mappings()
            .all()
        )
    return [ShareableOut(**r) for r in rows]


@router.get("/groups/{group_id}/items", response_model=list[ItemOut])
async def list_items(group_id: UUID, user: AuthUser, db: UserDbDep) -> list[ItemOut]:
    async with db.session() as session:
        group = await _group(session, group_id, user.id)
        rows = (
            (
                await session.execute(
                    text(f"{_ITEM_SQL} WHERE s.group_id = :g ORDER BY s.created_at DESC LIMIT 500"),
                    {"g": group_id, "me": user.id},
                )
            )
            .mappings()
            .all()
        )
        names = {p.user_id: p.display_name for p in await _people(session, group_id, user.id)}
    return _items_out(list(rows), names, user.id, is_admin(group.role))


async def _item(session: AsyncSession, group_id: UUID, item_id: UUID):  # type: ignore[no-untyped-def]
    row = (
        (
            await session.execute(
                text(
                    "SELECT id, group_id, shared_by, filename, kind, mime_type, storage_key, status "
                    "FROM shared_items WHERE id = :i AND group_id = :g"
                ),
                {"i": item_id, "g": group_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise AppError(404, "not_found", "That file is not in this group.")
    return row


@router.post("/groups/{group_id}/items", status_code=201, response_model=ItemOut)
async def share_item(
    group_id: UUID, body: ShareIn, user: AuthUser, db: UserDbDep, storage: StorageDep, limiter: LimiterDep
) -> ItemOut:
    if not body.confirm_rights:
        raise AppError(422, "rights_required", "Confirm that you may share this file.")
    await limiter.check(f"group:share:{user.id}", 30, 3600)
    async with db.session() as session:
        group = await _group(session, group_id, user.id)
        total = (
            await session.execute(text("SELECT count(*) FROM shared_items WHERE group_id = :g"), {"g": group_id})
        ).scalar_one()
        if total >= MAX_ITEMS:
            raise AppError(409, "group_library_full", "This group's library is full.")
        material = (
            (
                await session.execute(
                    text(
                        "SELECT m.filename, m.kind, m.mime_type, m.size_bytes, m.storage_key, s.name AS course_name "
                        "FROM materials m LEFT JOIN subjects s ON s.id = m.subject_id "
                        "WHERE m.id = :id AND m.deleted_at IS NULL"
                    ),
                    {"id": body.material_id},
                )
            )
            .mappings()
            .first()
        )
        if material is None:
            raise AppError(404, "not_found", "Material not found.")
        twin = (
            await session.execute(
                text(
                    "SELECT 1 FROM shared_items WHERE group_id = :g AND shared_by = :u "
                    "AND filename = :f AND size_bytes IS NOT DISTINCT FROM :s"
                ),
                {"g": group_id, "u": user.id, "f": material["filename"], "s": material["size_bytes"]},
            )
        ).scalar_one_or_none()
        if twin is not None:
            raise AppError(409, "already_shared", "You already shared this file here.")

    extension = extension_of(material["filename"])
    if extension not in ALLOWED_TYPES:
        raise AppError(415, "unsupported_type", "This file type is not supported.")
    try:
        data = await asyncio.to_thread(storage.get_bytes, material["storage_key"])
    except Exception as exc:
        raise AppError(404, "not_found", "The file is no longer stored.") from exc
    if not looks_like(extension, data[:4096]):
        raise AppError(415, "unsupported_type", "This file does not match its type.")

    item_id = uuid4()
    key = f"shared/{group_id}/{item_id}.{extension}"
    await asyncio.to_thread(storage.put, key, io.BytesIO(data), ALLOWED_TYPES[extension])
    try:
        async with db.session() as session:
            await session.execute(
                text(
                    "INSERT INTO shared_items (id, group_id, shared_by, filename, kind, mime_type, "
                    "size_bytes, storage_key, note, course_name, author, institution, rights) "
                    "VALUES (:id, :g, :u, :f, :k, :m, :s, :key, :n, :c, :a, :i, :r)"
                ),
                {
                    "id": item_id, "g": group_id, "u": user.id, "f": material["filename"],
                    "k": material["kind"], "m": ALLOWED_TYPES[extension], "s": len(data), "key": key,
                    "n": body.note, "c": material["course_name"], "a": body.author,
                    "i": body.institution, "r": body.rights,
                },
            )
            rows = (
                (await session.execute(text(f"{_ITEM_SQL} WHERE s.id = :id"), {"id": item_id, "me": user.id}))
                .mappings()
                .all()
            )
    except Exception:
        await _forget_files(storage, [key])
        raise
    return _items_out(list(rows), {user.id: user.display_name}, user.id, is_admin(group.role))[0]


@router.get("/groups/{group_id}/items/{item_id}/download")
async def download_item(
    group_id: UUID, item_id: UUID, _user: AuthUser, db: UserDbDep, storage: StorageDep
) -> StreamingResponse:
    async with db.session() as session:
        row = await _item(session, group_id, item_id)
    return StreamingResponse(
        storage.iter_bytes(row["storage_key"]),
        media_type=row["mime_type"] or "application/octet-stream",
        headers={"Content-Disposition": _disposition(row["filename"]), "X-Content-Type-Options": "nosniff"},
    )


@router.post("/groups/{group_id}/items/{item_id}/add", status_code=201, response_model=AddedOut)
async def add_to_subject(
    group_id: UUID, item_id: UUID, body: AddIn, user: AuthUser, db: UserDbDep, storage: StorageDep,
    queue: QueueDep, limiter: LimiterDep,
) -> AddedOut:
    """Copy a shared file into one of the student's own subjects. It is then read like any upload."""
    await limiter.check(f"group:add:{user.id}", 60, 3600)
    async with db.session() as session:
        item = await _item(session, group_id, item_id)
        if item["status"] != "active" and item["shared_by"] != user.id:
            raise AppError(404, "not_found", "That file is not in this group.")
        subject = (
            await session.execute(text("SELECT 1 FROM subjects WHERE id = :id"), {"id": body.subject_id})
        ).scalar_one_or_none()
        if subject is None:
            raise AppError(404, "not_found", "Subject not found.")
    extension = extension_of(item["filename"])
    if extension not in ALLOWED_TYPES:
        raise AppError(415, "unsupported_type", "This file type is not supported.")
    try:
        data = await asyncio.to_thread(storage.get_bytes, item["storage_key"])
    except Exception as exc:
        raise AppError(404, "not_found", "The file is no longer stored.") from exc
    if not looks_like(extension, data[:4096]):
        raise AppError(415, "unsupported_type", "This file does not match its type.")

    material_id = uuid4()
    key = f"materials/{user.id}/{material_id}.{extension}"
    await asyncio.to_thread(storage.put, key, io.BytesIO(data), ALLOWED_TYPES[extension])
    try:
        async with db.session() as session:
            await session.execute(
                text(
                    "INSERT INTO materials (id, subject_id, owner_id, kind, filename, mime_type, "
                    "size_bytes, storage_key) VALUES (:id, :subject, :owner, :kind, :filename, "
                    ":mime, :size, :key)"
                ),
                {
                    "id": material_id, "subject": body.subject_id, "owner": user.id, "kind": item["kind"],
                    "filename": item["filename"], "mime": ALLOWED_TYPES[extension], "size": len(data), "key": key,
                },
            )
    except Exception:
        await _forget_files(storage, [key])
        raise
    try:
        await queue.enqueue_ingestion(material_id, user.id)
    except Exception:
        logger.warning("Could not enqueue ingestion for %s", material_id, exc_info=True)
    return AddedOut(material_id=material_id, subject_id=body.subject_id)


@router.delete("/groups/{group_id}/items/{item_id}", status_code=204)
async def remove_item(
    group_id: UUID, item_id: UUID, user: AuthUser, db: UserDbDep, storage: StorageDep
) -> Response:
    async with db.session() as session:
        await _group(session, group_id, user.id)
        key = (
            await session.execute(
                text("DELETE FROM shared_items WHERE id = :i AND group_id = :g RETURNING storage_key"),
                {"i": item_id, "g": group_id},
            )
        ).scalar_one_or_none()
    if key is None:
        raise AppError(404, "not_found", "That file is not in this group.")
    await _forget_files(storage, [key])
    return Response(status_code=204)


@router.post("/groups/{group_id}/items/{item_id}/report", response_model=ReportOut)
async def report_item(
    group_id: UUID, item_id: UUID, body: ReportIn, user: AuthUser, db: UserDbDep, limiter: LimiterDep
) -> ReportOut:
    await limiter.check(f"group:report:{user.id}", 30, 3600)
    async with db.session() as session:
        item = await _item(session, group_id, item_id)
        if item["shared_by"] == user.id:
            raise AppError(409, "own_item", "You cannot report your own file.")
        result = (
            (
                await session.execute(
                    text("SELECT * FROM app_report_item(:i, :r, :n, :h)"),
                    {"i": item_id, "r": body.reason, "n": body.note, "h": HIDE_AT_REPORTS},
                )
            )
            .mappings()
            .first()
        )
    if result is None:
        raise AppError(404, "not_found", "That file is not in this group.")
    return ReportOut(hidden=bool(result["hidden"]))


@router.post("/groups/{group_id}/items/{item_id}/restore", response_model=ReportOut)
async def restore_item(group_id: UUID, item_id: UUID, user: AuthUser, db: UserDbDep) -> ReportOut:
    """An owner or admin decides a hidden file is fine: it shows again and the reports are cleared."""
    async with db.session() as session:
        await _admin_group(session, group_id, user.id)
        await _item(session, group_id, item_id)
        await session.execute(
            text("UPDATE shared_items SET status = 'active' WHERE id = :i AND group_id = :g"),
            {"i": item_id, "g": group_id},
        )
        await session.execute(text("DELETE FROM shared_item_reports WHERE item_id = :i"), {"i": item_id})
    return ReportOut(hidden=False)


# ==================================================================================================
# groups/routes_collab.py
#
# What a study group does together besides sharing files: invitations, shared notes, discussions
# and study sessions.
#
# Everything here belongs to one group and is visible only to its members (row-level security,
# migration 0023). Members write; the author changes their own work; owners and admins can also
# remove anything, pin notes and discussions, and lock a discussion. Invitations go to an email
# address and are answered by whoever signs in with that address.
# ==================================================================================================

router_collab = APIRouter(tags=["groups"])

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
NoteBody = Annotated[str, StringConstraints(strip_whitespace=True, max_length=20000)]
PostBody = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]
Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]
Place = Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]
Role = Literal["admin", "member"]
Response_ = Literal["going", "maybe", "declined"]


async def _names(session: AsyncSession, group_id: UUID, me: UUID) -> dict[UUID, str]:
    return {p.user_id: p.display_name for p in await _people(session, group_id, me)}


# ================================================================================ invitations


class InviteIn(BaseModel):
    email: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=254)]
    role: Role = "member"


class InvitationOut(BaseModel):
    id: UUID
    email: str
    role: Role
    invited_by_name: str | None
    created_at: datetime
    expires_at: datetime


class MyInvitationOut(BaseModel):
    id: UUID
    group_id: UUID
    group_name: str
    group_description: str
    role: Role
    invited_by_name: str
    created_at: datetime
    expires_at: datetime


_INVITE_SQL = (
    "SELECT id, email, role, invited_by, created_at, expires_at FROM group_invitations "
    "WHERE status = 'pending' AND expires_at > now()"
)


def _invitation_out(row: Any, names: dict[UUID, str]) -> InvitationOut:
    return InvitationOut(
        id=row["id"], email=row["email"], role=row["role"], invited_by_name=names.get(row["invited_by"]),
        created_at=row["created_at"], expires_at=row["expires_at"],
    )


@router_collab.get("/groups/{group_id}/invitations", response_model=list[InvitationOut])
async def list_invitations(group_id: UUID, user: AuthUser, db: UserDbDep) -> list[InvitationOut]:
    async with db.session() as session:
        await _admin_group(session, group_id, user.id)
        rows = (
            (await session.execute(text(f"{_INVITE_SQL} AND group_id = :g ORDER BY created_at DESC"), {"g": group_id}))
            .mappings()
            .all()
        )
        names = await _names(session, group_id, user.id)
    return [_invitation_out(r, names) for r in rows]


@router_collab.post("/groups/{group_id}/invitations", status_code=201, response_model=InvitationOut)
async def invite(group_id: UUID, body: InviteIn, user: AuthUser, db: UserDbDep, limiter: LimiterDep) -> InvitationOut:
    """Invite someone by email. They see the invitation when they sign in with that address."""
    await limiter.check(f"group:invite:{user.id}", 30, 3600)
    email = normalize_email(body.email)
    if email is None:
        raise AppError(422, "invalid_email", "That does not look like an email address.")
    if email == user.email.lower():
        raise AppError(409, "already_member", "You are already in this group.")
    async with db.session() as session:
        group = await _admin_group(session, group_id, user.id)
        if body.role == "admin" and group.role != "owner":
            raise AppError(403, "owner_only", "Only the group owner can invite an admin.")
        if (
            await session.execute(
                text("SELECT app_email_in_group(:g, :e)"), {"g": group_id, "e": email}
            )
        ).scalar_one():
            raise AppError(409, "already_member", "That person is already in this group.")
        # An invitation that ran out no longer stands in the way of a new one.
        await session.execute(
            text(
                "UPDATE group_invitations SET status = 'revoked', responded_at = now() WHERE group_id = :g "
                "AND lower(email) = :e AND status = 'pending' AND expires_at <= now()"
            ),
            {"g": group_id, "e": email},
        )
        pending = (
            await session.execute(
                text("SELECT count(*) FROM group_invitations WHERE group_id = :g AND status = 'pending' AND expires_at > now()"),
                {"g": group_id},
            )
        ).scalar_one()
        if pending >= MAX_PENDING_INVITES:
            raise AppError(409, "too_many_invitations", "This group has too many open invitations.")
        try:
            row = (
                (
                    await session.execute(
                        text(
                            "INSERT INTO group_invitations (group_id, invited_by, email, role) "
                            "VALUES (:g, :u, :e, :r) RETURNING id, email, role, invited_by, created_at, expires_at"
                        ),
                        {"g": group_id, "u": user.id, "e": email, "r": body.role},
                    )
                )
                .mappings()
                .one()
            )
        except IntegrityError:
            raise AppError(409, "already_invited", "That address already has an open invitation.") from None
        names = await _names(session, group_id, user.id)
    return _invitation_out(row, names)


@router_collab.delete("/groups/{group_id}/invitations/{invitation_id}", status_code=204)
async def revoke_invitation(group_id: UUID, invitation_id: UUID, user: AuthUser, db: UserDbDep) -> Response:
    async with db.session() as session:
        await _admin_group(session, group_id, user.id)
        result = await session.execute(
            text(
                "UPDATE group_invitations SET status = 'revoked', responded_at = now() "
                "WHERE id = :i AND group_id = :g AND status = 'pending'"
            ),
            {"i": invitation_id, "g": group_id},
        )
        if result.rowcount == 0:  # type: ignore[attr-defined]
            raise AppError(404, "not_found", "Invitation not found.")
    return Response(status_code=204)


@router_collab.get("/group-invitations", response_model=list[MyInvitationOut])
async def my_invitations(_user: AuthUser, db: UserDbDep) -> list[MyInvitationOut]:
    async with db.session() as session:
        rows = (await session.execute(text("SELECT * FROM app_my_invitations()"))).mappings().all()
    return [MyInvitationOut(**dict(r)) for r in rows]


@router_collab.post("/group-invitations/{invitation_id}/accept", response_model=GroupOut)
async def accept_invitation(invitation_id: UUID, user: AuthUser, db: UserDbDep) -> GroupOut:
    async with db.session() as session:
        if int((await session.execute(text("SELECT count(*) FROM groups"))).scalar_one()) >= MAX_GROUPS_PER_USER:
            raise AppError(409, "too_many_groups", "You are in the most groups allowed.")
        group_id = (
            await session.execute(text("SELECT app_answer_invitation(:i, true)"), {"i": invitation_id})
        ).scalar_one()
        if group_id is None:
            raise AppError(404, "invitation_not_found", "That invitation is no longer open.")
        members = (
            await session.execute(text("SELECT count(*) FROM group_members WHERE group_id = :g"), {"g": group_id})
        ).scalar_one()
        if members > MAX_MEMBERS:
            await session.execute(
                text("DELETE FROM group_members WHERE group_id = :g AND user_id = :u"), {"g": group_id, "u": user.id}
            )
            raise AppError(409, "group_full", "That group is full.")
        return await _group(session, group_id, user.id)


@router_collab.post("/group-invitations/{invitation_id}/decline", status_code=204)
async def decline_invitation(invitation_id: UUID, _user: AuthUser, db: UserDbDep) -> Response:
    async with db.session() as session:
        group_id = (
            await session.execute(text("SELECT app_answer_invitation(:i, false)"), {"i": invitation_id})
        ).scalar_one()
        if group_id is None:
            raise AppError(404, "invitation_not_found", "That invitation is no longer open.")
    return Response(status_code=204)


# ================================================================================ notes


class NoteIn(BaseModel):
    title: Title
    body: NoteBody = ""


class NotePatch(BaseModel):
    title: Title | None = None
    body: NoteBody | None = None
    pinned: bool | None = None


class NoteSummary(BaseModel):
    id: UUID
    title: str
    excerpt: str
    pinned: bool
    author_id: UUID
    author_name: str | None  # None: the author has left the group
    mine: bool
    can_change: bool
    created_at: datetime
    updated_at: datetime


class NoteOut(NoteSummary):
    body: str


_NOTE_SQL = "SELECT id, title, body, pinned, author_id, created_at, updated_at FROM group_notes"


def _note_out(row: Any, names: dict[UUID, str], me: UUID, role: str) -> NoteOut:
    return NoteOut(
        id=row["id"], title=row["title"], body=row["body"], excerpt=excerpt(row["body"]), pinned=row["pinned"],
        author_id=row["author_id"], author_name=names.get(row["author_id"]), mine=row["author_id"] == me,
        can_change=can_change(role, row["author_id"] == me), created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


async def _note_row(session: AsyncSession, group_id: UUID, note_id: UUID) -> Any:
    row = (
        (await session.execute(text(f"{_NOTE_SQL} WHERE id = :i AND group_id = :g"), {"i": note_id, "g": group_id}))
        .mappings()
        .first()
    )
    if row is None:
        raise AppError(404, "not_found", "Note not found.")
    return row


@router_collab.get("/groups/{group_id}/notes", response_model=list[NoteSummary])
async def list_notes(group_id: UUID, user: AuthUser, db: UserDbDep) -> list[NoteSummary]:
    async with db.session() as session:
        group = await _group(session, group_id, user.id)
        rows = (
            (
                await session.execute(
                    text(f"{_NOTE_SQL} WHERE group_id = :g ORDER BY pinned DESC, updated_at DESC LIMIT {MAX_NOTES}"),
                    {"g": group_id},
                )
            )
            .mappings()
            .all()
        )
        names = await _names(session, group_id, user.id)
    return [NoteSummary(**_note_out(r, names, user.id, group.role).model_dump(exclude={"body"})) for r in rows]


@router_collab.post("/groups/{group_id}/notes", status_code=201, response_model=NoteOut)
async def create_note(group_id: UUID, body: NoteIn, user: AuthUser, db: UserDbDep, limiter: LimiterDep) -> NoteOut:
    await limiter.check(f"group:note:{user.id}", 60, 3600)
    async with db.session() as session:
        group = await _group(session, group_id, user.id)
        count = (
            await session.execute(text("SELECT count(*) FROM group_notes WHERE group_id = :g"), {"g": group_id})
        ).scalar_one()
        if count >= MAX_NOTES:
            raise AppError(409, "group_notes_full", "This group has the most notes allowed.")
        note_id = (
            await session.execute(
                text("INSERT INTO group_notes (group_id, author_id, title, body) VALUES (:g, :u, :t, :b) RETURNING id"),
                {"g": group_id, "u": user.id, "t": body.title, "b": body.body},
            )
        ).scalar_one()
        return _note_out(await _note_row(session, group_id, note_id), await _names(session, group_id, user.id), user.id, group.role)


@router_collab.get("/groups/{group_id}/notes/{note_id}", response_model=NoteOut)
async def get_note(group_id: UUID, note_id: UUID, user: AuthUser, db: UserDbDep) -> NoteOut:
    async with db.session() as session:
        group = await _group(session, group_id, user.id)
        row = await _note_row(session, group_id, note_id)
        names = await _names(session, group_id, user.id)
    return _note_out(row, names, user.id, group.role)


@router_collab.patch("/groups/{group_id}/notes/{note_id}", response_model=NoteOut)
async def update_note(group_id: UUID, note_id: UUID, body: NotePatch, user: AuthUser, db: UserDbDep) -> NoteOut:
    sent = body.model_fields_set
    for name in ("title", "body", "pinned"):
        if name in sent and getattr(body, name) is None:
            raise AppError(422, "validation_error", f"{name} cannot be empty.")
    async with db.session() as session:
        group = await _group(session, group_id, user.id)
        row = await _note_row(session, group_id, note_id)
        mine = row["author_id"] == user.id
        if ({"title", "body"} & sent) and not mine:
            raise AppError(403, "not_author", "Only the author can change what a note says.")
        if "pinned" in sent and not is_admin(group.role):
            raise AppError(403, "admin_only", "Only a group owner or admin can pin a note.")
        changes: dict[str, Any] = {name: getattr(body, name) for name in sent}
        if changes:
            sets = ", ".join(f"{name} = :{name}" for name in changes)
            touched = ", updated_at = now()" if ({"title", "body"} & sent) else ""
            await session.execute(
                text(f"UPDATE group_notes SET {sets}{touched} WHERE id = :id"), {**changes, "id": note_id}
            )
        row = await _note_row(session, group_id, note_id)
        names = await _names(session, group_id, user.id)
    return _note_out(row, names, user.id, group.role)


@router_collab.delete("/groups/{group_id}/notes/{note_id}", status_code=204)
async def delete_note(group_id: UUID, note_id: UUID, user: AuthUser, db: UserDbDep) -> Response:
    async with db.session() as session:
        group = await _group(session, group_id, user.id)
        row = await _note_row(session, group_id, note_id)
        if not can_change(group.role, row["author_id"] == user.id):
            raise AppError(403, "not_author", "Only the author or a group admin can delete a note.")
        await session.execute(text("DELETE FROM group_notes WHERE id = :i"), {"i": note_id})
    return Response(status_code=204)


# ================================================================================ discussions


class ThreadIn(BaseModel):
    title: Title
    body: Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)] = ""


class ThreadPatch(BaseModel):
    title: Title | None = None
    body: Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)] | None = None
    pinned: bool | None = None
    locked: bool | None = None


class PostIn(BaseModel):
    body: PostBody


class PostOut(BaseModel):
    id: UUID
    body: str
    author_id: UUID
    author_name: str | None
    mine: bool
    can_edit: bool
    can_delete: bool
    created_at: datetime
    edited_at: datetime | None


class ThreadSummary(BaseModel):
    id: UUID
    title: str
    excerpt: str
    pinned: bool
    locked: bool
    author_id: UUID
    author_name: str | None
    mine: bool
    reply_count: int
    created_at: datetime
    last_activity_at: datetime


class ThreadOut(ThreadSummary):
    body: str
    edited_at: datetime | None
    can_edit: bool
    can_delete: bool
    can_moderate: bool
    posts: list[PostOut]


_THREAD_SQL = """
  SELECT t.id, t.title, t.body, t.pinned, t.locked, t.author_id, t.created_at, t.edited_at, t.last_activity_at,
         (SELECT count(*) FROM group_posts p WHERE p.thread_id = t.id) AS reply_count
  FROM group_threads t
"""


def _thread_summary(row: Any, names: dict[UUID, str], me: UUID) -> ThreadSummary:
    return ThreadSummary(
        id=row["id"], title=row["title"], excerpt=excerpt(row["body"]), pinned=row["pinned"], locked=row["locked"],
        author_id=row["author_id"], author_name=names.get(row["author_id"]), mine=row["author_id"] == me,
        reply_count=int(row["reply_count"]), created_at=row["created_at"], last_activity_at=row["last_activity_at"],
    )


def _post_out(row: Any, names: dict[UUID, str], me: UUID, role: str) -> PostOut:
    mine = row["author_id"] == me
    return PostOut(
        id=row["id"], body=row["body"], author_id=row["author_id"], author_name=names.get(row["author_id"]),
        mine=mine, can_edit=mine, can_delete=can_change(role, mine), created_at=row["created_at"],
        edited_at=row["edited_at"],
    )


async def _thread_row(session: AsyncSession, group_id: UUID, thread_id: UUID) -> Any:
    row = (
        (await session.execute(text(f"{_THREAD_SQL} WHERE t.id = :i AND t.group_id = :g"), {"i": thread_id, "g": group_id}))
        .mappings()
        .first()
    )
    if row is None:
        raise AppError(404, "not_found", "Discussion not found.")
    return row


async def _thread_out(session: AsyncSession, group_id: UUID, thread_id: UUID, me: UUID, role: str) -> ThreadOut:
    row = await _thread_row(session, group_id, thread_id)
    posts = (
        (
            await session.execute(
                text(
                    "SELECT id, body, author_id, created_at, edited_at FROM group_posts "
                    "WHERE thread_id = :t ORDER BY created_at LIMIT 500"
                ),
                {"t": thread_id},
            )
        )
        .mappings()
        .all()
    )
    names = await _names(session, group_id, me)
    mine = row["author_id"] == me
    return ThreadOut(
        **_thread_summary(row, names, me).model_dump(), body=row["body"], edited_at=row["edited_at"],
        can_edit=mine, can_delete=can_change(role, mine), can_moderate=is_admin(role),
        posts=[_post_out(p, names, me, role) for p in posts],
    )


@router_collab.get("/groups/{group_id}/threads", response_model=list[ThreadSummary])
async def list_threads(group_id: UUID, user: AuthUser, db: UserDbDep) -> list[ThreadSummary]:
    async with db.session() as session:
        await _group(session, group_id, user.id)
        rows = (
            (
                await session.execute(
                    text(f"{_THREAD_SQL} WHERE t.group_id = :g ORDER BY t.pinned DESC, t.last_activity_at DESC LIMIT {MAX_THREADS}"),
                    {"g": group_id},
                )
            )
            .mappings()
            .all()
        )
        names = await _names(session, group_id, user.id)
    return [_thread_summary(r, names, user.id) for r in rows]


@router_collab.post("/groups/{group_id}/threads", status_code=201, response_model=ThreadOut)
async def create_thread(group_id: UUID, body: ThreadIn, user: AuthUser, db: UserDbDep, limiter: LimiterDep) -> ThreadOut:
    await limiter.check(f"group:thread:{user.id}", 40, 3600)
    async with db.session() as session:
        group = await _group(session, group_id, user.id)
        count = (
            await session.execute(text("SELECT count(*) FROM group_threads WHERE group_id = :g"), {"g": group_id})
        ).scalar_one()
        if count >= MAX_THREADS:
            raise AppError(409, "group_threads_full", "This group has the most discussions allowed.")
        thread_id = (
            await session.execute(
                text("INSERT INTO group_threads (group_id, author_id, title, body) VALUES (:g, :u, :t, :b) RETURNING id"),
                {"g": group_id, "u": user.id, "t": body.title, "b": body.body},
            )
        ).scalar_one()
        return await _thread_out(session, group_id, thread_id, user.id, group.role)


@router_collab.get("/groups/{group_id}/threads/{thread_id}", response_model=ThreadOut)
async def get_thread(group_id: UUID, thread_id: UUID, user: AuthUser, db: UserDbDep) -> ThreadOut:
    async with db.session() as session:
        group = await _group(session, group_id, user.id)
        return await _thread_out(session, group_id, thread_id, user.id, group.role)


@router_collab.patch("/groups/{group_id}/threads/{thread_id}", response_model=ThreadOut)
async def update_thread(group_id: UUID, thread_id: UUID, body: ThreadPatch, user: AuthUser, db: UserDbDep) -> ThreadOut:
    sent = body.model_fields_set
    for name in ("title", "body", "pinned", "locked"):
        if name in sent and getattr(body, name) is None:
            raise AppError(422, "validation_error", f"{name} cannot be empty.")
    async with db.session() as session:
        group = await _group(session, group_id, user.id)
        row = await _thread_row(session, group_id, thread_id)
        if ({"title", "body"} & sent) and row["author_id"] != user.id:
            raise AppError(403, "not_author", "Only the author can change what a discussion says.")
        if ({"pinned", "locked"} & sent) and not is_admin(group.role):
            raise AppError(403, "admin_only", "Only a group owner or admin can pin or lock a discussion.")
        changes: dict[str, Any] = {name: getattr(body, name) for name in sent}
        if changes:
            sets = ", ".join(f"{name} = :{name}" for name in changes)
            edited = ", edited_at = now()" if ({"title", "body"} & sent) else ""
            await session.execute(
                text(f"UPDATE group_threads SET {sets}{edited} WHERE id = :id"), {**changes, "id": thread_id}
            )
        return await _thread_out(session, group_id, thread_id, user.id, group.role)


@router_collab.delete("/groups/{group_id}/threads/{thread_id}", status_code=204)
async def delete_thread(group_id: UUID, thread_id: UUID, user: AuthUser, db: UserDbDep) -> Response:
    async with db.session() as session:
        group = await _group(session, group_id, user.id)
        row = await _thread_row(session, group_id, thread_id)
        if not can_change(group.role, row["author_id"] == user.id):
            raise AppError(403, "not_author", "Only the author or a group admin can delete a discussion.")
        await session.execute(text("DELETE FROM group_threads WHERE id = :i"), {"i": thread_id})
    return Response(status_code=204)


@router_collab.post("/groups/{group_id}/threads/{thread_id}/posts", status_code=201, response_model=PostOut)
async def reply(
    group_id: UUID, thread_id: UUID, body: PostIn, user: AuthUser, db: UserDbDep, limiter: LimiterDep
) -> PostOut:
    await limiter.check(f"group:post:{user.id}", 120, 3600)
    async with db.session() as session:
        group = await _group(session, group_id, user.id)
        thread = await _thread_row(session, group_id, thread_id)
        if thread["locked"] and not is_admin(group.role):
            raise AppError(409, "thread_locked", "This discussion is locked.")
        if int(thread["reply_count"]) >= MAX_POSTS_PER_THREAD:
            raise AppError(409, "thread_full", "This discussion has the most replies allowed.")
        post = (
            (
                await session.execute(
                    text(
                        "INSERT INTO group_posts (thread_id, group_id, author_id, body) VALUES (:t, :g, :u, :b) "
                        "RETURNING id, body, author_id, created_at, edited_at"
                    ),
                    {"t": thread_id, "g": group_id, "u": user.id, "b": body.body},
                )
            )
            .mappings()
            .one()
        )
        await session.execute(text("UPDATE group_threads SET last_activity_at = now() WHERE id = :i"), {"i": thread_id})
        names = await _names(session, group_id, user.id)
    return _post_out(post, names, user.id, group.role)


async def _post_row(session: AsyncSession, group_id: UUID, thread_id: UUID, post_id: UUID) -> Any:
    row = (
        (
            await session.execute(
                text(
                    "SELECT id, body, author_id, created_at, edited_at FROM group_posts "
                    "WHERE id = :p AND thread_id = :t AND group_id = :g"
                ),
                {"p": post_id, "t": thread_id, "g": group_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise AppError(404, "not_found", "Reply not found.")
    return row


@router_collab.patch("/groups/{group_id}/threads/{thread_id}/posts/{post_id}", response_model=PostOut)
async def edit_post(
    group_id: UUID, thread_id: UUID, post_id: UUID, body: PostIn, user: AuthUser, db: UserDbDep
) -> PostOut:
    async with db.session() as session:
        group = await _group(session, group_id, user.id)
        row = await _post_row(session, group_id, thread_id, post_id)
        if row["author_id"] != user.id:
            raise AppError(403, "not_author", "Only the author can change a reply.")
        await session.execute(
            text("UPDATE group_posts SET body = :b, edited_at = now() WHERE id = :i"), {"b": body.body, "i": post_id}
        )
        row = await _post_row(session, group_id, thread_id, post_id)
        names = await _names(session, group_id, user.id)
    return _post_out(row, names, user.id, group.role)


@router_collab.delete("/groups/{group_id}/threads/{thread_id}/posts/{post_id}", status_code=204)
async def delete_post(group_id: UUID, thread_id: UUID, post_id: UUID, user: AuthUser, db: UserDbDep) -> Response:
    async with db.session() as session:
        group = await _group(session, group_id, user.id)
        row = await _post_row(session, group_id, thread_id, post_id)
        if not can_change(group.role, row["author_id"] == user.id):
            raise AppError(403, "not_author", "Only the author or a group admin can delete a reply.")
        await session.execute(text("DELETE FROM group_posts WHERE id = :i"), {"i": post_id})
    return Response(status_code=204)


# ================================================================================ study sessions


class SessionIn(BaseModel):
    title: Title
    description: Short = ""
    starts_at: datetime
    minutes: int = Field(default=60, ge=MIN_SESSION_MINUTES, le=MAX_SESSION_MINUTES)
    location: Place = ""


class SessionPatch(BaseModel):
    title: Title | None = None
    description: Short | None = None
    starts_at: datetime | None = None
    minutes: int | None = Field(default=None, ge=MIN_SESSION_MINUTES, le=MAX_SESSION_MINUTES)
    location: Place | None = None
    status: Literal["scheduled", "cancelled"] | None = None


class RsvpIn(BaseModel):
    response: Response_


class AttendeeOut(BaseModel):
    user_id: UUID
    name: str
    response: Response_


class SessionOut(BaseModel):
    id: UUID
    title: str
    description: str
    starts_at: datetime
    minutes: int
    location: str
    status: Literal["scheduled", "cancelled"]
    state: Literal["upcoming", "ongoing", "past", "cancelled"]
    created_by: UUID
    created_by_name: str | None
    mine: bool
    can_change: bool
    going: int
    maybe: int
    declined: int
    my_response: Response_ | None
    attendees: list[AttendeeOut]


class CalendarAdded(BaseModel):
    event_id: UUID
    day: date
    start_time: str
    already: bool


_SESSION_SQL = """
  SELECT id, title, description, starts_at, minutes, location, status, created_by
  FROM group_sessions
"""


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise AppError(422, "validation_error", "Give the start time with its time zone.")
    return value.astimezone(UTC)


async def _session_outs(
    session: AsyncSession, group_id: UUID, rows: list[Any], me: UUID, role: str
) -> list[SessionOut]:
    names = await _names(session, group_id, me)
    ids = [r["id"] for r in rows]
    rsvps: dict[UUID, list[Any]] = {i: [] for i in ids}
    if ids:
        for r in (
            await session.execute(
                text(
                    "SELECT session_id, user_id, response FROM group_session_rsvps "
                    "WHERE session_id = ANY(:ids) ORDER BY updated_at"
                ),
                {"ids": ids},
            )
        ).mappings():
            rsvps[r["session_id"]].append(r)
    now = datetime.now(UTC)
    out: list[SessionOut] = []
    for r in rows:
        answers = rsvps[r["id"]]
        counts = rsvp_counts([a["response"] for a in answers])
        mine = r["created_by"] == me
        out.append(
            SessionOut(
                id=r["id"], title=r["title"], description=r["description"], starts_at=r["starts_at"],
                minutes=r["minutes"], location=r["location"], status=r["status"],
                state=session_state(r["starts_at"], r["minutes"], r["status"], now),
                created_by=r["created_by"], created_by_name=names.get(r["created_by"]), mine=mine,
                can_change=can_change(role, mine), going=counts["going"], maybe=counts["maybe"],
                declined=counts["declined"],
                my_response=next((a["response"] for a in answers if a["user_id"] == me), None),
                attendees=[
                    AttendeeOut(user_id=a["user_id"], name=names[a["user_id"]], response=a["response"])
                    for a in answers
                    if a["user_id"] in names
                ],
            )
        )
    return out


async def _session_row(session: AsyncSession, group_id: UUID, session_id: UUID) -> Any:
    row = (
        (await session.execute(text(f"{_SESSION_SQL} WHERE id = :i AND group_id = :g"), {"i": session_id, "g": group_id}))
        .mappings()
        .first()
    )
    if row is None:
        raise AppError(404, "not_found", "Study session not found.")
    return row


async def _one_session(session: AsyncSession, group_id: UUID, session_id: UUID, me: UUID, role: str) -> SessionOut:
    row = await _session_row(session, group_id, session_id)
    return (await _session_outs(session, group_id, [row], me, role))[0]


@router_collab.get("/groups/{group_id}/sessions", response_model=list[SessionOut])
async def list_sessions(group_id: UUID, user: AuthUser, db: UserDbDep) -> list[SessionOut]:
    async with db.session() as session:
        group = await _group(session, group_id, user.id)
        rows = (
            (
                await session.execute(
                    text(f"{_SESSION_SQL} WHERE group_id = :g ORDER BY starts_at LIMIT {MAX_SESSIONS}"), {"g": group_id}
                )
            )
            .mappings()
            .all()
        )
        return await _session_outs(session, group_id, list(rows), user.id, group.role)


@router_collab.post("/groups/{group_id}/sessions", status_code=201, response_model=SessionOut)
async def create_session(group_id: UUID, body: SessionIn, user: AuthUser, db: UserDbDep, limiter: LimiterDep) -> SessionOut:
    await limiter.check(f"group:session:{user.id}", 40, 3600)
    starts = _aware(body.starts_at)
    if starts < datetime.now(UTC) - timedelta(minutes=5):
        raise AppError(422, "session_in_past", "Choose a time that has not passed yet.")
    async with db.session() as session:
        group = await _group(session, group_id, user.id)
        count = (
            await session.execute(text("SELECT count(*) FROM group_sessions WHERE group_id = :g"), {"g": group_id})
        ).scalar_one()
        if count >= MAX_SESSIONS:
            raise AppError(409, "group_sessions_full", "This group has the most study sessions allowed.")
        twin = (
            await session.execute(
                text("SELECT 1 FROM group_sessions WHERE group_id = :g AND lower(title) = lower(:t) AND starts_at = :s"),
                {"g": group_id, "t": body.title, "s": starts},
            )
        ).first()
        if twin is not None:
            raise AppError(409, "session_duplicate", "This group already has a session with that name at that time.")
        session_id = (
            await session.execute(
                text(
                    "INSERT INTO group_sessions (group_id, created_by, title, description, starts_at, minutes, location) "
                    "VALUES (:g, :u, :t, :d, :s, :m, :l) RETURNING id"
                ),
                {"g": group_id, "u": user.id, "t": body.title, "d": body.description, "s": starts, "m": body.minutes, "l": body.location},
            )
        ).scalar_one()
        # Whoever sets it up is coming.
        await session.execute(
            text(
                "INSERT INTO group_session_rsvps (session_id, group_id, user_id, response) VALUES (:i, :g, :u, 'going')"
            ),
            {"i": session_id, "g": group_id, "u": user.id},
        )
        return await _one_session(session, group_id, session_id, user.id, group.role)


@router_collab.get("/groups/{group_id}/sessions/{session_id}", response_model=SessionOut)
async def get_session(group_id: UUID, session_id: UUID, user: AuthUser, db: UserDbDep) -> SessionOut:
    async with db.session() as session:
        group = await _group(session, group_id, user.id)
        return await _one_session(session, group_id, session_id, user.id, group.role)


@router_collab.patch("/groups/{group_id}/sessions/{session_id}", response_model=SessionOut)
async def update_session(
    group_id: UUID, session_id: UUID, body: SessionPatch, user: AuthUser, db: UserDbDep
) -> SessionOut:
    sent = body.model_fields_set
    for name in ("title", "description", "starts_at", "minutes", "location", "status"):
        if name in sent and getattr(body, name) is None:
            raise AppError(422, "validation_error", f"{name} cannot be empty.")
    changes: dict[str, Any] = {name: getattr(body, name) for name in sent}
    if "starts_at" in changes:
        changes["starts_at"] = _aware(changes["starts_at"])
        if changes["starts_at"] < datetime.now(UTC) - timedelta(minutes=5):
            raise AppError(422, "session_in_past", "Choose a time that has not passed yet.")
    async with db.session() as session:
        group = await _group(session, group_id, user.id)
        row = await _session_row(session, group_id, session_id)
        if not can_change(group.role, row["created_by"] == user.id):
            raise AppError(403, "not_author", "Only the person who set it up or a group admin can change a session.")
        if changes:
            title = changes.get("title", row["title"])
            starts = changes.get("starts_at", row["starts_at"])
            twin = (
                await session.execute(
                    text(
                        "SELECT 1 FROM group_sessions WHERE group_id = :g AND lower(title) = lower(:t) "
                        "AND starts_at = :s AND id <> :i"
                    ),
                    {"g": group_id, "t": title, "s": starts, "i": session_id},
                )
            ).first()
            if twin is not None:
                raise AppError(409, "session_duplicate", "This group already has a session with that name at that time.")
            sets = ", ".join(f"{name} = :{name}" for name in changes)
            await session.execute(
                text(f"UPDATE group_sessions SET {sets}, updated_at = now() WHERE id = :id"), {**changes, "id": session_id}
            )
        return await _one_session(session, group_id, session_id, user.id, group.role)


@router_collab.delete("/groups/{group_id}/sessions/{session_id}", status_code=204)
async def delete_session(group_id: UUID, session_id: UUID, user: AuthUser, db: UserDbDep) -> Response:
    async with db.session() as session:
        group = await _group(session, group_id, user.id)
        row = await _session_row(session, group_id, session_id)
        if not can_change(group.role, row["created_by"] == user.id):
            raise AppError(403, "not_author", "Only the person who set it up or a group admin can delete a session.")
        await session.execute(text("DELETE FROM group_sessions WHERE id = :i"), {"i": session_id})
    return Response(status_code=204)


@router_collab.put("/groups/{group_id}/sessions/{session_id}/rsvp", response_model=SessionOut)
async def rsvp(group_id: UUID, session_id: UUID, body: RsvpIn, user: AuthUser, db: UserDbDep) -> SessionOut:
    if body.response not in RSVPS:  # pragma: no cover (the type already says so)
        raise AppError(422, "validation_error", "Choose going, maybe or declined.")
    async with db.session() as session:
        group = await _group(session, group_id, user.id)
        row = await _session_row(session, group_id, session_id)
        if session_state(row["starts_at"], row["minutes"], row["status"], datetime.now(UTC)) in ("past", "cancelled"):
            raise AppError(409, "session_closed", "This session is over or cancelled.")
        await session.execute(
            text(
                "INSERT INTO group_session_rsvps (session_id, group_id, user_id, response) VALUES (:i, :g, :u, :r) "
                "ON CONFLICT (session_id, user_id) DO UPDATE SET response = :r, updated_at = now()"
            ),
            {"i": session_id, "g": group_id, "u": user.id, "r": body.response},
        )
        return await _one_session(session, group_id, session_id, user.id, group.role)


@router_collab.delete("/groups/{group_id}/sessions/{session_id}/rsvp", response_model=SessionOut)
async def clear_rsvp(group_id: UUID, session_id: UUID, user: AuthUser, db: UserDbDep) -> SessionOut:
    async with db.session() as session:
        group = await _group(session, group_id, user.id)
        await _session_row(session, group_id, session_id)
        await session.execute(
            text("DELETE FROM group_session_rsvps WHERE session_id = :i AND user_id = :u"),
            {"i": session_id, "u": user.id},
        )
        return await _one_session(session, group_id, session_id, user.id, group.role)


@router_collab.post("/groups/{group_id}/sessions/{session_id}/calendar", response_model=CalendarAdded)
async def add_to_my_calendar(group_id: UUID, session_id: UUID, user: AuthUser, db: UserDbDep) -> CalendarAdded:
    """Put this session on the student's own calendar, once: asking again returns the same event."""
    async with db.session() as session:
        group = await _group(session, group_id, user.id)
        row = await _session_row(session, group_id, session_id)
        local = row["starts_at"].astimezone(local_zone(user.timezone))
        title = f"{group.name}: {row['title']}"[:200]
        notes = "\n".join(part for part in (row["description"], row["location"]) if part)[:1000]
        key = f"gs-{session_id}"
        made = (
            await session.execute(
                text(
                    "INSERT INTO calendar_events (user_id, title, notes, day, start_time, minutes, request_key) "
                    "VALUES (:u, :t, :n, :d, :st, :m, :k) ON CONFLICT DO NOTHING RETURNING id"
                ),
                {
                    "u": user.id, "t": title, "n": notes, "d": local.date(), "st": local.strftime("%H:%M"),
                    "m": row["minutes"], "k": key,
                },
            )
        ).scalar_one_or_none()
        if made is not None:
            return CalendarAdded(event_id=made, day=local.date(), start_time=local.strftime("%H:%M"), already=False)
        existing = (
            (
                await session.execute(
                    text("SELECT id, day, start_time FROM calendar_events WHERE request_key = :k"), {"k": key}
                )
            )
            .mappings()
            .first()
        )
        if existing is None:  # the same title already sits at that time on the calendar
            raise AppError(409, "event_duplicate", "You already have an event with this name at this time.")
        return CalendarAdded(
            event_id=existing["id"], day=existing["day"], start_time=existing["start_time"], already=True
        )
