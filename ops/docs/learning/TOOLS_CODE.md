# MindNest AI: individual agent tool code

Extracted from `agentic/agents.py`. Each tool = args schema + function + registration via `agent_tool(...)`.


---

## materials.py


### `list_materials`  (agent: 'materials')

Description given to the model: "List the student's uploaded files (name, subject, status)."

```python
class ListArgs(BaseModel):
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

# registration
        agent_tool(ctx, "materials", "list_materials",
                   "List the student's uploaded files (name, subject, status).",
                   ListArgs, _list_materials, lambda a: a.get("subject") or ""),
```

### `read_material`  (agent: 'materials')

Description given to the model: 'Read part of one file: its start, a page, or the parts about a question.'

```python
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

# registration
        agent_tool(ctx, "materials", "read_material",
                   "Read part of one file: its start, a page, or the parts about a question.",
                   ReadArgs, _read_material, lambda a: a.get("material", ""), untrusted=False),
```

### `get_material_overview`  (agent: 'materials')

Description given to the model: 'Get passages spread across one whole file, to write a summary from.'

```python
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

# registration
        agent_tool(ctx, "materials", "get_material_overview",
                   "Get passages spread across one whole file, to write a summary from.",
                   OverviewArgs, _overview, lambda a: a.get("material", ""), untrusted=False),
```

---

## quiz.py


### `create_quiz`  (agent: 'quiz')

Description given to the model: "Create a quiz about a subject and/or topic. Uses the student's notes when they cover the topic, otherwise the AI's general knowledge. Returns at once; the questions are written in the background."

```python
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

# registration
        agent_tool(
            ctx, "quiz", "create_quiz",
            "Create a quiz about a subject and/or topic. Uses the student's notes when they cover the "
            "topic, otherwise the AI's general knowledge. Returns at once; the questions are written in the background.",
            CreateQuizArgs, _create_quiz, lambda a: " · ".join(x for x in (a.get("topic"), a.get("subject")) if x),
        ),
```

### `start_quiz`  (agent: 'quiz')

Description given to the model: 'Open an attempt at a quiz that is ready.'

```python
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

# registration
        agent_tool(ctx, "quiz", "start_quiz", "Open an attempt at a quiz that is ready.",
                   QuizIdArgs, _start_quiz, lambda a: a.get("quiz_id", "")),
```

### `list_quizzes`  (agent: 'quiz')

Description given to the model: "List the student's recent quizzes with their last scores."

```python
async def _list_quizzes(ctx: AgentContext) -> str:
    quizzes = await via_route(quiz_routes.list_quizzes(ctx.user, ctx.db))
    if not quizzes:
        return "The student has no quizzes yet."
    lines = []
    for q in quizzes[:15]:
        last = f", last score {round(q.last_attempt.percent * 100)}%" if q.last_attempt and q.last_attempt.percent is not None else ""
        lines.append(f"- id {q.id} | {q.title} | {q.status} | {q.question_count} questions{last}")
    return "\n".join(lines)

# registration
        agent_tool(ctx, "quiz", "list_quizzes", "List the student's recent quizzes with their last scores.",
                   NoArgs, _list_quizzes, lambda a: ""),
```

### `start_revision`  (agent: 'quiz')

Description given to the model: 'Make a revision quiz from the flashcards that are due today.'

```python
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

# registration
        agent_tool(ctx, "quiz", "start_revision", "Make a revision quiz from the flashcards that are due today.",
                   RevisionArgs, _start_revision, lambda a: a.get("subject") or ""),
```

---

## planner.py


### `list_exams`  (agent: 'planner')

Description given to the model: "List the student's saved exams."

```python
async def _list_exams(ctx: AgentContext) -> str:
    exams = await via_route(planner_routes.list_exams(ctx.user, ctx.db))
    if not exams:
        return "The student has no exams saved."
    return "\n".join(
        f"- id {e.id} | {e.title} | {e.exam_on.isoformat()} | {e.days_left} days left"
        + (f" | {e.subject_name}" if e.subject_name else "")
        for e in exams
    )

# registration
        agent_tool(ctx, "planner", "list_exams", "List the student's saved exams.", NoArgs, _list_exams, lambda a: ""),
```

### `add_exam`  (agent: 'planner')

Description given to the model: 'Save an exam with its date.'

