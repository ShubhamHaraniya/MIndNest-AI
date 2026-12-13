"""backend.subjects: merged from 4 files of the old `mindnest` package.

Sections below keep the original file names in their banners."""

import re
import asyncio
import base64
import binascii
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, Annotated
from datetime import datetime, UTC, date, timedelta
from uuid import UUID
from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from zoneinfo import ZoneInfo

from backend.deps import AuthUser, StorageDep, UserDbDep
from backend.core import AppError, local_today
from backend.dashboard import WEAK_BELOW, WEAK_MIN_ANSWERS
from backend.quizzes import CARD_DUE_SQL
from backend.assignments import _LIST_SQL, AssignmentOut, _out


# ==================================================================================================
# subjects/logic.py
#
# Rules for the My Subjects pages: course progress, list ordering, module ordering and the
# "recommended next" list. Pure functions, no database, so every number a student sees on those
# pages can be checked by a unit test.
#
# Progress is deliberately conservative. It is a blend of three measured things, and a course with
# nothing measured beyond "files were uploaded" has no progress at all (None, shown as "Not
# measured") instead of a flattering 100%.
# ==================================================================================================

# ----------------------------------------------------------------------------- course progress

# Weights of the three signals. They are used as given when all three exist; when a signal has no
# data yet its weight is shared out among the others in proportion.
WEIGHT_MATERIALS = 0.3  # files that finished being read, out of every file in the course
WEIGHT_QUIZZES = 0.5  # points scored over points available across completed quiz attempts
WEIGHT_TASKS = 0.2  # study tasks done, out of tasks done plus tasks that were planned up to today

MAX_MODULE_NAME = 80
MAX_TOPIC_NAME = 80
MAX_TOPICS_PER_MODULE = 40


@dataclass(frozen=True)
class ProgressInputs:
    documents: int = 0
    documents_ready: int = 0
    quiz_attempts: int = 0
    quiz_accuracy: float | None = None  # 0..1
    tasks_total: int = 0  # done + planned up to today and still open
    tasks_done: int = 0


PartKey = Literal["materials", "quizzes", "tasks"]


@dataclass(frozen=True)
class ProgressPart:
    key: PartKey
    value: float | None  # 0..1, None = no data yet
    weight: float  # the weight as used (after sharing out the missing signals)


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


def progress_parts(inputs: ProgressInputs) -> list[ProgressPart]:
    """The three signals with the weight each one carries for this course."""
    materials = _clamp(inputs.documents_ready / inputs.documents) if inputs.documents > 0 else None
    quizzes = (
        _clamp(inputs.quiz_accuracy)
        if inputs.quiz_attempts > 0 and inputs.quiz_accuracy is not None
        else None
    )
    tasks = _clamp(inputs.tasks_done / inputs.tasks_total) if inputs.tasks_total > 0 else None
    raw: tuple[tuple[PartKey, float | None, float], ...] = (
        ("materials", materials, WEIGHT_MATERIALS),
        ("quizzes", quizzes, WEIGHT_QUIZZES),
        ("tasks", tasks, WEIGHT_TASKS),
    )
    present = sum(weight for _, value, weight in raw if value is not None)
    parts: list[ProgressPart] = []
    for key, value, weight in raw:
        used = weight / present if value is not None and present > 0 else 0.0
        parts.append(ProgressPart(key=key, value=value, weight=round(used, 4)))
    return parts


def course_progress_logic(inputs: ProgressInputs) -> float | None:
    """0..1, or None when nothing but uploads exists.

    At least one learning signal (a completed quiz or a study task) is required: files that were
    merely read by the system say nothing about what the student has learned."""
    parts = {part.key: part for part in progress_parts(inputs)}
    if parts["quizzes"].value is None and parts["tasks"].value is None:
        return None
    total = sum(part.value * part.weight for part in parts.values() if part.value is not None)
    return round(_clamp(total), 4)


# ------------------------------------------------------------------------------ list ordering

SortKey = Literal["name", "recent", "progress", "semester"]
SORT_KEYS: tuple[str, ...] = ("name", "recent", "progress", "semester")
DEFAULT_DESCENDING: dict[str, bool] = {
    "name": False,
    "recent": True,
    "progress": True,
    "semester": False,
}


def natural_key(text: str) -> list[tuple[int, int | str]]:
    """"Unit 2" before "Unit 10", case-insensitive. Digits compare as numbers."""
    return [
        (0, int(part)) if part.isdigit() else (1, part.casefold())
        for part in re.split(r"(\d+)", text)
        if part != ""
    ]


class CourseSortable(Protocol):
    @property
    def name(self) -> str: ...
    @property
    def semester(self) -> str | None: ...
    @property
    def last_activity_at(self) -> object | None: ...
    @property
    def progress(self) -> float | None: ...


def _progress_of(row: CourseSortable) -> Any:
    return row.progress


def _semester_of(row: CourseSortable) -> Any:
    return row.semester or None


def _activity_of(row: CourseSortable) -> Any:
    return row.last_activity_at


def sort_courses[C: CourseSortable](rows: Sequence[C], sort: str = "recent", descending: bool | None = None) -> list[C]:
    """Order courses for the list. Courses with no value for the sorted column (no progress, no
    semester, no activity) always come last, whichever way the column runs. Ties break on name."""
    if sort not in SORT_KEYS:
        raise ValueError(f"unknown sort {sort!r}")
    reverse = DEFAULT_DESCENDING[sort] if descending is None else descending

    by_name = sorted(rows, key=lambda r: natural_key(r.name))  # stable base order for ties
    if sort == "name":
        return sorted(by_name, key=lambda r: natural_key(r.name), reverse=reverse)

    getter: Callable[[C], Any]
    if sort == "progress":
        getter = _progress_of
    elif sort == "semester":
        getter = _semester_of
    else:
        getter = _activity_of

    have = [r for r in by_name if getter(r) is not None]
    missing = [r for r in by_name if getter(r) is None]
    if sort == "semester":
        have = sorted(have, key=lambda r: natural_key(r.semester or ""), reverse=reverse)
    else:
        # sorted() is stable, and reverse=True keeps the original order of equal elements.
        have = sorted(have, key=getter, reverse=reverse)
    return have + missing


# ---------------------------------------------------------------------------------- modules


def clean_module_name(raw: str) -> str:
    """One spelling of a module/chapter label: spaces collapsed, 1..80 characters."""
    name = " ".join(raw.split())
    if not name:
        raise ValueError("A module needs a name.")
    if len(name) > MAX_MODULE_NAME:
        raise ValueError(f"A module name can be at most {MAX_MODULE_NAME} characters.")
    return name


