"""The per-stage view of an agent run: which stage each rule and failure belongs to, the tool-argument
rule, and the per-stage summary."""

from pathlib import Path

import pytest
from agentic.evaluation import Case, check_case, load_cases, record_from_events
from agentic.evaluation import KNOWN_EXPECT
from agentic.evaluation import CaseResult, by_stage, summarize
from agentic.evaluation import run_offline
from agentic.evaluation import build_report, to_markdown
from agentic.evaluation import (
    FAILURE_STAGE,
    RULE_KEYS,
    STAGES,
    case_stages,
    first_failure,
    stage_of,
)
from agentic.evaluation import RunRecord

DATASET = Path(__file__).resolve().parents[3] / "agentic" / "evals" / "agent_v2.jsonl"
JUDGED_ONLY = {"grounded", "on_topic"}  # scored by a model, not by a rule that can fail a stage


def case(case_id: str = "c", **expect: object) -> Case:
    return Case(id=case_id, category="study", message="hello", expect=dict(expect))


def run(*calls: tuple[str, str], agents: tuple[str, ...] = ("study",), answer: str = "ok", **more: object) -> RunRecord:
    rec = RunRecord(agents=list(agents), answer=answer, **more)  # type: ignore[arg-type]
    for tool, summary in calls:
        rec.tools.append(tool)
        rec.tool_calls.append({"tool": tool, "summary": summary, "status": "done"})
    return rec


def done(c: Case, rec: RunRecord) -> CaseResult:
    return CaseResult(case=c, record=rec, failures=check_case(c, rec))


# ----------------------------------------------------------------------------- the map


def test_every_rule_belongs_to_exactly_one_stage() -> None:
    owned = [key for keys in RULE_KEYS.values() for key in keys]
    assert len(owned) == len(set(owned))
    assert set(owned) | JUDGED_ONLY == KNOWN_EXPECT
    assert not set(owned) & JUDGED_ONLY


def test_every_failure_the_checks_can_write_has_a_stage() -> None:
    c = case(
        error="x", agents=["quiz"], tools=["a"], forbid_tools=["b"], cards=["quiz"], answer_any=["zzz"], answer_all=["yyy"],
        answer_none=["ok"], guard="block", awaiting_approval=True, cites=True, max_ms=1, no_tools=True, max_tools=0,
        tools_in_order=["a", "b"], tool_failures=["a"], answer_regex=["^q"], max_answer_chars=1, no_cites=True,
        cites_file=["f.pdf"], max_tokens=1, retrieval_status=["ok"], versions=True, rewritten=True, critic=["passed"],
        tool_args=[{"tool": "a", "contains": ["w"]}],
    )
    rec = run(("b", "nothing"), answer="ok [1]", total_ms=500, prompt_tokens=9)
    rec.status, rec.error = "error", "boom"
    failures = check_case(c, rec)
    codes = {f.split(":")[0] if not f.startswith("expected error") else "expected error" for f in failures}
    assert codes <= set(FAILURE_STAGE), codes - set(FAILURE_STAGE)
    assert {stage_of(f) for f in failures} == set(STAGES)
    assert len(codes) >= 20


def test_a_failure_nobody_claimed_still_shows_under_limits() -> None:
    assert stage_of("something_new:detail") == "limits"
    assert stage_of("expected error quiz_x") == "limits"
    assert stage_of("route:study!=quiz") == "router"
    assert stage_of("tool_args:search_materials:calvin") == "arguments"


# ----------------------------------------------------------------------------- tool arguments


def test_the_argument_rule_reads_what_each_call_was_for() -> None:
    c = case(tool_args=[{"tool": "search_materials", "contains": ["Calvin"]}])
    assert check_case(c, run(("search_materials", "how does the calvin cycle fix CO2"))) == []
    # any call of the tool may satisfy it, and quotes and case are folded
    assert check_case(c, run(("search_materials", "photosynthesis"), ("search_materials", "CALVIN cycle"))) == []
    assert check_case(c, run(("search_materials", "photosynthesis overview"))) == ["tool_args:search_materials:Calvin"]
    assert check_case(c, run(("list_materials", ""))) == ["tool_args:search_materials:not_called"]


