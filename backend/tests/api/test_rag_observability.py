"""The four retrieval types, the critic, chat memory and execution traces, end to end through the chat route.

Model calls are scripted (see FakeLLM). The helper calls the program makes for itself (rewrite a
question, write a HyDE passage, check an answer, chat summary) are answered with `llm.helper_reply`;
left as None they fail, which shows the rule-based fallbacks work."""

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from backend.core import get_settings

KEY = "sk-test-1234567890abcdef"
BIOLOGY = (
    b"Photosynthesis converts light energy into chemical energy inside chloroplasts. "
    b"The Calvin cycle then fixes carbon dioxide into sugars."
)
QUESTION = "How does photosynthesis convert light energy?"


def parse_sse(body: str) -> list[tuple[str, dict]]:  # type: ignore[type-arg]
    events = []
    for block in body.strip().split("\n\n"):
        lines = block.split("\n")
        assert lines[0].startswith("event: ") and lines[1].startswith("data: "), block
        events.append((lines[0][7:], json.loads(lines[1][6:])))
    return events


def of(events, kind):  # type: ignore[no-untyped-def]
    return [d for n, d in events if n == kind]


def names(events):  # type: ignore[no-untyped-def]
    return [n for n, _ in events]


def setup(user, ingest, files=None):  # type: ignore[no-untyped-def]
    """A subject with one or more uploaded files, and a provider key. Returns the subject id."""
    subject_id = user.post("/subjects", json={"name": "Biology"}).json()["id"]
    for name, body in (files or {"biology.txt": BIOLOGY}).items():
        material = user.post(f"/subjects/{subject_id}/materials", files={"file": (name, body)}).json()
        ingest(material["id"], user.id)
    user.request("PUT", "/settings/providers/openai", json={"api_key": KEY})
    return subject_id


def conversation_of(user, subject_id=None):  # type: ignore[no-untyped-def]
    return user.post("/conversations", json={"subject_id": subject_id}).json()["id"]


def send(user, conversation_id, content=QUESTION):  # type: ignore[no-untyped-def]
    response = user.post(f"/conversations/{conversation_id}/messages", json={"content": content})
    assert response.status_code == 200, response.text
    return parse_sse(response.text)


def run_id_of(events):  # type: ignore[no-untyped-def]
    return of(events, "meta")[0]["run_id"]


def traces_on(user, on=True):  # type: ignore[no-untyped-def]
    response = user.patch("/me", json={"detailed_traces": on})
    assert response.status_code == 200 and response.json()["detailed_traces"] is on


def stored_spans(owner_sql, run_id):  # type: ignore[no-untyped-def]
    return owner_sql("SELECT id FROM trace_spans WHERE run_id = :r", r=uuid.UUID(run_id))


# ------------------------------------------------------------------------- the setting


def test_detailed_traces_are_off_by_default_and_can_be_switched(make_user):  # type: ignore[no-untyped-def]
    user = make_user()
    assert user.get("/auth/me").json()["detailed_traces"] is False
    traces_on(user, True)
    assert user.get("/auth/me").json()["detailed_traces"] is True
    traces_on(user, False)
    assert user.patch("/me", json={"detailed_traces": None}).status_code == 422


# ------------------------------------------------------------------------- traces


def test_with_traces_off_only_the_totals_are_kept(make_user, ingest, llm, owner_sql):  # type: ignore[no-untyped-def]
    user = make_user()
    events = send(user, conversation_of(user, setup(user, ingest)))
    assert "span" not in names(events)
    assert names(events).index("trace") < names(events).index("done")
    trace = of(events, "trace")[0]
    assert trace["traced"] is False and trace["spans"] == []
    metrics = trace["metrics"]
    assert metrics["total_ms"] >= 0 and "errors" in metrics
    assert metrics["by_kind"]["llm"]["n"] >= 1 and metrics["retrieval_attempts"] >= 1

    stored = user.get(f"/agent-runs/{run_id_of(events)}/trace")
    assert stored.status_code == 200
    body = stored.json()
    assert body["spans"] == [] and body["status"] == "completed" and body["metrics"]["total_ms"] >= 0
    assert stored_spans(owner_sql, run_id_of(events)) == []


