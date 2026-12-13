"""backend.dashboard: merged from 2 files of the old `mindnest` package.

Sections below keep the original file names in their banners."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta, UTC, datetime
from typing import Any, Annotated, Literal
from uuid import UUID
from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import text

from backend.planner import TaskState, counts, task_state
from backend.deps import AuthUser, UserDbDep
from backend.core import as_json, local_today, local_zone
from backend.quizzes import CARD_DUE_SQL


# ==================================================================================================
# dashboard/logic.py
#
# How every number on the dashboard is worked out. Pure functions: no database, no clock.
#
# The dashboard, the Quizzes page, the Subjects page, the planner and the calendar all show figures
# about the same data. They only agree if they all follow the same rules, so the rules live here and
# the dashboard route (and, for the weak-topic rule, the Subjects route) imports them.
#
# Rules, in one place
# -------------------
# Scope
#     The dashboard shows either "all courses" or one course. A course scopes the *content* of the
#     page: documents, quizzes and their average, chats, revision cards, weak topics, deadlines,
#     assignments, recent activity. The student's *day* (today's schedule, the week ahead, study
#     minutes, the streak) is the same for every course because the planner and the calendar are not
#     filtered by course either. An unknown or archived course id means "all courses".
#
# Counts
#     * subjects         - courses that are not archived.
#     * materials        - not deleted, in a course that is not archived (what the Subjects page
#                          lists); "ready" is the subset whose reading has finished.
#     * quiz attempts    - completed attempts that have at least one graded point (``total > 0``).
#                          An attempt that is submitted but still being graded is not counted.
#     * quiz average     - points over total across those attempts (a pooled mean, so a long quiz
#                          weighs more than a short one), 0..1; ``None`` when there is no attempt.
#     * conversations    - every conversation (scoped: the ones started in that course).
#     * revision due     - spaced-revision cards whose due day (student's time zone) is today or
#                          earlier, in a course that is not archived (``quizstore.CARD_DUE_SQL``);
#                          scoped: that course. Every screen uses the same SQL.
#
# Weak topic
#     A source document counts as weak when the student has answered at least ``WEAK_MIN_ANSWERS``
#     marked questions from it in completed attempts and averages under ``WEAK_BELOW``.
#
# Tasks (state comes from ``planner.logic.task_state``; "today" is the student's own date)
#     * pending / completed / overdue / cancelled - never re-derived anywhere else.
#     * today's total        - today's tasks that are not cancelled; done = completed ones.
#     * study minutes        - minutes of completed tasks, on the day the task was planned for.
#     * overdue              - still-to-do tasks planned for an earlier day, looked at for the last
#                              ``OVERDUE_TASK_LOOKBACK_DAYS`` days.
#     * duplicates           - tasks with the same source, day and title are one task (``task_key``).
#
# Streak
#     Days in a row on which the student completed a task or finished a quiz (in their own time
#     zone). A day that is not over yet does not break the streak.
#
# Deadlines
#     Exams from today on and assignments not yet done, both within ``DEADLINE_WINDOW_DAYS``;
#     assignments that slipped past are kept for ``OVERDUE_LOOKBACK_DAYS`` (the same window as the
#     notification bell). ``days_left`` is negative once a deadline is past.
# ==================================================================================================

WEEK_DAYS = 7
STREAK_LOOKBACK_DAYS = 90
DEADLINE_WINDOW_DAYS = 60
ASSIGNMENT_WINDOW_DAYS = 14
OVERDUE_LOOKBACK_DAYS = 14
OVERDUE_TASK_LOOKBACK_DAYS = 14
WEAK_BELOW = 0.8  # a document counts as weak under this average score
WEAK_MIN_ANSWERS = 3

# Overdue first (it needs the student), then what is left, then what is finished or dropped.
_STATE_ORDER: dict[str, int] = {"overdue": 0, "pending": 1, "completed": 2, "cancelled": 3}
# When two copies of a task exist, keep the one furthest along so a finished tick is never lost.
_STATUS_RANK: dict[str, int] = {"done": 0, "todo": 1, "skipped": 2, "cancelled": 2}


# ------------------------------------------------------------------------------ numbers


def streak(active: set[date], today: date) -> int:
    """Days in a row with some study activity. A day not finished yet does not break the streak."""
    day = today if today in active else today - timedelta(days=1)
    count = 0
    while day in active:
        count += 1
        day -= timedelta(days=1)
    return count


def average(points: float | None, total: float | None) -> float | None:
    """Pooled score over graded attempts, 0..1 rounded to four places; None with nothing graded."""
    if points is None or total is None or total <= 0:
        return None
    return round(float(points) / float(total), 4)


def is_weak(accuracy: float | None, answers: int) -> bool:
    """The one rule for a weak topic or document (see the module notes)."""
    return accuracy is not None and answers >= WEAK_MIN_ANSWERS and accuracy < WEAK_BELOW


def logic_days_left(on: date, today: date) -> int:
    """Whole days until `on`; negative once it has passed."""
    return (on - today).days


def deadline_window(today: date) -> tuple[date, date]:
    """First and last day an upcoming deadline can fall on to be listed."""
    return today - timedelta(days=OVERDUE_LOOKBACK_DAYS), today + timedelta(days=DEADLINE_WINDOW_DAYS)


def assignment_window(today: date) -> tuple[date, date]:
    """First and last due day of the assignments panel (a little overdue, two weeks ahead)."""
    return today - timedelta(days=OVERDUE_LOOKBACK_DAYS), today + timedelta(days=ASSIGNMENT_WINDOW_DAYS)


def overdue_task_window(today: date) -> tuple[date, date]:
    """Days whose unfinished tasks are listed as overdue: the last two weeks up to yesterday."""
    return today - timedelta(days=OVERDUE_TASK_LOOKBACK_DAYS), today - timedelta(days=1)


# --------------------------------------------------------------------------------- tasks


@dataclass(frozen=True)
class TaskRow:
    """The parts of a study task the dashboard needs, whatever the query it came from."""

    id: Any
    title: str
    planned_for: date
    minutes: int
    status: str  # todo | done | skipped | cancelled
    kind: str  # revise | assignment | quiz | custom
    source: str  # plan | manual
    template: str | None = None
    params: Any = None
    subject_id: Any = None
    subject_name: str | None = None
    assignment_id: Any = None
    exam_id: Any = None


def _squash(text: str) -> str:
    return " ".join(text.split()).casefold()


def task_key(row: TaskRow) -> tuple[str, date, str]:
    """What makes two tasks "the same": same origin, same day, same title (ignoring case/space)."""
    return (row.source, row.planned_for, _squash(row.title))


def dedupe_tasks(rows: Iterable[TaskRow]) -> list[TaskRow]:
    """Each distinct task once, in the order its first copy appeared. The copy furthest along wins
    (done over to-do over dropped), so ticking one of two identical tasks is not undone by the
    other."""
    chosen: dict[tuple[str, date, str], TaskRow] = {}
    for row in rows:
        key = task_key(row)
        held = chosen.get(key)
        if held is None or _STATUS_RANK.get(row.status, 1) < _STATUS_RANK.get(held.status, 1):
            chosen[key] = row
    return list(chosen.values())


def state_of(row: TaskRow, today: date) -> TaskState:
    return task_state(row.status, row.planned_for, today)


def order_tasks(rows: Sequence[TaskRow], today: date) -> list[TaskRow]:
    """Overdue, then pending, then completed, then cancelled; stable inside each group."""
    return sorted(rows, key=lambda r: _STATE_ORDER[state_of(r, today)])


def counts_by_state(rows: Sequence[TaskRow], today: date) -> dict[str, int]:
    """How many of these tasks are in each shared state (all four keys always present)."""
    return counts([state_of(r, today) for r in rows])


@dataclass(frozen=True)
class TaskSummary:
    states: dict[str, int]  # all four task states, always present
    total: int  # tasks that are not cancelled
    done: int
    minutes_total: int  # minutes of the tasks that are not cancelled
    minutes_done: int


def summarise_tasks(rows: Sequence[TaskRow], today: date) -> TaskSummary:
    """Figures for a set of tasks, using the shared state and the shared notion of "cancelled"."""
    states = [state_of(r, today) for r in rows]
    live = [r for r, s in zip(rows, states, strict=True) if s != "cancelled"]
    finished = [r for r, s in zip(rows, states, strict=True) if s == "completed"]
    return TaskSummary(
        states=counts(states),
        total=len(live),
        done=len(finished),
        minutes_total=sum(r.minutes for r in live),
        minutes_done=sum(r.minutes for r in finished),
    )


# ------------------------------------------------------------------------------- links


def planner_href(day: date) -> str:
    return f"/planner?day={day.isoformat()}"


def calendar_href(day: date) -> str:
    return f"/calendar?day={day.isoformat()}"


def assignment_href(assignment_id: Any) -> str:
    return f"/assignments/{assignment_id}"


def attempt_href(attempt_id: Any) -> str:
    return f"/quizzes/attempt/{attempt_id}"


def chat_href(conversation_id: Any) -> str:
    return f"/chat?c={conversation_id}"


def course_href(subject_id: Any, *, doc: Any = None, tab: str | None = None) -> str:
    base = f"/subjects/{subject_id}"
    if doc is not None:
        return f"{base}?doc={doc}"
    return f"{base}?tab={tab}" if tab else base


def task_href(row: TaskRow) -> str:
    """Where a task leads: its assignment's workspace, the quizzes for revision and quiz tasks
    (as the planner does), otherwise its day in the planner."""
    if row.kind == "assignment" and row.assignment_id is not None:
        return assignment_href(row.assignment_id)
    if row.kind in ("revise", "quiz"):
        return "/quizzes"
    return planner_href(row.planned_for)


def deadline_href(kind: str, ident: Any, on: date) -> str:
    """An assignment opens its workspace; an exam opens its day in the calendar."""
    return assignment_href(ident) if kind == "assignment" else calendar_href(on)


def weak_topic_href(subject_id: Any, material_id: Any) -> str:
    """The document itself when it can be found, else the course's topic-progress tab."""
    if material_id is not None:
        return course_href(subject_id, doc=material_id)
    return course_href(subject_id, tab="progress")