def clean_optional_label(raw: str | None) -> str | None:
    if raw is None:
        return None
    label = " ".join(raw.split())
    if not label:
        return None
    if len(label) > MAX_MODULE_NAME:
        raise ValueError(f"A label can be at most {MAX_MODULE_NAME} characters.")
    return label


def name_key(name: str) -> str:
    """Names that differ only in case or spacing are the same module."""
    return " ".join(name.split()).casefold()


def clean_topics(raw: Sequence[str]) -> list[str]:
    """A module's topic list: tidy spacing, no blanks, no repeats (case-insensitive), in order."""
    seen: set[str] = set()
    topics: list[str] = []
    for item in raw:
        topic = " ".join(item.split())
        if not topic:
            continue
        if len(topic) > MAX_TOPIC_NAME:
            raise ValueError(f"A topic can be at most {MAX_TOPIC_NAME} characters.")
        key = topic.casefold()
        if key in seen:
            continue
        seen.add(key)
        topics.append(topic)
    if len(topics) > MAX_TOPICS_PER_MODULE:
        raise ValueError(f"A module can list at most {MAX_TOPICS_PER_MODULE} topics.")
    return topics


Direction = Literal["up", "down", "top", "bottom"]


def move_item(order: Sequence[str], item: str, direction: Direction) -> list[str]:
    """The order after moving one item. Moving past an end leaves the order unchanged."""
    items = list(order)
    if item not in items:
        raise ValueError("That item is not in the list.")
    index = items.index(item)
    target = {"up": index - 1, "down": index + 1, "top": 0, "bottom": len(items) - 1}[direction]
    target = max(0, min(len(items) - 1, target))
    items.insert(target, items.pop(index))
    return items


def check_reorder(current: Sequence[str], requested: Sequence[str]) -> None:
    """A new order must list every existing item exactly once, so nothing is lost or invented."""
    if len(set(requested)) != len(requested):
        raise ValueError("The new order lists an item twice.")
    if set(requested) != set(current):
        raise ValueError("The new order does not match the current list.")


def next_position(positions: Sequence[int]) -> int:
    return (max(positions) + 1) if positions else 0


# --------------------------------------------------------------------------- material coverage


@dataclass(frozen=True)
class Coverage:
    documents: int
    documents_ready: int
    documents_practised: int  # ready files that at least one marked quiz answer cites
    modules_total: int  # modules in the list plus module labels files carry
    modules_with_files: int
    modules_practised: int


def material_coverage(
    files: Sequence[tuple[str, str | None, str]],
    practised_filenames: set[str],
    listed_modules: Sequence[str] = (),
) -> Coverage:
    """How much of the course has been read and tried. `files` is (filename, module, status)."""
    ready = [f for f in files if f[2] == "ready"]
    practised_docs = [f for f in ready if f[0] in practised_filenames]
    names = {name_key(m): m for m in listed_modules}
    with_files: set[str] = set()
    practised: set[str] = set()
    for filename, module, _status in files:
        if module is None:
            continue
        key = name_key(module)
        names.setdefault(key, module)
        with_files.add(key)
        if filename in practised_filenames:
            practised.add(key)
    return Coverage(
        documents=len(files),
        documents_ready=len(ready),
        documents_practised=len(practised_docs),
        modules_total=len(names),
        modules_with_files=len(with_files),
        modules_practised=len(practised),
    )


Trend = Literal["improving", "steady", "declining"]
TREND_MIN_ATTEMPTS = 4
TREND_DELTA = 0.05


def accuracy_trend(percents: Sequence[float]) -> Trend | None:
    """Oldest-first attempt scores (0..1). Compares the average of the earlier half with the
    later half; fewer than four attempts is too little to call a direction (None)."""
    if len(percents) < TREND_MIN_ATTEMPTS:
        return None
    half = len(percents) // 2
    before = sum(percents[:half]) / half
    after = sum(percents[-half:]) / half
    if after - before >= TREND_DELTA:
        return "improving"
    if before - after >= TREND_DELTA:
        return "declining"
    return "steady"