def test_with_traces_on_every_stage_is_streamed_and_stored(make_user, ingest, llm, owner_sql):  # type: ignore[no-untyped-def]
    user = make_user()
    traces_on(user)
    events = send(user, conversation_of(user, setup(user, ingest)))
    trace = of(events, "trace")[0]
    spans = trace["spans"]
    assert trace["traced"] is True and spans

    kinds = {s["kind"] for s in spans}
    assert {"run", "memory", "router", "agent", "llm", "retrieval", "guardrail"} <= kinds
    # A helper call that gets no answer (the fake model has none by default) shows as a failed "llm"
    # span, which is correct; nothing else should fail.
    assert next(s for s in spans if s["kind"] == "run")["status"] == "ok"
    assert all(s["status"] == "ok" for s in spans if s["kind"] not in ("llm", "critic") and s["name"] != "check answer"), [(s["kind"], s["name"], s["status"]) for s in spans if s["status"] != "ok"]

    # One run span at the top; every other span hangs under a span of the same run; numbers rise.
    ids = {s["id"] for s in spans}
    roots = [s for s in spans if s["parent"] is None]
    assert [r["kind"] for r in roots] == ["run"]
    assert all(s["parent"] in ids for s in spans if s["parent"] is not None)
    seqs = [s["seq"] for s in spans]
    assert seqs == sorted(set(seqs))

    # Spans were also sent while the answer was being written, before the final summary event.
    streamed = of(events, "span")
    assert streamed and {s["id"] for s in streamed} <= ids
    assert any(s["kind"] == "agent" for s in streamed)
    assert min(i for i, (n, _) in enumerate(events) if n == "span") < names(events).index("token")

    # The first search shows its score and decision.
    attempt = next(s for s in spans if s["name"].startswith("attempt 1"))
    assert 0 <= attempt["attrs"]["relevance"] <= 1 and attempt["attrs"]["passed"] in (True, False)

    # Stored spans match what was streamed, and the saved message points at them.
    stored = user.get(f"/agent-runs/{run_id_of(events)}/trace").json()
    assert [s["id"] for s in stored["spans"]] == [s["id"] for s in spans]
    assert len(stored_spans(owner_sql, run_id_of(events))) == len(spans)
    detail = user.get(f"/conversations/{of(events, 'meta')[0]['conversation_id']}").json()
    block = next(b for b in detail["messages"][-1]["blocks"] if b["type"] == "trace")
    assert block["run_id"] == run_id_of(events) and block["traced"] is True and block["metrics"]["spans"] == len(spans)


def test_switching_traces_off_again_stops_storing_spans(make_user, ingest, llm, owner_sql):  # type: ignore[no-untyped-def]
    user = make_user()
    conversation = conversation_of(user, setup(user, ingest))
    traces_on(user)
    first = send(user, conversation)
    traces_on(user, False)
    second = send(user, conversation)
    assert of(second, "trace")[0]["spans"] == [] and "span" not in names(second)
    assert stored_spans(owner_sql, run_id_of(second)) == []
    assert len(stored_spans(owner_sql, run_id_of(first))) > 0  # the earlier trace is still there


def test_a_trace_belongs_to_its_student(make_user, anon, ingest, llm):  # type: ignore[no-untyped-def]
    user, other = make_user(), make_user()
    traces_on(user)
    run_id = run_id_of(send(user, conversation_of(user, setup(user, ingest))))
    assert other.get(f"/agent-runs/{run_id}/trace").status_code == 404
    assert anon.get(f"/agent-runs/{run_id}/trace").status_code == 401
    assert user.get(f"/agent-runs/{uuid.uuid4()}/trace").status_code == 404
    assert user.get("/agent-runs/not-a-uuid/trace").status_code == 422


def test_personal_data_is_not_kept_in_a_trace(make_user, ingest, llm):  # type: ignore[no-untyped-def]
    user = make_user()
    traces_on(user)
    events = send(user, conversation_of(user, setup(user, ingest)), "Explain photosynthesis, call me on +91 98765 43210")
    stored = user.get(f"/agent-runs/{run_id_of(events)}/trace").text
    assert "98765" not in stored and "98765" not in json.dumps(of(events, "trace")[0])