def activity_href(kind: str, ref: Any, *, subject_id: Any = None, day: date | None = None) -> str:
    """Where a row of "recent activity" leads. `ref` is the id of the thing the row is about:
    the conversation, the quiz attempt, the document, the task or the assignment."""
    if kind == "chat":
        return chat_href(ref)
    if kind == "quiz":
        return attempt_href(ref)
    if kind == "material":
        return course_href(subject_id, doc=ref) if subject_id is not None else "/subjects"
    if kind == "task":
        return planner_href(day) if day is not None else "/planner"
    if kind == "assignment":
        return assignment_href(ref)
    return "/dashboard"


# ------------------------------------------------------------------------- getting started


@dataclass(frozen=True)
class SetupFacts:
    """What is true of the student's account right now (counts, never guesses)."""

    courses: int
    materials: int
    quiz_attempts: int
    conversations: int
    has_institution: bool
    provider_keys: int
    first_course_id: Any = None


@dataclass(frozen=True)
class SetupStep:
    key: str  # course | material | institution | provider | chat | quiz
    done: bool
    href: str


CORE_STEPS = ("course", "material", "institution", "provider")


def setup_steps(facts: SetupFacts) -> list[SetupStep]:
    """The guided "get started" checklist, each step done or not by the student's real data."""
    upload_href = (
        course_href(facts.first_course_id, tab="documents")
        if facts.first_course_id is not None
        else "/subjects?new=1"
    )
    return [
        SetupStep("course", facts.courses > 0, "/subjects?new=1"),
        SetupStep("material", facts.materials > 0, upload_href),
        SetupStep("institution", facts.has_institution, "/settings?tab=account"),
        SetupStep("provider", facts.provider_keys > 0, "/settings?tab=providers"),
        SetupStep("chat", facts.conversations > 0, "/chat"),
        SetupStep("quiz", facts.quiz_attempts > 0, "/quizzes"),
    ]