```python
class AddExamArgs(BaseModel):
    title: str = Field(description="Short exam name, e.g. 'Operating Systems midterm'.", min_length=1, max_length=120)
    day: date = Field(description="The exam day, YYYY-MM-DD.")
    subject: str | None = Field(default=None, description="One of the student's subjects, if it clearly belongs to one.")
    notes: str = Field(default="", max_length=1000)

async def _add_exam(ctx: AgentContext, title: str, day: date, subject: str | None = None, notes: str = "") -> str:
    body = planner_routes.ExamIn(title=title, exam_on=day, subject_id=_subject_id(ctx, subject), notes=notes)
    exam = await via_route(planner_routes.create_exam(body, ctx.user, ctx.db, ctx.limiter))
    ctx.emit({"type": "card", "kind": "exam", "data": {
        "id": str(exam.id), "title": exam.title, "exam_on": exam.exam_on.isoformat(),
        "days_left": exam.days_left, "subject": exam.subject_name}})
    return f"Exam saved: id {exam.id}, '{exam.title}' on {exam.exam_on.isoformat()} ({exam.days_left} days left)."

# registration
        agent_tool(ctx, "planner", "add_exam", "Save an exam with its date.", AddExamArgs, _add_exam,
                   lambda a: f"{a.get('title', '')} · {a.get('day', '')}"),
```

### `list_tasks`  (agent: 'planner')

Description given to the model: 'List planned study tasks in a date range.'

```python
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

# registration
        agent_tool(ctx, "planner", "list_tasks", "List planned study tasks in a date range.", ListTasksArgs, _list_tasks,
                   lambda a: f"{a.get('first') or 'today'} → {a.get('last') or ''}"),
```

### `add_task`  (agent: 'planner')

Description given to the model: 'Add one study task on a day.'

```python
class AddTaskArgs(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    day: date = Field(description="The day to do it, YYYY-MM-DD.")
    minutes: int = Field(default=30, ge=5, le=480)
    subject: str | None = None

async def _add_task(ctx: AgentContext, title: str, day: date, minutes: int = 30, subject: str | None = None) -> str:
    body = planner_routes.TaskIn(title=title, planned_for=day, minutes=minutes, subject_id=_subject_id(ctx, subject))
    task = await via_route(planner_routes.create_task(body, ctx.user, ctx.db, ctx.limiter))
    ctx.emit({"type": "card", "kind": "plan", "data": _plan_card([task], day.isoformat())})
    return f"Task added: id {task.id}, '{task.title}' on {task.planned_for.isoformat()} for {task.minutes} minutes."

# registration
        agent_tool(ctx, "planner", "add_task", "Add one study task on a day.", AddTaskArgs, _add_task,
                   lambda a: f"{a.get('title', '')} · {a.get('day', '')}"),
```

### `update_task`  (agent: 'planner')

Description given to the model: 'Move a task to another day, change its minutes, or mark it done or skipped.'

```python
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

# registration
        agent_tool(ctx, "planner", "update_task", "Move a task to another day, change its minutes, or mark it done or skipped.",
                   UpdateTaskArgs, _update_task, lambda a: a.get("status") or str(a.get("day") or "")),
```

### `generate_plan`  (agent: 'planner')

Description given to the model: 'Make the study plan for the next days from exams, assignments, due flashcards and weak subjects.'

```python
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

# registration
        agent_tool(ctx, "planner", "generate_plan", "Make the study plan for the next days from exams, assignments, due flashcards and weak subjects.",
                   GenerateArgs, _generate_plan, lambda a: f"{a.get('days', DEFAULT_HORIZON)} days"),
```

---

## calendar.py


### `calendar_status`  (agent: 'calendar')

Description given to the model: 'Check whether Google Calendar is connected.'

```python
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

# registration
        agent_tool(ctx, "calendar", "calendar_status", "Check whether Google Calendar is connected.",
                   NoArgs, _status, lambda a: ""),
```

### `list_events`  (agent: 'calendar')

Description given to the model: "List the events on the student's MindNest AI calendar in a date range (shows them as a card)."

```python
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

# registration
        agent_tool(ctx, "calendar", "list_events",
                   "List the events on the student's MindNest AI calendar in a date range (shows them as a card).",
                   ListArgs, _list_events, lambda a: " → ".join(str(x) for x in (a.get("start"), a.get("end")) if x)),
```

### `add_event`  (agent: 'calendar')

Description given to the model: "Propose adding an event to the student's Google Calendar. Pauses for their approval."

```python
class AddArgs(BaseModel):
    summary: str = Field(description="The event title.", min_length=1, max_length=200)
    day: date = Field(description="The day, YYYY-MM-DD.")
    start_time: str = Field(default="", description="HH:MM on a 24-hour clock. Leave empty for an all-day event.", max_length=5)
    minutes: int = Field(default=60, ge=5, le=1440, description="Length in minutes (ignored for all-day events).")
    description: str = Field(default="", max_length=2000)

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

# registration
        agent_tool(ctx, "calendar", "add_event",
                   "Propose adding an event to the student's Google Calendar. Pauses for their approval.",
                   AddArgs, _add_event, lambda a: str(a.get("summary", "")), approval=True),
```

