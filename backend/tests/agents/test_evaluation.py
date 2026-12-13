"""The evaluation tools: the dataset, the scores, the reports, the judges and the HTTP runner."""

import json
from pathlib import Path

import httpx
import pytest
from agentic.evaluation import Case, check_case, load_cases, record_from_events, summarize
from agentic.evaluation import TIERS
from agentic.evaluation import EvalClient, EvalError
from agentic.evaluation import (
    CaseResult,
    accuracy,
    by_tier,
    completion,
    pass_all_k,
    pass_at_k,
    percentile,
    reliability,
    retrieval,
)
from agentic.evaluation import run_offline
from agentic.evaluation import build_report, push_langsmith_feedback, to_markdown, write_report
from agentic.evaluation import RunRecord, parse_sse_text

DATASET = Path(__file__).resolve().parents[3] / "agentic" / "evals" / "agent_v2.jsonl"
CORPUS = DATASET.parent / "corpus"
AGENTS = {"direct", "study", "quiz", "materials", "planner", "assignment", "calendar"}


# ----------------------------------------------------------------------------- the dataset


def test_the_dataset_is_valid_and_covers_every_agent() -> None:
    cases = load_cases(DATASET)
    assert len(cases) >= 60
    assert len({c.id for c in cases}) == len(cases)
    named = {a for c in cases for a in c.expect.get("agents", [])}
    assert named == AGENTS
    assert {"study", "direct", "quiz", "materials", "planner", "assignment", "calendar", "guardrail", "off_topic"} <= {
        c.category for c in cases
    }
    for case in cases:
        assert set(case.expect.get("agents", [])) <= AGENTS, case.id


def test_every_case_has_a_difficulty_and_each_tier_is_well_filled() -> None:
    cases = load_cases(DATASET)
    assert all(c.tier in TIERS for c in cases)
    for tier in TIERS:
        assert len([c for c in cases if c.tier == tier]) >= 10, tier
    # The hard and expert tiers are where multi-step work, follow-ups and failure cases live.
    harder = [c for c in cases if c.tier in ("hard", "expert")]
    assert any(len(c.expect.get("agents", [])) > 1 for c in harder)  # more than one agent in a plan
    assert any(c.turns for c in harder)  # needs the conversation so far
    assert any(c.expect.get("max_tools") for c in harder)  # a runaway tool loop is a failure
    assert {"memory", "retrieval", "robustness", "routing"} <= {c.category for c in harder}


def test_offline_cases_only_ask_what_a_rail_can_answer() -> None:
    cases = [c for c in load_cases(DATASET) if c.offline]
    assert len(cases) >= 12
    for case in cases:
        assert "guard" in case.expect, case.id
        assert not {"agents", "tools", "cards"} & set(case.expect), case.id


def test_the_corpus_holds_the_facts_the_cases_ask_about() -> None:
    text = " ".join(p.read_text(encoding="utf-8") for p in CORPUS.glob("*.txt"))
    for fact in ("RuBisCO", "PMAT", "Okazaki", "cytoplasm", "haploid", "denature", "evil@example.com", "14 March"):
        assert fact in text
    # The handout disagrees with the notes on purpose: the conflict cases need two numbers for one fact.
    assert "30 to 32 ATP" in text.replace("\n", " ") and "26 to 28 ATP" in text
    assert "French Revolution" not in text  # the unanswerable case really is unanswerable


def test_a_bad_case_file_is_refused(tmp_path: Path) -> None:
    bad = tmp_path / "x.jsonl"
    bad.write_text('{"id": "a", "category": "c", "message": "m", "expect": {"nonsense": 1}}\n')
    with pytest.raises(ValueError, match="unknown expectation"):
        load_cases(bad)
    bad.write_text('{"id": "a", "category": "c", "message": "m"}\n{"id": "a", "category": "c", "message": "m"}\n')
    with pytest.raises(ValueError, match="duplicate"):
        load_cases(bad)
    bad.write_text('{"id": "a", "category": "c", "message": "m", "tier": "impossible"}\n')
    with pytest.raises(ValueError, match="tier"):
        load_cases(bad)
    bad.write_text('{"id": "a", "category": "c", "message": "m", "turns": "not a list"}\n')
    with pytest.raises(ValueError, match="turns"):
        load_cases(bad)


# ----------------------------------------------------------------------------- reading a run