def needs_setup(steps: Sequence[SetupStep]) -> bool:
    """Show the checklist while any of the four basics is still open."""
    return any(not s.done for s in steps if s.key in CORE_STEPS)


# ==================================================================================================
# dashboard/routes.py
#
# Everything the dashboard shows, in one request, worked out from the student's own data.
#
# How each number is defined (windows, which statuses count, what a weak topic is, how tasks are
# classed) lives in `mindnest.dashboard.logic`, so this page, the Quizzes, Subjects, planner and
# calendar pages agree. This module only asks the database and assembles the answer.
# ==================================================================================================

router = APIRouter(tags=["dashboard"])

MAX_SCHEDULE = 40
MAX_OVERDUE_SHOWN = 8


class DashStats(BaseModel):
    subjects: int
    materials: int
    materials_ready: int
    quiz_attempts: int
    quiz_average: float | None  # 0..1
    revision_due: int
    conversations: int


class TodayTasks(BaseModel):
    total: int
    done: int
    minutes_total: int
    minutes_done: int


class DashSubject(BaseModel):
    id: UUID
    name: str
    course_code: str | None
    semester: str | None
    materials: int
    materials_ready: int
    quiz_attempts: int
    quiz_average: float | None  # 0..1


class StudyDay(BaseModel):
    date: date
    minutes_done: int
    minutes_planned: int


class TrendPoint(BaseModel):
    attempt_id: UUID
    quiz_id: UUID
    title: str
    percent: float  # 0..1
    finished_at: datetime | None
    href: str = ""


class WeakTopic(BaseModel):
    subject_id: UUID
    subject_name: str
    material: str
    accuracy: float  # 0..1
    answers: int
    material_id: UUID | None = None
    href: str = ""


class Deadline(BaseModel):
    kind: str  # "exam" | "assignment"
    id: UUID
    title: str
    subject_name: str | None
    on: date
    days_left: int  # negative = overdue
    href: str = ""


class RecentChat(BaseModel):
    id: UUID
    title: str
    updated_at: datetime
    href: str = ""


class Course(BaseModel):
    id: UUID
    name: str
    course_code: str | None
    semester: str | None
    documents: int
    documents_ready: int
    past_papers: int
    notes: int
    quiz_attempts: int
    quiz_average: float | None  # 0..1
    last_activity_at: datetime | None
    next_exam_title: str | None
    next_exam_on: date | None
    next_exam_days: int | None
    chats: int


class Overview(BaseModel):
    """The figures of whatever the dashboard is scoped to (one course, or every course)."""

    courses: int  # active courses the figures cover (1 when a course is chosen)
    documents: int
    documents_ready: int
    past_papers: int
    notes: int
    quiz_attempts: int
    quiz_average: float | None  # 0..1
    chats: int
    last_activity_at: datetime | None
    next_exam_title: str | None
    next_exam_on: date | None
    next_exam_days: int | None


class ScheduleTask(BaseModel):
    id: UUID
    title: str
    minutes: int
    status: str  # todo | done | skipped | cancelled (as stored)
    kind: str
    subject_id: UUID | None
    subject_name: str | None
    # Added so the dashboard shows what the planner shows.
    state: str = "pending"  # pending | completed | overdue | cancelled (planner.logic.task_state)
    planned_for: date | None = None
    template: str | None = None
    params: dict[str, Any] = {}
    source: str = "manual"
    href: str = ""


class WeekMarker(BaseModel):
    kind: str  # "exam" | "assignment"
    title: str
    href: str = ""


class WeekDay(BaseModel):
    date: date
    minutes_planned: int
    minutes_done: int
    tasks: int
    day_off: bool
    markers: list[WeekMarker]
    href: str = ""


class RecentDocument(BaseModel):
    id: UUID
    filename: str
    kind: str
    status: str
    subject_id: UUID
    subject_name: str
    module: str | None
    at: datetime
    reason: str  # "opened" | "added"
    href: str = ""


class AssignmentDue(BaseModel):
    id: UUID
    title: str
    subject_name: str | None
    status: str
    due_on: date
    days_left: int  # negative = overdue
    href: str = ""


class ActivityItem(BaseModel):
    kind: str  # chat | quiz | material | task | assignment
    title: str
    detail: str | None
    subject_name: str | None
    at: datetime
    href: str


class SetupStepOut(BaseModel):
    key: str  # course | material | institution | provider | chat | quiz
    done: bool
    href: str


class Setup(BaseModel):
    show: bool  # true while one of the four basics (course, material, institution, key) is open
    done: int
    total: int
    steps: list[SetupStepOut]


class DashboardOut(BaseModel):
    course: Course | None
    daily_minutes: int
    schedule: list[ScheduleTask]
    week: list[WeekDay]
    recent_documents: list[RecentDocument]
    assignments_due: list[AssignmentDue]
    activity: list[ActivityItem]
    today: date
    stats: DashStats
    streak_days: int
    today_tasks: TodayTasks
    subjects: list[DashSubject]
    study_week: list[StudyDay]
    quiz_trend: list[TrendPoint]
    weak_topics: list[WeakTopic]
    deadlines: list[Deadline]
    recent_chats: list[RecentChat]
    # "course" when a valid course was asked for, otherwise "all" (the same default as chat and quizzes).
    scope: str = "all"
    overview: Overview | None = None
    # Tasks in the schedule by shared state: pending, completed, overdue, cancelled.
    task_states: dict[str, int] = {}
    setup: Setup | None = None


def _scoped(column: str) -> str:
    """SQL condition that keeps a row when no course is chosen or when it belongs to the course."""
    return f"(CAST(:sc AS uuid) IS NULL OR {column} = CAST(:sc AS uuid))"