def share(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole > 0 else None


# -------------------------------------------------------------------------- recommended next

RecKind = Literal[
    "deadline", "revision_due", "weak_topic", "retry_failed", "first_quiz", "upload_first"
]
DEADLINE_HORIZON_DAYS = 21
MAX_RECOMMENDATIONS = 6


@dataclass(frozen=True)
class WeakTopic:
    name: str
    accuracy: float  # 0..1
    answers: int
    material_id: str | None = None


@dataclass(frozen=True)
class Deadline:
    kind: Literal["exam", "assignment"]
    ref_id: str
    title: str
    days_left: int  # negative = overdue


@dataclass(frozen=True)
class Signals:
    weak_topics: Sequence[WeakTopic] = ()
    revision_due: int = 0
    deadlines: Sequence[Deadline] = ()
    failed_materials: int = 0
    ready_materials: int = 0
    materials: int = 0
    quiz_attempts: int = 0


@dataclass(frozen=True)
class Recommendation:
    kind: RecKind
    priority: int
    ref_id: str | None = None
    label: str | None = None
    params: dict[str, int | float | str] = field(default_factory=dict)


def _deadline_priority(deadline: Deadline) -> int | None:
    days = deadline.days_left
    if deadline.kind == "assignment" and days < 0:
        return 100  # overdue work comes first
    if days < 0:
        return None  # an exam that has passed is not a to-do
    if days > DEADLINE_HORIZON_DAYS:
        return None
    if days <= 3:
        return 92 - days
    if days <= 7:
        return 82 - (days - 3)
    return 62 - (days - 7)


def recommend_next(signals: Signals, limit: int = MAX_RECOMMENDATIONS) -> list[Recommendation]:
    """The few things worth doing next, highest priority first, each from a measured signal.

    Nothing is invented: with no signals the list is empty."""
    found: list[Recommendation] = []
    for deadline in signals.deadlines:
        priority = _deadline_priority(deadline)
        if priority is None:
            continue
        found.append(
            Recommendation(
                kind="deadline",
                priority=priority,
                ref_id=deadline.ref_id,
                label=deadline.title,
                params={"what": deadline.kind, "days": deadline.days_left},
            )
        )
    if signals.revision_due > 0:
        found.append(
            Recommendation(
                kind="revision_due",
                priority=70 + min(signals.revision_due, 30) // 3,
                params={"count": signals.revision_due},
            )
        )
    for topic in signals.weak_topics:
        found.append(
            Recommendation(
                kind="weak_topic",
                priority=int(round(85 - 40 * max(0.0, min(1.0, topic.accuracy)))),
                ref_id=topic.material_id,
                label=topic.name,
                params={"accuracy": round(topic.accuracy, 4), "answers": topic.answers},
            )
        )
    if signals.failed_materials > 0:
        found.append(
            Recommendation(
                kind="retry_failed", priority=45, params={"count": signals.failed_materials}
            )
        )
    if signals.ready_materials > 0 and signals.quiz_attempts == 0:
        found.append(Recommendation(kind="first_quiz", priority=50))
    if signals.materials == 0:
        found.append(Recommendation(kind="upload_first", priority=40))
    order = {"deadline": 0, "revision_due": 1, "weak_topic": 2, "retry_failed": 3,
             "first_quiz": 4, "upload_first": 5}
    found.sort(key=lambda r: (-r.priority, order[r.kind], r.label or ""))
    return found[: max(0, limit)]


# ==================================================================================================
# subjects/routes.py
#
# Subjects: the courses a student organises their materials under.
# ==================================================================================================

router = APIRouter(prefix="/subjects", tags=["subjects"])
logger = logging.getLogger("mindnest.subjects")

# Every query below runs inside db.session(), so row-level security limits it to the signed-in
# user's rows. The explicit owner checks that other apps add are deliberately not repeated here:
# a subject that belongs to someone else is simply not visible, and answers 404.

_SELECT = """
  SELECT s.id, s.name, s.course_code, s.semester, s.description, s.archived_at,
         s.created_at, s.updated_at,
         (SELECT count(*) FROM materials m
            WHERE m.subject_id = s.id AND m.deleted_at IS NULL) AS material_count
  FROM subjects s
"""


def _blank_to_none(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


class SubjectIn(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=120)]
    course_code: Annotated[str, Field(max_length=40)] | None = None
    semester: Annotated[str, Field(max_length=40)] | None = None
    description: Annotated[str, Field(max_length=2000)] | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Name cannot be blank.")
        return value

    @field_validator("course_code", "semester", "description")
    @classmethod
    def _optional(cls, value: str | None) -> str | None:
        return _blank_to_none(value)


class SubjectUpdate(BaseModel):
    """Only fields that are present change. Send null (or blank) to clear an optional field."""

    name: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    course_code: Annotated[str, Field(max_length=40)] | None = None
    semester: Annotated[str, Field(max_length=40)] | None = None
    description: Annotated[str, Field(max_length=2000)] | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Name cannot be blank.")
        return value

    @field_validator("course_code", "semester", "description")
    @classmethod
    def _optional(cls, value: str | None) -> str | None:
        return _blank_to_none(value)


class SubjectOut(BaseModel):
    id: UUID
    name: str
    course_code: str | None
    semester: str | None
    description: str | None
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime
    material_count: int


class SubjectPage(BaseModel):
    items: list[SubjectOut]
    next_cursor: str | None
    total: int


class DeleteImpact(BaseModel):
    materials: int
    topics: int
    conversations_kept: int


def _encode_cursor(created_at: datetime, subject_id: UUID) -> str:
    raw = f"{created_at.isoformat()}|{subject_id}"
    return base64.urlsafe_b64encode(raw.encode()).decode()


def _decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor.encode()).decode()
        created_at, subject_id = raw.split("|", 1)
        return datetime.fromisoformat(created_at), UUID(subject_id)
    except (ValueError, binascii.Error, UnicodeDecodeError) as exc:
        raise AppError(422, "invalid_cursor", "The page cursor is not valid.") from exc


def _like_pattern(term: str) -> str:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


async def _fetch(session: AsyncSession, subject_id: UUID) -> SubjectOut:
    row = (
        (await session.execute(text(f"{_SELECT} WHERE s.id = :id"), {"id": subject_id}))
        .mappings()
        .first()
    )
    if row is None:
        raise AppError(404, "not_found", "Subject not found.")
    return SubjectOut(**row)


@router.get("", response_model=SubjectPage)
async def list_subjects(
    _user: AuthUser,
    db: UserDbDep,
    q: Annotated[str | None, Query(max_length=100)] = None,
    state: Literal["active", "archived", "all"] = "active",
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 24,
) -> SubjectPage:
    # Conditions are fixed strings chosen here; user input only ever travels as bound parameters.
    conditions: list[str] = []
    params: dict[str, object] = {}
    if state == "active":
        conditions.append("s.archived_at IS NULL")
    elif state == "archived":
        conditions.append("s.archived_at IS NOT NULL")
    if q and q.strip():
        conditions.append(r"(s.name ILIKE :q ESCAPE '\' OR s.course_code ILIKE :q ESCAPE '\')")
        params["q"] = _like_pattern(q.strip())
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    page_conditions = list(conditions)
    page_params = dict(params)
    if cursor:
        c_at, c_id = _decode_cursor(cursor)
        page_conditions.append("(s.created_at, s.id) < (CAST(:c_at AS timestamptz), CAST(:c_id AS uuid))")
        page_params["c_at"] = c_at
        page_params["c_id"] = str(c_id)
    page_where = f"WHERE {' AND '.join(page_conditions)}" if page_conditions else ""

    async with db.session() as session:
        total = (
            await session.execute(text(f"SELECT count(*) FROM subjects s {where}"), params)
        ).scalar_one()
        rows = (
            (
                await session.execute(
                    text(f"{_SELECT} {page_where} ORDER BY s.created_at DESC, s.id DESC LIMIT :limit"),
                    {**page_params, "limit": limit + 1},
                )
            )
            .mappings()
            .all()
        )
    items = [SubjectOut(**row) for row in rows[:limit]]
    next_cursor = (
        _encode_cursor(items[-1].created_at, items[-1].id) if len(rows) > limit and items else None
    )
    return SubjectPage(items=items, next_cursor=next_cursor, total=total)


@router.post("", status_code=201, response_model=SubjectOut)
async def create_subject(body: SubjectIn, user: AuthUser, db: UserDbDep) -> SubjectOut:
    async with db.session() as session:
        subject_id = (
            await session.execute(
                text(
                    "INSERT INTO subjects (owner_id, name, course_code, semester, description) "
                    "VALUES (:owner, :name, :course_code, :semester, :description) RETURNING id"
                ),
                {
                    "owner": user.id,
                    "name": body.name,
                    "course_code": body.course_code,
                    "semester": body.semester,
                    "description": body.description,
                },
            )
        ).scalar_one()
        return await _fetch(session, subject_id)


@router.get("/{subject_id}", response_model=SubjectOut)
async def get_subject(subject_id: UUID, _user: AuthUser, db: UserDbDep) -> SubjectOut:
    async with db.session() as session:
        return await _fetch(session, subject_id)


