"""The tracer: stage timing, nesting, totals, switching detail on and off, and saving."""

from typing import Any
from uuid import uuid4

import pytest
from langgraph.errors import GraphBubbleUp
from agentic import runtime as observe
from agentic.runtime import NO_TRACE, Tracer, save_trace


class Clock:
    def __init__(self) -> None:
        self.t = 100.0

    def __call__(self) -> float:
        return self.t

    def tick(self, seconds: float) -> None:
        self.t += seconds


def make(**kw: Any) -> tuple[Tracer, Clock]:
    clock = Clock()
    return Tracer(enabled=kw.pop("enabled", True), clock=clock, **kw), clock


def test_a_span_records_its_start_and_duration() -> None:
    tracer, clock = make()
    clock.tick(0.5)
    with tracer.span("agent", "study") as span:
        clock.tick(0.25)
    assert span.start_ms == 500 and span.duration_ms == 250 and span.status == "ok" and not span.open
    assert [e["name"] for e in tracer.snapshot()] == ["study"]


def test_spans_nest_and_the_nesting_is_undone() -> None:
    tracer, _ = make()
    with tracer.span("agent", "study") as outer:
        with tracer.span("llm", "answer") as inner:
            pass
    with tracer.span("tool", "later") as after:
        pass
    assert outer.parent_id == tracer.root_id and inner.parent_id == outer.id and after.parent_id == tracer.root_id
    assert observe._CURRENT.get() is None


def test_a_failing_stage_is_marked_and_the_error_still_propagates() -> None:
    tracer, _ = make()

    class Coded(Exception):
        code = "provider_unavailable"

    with pytest.raises(ValueError):
        with tracer.span("llm", "a") as plain:
            raise ValueError("secret detail that must not be stored")
    with pytest.raises(Coded):
        with tracer.span("llm", "b") as coded:
            raise Coded()
    assert plain.status == "error" and plain.error == "ValueError"
    assert coded.error == "provider_unavailable"
    assert tracer.summary()["errors"] == 2


def test_a_pause_for_approval_is_not_a_failure() -> None:
    tracer, _ = make()
    with pytest.raises(GraphBubbleUp):
        with tracer.span("tool", "propose_event") as span:
            raise GraphBubbleUp()
    assert span.status == "ok" and span.attrs["paused"] is True


def test_with_detail_off_the_totals_are_kept_but_no_spans() -> None:
    sent: list[dict[str, Any]] = []
    tracer, clock = make(enabled=False, emit=sent.append)
    with tracer.span("retrieval", "search") as span:
        clock.tick(0.125)
        span.add_tokens(7, 3)
    assert tracer.snapshot() == [] and tracer.take_unsent() == [] and sent == []
    total = tracer.summary()
    assert total["traced"] is False and total["spans"] == 1 and total["prompt_tokens"] == 7
    assert total["by_kind"]["retrieval"]["n"] == 1 and total["by_kind"]["retrieval"]["ms"] == 125


def test_the_shared_off_tracer_is_off() -> None:
    assert NO_TRACE.enabled is False


def test_each_span_is_sent_when_it_starts_and_again_when_it_ends() -> None:
    sent: list[dict[str, Any]] = []
    tracer, _ = make(emit=sent.append)
    with tracer.span("rerank", "rerank"):
        pass
    assert [e["status"] for e in sent] == ["running", "ok"] and sent[0]["id"] == sent[1]["id"]
    assert all(e["type"] == "span" for e in sent)


def test_events_before_the_stream_exists_are_handed_over_once() -> None:
    tracer, _ = make()
    tracer.instant("memory", "load memory", recent_messages=4)
    first = tracer.take_unsent()  # one event when the stage began, one when it ended
    assert [e["status"] for e in first] == ["running", "ok"] and first[-1]["attrs"]["recent_messages"] == 4
    assert tracer.take_unsent() == []


def test_a_broken_stream_never_breaks_the_answer() -> None:
    def boom(_event: dict[str, Any]) -> None:
        raise RuntimeError("client went away")

    tracer, _ = make(emit=boom)
    with tracer.span("llm", "answer") as span:
        pass
    assert span.status == "ok"