def _task_row(r: Any) -> TaskRow:
    return TaskRow(
        id=r["id"], title=r["title"], planned_for=r["planned_for"], minutes=int(r["minutes"]),
        status=r["status"], kind=r["kind"], source=r["source"], template=r["template"],
        params=as_json(r["params"]) or {}, subject_id=r["subject_id"], subject_name=r["subject"],
        assignment_id=r["assignment_id"], exam_id=r["exam_id"],
    )


def _schedule_out(row: TaskRow, today: date) -> ScheduleTask:
    return ScheduleTask(
        id=row.id, title=row.title, minutes=row.minutes, status=row.status, kind=row.kind,
        subject_id=row.subject_id, subject_name=row.subject_name, state=state_of(row, today),
        planned_for=row.planned_for, template=row.template, params=row.params or {},
        source=row.source, href=task_href(row),
    )


@router.get("/dashboard", response_model=DashboardOut)
async def dashboard(
    user: AuthUser, db: UserDbDep, course: Annotated[UUID | None, Query()] = None
) -> DashboardOut:
    today = local_today(user.timezone, datetime.now(UTC))
    tz = local_zone(user.timezone).key
    async with db.session() as session:

        async def rows(sql: str, **params: Any) -> list[Any]:
            return list((await session.execute(text(sql), params)).mappings().all())

        # ---- which course (if any) the page is about ---------------------------------------
        course_rows = await rows(
            """
            SELECT s.id, s.name, s.course_code, s.semester,
              GREATEST(
                s.updated_at,
                COALESCE((SELECT max(c.updated_at) FROM conversations c WHERE c.subject_id = s.id), 'epoch'),
                COALESCE((SELECT max(COALESCE(m.last_opened_at, m.created_at)) FROM materials m
                           WHERE m.subject_id = s.id AND m.deleted_at IS NULL), 'epoch'),
                COALESCE((SELECT max(t.finished_at) FROM quiz_attempts t JOIN quizzes z ON z.id = t.quiz_id
                           WHERE z.subject_id = s.id), 'epoch')
              ) AS last_activity
            FROM subjects s WHERE s.archived_at IS NULL ORDER BY last_activity DESC, s.created_at DESC
            """
        )
        # No fallback to "the most recent course": without a (valid) choice the page is about all
        # courses, which is also what chat and quizzes do.
        chosen = next((r for r in course_rows if r["id"] == course), None)
        sc = str(chosen["id"]) if chosen is not None else None

        # ---- the content figures: one query, scoped, feeds both `stats` and `overview` -------
        figures = (
            await rows(
                f"""
                SELECT
                  (SELECT count(*) FROM subjects WHERE archived_at IS NULL) AS courses,
                  (SELECT count(*) FROM materials m JOIN subjects s ON s.id = m.subject_id
                     WHERE m.deleted_at IS NULL AND s.archived_at IS NULL AND {_scoped("m.subject_id")}) AS docs,
                  (SELECT count(*) FROM materials m JOIN subjects s ON s.id = m.subject_id
                     WHERE m.deleted_at IS NULL AND s.archived_at IS NULL AND m.status = 'ready'
                       AND {_scoped("m.subject_id")}) AS ready,
                  (SELECT count(*) FROM materials m JOIN subjects s ON s.id = m.subject_id
                     WHERE m.deleted_at IS NULL AND s.archived_at IS NULL AND m.kind = 'past_paper'
                       AND {_scoped("m.subject_id")}) AS papers,
                  (SELECT count(*) FROM materials m JOIN subjects s ON s.id = m.subject_id
                     WHERE m.deleted_at IS NULL AND s.archived_at IS NULL AND m.kind = 'note'
                       AND {_scoped("m.subject_id")}) AS notes,
                  (SELECT count(*) FROM quiz_attempts t JOIN quizzes z ON z.id = t.quiz_id
                     WHERE t.status = 'completed' AND t.total > 0 AND {_scoped("z.subject_id")}) AS attempts,
                  (SELECT sum(t.points) FROM quiz_attempts t JOIN quizzes z ON z.id = t.quiz_id
                     WHERE t.status = 'completed' AND t.total > 0 AND {_scoped("z.subject_id")}) AS points,
                  (SELECT sum(t.total) FROM quiz_attempts t JOIN quizzes z ON z.id = t.quiz_id
                     WHERE t.status = 'completed' AND t.total > 0 AND {_scoped("z.subject_id")}) AS total,
                  (SELECT count(*) FROM revision_cards c
                     WHERE {CARD_DUE_SQL} AND {_scoped("c.subject_id")}) AS due,
                  (SELECT count(*) FROM conversations c WHERE {_scoped("c.subject_id")}) AS chats
                """,
                sc=sc, tz=tz,
            )
        )[0]
        quiz_average = average(figures["points"], figures["total"])

        exam = await rows(
            f"SELECT title, exam_on FROM exams WHERE exam_on >= :d AND {_scoped('subject_id')} "
            "ORDER BY exam_on, created_at LIMIT 1",
            d=today, sc=sc,
        )
        last_activity = chosen["last_activity"] if chosen is not None else (
            max((r["last_activity"] for r in course_rows), default=None)
        )
        if last_activity is not None and last_activity.year <= 1971:
            last_activity = None

        overview = Overview(
            courses=1 if chosen is not None else int(figures["courses"]),
            documents=figures["docs"], documents_ready=figures["ready"],
            past_papers=figures["papers"], notes=figures["notes"],
            quiz_attempts=figures["attempts"], quiz_average=quiz_average, chats=figures["chats"],
            last_activity_at=last_activity,
            next_exam_title=exam[0]["title"] if exam else None,
            next_exam_on=exam[0]["exam_on"] if exam else None,
            next_exam_days=logic_days_left(exam[0]["exam_on"], today) if exam else None,
        )
        course_out: Course | None = None
        if chosen is not None:
            course_out = Course(
                id=chosen["id"], name=chosen["name"], course_code=chosen["course_code"],
                semester=chosen["semester"], documents=overview.documents,
                documents_ready=overview.documents_ready, past_papers=overview.past_papers,
                notes=overview.notes, quiz_attempts=overview.quiz_attempts,
                quiz_average=overview.quiz_average, last_activity_at=overview.last_activity_at,
                next_exam_title=overview.next_exam_title, next_exam_on=overview.next_exam_on,
                next_exam_days=overview.next_exam_days, chats=overview.chats,
            )

        # ---- the student's day: tasks, planned minutes, the streak (never scoped by course) ---
        overdue_first, _ = overdue_task_window(today)
        week_start = today - timedelta(days=WEEK_DAYS - 1)
        ahead_end = today + timedelta(days=WEEK_DAYS - 1)
        task_rows = dedupe_tasks(
            _task_row(r)
            for r in await rows(
                "SELECT k.id, k.title, k.planned_for, k.minutes, k.status, k.kind, k.source, k.template, "
                "k.params, k.subject_id, s.name AS subject, k.assignment_id, k.exam_id "
                "FROM study_tasks k LEFT JOIN subjects s ON s.id = k.subject_id "
                "WHERE k.planned_for BETWEEN :a AND :b ORDER BY k.planned_for, k.created_at, k.id",
                a=min(overdue_first, week_start), b=ahead_end,
            )
        )
        by_day: dict[date, list[TaskRow]] = {}
        for task in task_rows:
            by_day.setdefault(task.planned_for, []).append(task)

        today_rows = by_day.get(today, [])
        today_sum = summarise_tasks(today_rows, today)
        overdue_rows = [
            r for r in task_rows if r.planned_for < today and state_of(r, today) == "overdue"
        ]
        schedule_rows = order_tasks(overdue_rows[:MAX_OVERDUE_SHOWN] + today_rows, today)[:MAX_SCHEDULE]
        task_states = counts_by_state(overdue_rows + today_rows, today)

        study_week = []
        for i in range(WEEK_DAYS):
            d = week_start + timedelta(days=i)
            summary = summarise_tasks(by_day.get(d, []), today)
            study_week.append(
                StudyDay(date=d, minutes_done=summary.minutes_done, minutes_planned=summary.minutes_total)
            )

        active: set[date] = {
            r["d"]
            for r in await rows(
                "SELECT COALESCE((completed_at AT TIME ZONE :tz)::date, planned_for) AS d FROM study_tasks "
                "WHERE status = 'done' AND COALESCE((completed_at AT TIME ZONE :tz)::date, planned_for) >= :a "
                "UNION SELECT (finished_at AT TIME ZONE :tz)::date FROM quiz_attempts "
                "WHERE status = 'completed' AND finished_at IS NOT NULL "
                "AND (finished_at AT TIME ZONE :tz)::date >= :a",
                a=today - timedelta(days=STREAK_LOOKBACK_DAYS), tz=tz,
            )
        }

        preferences = await rows("SELECT daily_minutes, days_off FROM study_preferences")
        daily_minutes = int(preferences[0]["daily_minutes"]) if preferences else 90
        days_off = set(preferences[0]["days_off"]) if preferences else set()

        # ---- courses, quizzes, weak topics --------------------------------------------------
        subject_rows = await rows(
            """
            SELECT s.id, s.name, s.course_code, s.semester,
              (SELECT count(*) FROM materials m WHERE m.subject_id = s.id AND m.deleted_at IS NULL) AS materials,
              (SELECT count(*) FROM materials m WHERE m.subject_id = s.id AND m.deleted_at IS NULL
                 AND m.status = 'ready') AS ready,
              (SELECT count(*) FROM quiz_attempts t JOIN quizzes z ON z.id = t.quiz_id
                 WHERE z.subject_id = s.id AND t.status = 'completed' AND t.total > 0) AS attempts,
              (SELECT sum(t.points) / NULLIF(sum(t.total), 0) FROM quiz_attempts t JOIN quizzes z ON z.id = t.quiz_id
                 WHERE z.subject_id = s.id AND t.status = 'completed' AND t.total > 0) AS average
            FROM subjects s WHERE s.archived_at IS NULL ORDER BY s.updated_at DESC LIMIT 6
            """
        )

        trend_rows = await rows(
            "SELECT t.id, t.quiz_id, z.title, t.points, t.total, t.finished_at FROM quiz_attempts t "
            f"JOIN quizzes z ON z.id = t.quiz_id WHERE t.status = 'completed' AND t.total > 0 "
            f"AND {_scoped('z.subject_id')} ORDER BY t.finished_at DESC NULLS LAST LIMIT 10",
            sc=sc,
        )

        weak_rows = await rows(
            "SELECT w.*, (SELECT m.id FROM materials m WHERE m.subject_id = w.subject_id "
            "AND m.filename = w.material AND m.deleted_at IS NULL ORDER BY m.created_at DESC LIMIT 1) "
            "AS material_id FROM ("
            "SELECT z.subject_id, s.name AS subject_name, q.source->>'filename' AS material, "
            "avg(a.score) AS acc, count(*) AS n FROM quiz_answers a "
            "JOIN quiz_questions q ON q.id = a.question_id JOIN quiz_attempts t ON t.id = a.attempt_id "
            "JOIN quizzes z ON z.id = q.quiz_id JOIN subjects s ON s.id = z.subject_id "
            "WHERE a.score IS NOT NULL AND t.status = 'completed' AND q.source->>'filename' IS NOT NULL "
            f"AND s.archived_at IS NULL AND {_scoped('z.subject_id')} "
            "GROUP BY z.subject_id, s.name, q.source->>'filename' "
            "HAVING count(*) >= :n AND avg(a.score) < :below ORDER BY avg(a.score), count(*) DESC LIMIT 5"
            ") w ORDER BY w.acc, w.n DESC",
            n=WEAK_MIN_ANSWERS, below=WEAK_BELOW, sc=sc,
        )

        # ---- deadlines and assignments ------------------------------------------------------
        deadline_first, deadline_last = deadline_window(today)
        exam_rows = await rows(
            "SELECT e.id, e.title, e.exam_on AS due, s.name AS subject FROM exams e "
            f"LEFT JOIN subjects s ON s.id = e.subject_id WHERE e.exam_on BETWEEN :a AND :b "
            f"AND {_scoped('e.subject_id')}",
            a=today, b=deadline_last, sc=sc,
        )
        assignment_rows = await rows(
            "SELECT a.id, a.title, (a.due_at AT TIME ZONE :tz)::date AS due, s.name AS subject "
            "FROM assignments a LEFT JOIN subjects s ON s.id = a.subject_id "
            "WHERE a.status <> 'done' AND a.due_at IS NOT NULL "
            "AND (a.due_at AT TIME ZONE :tz)::date BETWEEN :a AND :b "
            f"AND {_scoped('a.subject_id')}",
            tz=tz, a=deadline_first, b=deadline_last, sc=sc,
        )
        panel_first, panel_last = assignment_window(today)
        due_rows = await rows(
            "SELECT a.id, a.title, a.status, (a.due_at AT TIME ZONE :tz)::date AS due, s.name AS subject "
            "FROM assignments a LEFT JOIN subjects s ON s.id = a.subject_id "
            "WHERE a.status <> 'done' AND a.due_at IS NOT NULL "
            "AND (a.due_at AT TIME ZONE :tz)::date BETWEEN :a AND :b "
            f"AND {_scoped('a.subject_id')} ORDER BY a.due_at LIMIT 8",
            tz=tz, a=panel_first, b=panel_last, sc=sc,
        )

        # The week ahead is part of the student's day, so like the planner it is not scoped.
        ahead_exams = await rows(
            "SELECT id, title, exam_on AS d FROM exams WHERE exam_on BETWEEN :a AND :b", a=today, b=ahead_end
        )
        ahead_assignments = await rows(
            "SELECT id, title, (due_at AT TIME ZONE :tz)::date AS d FROM assignments WHERE status <> 'done' "
            "AND due_at IS NOT NULL AND (due_at AT TIME ZONE :tz)::date BETWEEN :a AND :b",
            tz=tz, a=today, b=ahead_end,
        )

        # ---- documents, activity, chats -----------------------------------------------------
        document_rows = await rows(
            "SELECT m.id, m.filename, m.kind, m.status, m.subject_id, s.name AS subject, m.module, "
            "COALESCE(m.last_opened_at, m.created_at) AS at, "
            "(CASE WHEN m.last_opened_at IS NULL THEN 'added' ELSE 'opened' END) AS reason "
            "FROM materials m JOIN subjects s ON s.id = m.subject_id "
            f"WHERE m.deleted_at IS NULL AND s.archived_at IS NULL AND {_scoped('m.subject_id')} "
            "ORDER BY COALESCE(m.last_opened_at, m.created_at) DESC LIMIT 8",
            sc=sc,
        )

        activity_rows = await rows(
            f"""
            SELECT e.kind, e.ref, e.title, e.detail, e.at, e.subject_id, e.day, s.name AS subject FROM (
              SELECT 'chat' AS kind, c.id::text AS ref, c.title, NULL::text AS detail,
                     c.updated_at AS at, c.subject_id, NULL::date AS day FROM conversations c
              UNION ALL
              SELECT 'quiz', t.id::text, z.title, round(100 * t.points / t.total)::int::text,
                     t.finished_at, z.subject_id, NULL::date
                FROM quiz_attempts t JOIN quizzes z ON z.id = t.quiz_id
                WHERE t.status = 'completed' AND t.total > 0 AND t.finished_at IS NOT NULL
              UNION ALL
              SELECT 'material', m.id::text, m.filename, m.kind, m.created_at, m.subject_id, NULL::date
                FROM materials m JOIN subjects ms ON ms.id = m.subject_id
                WHERE m.deleted_at IS NULL AND ms.archived_at IS NULL
              UNION ALL
              SELECT 'task', k.id::text, k.title, k.minutes::text, k.completed_at, k.subject_id, k.planned_for
                FROM study_tasks k WHERE k.status = 'done' AND k.completed_at IS NOT NULL
              UNION ALL
              SELECT 'assignment', a.id::text, a.title, r.kind, r.finished_at, a.subject_id, NULL::date
                FROM assignment_runs r JOIN assignments a ON a.id = r.assignment_id
                WHERE r.status = 'ready' AND r.finished_at IS NOT NULL
            ) e LEFT JOIN subjects s ON s.id = e.subject_id
            WHERE {_scoped("e.subject_id")}
            ORDER BY e.at DESC LIMIT 12
            """,
            sc=sc,
        )

        chat_rows = await rows(
            f"SELECT id, title, updated_at FROM conversations WHERE {_scoped('subject_id')} "
            "ORDER BY updated_at DESC LIMIT 4",
            sc=sc,
        )

        # ---- what a new student still has to do (never scoped: it is about the account) -----
        basics = (
            await rows(
                """
                SELECT
                  (SELECT count(*) FROM subjects WHERE archived_at IS NULL) AS courses,
                  (SELECT count(*) FROM materials m JOIN subjects s ON s.id = m.subject_id
                     WHERE m.deleted_at IS NULL AND s.archived_at IS NULL) AS materials,
                  (SELECT count(*) FROM quiz_attempts WHERE status = 'completed' AND total > 0) AS attempts,
                  (SELECT count(*) FROM conversations) AS chats,
                  (SELECT count(*) FROM provider_keys) AS keys
                """
            )
        )[0]

    steps = setup_steps(
        SetupFacts(
            courses=int(basics["courses"]), materials=int(basics["materials"]),
            quiz_attempts=int(basics["attempts"]), conversations=int(basics["chats"]),
            has_institution=bool((user.institution_name or "").strip()),
            provider_keys=int(basics["keys"]),
            first_course_id=course_rows[0]["id"] if course_rows else None,
        )
    )
    setup = Setup(
        show=needs_setup(steps), done=sum(1 for s in steps if s.done), total=len(steps),
        steps=[SetupStepOut(key=s.key, done=s.done, href=s.href) for s in steps],
    )

    deadlines = sorted(
        [Deadline(kind="exam", id=r["id"], title=r["title"], subject_name=r["subject"], on=r["due"],
                  days_left=logic_days_left(r["due"], today), href=deadline_href("exam", r["id"], r["due"]))
         for r in exam_rows]
        + [Deadline(kind="assignment", id=r["id"], title=r["title"], subject_name=r["subject"], on=r["due"],
                    days_left=logic_days_left(r["due"], today),
                    href=deadline_href("assignment", r["id"], r["due"]))
           for r in assignment_rows],
        key=lambda d: (d.on, d.kind),
    )[:6]

    week = []
    for offset in range(WEEK_DAYS):
        d = today + timedelta(days=offset)
        summary = summarise_tasks(by_day.get(d, []), today)
        week.append(
            WeekDay(
                date=d,
                minutes_planned=summary.minutes_total,
                minutes_done=summary.minutes_done,
                tasks=summary.total,
                day_off=d.weekday() in days_off,
                markers=[WeekMarker(kind="exam", title=r["title"], href=deadline_href("exam", r["id"], d))
                         for r in ahead_exams if r["d"] == d]
                + [WeekMarker(kind="assignment", title=r["title"],
                              href=deadline_href("assignment", r["id"], d))
                   for r in ahead_assignments if r["d"] == d],
                href=planner_href(d),
            )
        )

    return DashboardOut(
        course=course_out,
        daily_minutes=daily_minutes,
        schedule=[_schedule_out(r, today) for r in schedule_rows],
        week=week,
        recent_documents=[
            RecentDocument(id=r["id"], filename=r["filename"], kind=r["kind"], status=r["status"],
                           subject_id=r["subject_id"], subject_name=r["subject"], module=r["module"],
                           at=r["at"], reason=r["reason"],
                           href=course_href(r["subject_id"], doc=r["id"]))
            for r in document_rows
        ],
        assignments_due=[
            AssignmentDue(id=r["id"], title=r["title"], subject_name=r["subject"], status=r["status"],
                          due_on=r["due"], days_left=logic_days_left(r["due"], today),
                          href=assignment_href(r["id"]))
            for r in due_rows
        ],
        activity=[
            ActivityItem(kind=r["kind"], title=r["title"],
                         detail=(f"{r['detail']}%" if r["kind"] == "quiz" else r["detail"]),
                         subject_name=r["subject"], at=r["at"],
                         href=activity_href(r["kind"], r["ref"], subject_id=r["subject_id"], day=r["day"]))
            for r in activity_rows
        ],
        today=today,
        stats=DashStats(
            subjects=int(figures["courses"]), materials=figures["docs"], materials_ready=figures["ready"],
            quiz_attempts=figures["attempts"], quiz_average=quiz_average,
            revision_due=figures["due"], conversations=figures["chats"],
        ),
        streak_days=streak(active, today),
        today_tasks=TodayTasks(
            total=today_sum.total, done=today_sum.done,
            minutes_total=today_sum.minutes_total, minutes_done=today_sum.minutes_done,
        ),
        subjects=[
            DashSubject(
                id=r["id"], name=r["name"], course_code=r["course_code"], semester=r["semester"],
                materials=r["materials"], materials_ready=r["ready"], quiz_attempts=r["attempts"],
                quiz_average=round(float(r["average"]), 4) if r["average"] is not None else None,
            )
            for r in subject_rows
        ],
        study_week=study_week,
        quiz_trend=[
            TrendPoint(attempt_id=r["id"], quiz_id=r["quiz_id"], title=r["title"],
                       percent=average(r["points"], r["total"]) or 0.0, finished_at=r["finished_at"],
                       href=attempt_href(r["id"]))
            for r in reversed(trend_rows)
        ],
        weak_topics=[
            WeakTopic(subject_id=r["subject_id"], subject_name=r["subject_name"], material=r["material"],
                      accuracy=round(float(r["acc"]), 4), answers=int(r["n"]),
                      material_id=r["material_id"],
                      href=weak_topic_href(r["subject_id"], r["material_id"]))
            for r in weak_rows
        ],
        deadlines=deadlines,
        recent_chats=[
            RecentChat(id=r["id"], title=r["title"], updated_at=r["updated_at"], href=chat_href(r["id"]))
            for r in chat_rows
        ],
        scope="course" if chosen is not None else "all",
        overview=overview,
        task_states=task_states,
        setup=setup,
    )