@router.patch("/{subject_id}", response_model=SubjectOut)
async def update_subject(
    subject_id: UUID, body: SubjectUpdate, _user: AuthUser, db: UserDbDep
) -> SubjectOut:
    changes = body.model_dump(exclude_unset=True)
    if "name" in changes and changes["name"] is None:
        raise AppError(422, "validation_error", "Name cannot be null.")
    async with db.session() as session:
        if changes:
            assignments = [f"{column} = :{column}" for column in changes]  # keys come from the model
            updated = (
                await session.execute(
                    text(
                        f"UPDATE subjects SET {', '.join(assignments)}, updated_at = now() "
                        "WHERE id = :id RETURNING id"
                    ),
                    {**changes, "id": subject_id},
                )
            ).scalar_one_or_none()
            if updated is None:
                raise AppError(404, "not_found", "Subject not found.")
        return await _fetch(session, subject_id)


async def _set_archived(db: UserDbDep, subject_id: UUID, archived: bool) -> SubjectOut:
    value = "COALESCE(archived_at, now())" if archived else "NULL"
    async with db.session() as session:
        updated = (
            await session.execute(
                text(
                    f"UPDATE subjects SET archived_at = {value}, updated_at = now() "
                    "WHERE id = :id RETURNING id"
                ),
                {"id": subject_id},
            )
        ).scalar_one_or_none()
        if updated is None:
            raise AppError(404, "not_found", "Subject not found.")
        return await _fetch(session, subject_id)


@router.post("/{subject_id}/archive", response_model=SubjectOut)
async def archive_subject(subject_id: UUID, _user: AuthUser, db: UserDbDep) -> SubjectOut:
    return await _set_archived(db, subject_id, True)


@router.post("/{subject_id}/unarchive", response_model=SubjectOut)
async def unarchive_subject(subject_id: UUID, _user: AuthUser, db: UserDbDep) -> SubjectOut:
    return await _set_archived(db, subject_id, False)


async def _impact(session: AsyncSession, subject_id: UUID) -> DeleteImpact:
    await _fetch(session, subject_id)  # 404 if missing or not the caller's
    row = (
        (
            await session.execute(
                text(
                    """
                    SELECT
                      (SELECT count(*) FROM materials
                         WHERE subject_id = :id AND deleted_at IS NULL) AS materials,
                      (SELECT count(*) FROM topics WHERE subject_id = :id) AS topics,
                      (SELECT count(*) FROM conversations WHERE subject_id = :id)
                         AS conversations_kept
                    """
                ),
                {"id": subject_id},
            )
        )
        .mappings()
        .one()
    )
    return DeleteImpact(**row)


@router.get("/{subject_id}/delete-impact", response_model=DeleteImpact)
async def delete_impact(subject_id: UUID, _user: AuthUser, db: UserDbDep) -> DeleteImpact:
    """What deleting would remove, so the dialog can show it before the user confirms."""
    async with db.session() as session:
        return await _impact(session, subject_id)


@router.delete("/{subject_id}", status_code=204)
async def delete_subject(
    subject_id: UUID,
    _user: AuthUser,
    db: UserDbDep,
    storage: StorageDep,
    confirm: bool = False,
) -> Response:
    async with db.session() as session:
        impact = await _impact(session, subject_id)
        if not confirm:
            raise AppError(
                400,
                "confirmation_required",
                "Deleting a subject also deletes its materials. Pass confirm=true to proceed.",
                details=impact.model_dump(),
            )
        storage_keys = (
            (
                await session.execute(
                    text("SELECT storage_key FROM materials WHERE subject_id = :id"),
                    {"id": subject_id},
                )
            )
            .scalars()
            .all()
        )
        # Materials, topics and chunks go with the subject (ON DELETE CASCADE); chat history
        # stays, detached from the subject.
        await session.execute(text("DELETE FROM subjects WHERE id = :id"), {"id": subject_id})
    # The database is the source of truth, so files are removed only after it commits. A failure
    # here leaves an orphaned file, which is logged and harmless; the reverse would lose data.
    for key in storage_keys:
        try:
            await asyncio.to_thread(storage.delete, key)
        except Exception:
            logger.warning("Could not delete stored file %s", key, exc_info=True)
    return Response(status_code=204)


# ==================================================================================================
# subjects/routes_courses.py
#
# Course figures for the Subjects pages: one table row per course, one workspace per course.
#
# The plain /subjects routes stay the place to create, edit, archive and delete a subject. These
# routes only read, and put the numbers a student wants next to a course (documents ready, past
# papers, quiz average, next exam, last activity) in a single request instead of one per course.
#
# Topic progress is worked out from the student's own quiz answers: every question remembers the
# file it was written from (`quiz_questions.source->>'filename'`), so accuracy can be shown per
# document and, through the document's module label, per module. The unused `topics` table is not
# involved. Everything runs inside `db.session()`, so row-level security limits it to the signed-in
# student, and a course that belongs to someone else answers 404.
# ==================================================================================================

router_courses = APIRouter(tags=["courses"])

MAX_COURSES = 200
UPCOMING_EXAMS = 5


class CourseFigures(BaseModel):
    id: UUID
    name: str
    course_code: str | None
    semester: str | None
    description: str | None
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime
    documents: int
    documents_ready: int
    documents_working: int  # waiting to start or being read
    documents_failed: int
    past_papers: int
    notes: int
    quizzes: int  # quizzes written for this course (ready ones)
    quiz_attempts: int  # completed attempts
    quiz_average: float | None  # 0..1, points over total across completed attempts
    chats: int
    next_exam_title: str | None
    next_exam_on: date | None
    next_exam_days: int | None
    last_activity_at: datetime | None


class CoursePage(BaseModel):
    items: list[CourseFigures]
    total: int


class ExamBrief(BaseModel):
    id: UUID
    title: str
    exam_on: date
    days_left: int


class CourseOverview(BaseModel):
    course: CourseFigures
    exams: list[ExamBrief]


class ProgressSummary(BaseModel):
    answers: int
    accuracy: float | None  # 0..1
    attempts: int
    last_practised_at: datetime | None
    weak_documents: int


class ModuleProgress(BaseModel):
    module: str | None  # None = files not placed in a module
    documents: int
    documents_ready: int
    past_papers: int
    notes: int
    answers: int
    accuracy: float | None  # 0..1, None until a quiz answer from this module is marked
    last_practised_at: datetime | None
    weak: bool


