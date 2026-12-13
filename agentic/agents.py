"""agentic.agents: merged from 11 files of the old `mindnest` package.

Sections below keep the original file names in their banners."""

import hashlib
import json
import re
import time
import operator
import asyncio
import logging
from typing import Any, Literal, Annotated, TypedDict
from pydantic import BaseModel, Field, ValidationError
from datetime import UTC, date, datetime, timedelta
from datetime import time as dt_time
from uuid import UUID
from langchain_core.messages import (
    HumanMessage,
    AnyMessage,
    BaseMessage,
    RemoveMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.runnables import RunnableConfig
from langgraph.types import interrupt, Command
from sqlalchemy import text
from collections.abc import Hashable, AsyncIterator
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import REMOVE_ALL_MESSAGES, add_messages
from dataclasses import dataclass, field

from agentic.runtime import (
    AgentContext,
    ToolFailure,
    agent_tool,
    AgentSpec,
    PreparedAgent as Prepared,
    base_prompt,
    chat_messages,
    earlier_work,
    register,
    PlanStep,
    via_route,
    AGENTS,
    AgentError,
    ask,
    message_text,
    run_model,
    agent_lines,
    FALLBACK,
    decide,
    open_checkpointer,
    RunTracing,
)
from backend.core import local_zone, local_today, PROVIDERS
from backend import (
    assignments as assignment_routes,
    planner as planner_routes,
    quizzes as quiz_routes,
)
from agentic.mcp import EventEdits, EventIn, apply_edits, CalendarToolError
from rag.retrieve import (
    format_numbered_sources,
    Passage,
    retrieve,
    CHAT_EXTRAS,
    NO_SOURCES,
    SYSTEM_TEMPLATE,
    attachments_section,
    language_rule,
    memory_section,
    retrieval_query,
)
from backend.planner import DEFAULT_HORIZON, MAX_HORIZON, MIN_HORIZON
from backend.quizzes import (
    DIFFICULTIES,
    MAX_QUESTIONS,
    MIN_QUESTIONS,
    QUESTION_TYPES,
    looks_like_prose,
)
from agentic import runtime as runs
from agentic.critic import review
from agentic.safety import Judge, refusal_text, tool_refusal


# ==================================================================================================
# agents/specialists/common.py
#
# Tools shared by several agents.
# ==================================================================================================

class SearchArgs(BaseModel):
    query: str = Field(description="What to look for, written as a specific search phrase.", max_length=300)
    subject: str | None = Field(default=None, description="Optional subject name to search in. Leave out to use the chat's subject, or all subjects.")


async def _search(ctx: AgentContext, query: str, subject: str | None = None) -> str:
    scope: Any = "default"
    if subject:
        found = ctx.find_subject(subject)
        if found is None:
            raise ToolFailure(f"No single subject matches '{subject}'. The student's subjects are: {ctx.subject_names()}.")
        scope = found.id
    result = await ctx.search(query, scope)
    extra = f"\n\n{result.notes}" if result.notes else ""
    if not result.text:
        return "No passages in the student's materials match this search." + extra
    note = "" if not result.degraded else "(Meaning search was unavailable, so this used word matching only.)\n"
    return f"{note}SOURCES:\n{result.text}{extra}"


class NoArgs(BaseModel):
    pass


async def _list_subjects(ctx: AgentContext) -> str:
    if not ctx.subjects:
        return "The student has no subjects yet."
    return "\n".join(f"- {s.name}: {s.ready_materials} processed file(s)" for s in ctx.subjects)


def list_subjects_tool(ctx: AgentContext, agent: str) -> Any:
    return agent_tool(
        ctx, agent, "list_subjects",
        "List the student's subjects and how many processed files each has.",
        NoArgs, _list_subjects, lambda a: "", untrusted=True,
    )


def today_line(ctx: AgentContext) -> str:
    """Today's date where the student lives, so "next Friday" can be turned into a date."""
    from datetime import UTC
    from datetime import datetime

    from backend.core import local_today

    today = local_today(ctx.user.timezone, datetime.now(UTC))
    return f"Today is {today.isoformat()} ({today.strftime('%A')}) where the student lives."


def search_materials_tool(ctx: AgentContext, agent: str) -> Any:
    return agent_tool(
        ctx, agent, "search_materials",
        "Search the student's own uploaded materials (notes, slides, PDFs) for passages about a "
        "topic. Returns numbered <source> passages. Cite them with their number in square "
        "brackets, like [3].",
        SearchArgs, _search, lambda a: a.get("query", ""), untrusted=False,
    )


# ==================================================================================================
# agents/specialists/assignment.py
#
# The Assignment agent: keeps track of assignments and gets coaching help on them.
#
# The help (a breakdown, an outline, feedback on a draft) is written in the background by the same
# worker as on the Assignments page and is built to coach, not to write the assignment for the
# student. This agent starts that job and shows a card that fills in when the result is ready.
# ==================================================================================================

ROLE = """You help the student keep track of their assignments and get coaching on them.

- {today}
- To see their assignments call list_assignments. To read one, call get_assignment.
- To save a new assignment call add_assignment (title, brief, subject, due date). To change one, or to \\
save a draft the student pasted, call update_assignment.
- For help call get_help with a kind: "breakdown" (split the task into steps), "outline" (a structure \\
for the answer) or "feedback" (comments on the student's draft; needs a saved draft). It runs in the \\
background and a card shows the result when it is ready; say so in one sentence and do not wait.
- You coach. You never write the assignment, the essay or the solution for the student, even if \\
asked. Offer a breakdown, an outline, or feedback on their own draft instead.
- Never say something was saved or started unless a tool result confirms it. Never invent ids."""


def _id(value: str) -> UUID:
    try:
        return UUID(value)
    except ValueError as exc:
        raise ToolFailure("That is not a valid assignment id. Use an id from list_assignments.") from exc


def _due(ctx: AgentContext, day: date | None) -> datetime | None:
    """A due day means the end of that day where the student lives."""
    if day is None:
        return None
    return datetime.combine(day, dt_time(23, 59), tzinfo=local_zone(ctx.user.timezone)).astimezone(UTC)


def _subject_id(ctx: AgentContext, subject: str | None) -> UUID | None:
    if not subject:
        return None
    found = ctx.find_subject(subject)
    if found is None:
        raise ToolFailure(f"No subject matches '{subject}'. Their subjects are: {ctx.subject_names()}.")
    return found.id


async def _list_assignments(ctx: AgentContext) -> str:
    rows = await via_route(assignment_routes.list_assignments(ctx.user, ctx.db))
    if not rows:
        return "The student has no assignments saved."
    return "\n".join(
        f"- id {a.id} | {a.title} | {a.status} | due {a.due_at.date().isoformat() if a.due_at else 'no date'}"
        f" | brief: {'yes' if a.has_brief else 'no'} | draft: {'yes' if a.has_draft else 'no'}"
        + (f" | {a.subject_name}" if a.subject_name else "")
        for a in rows[:40]
    )


class AssignmentIdArgs(BaseModel):
    assignment_id: str = Field(description="An assignment id from list_assignments.")


async def _get_assignment(ctx: AgentContext, assignment_id: str) -> str:
    a = await via_route(assignment_routes.get_assignment(_id(assignment_id), ctx.user, ctx.db))
    ctx.emit({"type": "card", "kind": "assignment", "data": {
        "id": str(a.id), "title": a.title, "status": a.status, "subject": a.subject_name,
        "due_at": a.due_at.isoformat() if a.due_at else None}})
    brief = a.brief[:3000] or "(no brief saved)"
    draft = a.draft[:3000] or "(no draft saved)"
    return f"Assignment '{a.title}' ({a.status}).\nBRIEF:\n{brief}\nDRAFT:\n{draft}"


class AddArgs(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    brief: str = Field(default="", max_length=8000, description="The task description, if the student gave it.")
    subject: str | None = None
    due: date | None = Field(default=None, description="Due day, YYYY-MM-DD.")


async def _add_assignment(
    ctx: AgentContext, title: str, brief: str = "", subject: str | None = None, due: date | None = None
) -> str:
    body = assignment_routes.AssignmentIn(
        title=title, brief=brief, subject_id=_subject_id(ctx, subject), due_at=_due(ctx, due))
    a = await via_route(assignment_routes.create_assignment(body, ctx.user, ctx.db, ctx.limiter))
    ctx.emit({"type": "card", "kind": "assignment", "data": {
        "id": str(a.id), "title": a.title, "status": a.status, "subject": a.subject_name,
        "due_at": a.due_at.isoformat() if a.due_at else None}})
    return f"Assignment saved: id {a.id}, '{a.title}'."


class UpdateArgs(BaseModel):
    assignment_id: str
    title: str | None = Field(default=None, min_length=1, max_length=120)
    brief: str | None = Field(default=None, max_length=8000)
    draft: str | None = Field(default=None, max_length=20000, description="The student's own draft, exactly as pasted.")
    due: date | None = Field(default=None, description="New due day, YYYY-MM-DD.")
    status: Literal["todo", "in_progress", "done"] | None = None


async def _update_assignment(
    ctx: AgentContext, assignment_id: str, title: str | None = None, brief: str | None = None,
    draft: str | None = None, due: date | None = None, status: str | None = None,
) -> str:
    changes: dict[str, Any] = {}
    for name, value in (("title", title), ("brief", brief), ("draft", draft), ("status", status)):
        if value is not None:
            changes[name] = value
    if due is not None:
        changes["due_at"] = _due(ctx, due)
    if not changes:
        raise ToolFailure("Nothing to change.")
    body = assignment_routes.AssignmentPatch(**changes)
    a = await via_route(assignment_routes.update_assignment(_id(assignment_id), body, ctx.user, ctx.db))
    return f"Assignment updated: '{a.title}' is {a.status}; changed: {', '.join(changes)}."


class HelpArgs(BaseModel):
    assignment_id: str
    kind: Literal["breakdown", "outline", "feedback"]


async def _get_help(ctx: AgentContext, assignment_id: str, kind: str) -> str:
    aid = _id(assignment_id)
    body = assignment_routes.RunIn(kind=kind, language=ctx.user.answer_language or ctx.user.ui_language,  # type: ignore[arg-type]
                                   provider=ctx.provider, model=ctx.model or None)  # type: ignore[arg-type]
    run = await via_route(assignment_routes.start_run(aid, body, ctx.user, ctx.db, ctx.queue, ctx.limiter))
    a = await via_route(assignment_routes.get_assignment(aid, ctx.user, ctx.db))
    ctx.emit({"type": "card", "kind": "assignment_run", "data": {
        "assignment_id": str(aid), "run_id": str(run.id), "kind": kind, "title": a.title}})
    return f"A {kind} for '{a.title}' is being written (run {run.id}). A card shows it when ready."


def assignment_tools(ctx: AgentContext) -> list[Any]:
    return [
        agent_tool(ctx, "assignment", "list_assignments", "List the student's assignments.", NoArgs, _list_assignments, lambda a: ""),
        agent_tool(ctx, "assignment", "get_assignment", "Read one assignment with its brief and draft.", AssignmentIdArgs,
                   _get_assignment, lambda a: a.get("assignment_id", "")),
        agent_tool(ctx, "assignment", "add_assignment", "Save a new assignment.", AddArgs, _add_assignment,
                   lambda a: a.get("title", "")),
        agent_tool(ctx, "assignment", "update_assignment", "Change an assignment, or save the student's draft.", UpdateArgs,
                   _update_assignment, lambda a: ", ".join(k for k in ("title", "brief", "draft", "due", "status") if a.get(k) is not None)),
        agent_tool(ctx, "assignment", "get_help", "Start a coaching breakdown, outline, or feedback on the draft (written in the background).",
                   HelpArgs, _get_help, lambda a: a.get("kind", "")),
        list_subjects_tool(ctx, "assignment"),
    ]


async def prepare(
    ctx: AgentContext, step: PlanStep, results: list[dict[str, Any]], config: RunnableConfig
) -> Prepared:
    system = base_prompt(ctx, "assignment agent", ROLE.format(today=today_line(ctx)),
                         f"\nThe student's subjects: {ctx.subject_names()}." + earlier_work(results))
    return Prepared(system, [*chat_messages(ctx.history), HumanMessage(ctx.question)])


register(
    AgentSpec(
        "assignment", "assignment agent",
        "saves and updates assignments and drafts, and starts coaching help on them (a breakdown, "
        "an outline, or feedback on the student's own draft). It never writes the assignment.",
        prepare, assignment_tools,
    )
)


# ==================================================================================================
# agents/specialists/calendar.py
#
# The Calendar agent: shows, adds, moves and removes events on the student's Google Calendar.
#
# Everything goes through the calendar MCP server (see calendar_gateway), never straight to Google.
# It works on one calendar only: "MindNest AI", which MindNest made inside the student's own Google
# Calendar. Google's permission (`calendar.app.created`) does not let MindNest see or change
# anything else there.
#
# Changing the calendar needs the student's yes. Each add, move or remove builds a proposal and
# PAUSES the run (langgraph `interrupt`); the chat shows the proposal as a card with Approve,
# Edit and Cancel. Nothing is sent to Google until the student approves, and what is sent is what
# the card showed (plus any edits they made). Reading the calendar needs no approval.
# ==================================================================================================

MAX_LISTED = 25
MAX_DAYS = 31

ROLE_calendar = """You manage the student's Google Calendar: you can show it, add events, move events and \\
remove events. You work only on the calendar named "MindNest AI" that MindNest made in their Google \\
Calendar. You cannot see or change their other calendars or events, so never claim to know what else \\
is in their day.

- {today} Turn words like "tomorrow" or "next Friday" into YYYY-MM-DD yourself. If the date or the \\
time is missing or unclear, ask ONE short question first. A time is HH:MM on a 24-hour clock; leave \\
it out for an all-day event. The default length is 60 minutes.
- To see events use list_events (it shows a card, so do not repeat every event in your reply; \\
summarise in a sentence).
- To add use add_event, to change an event use move_event (you need its id: call list_events first), \\
to delete use remove_event. Each of these pauses so the student can approve; the card with the \\
Approve button is shown to them by the app. Ask for ONE change at a time and wait for the result \\
before the next.
- If the tool result says the student approved, say in one sentence what is now on their calendar. \\
If it says they declined, say it is not added and offer to change it. If it says it failed, say \\
plainly what did not work. Never say something was added, moved or removed unless a tool result \\
confirms it.
- If Google Calendar is not connected, tell the student to connect it on the Calendar page. Do not \\
repeat links.
- Never invent event ids: use the ids from tool results."""


# ------------------------------------------------------------------------------ helpers


def _today(ctx: AgentContext) -> date:
    return local_today(ctx.user.timezone, datetime.now(UTC))


def _zone(ctx: AgentContext) -> str:
    return local_zone(ctx.user.timezone).key


def _shown(event: EventIn) -> dict[str, Any]:
    return {
        "summary": event.summary, "description": event.description, "day": event.day.isoformat(),
        "start_time": event.start_time, "minutes": event.minutes, "all_day": event.all_day,
        "timezone": event.timezone,
    }


def _problem(exc: ValidationError) -> ToolFailure:
    parts = [f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()[:4]]
    return ToolFailure("The event is not valid (" + "; ".join(parts) + "). Fix it or ask the student.")


def _failure(ctx: AgentContext, exc: CalendarToolError) -> ToolFailure:
    """What the model is told when the calendar server could not do it."""
    code = exc.code
    if code in ("gcal_not_connected", "gcal_reconnect"):
        ctx.emit({"type": "card", "kind": "calendar_connect",
                  "data": {"reason": "not_connected" if code == "gcal_not_connected" else "reconnect"}})
        return ToolFailure(
            "Google Calendar is not connected." if code == "gcal_not_connected"
            else "Google Calendar needs to be connected again. "
            "Tell the student to connect it on the Calendar page; a button is shown."
        )
    messages = {
        "not_found": "That event is no longer on the calendar.",
        "rate_limited": "Google is busy. Ask the student to try again in a minute.",
        "google_403": "Google refused. The Google Calendar API may not be switched on for this app.",
        "invalid_request": "The calendar service did not accept that request.",
    }
    return ToolFailure(messages.get(code, "The calendar could not be reached right now. Try again later."))


async def _require_calendar(ctx: AgentContext) -> None:
    try:
        status = await ctx.gateway().status(ctx.user.id)
    except CalendarToolError as exc:
        raise _failure(ctx, exc) from exc
    if not status.get("connected"):
        raise _failure(ctx, CalendarToolError("gcal_not_connected"))
    if status.get("needs_reconnect"):
        raise _failure(ctx, CalendarToolError("gcal_reconnect"))
    if not status.get("has_calendar"):
        try:
            await ctx.gateway().ensure_calendar(ctx.user.id)
        except CalendarToolError as exc:
            raise _failure(ctx, exc) from exc


def _proposal_id(ctx: AgentContext, action: str, payload: dict[str, Any]) -> str:
    """The same request always gets the same id, also when the tool runs again after the pause."""
    raw = json.dumps({"run": str(ctx.run_id), "action": action, **payload}, sort_keys=True, default=str)
    return hashlib.sha1(raw.encode()).hexdigest()[:16]  # noqa: S324 (an id, not security)


def _ask(ctx: AgentContext, tool: str, summary: str, proposal: dict[str, Any]) -> tuple[bool, EventEdits | None]:
    """Pause the run and wait for the student. Everything before this line runs again when the run
    resumes, so nothing before it may change anything. Returns (approved, edits)."""
    ctx.emit({"type": "step", "id": ctx.step_id, "agent": "calendar", "tool": tool, "summary": summary[:200],
              "status": "waiting"})
    answer = interrupt({"kind": "calendar_proposal", "proposal": proposal})
    if not isinstance(answer, dict) or not answer.get("approved"):
        return False, None
    raw = answer.get("edits")
    try:
        return True, EventEdits.model_validate(raw) if raw else None
    except ValidationError as exc:
        raise ToolFailure("The student's changes were not valid: " + str(exc.errors()[0]["msg"])) from exc


def _settle(ctx: AgentContext, proposal_id: str, status: str, **extra: Any) -> None:
    ctx.emit({"type": "card_update", "proposal_id": proposal_id, "status": status, **extra})


def _done_event(raw: dict[str, Any]) -> dict[str, Any]:
    return {k: raw.get(k) for k in ("id", "summary", "day", "start_time", "minutes", "all_day", "link")}


def _line(e: dict[str, Any]) -> str:
    when = f"{e['day']} all day" if e.get("all_day") else f"{e['day']} {e['start_time']} ({e['minutes']} min)"
    return f"- id {e['id']} | {when} | {e['summary']}"


# ------------------------------------------------------------------------------ reading


async def _status(ctx: AgentContext) -> str:
    try:
        status = await ctx.gateway().status(ctx.user.id)
    except CalendarToolError as exc:
        raise _failure(ctx, exc) from exc
    if not status.get("connected"):
        ctx.emit({"type": "card", "kind": "calendar_connect", "data": {"reason": "not_connected"}})
        return "Google Calendar is not connected. The student can connect it on the Calendar page."
    if status.get("needs_reconnect"):
        ctx.emit({"type": "card", "kind": "calendar_connect", "data": {"reason": "reconnect"}})
        return "Google Calendar needs to be connected again on the Calendar page."
    return "Google Calendar is connected. Events are kept on a calendar named MindNest AI."


class ListArgs(BaseModel):
    start: date | None = Field(default=None, description="First day, YYYY-MM-DD. Default: today.")
    end: date | None = Field(default=None, description=f"Last day, YYYY-MM-DD, at most {MAX_DAYS} days after start. Default: 6 days after start.")


async def _list_events(ctx: AgentContext, start: date | None = None, end: date | None = None) -> str:
    first = start or _today(ctx)
    last = end or first + timedelta(days=6)
    if last < first or (last - first).days > MAX_DAYS:
        raise ToolFailure(f"The range must be between 1 and {MAX_DAYS} days.")
    await _require_calendar(ctx)
    try:
        events = await ctx.gateway().list_events(ctx.user.id, first.isoformat(), last.isoformat(), _zone(ctx), MAX_LISTED)
    except CalendarToolError as exc:
        raise _failure(ctx, exc) from exc
    ctx.emit({"type": "card", "kind": "calendar_events", "data": {
        "start": first.isoformat(), "end": last.isoformat(), "events": [_done_event(e) for e in events]}})
    if not events:
        return f"There are no events on the MindNest AI calendar from {first} to {last}. (Other Google calendars cannot be seen.)"
    note = f" Only the first {MAX_LISTED} are shown." if len(events) >= MAX_LISTED else ""
    return f"Events on the MindNest AI calendar from {first} to {last}:\n" + "\n".join(_line(e) for e in events) + note


# ------------------------------------------------------------------------------ changing


class AddArgs_calendar(BaseModel):
    summary: str = Field(description="The event title.", min_length=1, max_length=200)
    day: date = Field(description="The day, YYYY-MM-DD.")
    start_time: str = Field(default="", description="HH:MM on a 24-hour clock. Leave empty for an all-day event.", max_length=5)
    minutes: int = Field(default=60, ge=5, le=1440, description="Length in minutes (ignored for all-day events).")
    description: str = Field(default="", max_length=2000)


def _check_future(ctx: AgentContext, day: date) -> None:
    if day < _today(ctx):
        raise ToolFailure(f"{day} is in the past. Ask the student for a day from today ({_today(ctx)}) on.")


async def _add_event(
    ctx: AgentContext, summary: str, day: date, start_time: str = "", minutes: int = 60, description: str = ""
) -> str:
    try:
        event = EventIn(summary=summary, description=description, day=day, start_time=start_time,
                        minutes=minutes, timezone=_zone(ctx))
    except ValidationError as exc:
        raise _problem(exc) from exc
    _check_future(ctx, day)
    await _require_calendar(ctx)
    proposal_id = _proposal_id(ctx, "add", {"event": _shown(event)})
    proposal = {"proposal_id": proposal_id, "action": "add", "editable": True, "event": _shown(event)}
    approved, edits = _ask(ctx, "add_event", summary, proposal)
    if not approved:
        _settle(ctx, proposal_id, "rejected")
        return "The student declined, so NOTHING was added. Do not add it unless they ask again."
    try:
        final = apply_edits(event, edits)
        _check_future(ctx, final.day)
    except (ValidationError, ToolFailure) as exc:
        _settle(ctx, proposal_id, "failed", error="invalid_edit")
        raise (_problem(exc) if isinstance(exc, ValidationError) else exc) from exc
    try:
        made = await ctx.gateway().create_event(ctx.user.id, f"{ctx.run_id}:{proposal_id}", final)
    except CalendarToolError as exc:
        _settle(ctx, proposal_id, "failed", error=exc.code)
        raise _failure(ctx, exc) from exc
    _settle(ctx, proposal_id, "approved", event=_shown(final), result=_done_event(made))
    return f"The student approved and the event was ADDED to their Google Calendar: {_line(made)}"


class EventIdArgs(BaseModel):
    event_id: str = Field(description="The id of an event, from list_events.", min_length=1, max_length=200)


class MoveArgs(EventIdArgs):
    summary: str | None = Field(default=None, max_length=200, description="New title, only if it changes.")
    day: date | None = Field(default=None, description="New day, YYYY-MM-DD, only if it changes.")
    start_time: str | None = Field(default=None, max_length=8, description='New HH:MM, or "all-day" to make it an all-day event. Only if it changes.')
    minutes: int | None = Field(default=None, ge=5, le=1440, description="New length in minutes, only if it changes.")
    description: str | None = Field(default=None, max_length=2000)


def _from_google(ctx: AgentContext, raw: dict[str, Any]) -> EventIn:
    try:
        return EventIn(
            summary=raw["summary"] or "(no title)", description=raw.get("description", ""), day=raw["day"],
            start_time=raw.get("start_time", ""), minutes=raw.get("minutes") or 60,
            timezone=raw.get("timezone") or _zone(ctx), transparent=bool(raw.get("transparent")),
            source_type=raw.get("source_type", ""), source_id=raw.get("source_id", ""),
        )
    except (ValidationError, KeyError) as exc:
        raise ToolFailure("That event could not be read, so it cannot be changed from chat.") from exc


async def _current(ctx: AgentContext, event_id: str) -> dict[str, Any]:
    await _require_calendar(ctx)
    try:
        return await ctx.gateway().get_event(ctx.user.id, event_id)
    except CalendarToolError as exc:
        raise _failure(ctx, exc) from exc


async def _move_event(
    ctx: AgentContext, event_id: str, summary: str | None = None, day: date | None = None,
    start_time: str | None = None, minutes: int | None = None, description: str | None = None,
) -> str:
    if all(v is None for v in (summary, day, start_time, minutes, description)):
        raise ToolFailure("Nothing to change was given. Ask the student what should change.")
    raw = await _current(ctx, event_id)
    before = _from_google(ctx, raw)
    changes: dict[str, Any] = {k: v for k, v in
                               {"summary": summary, "day": day, "minutes": minutes, "description": description}.items()
                               if v is not None}
    if start_time is not None:
        changes["start_time"] = "" if start_time.strip().lower() in ("all-day", "all day", "allday", "") else start_time
    try:
        after = apply_edits(before, EventEdits.model_validate(changes))
    except ValidationError as exc:
        raise _problem(exc) from exc
    _check_future(ctx, after.day)
    proposal_id = _proposal_id(ctx, "move", {"id": event_id, "after": _shown(after)})
    proposal = {"proposal_id": proposal_id, "action": "move", "editable": True, "event_id": event_id,
                "before": _shown(before), "event": _shown(after)}
    approved, edits = _ask(ctx, "move_event", before.summary, proposal)
    if not approved:
        _settle(ctx, proposal_id, "rejected")
        return "The student declined, so NOTHING was changed. Do not change it unless they ask again."
    try:
        final = apply_edits(after, edits)
        _check_future(ctx, final.day)
    except (ValidationError, ToolFailure) as exc:
        _settle(ctx, proposal_id, "failed", error="invalid_edit")
        raise (_problem(exc) if isinstance(exc, ValidationError) else exc) from exc
    try:
        moved = await ctx.gateway().update_event(ctx.user.id, event_id, final)
    except CalendarToolError as exc:
        _settle(ctx, proposal_id, "failed", error=exc.code)
        raise _failure(ctx, exc) from exc
    result = {**_done_event(moved), "link": moved.get("link") or raw.get("link")}
    _settle(ctx, proposal_id, "approved", event=_shown(final), result=result)
    return f"The student approved and the event was UPDATED on their Google Calendar: {_line({**_shown(final), 'id': event_id})}"


async def _remove_event(ctx: AgentContext, event_id: str) -> str:
    raw = await _current(ctx, event_id)
    before = _from_google(ctx, raw)
    proposal_id = _proposal_id(ctx, "remove", {"id": event_id})
    proposal = {"proposal_id": proposal_id, "action": "remove", "editable": False, "event_id": event_id,
                "event": _shown(before)}
    approved, _ = _ask(ctx, "remove_event", before.summary, proposal)
    if not approved:
        _settle(ctx, proposal_id, "rejected")
        return "The student declined, so NOTHING was removed."
    try:
        await ctx.gateway().delete_event(ctx.user.id, event_id)
    except CalendarToolError as exc:
        _settle(ctx, proposal_id, "failed", error=exc.code)
        raise _failure(ctx, exc) from exc
    _settle(ctx, proposal_id, "approved", result={"id": event_id})
    return f"The student approved and the event '{before.summary}' was REMOVED from their Google Calendar."


def calendar_tools(ctx: AgentContext) -> list[Any]:
    return [
        agent_tool(ctx, "calendar", "calendar_status", "Check whether Google Calendar is connected.",
                   NoArgs, _status, lambda a: ""),
        agent_tool(ctx, "calendar", "list_events",
                   "List the events on the student's MindNest AI calendar in a date range (shows them as a card).",
                   ListArgs, _list_events, lambda a: " → ".join(str(x) for x in (a.get("start"), a.get("end")) if x)),
        agent_tool(ctx, "calendar", "add_event",
                   "Propose adding an event to the student's Google Calendar. Pauses for their approval.",
                   AddArgs_calendar, _add_event, lambda a: str(a.get("summary", "")), approval=True),
        agent_tool(ctx, "calendar", "move_event",
                   "Propose changing an event (day, time, length, title) on the student's Google Calendar. Pauses for their approval.",
                   MoveArgs, _move_event, lambda a: str(a.get("event_id", "")), approval=True),
        agent_tool(ctx, "calendar", "remove_event",
                   "Propose deleting an event from the student's Google Calendar. Pauses for their approval.",
                   EventIdArgs, _remove_event, lambda a: str(a.get("event_id", "")), approval=True),
    ]


async def prepare_calendar(
    ctx: AgentContext, step: PlanStep, results: list[dict[str, Any]], config: RunnableConfig
) -> Prepared:
    system = base_prompt(ctx, "calendar agent", ROLE_calendar.format(today=today_line(ctx)), earlier_work(results))
    return Prepared(system, [*chat_messages(ctx.history), HumanMessage(ctx.question)])


register(
    AgentSpec(
        "calendar", "calendar agent",
        "shows, adds, moves and removes events on the student's Google Calendar (asks them to approve "
        "every change). Use it for 'put X on my calendar', 'what is on my calendar', 'move/cancel my "
        "event'. Study tasks, exams and assignment dates belong to the planner.",
        prepare_calendar, calendar_tools,
    )
)


# ==================================================================================================
# agents/specialists/direct.py
#
# Direct chat: replies straight from the model. No search of the student's materials, no tools.
# Used for greetings, thanks, small talk, questions about what MindNest can do, and anything that
# needs nothing from the student's own data.
# ==================================================================================================

ROLE_direct = """You chat with the student directly. You do not have the student's notes in front of you \\
for this reply, and you cannot search them from here.

- Greetings and thanks: answer warmly in one or two short sentences. Do not list features unless \\
asked.
- If the student asks what you can do, explain it simply using this list of helpers:
{helpers}
- If the student asks something about their own notes, subjects, quizzes, plans or assignments, \\
say you can look into that when they ask for it directly, and invite them to ask.
- For general knowledge or writing help that does not depend on their materials, just help. If \\
you are unsure of a fact, say so instead of guessing."""


async def prepare_direct(
    ctx: AgentContext, step: PlanStep, results: list[dict[str, Any]], config: RunnableConfig
) -> Prepared:
    helpers = "\n".join(f"  - {a.title}: {a.job}" for a in AGENTS.values() if a.name != "direct")
    system = base_prompt(ctx, "chat assistant", ROLE_direct.format(helpers=helpers), earlier_work(results))
    return Prepared(system, [*chat_messages(ctx.history), HumanMessage(ctx.question)])


register(
    AgentSpec(
        "direct", "chat assistant",
        "answers greetings, thanks, small talk, questions about what you can do, and general "
        "questions that need nothing from the student's own materials. No search, no tools.",
        prepare_direct,
    )
)


# ==================================================================================================
# agents/specialists/materials.py
#
# The Materials agent: finds, opens and summarises the student's own uploaded files from chat.
# ==================================================================================================

ROLE_materials = """You help the student work with their own uploaded files (notes, slides, PDFs).

- To see what they have, call list_materials. To read a file, call read_material (the start, a \\
page, or the parts about a question). For "what is this file about" or a summary, call \\
get_material_overview, then write the summary yourself from the passages.
- Passages come back as numbered <source> blocks. Cite what you take from them like [1] or [2][3], \\
and cite only numbers that exist.
- A file that is still processing or failed cannot be read: say so plainly.
- Do not paste whole files. Quote at most a short line; explain in your own words.
- Never invent a file name. Use the names and ids from tool results."""

CHUNKS_PER_READ = 6
OVERVIEW_CHUNKS = 10


class ListArgs_materials(BaseModel):
    subject: str | None = Field(default=None, description="Only files in this subject. Leave out for all subjects.")


async def _list_materials(ctx: AgentContext, subject: str | None = None) -> str:
    sid: UUID | None = None
    if subject:
        found = ctx.find_subject(subject)
        if found is None:
            raise ToolFailure(f"No subject matches '{subject}'. Their subjects are: {ctx.subject_names()}.")
        sid = found.id
    elif ctx.subject_id:
        sid = ctx.subject_id
    async with ctx.db.session() as session:
        rows = (
            (
                await session.execute(
                    text(
                        "SELECT m.id, m.filename, m.kind, m.status, s.name AS subject, "
                        "(SELECT count(*) FROM chunks c WHERE c.material_id = m.id) AS parts "
                        "FROM materials m JOIN subjects s ON s.id = m.subject_id "
                        "WHERE m.deleted_at IS NULL AND (CAST(:s AS uuid) IS NULL OR m.subject_id = CAST(:s AS uuid)) "
                        "ORDER BY m.created_at DESC LIMIT 40"
                    ),
                    {"s": str(sid) if sid else None},
                )
            )
            .mappings()
            .all()
        )
    if not rows:
        return "The student has no files here yet."
    ctx.emit({"type": "card", "kind": "materials", "data": {"items": [
        {"id": str(r["id"]), "filename": r["filename"], "subject": r["subject"], "status": r["status"],
         "kind": r["kind"]} for r in rows[:12]], "total": len(rows)}})
    return "\n".join(
        f"- id {r['id']} | {r['filename']} | {r['subject']} | {r['kind']} | {r['status']} | {r['parts']} parts"
        for r in rows
    )


async def _resolve(ctx: AgentContext, reference: str) -> dict[str, Any]:
    ref = reference.strip()
    async with ctx.db.session() as session:
        try:
            rows = (
                (
                    await session.execute(
                        text("SELECT m.id, m.filename, m.status, m.subject_id, s.name AS subject FROM materials m "
                             "JOIN subjects s ON s.id = m.subject_id WHERE m.deleted_at IS NULL AND m.id = :i"),
                        {"i": UUID(ref)},
                    )
                )
                .mappings()
                .all()
            )
        except ValueError:
            escaped = ref.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            rows = (
                (
                    await session.execute(
                        text("SELECT m.id, m.filename, m.status, m.subject_id, s.name AS subject FROM materials m "
                             "JOIN subjects s ON s.id = m.subject_id WHERE m.deleted_at IS NULL "
                             "AND m.filename ILIKE :p ORDER BY m.created_at DESC LIMIT 6"),
                        {"p": f"%{escaped}%"},
                    )
                )
                .mappings()
                .all()
            )
    if not rows:
        raise ToolFailure(f"No file matches '{reference}'. Use list_materials to see the student's files.")
    if len(rows) > 1:
        names = "; ".join(f"{r['filename']} (id {r['id']})" for r in rows)
        raise ToolFailure(f"More than one file matches '{reference}': {names}. Ask which one, or use its id.")
    row = dict(rows[0])
    if row["status"] != "ready":
        raise ToolFailure(f"'{row['filename']}' is not readable yet (its status is {row['status']}).")
    return row


def _passages(rows: list[Any], material: dict[str, Any]) -> list[Passage]:
    return [
        Passage(r["id"], material["id"], material["filename"], r["page"], r["section"], r["text"])
        for r in rows
    ]


def _show(ctx: AgentContext, passages: list[Passage], material: dict[str, Any]) -> str:
    numbered, _ = ctx.register(passages)
    ctx.emit({"type": "sources", "items": list(ctx.sources), "degraded": False})
    ctx.emit({"type": "card", "kind": "material", "data": {
        "id": str(material["id"]), "filename": material["filename"], "subject": material["subject"]}})
    return "SOURCES:\n" + format_numbered_sources(numbered)


class ReadArgs(BaseModel):
    material: str = Field(description="File name (or part of it) or id, from list_materials.")
    page: int | None = Field(default=None, ge=1, description="Read this page.")
    query: str | None = Field(default=None, description="Read the parts of the file that are about this.", max_length=300)


async def _read_material(ctx: AgentContext, material: str, page: int | None = None, query: str | None = None) -> str:
    doc = await _resolve(ctx, material)
    async with ctx.db.session() as session:
        if query:
            found = await retrieve(
                session, ctx.models, query, subject_id=doc["subject_id"],
                candidates=ctx.settings.retrieval_candidates, top_k=30,
            )
            passages = [p for p in found.passages if p.material_id == doc["id"]][:CHUNKS_PER_READ]
        else:
            rows = (
                (
                    await session.execute(
                        text("SELECT c.id, c.page, c.section, c.text FROM chunks c "
                             "WHERE c.material_id = :m AND c.is_active "
                             "AND (CAST(:p AS integer) IS NULL OR c.page = CAST(:p AS integer)) "
                             "ORDER BY c.page NULLS LAST, c.ctid LIMIT :n"),
                        {"m": doc["id"], "p": page, "n": CHUNKS_PER_READ},
                    )
                )
                .mappings()
                .all()
            )
            passages = _passages(list(rows), doc)
    if not passages:
        return f"Nothing found in '{doc['filename']}' for that request."
    return _show(ctx, passages, doc)


class OverviewArgs(BaseModel):
    material: str = Field(description="File name (or part of it) or id.")


async def _overview(ctx: AgentContext, material: str) -> str:
    doc = await _resolve(ctx, material)
    async with ctx.db.session() as session:
        rows = list(
            (
                await session.execute(
                    text("SELECT c.id, c.page, c.section, c.text FROM chunks c "
                         "WHERE c.material_id = :m AND c.is_active ORDER BY c.page NULLS LAST, c.ctid"),
                    {"m": doc["id"]},
                )
            )
            .mappings()
            .all()
        )
    if not rows:
        return f"'{doc['filename']}' has no readable text."
    # Evenly spaced parts, so the summary covers the whole file and not only its beginning.
    step = max(1, len(rows) // OVERVIEW_CHUNKS)
    picked = rows[::step][:OVERVIEW_CHUNKS]
    return f"The file has {len(rows)} parts; here are {len(picked)} spread across it.\n" + _show(ctx, _passages(picked, doc), doc)


def materials_tools(ctx: AgentContext) -> list[Any]:
    return [
        agent_tool(ctx, "materials", "list_materials",
                   "List the student's uploaded files (name, subject, status).",
                   ListArgs_materials, _list_materials, lambda a: a.get("subject") or ""),
        agent_tool(ctx, "materials", "read_material",
                   "Read part of one file: its start, a page, or the parts about a question.",
                   ReadArgs, _read_material, lambda a: a.get("material", ""), untrusted=False),
        agent_tool(ctx, "materials", "get_material_overview",
                   "Get passages spread across one whole file, to write a summary from.",
                   OverviewArgs, _overview, lambda a: a.get("material", ""), untrusted=False),
        list_subjects_tool(ctx, "materials"),
    ]


async def prepare_materials(
    ctx: AgentContext, step: PlanStep, results: list[dict[str, Any]], config: RunnableConfig
) -> Prepared:
    system = base_prompt(ctx, "materials agent", ROLE_materials, f"\nThe student's subjects: {ctx.subject_names()}." + earlier_work(results))
    return Prepared(system, [*chat_messages(ctx.history), HumanMessage(ctx.question)])


register(
    AgentSpec(
        "materials", "materials agent",
        "lists, opens, reads and summarises the student's uploaded files (\"what files do I have\", "
        "\"summarise my OS notes\", \"show page 3 of lecture1.pdf\").",
        prepare_materials, materials_tools,
    )
)


# ==================================================================================================
# agents/specialists/planner.py
#
# The Planner agent: exams, study tasks and the study plan, by chat.
#
# It calls the same functions the Planner and Calendar pages use, as the signed-in student, so the
# same checks, limits and privacy rules apply. The plan itself is made by fixed rules (no AI), so
# "make me a plan" is instant. This agent never deletes anything: it adds, reschedules, and marks
# tasks done or skipped.
# ==================================================================================================

ROLE_planner = """You help the student plan their studying: exams, daily study tasks and the study plan.

- {today} Turn dates such as "next Friday" or "in two weeks" into YYYY-MM-DD yourself, from today's \\
date. If a date is unclear, ask ONE short question instead of guessing.
- Add an exam with add_exam. Add a single study task with add_task. Change a task's date or mark it \\
done or skipped with update_task. See what is planned with list_tasks and list_exams.
- "Make me a plan" or "plan my revision": call list_exams first, then generate_plan. The plan is \\
made by fixed rules from the exams, assignments, due flashcards and weak subjects, and it only adds \\
tasks that are not already there.
- A task has a day and a length in minutes, never a clock time or a place on Google Calendar. Never \
say a task is "at 6 pm" or "on your Google Calendar". If the student gave a clock time, say the planner \
keeps only the day and length, and that they can ask you to "add it to my Google Calendar" (a different \
helper does that, with their approval), or use Send to Google on the Calendar page.
- You cannot delete exams or tasks. If asked, tell the student to do it on the Planner page.
- After a change, say in one or two sentences what changed. Never say something was added or \\
changed unless a tool result confirms it.
- Never invent ids: use the ids from tool results."""


def _subject_id_planner(ctx: AgentContext, subject: str | None) -> UUID | None:
    if not subject:
        return None
    found = ctx.find_subject(subject)
    if found is None:
        raise ToolFailure(f"No subject matches '{subject}'. Their subjects are: {ctx.subject_names()}.")
    return found.id


def _uuid(value: str, what: str) -> UUID:
    try:
        return UUID(value)
    except ValueError as exc:
        raise ToolFailure(f"That is not a valid {what} id. Use an id from a tool result.") from exc


async def _list_exams(ctx: AgentContext) -> str:
    exams = await via_route(planner_routes.list_exams(ctx.user, ctx.db))
    if not exams:
        return "The student has no exams saved."
    return "\n".join(
        f"- id {e.id} | {e.title} | {e.exam_on.isoformat()} | {e.days_left} days left"
        + (f" | {e.subject_name}" if e.subject_name else "")
        for e in exams
    )


class AddExamArgs(BaseModel):
    title: str = Field(description="Short exam name, e.g. 'Operating Systems midterm'.", min_length=1, max_length=120)
    day: date = Field(description="The exam day, YYYY-MM-DD.")
    subject: str | None = Field(default=None, description="One of the student's subjects, if it clearly belongs to one.")
    notes: str = Field(default="", max_length=1000)


async def _add_exam(ctx: AgentContext, title: str, day: date, subject: str | None = None, notes: str = "") -> str:
    body = planner_routes.ExamIn(title=title, exam_on=day, subject_id=_subject_id_planner(ctx, subject), notes=notes)
    exam = await via_route(planner_routes.create_exam(body, ctx.user, ctx.db, ctx.limiter))
    ctx.emit({"type": "card", "kind": "exam", "data": {
        "id": str(exam.id), "title": exam.title, "exam_on": exam.exam_on.isoformat(),
        "days_left": exam.days_left, "subject": exam.subject_name}})
    return f"Exam saved: id {exam.id}, '{exam.title}' on {exam.exam_on.isoformat()} ({exam.days_left} days left)."


class ListTasksArgs(BaseModel):
    first: date | None = Field(default=None, description="First day, YYYY-MM-DD. Default: today.")
    last: date | None = Field(default=None, description="Last day, YYYY-MM-DD. Default: two weeks after the first day.")


async def _list_tasks(ctx: AgentContext, first: date | None = None, last: date | None = None) -> str:
    result = await via_route(planner_routes.list_tasks(ctx.user, ctx.db, first, last))
    if not result.items:
        return "No study tasks are planned in that period."
    ctx.emit({"type": "card", "kind": "plan", "data": _plan_card(result.items, str(result.today))})
    return "\n".join(
        f"- id {t.id} | {t.planned_for.isoformat()} | {t.title} | {t.minutes} min | {t.status}"
        + (f" | {t.subject_name}" if t.subject_name else "")
        for t in result.items[:60]
    )


def _plan_card(items: list[Any], today: str) -> dict[str, Any]:
    return {
        "today": today, "total": len(items),
        "items": [
            {"id": str(t.id), "day": t.planned_for.isoformat(), "title": t.title, "minutes": t.minutes,
             "status": t.status, "subject": t.subject_name}
            for t in items[:14]
        ],
    }


class AddTaskArgs(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    day: date = Field(description="The day to do it, YYYY-MM-DD.")
    minutes: int = Field(default=30, ge=5, le=480)
    subject: str | None = None


async def _add_task(ctx: AgentContext, title: str, day: date, minutes: int = 30, subject: str | None = None) -> str:
    body = planner_routes.TaskIn(title=title, planned_for=day, minutes=minutes, subject_id=_subject_id_planner(ctx, subject))
    task = await via_route(planner_routes.create_task(body, ctx.user, ctx.db, ctx.limiter))
    ctx.emit({"type": "card", "kind": "plan", "data": _plan_card([task], day.isoformat())})
    return f"Task added: id {task.id}, '{task.title}' on {task.planned_for.isoformat()} for {task.minutes} minutes."


class UpdateTaskArgs(BaseModel):
    task_id: str = Field(description="A task id from list_tasks.")
    day: date | None = Field(default=None, description="Move the task to this day, YYYY-MM-DD.")
    status: Literal["todo", "done", "cancelled", "skipped"] | None = None
    minutes: int | None = Field(default=None, ge=5, le=480)


async def _update_task(
    ctx: AgentContext, task_id: str, day: date | None = None, status: str | None = None, minutes: int | None = None
) -> str:
    changes: dict[str, Any] = {}
    if day is not None:
        changes["planned_for"] = day
    if status is not None:
        changes["status"] = status
    if minutes is not None:
        changes["minutes"] = minutes
    if not changes:
        raise ToolFailure("Nothing to change: give a date, a status or minutes.")
    body = planner_routes.TaskPatch(**changes)
    task = await via_route(planner_routes.update_task(_uuid(task_id, "task"), body, ctx.user, ctx.db))
    return f"Task updated: '{task.title}' is now {task.status} on {task.planned_for.isoformat()} ({task.minutes} min)."


class GenerateArgs(BaseModel):
    days: int = Field(default=DEFAULT_HORIZON, ge=MIN_HORIZON, le=MAX_HORIZON, description="How many days ahead to plan.")


async def _generate_plan(ctx: AgentContext, days: int = DEFAULT_HORIZON) -> str:
    made = await via_route(planner_routes.generate_plan(planner_routes.GenerateIn(days=days), ctx.user, ctx.db, ctx.limiter))
    if made.notice == "nothing_to_plan":
        return (
            "Nothing was planned: the student has no exams, dated assignments, due flashcards or weak "
            "subjects yet. Suggest adding an exam first."
        )
    tasks = await via_route(planner_routes.list_tasks(ctx.user, ctx.db, made.first_day, min(made.last_day, made.first_day + timedelta(days=13))))
    ctx.emit({"type": "card", "kind": "plan", "data": _plan_card(tasks.items, str(tasks.today))})
    return f"Plan generated: {made.created} new task(s) from {made.first_day.isoformat()} to {made.last_day.isoformat()}."


def planner_tools(ctx: AgentContext) -> list[Any]:
    return [
        agent_tool(ctx, "planner", "list_exams", "List the student's saved exams.", NoArgs, _list_exams, lambda a: ""),
        agent_tool(ctx, "planner", "add_exam", "Save an exam with its date.", AddExamArgs, _add_exam,
                   lambda a: f"{a.get('title', '')} · {a.get('day', '')}"),
        agent_tool(ctx, "planner", "list_tasks", "List planned study tasks in a date range.", ListTasksArgs, _list_tasks,
                   lambda a: f"{a.get('first') or 'today'} → {a.get('last') or ''}"),
        agent_tool(ctx, "planner", "add_task", "Add one study task on a day.", AddTaskArgs, _add_task,
                   lambda a: f"{a.get('title', '')} · {a.get('day', '')}"),
        agent_tool(ctx, "planner", "update_task", "Move a task to another day, change its minutes, or mark it done or skipped.",
                   UpdateTaskArgs, _update_task, lambda a: a.get("status") or str(a.get("day") or "")),
        agent_tool(ctx, "planner", "generate_plan", "Make the study plan for the next days from exams, assignments, due flashcards and weak subjects.",
                   GenerateArgs, _generate_plan, lambda a: f"{a.get('days', DEFAULT_HORIZON)} days"),
        list_subjects_tool(ctx, "planner"),
    ]


async def prepare_planner(
    ctx: AgentContext, step: PlanStep, results: list[dict[str, Any]], config: RunnableConfig
) -> Prepared:
    system = base_prompt(ctx, "planner agent", ROLE_planner.format(today=today_line(ctx)),
                         f"\nThe student's subjects: {ctx.subject_names()}." + earlier_work(results))
    return Prepared(system, [*chat_messages(ctx.history), HumanMessage(ctx.question)])


register(
    AgentSpec(
        "planner", "planner agent",
        "saves exams, adds and reschedules study tasks, marks tasks done, shows what is planned, "
        "and makes the study plan or revision schedule.",
        prepare_planner, planner_tools,
    )
)


# ==================================================================================================
# agents/specialists/quiz.py
#
# The Quiz agent: makes quizzes from a subject and topic, with or without the student's notes.
#
# A quiz about a topic the student's notes cover is built from those notes. A quiz about anything
# else is written from the AI's general knowledge and labelled "not from your notes" everywhere it is
# shown. The agent only starts the job: the questions are written in the background by the same
# worker as quizzes made on the Quizzes page, and the student sees a card that fills in when ready.
# ==================================================================================================

ROLE_quiz = """You make quizzes for the student and help them practise.

- When the student asks for a quiz, test, MCQs or practice questions, call create_quiz. Take the \\
subject and topic from their message. The topic can be anything ("process scheduling", "the French \\
Revolution"); the subject can be one of their subjects or just a name.
- If the chat is focused on a subject you may leave subject out. If neither the message nor the chat \\
names a subject or a topic, ask ONE short question about what the quiz should cover.
- Do not ask about the number of questions, difficulty or question types unless the student cares: \\
the defaults are fine (10 questions, medium, a mix).
- A quiz is based on the student's notes when their notes cover the topic, and otherwise on general \\
knowledge. After create_quiz, say in one or two sentences what you made and how many questions, and \\
state clearly which it is: "based on your notes" or "from general knowledge, not from your notes". \\
The questions are written in the background; a card with a Start button appears for the student.
- To go through cards that are due for spaced revision use start_revision. To show how earlier \\
quizzes went use list_quizzes. To open a quiz that is ready use start_quiz.
- Never invent a quiz id: use the ids from tool results.
- {today}"""

_WORD = re.compile(r"[\wऀ-ॿ઀-૿]{3,}", re.UNICODE)
_STOP = frozenset(
    "the and for with from that this what about into over under are was were has have how why when "
    "who which topic chapter unit lecture notes".split()
)
MIN_NOTES_PASSAGES = 3


def topic_words(topic: str) -> set[str]:
    return {w for w in (m.casefold() for m in _WORD.findall(topic)) if w not in _STOP}


def covers_topic(passage_text: str, words: set[str]) -> bool:
    """True if the passage mentions at least one significant word of the topic."""
    if not words:
        return True
    lowered = passage_text.casefold()
    return any(word in lowered for word in words)


def _all_types() -> list[Literal["mcq", "true_false", "short"]]:
    return ["mcq", "true_false", "short"]


class CreateQuizArgs(BaseModel):
    subject: str | None = Field(
        default=None,
        description="Subject name, ideally one of the student's subjects. Leave out to use the chat's subject.",
        max_length=150,
    )
    topic: str | None = Field(default=None, description="The topic to ask about, as the student said it.", max_length=200)
    count: int = Field(default=10, ge=MIN_QUESTIONS, le=MAX_QUESTIONS)
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    types: list[Literal["mcq", "true_false", "short"]] = Field(default_factory=_all_types, min_length=1)
    language: Literal["en", "hi", "gu"] | None = Field(default=None, description="Only if the student asked for a language.")
    use_notes: Literal["auto", "yes", "no"] = Field(
        default="auto",
        description="auto: use the student's notes if they cover the topic. yes: only notes. no: general knowledge.",
    )


async def _create_quiz(
    ctx: AgentContext, subject: str | None = None, topic: str | None = None, count: int = 10,
    difficulty: str = "medium", types: list[str] | None = None, language: str | None = None,
    use_notes: str = "auto",
) -> str:
    subject = (subject or "").strip() or None
    topic = (topic or "").strip() or None
    found = ctx.find_subject(subject) if subject else None
    if subject and found is None and use_notes == "yes":
        raise ToolFailure(
            f"No subject of the student's matches '{subject}', so there are no notes to use. "
            f"Their subjects are: {ctx.subject_names()}."
        )
    if found is None and not subject and ctx.subject_id:
        found = next((s for s in ctx.subjects if s.id == ctx.subject_id), None)
    if not (found or subject or topic):
        raise ToolFailure("Neither a subject nor a topic was given. Ask the student what the quiz should cover.")
    subject_name = found.name if found else (subject or topic or "")
    kinds = [t for t in dict.fromkeys(types or QUESTION_TYPES) if t in QUESTION_TYPES]
    if not kinds or difficulty not in DIFFICULTIES:
        raise ToolFailure("Unknown question type or difficulty.")

    # --- notes or general knowledge ------------------------------------------------------------
    basis = "general"
    chunk_ids: list[str] = []
    note = ""
    if use_notes != "no" and found is not None and found.ready_materials > 0:
        if topic:
            async with ctx.db.session() as session:
                result = await retrieve(
                    session, ctx.models, f"{topic} {subject_name}", subject_id=found.id,
                    candidates=ctx.settings.retrieval_candidates, top_k=30,
                )
            words = topic_words(topic)
            usable = [p for p in result.passages if looks_like_prose(p.text) and covers_topic(p.text, words)]
            if len(usable) >= MIN_NOTES_PASSAGES or (use_notes == "yes" and usable):
                basis = "notes"
                chunk_ids = [str(p.chunk_id) for p in usable]
            elif use_notes == "yes":
                raise ToolFailure(f"The student's {subject_name} notes do not seem to cover '{topic}'.")
            else:
                note = f"The notes in {subject_name} do not seem to cover this topic, so it is from general knowledge."
        else:
            basis = "notes"  # a whole-subject quiz from a spread of their notes
    elif use_notes == "yes":
        raise ToolFailure("The student has no processed notes to base the quiz on.")

    chosen_language = language or ctx.user.answer_language or ctx.user.ui_language
    title = (f"{topic} ({subject_name})" if topic and subject_name != topic else topic or f"{subject_name} quiz")[:120]
    config: dict[str, Any] = {
        "count": count, "types": kinds, "difficulty": difficulty, "provider": ctx.provider,
        "model": ctx.model or PROVIDERS[ctx.provider].default_model, "basis": basis,
        "topic": topic, "subject_name": subject_name, "origin": "chat",
    }
    if chunk_ids:
        config["chunk_ids"] = chunk_ids
    async with ctx.db.session() as session:
        quiz_id = (
            await session.execute(
                text(
                    "INSERT INTO quizzes (user_id, subject_id, title, language, config) "
                    "VALUES (:u, :s, :t, :l, CAST(:c AS jsonb)) RETURNING id"
                ),
                {"u": ctx.user.id, "s": found.id if found else None, "t": title,
                 "l": chosen_language, "c": json.dumps(config, ensure_ascii=False)},
            )
        ).scalar_one()
    # Enqueued after the commit, so the worker can always see the row.
    await ctx.queue.enqueue_quiz_generation(quiz_id, ctx.user.id)
    ctx.emit({"type": "card", "kind": "quiz", "data": {
        "quiz_id": str(quiz_id), "title": title, "basis": basis, "count": count,
        "topic": topic, "subject": subject_name,
    }})
    where = "the student's notes" if basis == "notes" else "general knowledge (NOT the student's notes)"
    return (
        f"Quiz created: id {quiz_id}, '{title}', {count} questions, based on {where}. {note} "
        "The questions are being written in the background; a card with a Start button is "
        "already shown to the student."
    )


class QuizIdArgs(BaseModel):
    quiz_id: str = Field(description="The id of a quiz, from a tool result.")


async def _start_quiz(ctx: AgentContext, quiz_id: str) -> str:
    try:
        from uuid import UUID

        qid = UUID(quiz_id)
    except ValueError as exc:
        raise ToolFailure("That is not a valid quiz id.") from exc
    started = await via_route(quiz_routes.start_attempt(qid, ctx.user, ctx.db))
    ctx.emit({"type": "card", "kind": "quiz_attempt", "data": {
        "quiz_id": str(qid), "attempt_id": str(started.id)}})
    return f"Attempt {started.id} is open. The student can answer the questions from the card."


async def _list_quizzes(ctx: AgentContext) -> str:
    quizzes = await via_route(quiz_routes.list_quizzes(ctx.user, ctx.db))
    if not quizzes:
        return "The student has no quizzes yet."
    lines = []
    for q in quizzes[:15]:
        last = f", last score {round(q.last_attempt.percent * 100)}%" if q.last_attempt and q.last_attempt.percent is not None else ""
        lines.append(f"- id {q.id} | {q.title} | {q.status} | {q.question_count} questions{last}")
    return "\n".join(lines)


class RevisionArgs(BaseModel):
    count: int = Field(default=10, ge=1, le=MAX_QUESTIONS)
    subject: str | None = Field(default=None, description="Only cards from this subject.")


async def _start_revision(ctx: AgentContext, count: int = 10, subject: str | None = None) -> str:
    sid = None
    if subject:
        found = ctx.find_subject(subject)
        if found is None:
            raise ToolFailure(f"No subject matches '{subject}'. Their subjects are: {ctx.subject_names()}.")
        sid = found.id
    quiz = await via_route(quiz_routes.start_revision(quiz_routes.RevisionIn(count=count, subject_id=sid), ctx.user, ctx.db))
    ctx.emit({"type": "card", "kind": "quiz", "data": {
        "quiz_id": str(quiz.id), "title": quiz.title, "basis": "revision", "count": quiz.question_count,
        "topic": None, "subject": quiz.subject_name}})
    return f"A revision quiz with {quiz.question_count} due cards is ready (id {quiz.id}); a card with a Start button is shown."


def quiz_tools(ctx: AgentContext) -> list[Any]:
    return [
        agent_tool(
            ctx, "quiz", "create_quiz",
            "Create a quiz about a subject and/or topic. Uses the student's notes when they cover the "
            "topic, otherwise the AI's general knowledge. Returns at once; the questions are written in the background.",
            CreateQuizArgs, _create_quiz, lambda a: " · ".join(x for x in (a.get("topic"), a.get("subject")) if x),
        ),
        agent_tool(ctx, "quiz", "start_quiz", "Open an attempt at a quiz that is ready.",
                   QuizIdArgs, _start_quiz, lambda a: a.get("quiz_id", "")),
        agent_tool(ctx, "quiz", "list_quizzes", "List the student's recent quizzes with their last scores.",
                   NoArgs, _list_quizzes, lambda a: ""),
        agent_tool(ctx, "quiz", "start_revision", "Make a revision quiz from the flashcards that are due today.",
                   RevisionArgs, _start_revision, lambda a: a.get("subject") or ""),
        list_subjects_tool(ctx, "quiz"),
    ]


async def prepare_quiz(
    ctx: AgentContext, step: PlanStep, results: list[dict[str, Any]], config: RunnableConfig
) -> Prepared:
    system = base_prompt(ctx, "quiz agent", ROLE_quiz.format(today=today_line(ctx)),
                         f"\nThe student's subjects: {ctx.subject_names()}." + earlier_work(results))
    return Prepared(system, [*chat_messages(ctx.history), HumanMessage(ctx.question)])


register(
    AgentSpec(
        "quiz", "quiz agent",
        "makes quizzes, tests, MCQs and practice questions on a subject and/or topic (from the "
        "student's notes when they cover it, otherwise from general knowledge), starts revision of "
        "due flashcards, and shows quiz results.",
        prepare_quiz, quiz_tools,
    )
)


# ==================================================================================================
# agents/specialists/study.py
#
# The Study agent: answers questions about the student's course content from their own materials,
# with numbered citations.
#
# It always searches first (the search is shown to the student as a step), puts the passages in its
# instructions exactly as chat always has, and may search again with a different query if the first
# passages do not cover the question.
# ==================================================================================================

TOOL_NOTE = """

If the SOURCES above do not answer the question, you may call the search_materials tool once or \\
twice with a different, more specific query. Its passages continue the same numbering, and you \\
cite them the same way. Do not call it when the SOURCES already answer the question."""


async def prepare_study(
    ctx: AgentContext, step: PlanStep, results: list[dict[str, Any]], config: RunnableConfig
) -> Prepared:
    previous_user = next((m.content for m in reversed(ctx.history) if m.role == "user"), None)
    query = step.query.strip() or retrieval_query(ctx.question, previous_user)

    # The first search is done for the agent, and shown to the student like any other tool call.
    number = ctx.next_step()
    ctx.emit({"type": "step", "id": number, "agent": "study", "tool": "search_materials",
              "summary": query[:200], "status": "running"})
    started = time.perf_counter()
    status = "done"
    try:
        found = await ctx.search(query, rewrite=not step.query.strip())
    except Exception:
        status = "failed"
        raise
    finally:
        ms = int((time.perf_counter() - started) * 1000)
        ctx.emit({"type": "step", "id": number, "agent": "study", "tool": "search_materials",
                  "summary": query[:200], "status": status, "ms": ms})
        await ctx.record(node="prepare", agent="study", tool="search_materials",
                         args={"query": query}, outcome=status, ms=ms)

    sources = f"SOURCES:\n{found.text}" if found.text else NO_SOURCES
    if found.notes:
        sources += f"\n\n{found.notes}"
    system = SYSTEM_TEMPLATE.format(
        language_rule=language_rule(ctx.user.answer_language), canary=ctx.canary, sources=sources,
    ) + TOOL_NOTE + CHAT_EXTRAS + memory_section(ctx.memory_summary) + attachments_section(ctx.attachment_text) + earlier_work(results)
    return Prepared(system, [*chat_messages(ctx.history), HumanMessage(ctx.question)])


register(
    AgentSpec(
        "study", "study agent",
        "answers questions about course content using the student's own uploaded materials, "
        "with citations. This is the default for any study question.",
        prepare_study,
        lambda ctx: [search_materials_tool(ctx, "study")],
    )
)


# ==================================================================================================
# agents/specialists/__init__.py
#
# Importing this package registers every agent.
# ==================================================================================================

# ==================================================================================================
# agents/graph.py
#
# The LangGraph that runs one student message.
#
#     START -> router -> (one agent) -> (next agent, if the plan has two) -> END
#
# Each agent is a small graph of its own:
#
#     prepare -> model --(tool calls?)--> tools -> model ... -> finish
#
# The router decides which agents run. Every agent has its own instructions and its own short list
# of tools. Tools run as the signed-in student, so row-level security limits what they can touch.
# ==================================================================================================

class AgentState(TypedDict, total=False):
    plan: list[dict[str, str]]
    step_index: int
    system: str
    messages: Annotated[list[AnyMessage], add_messages]
    tool_rounds: int
    no_tools: bool
    results: Annotated[list[dict[str, Any]], operator.add]
    user_text: str  # the student's message, kept so the tool rails can compare against it
    blocked: bool  # the input rail stopped the message
    guard: dict[str, Any]  # what the input rail decided (labels only); visible in the LangSmith trace


def _edges(*names: str) -> dict[Hashable, str]:
    """Where a conditional edge may go: each name leads to the node of the same name."""
    return {n: n for n in names}


def _plan_step(state: AgentState) -> PlanStep:
    raw = state["plan"][state["step_index"]]
    return PlanStep(raw["agent"], raw.get("task", ""), raw.get("query", ""))


def make_judge(ctx: AgentContext, config: RunnableConfig) -> Judge | None:
    """The second opinion for risky messages: one short call to the student's own model. Provider
    problems are not the student's concern here, so they surface as "no opinion"."""
    if not ctx.settings.guardrails_judge:
        return None

    async def judge(system: str, message: str) -> str:
        try:
            return await ask(
                ctx, ctx.llm, [SystemMessage(system), HumanMessage(message)],
                {**config, "tags": [*config.get("tags", []), "guardrail"]}, label="guardrail.judge",
            )
        except AgentError as exc:
            raise RuntimeError(exc.code) from exc

    return judge


def _agent_graph(ctx: AgentContext, spec: AgentSpec) -> Any:
    # The agent's span starts in `prepare` and ends in `finish`; the model and tool spans in between
    # hang under it. (A span cannot be kept in the graph state, which is saved to the database.)
    holder: dict[str, Any] = {}

    async def prepare(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        step = _plan_step(state)
        holder["span"] = ctx.tracer.begin("agent", spec.name, task=step.task[:200])
        number = ctx.next_step()
        ctx.emit({"type": "step", "id": number, "agent": spec.name, "tool": None,
                  "summary": step.task[:200], "status": "done"})
        await ctx.record(node="agent", agent=spec.name, args={"task": step.task}, outcome="started")
        try:
            with ctx.tracer.under(holder["span"]):
                prepared = await spec.prepare(ctx, step, state.get("results", []), config)
        except BaseException as exc:
            ctx.tracer.end(holder.pop("span"), error=str(getattr(exc, "code", None) or type(exc).__name__))
            raise
        return {
            "system": prepared.system,
            "messages": [RemoveMessage(id=REMOVE_ALL_MESSAGES), *prepared.messages],
            "tool_rounds": 0,
            "no_tools": False,
        }

    async def model(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        tools = [] if state.get("no_tools") else spec.tools(ctx)
        llm = ctx.llm.bind_tools(tools) if tools else ctx.llm
        with ctx.tracer.under(holder.get("span")):
            reply = await run_model(
                ctx, llm, [SystemMessage(state["system"]), *state["messages"]],
                {**config, "tags": [*config.get("tags", []), f"agent:{spec.name}"]},
                label=f"{spec.name}.model",
            )
        return {"messages": [reply]}

    def after_model(state: AgentState) -> str:
        last = state["messages"][-1]
        return "tools" if getattr(last, "tool_calls", None) else "finish"

    async def _run_tool(tool: Any, call: dict[str, Any], by_name: dict[str, Any], state: AgentState, config: RunnableConfig) -> str:
        """One tool call, between the two tool rails: the call is checked before it runs (a change
        may not carry a link or an order that did not come from the student) and the result is made
        safe before the model reads it."""
        guard = ctx.guard
        if guard is not None:
            with ctx.tracer.span("guardrail", "tool_call", tool=call["name"]) as gspan:
                decision = await guard.check_tool_call(
                    call["name"], call["args"], user_text=state.get("user_text") or ctx.question,
                    allowed=set(by_name),
                )
                gspan.set(action=decision.action, blocked=decision.blocked)
            await ctx.note_guard(decision, tool=call["name"])
            if decision.blocked:
                return tool_refusal(decision.reasons)
        content = str(await tool.ainvoke(call["args"], config))
        if guard is not None and not content.startswith("ERROR:"):
            with ctx.tracer.span("guardrail", "tool_result", tool=call["name"]) as gspan:
                result = await guard.check_tool_result(
                    call["name"], content, mask_optional=ctx.user.mask_personal_data
                )
                gspan.set(action=result.action)
            await ctx.note_guard(result, tool=call["name"])
            if result.action == "modify" and result.text is not None:
                content = result.text
        return content

    async def tools_node(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        last = state["messages"][-1]
        by_name = {tool.name: tool for tool in spec.tools(ctx)}
        rounds = state.get("tool_rounds", 0) + 1
        out: list[BaseMessage] = []
        calls = list(getattr(last, "tool_calls", None) or [])
        # A tool that needs the student's approval runs alone. Anything the model asked for in the
        # same round is not run (it could depend on the change, and the run may pause here).
        gated = next((c for c in calls if (getattr(by_name.get(c["name"]), "metadata", None) or {}).get("approval")), None)
        for call in calls:
            tool = by_name.get(call["name"])
            if tool is None:
                content = f"ERROR: there is no tool called {call['name']}."
                ctx.tracer.instant("tool", call["name"], status="error", error="unknown_tool")
            elif gated is not None and call is not gated:
                content = (
                    "ERROR: not run. A change that needs the student's approval is asked for on its own. "
                    "Ask for this again after that change has been decided."
                )
                ctx.tracer.instant("tool", call["name"], status="skipped", reason="needs approval alone")
            else:
                with ctx.tracer.under(holder.get("span")):
                    content = await _run_tool(tool, call, by_name, state, config)
            out.append(ToolMessage(content=content, tool_call_id=call["id"], name=call["name"]))
        # When the budget is used up the next model turn gets no tools, so it must answer.
        spent = rounds >= ctx.settings.agent_max_tool_calls
        return {"messages": out, "tool_rounds": rounds, "no_tools": spent}

    async def finish(state: AgentState) -> dict[str, Any]:
        text = message_text(state["messages"][-1])
        step = _plan_step(state)
        if spec.name == "study":
            # The critic reads the answer against the sources and, when it can, fixes what they do not say.
            with ctx.tracer.under(holder.get("span")):
                text = await review(ctx, text, ctx._turn)
        span = holder.pop("span", None)
        if span is not None:
            span.set(tool_rounds=state.get("tool_rounds", 0), answer_chars=len(text))
            ctx.tracer.end(span)
        index = state["step_index"] + 1
        if index < len(state["plan"]):  # another agent follows: keep the two answers apart
            ctx.emit({"type": "token", "text": "\n\n", "turn": ctx.next_turn()})
        return {"results": [{"agent": spec.name, "task": step.task, "text": text}], "step_index": index}

    graph = StateGraph(AgentState)
    graph.add_node("prepare", prepare)
    graph.add_node("model", model)
    graph.add_node("tools", tools_node)
    graph.add_node("finish", finish)
    graph.add_edge(START, "prepare")
    graph.add_edge("prepare", "model")
    graph.add_conditional_edges("model", after_model, {"tools": "tools", "finish": "finish"})
    graph.add_edge("tools", "model")
    graph.add_edge("finish", END)
    return graph.compile()


def build_graph(ctx: AgentContext, saver: BaseCheckpointSaver[Any] | None) -> Any:
    lines = agent_lines()
    allowed = set(AGENTS)

    async def guard_input(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        """The input rail. Rules decide almost every message; the student's own model is asked only
        when a message looks risky and might be innocent. A stopped message gets a short reply in
        the student's language and never reaches the router or an agent."""
        if ctx.guard is None:
            return {"blocked": False}
        with ctx.tracer.span("guardrail", "input") as gspan:
            decision = await ctx.guard.check_input(
                ctx.question, judge=make_judge(ctx, config), mask_optional=ctx.user.mask_personal_data
            )
            gspan.set(action=decision.action, blocked=decision.blocked, rail=decision.rail)
        await ctx.note_guard(decision)
        if not decision.blocked:
            return {"blocked": False, "guard": decision.detail()}
        ctx.emit({"type": "token", "text": refusal_text(decision.code, ctx.question), "turn": ctx.next_turn()})
        return {"blocked": True, "plan": [], "step_index": 0, "guard": decision.detail()}

    def after_guard(state: AgentState) -> str:
        return END if state.get("blocked") else "router"

    async def router(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        started = time.perf_counter()
        previous_user = next((m.content for m in reversed(ctx.history) if m.role == "user"), None)
        with ctx.tracer.span("router", "route message") as rspan:
            plan = await decide(ctx, lines, allowed, retrieval_query(ctx.question, previous_user), config)
            plan.steps = [s for s in plan.steps if s.agent in AGENTS] or [PlanStep(FALLBACK)]
            rspan.set(agents=[s.agent for s in plan.steps], shortcut=plan.shortcut, reason=plan.reason[:160])
        ms = int((time.perf_counter() - started) * 1000)
        info = plan.as_dict()
        ctx.emit({"type": "route", "agents": [s.agent for s in plan.steps], "reason": plan.reason,
                  "shortcut": plan.shortcut, "ms": ms})
        await ctx.record(node="router", agent="router", args=info, outcome=",".join(s.agent for s in plan.steps), ms=ms)
        try:
            async with ctx.db.session() as session:
                await runs.set_route(session, ctx.run_id, info)
        except Exception:
            pass
        return {"plan": [s.as_dict() for s in plan.steps], "step_index": 0}

    def next_agent(state: AgentState) -> str:
        index = state.get("step_index", 0)
        plan = state.get("plan", [])
        return plan[index]["agent"] if index < len(plan) else END

    parent = StateGraph(AgentState)
    parent.add_node("guard_input", guard_input)
    parent.add_node("router", router)
    for name, spec in AGENTS.items():
        parent.add_node(name, _agent_graph(ctx, spec))
        parent.add_conditional_edges(name, next_agent, _edges(END, *AGENTS))
    parent.add_edge(START, "guard_input")
    parent.add_conditional_edges("guard_input", after_guard, _edges("router", END))
    parent.add_conditional_edges("router", next_agent, _edges(END, *AGENTS))
    return parent.compile(checkpointer=saver)


# ==================================================================================================
# agents/runner.py
#
# Running the graph for one student message and turning what happens into events.
#
# `Turn` collects what the route needs to save afterwards (the answer, sources, steps, cards), no
# matter whether the run finished, failed or was stopped half-way.
# ==================================================================================================

logger = logging.getLogger("mindnest.agent")


@dataclass
class Turn:
    texts: dict[int, str] = field(default_factory=dict)
    discarded: set[int] = field(default_factory=set)
    sources: list[dict[str, Any]] = field(default_factory=list)
    degraded: bool = False
    steps: dict[int, dict[str, Any]] = field(default_factory=dict)
    cards: list[dict[str, Any]] = field(default_factory=list)
    route: dict[str, Any] | None = None
    # What each search of the materials found and how far to trust it (see rag/adaptive.py).
    retrievals: list[dict[str, Any]] = field(default_factory=list)
    # What the critic decided about the answer (passed | fixed | flagged | skipped, and the claims).
    critics: list[dict[str, Any]] = field(default_factory=list)
    # Changes to cards shown earlier (a proposal the student has now approved or declined).
    card_updates: list[dict[str, Any]] = field(default_factory=list)
    # Set when the run paused to ask the student: {"proposal": ..., "cursor": {"step", "turn"}}.
    interrupt: dict[str, Any] | None = None

    def apply(self, event: dict[str, Any]) -> None:
        kind = event.get("type")
        if kind == "token":
            turn = int(event.get("turn", 0))
            self.texts[turn] = self.texts.get(turn, "") + str(event.get("text", ""))
        elif kind == "discard":
            self.discarded.add(int(event.get("turn", 0)))
        elif kind == "sources":
            self.sources = list(event.get("items", []))
            self.degraded = bool(event.get("degraded"))
        elif kind == "step":
            self.steps[int(event["id"])] = {k: v for k, v in event.items() if k != "type"}
        elif kind == "card":
            self.cards.append({"kind": event.get("kind"), "data": event.get("data", {})})
        elif kind == "card_update":
            self.card_updates.append({k: v for k, v in event.items() if k != "type"})
        elif kind == "route":
            self.route = {k: v for k, v in event.items() if k != "type"}
        elif kind == "critic":
            if len(self.critics) < 4:
                self.critics.append({k: v for k, v in event.items() if k != "type"})
        elif kind == "retrieval":
            if len(self.retrievals) < 4:
                self.retrievals.append({k: v for k, v in event.items() if k != "type"})

    @property
    def answer(self) -> str:
        return "".join(t for n, t in self.texts.items() if n not in self.discarded)

    def step_list(self) -> list[dict[str, Any]]:
        return [self.steps[i] for i in sorted(self.steps)]


def _asked(payload: Any) -> dict[str, Any] | None:
    """The question a paused run is asking, from a graph "updates" payload (None if it is not one)."""
    if not isinstance(payload, dict):
        return None
    found = payload.get("__interrupt__")
    if not found:
        return None
    first = found[0] if isinstance(found, (list, tuple)) else found
    value = getattr(first, "value", first)
    return value if isinstance(value, dict) else None


async def stream_run(
    ctx: AgentContext, turn: Turn, tracing: RunTracing, thread: str,
    resume: dict[str, Any] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Yield the events of one run, in order, and record them in `turn`.

    With `resume`, the run continues from where it paused for the student's decision instead of
    starting over. If it pauses again (or for the first time) `turn.interrupt` is set and a
    proposal card event is the last thing yielded."""
    settings = ctx.settings
    config: dict[str, Any] = {
        **tracing.config(),
        "run_id": ctx.run_id,
        "recursion_limit": settings.agent_max_steps,
        "configurable": {"thread_id": thread},
    }
    try:
        async with asyncio.timeout(settings.agent_run_timeout_seconds):
            async with open_checkpointer(settings.database_url, ctx.user.id) as saver:
                if resume is None:
                    # A new message starts a fresh run on this conversation's thread.
                    await saver.adelete_thread(thread)
                graph = build_graph(ctx, saver)
                start: Any = (
                    {"step_index": 0, "plan": [], "results": [], "user_text": ctx.question, "blocked": False}
                    if resume is None else Command(resume=resume)
                )
                # subgraphs=True: the agents are subgraphs, and their events must come through too.
                async for _namespace, mode, payload in graph.astream(
                    start, config, stream_mode=["custom", "updates"], subgraphs=True,
                ):
                    if mode == "custom" and isinstance(payload, dict):
                        turn.apply(payload)
                        yield payload
                    elif mode == "updates":
                        asked = _asked(payload)
                        if asked is not None and turn.interrupt is None:
                            proposal = dict(asked.get("proposal") or {})
                            # The tool that is waiting runs again from its start when resumed, so
                            # numbering restarts one step before it.
                            turn.interrupt = {
                                "proposal": proposal,
                                "cursor": {"step": max(ctx.step_id - 1, 0), "turn": ctx._turn},
                            }
                            card = {
                                "type": "card", "kind": str(asked.get("kind") or "calendar_proposal"),
                                "data": {**proposal, "status": "pending", "run_id": str(ctx.run_id)},
                            }
                            turn.apply(card)
                            yield card
    except TimeoutError as exc:
        raise AgentError("timeout") from exc