# ---- from routes_stats: Small counts for the dashboard.

stats_router = APIRouter(tags=["stats"])


class StatsOut(BaseModel):
    subjects: int
    materials: int
    materials_ready: int


@stats_router.get("/stats", response_model=StatsOut)
async def get_stats(_user: AuthUser, db: UserDbDep) -> StatsOut:
    async with db.session() as session:
        row = (
            (
                await session.execute(
                    text(
                        """
                        SELECT
                          (SELECT count(*) FROM subjects WHERE archived_at IS NULL) AS subjects,
                          (SELECT count(*) FROM materials WHERE deleted_at IS NULL) AS materials,
                          (SELECT count(*) FROM materials
                             WHERE deleted_at IS NULL AND status = 'ready') AS materials_ready
                        """
                    )
                )
            )
            .mappings()
            .one()
        )
    return StatsOut(**row)

# ---- from routes_notifications: The bell in the top bar: things the student should know about, worked out from their own data.

notifications_router = APIRouter(tags=["notifications"])

Severity = Literal["info", "warning", "danger"]
EXAM_WINDOW_DAYS = 7
ASSIGNMENT_WINDOW_DAYS_routes = 3
OVERDUE_WINDOW_DAYS = 14
MAX_ITEMS = 30


class NotificationOut(BaseModel):
    key: str
    kind: Literal[
        "exam_soon", "assignment_due", "assignment_overdue", "revision_due",
        "material_failed", "calendar_reconnect", "tasks_today",
    ]
    severity: Severity
    params: dict[str, Any]
    href: str
    read: bool