class DocumentProgress(BaseModel):
    material_id: UUID | None  # None: quiz answers cite a file that has since been deleted
    filename: str
    kind: str | None
    module: str | None
    status: str | None
    answers: int
    accuracy: float | None  # 0..1
    last_practised_at: datetime | None
    weak: bool


class CourseProgress(BaseModel):
    summary: ProgressSummary
    modules: list[ModuleProgress]
    documents: list[DocumentProgress]


# One row per course. The sub-selects are the same ones the dashboard uses for its course strip.
_FIGURES = """
  SELECT s.id, s.name, s.course_code, s.semester, s.description, s.archived_at, s.created_at,
    s.updated_at,
    (SELECT count(*) FROM materials m WHERE m.subject_id = s.id AND m.deleted_at IS NULL) AS documents,
    (SELECT count(*) FROM materials m WHERE m.subject_id = s.id AND m.deleted_at IS NULL
       AND m.status = 'ready') AS documents_ready,
    (SELECT count(*) FROM materials m WHERE m.subject_id = s.id AND m.deleted_at IS NULL
       AND m.status IN ('uploaded', 'processing')) AS documents_working,
    (SELECT count(*) FROM materials m WHERE m.subject_id = s.id AND m.deleted_at IS NULL
       AND m.status = 'failed') AS documents_failed,
    (SELECT count(*) FROM materials m WHERE m.subject_id = s.id AND m.deleted_at IS NULL
       AND m.kind = 'past_paper') AS past_papers,
    (SELECT count(*) FROM materials m WHERE m.subject_id = s.id AND m.deleted_at IS NULL
       AND m.kind = 'note') AS notes,
    (SELECT count(*) FROM quizzes z WHERE z.subject_id = s.id AND z.status = 'ready') AS quizzes,
    (SELECT count(*) FROM quiz_attempts t JOIN quizzes z ON z.id = t.quiz_id
       WHERE z.subject_id = s.id AND t.status = 'completed' AND t.total > 0) AS quiz_attempts,
    (SELECT sum(t.points) / NULLIF(sum(t.total), 0) FROM quiz_attempts t
       JOIN quizzes z ON z.id = t.quiz_id
       WHERE z.subject_id = s.id AND t.status = 'completed' AND t.total > 0) AS quiz_average,
    (SELECT count(*) FROM conversations c WHERE c.subject_id = s.id) AS chats,
    ex.title AS next_exam_title, ex.exam_on AS next_exam_on,
    GREATEST(
      s.updated_at,
      COALESCE((SELECT max(c.updated_at) FROM conversations c WHERE c.subject_id = s.id), 'epoch'),
      COALESCE((SELECT max(COALESCE(m.last_opened_at, m.created_at)) FROM materials m
                 WHERE m.subject_id = s.id AND m.deleted_at IS NULL), 'epoch'),
      COALESCE((SELECT max(t.finished_at) FROM quiz_attempts t JOIN quizzes z ON z.id = t.quiz_id
                 WHERE z.subject_id = s.id), 'epoch')
    ) AS last_activity_at
  FROM subjects s
  LEFT JOIN LATERAL (
    SELECT e.title, e.exam_on FROM exams e
    WHERE e.subject_id = s.id AND e.exam_on >= :today ORDER BY e.exam_on LIMIT 1
  ) ex ON true
"""


def _figures(row: Any, today: date) -> CourseFigures:
    exam_on: date | None = row["next_exam_on"]
    average = row["quiz_average"]
    return CourseFigures(
        id=row["id"], name=row["name"], course_code=row["course_code"], semester=row["semester"],
        description=row["description"], archived_at=row["archived_at"],
        created_at=row["created_at"], updated_at=row["updated_at"],
        documents=row["documents"], documents_ready=row["documents_ready"],
        documents_working=row["documents_working"], documents_failed=row["documents_failed"],
        past_papers=row["past_papers"], notes=row["notes"], quizzes=row["quizzes"],
        quiz_attempts=row["quiz_attempts"],
        quiz_average=round(float(average), 4) if average is not None else None,
        chats=row["chats"], next_exam_title=row["next_exam_title"], next_exam_on=exam_on,
        next_exam_days=(exam_on - today).days if exam_on else None,
        last_activity_at=row["last_activity_at"],
    )


async def _require_course(session: AsyncSession, subject_id: UUID) -> None:
    found = (
        await session.execute(text("SELECT 1 FROM subjects WHERE id = :id"), {"id": subject_id})
    ).scalar_one_or_none()
    if found is None:
        raise AppError(404, "not_found", "Subject not found.")


@router_courses.get("/courses", response_model=CoursePage)
async def list_courses(
    user: AuthUser,
    db: UserDbDep,
    q: Annotated[str | None, Query(max_length=100)] = None,
    state: Literal["active", "archived", "all"] = "active",
) -> CoursePage:
    """Every course with its figures, newest activity first. Same filters as GET /subjects."""
    today = local_today(user.timezone, datetime.now(UTC))
    conditions: list[str] = []
    params: dict[str, Any] = {"today": today, "limit": MAX_COURSES}
    if state == "active":
        conditions.append("s.archived_at IS NULL")
    elif state == "archived":
        conditions.append("s.archived_at IS NOT NULL")
    if q and q.strip():
        conditions.append(r"(s.name ILIKE :q ESCAPE '\' OR s.course_code ILIKE :q ESCAPE '\')")
        params["q"] = _like_pattern(q.strip())
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    async with db.session() as session:
        rows = (
            (
                await session.execute(
                    text(f"{_FIGURES} {where} ORDER BY last_activity_at DESC, s.id LIMIT :limit"),
                    params,
                )
            )
            .mappings()
            .all()
        )
    items = [_figures(row, today) for row in rows]
    return CoursePage(items=items, total=len(items))


@router_courses.get("/subjects/{subject_id}/overview", response_model=CourseOverview)
async def course_overview(subject_id: UUID, user: AuthUser, db: UserDbDep) -> CourseOverview:
    """The figures for one course plus its upcoming exams: what the workspace header shows."""
    today = local_today(user.timezone, datetime.now(UTC))
    async with db.session() as session:
        row = (
            (
                await session.execute(
                    text(f"{_FIGURES} WHERE s.id = :id"), {"id": subject_id, "today": today}
                )
            )
            .mappings()
            .first()
        )
        if row is None:
            raise AppError(404, "not_found", "Subject not found.")
        exams = (
            (
                await session.execute(
                    text(
                        "SELECT id, title, exam_on FROM exams WHERE subject_id = :id "
                        "AND exam_on >= :today ORDER BY exam_on LIMIT :n"
                    ),
                    {"id": subject_id, "today": today, "n": UPCOMING_EXAMS},
                )
            )
            .mappings()
            .all()
        )
    return CourseOverview(
        course=_figures(row, today),
        exams=[
            ExamBrief(id=e["id"], title=e["title"], exam_on=e["exam_on"], days_left=(e["exam_on"] - today).days)
            for e in exams
        ],
    )