def test_a_failed_answer_still_has_a_trace_that_shows_the_error(make_user, ingest, llm):  # type: ignore[no-untyped-def]
    user = make_user()
    traces_on(user)
    conversation = conversation_of(user, setup(user, ingest))
    llm.error, llm.fail_after = "provider_unavailable", 0
    events = send(user, conversation)
    assert names(events)[-1] == "error"
    trace = of(events, "trace")[0]
    assert trace["metrics"]["errors"] >= 1 and any(s["status"] == "error" for s in trace["spans"])
    assert next(s for s in trace["spans"] if s["kind"] == "run")["status"] == "error"
    stored = user.get(f"/agent-runs/{run_id_of(events)}/trace").json()
    assert stored["status"] == "failed" and stored["error"]


# ------------------------------------------------------------------------- approvals


def test_an_approval_continues_the_same_trace(make_user, link_google, calendar_api, llm):  # type: ignore[no-untyped-def]
    user = make_user()
    traces_on(user)
    user.request("PUT", "/settings/providers/openai", json={"api_key": KEY})
    link_google(user)
    llm.route, llm.pieces = "calendar", ["All done."]
    llm.tool_script = [[{"name": "add_event", "args": {
        "summary": "Revise cells", "day": (datetime.now(UTC).date() + timedelta(days=3)).isoformat(),
        "start_time": "18:30", "minutes": 45}}]]
    conversation = conversation_of(user)
    events = send(user, conversation, "Put a study session on my calendar")
    run_id = run_id_of(events)
    before = user.get(f"/agent-runs/{run_id}/trace").json()
    assert before["spans"] and before["status"] == "interrupted"

    response = user.post(f"/conversations/{conversation}/runs/{run_id}/decision", json={"decision": "approve"})
    assert response.status_code == 200, response.text
    after_events = parse_sse(response.text)
    assert of(after_events, "trace")[0]["traced"] is True

    after = user.get(f"/agent-runs/{run_id}/trace").json()
    seqs = [s["seq"] for s in after["spans"]]
    assert len(after["spans"]) > len(before["spans"]) and seqs == sorted(set(seqs))
    assert [s["id"] for s in after["spans"]][: len(before["spans"])] == [s["id"] for s in before["spans"]]
    resumed = next(s for s in after["spans"] if s["name"] == "after approval")
    assert resumed["parent"] is None and resumed["start_ms"] >= max(s["start_ms"] for s in before["spans"])
    assert after["status"] == "completed"


# ------------------------------------------------------------------------- memory


def _summary_row(owner_sql, conversation):  # type: ignore[no-untyped-def]
    return owner_sql(
        "SELECT memory_summary, memory_summarized_until FROM conversations WHERE id = :c",
        c=uuid.UUID(conversation),
    )[0]


def test_older_messages_are_folded_into_a_summary_and_only_recent_ones_are_sent(  # type: ignore[no-untyped-def]
    make_user, ingest, llm, owner_sql, monkeypatch
):
    settings = get_settings()
    monkeypatch.setattr(settings, "memory_recent_turns", 1)
    monkeypatch.setattr(settings, "memory_summary_trigger", 2)
    summary = "The student is studying photosynthesis for a biology exam on Friday."
    llm.helper_reply = lambda system, user_text: summary if "SUMMARY SO FAR" in user_text else None
    user = make_user()
    conversation = conversation_of(user, setup(user, ingest))

    send(user, conversation, "What is photosynthesis in plants?")
    assert not _summary_row(owner_sql, conversation)["memory_summary"]  # nothing has aged out yet
    send(user, conversation, "Where does the Calvin cycle happen?")
    stored = _summary_row(owner_sql, conversation)
    assert stored["memory_summary"] == summary and stored["memory_summarized_until"] is not None

    send(user, conversation, "And what does it produce?")
    call = llm.calls[-1]  # helper calls (the summary) are kept apart, so this is the agent's call
    assert "EARLIER IN THIS CHAT" in call["system"] and summary in call["system"]
    sent = json.dumps([m.content for m in call["messages"]])
    assert "And what does it produce?" in sent and "What is photosynthesis in plants?" not in sent
    assert len(call["messages"]) <= 3


def test_without_a_model_the_summary_falls_back_to_a_list_of_questions(  # type: ignore[no-untyped-def]
    make_user, ingest, llm, owner_sql, monkeypatch
):
    settings = get_settings()
    monkeypatch.setattr(settings, "memory_recent_turns", 1)
    monkeypatch.setattr(settings, "memory_summary_trigger", 2)
    llm.helper_reply = None
    user = make_user()
    conversation = conversation_of(user, setup(user, ingest))
    send(user, conversation, "What is photosynthesis in plants?")
    send(user, conversation, "Where does the Calvin cycle happen?")
    assert "The student asked: What is photosynthesis in plants?" in _summary_row(owner_sql, conversation)["memory_summary"]