class NotificationsOut(BaseModel):
    unread: int
    items: list[NotificationOut]


class MarkRead(BaseModel):
    keys: list[str] = Field(min_length=1, max_length=100)


def _exam_bucket(days: int) -> str:
    return "d1" if days <= 1 else "d3" if days <= 3 else "d7"


async def build_notifications(user: AuthUser, session: Any) -> list[dict[str, Any]]:
    """Every current notification (unread or not), most urgent first."""
    today: date = local_today(user.timezone, datetime.now(UTC))
    out: list[dict[str, Any]] = []

    exams = (
        await session.execute(
            text(
                "SELECT e.id, e.title, e.exam_on, s.name AS subject FROM exams e "
                "LEFT JOIN subjects s ON s.id = e.subject_id "
                "WHERE e.exam_on BETWEEN :a AND :b ORDER BY e.exam_on"
            ),
            {"a": today, "b": today + timedelta(days=EXAM_WINDOW_DAYS)},
        )
    ).mappings().all()
    for row in exams:
        days = (row["exam_on"] - today).days
        out.append({
            "key": f"exam:{row['id']}:{_exam_bucket(days)}", "kind": "exam_soon",
            "severity": "danger" if days <= 1 else "warning",
            "params": {"title": row["title"], "days": days, "subject": row["subject"] or ""},
            "href": "/planner", "rank": days,
        })

    assignments = (
        await session.execute(
            text(
                "SELECT id, title, (due_at AT TIME ZONE :tz)::date AS due FROM assignments "
                "WHERE status <> 'done' AND due_at IS NOT NULL "
                "AND (due_at AT TIME ZONE :tz)::date BETWEEN :a AND :b ORDER BY due_at"
            ),
            {"tz": user.timezone, "a": today - timedelta(days=OVERDUE_WINDOW_DAYS),
             "b": today + timedelta(days=ASSIGNMENT_WINDOW_DAYS_routes)},
        )
    ).mappings().all()
    for row in assignments:
        days = (row["due"] - today).days
        overdue = days < 0
        out.append({
            "key": f"assignment:{row['id']}:{'over' if overdue else 'd1' if days <= 1 else 'd3'}",
            "kind": "assignment_overdue" if overdue else "assignment_due",
            "severity": "danger" if overdue or days <= 1 else "warning",
            "params": {"title": row["title"], "days": abs(days)},
            "href": f"/assignments/{row['id']}", "rank": days - 1000 if overdue else days,
        })

    due_cards = (
        await session.execute(
            text(f"SELECT count(*) FROM revision_cards c WHERE {CARD_DUE_SQL}"),
            {"tz": local_zone(user.timezone).key},
        )
    ).scalar_one()
    if due_cards:
        out.append({
            "key": f"revision:{today.isoformat()}", "kind": "revision_due", "severity": "info",
            "params": {"count": int(due_cards)}, "href": "/quizzes", "rank": 50,
        })

    failed = (
        await session.execute(
            text(
                "SELECT id, filename, subject_id FROM materials WHERE deleted_at IS NULL "
                "AND status = 'failed' AND updated_at > now() - interval '7 days' "
                "ORDER BY updated_at DESC LIMIT 5"
            )
        )
    ).mappings().all()
    for row in failed:
        out.append({
            "key": f"material:{row['id']}", "kind": "material_failed", "severity": "warning",
            "params": {"filename": row["filename"]}, "href": f"/subjects/{row['subject_id']}", "rank": 60,
        })

    reconnect = (await session.execute(text("SELECT needs_reconnect FROM google_calendar_links"))).scalar()
    if reconnect:
        out.append({
            "key": "calendar:reconnect", "kind": "calendar_reconnect", "severity": "warning",
            "params": {}, "href": "/calendar", "rank": 55,
        })

    tasks = (
        await session.execute(
            text("SELECT count(*) AS n, COALESCE(sum(minutes), 0) AS m FROM study_tasks "
                 "WHERE planned_for = :d AND status = 'todo'"),
            {"d": today},
        )
    ).mappings().one()
    if tasks["n"]:
        out.append({
            "key": f"tasks:{today.isoformat()}", "kind": "tasks_today", "severity": "info",
            "params": {"count": int(tasks["n"]), "minutes": int(tasks["m"])}, "href": "/planner", "rank": 70,
        })

    out.sort(key=lambda item: item["rank"])
    return out[:MAX_ITEMS]