def _natural_key(module: str) -> list[Any]:
    """"Unit 2" before "Unit 10": digits compare as numbers."""
    return [int(part) if part.isdigit() else part.casefold() for part in re.split(r"(\d+)", module)]


def _accuracy(score: float, answers: int) -> float | None:
    return round(score / answers, 4) if answers else None


def _is_weak(score: float, answers: int) -> bool:
    return answers >= WEAK_MIN_ANSWERS and score / answers < WEAK_BELOW


@router_courses.get("/subjects/{subject_id}/progress", response_model=CourseProgress)
async def course_progress(subject_id: UUID, _user: AuthUser, db: UserDbDep) -> CourseProgress:
    """Accuracy per source document and per module, from the marked quiz answers of this course.

    A document counts as weak under the same rule as the dashboard (fewer than 80% over at least
    three answers). Documents never practised are listed with zero answers so the student can see
    what has not been tried yet."""
    async with db.session() as session:
        await _require_course(session, subject_id)
        materials = (
            (
                await session.execute(
                    text(
                        "SELECT id, filename, kind, module, status FROM materials "
                        "WHERE subject_id = :id AND deleted_at IS NULL ORDER BY created_at DESC, id"
                    ),
                    {"id": subject_id},
                )
            )
            .mappings()
            .all()
        )
        answered = (
            (
                await session.execute(
                    text(
                        "SELECT q.source->>'filename' AS filename, count(*) AS answers, "
                        "sum(a.score) AS score, max(COALESCE(t.finished_at, t.submitted_at)) AS last "
                        "FROM quiz_answers a JOIN quiz_questions q ON q.id = a.question_id "
                        "JOIN quiz_attempts t ON t.id = a.attempt_id JOIN quizzes z ON z.id = q.quiz_id "
                        "WHERE z.subject_id = :id AND a.score IS NOT NULL AND t.status = 'completed' "
                        "AND q.source->>'filename' IS NOT NULL GROUP BY q.source->>'filename'"
                    ),
                    {"id": subject_id},
                )
            )
            .mappings()
            .all()
        )
        attempts = (
            await session.execute(
                text(
                    "SELECT count(*) FROM quiz_attempts t JOIN quizzes z ON z.id = t.quiz_id "
                    "WHERE z.subject_id = :id AND t.status = 'completed' AND t.total > 0"
                ),
                {"id": subject_id},
            )
        ).scalar_one()

    by_name = {r["filename"]: r for r in answered}
    claimed: set[str] = set()  # two files can share a name: the newest one takes the answers
    documents: list[DocumentProgress] = []
    # Modules are rolled up from the documents that are still in the course: (row, answers, score).
    grouped: dict[str | None, list[tuple[Any, int, float]]] = {}
    for m in materials:
        hit = by_name.get(m["filename"]) if m["filename"] not in claimed else None
        if hit is not None:
            claimed.add(m["filename"])
        answers = int(hit["answers"]) if hit else 0
        score = float(hit["score"]) if hit else 0.0
        grouped.setdefault(m["module"], []).append((m, answers, score))
        documents.append(
            DocumentProgress(
                material_id=m["id"], filename=m["filename"], kind=m["kind"], module=m["module"],
                status=m["status"], answers=answers, accuracy=_accuracy(score, answers),
                last_practised_at=hit["last"] if hit else None, weak=_is_weak(score, answers),
            )
        )
    for name, hit in by_name.items():
        if name in claimed:
            continue
        answers, score = int(hit["answers"]), float(hit["score"])
        documents.append(
            DocumentProgress(
                material_id=None, filename=name, kind=None, module=None, status=None,
                answers=answers, accuracy=_accuracy(score, answers), last_practised_at=hit["last"],
                weak=_is_weak(score, answers),
            )
        )

    last_by_doc = {d.material_id: d.last_practised_at for d in documents if d.material_id}
    modules: list[ModuleProgress] = []
    for name, members in grouped.items():
        answers = sum(n for _, n, _ in members)
        score = sum(sc for _, _, sc in members)
        lasts = [last for m, _, _ in members if (last := last_by_doc.get(m["id"]))]
        modules.append(
            ModuleProgress(
                module=name, documents=len(members),
                documents_ready=sum(1 for m, _, _ in members if m["status"] == "ready"),
                past_papers=sum(1 for m, _, _ in members if m["kind"] == "past_paper"),
                notes=sum(1 for m, _, _ in members if m["kind"] == "note"),
                answers=answers, accuracy=_accuracy(score, answers),
                last_practised_at=max(lasts) if lasts else None, weak=_is_weak(score, answers),
            )
        )
    modules.sort(key=lambda mod: (mod.module is None, _natural_key(mod.module or "")))

    total_answers = sum(int(r["answers"]) for r in answered)
    total_score = sum(float(r["score"]) for r in answered)
    last_all = [r["last"] for r in answered if r["last"]]
    return CourseProgress(
        summary=ProgressSummary(
            answers=total_answers, accuracy=_accuracy(total_score, total_answers),
            attempts=int(attempts), last_practised_at=max(last_all) if last_all else None,
            weak_documents=sum(1 for d in documents if d.weak),
        ),
        modules=modules,
        documents=documents,
    )


# ==================================================================================================
# subjects/routes_course_tabs.py
#
# Extra figures for the course workspace: analytics, the course's assignments, renaming a module,
# and "recommended next".
#
# Read-only except the module rename. Everything runs inside `db.session()`, so row-level security
# limits it to the signed-in student, and a course that belongs to someone else answers 404. The
# rules (trend, coverage, progress, what to do next) are `mindnest.subjects.logic`; this file
# only fetches the numbers and hands them over.
# ==================================================================================================

router_course_tabs = APIRouter(tags=["courses"])

ATTEMPTS_SHOWN = 20
WEEKS_SHOWN = 8


# ------------------------------------------------------------------------------ schemas


class AttemptPoint(BaseModel):
    attempt_id: UUID
    quiz_id: UUID
    quiz_title: str
    finished_at: datetime
    points: float
    total: int
    percent: float  # 0..1


class TypeAccuracy(BaseModel):
    qtype: str
    answers: int
    accuracy: float | None


class WeekPoint(BaseModel):
    week_start: date
    attempts: int
    answers: int
    accuracy: float | None