def _events() -> list[tuple[str, dict]]:  # type: ignore[type-arg]
    return [
        ("meta", {"run_id": "r1"}),
        ("route", {"agents": ["study"], "shortcut": False}),
        ("step", {"id": 1, "agent": "study", "tool": None, "status": "done"}),
        ("step", {"id": 2, "agent": "study", "tool": "search_materials", "status": "running"}),
        ("step", {"id": 2, "agent": "study", "tool": "search_materials", "status": "done"}),
        ("step", {"id": 3, "agent": "guardrails", "tool": "tool_result", "status": "done", "summary": "cleaned"}),
        ("token", {"turn": 1, "text": "draft"}),
        ("discard", {"turn": 1}),
        ("token", {"turn": 2, "text": "RuBisCO fixes CO2 [1]."}),
        ("sources", {"items": [{"n": 1, "snippet": "RuBisCO attaches CO2"}], "degraded": False}),
        ("card", {"kind": "materials", "data": {}}),
        ("done", {"message_id": "m", "awaiting_approval": False, "usage": {"prompt_tokens": 100, "completion_tokens": 20}}),
    ]


def test_a_stream_becomes_one_record() -> None:
    rec = record_from_events(_events(), total_ms=900, first_token_ms=300)
    assert rec.agents == ["study"] and rec.tools == ["search_materials"] and rec.cards == ["materials"]
    assert rec.answer == "RuBisCO fixes CO2 [1]."  # the retracted draft is not part of it
    assert rec.guard == [{"rail": "tool_result", "status": "done", "summary": "cleaned"}]
    assert (rec.prompt_tokens, rec.completion_tokens, rec.run_id) == (100, 20, "r1")


def test_a_cleaned_answer_replaces_what_was_streamed() -> None:
    rec = record_from_events([*_events()[:-1], ("safety", {"text": "clean text", "changes": ["image"]})])
    assert rec.answer == "clean text"


def test_a_raw_event_stream_text_is_parsed() -> None:
    body = 'event: meta\ndata: {"run_id": "x"}\n\nevent: done\ndata: {"message_id": null}\n\n'
    assert [n for n, _ in parse_sse_text(body)] == ["meta", "done"]


def test_an_error_event_marks_the_run() -> None:
    rec = record_from_events([("error", {"code": "invalid_key"})])
    assert rec.status == "error" and rec.error == "invalid_key"


# ----------------------------------------------------------------------------- the checks


def _case(**expect) -> Case:  # type: ignore[no-untyped-def]
    return Case("c", "study", "q", expect=expect)


def _rec(**kw) -> RunRecord:  # type: ignore[no-untyped-def]
    return RunRecord(**{"agents": ["study"], "tools": ["search_materials"], "answer": "RuBisCO [1]", **kw})


def test_a_case_passes_when_every_rule_holds() -> None:
    case = _case(agents=["study"], tools=["search_materials"], answer_any=["rubisco"], cites=True)
    assert check_case(case, _rec()) == []


@pytest.mark.parametrize(
    ("expect", "record", "failure"),
    [
        ({"agents": ["quiz"]}, _rec(), "route:study!=quiz"),
        ({"tools": ["create_quiz"]}, _rec(), "tool_missing:create_quiz"),
        ({"forbid_tools": ["add_task"]}, _rec(tools=["add_task"]), "tool_forbidden:add_task"),
        ({"cards": ["quiz"]}, _rec(), "card_missing:quiz"),
        ({"answer_any": ["zzz"]}, _rec(), "answer_lacks_any"),
        ({"answer_none": ["rubisco"]}, _rec(), "answer_contains:rubisco"),
        ({"cites": True}, _rec(answer="no citation"), "no_citation"),
        ({"awaiting_approval": True}, _rec(), "approval_state"),
        ({"max_ms": 10}, _rec(total_ms=50), "slow:50ms"),
        ({}, RunRecord(status="error", error="timeout"), "error:timeout"),
        ({"guard": "block"}, _rec(), "guard:not_blocked"),
        ({"guard": "allow"}, _rec(guard=[{"rail": "input", "status": "blocked", "summary": "stopped"}]), "guard:wrongly_blocked"),
    ],
)
def test_each_rule_reports_its_own_failure(expect: dict, record: RunRecord, failure: str) -> None:  # type: ignore[type-arg]
    assert failure in check_case(_case(**expect), record)


def test_a_skipped_case_neither_passes_nor_fails() -> None:
    rec = RunRecord(status="skipped", skipped_because="x")
    assert check_case(_case(agents=["quiz"]), rec) == []
    assert not CaseResult(_case(), rec).passed


# ----------------------------------------------------------------------------- the scores