@notifications_router.get("/notifications", response_model=NotificationsOut)
async def list_notifications(user: AuthUser, db: UserDbDep) -> NotificationsOut:
    async with db.session() as session:
        built = await build_notifications(user, session)
        keys = [item["key"] for item in built]
        read = set()
        if keys:
            read = {
                row[0] for row in (
                    await session.execute(
                        text("SELECT key FROM notification_reads WHERE key = ANY(:keys)"), {"keys": keys}
                    )
                ).all()
            }
    items = [NotificationOut(**{k: v for k, v in item.items() if k != "rank"}, read=item["key"] in read) for item in built]
    return NotificationsOut(unread=sum(not i.read for i in items), items=items)


async def _mark(user: AuthUser, db: UserDbDep, keys: list[str]) -> None:
    async with db.session() as session:
        for key in keys:
            await session.execute(
                text("INSERT INTO notification_reads (user_id, key) VALUES (CAST(:u AS uuid), :k) "
                     "ON CONFLICT (user_id, key) DO NOTHING"),
                {"u": str(user.id), "k": key[:200]},
            )


@notifications_router.post("/notifications/read", status_code=204)
async def mark_read(body: MarkRead, user: AuthUser, db: UserDbDep) -> Response:
    await _mark(user, db, body.keys)
    return Response(status_code=204)


@notifications_router.post("/notifications/read-all", status_code=204)
async def mark_all_read(user: AuthUser, db: UserDbDep) -> Response:
    async with db.session() as session:
        keys = [item["key"] for item in await build_notifications(user, session)]
    if keys:
        await _mark(user, db, keys)
    return Response(status_code=204)