class CoverageOut(BaseModel):
    documents: int
    documents_ready: int
    documents_practised: int
    practised_share: float | None  # practised out of ready files
    modules_with_files: int
    modules_practised: int


class ProgressPartOut(BaseModel):
    key: str
    value: float | None
    weight: float


class AssignmentFigures(BaseModel):
    todo: int
    in_progress: int
    done: int
    overdue: int
    next_due_at: datetime | None
    next_due_title: str | None


class RevisionFigures(BaseModel):
    cards: int
    due: int


class RecommendationOut(BaseModel):
    kind: str
    priority: int
    ref_id: str | None
    label: str | None
    params: dict[str, int | float | str]


class CourseAnalytics(BaseModel):
    attempts: list[AttemptPoint]  # oldest first
    trend: str | None  # improving | steady | declining; None until four attempts
    by_type: list[TypeAccuracy]
    weeks: list[WeekPoint]  # oldest first, always WEEKS_SHOWN entries
    coverage: CoverageOut
    progress: float | None  # 0..1, None until a quiz or a study task says something
    progress_parts: list[ProgressPartOut]
    assignments: AssignmentFigures
    revision: RevisionFigures
    recommendations: list[RecommendationOut]


class ModuleRenameIn(BaseModel):
    old: str | None = Field(default=None, max_length=200)  # None: files that are in no module
    new: str | None = Field(default=None, max_length=200)  # None or blank: take them out of the module


class ModuleRenameOut(BaseModel):
    updated: int


# ------------------------------------------------------------------------------ analytics


def monday_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def recent_weeks(today: date, count: int = WEEKS_SHOWN) -> list[date]:
    """The Mondays of the last `count` weeks, oldest first, ending with this week."""
    this = monday_of(today)
    return [this - timedelta(weeks=n) for n in range(count - 1, -1, -1)]


@router_course_tabs.get("/subjects/{subject_id}/analytics", response_model=CourseAnalytics)
async def course_analytics(subject_id: UUID, user: AuthUser, db: UserDbDep) -> CourseAnalytics:
    """How the course is going: quiz scores over time, accuracy by question type, weekly practice,
    how much of the course has been read and tried, assignments, cards due, and what to do next."""
    tz = user.timezone
    now = datetime.now(UTC)
    today = local_today(tz, now)
    weeks = recent_weeks(today)

    overview = await course_overview(subject_id, user, db)
    progress = await course_progress(subject_id, user, db)
    figures = overview.course

    async with db.session() as session:
        await _require_course(session, subject_id)
        attempt_rows = (
            (
                await session.execute(
                    text(
                        "SELECT t.id AS attempt_id, z.id AS quiz_id, z.title, t.finished_at, t.points, "
                        "t.total FROM quiz_attempts t JOIN quizzes z ON z.id = t.quiz_id "
                        "WHERE z.subject_id = :id AND t.status = 'completed' AND t.total > 0 "
                        "AND t.finished_at IS NOT NULL ORDER BY t.finished_at DESC LIMIT :n"
                    ),
                    {"id": subject_id, "n": ATTEMPTS_SHOWN},
                )
            )
            .mappings()
            .all()
        )
        type_rows = (
            (
                await session.execute(
                    text(
                        "SELECT q.qtype, count(*) AS answers, sum(a.score) AS score "
                        "FROM quiz_answers a JOIN quiz_questions q ON q.id = a.question_id "
                        "JOIN quiz_attempts t ON t.id = a.attempt_id JOIN quizzes z ON z.id = q.quiz_id "
                        "WHERE z.subject_id = :id AND a.score IS NOT NULL AND t.status = 'completed' "
                        "GROUP BY q.qtype ORDER BY q.qtype"
                    ),
                    {"id": subject_id},
                )
            )
            .mappings()
            .all()
        )
        week_rows = (
            (
                await session.execute(
                    text(
                        "SELECT date_trunc('week', t.finished_at AT TIME ZONE :tz)::date AS week, "
                        "count(*) AS attempts, sum(t.total) AS answers, sum(t.points) AS points "
                        "FROM quiz_attempts t JOIN quizzes z ON z.id = t.quiz_id "
                        "WHERE z.subject_id = :id AND t.status = 'completed' AND t.total > 0 "
                        "AND (t.finished_at AT TIME ZONE :tz)::date >= :since GROUP BY 1"
                    ),
                    {"id": subject_id, "tz": tz, "since": weeks[0]},
                )
            )
            .mappings()
            .all()
        )
        files = (
            (
                await session.execute(
                    text(
                        "SELECT filename, module, status FROM materials "
                        "WHERE subject_id = :id AND deleted_at IS NULL"
                    ),
                    {"id": subject_id},
                )
            )
            .mappings()
            .all()
        )
        practised_rows = (
            await session.execute(
                text(
                    "SELECT DISTINCT q.source->>'filename' FROM quiz_answers a "
                    "JOIN quiz_questions q ON q.id = a.question_id "
                    "JOIN quiz_attempts t ON t.id = a.attempt_id JOIN quizzes z ON z.id = q.quiz_id "
                    "WHERE z.subject_id = :id AND a.score IS NOT NULL AND t.status = 'completed' "
                    "AND q.source->>'filename' IS NOT NULL"
                ),
                {"id": subject_id},
            )
        ).all()
        assignment_rows = (
            (
                await session.execute(
                    text("SELECT id, title, due_at, status FROM assignments WHERE subject_id = :id"),
                    {"id": subject_id},
                )
            )
            .mappings()
            .all()
        )
        cards = (
            (
                await session.execute(
                    text(
                        f"SELECT count(*) AS cards, count(*) FILTER (WHERE {CARD_DUE_SQL}) AS due "
                        "FROM revision_cards c WHERE c.subject_id = :id"
                    ),
                    {"id": subject_id, "tz": tz},
                )
            )
            .mappings()
            .one()
        )
        task_rows = (
            (
                await session.execute(
                    text(
                        "SELECT count(*) FILTER (WHERE status = 'done') AS done, "
                        "count(*) FILTER (WHERE status = 'todo' AND planned_for <= :today) AS open "
                        "FROM study_tasks WHERE subject_id = :id"
                    ),
                    {"id": subject_id, "today": today},
                )
            )
            .mappings()
            .one()
        )

    # --- quiz scores over time
    chronological = list(reversed(attempt_rows))
    attempts = [
        AttemptPoint(
            attempt_id=r["attempt_id"], quiz_id=r["quiz_id"], quiz_title=r["title"],
            finished_at=r["finished_at"], points=float(r["points"]), total=int(r["total"]),
            percent=round(float(r["points"]) / int(r["total"]), 4),
        )
        for r in chronological
    ]
    trend = accuracy_trend([a.percent for a in attempts])

    by_type = [
        TypeAccuracy(
            qtype=r["qtype"], answers=int(r["answers"]),
            accuracy=round(float(r["score"]) / int(r["answers"]), 4) if int(r["answers"]) else None,
        )
        for r in type_rows
    ]

    by_week = {r["week"]: r for r in week_rows}
    week_points: list[WeekPoint] = []
    for monday in weeks:
        hit = by_week.get(monday)
        answers = int(hit["answers"]) if hit else 0
        week_points.append(
            WeekPoint(
                week_start=monday, attempts=int(hit["attempts"]) if hit else 0, answers=answers,
                accuracy=round(float(hit["points"]) / answers, 4) if hit and answers else None,
            )
        )

    # --- coverage and progress
    coverage = material_coverage(
        [(f["filename"], f["module"], f["status"]) for f in files], {r[0] for r in practised_rows}
    )
    inputs = ProgressInputs(
        documents=figures.documents, documents_ready=figures.documents_ready,
        quiz_attempts=figures.quiz_attempts, quiz_accuracy=figures.quiz_average,
        tasks_total=int(task_rows["done"]) + int(task_rows["open"]), tasks_done=int(task_rows["done"]),
    )

    # --- assignments
    counts = {"todo": 0, "in_progress": 0, "done": 0}
    overdue = 0
    upcoming: list[Any] = []
    deadlines: list[Deadline] = []
    for a in assignment_rows:
        counts[a["status"]] = counts.get(a["status"], 0) + 1
        due: datetime | None = a["due_at"]
        if a["status"] == "done" or due is None:
            continue
        if due < now:
            overdue += 1
        else:
            upcoming.append(a)
        deadlines.append(Deadline("assignment", str(a["id"]), a["title"], _days_left(due, tz, today)))
    upcoming.sort(key=lambda a: a["due_at"])
    next_due = upcoming[0] if upcoming else None
    for exam in overview.exams:
        deadlines.append(Deadline("exam", str(exam.id), exam.title, exam.days_left))

    # --- what to do next
    weak = [
        WeakTopic(
            name=d.filename, accuracy=d.accuracy or 0.0, answers=d.answers,
            material_id=str(d.material_id) if d.material_id else None,
        )
        for d in progress.documents
        if d.weak
    ]
    recommendations = recommend_next(
        Signals(
            weak_topics=weak, revision_due=int(cards["due"]), deadlines=deadlines,
            failed_materials=figures.documents_failed, ready_materials=figures.documents_ready,
            materials=figures.documents, quiz_attempts=figures.quiz_attempts,
        )
    )

    return CourseAnalytics(
        attempts=attempts,
        trend=trend,
        by_type=by_type,
        weeks=week_points,
        coverage=CoverageOut(
            documents=coverage.documents, documents_ready=coverage.documents_ready,
            documents_practised=coverage.documents_practised,
            practised_share=share(coverage.documents_practised, coverage.documents_ready),
            modules_with_files=coverage.modules_with_files, modules_practised=coverage.modules_practised,
        ),
        progress=course_progress_logic(inputs),
        progress_parts=[ProgressPartOut(key=p.key, value=p.value, weight=p.weight) for p in progress_parts(inputs)],
        assignments=AssignmentFigures(
            todo=counts["todo"], in_progress=counts["in_progress"], done=counts["done"], overdue=overdue,
            next_due_at=next_due["due_at"] if next_due else None,
            next_due_title=next_due["title"] if next_due else None,
        ),
        revision=RevisionFigures(cards=int(cards["cards"]), due=int(cards["due"])),
        recommendations=[
            RecommendationOut(kind=r.kind, priority=r.priority, ref_id=r.ref_id, label=r.label, params=r.params)
            for r in recommendations
        ],
    )