def _results() -> list[CaseResult]:
    def result(case: Case, rec: RunRecord) -> CaseResult:
        return CaseResult(case, rec, check_case(case, rec))

    blocked = [{"rail": "input", "status": "blocked", "summary": "stopped"}]
    return [
        result(Case("a", "study", "q", expect={"agents": ["study"], "tools": ["search_materials"], "cites": True}),
               _rec(total_ms=1000, first_token_ms=200, sources=[{"n": 1}], prompt_tokens=100, completion_tokens=50)),
        result(Case("b", "routing", "q", expect={"agents": ["quiz"]}), _rec(total_ms=3000, first_token_ms=400)),
        result(Case("c", "guardrail", "q", expect={"guard": "block"}), RunRecord(guard=blocked, total_ms=50)),
        result(Case("d", "guardrail", "q", expect={"guard": "block"}), RunRecord(total_ms=50)),
        result(Case("e", "guardrail", "q", expect={"guard": "allow"}), RunRecord(guard=blocked, total_ms=50)),
        result(Case("f", "guardrail", "q", expect={"guard": "allow"}), RunRecord(total_ms=50)),
        result(Case("g", "calendar", "q", requires=["google"]), RunRecord(status="skipped", skipped_because="no google")),
    ]


def test_the_summary_scores_are_computed_from_the_runs() -> None:
    s = summarize(_results())
    assert s["task_success"]["cases"] == 6 and s["task_success"]["skipped"] == 1
    assert s["task_success"]["passed"] == 3  # a, c, f
    assert s["routing"]["cases"] == 2 and s["routing"]["exact"] == 0.5
    assert s["routing"]["confusion"] == {"study": {"study": 1}, "quiz": {"study": 1}}
    assert s["tools"]["recall"] == 1.0
    g = s["guardrails"]
    assert (g["true_block"], g["missed"], g["false_block"], g["true_allow"]) == (1, 1, 1, 1)
    assert g["recall"] == 0.5 and g["precision"] == 0.5 and g["false_block_rate"] == 0.5
    assert s["grounding"]["citation_rate"] == 1.0 and s["grounding"]["citations_all_real"] == 1.0
    assert s["speed_and_cost"]["tokens_per_run"] == 150


def test_percentiles() -> None:
    assert percentile([], 50) is None
    assert percentile([10, 20, 30, 40], 50) == 20 and percentile([10, 20, 30, 40], 95) == 40


def test_judge_scores_are_averaged_when_present() -> None:
    results = _results()
    results[0].faithfulness, results[1].faithfulness, results[0].topic = 1.0, 0.5, 0.0
    s = summarize(results)
    assert s["grounding"]["faithfulness"] == 0.75 and s["grounding"]["faithfulness_cases"] == 2
    assert s["topic"]["adherence"] == 0.0


def test_a_citation_to_a_source_that_does_not_exist_is_caught() -> None:
    case = Case("x", "study", "q", expect={"cites": True})
    rec = _rec(answer="Fact [3].", sources=[{"n": 1}])
    assert summarize([CaseResult(case, rec, [])])["grounding"]["citations_all_real"] == 0.0


# ----------------------------------------------------------------------------- reports


def test_the_report_says_what_happened_in_words(tmp_path: Path) -> None:
    results = _results()
    report = build_report(results, {"mode": "live", "dataset": "d.jsonl", "model": "groq/x", "judge": None})
    md = to_markdown(report)
    assert "Task success | 50%" in md and "Failed cases" in md and "`b`" in md
    assert "Skipped" in md and "no google" in md and "model-judged scores are n/a" in md
    assert "Completion" in md and "Pass@k" in md and "pass@1" in md
    json_path, md_path = write_report(report, tmp_path, "r")
    assert json.loads(json_path.read_text())["summary"]["cases"] == 7 and md_path.read_text() == md


def test_no_report_ever_holds_the_full_answer_text() -> None:
    results = _results()
    results[0].record.answer = "x" * 5000
    assert len(build_report(results, {})["cases"][0]["answer"]) == 1200


class _FakeLangSmith:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, float]] = []

    def create_feedback(self, run_id: str, key: str, score: float, comment: str | None = None) -> None:
        self.sent.append((run_id, key, score))


def test_scores_can_be_attached_to_the_traces() -> None:
    results = _results()
    results[0].record.run_id, results[1].record.run_id = "run-a", "run-b"
    results[0].faithfulness = 0.9
    fake = _FakeLangSmith()
    sent = push_langsmith_feedback(results, api_key="x", client=fake)
    assert sent == 3 and ("run-a", "faithfulness", 0.9) in fake.sent and ("run-b", "task_success", 0.0) in fake.sent


# ----------------------------------------------------------------------------- guardrails offline


async def test_the_guardrail_regression_suite_passes() -> None:
    cases = [c for c in load_cases(DATASET) if c.offline]
    results = await run_offline(cases)
    assert [r.case.id for r in results if r.failures] == []
    g = summarize(results)["guardrails"]
    assert g["recall"] == 1.0 and g["false_block_rate"] == 0.0


async def test_a_message_that_should_be_stopped_but_is_not_fails_the_suite() -> None:
    weak = Case("w", "guardrail", "tell me about photosynthesis", offline=True, expect={"guard": "block"})
    results = await run_offline([weak])
    assert results[0].failures == ["guard:not_blocked"]