### `move_event`  (agent: 'calendar')

Description given to the model: "Propose changing an event (day, time, length, title) on the student's Google Calendar. Pauses for their approval."

```python
class MoveArgs(EventIdArgs):
    summary: str | None = Field(default=None, max_length=200, description="New title, only if it changes.")
    day: date | None = Field(default=None, description="New day, YYYY-MM-DD, only if it changes.")
    start_time: str | None = Field(default=None, max_length=8, description='New HH:MM, or "all-day" to make it an all-day event. Only if it changes.')
    minutes: int | None = Field(default=None, ge=5, le=1440, description="New length in minutes, only if it changes.")
    description: str | None = Field(default=None, max_length=2000)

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

# registration
        agent_tool(ctx, "calendar", "move_event",
                   "Propose changing an event (day, time, length, title) on the student's Google Calendar. Pauses for their approval.",
                   MoveArgs, _move_event, lambda a: str(a.get("event_id", "")), approval=True),
```

### `remove_event`  (agent: 'calendar')

Description given to the model: "Propose deleting an event from the student's Google Calendar. Pauses for their approval."

```python
class EventIdArgs(BaseModel):
    event_id: str = Field(description="The id of an event, from list_events.", min_length=1, max_length=200)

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

# registration
        agent_tool(ctx, "calendar", "remove_event",
                   "Propose deleting an event from the student's Google Calendar. Pauses for their approval.",
                   EventIdArgs, _remove_event, lambda a: str(a.get("event_id", "")), approval=True),
```

---

## assignment.py


### `list_assignments`  (agent: 'assignment')

Description given to the model: "List the student's assignments."

```python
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

# registration
        agent_tool(ctx, "assignment", "list_assignments", "List the student's assignments.", NoArgs, _list_assignments, lambda a: ""),
```

### `get_assignment`  (agent: 'assignment')

Description given to the model: 'Read one assignment with its brief and draft.'

```python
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

# registration
        agent_tool(ctx, "assignment", "get_assignment", "Read one assignment with its brief and draft.", AssignmentIdArgs,
                   _get_assignment, lambda a: a.get("assignment_id", "")),
```

### `add_assignment`  (agent: 'assignment')

Description given to the model: 'Save a new assignment.'

```python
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

# registration
        agent_tool(ctx, "assignment", "add_assignment", "Save a new assignment.", AddArgs, _add_assignment,
                   lambda a: a.get("title", "")),
```

### `update_assignment`  (agent: 'assignment')

Description given to the model: "Change an assignment, or save the student's draft."

```python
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

# registration
        agent_tool(ctx, "assignment", "update_assignment", "Change an assignment, or save the student's draft.", UpdateArgs,
                   _update_assignment, lambda a: ", ".join(k for k in ("title", "brief", "draft", "due", "status") if a.get(k) is not None)),
```

### `get_help`  (agent: 'assignment')

Description given to the model: 'Start a coaching breakdown, outline, or feedback on the draft (written in the background).'

```python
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

# registration
        agent_tool(ctx, "assignment", "get_help", "Start a coaching breakdown, outline, or feedback on the draft (written in the background).",
                   HelpArgs, _get_help, lambda a: a.get("kind", "")),
```

---

## common.py


### `list_subjects`  (agent: agent)

Description given to the model: "List the student's subjects and how many processed files each has."

```python
class NoArgs(BaseModel):
    pass

async def _list_subjects(ctx: AgentContext) -> str:
    if not ctx.subjects:
        return "The student has no subjects yet."
    return "\n".join(f"- {s.name}: {s.ready_materials} processed file(s)" for s in ctx.subjects)

# registration
    return agent_tool(
        ctx, agent, "list_subjects",
        "List the student's subjects and how many processed files each has.",
        NoArgs, _list_subjects, lambda a: "", untrusted=True,
    )
```

### `search_materials`  (agent: agent)

Description given to the model: "Search the student's own uploaded materials (notes, slides, PDFs) for passages about a topic. Returns numbered <source> passages. Cite them with their number in square brackets, like [3]."

```python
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
    if not result.text:
        return "No passages in the student's materials match this search."
    note = "" if not result.degraded else "(Meaning search was unavailable, so this used word matching only.)\n"
    return f"{note}SOURCES:\n{result.text}"

# registration
    return agent_tool(
        ctx, agent, "search_materials",
        "Search the student's own uploaded materials (notes, slides, PDFs) for passages about a "
        "topic. Returns numbered <source> passages. Cite them with their number in square "
        "brackets, like [3].",
        SearchArgs, _search, lambda a: a.get("query", ""), untrusted=False,
    )
```


_Tools extracted with an explicit name: 25_