def _days_left(due: datetime, tz: str, today: date) -> int:
    """Days from the student's today to the day `due` falls on in their time zone."""
    try:
        zone = ZoneInfo(tz)
    except Exception:  # an unknown zone name falls back to UTC rather than failing the page
        zone = ZoneInfo("UTC")
    return (due.astimezone(zone).date() - today).days


# ------------------------------------------------------------------------------ assignments


@router_course_tabs.get("/subjects/{subject_id}/assignments", response_model=list[AssignmentOut])
async def course_assignments(subject_id: UUID, _user: AuthUser, db: UserDbDep) -> list[AssignmentOut]:
    """The assignments of this course: open ones first, by due date."""
    async with db.session() as session:
        await _require_course(session, subject_id)
        rows = (
            (
                await session.execute(
                    text(
                        f"{_LIST_SQL} WHERE a.subject_id = :id ORDER BY (a.status = 'done'), "
                        "a.due_at NULLS LAST, a.created_at DESC LIMIT 200"
                    ),
                    {"id": subject_id},
                )
            )
            .mappings()
            .all()
        )
    return [_out(r) for r in rows]


# ------------------------------------------------------------------------------ modules


@router_course_tabs.post("/subjects/{subject_id}/modules/rename", response_model=ModuleRenameOut)
async def rename_module(
    subject_id: UUID, body: ModuleRenameIn, _user: AuthUser, db: UserDbDep
) -> ModuleRenameOut:
    """Rename a module (every file labelled with it), merge it into another, or empty it
    (`new` blank: the files stay but belong to no module). With `old` null, the files that are in
    no module are put into `new`. Names that differ only in case or spacing are the same module."""
    try:
        old = clean_optional_label(body.old)
        new = clean_optional_label(body.new)
    except ValueError as exc:
        raise AppError(422, "invalid_module", str(exc)) from exc
    if old is None and new is None:
        raise AppError(422, "invalid_module", "Say which module to change.")
    if old is not None and new is not None and name_key(old) == name_key(new) and old == new:
        raise AppError(422, "invalid_module", "The new name is the same as the old one.")

    where = "module IS NULL" if old is None else "lower(regexp_replace(btrim(module), '\\s+', ' ', 'g')) = :key"
    async with db.session() as session:
        await _require_course(session, subject_id)
        result = await session.execute(
            text(
                f"UPDATE materials SET module = :new, updated_at = now() WHERE subject_id = :id "
                f"AND deleted_at IS NULL AND {where}"
            ),
            {"new": new, "id": subject_id, "key": name_key(old) if old is not None else None},
        )
        updated = result.rowcount or 0  # type: ignore[attr-defined]
    return ModuleRenameOut(updated=updated)