def test_a_summary_is_masked_before_it_is_stored(make_user, ingest, llm, owner_sql, monkeypatch):  # type: ignore[no-untyped-def]
    settings = get_settings()
    monkeypatch.setattr(settings, "memory_recent_turns", 1)
    monkeypatch.setattr(settings, "memory_summary_trigger", 2)
    llm.helper_reply = lambda system, user_text: (
        "The student can be reached on +91 98765 43210 and studies biology." if "SUMMARY SO FAR" in user_text else None
    )
    user = make_user()
    conversation = conversation_of(user, setup(user, ingest))
    send(user, conversation, "What is photosynthesis in plants?")
    send(user, conversation, "Where does the Calvin cycle happen?")
    assert "98765" not in _summary_row(owner_sql, conversation)["memory_summary"]


def test_memory_can_be_switched_off(make_user, ingest, llm, owner_sql, monkeypatch):  # type: ignore[no-untyped-def]
    settings = get_settings()
    monkeypatch.setattr(settings, "memory_summary", False)
    monkeypatch.setattr(settings, "memory_recent_turns", 1)
    monkeypatch.setattr(settings, "memory_summary_trigger", 1)
    user = make_user()
    conversation = conversation_of(user, setup(user, ingest))
    for text in ("What is photosynthesis in plants?", "Where does the Calvin cycle happen?", "And what does it produce?"):
        send(user, conversation, text)
    assert not _summary_row(owner_sql, conversation)["memory_summary"]
    assert "EARLIER IN THIS CHAT" not in llm.calls[-1]["system"]


# ------------------------------------------------------------------------- the four types


def retrieval_of(events):  # type: ignore[no-untyped-def]
    return of(events, "retrieval")[0]


def test_a_good_first_search_answers_from_the_notes_in_one_attempt(make_user, ingest, llm):  # type: ignore[no-untyped-def]
    user = make_user()
    events = send(user, conversation_of(user, setup(user, ingest)))
    found = retrieval_of(events)
    assert found["mode"] == "self_rag" and found["status"] == "ok"
    assert [a["step"] for a in found["attempts"]] == ["search"] and found["attempts"][0]["passed"] is True
    assert of(events, "sources")[-1]["items"][0]["filename"] == "biology.txt"
    assert names(events)[-1] == "done"


def test_each_attempt_is_streamed_while_the_search_is_going(make_user, ingest, llm):  # type: ignore[no-untyped-def]
    user = make_user()
    events = send(user, conversation_of(user, setup(user, ingest)))
    tries = of(events, "attempt")
    assert [t["step"] for t in tries] == ["search"] and tries[0]["n"] == 1
    assert names(events).index("attempt") < names(events).index("retrieval")


def test_a_weak_search_is_rewritten_then_tried_again(make_user, ingest, llm):  # type: ignore[no-untyped-def]
    llm.helper_reply = lambda system, user_text: (
        "photosynthesis converts light energy chloroplasts" if "Rewrite the student's latest message" in system else None
    )
    user = make_user()
    events = send(user, conversation_of(user, setup(user, ingest)), "zebra quantum")
    found = retrieval_of(events)
    assert [a["step"] for a in found["attempts"]][:2] == ["search", "rewrite"]
    assert found["attempts"][0]["passed"] is False and found["status"] == "ok"
    assert found["query"] == "photosynthesis converts light energy chloroplasts"
    assert of(events, "sources")[-1]["items"][0]["filename"] == "biology.txt"


def test_hyde_is_the_third_attempt(make_user, ingest, llm, monkeypatch):  # type: ignore[no-untyped-def]
    def helper(system, user_text):  # type: ignore[no-untyped-def]
        if "Rewrite the student's latest message" in system:
            return "green stuff again"
        if "Write 2 or 3 sentences" in system:
            return "Photosynthesis converts light energy into chemical energy inside chloroplasts."
        return None

    llm.helper_reply = helper
    scores = iter([0.1, 0.1, 0.9])  # the fake reranker only counts shared words; script the three judgements
    monkeypatch.setattr("rag.retrieve.relevance", lambda passages: next(scores))
    user = make_user()
    events = send(user, conversation_of(user, setup(user, ingest)), "zebra quantum")
    found = retrieval_of(events)
    assert [a["step"] for a in found["attempts"]] == ["search", "rewrite", "hyde"]
    assert found["status"] == "ok" and found["attempts"][-1]["passed"] is True