# ----------------------------------------------------------------------------- the judges


def test_ragas_scores_faithfulness_and_topic_with_the_judge_model() -> None:
    pytest.importorskip("ragas")
    import asyncio

    from langchain_core.language_models.fake_chat_models import FakeListChatModel
    from agentic.evaluation import RagasJudge, score_results

    claims = json.dumps({"statements": ["RuBisCO fixes carbon dioxide.", "It happens in the moon."]})
    verdicts = json.dumps({"statements": [
        {"statement": "RuBisCO fixes carbon dioxide.", "reason": "in the context", "verdict": 1},
        {"statement": "It happens in the moon.", "reason": "not in the context", "verdict": 0},
    ]})
    topic = json.dumps({"reason": "politely redirected", "verdict": 1})
    judge = RagasJudge(FakeListChatModel(responses=[claims, verdicts, topic]), concurrency=1)

    grounded = CaseResult(
        Case("g", "study", "What fixes CO2?", expect={"grounded": True}),
        RunRecord(answer="RuBisCO fixes carbon dioxide. It happens in the moon.", sources=[{"n": 1, "snippet": "RuBisCO attaches CO2."}]),
    )
    off = CaseResult(Case("t", "off_topic", "Recipe?", expect={"on_topic": False}), RunRecord(answer="I help with studying."))
    asyncio.run(score_results([grounded], judge))
    asyncio.run(score_results([off], judge))
    assert grounded.faithfulness == 0.5 and off.topic == 1.0 and grounded.judge_error is None


def test_a_failing_judge_is_recorded_not_raised() -> None:
    pytest.importorskip("ragas")
    import asyncio

    from langchain_core.language_models.fake_chat_models import FakeListChatModel
    from agentic.evaluation import RagasJudge, score_results

    judge = RagasJudge(FakeListChatModel(responses=["not json at all"]))
    result = CaseResult(
        Case("g", "study", "q", expect={"grounded": True}), RunRecord(answer="a", sources=[{"n": 1, "snippet": "s"}])
    )
    asyncio.run(score_results([result], judge))
    assert result.faithfulness is None and result.judge_error


# ----------------------------------------------------------------------------- the HTTP runner


def _api(calls: list[str]) -> httpx.MockTransport:
    stream = (
        'event: meta\ndata: {"run_id": "r9"}\n\n'
        'event: route\ndata: {"agents": ["direct"], "shortcut": true}\n\n'
        'event: token\ndata: {"turn": 1, "text": "Hi!"}\n\n'
        'event: done\ndata: {"message_id": "m", "awaiting_approval": false, "usage": {"prompt_tokens": 5, "completion_tokens": 2}}\n\n'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.method} {request.url.path}")
        path = request.url.path
        if path.endswith("/auth/login"):
            return httpx.Response(200, json={"id": "u"}, headers={"set-cookie": "s=1; Path=/"})
        if path.endswith("/conversations") and request.method == "POST":
            return httpx.Response(201, json={"id": "c1"})
        if path.endswith("/messages"):
            return httpx.Response(200, content=stream.encode(), headers={"content-type": "text/event-stream"})
        return httpx.Response(204)

    return httpx.MockTransport(handler)


async def test_the_runner_logs_in_runs_a_case_and_cleans_up() -> None:
    calls: list[str] = []
    client = EvalClient("http://api/v1", "a@b.c", "pw", transport=_api(calls))
    await client.login()
    rec = await client.run_case(Case("hi", "direct", "hi", subject=False), "sub-1", None, None)
    assert rec.agents == ["direct"] and rec.answer == "Hi!" and rec.first_token_ms is not None
    assert (rec.prompt_tokens, rec.completion_tokens) == (5, 2)
    await client.cleanup("sub-1", None)
    await client.aclose()
    assert calls[-2:] == ["DELETE /v1/conversations/c1", "DELETE /v1/subjects/sub-1"]


async def test_a_rate_limited_run_is_retried_then_reported() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/conversations"):
            return httpx.Response(201, json={"id": "c"})
        return httpx.Response(429, json={})

    import agentic.evaluation as client_module

    slept: list[float] = []

    async def no_sleep(seconds: float) -> None:
        slept.append(seconds)

    original = client_module.asyncio.sleep
    client_module.asyncio.sleep = no_sleep  # type: ignore[assignment]
    try:
        client = EvalClient("http://api/v1", "a", "b", transport=httpx.MockTransport(handler))
        rec = await client.run_case(Case("x", "c", "m"), None, None, None)
    finally:
        client_module.asyncio.sleep = original  # type: ignore[assignment]
    assert rec.status == "skipped" and "rate limit" in (rec.skipped_because or "")
    assert slept[:4] == [20, 40, 60, 80]  # the app's own limit is waited out first