def test_the_argument_rule_needs_every_word_in_one_call() -> None:
    c = case(tool_args=[{"tool": "add_task", "contains": ["glycolysis", "tomorrow"]}])
    split = run(("add_task", "revise glycolysis · 2026-12-05"), ("add_task", "other · tomorrow"))
    assert check_case(c, split) == ["tool_args:add_task:tomorrow"]  # the closest call is reported
    assert check_case(c, run(("add_task", "revise glycolysis · tomorrow"))) == []


def test_steps_are_collected_with_what_they_were_called_for() -> None:
    events = [
        ("step", {"id": 1, "agent": "study", "tool": "search_materials", "summary": "calvin cycle", "status": "running"}),
        ("step", {"id": 1, "agent": "study", "tool": "search_materials", "summary": "calvin cycle", "status": "done"}),
        ("step", {"id": 2, "agent": "guardrails", "tool": "input", "summary": "checked", "status": "done"}),
        ("step", {"id": 3, "agent": "quiz", "tool": "create_quiz", "summary": "cells · biology", "status": "failed"}),
    ]
    rec = record_from_events(events)
    assert rec.tool_calls == [
        {"tool": "search_materials", "summary": "calvin cycle", "status": "done"},
        {"tool": "create_quiz", "summary": "cells · biology", "status": "failed"},
    ]
    assert rec.tools == ["search_materials", "create_quiz"]


@pytest.mark.parametrize(
    "bad", [{"tool_args": "search"}, {"tool_args": [{"tool": "x"}]}, {"tool_args": [{"tool": "x", "contains": []}]},
            {"tool_args": [{"contains": ["a"]}]}, {"tool_args": [{"tool": "x", "contains": [3]}]}],
)
def test_a_malformed_argument_rule_is_rejected_when_the_case_loads(bad: dict[str, object]) -> None:
    with pytest.raises(ValueError, match="tool_args"):
        Case.from_dict({"id": "x", "category": "c", "message": "m", "expect": bad})


def test_the_dataset_argument_rules_name_a_tool_the_case_also_requires() -> None:
    cases = [c for c in load_cases(DATASET) if "tool_args" in c.expect]
    assert len(cases) >= 5
    for c in cases:
        for rule in c.expect["tool_args"]:
            assert rule["tool"] in c.expect.get("tools", []), c.id


# ----------------------------------------------------------------------------- per run


def test_a_run_shows_pass_fail_or_na_for_each_stage() -> None:
    c = case(agents=["study"], tools=["search_materials"], cites=True, max_ms=100)
    rec = run(("search_materials", "x"), answer="no citation here", total_ms=20)
    stages = case_stages(c.expect, check_case(c, rec))
    assert stages == {
        "safety": "na", "router": "pass", "tools": "pass", "arguments": "na", "search": "na", "answer": "fail",
        "limits": "pass",
    }
    assert first_failure(stages) == "answer"


def test_a_skipped_case_is_skipped_everywhere() -> None:
    assert set(case_stages({"agents": ["study"]}, [], skipped=True).values()) == {"skipped"}


def test_an_unexpected_error_does_not_count_the_other_stages_as_passed() -> None:
    c = case(agents=["study"], forbid_tools=["add_task"])
    rec = RunRecord(status="error", error="rate_limited")
    stages = done(c, rec).stages
    assert stages["limits"] == "fail" and stages["router"] == "fail"
    assert stages["tools"] == "na"  # nothing ran, so "no forbidden tool used" proves nothing
    # an error the case asked for is not a failure
    wanted = case(error="no_provider_key")
    assert done(wanted, RunRecord(status="error", error="no_provider_key")).stages["limits"] == "pass"


def test_the_first_failure_is_the_earliest_stage_and_limits_only_when_alone() -> None:
    assert first_failure({"safety": "pass", "router": "fail", "tools": "fail", "limits": "fail"}) == "router"
    assert first_failure({"safety": "pass", "router": "pass", "limits": "fail"}) == "limits"
    assert first_failure({"router": "pass", "answer": "na", "limits": "pass"}) is None


# ----------------------------------------------------------------------------- the summary