def test_when_every_attempt_is_weak_the_answer_is_generated_and_says_so(make_user, ingest, llm):  # type: ignore[no-untyped-def]
    user = make_user()
    events = send(user, conversation_of(user, setup(user, ingest)), "zebra quantum")
    found = retrieval_of(events)
    assert found["status"] == "generated" and len(found["attempts"]) >= 2
    assert of(events, "sources")[-1]["items"] == []
    system = llm.calls[-1]["system"]
    assert "This answer is generated by AI from general knowledge. It is not from your notes." in system
    assert names(events)[-1] == "done"
    assert of(events, "critic") == []  # nothing to check against


def test_the_student_picks_the_type_per_question_and_as_a_default(make_user, ingest, llm):  # type: ignore[no-untyped-def]
    user = make_user()
    conversation = conversation_of(user, setup(user, ingest))
    assert user.get("/auth/me").json()["rag_mode"] is None
    assert user.patch("/me", json={"rag_mode": "hybrid"}).json()["rag_mode"] == "hybrid"
    assert user.patch("/me", json={"rag_mode": "bogus"}).status_code == 422
    assert retrieval_of(send(user, conversation))["mode"] == "hybrid"
    response = user.post(f"/conversations/{conversation}/messages", json={"content": QUESTION, "rag_mode": "dense"})
    assert retrieval_of(parse_sse(response.text))["mode"] == "dense"
    assert user.patch("/me", json={"rag_mode": None}).json()["rag_mode"] is None


@pytest.mark.parametrize("mode", ["dense", "hybrid", "hybrid_rerank"])
def test_the_plain_types_search_once_and_never_ask_the_model(make_user, ingest, llm, mode):  # type: ignore[no-untyped-def]
    user = make_user()
    conversation = conversation_of(user, setup(user, ingest))
    response = user.post(f"/conversations/{conversation}/messages", json={"content": "green stuff", "rag_mode": mode})
    found = retrieval_of(parse_sse(response.text))
    assert found["mode"] == mode and len(found["attempts"]) == 1
    assert not any("Rewrite the student's latest message" in c["system"] for c in llm.helper_calls)