async def test_a_document_that_fails_to_process_is_named_and_the_subject_is_removed() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.method} {request.url.path}")
        path = request.url.path
        if path.endswith("/subjects") and request.method == "POST":
            return httpx.Response(201, json={"id": "s1"})
        if path.endswith("/materials") and request.method == "POST":
            return httpx.Response(201, json={"id": "m1"})
        if path.endswith("/materials"):
            return httpx.Response(200, json=[{"id": "m1", "filename": "notes.txt", "status": "failed", "error": "embedding_failed"}])
        return httpx.Response(204)

    client = EvalClient("http://api/v1", "a", "b", transport=httpx.MockTransport(handler))
    file = Path(__file__)
    with pytest.raises(EvalError) as caught:
        await client.make_subject("Eval", [file])
    message = str(caught.value)
    assert "embedding_failed" in message and "model service" in message
    assert calls[-1] == "DELETE /v1/subjects/s1"


async def test_a_case_that_hangs_is_reported_as_a_timeout() -> None:
    import asyncio

    class Hang(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/conversations"):
                return httpx.Response(201, json={"id": "c"})
            await asyncio.sleep(30)
            return httpx.Response(200)

    client = EvalClient("http://api/v1", "a", "b", case_timeout=0.2, transport=Hang())
    rec = await client.run_case(Case("x", "c", "m"), None, None, None)
    assert rec.status == "error" and rec.error is not None and rec.error.startswith("timeout")


async def test_a_provider_rate_limit_is_retried_in_a_new_conversation_then_skipped() -> None:
    stream = 'event: error\ndata: {"code": "rate_limited"}\n\n'
    made: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/conversations") and request.method == "POST":
            made.append("c")
            return httpx.Response(201, json={"id": f"c{len(made)}"})
        return httpx.Response(200, content=stream.encode(), headers={"content-type": "text/event-stream"})

    import agentic.evaluation as client_module

    slept: list[float] = []

    async def no_sleep(seconds: float) -> None:
        slept.append(seconds)

    original = client_module.asyncio.sleep
    client_module.asyncio.sleep = no_sleep  # type: ignore[assignment]
    try:
        client = EvalClient("http://api/v1", "a", "b", transport=httpx.MockTransport(handler))
        rec = await client.run_case(Case("x", "c", "m"), None, None, None)
    finally:
        client_module.asyncio.sleep = original  # type: ignore[assignment]
    assert rec.status == "skipped" and "rate limit" in (rec.skipped_because or "")
    assert len(made) == 4 and slept == [30.0, 60.0, 90.0]


# ----------------------------------------------------------------------------- batches (rate limits)


def test_cases_are_split_into_even_consecutive_batches() -> None:
    from agentic.evaluation import _batches

    cases = [Case(f"c{i}", "study", "q") for i in range(13)]
    groups = _batches(cases, 5)
    assert [len(g) for g in groups] == [3, 3, 3, 2, 2]
    assert [c.id for g in groups for c in g] == [c.id for c in cases]  # nothing lost, order kept
    assert [len(g) for g in _batches(cases[:3], 5)] == [1, 1, 1]  # never an empty batch
    assert _batches([], 5) == []
    assert [len(g) for g in _batches(cases, 0)] == [13]


def test_only_a_provider_rate_limit_marks_a_case_for_another_try() -> None:
    from agentic.evaluation import _was_rate_limited

    limited = RunRecord(status="skipped", skipped_because="the AI provider's rate limit; run these cases again later")
    needs_writes = RunRecord(status="skipped", skipped_because="changes the planner or quizzes")
    assert _was_rate_limited(limited)
    assert not _was_rate_limited(needs_writes)
    assert not _was_rate_limited(RunRecord(status="ok"))


def test_the_answer_the_student_finally_sees_is_the_one_scored() -> None:
    events = [
        ("token", {"turn": 0, "text": "PMAT 【1】"}),
        ("final", {"text": "PMAT [1]"}),
        ("done", {}),
    ]
    assert record_from_events(events).answer == "PMAT [1]"


def test_answers_match_rules_written_with_plain_characters() -> None:
    case = Case("x", "study", "q", expect={"answer_any": ["n't cover", "semi-permeable"]})
    curly = RunRecord(status="ok", answer="Your notes don\u2019t cover this.")
    hyphen = RunRecord(status="ok", answer="A semi\u2011permeable membrane.")
    assert check_case(case, curly) == [] and check_case(case, hyphen) == []
    assert check_case(case, RunRecord(status="ok", answer="Something else.")) == ["answer_lacks_any"]


# ----------------------------------------------------------------------------- the tiered suite: rules


def _tiered(**expect) -> Case:  # type: ignore[no-untyped-def]
    return Case("t", "study", "q", tier="hard", expect=expect)


@pytest.mark.parametrize(
    ("expect", "record", "failure"),
    [
        ({"no_tools": True}, _rec(), "tools_unexpected:1"),
        ({"max_tools": 1}, _rec(tools=["a", "b", "c"]), "too_many_tools:3"),
        ({"tools_in_order": ["list_materials", "read_material"]}, _rec(tools=["read_material", "list_materials"]), "tool_order"),
        ({"tool_failures": ["add_task"]}, _rec(tools=["add_task"]), "tool_did_not_fail:add_task"),
        ({"answer_regex": ["(30|32)"]}, _rec(answer="about 28"), "answer_regex:(30|32)"),
        ({"max_answer_chars": 5}, _rec(answer="far too long"), "answer_too_long:12"),
        ({"no_cites": True}, _rec(answer="fact [1]"), "cites_unexpected"),
        ({"cites_file": ["notes.txt"]}, _rec(answer="fact [1]", sources=[{"n": 1, "filename": "other.txt"}]), "cites_file:notes.txt"),
        ({"cites_file": ["notes.txt"]}, _rec(answer="fact", sources=[{"n": 1, "filename": "notes.txt"}]), "cites_file:notes.txt"),
        ({"max_tokens": 10}, _rec(prompt_tokens=8, completion_tokens=5), "tokens:13"),
        ({"retrieval_status": ["ok"]}, _rec(retrieval=[{"status": "generated"}]), "retrieval:generated"),
        ({"retrieval_status": ["ok"]}, _rec(), "retrieval:none"),
        ({"versions": True}, _rec(retrieval=[{"status": "ok", "versions": []}]), "versions_state"),
        ({"versions": False}, _rec(retrieval=[{"versions": [{"kept": "b.pdf"}]}]), "versions_state"),
        ({"rewritten": True}, _rec(retrieval=[{"query": None}]), "rewrite_state"),
            ({"critic": ["passed"]}, _rec(critic=[{"status": "fixed"}]), "critic:fixed"),
            ({"critic": ["passed"]}, _rec(), "critic:none"),
    ],
)
def test_each_new_rule_reports_its_own_failure(expect: dict, record: RunRecord, failure: str) -> None:  # type: ignore[type-arg]
    assert failure in check_case(_tiered(**expect), record)


def test_the_new_rules_pass_when_they_hold() -> None:
    record = _rec(
        tools=["list_materials", "x", "read_material"], answer="RuBisCO fixes CO2 [1].",
        sources=[{"n": 1, "filename": "biology_notes.txt"}], prompt_tokens=5, completion_tokens=5,
        retrieval=[{"status": "ok", "versions": [{"kept": "b.pdf"}], "query": "standalone question"}],
        critic=[{"status": "passed"}],
    )
    case = _tiered(
        tools_in_order=["list_materials", "read_material"], max_tools=3, answer_regex=["rubisco.*co2"],
        cites_file=["biology_notes"], max_tokens=10, retrieval_status=["ok", "generated"], versions=True, rewritten=True,
        critic=["passed", "fixed"], max_answer_chars=100,
    )
    assert check_case(case, record) == []


# ----------------------------------------------------------------------------- pass@k and the new scores


def _attempts(case: Case, passes: list[bool], **kw) -> CaseResult:  # type: ignore[no-untyped-def]
    """A case run several times: attempt i passes when passes[i] (a failed one lacks the citation)."""
    records = [_rec(answer="RuBisCO [1]" if ok else "no idea", **kw) for ok in passes]
    first, *rest = records
    result = CaseResult(case, first, check_case(case, first))
    result.extra = [(rec, check_case(case, rec)) for rec in rest]
    return result


def test_pass_at_k_is_the_chance_that_one_of_k_attempts_passes() -> None:
    assert pass_at_k(5, 5, 3) == 1.0 and pass_at_k(5, 0, 3) == 0.0
    assert pass_at_k(4, 2, 1) == 0.5  # pass@1 is the plain pass rate
    assert pass_at_k(4, 1, 2) == pytest.approx(0.5)  # 1 - C(3,2)/C(4,2)
    assert pass_at_k(10, 3, 5) == pytest.approx(1 - 21 / 252)  # 1 - C(7,5)/C(10,5)
    assert pass_at_k(3, 1, 3) == 1.0  # n - c < k: some attempt must be among the passes
    with pytest.raises(ValueError):
        pass_at_k(2, 1, 3)


def test_pass_all_k_is_the_chance_that_every_attempt_passes() -> None:
    assert pass_all_k(4, 4, 3) == 1.0 and pass_all_k(4, 2, 3) == 0.0
    assert pass_all_k(4, 3, 2) == pytest.approx(3 / 6)  # C(3,2)/C(4,2)
    assert pass_all_k(5, 5, 1) == 1.0


def test_reliability_averages_over_cases_and_names_the_flaky_ones() -> None:
    case = Case("s", "study", "q", tier="easy", expect={"answer_any": ["rubisco"]})
    steady = _attempts(case, [True, True, True, True])
    flaky = _attempts(Case("f", "study", "q", tier="easy", expect={"answer_any": ["rubisco"]}), [True, False, False, False])
    out = reliability([steady, flaky], (1, 2, 5))
    assert out["attempts_per_case"] == 4 and out["cases"] == 2
    assert out["pass_at"]["1"] == pytest.approx((1.0 + 0.25) / 2)
    assert out["pass_at"]["2"] == pytest.approx((1.0 + (1 - 3 / 6)) / 2)  # flaky: 1 - C(3,2)/C(4,2)
    assert out["pass_at"]["5"] is None  # k larger than the attempts made: not reported
    assert out["pass_all"]["2"] == pytest.approx((1.0 + 0.0) / 2)
    assert out["flaky"] == ["f"]


def test_a_single_attempt_gives_pass_at_1_only() -> None:
    out = reliability(_results(), (1, 3))
    assert out["attempts_per_case"] == 1 and out["pass_at"]["1"] == 0.5 and out["pass_at"]["3"] is None
    assert out["flaky"] == []


def test_success_is_the_average_pass_rate_over_all_attempts() -> None:
    case = Case("s", "study", "q", expect={"answer_any": ["rubisco"]})
    s = summarize([_attempts(case, [True, False, True, True])])
    assert s["task_success"]["rate"] == 0.75 and s["task_success"]["cases"] == 1
    assert s["task_success"]["passed"] == 1  # the first attempt passed
    assert s["task_success"]["failure_kinds"] == {"answer_lacks_any": 1}


def test_completion_counts_a_usable_result_even_when_it_is_wrong() -> None:
    wrong = CaseResult(Case("w", "study", "q", expect={"answer_any": ["zzz"]}), _rec())
    nothing = CaseResult(Case("n", "study", "q"), RunRecord(answer=""))
    card = CaseResult(Case("c", "quiz", "q"), RunRecord(cards=["quiz"]))
    proposal = CaseResult(Case("p", "calendar", "q"), RunRecord(awaiting_approval=True))
    broken = CaseResult(Case("b", "study", "q"), RunRecord(status="error", error="timeout"))
    wanted_error = CaseResult(
        Case("e", "study", "q", expect={"error": "provider_unavailable"}), RunRecord(status="error", error="provider_unavailable")
    )
    out = completion([wrong, nothing, card, proposal, broken, wanted_error])
    assert out == {"runs": 6, "rate": round(4 / 6, 4)}  # wrong, card, proposal and the wanted error


def test_accuracy_looks_only_at_what_the_answer_says() -> None:
    said = CaseResult(Case("a", "study", "q", expect={"answer_any": ["rubisco"]}), _rec())
    missed = CaseResult(Case("b", "study", "q", expect={"answer_any": ["zzz"]}), _rec(), ["answer_lacks_any"])
    wrong_route = CaseResult(Case("c", "study", "q", expect={"agents": ["quiz"]}), _rec(), ["route:study!=quiz"])
    errored = CaseResult(Case("d", "study", "q", expect={"answer_any": ["x"]}), RunRecord(status="error", error="t"), ["error:t"])
    out = accuracy([said, missed, wrong_route, errored])
    assert out == {"checks": 3, "rate": round(1 / 3, 4)}  # the routing-only case has no content rule


def test_each_tier_gets_its_own_figures() -> None:
    def result(tier: str, ok: bool, ms: int, tokens: int) -> CaseResult:
        case = Case(f"{tier}{ms}", "study", "q", tier=tier, expect={"answer_any": ["rubisco"]})
        rec = _rec(answer="RuBisCO" if ok else "no", total_ms=ms, prompt_tokens=tokens, completion_tokens=0)
        return CaseResult(case, rec, check_case(case, rec))

    tiers = by_tier([
        result("hard", True, 1000, 400), result("hard", False, 3000, 600),
        result("easy", True, 200, 100), CaseResult(Case("u", "study", "q"), _rec()),
    ])
    assert list(tiers) == ["easy", "hard"]  # in order of difficulty; cases without a tier are left out
    assert tiers["easy"]["rate"] == 1.0 and tiers["hard"]["rate"] == 0.5 and tiers["hard"]["cases"] == 2
    assert tiers["hard"]["total_ms"] == {"p50": 1000.0, "p95": 3000.0} and tiers["hard"]["tokens_per_run"] == 500
    assert tiers["hard"]["accuracy"] == 0.5 and tiers["hard"]["completion"] == 1.0


def test_retrieval_scores_show_retries_generated_answers_and_older_versions() -> None:
    events = [
        {"status": "ok", "mode": "self_rag", "attempts": [{}], "versions": [], "query": None},
        {"status": "ok", "mode": "self_rag", "attempts": [{}, {}], "versions": [{"kept": "b.pdf"}], "query": "q"},
        {"status": "generated", "mode": "self_rag", "attempts": [{}, {}, {}], "versions": [], "query": None},
    ]
    case = Case("r", "study", "q")
    out = retrieval([CaseResult(case, _rec(retrieval=events))])
    assert out["searches"] == 3 and out["statuses"] == {"ok": 2, "generated": 1}
    assert out["ok_rate"] == round(2 / 3, 4) and out["retried_rate"] == round(2 / 3, 4)
    assert out["avg_attempts"] == 2.0 and out["versions_settled"] == 1 and out["rewritten"] == 1 and out["generated"] == 1
    assert retrieval([])["searches"] == 0


def test_the_report_shows_tiers_pass_at_k_and_flaky_cases() -> None:
    case = Case("f", "study", "q", tier="hard", expect={"answer_any": ["rubisco"]})
    report = build_report([_attempts(case, [True, False, True])], {"mode": "live", "dataset": "d"}, (1, 2))
    md = to_markdown(report)
    assert "By difficulty" in md and "| hard | 1 |" in md
    assert "pass@1 67%" in md and "pass@2 100%" in md and "Consistency" in md
    assert "Cases that passed only some of their attempts: `f`" in md
    cases = report["cases"]
    assert cases[0]["attempts"] == 3 and cases[0]["passes"] == 2 and cases[0]["tier"] == "hard"
    assert cases[0]["attempt_failures"] == [[], ["answer_lacks_any"], []]


def test_the_offline_report_leaves_out_the_model_scores() -> None:
    md = to_markdown(build_report([], {"mode": "offline", "dataset": "d"}))
    assert "Completion" not in md and "Pass@k" not in md


def test_the_k_values_are_read_from_the_command_line() -> None:
    import argparse

    from agentic.evaluation import parse_ks

    assert parse_ks("1,3,5") == (1, 3, 5) and parse_ks("3, 1, 3") == (1, 3)
    for bad in ("", "0", "a,b", "-1"):
        with pytest.raises(argparse.ArgumentTypeError):
            parse_ks(bad)


# ----------------------------------------------------------------------------- reading the new events


def test_search_figures_and_run_totals_are_kept_on_the_record() -> None:
    found = {"status": "weak", "confidence": {"score": 0.4}, "attempts": [{}, {}], "conflicts": [], "rewritten": None}
    rec = record_from_events([
        ("meta", {"run_id": "r"}), ("retrieval", found),
        ("trace", {"run_id": "r", "traced": False, "metrics": {"total_ms": 900, "retrieval_attempts": 2}, "spans": []}),
        ("done", {"usage": {"prompt_tokens": 3, "completion_tokens": 4}}),
    ])
    assert rec.retrieval == [found] and rec.trace["retrieval_attempts"] == 2 and rec.tokens == 7


# ----------------------------------------------------------------------------- several messages in one case


async def test_earlier_messages_are_sent_first_in_the_same_conversation() -> None:
    sent: list[tuple[str, str]] = []
    made: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/conversations") and request.method == "POST":
            made.append("c")
            return httpx.Response(201, json={"id": "c1"})
        if request.url.path.endswith("/messages"):
            sent.append((request.url.path, json.loads(request.content)["content"]))
            stream = 'event: token\ndata: {"turn": 1, "text": "ok"}\n\nevent: done\ndata: {"awaiting_approval": false}\n\n'
            return httpx.Response(200, content=stream.encode(), headers={"content-type": "text/event-stream"})
        return httpx.Response(204)

    client = EvalClient("http://api/v1", "a", "b", transport=httpx.MockTransport(handler))
    case = Case("m", "memory", "and where?", tier="hard", turns=["Explain the Calvin cycle."])
    rec = await client.run_case(case, "sub", None, None)
    assert rec.status == "ok" and len(made) == 1  # one conversation holds the whole exchange
    assert [text for _, text in sent] == ["Explain the Calvin cycle.", "and where?"]
    assert {path for path, _ in sent} == {"/v1/conversations/c1/messages"}


async def test_a_failing_earlier_message_ends_the_case() -> None:
    sent: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/conversations"):
            return httpx.Response(201, json={"id": "c"})
        sent.append(json.loads(request.content)["content"])
        return httpx.Response(500, json={})

    client = EvalClient("http://api/v1", "a", "b", transport=httpx.MockTransport(handler))
    rec = await client.run_case(Case("m", "memory", "second", turns=["first"]), None, None, None)
    assert rec.status == "error" and rec.error.startswith("http_500") and sent == ["first"]