def sample() -> list[CaseResult]:
    study = case("study-ok", agents=["study"], tools=["search_materials"], cites=True,
                 tool_args=[{"tool": "search_materials", "contains": ["calvin"]}])
    wrong_route = case("wrong-route", agents=["quiz"], tools=["create_quiz"], tool_args=[{"tool": "create_quiz", "contains": ["cells"]}])
    bad_args = case("bad-args", agents=["study"], tools=["search_materials"], cites=True,
                    tool_args=[{"tool": "search_materials", "contains": ["glycolysis"]}])
    no_rules = case("no-rules")
    skipped = case("skipped", agents=["study"])
    return [
        done(study, run(("search_materials", "calvin cycle"), answer="Rubisco [1]")),
        done(wrong_route, run(("search_materials", "quiz on cells"), agents=("study",))),
        done(bad_args, run(("search_materials", "photosynthesis"), answer="No citation")),
        done(no_rules, run()),
        CaseResult(case=skipped, record=RunRecord(status="skipped", skipped_because="needs google")),
    ]


def test_the_summary_counts_runs_per_stage_and_names_the_weakest() -> None:
    s = by_stage(sample())
    assert s["order"] == list(STAGES)
    st = s["stages"]
    assert (st["router"]["checked"], st["router"]["passed"]) == (3, 2)
    assert (st["tools"]["checked"], st["tools"]["passed"]) == (3, 2)  # wrong-route lacks create_quiz
    assert (st["arguments"]["checked"], st["arguments"]["passed"]) == (3, 1)
    assert st["arguments"]["rate"] == pytest.approx(1 / 3, abs=1e-4)
    assert st["arguments"]["reasons"] == {"tool_args": 2}
    assert st["arguments"]["failed_cases"] == ["wrong-route", "bad-args"]
    assert (st["answer"]["checked"], st["answer"]["passed"]) == (2, 1)
    assert st["safety"]["checked"] == 0 and st["safety"]["rate"] is None
    assert s["weakest"] == "arguments"
    # wrong-route first goes wrong at the router; bad-args at the arguments (the answer failed too)
    assert s["first_failure"] == {"router": 1, "arguments": 1}


def test_nothing_is_weakest_when_every_checked_stage_passes() -> None:
    good = case("g", agents=["study"])
    s = by_stage([done(good, run())])
    assert s["weakest"] is None and s["first_failure"] == {}


def test_attempts_are_counted_as_runs() -> None:
    c = case("flaky", agents=["study"])
    first, second = run(), run(agents=("quiz",))
    result = CaseResult(case=c, record=first, failures=check_case(c, first), extra=[(second, check_case(c, second))])
    router = by_stage([result])["stages"]["router"]
    assert (router["checked"], router["passed"]) == (2, 1)


def test_the_case_entry_and_the_summary_carry_the_stages() -> None:
    results = sample()
    entry = results[2].as_dict()
    assert entry["stages"]["arguments"] == "fail" and entry["first_failure"] == "arguments"
    assert entry["tool_calls"] == [{"tool": "search_materials", "summary": "photosynthesis", "status": "done"}]
    assert results[4].as_dict()["stages"]["router"] == "skipped"
    assert summarize(results)["stages"]["weakest"] == "arguments"


def test_the_report_has_a_stage_table_and_says_where_cases_first_went_wrong() -> None:
    text = to_markdown(build_report(sample(), {"mode": "live", "dataset": "t"}))
    assert "## By stage" in text and "| Tool arguments | 3 | 33% |" in text
    assert "Weakest stage: Tool arguments (33%)." in text
    assert "Runs first went wrong at: Router (which agents) x1, Tool arguments x1." in text
    assert "`bad-args` (study) [first wrong at arguments]" in text


@pytest.mark.asyncio
async def test_the_guardrails_only_run_has_only_the_safety_and_answer_stages() -> None:
    offline = [c for c in load_cases(DATASET) if c.offline][:12]
    results = await run_offline(offline)
    seen = {stage for r in results for stage, state in r.stages.items() if state in ("pass", "fail")}
    assert seen <= {"safety", "answer"} and "safety" in seen