def test_a_search_that_fails_is_reported_not_raised(make_user, ingest, llm, monkeypatch):  # type: ignore[no-untyped-def]
    async def broken(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise RuntimeError("database hiccup")

    monkeypatch.setattr("rag.retrieve.retrieve", broken)
    user = make_user()
    events = send(user, conversation_of(user, setup(user, ingest)))
    found = retrieval_of(events)
    assert found["status"] == "failed" and found["attempts"][0]["error"] == "RuntimeError"
    assert of(events, "sources")[-1]["items"] == []
    assert "searching the student's materials failed" in llm.calls[-1]["system"]
    assert names(events)[-1] == "done"


def test_if_the_search_itself_breaks_one_plain_search_is_made(make_user, ingest, llm, monkeypatch):  # type: ignore[no-untyped-def]
    async def broken(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise RuntimeError("bug")

    monkeypatch.setattr("rag.retrieve.search", broken)
    user = make_user()
    events = send(user, conversation_of(user, setup(user, ingest)))
    assert of(events, "sources")[-1]["items"][0]["filename"] == "biology.txt"
    assert "retrieval" not in names(events) and names(events)[-1] == "done"


# ------------------------------------------------------------------------- the version handler

FEE_OLD = b"The hostel fee is 1000 rupees per semester for every student."
FEE_NEW = b"The hostel fee is 1200 rupees per semester for every student."


def test_an_older_version_of_a_file_is_set_aside_and_the_model_is_told(make_user, ingest, llm):  # type: ignore[no-untyped-def]
    user = make_user()
    subject = setup(user, ingest, {"Hostel Fee 2023.txt": FEE_OLD, "Hostel Fee 2024.txt": FEE_NEW})
    events = send(user, conversation_of(user, subject), "What is the hostel fee per semester?")
    found = retrieval_of(events)
    assert [v["kept"] for v in found["versions"]] == ["Hostel Fee 2024.txt"]
    assert found["versions"][0]["dropped"] == ["Hostel Fee 2023.txt"]
    assert [i["filename"] for i in of(events, "sources")[-1]["items"]] == ["Hostel Fee 2024.txt"]
    assert "Hostel Fee 2023.txt" in llm.calls[-1]["system"] and "older" in llm.calls[-1]["system"].lower()


def test_the_version_handler_can_be_switched_off(make_user, ingest, llm, monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setattr(get_settings(), "rag_version_handler", False)
    user = make_user()
    subject = setup(user, ingest, {"Hostel Fee 2023.txt": FEE_OLD, "Hostel Fee 2024.txt": FEE_NEW})
    events = send(user, conversation_of(user, subject), "What is the hostel fee per semester?")
    assert retrieval_of(events)["versions"] == []
    assert len(of(events, "sources")[-1]["items"]) == 2


# ------------------------------------------------------------------------- the critic


def checker(claims: str, fixed: str | None = None):  # type: ignore[no-untyped-def]
    def reply(system: str, user_text: str) -> str | None:
        if "List each factual claim" in system:
            return claims
        if "Rewrite the ANSWER" in system:
            return fixed
        return None

    return reply


def test_an_answer_the_notes_support_passes_the_critic(make_user, ingest, llm):  # type: ignore[no-untyped-def]
    llm.helper_reply = checker('{"unsupported": []}')
    user = make_user()
    events = send(user, conversation_of(user, setup(user, ingest)))
    (verdict,) = of(events, "critic")
    assert verdict["status"] == "passed" and verdict["unsupported"] == []
    assert any(d.get("agent") == "critic" and d["status"] == "done" for d in of(events, "step"))
    saved = user.get(f"/conversations/{of(events, 'meta')[0]['conversation_id']}").json()["messages"][-1]["blocks"]
    assert next(b for b in saved if b["type"] == "critic")["status"] == "passed"


def test_an_unsupported_claim_is_fixed_and_the_old_words_are_taken_back(make_user, ingest, llm):  # type: ignore[no-untyped-def]
    fixed = "Photosynthesis converts light energy into chemical energy in chloroplasts [1]."
    llm.helper_reply = checker(
        '{"unsupported": [{"claim": "it happens at night", "reason": "the notes say nothing about night"}]}', fixed
    )
    user = make_user()
    events = send(user, conversation_of(user, setup(user, ingest)))
    (verdict,) = of(events, "critic")
    assert verdict["status"] == "fixed" and verdict["unsupported"][0]["claim"] == "it happens at night"
    discarded = {d["turn"] for d in of(events, "discard")}
    shown = {d["turn"]: "" for d in of(events, "token")}
    for token in of(events, "token"):
        shown[token["turn"]] += token["text"]
    assert "".join(t for n, t in shown.items() if n not in discarded).strip().startswith(fixed[:40])
    saved = user.get(f"/conversations/{of(events, 'meta')[0]['conversation_id']}").json()["messages"][-1]["blocks"]
    assert next(b for b in saved if b["type"] == "text")["text"].startswith(fixed[:40])


def test_a_rewrite_that_cannot_be_used_leaves_the_answer_and_flags_the_claim(make_user, ingest, llm):  # type: ignore[no-untyped-def]
    llm.helper_reply = checker('{"unsupported": [{"claim": "x", "reason": "y"}]}', "ok")
    user = make_user()
    events = send(user, conversation_of(user, setup(user, ingest)))
    assert of(events, "critic")[0]["status"] == "flagged" and of(events, "discard") == []


def test_a_critic_that_cannot_answer_never_costs_the_student_the_answer(make_user, ingest, llm):  # type: ignore[no-untyped-def]
    user = make_user()  # the fake model gives helpers no answer by default
    events = send(user, conversation_of(user, setup(user, ingest)))
    assert of(events, "critic")[0]["status"] == "skipped" and names(events)[-1] == "done"


def test_the_critic_can_be_switched_off(make_user, ingest, llm, monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setattr(get_settings(), "agent_critic", False)
    user = make_user()
    events = send(user, conversation_of(user, setup(user, ingest)))
    assert of(events, "critic") == [] and not any(d.get("agent") == "critic" for d in of(events, "step"))