def test_totals_add_up_per_kind_with_tokens_and_figures() -> None:
    tracer, clock = make()
    for seconds in (0.125, 0.375):  # exact in binary, so the milliseconds are exact too
        with tracer.span("retrieval", "search") as span:
            clock.tick(seconds)
            span.add_tokens(10, 5)
    tracer.metric("confidence", 0.8)
    tracer.incr("retries")
    tracer.incr("retries", 2)
    total = tracer.summary()
    assert total["by_kind"]["retrieval"] == {"n": 2, "ms": 500, "errors": 0}
    assert total["prompt_tokens"] == 20 and total["completion_tokens"] == 10
    assert total["confidence"] == 0.8 and total["retries"] == 3 and total["spans"] == 2


def test_the_run_span_is_opened_and_closed_by_hand_and_children_hang_under_it() -> None:
    tracer, clock = make()
    run = tracer.begin("run", "chat turn")
    assert run.id == tracer.root_id and run.parent_id is None
    agent = tracer.begin("agent", "study")
    with tracer.under(agent):
        with tracer.span("llm", "answer") as child:
            pass
    clock.tick(1)
    tracer.end(agent)
    tracer.end(run, error="internal")
    assert child.parent_id == agent.id and agent.parent_id == tracer.root_id
    assert run.status == "error" and run.duration_ms == 1000


def test_spans_left_open_are_closed_with_a_reason() -> None:
    tracer, _ = make()
    tracer.begin("agent", "study")
    tracer.close_open("stopped")
    assert tracer.spans[0].open is False and tracer.spans[0].attrs["ended_by"] == "stopped"


def test_an_instant_can_report_a_failure_or_a_skip() -> None:
    tracer, _ = make()
    bad = tracer.instant("tool", "search_materials", status="error", error="boom")
    skipped = tracer.instant("rerank", "rerank", status="skipped", reason="service down")
    assert bad.status == "error" and bad.error == "boom"
    assert skipped.status == "skipped" and skipped.attrs["skipped"] == "service down"


def test_a_long_run_keeps_the_first_spans_and_counts_the_rest() -> None:
    tracer, _ = make(max_spans=2)
    for index in range(3):
        tracer.instant("tool", f"t{index}")
    total = tracer.summary()
    assert len(tracer.spans) == 2 and total["dropped_spans"] == 1 and total["spans"] == 3


def test_a_continued_run_numbers_its_spans_after_the_first_part() -> None:
    tracer, clock = make(seq_start=5, offset_ms=1000)
    clock.tick(0.25)
    with tracer.span("tool", "create_event") as span:
        pass
    assert span.seq == 6 and span.start_ms == 1250


def test_long_text_in_a_span_is_cut() -> None:
    tracer, _ = make(text_chars=20)
    tracer.instant("retrieval", "search", query="x" * 500)
    assert len(tracer.snapshot()[0]["attrs"]["query"]) < 100


def test_rows_are_ready_for_the_database() -> None:
    tracer, _ = make()
    user, run = uuid4(), uuid4()
    with tracer.span("llm", "answer", model="m") as span:
        span.add_tokens(3, 2)
    (row,) = tracer.rows(user, run)
    assert row["run"] == run and row["user"] == user and row["pt"] == 3 and row["ct"] == 2
    assert isinstance(row["attrs"], str) and '"model": "m"' in row["attrs"]


class FakeSession:
    def __init__(self) -> None:
        self.statements: list[tuple[str, Any]] = []

    async def execute(self, statement: Any, params: Any = None) -> None:
        self.statements.append((str(statement), params))


async def test_the_totals_are_always_saved_and_the_spans_only_in_detail() -> None:
    quiet, _ = make(enabled=False)
    with quiet.span("llm", "answer"):
        pass
    session = FakeSession()
    await save_trace(session, quiet, run_id=uuid4(), user_id=uuid4(), retention_days=30)
    assert len(session.statements) == 1 and "UPDATE agent_runs" in session.statements[0][0]

    loud, _ = make()
    with loud.span("llm", "answer"):
        pass
    session = FakeSession()
    await save_trace(session, loud, run_id=uuid4(), user_id=uuid4(), retention_days=30)
    kinds = [s.split()[0] for s, _ in session.statements]
    assert kinds == ["UPDATE", "INSERT", "DELETE"] and len(session.statements[1][1]) == 1

    session = FakeSession()
    await save_trace(session, loud, run_id=uuid4(), user_id=uuid4(), retention_days=0)
    assert [s.split()[0] for s, _ in session.statements] == ["UPDATE", "INSERT"]  # no clean-up when retention is off
