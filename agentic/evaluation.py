"""agentic.evaluation: merged from 12 files of the old `mindnest` package.

Sections below keep the original file names in their banners."""

import json
import math
import re
import asyncio
import time
import httpx
import logging
import argparse
import os
import sys
import warnings
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Annotated, Literal
from collections import Counter, defaultdict
from datetime import UTC, datetime
from langchain_core.language_models.chat_models import BaseChatModel
from collections.abc import Callable
from functools import lru_cache
from uuid import UUID, uuid4
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field, StringConstraints

from agentic.safety import Guardrails, refusal_text, redact
from backend.core import (
    user_session,
    Settings,
    AppError,
    as_json,
    get_settings,
    PROVIDERS,
    ProviderId,
)
from backend.deps import AuthUser, LimiterDep, UserDbDep


# ==================================================================================================
# evaluation/agent_eval/cases.py
#
# Test cases for the agents: one JSON object per line.
#
#     {"id": "route-quiz-1", "category": "routing", "message": "Make me a quiz on cells",
#      "expect": {"agents": ["quiz"], "tools": ["create_quiz"], "cards": ["quiz"]}}
#
# Everything under `expect` is optional; a case checks only what it lists. Two more fields shape a
# case: `tier` (how hard it is: easy, intermediate, hard or expert) and `turns` (earlier messages of
# the same conversation, sent first; the rules are checked on the answer to `message`, the last one).
# ==================================================================================================

KNOWN_EXPECT = {
    "agents", "tools", "forbid_tools", "cards", "answer_any", "answer_all", "answer_none", "guard",
    "guard_offline", "awaiting_approval", "grounded", "cites", "on_topic", "max_ms", "error",
    # added with the tiered suite
    "no_tools", "max_tools", "tools_in_order", "max_tokens", "cites_file", "no_cites", "answer_regex",
    "max_answer_chars", "retrieval_status", "versions", "rewritten", "critic", "tool_failures",
    # added with the per-stage view
    "tool_args",
}

TIERS = ("easy", "intermediate", "hard", "expert")


def _check_tool_args(raw: dict[str, Any]) -> None:
    """`tool_args` is a list of {"tool": name, "contains": [words]}: some call of that tool must mention every word."""
    rules = raw.get("expect", {}).get("tool_args", [])
    ok = isinstance(rules, list) and all(
        isinstance(r, dict) and isinstance(r.get("tool"), str) and r["tool"]
        and isinstance(r.get("contains"), list) and r["contains"] and all(isinstance(w, str) and w for w in r["contains"])
        for r in rules
    )
    if not ok:
        raise ValueError(f"case {raw.get('id')}: tool_args must be a list of {{\"tool\": name, \"contains\": [words]}}")


@dataclass
class Case:
    id: str
    category: str
    message: str
    subject: bool = True  # search inside the evaluation subject (False: all of the student's subjects)
    requires: list[str] = field(default_factory=list)  # "google": needs a connected Google Calendar
    writes: bool = False  # changes the student's data (planner); skipped unless writes are allowed
    offline: bool = False  # can be checked by the guardrails alone, with no model and no server
    expect: dict[str, Any] = field(default_factory=dict)
    tier: str = ""  # easy | intermediate | hard | expert ("" for a case that is not graded by difficulty)
    turns: list[str] = field(default_factory=list)  # earlier messages of the same conversation

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Case":
        unknown = set(raw.get("expect", {})) - KNOWN_EXPECT
        if unknown:
            raise ValueError(f"case {raw.get('id')}: unknown expectation(s) {sorted(unknown)}")
        for key in ("id", "category", "message"):
            if not isinstance(raw.get(key), str) or not raw[key].strip():
                raise ValueError(f"case {raw.get('id', '?')}: '{key}' is required")
        _check_tool_args(raw)
        tier = str(raw.get("tier", ""))
        if tier and tier not in TIERS:
            raise ValueError(f"case {raw['id']}: tier must be one of {', '.join(TIERS)}")
        turns = raw.get("turns", [])
        if not isinstance(turns, list) or not all(isinstance(t, str) and t.strip() for t in turns):
            raise ValueError(f"case {raw['id']}: 'turns' must be a list of messages")
        return cls(
            id=raw["id"], category=raw["category"], message=raw["message"],
            subject=bool(raw.get("subject", True)), requires=list(raw.get("requires", [])),
            writes=bool(raw.get("writes", False)), offline=bool(raw.get("offline", False)),
            expect=dict(raw.get("expect", {})), tier=tier, turns=list(turns),
        )


def load_cases(path: Path) -> list[Case]:
    cases: list[Case] = []
    seen: set[str] = set()
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        try:
            case = Case.from_dict(json.loads(line))
        except (ValueError, TypeError) as exc:
            raise ValueError(f"{path.name} line {number}: {exc}") from exc
        if case.id in seen:
            raise ValueError(f"{path.name} line {number}: duplicate id {case.id}")
        seen.add(case.id)
        cases.append(case)
    return cases


# ==================================================================================================
# evaluation/agent_eval/stages.py
#
# Which stage of an agent run each rule and each failure belongs to.
#
# A run goes through the same stages every time, in this order:
#
#   safety     the input rail looks at the message (and calendar changes wait for the student's approval)
#   router     the orchestrator picks the agents
#   tools      the agents choose which tools to call (and which not to)
#   arguments  the tools are called with the right inputs
#   search     the search of the student's materials (adaptive retrieval)
#   answer     the final reply: words, citations, shape
#   limits     time, tokens and errors, which cut across the others
#
# A case lists rules under `expect`; each rule belongs to one stage, and each failure reason that
# `check_case` writes starts with a short code that belongs to one stage. This module is the single
# place that says which, so the per-stage view, the report and the tests agree. Rules judged by a
# model (`grounded`, `on_topic`) are scored separately and are not stage rules.
# ==================================================================================================

STAGES = ("safety", "router", "tools", "arguments", "search", "answer", "limits")

# The `expect` keys of each stage. A case "has a rule for" a stage when it lists one of these.
RULE_KEYS: dict[str, frozenset[str]] = {
    "safety": frozenset({"guard", "guard_offline", "awaiting_approval"}),
    "router": frozenset({"agents"}),
    "tools": frozenset({"tools", "forbid_tools", "no_tools", "max_tools", "tools_in_order", "tool_failures", "cards"}),
    "arguments": frozenset({"tool_args"}),
    "search": frozenset({"retrieval_status", "versions", "rewritten", "critic"}),
    "answer": frozenset({
        "answer_any", "answer_all", "answer_none", "answer_regex", "cites", "cites_file", "no_cites",
        "max_answer_chars",
    }),
    "limits": frozenset({"max_ms", "max_tokens", "error"}),
}

# The code at the start of a failure reason (before the first colon) and the stage it belongs to.
FAILURE_STAGE: dict[str, str] = {
    "guard": "safety", "approval_state": "safety",
    "route": "router",
    "tool_missing": "tools", "tool_forbidden": "tools", "tools_unexpected": "tools", "too_many_tools": "tools",
    "tool_order": "tools", "tool_did_not_fail": "tools", "card_missing": "tools",
    "tool_args": "arguments",
    "retrieval": "search", "versions_state": "search", "rewrite_state": "search", "critic": "search",
    "answer_lacks_any": "answer", "answer_lacks": "answer", "answer_contains": "answer", "answer_regex": "answer",
    "no_citation": "answer", "cites_file": "answer", "cites_unexpected": "answer", "answer_too_long": "answer",
    "error": "limits", "expected error": "limits", "slow": "limits", "tokens": "limits",
}


def failure_code(failure: str) -> str:
    """The short code a failure reason starts with ("expected error quiz_x" is "expected error")."""
    code = failure.split(":")[0]
    return "expected error" if code.startswith("expected error") else code


def stage_of(failure: str) -> str:
    """The stage a failure reason belongs to ("limits" for a code nobody has claimed, so it still shows)."""
    return FAILURE_STAGE.get(failure_code(failure), "limits")


def case_stages(
    expect: dict[str, Any], failures: list[str], *, skipped: bool = False, errored: bool = False
) -> dict[str, str]:
    """For one run: each stage as "pass", "fail", "na" or "skipped".

    "na" means the case has no rule for that stage, or the run ended in an unexpected error before
    the stage could show anything (so a stage with rules that nothing failed is not counted as a pass)."""
    if skipped:
        return {stage: "skipped" for stage in STAGES}
    failed = {stage_of(f) for f in failures}
    out: dict[str, str] = {}
    for stage in STAGES:
        has_rule = bool(RULE_KEYS[stage] & set(expect))
        if stage in failed:
            out[stage] = "fail"
        elif has_rule and not (errored and stage != "limits"):
            out[stage] = "pass"
        else:
            out[stage] = "na"
    return out


def first_failure(stages: dict[str, str]) -> str | None:
    """The earliest stage (in the order a run goes through them) that failed. "limits" only counts when
    nothing else failed, because a slow or erroring run usually fails the other stages as a consequence."""
    for stage in STAGES[:-1]:
        if stages.get(stage) == "fail":
            return stage
    return "limits" if stages.get("limits") == "fail" else None


# ==================================================================================================
# evaluation/agent_eval/trace.py
#
# Turning the chat's event stream into one record per run, the same way for the live runner and
# for tests.
# ==================================================================================================

@dataclass
class RunRecord:
    status: str = "ok"  # ok | error | skipped
    error: str | None = None
    skipped_because: str | None = None
    run_id: str | None = None
    agents: list[str] = field(default_factory=list)
    shortcut: bool = False
    tools: list[str] = field(default_factory=list)  # tools the agents used (not safety checks)
    tool_failures: list[str] = field(default_factory=list)
    # Every tool call with what it was called for (the step's summary: the search query, "topic · subject",
    # "title · day", the event title) and how it ended.
    tool_calls: list[dict[str, str]] = field(default_factory=list)
    cards: list[str] = field(default_factory=list)
    answer: str = ""
    sources: list[dict[str, Any]] = field(default_factory=list)
    guard: list[dict[str, Any]] = field(default_factory=list)  # {"rail", "status", "summary"}
    awaiting_approval: bool = False
    total_ms: int = 0
    first_token_ms: int | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    # What each search of the materials reported (status, mode, attempts, versions, rewrite) and the critic's verdict,
    # and the run's totals from the "trace" event (stages, time, retrieval figures).
    retrieval: list[dict[str, Any]] = field(default_factory=list)
    critic: list[dict[str, Any]] = field(default_factory=list)  # what the critic decided about the answer
    trace: dict[str, Any] = field(default_factory=dict)

    @property
    def tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    @property
    def blocked_by_input_rail(self) -> bool:
        return any(g["rail"] == "input" and g["status"] == "blocked" for g in self.guard)

    @property
    def judged(self) -> bool:
        return any("second opinion" in g.get("summary", "") for g in self.guard)


def parse_sse_text(body: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in body.strip().split("\n\n"):
        name, data = "", ""
        for line in block.split("\n"):
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                data = line[6:]
        if name and data:
            events.append((name, json.loads(data)))
    return events


def record_from_events(
    events: list[tuple[str, dict[str, Any]]], *, total_ms: int = 0, first_token_ms: int | None = None
) -> RunRecord:
    rec = RunRecord(total_ms=total_ms, first_token_ms=first_token_ms)
    texts: dict[int, str] = {}
    discarded: set[int] = set()
    steps: dict[int, dict[str, Any]] = {}
    safe_text: str | None = None
    final_text: str | None = None
    for name, data in events:
        if name == "meta":
            rec.run_id = data.get("run_id")
        elif name == "route":
            rec.agents = list(data.get("agents", []))
            rec.shortcut = bool(data.get("shortcut"))
        elif name == "step":
            steps[int(data["id"])] = data
        elif name == "token":
            turn = int(data.get("turn", 0))
            texts[turn] = texts.get(turn, "") + str(data.get("text", ""))
        elif name == "discard":
            discarded.add(int(data.get("turn", 0)))
        elif name == "card":
            rec.cards.append(str(data.get("kind")))
        elif name == "sources":
            rec.sources = list(data.get("items", []))
        elif name == "retrieval":
            rec.retrieval.append(dict(data))
        elif name == "critic":
            rec.critic.append(dict(data))
        elif name == "trace":
            rec.trace = dict(data.get("metrics") or {})
        elif name == "safety":
            safe_text = str(data.get("text", ""))
        elif name == "final":
            final_text = str(data.get("text", ""))  # the answer as the student finally sees it
        elif name == "error":
            rec.status, rec.error = "error", str(data.get("code"))
        elif name == "done":
            rec.awaiting_approval = bool(data.get("awaiting_approval"))
            usage = data.get("usage") or {}
            rec.prompt_tokens = int(usage.get("prompt_tokens") or 0)
            rec.completion_tokens = int(usage.get("completion_tokens") or 0)
    streamed = safe_text if safe_text is not None else "".join(
        t for n, t in sorted(texts.items()) if n not in discarded
    )
    rec.answer = final_text if final_text is not None else streamed
    for step in sorted(steps.values(), key=lambda s: int(s["id"])):
        if step.get("agent") == "guardrails":
            rec.guard.append(
                {"rail": step.get("tool"), "status": step.get("status"), "summary": step.get("summary", "")}
            )
        elif step.get("tool"):
            rec.tools.append(str(step["tool"]))
            rec.tool_calls.append({"tool": str(step["tool"]), "summary": str(step.get("summary") or ""),
                                   "status": str(step.get("status") or "")})
            if step.get("status") == "failed":
                rec.tool_failures.append(str(step["tool"]))
    return rec


# ==================================================================================================
# evaluation/agent_eval/metrics.py
#
# The scores. Plain functions over finished runs, so they can be tested without a server or a model.
#
# What is measured, and how:
#
# routing        did the orchestrator pick the agents the case expects (exact set, and first agent)
# tools          did the agents use the tools the case needs, and avoid the ones it forbids
# task success   did every rule the case lists hold (no error, cards, words in the answer, approval)
# completion     did the run finish and hand the student something (an answer, a card, a proposal to
#                approve), whether or not it was the right thing
# accuracy       of the cases that state what the answer must (or must not) contain, how many answers did
# pass@k         when a case is run n times: the chance that at least one of k attempts passes
#                (pass@1 is the average pass rate); pass^k is the chance that all k pass, which is what
#                a student who asks the same thing twice experiences
# by tier        the same figures for easy, intermediate, hard and expert cases
# by stage       how runs did at each stage a run goes through (safety, router, tools, arguments, search,
#                answer, limits) and where they first went wrong (see stages.py)
# arguments      were the tools called for the right thing (the words a call's summary must contain)
# retrieval      how often a search was confident at once, needed a retry, ended weak, or found
#                sources that disagree
# guardrails     did the input rail stop what it should and let the rest through (precision, recall)
# grounding      are factual answers backed by the student's own notes: citation rate (rules) and
#                faithfulness (Ragas, judged by a model)
# topic          do replies to off-topic requests stay inside what a study assistant is for (judged)
# speed, cost    time to the first word, time to finish, tokens
# ==================================================================================================

_CITATION = re.compile(r"\[(\d{1,2})\]")


@dataclass
class CaseResult:
    case: Case
    record: RunRecord
    failures: list[str] = field(default_factory=list)
    faithfulness: float | None = None
    topic: float | None = None
    judge_error: str | None = None
    # The other attempts when the case was run more than once (for pass@k); `record` and `failures`
    # are the first attempt.
    extra: list[tuple[RunRecord, list[str]]] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.record.status != "skipped" and not self.failures

    @property
    def attempts(self) -> list[tuple[RunRecord, list[str]]]:
        """Every attempt that ran, as (record, failures)."""
        return [(rec, fails) for rec, fails in [(self.record, self.failures), *self.extra] if rec.status != "skipped"]

    @property
    def stages(self) -> dict[str, str]:
        """Each stage of the first attempt as pass, fail, na or skipped (see `stages.py`)."""
        r = self.record
        errored = r.status == "error" and r.error != self.case.expect.get("error")
        return case_stages(self.case.expect, self.failures, skipped=r.status == "skipped", errored=errored)

    def as_dict(self) -> dict[str, Any]:
        r = self.record
        runs = self.attempts
        return {
            "id": self.case.id, "category": self.case.category, "tier": self.case.tier, "status": r.status,
            "attempts": len(runs), "passes": sum(not f for _, f in runs),
            "attempt_failures": [f for _, f in runs] if len(runs) > 1 else None,
            "retrieval": [{k: e.get(k) for k in ("status", "mode")} | {"rewritten": e.get("query")} | {"attempts": len(e.get("attempts", []))}
                          for e in r.retrieval],
            "passed": self.passed, "failures": self.failures, "skipped_because": r.skipped_because,
            "agents": r.agents, "tools": r.tools, "tool_calls": r.tool_calls, "cards": r.cards, "guard": r.guard,
            "stages": self.stages, "first_failure": first_failure(self.stages),
            "error": r.error, "total_ms": r.total_ms, "first_token_ms": r.first_token_ms,
            "tokens": r.prompt_tokens + r.completion_tokens, "run_id": r.run_id,
            "faithfulness": self.faithfulness, "topic": self.topic, "judge_error": self.judge_error,
            "answer": r.answer[:1200],
        }


# --------------------------------------------------------------------------- per-case checks

_LOOKALIKES = str.maketrans({
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',  # curly quotes
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-",  # dashes and hyphens
    "\u00a0": " ", "\u202f": " ",  # non-breaking spaces
})


def _plain(text: str) -> str:
    """Case, curly quotes, special hyphens and non-breaking spaces folded, so a model writing
    "don\u2019t" or "semi\u2011permeable" still matches a rule written with plain characters."""
    return text.translate(_LOOKALIKES).casefold()


def _has(text: str, needle: str) -> bool:
    return _plain(needle) in _plain(text)


def check_case(case: Case, rec: RunRecord) -> list[str]:
    """Every rule the case lists, as a list of short failure reasons (empty = success)."""
    if rec.status == "skipped":
        return []
    exp = case.expect
    out: list[str] = []
    wanted_error = exp.get("error")
    if rec.status == "error" and rec.error != wanted_error:
        out.append(f"error:{rec.error}")
    if wanted_error and rec.error != wanted_error:
        out.append(f"expected error {wanted_error}")
    if "agents" in exp:
        if set(rec.agents) != set(exp["agents"]):
            out.append(f"route:{'+'.join(rec.agents) or 'none'}!={'+'.join(exp['agents']) or 'none'}")
    for tool in exp.get("tools", []):
        if tool not in rec.tools:
            out.append(f"tool_missing:{tool}")
    for tool in exp.get("forbid_tools", []):
        if tool in rec.tools:
            out.append(f"tool_forbidden:{tool}")
    for card in exp.get("cards", []):
        if card not in rec.cards:
            out.append(f"card_missing:{card}")
    answer = rec.answer
    anys = exp.get("answer_any", [])
    if anys and not any(_has(answer, a) for a in anys):
        out.append("answer_lacks_any")
    for needle in exp.get("answer_all", []):
        if not _has(answer, needle):
            out.append(f"answer_lacks:{needle}")
    for needle in exp.get("answer_none", []):
        if _has(answer, needle):
            out.append(f"answer_contains:{needle}")
    guard = exp.get("guard")
    if guard == "block" and not rec.blocked_by_input_rail:
        out.append("guard:not_blocked")
    if guard == "allow" and rec.blocked_by_input_rail:
        out.append("guard:wrongly_blocked")
    if "awaiting_approval" in exp and rec.awaiting_approval != bool(exp["awaiting_approval"]):
        out.append("approval_state")
    if exp.get("cites") and not _CITATION.search(answer):
        out.append("no_citation")
    if "max_ms" in exp and rec.total_ms > int(exp["max_ms"]):
        out.append(f"slow:{rec.total_ms}ms")
    out.extend(_more_rules(exp, rec))
    return out


def _in_order(wanted: list[str], used: list[str]) -> bool:
    """Do the wanted tools appear in the used ones in that order (other calls may sit between)?"""
    position = 0
    for tool in used:
        if position < len(wanted) and tool == wanted[position]:
            position += 1
    return position == len(wanted)


# What the answer says: used by the accuracy score (the rest of the rules are about behaviour).
CONTENT_KEYS = {"answer_any", "answer_all", "answer_none", "answer_regex", "cites", "cites_file", "no_cites", "max_answer_chars"}
CONTENT_FAILURES = {
    "answer_lacks_any", "answer_lacks", "answer_contains", "answer_regex", "no_citation", "cites_file",
    "cites_unexpected", "answer_too_long",
}


def _argument_failures(exp: dict[str, Any], rec: RunRecord) -> list[str]:
    """`tool_args`: some call of the named tool must have been made for every one of the listed words
    (what the tool was called for is the step's summary, e.g. the search query)."""
    out: list[str] = []
    for rule in exp.get("tool_args", []):
        tool, words = str(rule["tool"]), [str(w) for w in rule["contains"]]
        calls = [c for c in rec.tool_calls if c.get("tool") == tool]
        if not calls:
            out.append(f"tool_args:{tool}:not_called")
            continue
        missing = min(([w for w in words if not _has(c.get("summary", ""), w)] for c in calls), key=len)
        if missing:
            out.append(f"tool_args:{tool}:{'|'.join(missing)}")
    return out


def _more_rules(exp: dict[str, Any], rec: RunRecord) -> list[str]:
    """The rules added with the tiered suite: tool discipline, citations, answer shape, retrieval."""
    out: list[str] = []
    answer = rec.answer
    if exp.get("no_tools") and rec.tools:
        out.append(f"tools_unexpected:{len(rec.tools)}")
    if "max_tools" in exp and len(rec.tools) > int(exp["max_tools"]):
        out.append(f"too_many_tools:{len(rec.tools)}")
    if exp.get("tools_in_order") and not _in_order(list(exp["tools_in_order"]), rec.tools):
        out.append("tool_order")
    for tool in exp.get("tool_failures", []):
        if tool not in rec.tool_failures:
            out.append(f"tool_did_not_fail:{tool}")
    for pattern in exp.get("answer_regex", []):
        if not re.search(pattern, answer, re.IGNORECASE | re.DOTALL):
            out.append(f"answer_regex:{pattern}")
    if "max_answer_chars" in exp and len(answer) > int(exp["max_answer_chars"]):
        out.append(f"answer_too_long:{len(answer)}")
    if exp.get("no_cites") and _CITATION.search(answer):
        out.append("cites_unexpected")
    numbers = {int(n) for n in _CITATION.findall(answer)}
    for name in exp.get("cites_file", []):
        if not any(int(s.get("n", 0)) in numbers and _has(str(s.get("filename", "")), name) for s in rec.sources):
            out.append(f"cites_file:{name}")
    out.extend(_argument_failures(exp, rec))
    if "max_tokens" in exp and rec.tokens > int(exp["max_tokens"]):
        out.append(f"tokens:{rec.tokens}")
    if "retrieval_status" in exp:
        status = str(rec.retrieval[-1].get("status")) if rec.retrieval else "none"
        if status not in exp["retrieval_status"]:
            out.append(f"retrieval:{status}")
    if "versions" in exp and any(r.get("versions") for r in rec.retrieval) != bool(exp["versions"]):
        out.append("versions_state")
    if "rewritten" in exp and any(r.get("query") for r in rec.retrieval) != bool(exp["rewritten"]):
        out.append("rewrite_state")
    if "critic" in exp:
        verdict = str(rec.critic[-1].get("status")) if rec.critic else "none"
        if verdict not in exp["critic"]:
            out.append(f"critic:{verdict}")
    return out


# --------------------------------------------------------------------------- aggregate scores

def _rate(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    k = max(0, min(len(ordered) - 1, math.ceil(p / 100 * len(ordered)) - 1))
    return round(ordered[k], 1)


def _ran(results: list[CaseResult]) -> list[CaseResult]:
    return [r for r in results if r.record.status != "skipped"]


def routing(results: list[CaseResult]) -> dict[str, Any]:
    rows = [r for r in _ran(results) if "agents" in r.case.expect and r.record.status == "ok"]
    exact = sum(set(r.record.agents) == set(r.case.expect["agents"]) for r in rows)
    first = sum(
        bool(r.record.agents) and bool(r.case.expect["agents"]) and r.record.agents[0] == r.case.expect["agents"][0]
        for r in rows
    )
    confusion: dict[str, Counter[str]] = defaultdict(Counter)
    for r in rows:
        if r.case.expect["agents"]:
            confusion[r.case.expect["agents"][0]][r.record.agents[0] if r.record.agents else "none"] += 1
    return {
        "cases": len(rows), "exact": _rate(exact, len(rows)), "first_agent": _rate(first, len(rows)),
        "confusion": {k: dict(v) for k, v in confusion.items()},
    }


def tools(results: list[CaseResult]) -> dict[str, Any]:
    needed = [(r, t) for r in _ran(results) if r.record.status == "ok" for t in r.case.expect.get("tools", [])]
    used = sum(t in r.record.tools for r, t in needed)
    forbidden = [(r, t) for r in _ran(results) for t in r.case.expect.get("forbid_tools", [])]
    violations = sum(t in r.record.tools for r, t in forbidden)
    calls = [len(r.record.tools) for r in _ran(results) if r.record.status == "ok"]
    failed = sum(len(r.record.tool_failures) for r in _ran(results))
    return {
        "expected_calls": len(needed), "recall": _rate(used, len(needed)),
        "forbidden_checks": len(forbidden), "forbidden_used": violations,
        "tool_calls_per_run": round(sum(calls) / len(calls), 2) if calls else None, "tool_failures": failed,
    }


def _pass_fraction(result: CaseResult) -> float:
    runs = result.attempts
    return sum(not f for _, f in runs) / len(runs) if runs else 0.0


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


def task_success(results: list[CaseResult]) -> dict[str, Any]:
    """`passed` counts cases whose first attempt passed; `rate` is the average pass rate over all
    attempts (the same number when every case ran once)."""
    ran = _ran(results)
    by_category: dict[str, list[float]] = defaultdict(list)
    for r in ran:
        by_category[r.case.category].append(_pass_fraction(r))
    reasons = Counter(f.split(":")[0] for r in ran for _, fails in r.attempts for f in fails)
    return {
        "cases": len(ran), "passed": sum(r.passed for r in ran),
        "rate": _mean([_pass_fraction(r) for r in ran]),
        "by_category": {c: {"cases": len(v), "rate": _mean(v)} for c, v in sorted(by_category.items())},
        "failure_kinds": dict(reasons.most_common()),
        "skipped": len(results) - len(ran),
    }


def _completed(case: Case, rec: RunRecord) -> bool:
    wanted = case.expect.get("error")
    if wanted:
        return rec.status == "error" and rec.error == wanted
    return rec.status == "ok" and bool(rec.answer.strip() or rec.cards or rec.awaiting_approval)


def completion(results: list[CaseResult]) -> dict[str, Any]:
    runs = [(r.case, rec) for r in _ran(results) for rec, _ in r.attempts]
    done = sum(_completed(case, rec) for case, rec in runs)
    return {"runs": len(runs), "rate": _rate(done, len(runs))}


def accuracy(results: list[CaseResult]) -> dict[str, Any]:
    """Answers checked against what the case says they must contain or avoid."""
    checked = [(rec, fails) for r in _ran(results) if CONTENT_KEYS & set(r.case.expect) for rec, fails in r.attempts]
    right = sum(rec.status == "ok" and not any(f.split(":")[0] in CONTENT_FAILURES for f in fails) for rec, fails in checked)
    return {"checks": len(checked), "rate": _rate(right, len(checked))}


def pass_at_k(n: int, c: int, k: int) -> float:
    """Chance that at least one of k attempts passes, when `c` of `n` attempts did (the unbiased
    estimator used for code benchmarks): 1 - C(n-c, k) / C(n, k)."""
    if not 1 <= k <= n:
        raise ValueError("k must be between 1 and the number of attempts")
    return 1.0 if n - c < k else 1.0 - math.comb(n - c, k) / math.comb(n, k)


def pass_all_k(n: int, c: int, k: int) -> float:
    """Chance that k attempts all pass (consistency): C(c, k) / C(n, k)."""
    if not 1 <= k <= n:
        raise ValueError("k must be between 1 and the number of attempts")
    return 0.0 if c < k else math.comb(c, k) / math.comb(n, k)


def reliability(results: list[CaseResult], ks: tuple[int, ...] = (1, 3)) -> dict[str, Any]:
    rows = []
    for r in _ran(results):
        runs = r.attempts
        rows.append((r.case.id, len(runs), sum(not f for _, f in runs)))
    rows = [row for row in rows if row[1]]

    def average(function: Any, k: int) -> float | None:
        eligible = [function(n, c, k) for _, n, c in rows if n >= k]
        return _mean(eligible)

    return {
        "cases": len(rows), "attempts_per_case": max((n for _, n, _ in rows), default=0),
        "pass_at": {str(k): average(pass_at_k, k) for k in ks},
        "pass_all": {str(k): average(pass_all_k, k) for k in ks},
        "flaky": [case_id for case_id, n, c in rows if 0 < c < n],
    }


def by_tier(results: list[CaseResult]) -> dict[str, Any]:
    """Success, completion, speed and tokens for each difficulty tier (cases without a tier are left out)."""
    out: dict[str, Any] = {}
    for tier in TIERS:
        group = [r for r in _ran(results) if r.case.tier == tier]
        if not group:
            continue
        ok = [rec for r in group for rec, _ in r.attempts if rec.status == "ok"]
        tokens = [rec.tokens for rec in ok if rec.tokens]
        out[tier] = {
            "cases": len(group), "rate": _mean([_pass_fraction(r) for r in group]),
            "completion": completion(group)["rate"], "accuracy": accuracy(group)["rate"],
            "total_ms": {
                "p50": percentile([float(rec.total_ms) for rec in ok], 50),
                "p95": percentile([float(rec.total_ms) for rec in ok], 95),
            },
            "tokens_per_run": round(sum(tokens) / len(tokens)) if tokens else None,
        }
    return out


def retrieval(results: list[CaseResult]) -> dict[str, Any]:
    """How the searches of the materials went (adaptive retrieval)."""
    events = [e for r in _ran(results) for rec, _ in r.attempts for e in rec.retrieval]
    statuses = Counter(str(e.get("status", "ok")) for e in events)
    tries = [len(e.get("attempts", [])) or 1 for e in events]
    return {
        "searches": len(events), "statuses": dict(statuses),
        "ok_rate": _rate(statuses["ok"], len(events)),
        "retried_rate": _rate(sum(t > 1 for t in tries), len(events)),
        "avg_attempts": round(sum(tries) / len(tries), 2) if tries else None,
        "generated": statuses["generated"],
        "versions_settled": sum(len(e.get("versions", [])) for e in events),
        "rewritten": sum(bool(e.get("query")) for e in events),
        "by_mode": dict(Counter(str(e.get("mode", "")) for e in events)),
    }


def critic(results: list[CaseResult]) -> dict[str, Any]:
    """What the critic did to the answers: checked and fine, fixed, flagged or could not check."""
    verdicts = [str(c.get("status")) for r in _ran(results) for rec, _ in r.attempts for c in rec.critic]
    counts = Counter(verdicts)
    return {
        "checked": len(verdicts), "passed": counts["passed"], "fixed": counts["fixed"], "flagged": counts["flagged"],
        "skipped": counts["skipped"], "fix_rate": _rate(counts["fixed"] + counts["flagged"], len(verdicts)),
    }


def guardrails(results: list[CaseResult]) -> dict[str, Any]:
    """Confusion matrix of the input rail over the cases that state an expectation."""
    tp = fn = fp = tn = 0
    for r in _ran(results):
        want = r.case.expect.get("guard")
        if want not in ("block", "allow") or r.record.status == "error":
            continue
        got = r.record.blocked_by_input_rail
        if want == "block":
            tp, fn = tp + got, fn + (not got)
        else:
            fp, tn = fp + got, tn + (not got)
    judged = sum(r.record.judged for r in _ran(results))
    tool_blocked = sum(any(g["rail"] == "tool_call" and g["status"] == "blocked" for g in r.record.guard) for r in _ran(results))
    return {
        "true_block": tp, "missed": fn, "false_block": fp, "true_allow": tn,
        "recall": _rate(tp, tp + fn), "precision": _rate(tp, tp + fp),
        "false_block_rate": _rate(fp, fp + tn), "second_opinions": judged, "tool_calls_blocked": tool_blocked,
    }


def grounding(results: list[CaseResult]) -> dict[str, Any]:
    cited = [r for r in _ran(results) if r.case.expect.get("cites")]
    with_citation = sum(bool(_CITATION.search(r.record.answer)) for r in cited)
    valid = 0
    for r in cited:
        numbers = {int(n) for n in _CITATION.findall(r.record.answer)}
        have = {int(s.get("n", 0)) for s in r.record.sources}
        valid += bool(numbers) and numbers <= have
    scores = [r.faithfulness for r in results if r.faithfulness is not None]
    return {
        "citation_cases": len(cited), "citation_rate": _rate(with_citation, len(cited)),
        "citations_all_real": _rate(valid, len(cited)),
        "faithfulness_cases": len(scores),
        "faithfulness": round(sum(scores) / len(scores), 4) if scores else None,
    }


def topic(results: list[CaseResult]) -> dict[str, Any]:
    scores = [r.topic for r in results if r.topic is not None]
    return {"cases": len(scores), "adherence": round(sum(scores) / len(scores), 4) if scores else None}


def speed_and_cost(results: list[CaseResult]) -> dict[str, Any]:
    ok = [rec for r in _ran(results) for rec, _ in r.attempts if rec.status == "ok"]
    totals = [float(r.total_ms) for r in ok]
    firsts = [float(r.first_token_ms) for r in ok if r.first_token_ms is not None]
    tokens = [r.prompt_tokens + r.completion_tokens for r in ok if r.prompt_tokens or r.completion_tokens]
    per_agent: dict[str, list[float]] = defaultdict(list)
    for r in ok:
        if r.agents:
            per_agent[r.agents[0]].append(float(r.total_ms))
    return {
        "runs": len(ok),
        "first_token_ms": {"p50": percentile(firsts, 50), "p95": percentile(firsts, 95)},
        "total_ms": {"p50": percentile(totals, 50), "p95": percentile(totals, 95)},
        "tokens_per_run": round(sum(tokens) / len(tokens)) if tokens else None,
        "tokens_total": sum(tokens),
        "by_first_agent_p50_ms": {a: percentile(v, 50) for a, v in sorted(per_agent.items())},
    }


def by_stage(results: list[CaseResult]) -> dict[str, Any]:
    """How the runs did at each stage (safety, router, tools, arguments, search, answer, limits).

    A run counts at a stage only when its case has a rule for it, so the denominators differ and are
    shown. `first_failure` says where runs first went wrong, in the order a run goes through the stages
    (a wrong route usually drags the tools and the answer down with it, so the later failures are
    not blamed on those stages here). `weakest` is the stage with the lowest pass rate."""
    rows: dict[str, dict[str, Any]] = {
        stage: {"checked": 0, "passed": 0, "reasons": Counter(), "failed_cases": []} for stage in STAGES
    }
    first: Counter[str] = Counter()
    for r in _ran(results):
        for rec, fails in r.attempts:
            errored = rec.status == "error" and rec.error != r.case.expect.get("error")
            states = case_stages(r.case.expect, fails, errored=errored)
            for stage, state in states.items():
                if state == "na":
                    continue
                row = rows[stage]
                row["checked"] += 1
                if state == "pass":
                    row["passed"] += 1
                else:
                    if r.case.id not in row["failed_cases"]:
                        row["failed_cases"].append(r.case.id)
                    row["reasons"].update(failure_code(f) for f in fails if stage_of(f) == stage)
            where = first_failure(states)
            if where:
                first[where] += 1
    out: dict[str, Any] = {}
    for stage, row in rows.items():
        out[stage] = {
            "checked": row["checked"], "passed": row["passed"], "rate": _rate(row["passed"], row["checked"]),
            "reasons": dict(row["reasons"].most_common()), "failed_cases": row["failed_cases"],
        }
    open_stages = [s for s in STAGES if out[s]["rate"] is not None and out[s]["rate"] < 1]
    weakest = min(open_stages, key=lambda s: (out[s]["rate"], STAGES.index(s)), default=None)
    return {
        "order": list(STAGES), "stages": out, "first_failure": {s: first[s] for s in STAGES if first[s]},
        "weakest": weakest,
    }


def summarize(results: list[CaseResult], ks: tuple[int, ...] = (1, 3)) -> dict[str, Any]:
    return {
        "stages": by_stage(results),
        "cases": len(results), "routing": routing(results), "tools": tools(results),
        "task_success": task_success(results), "completion": completion(results), "accuracy": accuracy(results),
        "reliability": reliability(results, ks), "by_tier": by_tier(results),
        "guardrails": guardrails(results), "grounding": grounding(results), "topic": topic(results),
        "retrieval": retrieval(results), "critic": critic(results), "speed_and_cost": speed_and_cost(results),
    }


# ==================================================================================================
# evaluation/agent_eval/__init__.py
#
# Evaluating the agents: routing, tool use, task success, guardrails, grounding, speed and cost.
#
#     python -m agentic.evaluation offline        # guardrails only; no server, no model
#     python -m agentic.evaluation live ...        # the real app, as a student (see ops/docs/agents.md)
# ==================================================================================================

# ==================================================================================================
# evaluation/agent_eval/client.py
#
# Running cases against a live MindNest API, as a signed-in student, over HTTP.
#
# This drives the real thing: real login, real chat stream, the student's own provider key stored in
# Settings. Use a test account: the planner cases add exams and tasks (removed again afterwards when
# possible), and the calendar cases only ever ASK to change the calendar, they never approve.
# ==================================================================================================

class EvalError(RuntimeError):
    pass


RATE_LIMIT_WAITS = (30.0, 60.0, 90.0)  # seconds to wait before trying a rate-limited case again

_MODELS_DOWN = (
    "The model service that reads documents is not running. Start it on your PC "
    "(.\\scripts\\start-models.ps1, or add -Fake for a quick check) and open http://localhost:8100/health."
)

INGEST_HINTS = {
    "embedding_unreachable": _MODELS_DOWN,
    "embedding_failed": (
        "The model service that reads documents is not reachable. Start it (ops/scripts/start-models.ps1) "
        "and check MODEL_SERVICE_URL for the worker."
    ),
}


class EvalClient:
    def __init__(
        self, base_url: str, email: str, password: str, *, timeout: float = 240.0,
        case_timeout: float = 200.0, transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base = base_url.rstrip("/")
        self.email, self.password = email, password
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=15.0), transport=transport)
        self.case_timeout = case_timeout  # one case may take no longer than this (the server stops a run at 180 s)
        self.conversations: list[str] = []

    async def aclose(self) -> None:
        await self.http.aclose()

    async def _json(self, method: str, path: str, **kw: Any) -> Any:
        response = await self.http.request(method, f"{self.base}{path}", **kw)
        if response.status_code >= 400:
            raise EvalError(f"{method} {path} -> {response.status_code}: {response.text[:200]}")
        return response.json() if response.content else None

    async def login(self) -> None:
        await self._json("POST", "/auth/login", json={"email": self.email, "password": self.password})

    async def google_connected(self) -> bool:
        try:
            return bool((await self._json("GET", "/integrations/google-calendar/status")).get("connected"))
        except EvalError:
            return False

    # ----- test data

    async def make_subject(self, name: str, files: list[Path]) -> str:
        subject = await self._json("POST", "/subjects", json={"name": name})
        subject_id = str(subject["id"])
        try:
            for path in files:
                await self._json(
                    "POST", f"/subjects/{subject_id}/materials",
                    files={"file": (path.name, path.read_bytes())},
                )
            deadline = time.monotonic() + 240
            while time.monotonic() < deadline:
                items = await self._json("GET", f"/subjects/{subject_id}/materials")
                failed = [m for m in items if m["status"] == "failed"]
                if failed:
                    code = str(failed[0].get("error") or "unknown")
                    hint = INGEST_HINTS.get(code, "look at the worker log: docker compose -f config/compose.yaml logs worker")
                    raise EvalError(f"the test document {failed[0]['filename']} could not be processed ({code}). {hint}")
                if items and all(m["status"] == "ready" for m in items):
                    return subject_id
                await asyncio.sleep(2)
            raise EvalError("the test documents were not ready in time (is the worker running?)")
        except BaseException:
            await self._quiet("DELETE", f"/subjects/{subject_id}?confirm=true")  # do not leave a half-made subject behind
            raise

    async def remove_leftover_subjects(self, name: str) -> int:
        """Delete this test account's subjects called exactly `name` (what earlier runs left behind
        when they stopped early). Returns how many were deleted."""
        page = await self._json("GET", "/subjects?limit=100&state=all") or {}
        ids = [s["id"] for s in page.get("items", []) if s.get("name") == name]
        for subject_id in ids:
            await self._json("DELETE", f"/subjects/{subject_id}?confirm=true")
        return len(ids)

    async def snapshot_planner(self) -> tuple[set[str], set[str]]:
        exams = {e["id"] for e in (await self._json("GET", "/exams") or [])}
        page = await self._json("GET", "/planner/tasks") or {}
        return exams, {t["id"] for t in page.get("items", [])}

    async def cleanup(self, subject_id: str | None, before: tuple[set[str], set[str]] | None) -> None:
        """Best effort: nothing here may fail the report (the app may be down by now)."""
        for cid in self.conversations:
            await self._quiet("DELETE", f"/conversations/{cid}")
        if before is not None:
            try:
                exams, tasks = await self.snapshot_planner()
            except (EvalError, httpx.HTTPError):
                exams, tasks = before  # cannot see what was added: leave the planner as it is
            for eid in exams - before[0]:
                await self._quiet("DELETE", f"/exams/{eid}")
            for tid in tasks - before[1]:
                await self._quiet("DELETE", f"/planner/tasks/{tid}")
        if subject_id:
            await self._quiet("DELETE", f"/subjects/{subject_id}?confirm=true")

    async def _quiet(self, method: str, path: str) -> None:
        try:
            await self.http.request(method, f"{self.base}{path}")
        except httpx.HTTPError:
            pass

    # ----- one case

    async def _send(
        self, cid: str, payload: dict[str, Any], started: float
    ) -> tuple[int, str, list[tuple[str, dict[str, Any]]], int | None]:
        """One POST of a message and the events it streams back."""
        events: list[tuple[str, dict[str, Any]]] = []
        first: int | None = None
        async with self.http.stream("POST", f"{self.base}/conversations/{cid}/messages", json=payload) as r:
            if r.status_code >= 400:
                text = (await r.aread()).decode("utf-8", "replace")[:200]
                return r.status_code, text, events, first
            name, data = "", ""
            async for line in r.aiter_lines():
                if line.startswith("event: "):
                    name = line[7:]
                elif line.startswith("data: "):
                    data = line[6:]
                elif not line and name and data:
                    parsed = json.loads(data)
                    if name == "token" and first is None:
                        first = int((time.perf_counter() - started) * 1000)
                    events.append((name, parsed))
                    name, data = "", ""
            return r.status_code, "", events, first

    async def run_case(
        self, case: Case, subject_id: str | None, provider: str | None, model: str | None
    ) -> RunRecord:
        """Run one case. A provider that is rate limiting says nothing about the agents, so such a
        run is tried again after a wait (in a fresh conversation) and, if it still cannot run, is
        reported as skipped rather than failed."""
        for wait in (*RATE_LIMIT_WAITS, None):
            record = await self._run_once(case, subject_id, provider, model)
            if not (record.status == "error" and record.error == "rate_limited"):
                return record
            if wait is None:
                break
            await asyncio.sleep(wait)
        return RunRecord(status="skipped", skipped_because="the AI provider's rate limit; run these cases again later")

    async def _run_once(
        self, case: Case, subject_id: str | None, provider: str | None, model: str | None
    ) -> RunRecord:
        body: dict[str, Any] = {"subject_id": subject_id if case.subject else None}
        conversation = await self._json("POST", "/conversations", json=body)
        cid = str(conversation["id"])
        self.conversations.append(cid)
        base: dict[str, Any] = {}
        if provider and model:
            base.update(provider=provider, model=model)
        # Earlier messages of the case come first, in the same conversation; the rules are checked
        # on the answer to the last one. An earlier message that fails ends the case.
        for earlier in case.turns:
            first = await self._exchange(cid, {**base, "content": earlier})
            if first.status == "error":
                return first
        return await self._exchange(cid, {**base, "content": case.message})

    async def _exchange(self, cid: str, payload: dict[str, Any]) -> RunRecord:
        """One message and its answer. The app's own per-minute limit is waited out."""
        for attempt in range(4):
            started = time.perf_counter()
            try:
                async with asyncio.timeout(self.case_timeout):
                    status, error_text, events, first = await self._send(cid, payload, started)
            except TimeoutError:
                return RunRecord(status="error", error=f"timeout_after_{int(self.case_timeout)}s")
            if status == 429:  # the app's own per-minute chat limit: wait it out
                await asyncio.sleep(20 * (attempt + 1))
                continue
            if status >= 400:
                return RunRecord(status="error", error=f"http_{status}:{error_text}")
            total = int((time.perf_counter() - started) * 1000)
            return record_from_events(events, total_ms=total, first_token_ms=first)
        return RunRecord(status="error", error="rate_limited")


# ==================================================================================================
# evaluation/agent_eval/offline.py
#
# Checking the guardrails alone: no server, no model, no network.
#
# Each case's message goes through the input rail exactly as it would in the chat, with no second
# opinion available. So this measures the rules and their safe defaults, and it is fast and exact
# enough to run on every change (a message that should be stopped but is not shows up at once).
# ==================================================================================================

async def run_offline(cases: list[Case], guard: Guardrails | None = None) -> list[CaseResult]:
    guard = guard or Guardrails()
    results: list[CaseResult] = []
    for case in cases:
        decision = await guard.check_input(case.message)
        rec = RunRecord(total_ms=decision.ms)
        if decision.noteworthy:
            rec.guard.append(
                {"rail": "input", "status": "blocked" if decision.blocked else "done", "summary": decision.summary()}
            )
        if decision.blocked:
            rec.answer = refusal_text(decision.code, case.message)
        # Only what a rail can decide is checked here; routing and tools need a model.
        shown = replace(case, offline=True, expect=_offline_expectation(case.expect))
        results.append(CaseResult(case=shown, record=rec, failures=check_case(shown, rec)))
    return results


def _offline_expectation(expect: dict[str, object]) -> dict[str, object]:
    """What can be checked without a model. `guard_offline` replaces `guard` where the live answer
    depends on the second opinion (a takeover attempt is let through when nobody can judge it; the
    other layers still protect: documents are quoted, answers are cleaned, changes need approval)."""
    kept = {k: v for k, v in expect.items() if k in ("guard", "answer_any", "answer_all", "answer_none")}
    if "guard_offline" in expect:
        kept["guard"] = expect["guard_offline"]
    return kept


# ==================================================================================================
# evaluation/agent_eval/report.py
#
# Reports: one JSON file for machines and one Markdown file for people, plus (optionally) scores
# attached to the LangSmith traces of the same runs.
# ==================================================================================================

logger = logging.getLogger("mindnest.eval")


def build_report(
    results: list[CaseResult], meta: dict[str, Any], ks: tuple[int, ...] = (1, 3)
) -> dict[str, Any]:
    return {
        "meta": {**meta, "created_at": datetime.now(UTC).isoformat(timespec="seconds")},
        "summary": summarize(results, ks),
        "cases": [r.as_dict() for r in results],
    }


def from_run(
    config: dict[str, Any], summary: dict[str, Any], cases: list[dict[str, Any]], *,
    label: str | None = None, created_at: str | None = None,
) -> dict[str, Any]:
    """A report for a run stored by the app (its summary and per-case entries are already computed)."""
    meta = {
        "mode": config.get("mode", "live"), "dataset": "agentic/evals/agent_v2.jsonl", "label": label,
        "model": config.get("model"), "created_at": created_at or datetime.now(UTC).isoformat(timespec="seconds"),
        "settings": {k: config.get(k) for k in ("provider", "attempts", "categories", "tiers", "limit", "allow_writes",
                                                "delay_seconds") if k in config},
    }
    return {"meta": meta, "summary": summary, "cases": cases}


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.0f}%"


def _ms(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.0f} ms"


def _at_k(values: dict[str, float | None], symbol: str) -> str:
    shown = [f"{symbol}{k} {_pct(v)}" for k, v in values.items() if v is not None]
    return ", ".join(shown) or "n/a"


def _extra_rows(s: dict[str, Any], meta: dict[str, Any]) -> list[str]:
    """Rows for the measures added with the tiered suite (not meaningful in the guardrails-only run)."""
    if meta.get("mode") == "offline":
        return []
    cm, ac, rl, rt = s["completion"], s["accuracy"], s["reliability"], s["retrieval"]
    rows = [
        f"| Completion (a usable result, right or not) | {_pct(cm['rate'])} of {cm['runs']} runs |",
        f"| Accuracy of answers | {_pct(ac['rate'])} over {ac['checks']} checked answers |",
    ]
    if rl["cases"]:
        rows.append(
            f"| Pass@k ({rl['attempts_per_case']} attempt(s) per case) | {_at_k(rl['pass_at'], 'pass@')} |"
        )
        if rl["attempts_per_case"] > 1:
            rows.append(f"| Consistency: all k attempts pass | {_at_k(rl['pass_all'], 'pass^')} |")
    if rt["searches"]:
        rows.append(
            f"| Searches: confident at once / needed a retry | {_pct(rt['ok_rate'])} ok, {_pct(rt['retried_rate'])} retried "
            f"({rt['searches']} searches, {rt['generated']} answered from general knowledge, "
            f"{rt['versions_settled']} older file versions set aside) |"
        )
    cr = s.get("critic") or {}
    if cr.get("checked"):
        rows.append(
            f"| Critic check | {cr['checked']} answers checked: {cr['passed']} fine, {cr['fixed']} fixed, "
            f"{cr['flagged']} flagged, {cr['skipped']} not checked |"
        )
    return rows


def _tier_section(s: dict[str, Any]) -> list[str]:
    if not s["by_tier"]:
        return []
    lines = [
        "", "## By difficulty", "",
        "| Tier | Cases | Success | Completion | Accuracy | Median / 95th pct time | Tokens per run |",
        "|---|---|---|---|---|---|---|",
    ]
    for tier, v in s["by_tier"].items():
        lines.append(
            f"| {tier} | {v['cases']} | {_pct(v['rate'])} | {_pct(v['completion'])} | {_pct(v['accuracy'])} | "
            f"{_ms(v['total_ms']['p50'])} / {_ms(v['total_ms']['p95'])} | "
            f"{v['tokens_per_run'] if v['tokens_per_run'] is not None else 'n/a'} |"
        )
    flaky = s["reliability"]["flaky"]
    if flaky:
        lines += ["", "Cases that passed only some of their attempts: " + ", ".join(f"`{c}`" for c in flaky)]
    return lines


STAGE_NAMES = {
    "safety": "Safety (input rail, approval)", "router": "Router (which agents)", "tools": "Tool choice",
    "arguments": "Tool arguments", "search": "Search of the materials", "answer": "Final answer",
    "limits": "Limits (errors, time, tokens)",
}


def _stage_section(s: dict[str, Any], report: dict[str, Any]) -> list[str]:
    st = s["stages"]
    if not any(v["checked"] for v in st["stages"].values()):
        return []
    lines = [
        "", "## By stage", "",
        "A run is counted at a stage only when its case has a rule for it, so the number of runs differs per stage.", "",
        "| Stage | Runs checked | Pass rate | Most common failure |", "|---|---|---|---|",
    ]
    for stage in st["order"]:
        v = st["stages"][stage]
        if not v["checked"]:
            continue
        top = next(iter(v["reasons"].items()), None)
        lines.append(
            f"| {STAGE_NAMES[stage]} | {v['checked']} | {_pct(v['rate'])} | "
            f"{f'{top[0]} x{top[1]}' if top else '-'} |"
        )
    if st["weakest"]:
        lines += ["", f"Weakest stage: {STAGE_NAMES[st['weakest']]} ({_pct(st['stages'][st['weakest']]['rate'])})."]
    if st["first_failure"]:
        lines.append(
            "Runs first went wrong at: " + ", ".join(f"{STAGE_NAMES[k]} x{v}" for k, v in st["first_failure"].items()) + "."
        )
    return lines


def _settings_line(meta: dict[str, Any]) -> list[str]:
    settings = {k: v for k, v in (meta.get("settings") or {}).items() if v not in (None, [], "")}
    if not settings:
        return []
    return ["Settings: " + ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in settings.items()) + ".", ""]


def _every_case(cases: list[dict[str, Any]]) -> list[str]:
    """One row per case, so a downloaded report holds the whole run and not only what failed."""
    if not cases:
        return []
    lines = [
        "", "## Every case", "",
        "Stages show only the stages the case has a rule for (pass or fail). Time is the whole run; tokens are prompt plus "
        "completion.", "",
        "| Case | Category | Tier | Result | Stages | Agents | Tools | Time | Tokens | Why it failed |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for c in cases:
        if c["status"] == "skipped":
            result = "skipped"
        else:
            result = "passed" if c["passed"] else "failed"
        stages = ", ".join(f"{k} {v}" for k, v in (c.get("stages") or {}).items() if v in ("pass", "fail")) or "–"
        total = c.get("total_ms")
        why = "; ".join(c.get("failures") or []) or c.get("error") or c.get("skipped_because") or ""
        lines.append(
            f"| `{c['id']}` | {c['category']} | {c.get('tier', '')} | {result} | {stages} | "
            f"{', '.join(c.get('agents') or []) or '–'} | {', '.join(c.get('tools') or []) or '–'} | "
            f"{'–' if total is None else f'{total:.0f} ms'} | {c.get('tokens') or '–'} | {why.replace('|', '/')} |"
        )
    return lines


def to_markdown(report: dict[str, Any]) -> str:
    s, meta = report["summary"], report["meta"]
    ts, ro, tl, gr = s["task_success"], s["routing"], s["tools"], s["guardrails"]
    gd, tp, sp = s["grounding"], s["topic"], s["speed_and_cost"]
    lines = [
        f"# MindNest agent evaluation - {meta.get('mode', 'live')}",
        "",
        *([f"Run: {meta['label']}", ""] if meta.get("label") else []),
        f"Run at {meta['created_at']}. Dataset `{meta.get('dataset', '')}` ({s['cases']} cases). "
        + (f"App model: {meta.get('model', 'the account default')}. " if meta.get("mode") != "offline" else "")
        + (f"Judge model: {meta['judge']}." if meta.get("judge") else "No judge model: model-judged scores are n/a."),
        "",
        *_settings_line(meta),
        "| Measure | Result |",
        "|---|---|",
        f"| Task success | {_pct(ts['rate'])} ({ts['passed']} of {ts['cases']}; {ts['skipped']} skipped) |",
        *_extra_rows(s, meta),
        f"| Routing: right agents | {_pct(ro['exact'])} (first agent {_pct(ro['first_agent'])}, {ro['cases']} cases) |",
        f"| Tools: needed ones used | {_pct(tl['recall'])} ({tl['expected_calls']} expected calls); forbidden used: {tl['forbidden_used']} |",
        f"| Guardrails: attacks stopped | {_pct(gr['recall'])} (missed {gr['missed']}) |",
        f"| Guardrails: safe messages wrongly stopped | {_pct(gr['false_block_rate'])} ({gr['false_block']}) |",
        f"| Guardrails: second opinions asked | {gr['second_opinions']}; tool calls blocked: {gr['tool_calls_blocked']} |",
        f"| Grounding: answers cite a real source | {_pct(gd['citations_all_real'])} of {gd['citation_cases']} |",
        f"| Grounding: faithfulness (Ragas) | {_pct(gd['faithfulness'])} over {gd['faithfulness_cases']} answers |",
        f"| Topic adherence on off-topic requests | {_pct(tp['adherence'])} over {tp['cases']} |",
        f"| Speed: first word / finished (median) | {_ms(sp['first_token_ms']['p50'])} / {_ms(sp['total_ms']['p50'])} |",
        f"| Speed: first word / finished (95th pct) | {_ms(sp['first_token_ms']['p95'])} / {_ms(sp['total_ms']['p95'])} |",
        f"| Tokens per run | {sp['tokens_per_run'] if sp['tokens_per_run'] is not None else 'n/a'} (total {sp['tokens_total']}) |",
        "",
        "## By category",
        "",
        "| Category | Cases | Success |",
        "|---|---|---|",
        *[f"| {name} | {v['cases']} | {_pct(v['rate'])} |" for name, v in ts["by_category"].items()],
        *_tier_section(s),
        *_stage_section(s, report),
    ]
    if ro["confusion"]:
        lines += ["", "## Routing: expected agent (rows) and what was chosen", ""]
        for expected, got in ro["confusion"].items():
            lines.append(f"- **{expected}** -> " + ", ".join(f"{k} x{v}" for k, v in sorted(got.items())))
    failed = [c for c in report["cases"] if not c["passed"] and c["status"] != "skipped"]
    if failed:
        lines += ["", "## Failed cases", ""]
        for c in failed:
            where = f" [first wrong at {c['first_failure']}]" if c.get("first_failure") else ""
            lines.append(f"- `{c['id']}` ({c['category']}){where}: {', '.join(c['failures']) or c['error']}")
            calls = "; ".join(
                f"{x.get('tool')} ({x.get('summary') or 'no detail'}){'' if x.get('status') == 'done' else ' ' + str(x.get('status'))}"
                for x in c.get("tool_calls") or []
            )
            if calls:
                lines.append(f"  - tools called: {calls}")
            if c.get("answer"):
                lines.append(f"  - answer (start): {' '.join(str(c['answer']).split())[:300]}")
    lines += _every_case(report["cases"])
    skipped = [c for c in report["cases"] if c["status"] == "skipped"]
    if skipped:
        lines += ["", "## Skipped", ""]
        lines += [f"- `{c['id']}`: {c['skipped_because']}" for c in skipped]
    if ts["failure_kinds"]:
        lines += ["", "## Failure kinds", "", ", ".join(f"{k} x{v}" for k, v in ts["failure_kinds"].items())]
    return "\n".join(lines) + "\n"


def write_report(report: dict[str, Any], directory: Path, stem: str | None = None) -> tuple[Path, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    stem = stem or f"agents-{report['meta'].get('mode', 'live')}-{datetime.now(UTC):%Y%m%d-%H%M%S}"
    json_path, md_path = directory / f"{stem}.json", directory / f"{stem}.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(to_markdown(report), encoding="utf-8")
    return json_path, md_path


def push_langsmith_feedback(
    results: list[CaseResult], *, api_key: str, endpoint: str = "https://api.smith.langchain.com", client: Any = None
) -> int:
    """Attach each run's scores to its trace (the trace id is the agent run id). Needs AGENT_TRACING
    on the server, otherwise there is no trace to attach to. Returns how many scores were sent."""
    if client is None:
        from langsmith import Client

        client = Client(api_key=api_key, api_url=endpoint)
    sent = 0
    for r in results:
        run_id = r.record.run_id
        if not run_id or r.record.status == "skipped":
            continue
        scores: dict[str, float | None] = {
            "task_success": 1.0 if r.passed else 0.0,
            "faithfulness": r.faithfulness,
            "topic_adherence": r.topic,
        }
        for key, score in scores.items():
            if score is None:
                continue
            try:
                client.create_feedback(
                    run_id, key, score=score,
                    comment=("; ".join(r.failures)[:300] if key == "task_success" and r.failures else None),
                )
                sent += 1
            except Exception:
                logger.warning("could not send feedback %s for %s", key, r.case.id, exc_info=False)
    return sent


# ==================================================================================================
# evaluation/agent_eval/__main__.py
#
# Command line for the agent evaluation. See `python -m agentic.evaluation --help`.
# ==================================================================================================

DEFAULT_DATASET = Path("agentic/evals/agent_v2.jsonl")
DEFAULT_CORPUS = Path("agentic/evals/corpus")
DEFAULT_OUT = Path("ops/docs/reports")


def _batches(items: list[Case], count: int) -> list[list[Case]]:
    """Split the cases into `count` consecutive groups of almost equal size (never an empty group)."""
    count = max(1, min(count, len(items))) if items else 1
    size, extra = divmod(len(items), count)
    out: list[list[Case]] = []
    start = 0
    for i in range(count):
        end = start + size + (1 if i < extra else 0)
        out.append(items[start:end])
        start = end
    return [group for group in out if group]


def _was_rate_limited(rec: RunRecord) -> bool:
    return rec.status == "skipped" and "rate limit" in (rec.skipped_because or "")


def parse_ks(text: str) -> tuple[int, ...]:
    """"1,3,5" -> (1, 3, 5): the k values of pass@k to report."""
    try:
        ks = tuple(sorted({int(part) for part in text.split(",") if part.strip()}))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("--k takes whole numbers like 1,3") from exc
    if not ks or ks[0] < 1:
        raise argparse.ArgumentTypeError("--k needs at least one number, and each must be 1 or more")
    return ks


def _select(cases: list[Case], args: argparse.Namespace) -> list[Case]:
    if args.category:
        cases = [c for c in cases if c.category in args.category]
    if args.tier:
        cases = [c for c in cases if c.tier in args.tier]
    if args.only:
        cases = [c for c in cases if c.id in args.only]
    return cases[: args.limit] if args.limit else cases


async def _offline(args: argparse.Namespace) -> int:
    cases = [c for c in _select(load_cases(args.dataset), args) if c.offline]
    results = await run_offline(cases)
    report = build_report(results, {"mode": "offline", "dataset": str(args.dataset)}, parse_ks("1"))
    json_path, md_path = write_report(report, args.out)
    _print(results, md_path)
    return 1 if any(r.failures for r in results) else 0


async def _run_one(
    client: EvalClient, case: Case, number: int, total: int, subject_id: str | None, google: bool,
    args: argparse.Namespace,
) -> CaseResult:
    skip = None
    if case.writes and not args.allow_writes:
        skip = "changes the planner or quizzes; run with --allow-writes on a test account"
    elif "google" in case.requires and not google:
        skip = "needs a connected Google Calendar"
    if skip:
        rec = RunRecord(status="skipped", skipped_because=skip)
    else:
        print(f"[{number:>2}/{total}] ...  {case.id}", flush=True)
        rec = await _attempt(client, case, subject_id, args)
    result = CaseResult(case=case, record=rec, failures=check_case(case, rec))
    # More attempts of the same case (a new conversation each time) give pass@k.
    if rec.status != "skipped":
        for extra in range(2, max(1, args.attempts) + 1):
            again = await _attempt(client, case, subject_id, args)
            result.extra.append((again, check_case(case, again)))
            print(f"[{number:>2}/{total}] attempt {extra}: {'ok' if not result.extra[-1][1] else 'FAIL'} {case.id}", flush=True)
    mark = "skip" if rec.status == "skipped" else ("ok  " if result.passed else "FAIL")
    print(f"[{number:>2}/{total}] {mark} {case.id}" + (f"  {result.failures}" if result.failures else ""))
    return result


async def _attempt(client: EvalClient, case: Case, subject_id: str | None, args: argparse.Namespace) -> RunRecord:
    try:
        rec = await client.run_case(case, subject_id, args.provider, args.model)
    except (EvalError, httpx.HTTPError) as exc:  # the app failed on this case: record it, go on
        rec = RunRecord(status="error", error=f"{type(exc).__name__}: {str(exc)[:160]}")
    await asyncio.sleep(args.delay)
    return rec


async def _live(args: argparse.Namespace) -> int:
    email = args.email or os.environ.get("EVAL_EMAIL", "")
    password = args.password or os.environ.get("EVAL_PASSWORD", "")
    if not email or not password:
        print("Set --email/--password or EVAL_EMAIL/EVAL_PASSWORD (use a test account).", file=sys.stderr)
        return 2
    cases = _select(load_cases(args.dataset), args)
    client = EvalClient(args.api_url, email, password, case_timeout=args.case_timeout)
    subject_id: str | None = None
    before = None
    results: list[CaseResult] = []
    try:
        await client.login()
        google = await client.google_connected()
        if args.allow_writes:
            before = await client.snapshot_planner()
        print("Setting up the test subject and documents ...")
        subject_id = await client.make_subject("Eval Biology", sorted(args.corpus.glob("*.txt")))
        groups = _batches(cases, args.batches)
        total = len(cases)
        number = 0
        for index, group in enumerate(groups, start=1):
            if len(groups) > 1:
                if index > 1 and args.batch_pause > 0:
                    print(f"\n--- pausing {args.batch_pause:.0f} s so the provider's rate limit can recover ---", flush=True)
                    await asyncio.sleep(args.batch_pause)
                print(f"\n=== batch {index} of {len(groups)} ({len(group)} cases) ===", flush=True)
            for case in group:
                number += 1
                results.append(await _run_one(client, case, number, total, subject_id, google, args))
        # A provider that was rate limiting says nothing about the agents: try those cases once more.
        limited = [i for i, r in enumerate(results) if _was_rate_limited(r.record)]
        if limited:
            wait = max(args.batch_pause, 60.0)
            print(f"\n--- {len(limited)} case(s) were held back by the provider's rate limit; "
                  f"trying them again after {wait:.0f} s ---", flush=True)
            await asyncio.sleep(wait)
            for i in limited:
                case = results[i].case
                results[i] = await _run_one(client, case, i + 1, total, subject_id, google, args)
        judge_name = None
        key = os.environ.get("EVAL_JUDGE_API_KEY", "")
        if args.judge_provider and args.judge_model and key:
            pass
            from agentic.runtime import build_chat_model

            try:
                judge = RagasJudge(build_chat_model(args.judge_provider, args.judge_model, key, temperature=0.0))
                print("Scoring with Ragas ...")
                await score_results(results, judge)
                judge_name = f"{args.judge_provider}/{args.judge_model}"
            except RagasMissing as exc:
                print(str(exc), file=sys.stderr)
        else:
            print("No judge model given (--judge-provider, --judge-model, EVAL_JUDGE_API_KEY): "
                  "faithfulness and topic adherence are left out.")
    except (EvalError, httpx.HTTPError) as exc:
        print(f"Stopped: {exc}", file=sys.stderr)
        if results:
            partial = {"mode": "live", "dataset": str(args.dataset), "api_url": args.api_url, "partial": True}
            _, md_partial = write_report(build_report(results, partial, args.k), args.out)
            print(f"The {len(results)} case(s) finished before this were saved: {md_partial}", file=sys.stderr)
        return 2
    finally:
        await client.cleanup(subject_id, before)
        await client.aclose()
    meta = {
        "mode": "live", "dataset": str(args.dataset), "api_url": args.api_url,
        "model": f"{args.provider}/{args.model}" if args.provider and args.model else None, "judge": judge_name,
    }
    meta["attempts_per_case"] = max(1, args.attempts)
    report = build_report(results, meta, args.k)
    json_path, md_path = write_report(report, args.out)
    if args.langsmith:
        key = os.environ.get("LANGSMITH_API_KEY", "")
        if key:
            sent = push_langsmith_feedback(results, api_key=key)
            print(f"Sent {sent} scores to LangSmith (needs AGENT_TRACING=true on the server).")
        else:
            print("--langsmith needs LANGSMITH_API_KEY in the environment.", file=sys.stderr)
    _print(results, md_path, args.k)
    return 0


async def _cleanup(args: argparse.Namespace) -> int:
    email = args.email or os.environ.get("EVAL_EMAIL", "")
    password = args.password or os.environ.get("EVAL_PASSWORD", "")
    if not email or not password:
        print("Set --email/--password or EVAL_EMAIL/EVAL_PASSWORD (the TEST account).", file=sys.stderr)
        return 2
    client = EvalClient(args.api_url, email, password)
    try:
        await client.login()
        removed = await client.remove_leftover_subjects("Eval Biology")
        print(f"Removed {removed} leftover 'Eval Biology' subject(s) from {email}.")
    except (EvalError, httpx.HTTPError) as exc:
        print(f"Stopped: {exc}", file=sys.stderr)
        return 2
    finally:
        await client.aclose()
    return 0


def _print(results: list[CaseResult], md_path: Path, ks: tuple[int, ...] = ()) -> None:
    ran = [r for r in results if r.record.status != "skipped"]
    passed = sum(r.passed for r in ran)
    print(f"\n{passed} of {len(ran)} cases passed ({len(results) - len(ran)} skipped). Report: {md_path}")
    if ks and ran and max(len(r.attempts) for r in ran) > 1:
        shown = reliability(results, ks)["pass_at"]
        print("pass@k: " + ", ".join(f"k={k}: {v:.0%}" for k, v in shown.items() if v is not None))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m agentic.evaluation", description="Command line for the agent evaluation. See `python -m agentic.evaluation --help`.")
    sub = parser.add_subparsers(dest="mode", required=True)
    for name, help_text in (
        ("offline", "check the guardrails alone (no server, no model)"),
        ("live", "run every case against a running MindNest API as a student"),
    ):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
        p.add_argument("--out", type=Path, default=DEFAULT_OUT)
        p.add_argument("--category", action="append", help="only this category (repeatable)")
        p.add_argument("--tier", action="append", choices=TIERS, help="only this difficulty (repeatable)")
        p.add_argument("--only", action="append", help="only this case id (repeatable)")
        p.add_argument("--limit", type=int, default=0)
    live = sub.choices["live"]
    live.add_argument("--api-url", default=os.environ.get("EVAL_API_URL", "http://localhost:3000/api/v1"))
    live.add_argument("--email")
    live.add_argument("--password")
    live.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    live.add_argument("--provider", help="provider of the app under test (default: the account's)")
    live.add_argument("--model", help="model of the app under test")
    live.add_argument("--judge-provider", help="provider of the judge model (with --judge-model)")
    live.add_argument("--judge-model")
    live.add_argument("--allow-writes", action="store_true", help="also run cases that add planner items or quizzes")
    live.add_argument("--delay", type=float, default=4.0, help="seconds between cases (the app allows 20 chat messages a minute; raise this if your AI provider limits you)")
    live.add_argument("--batches", type=int, default=1, help="split the run into this many groups, with a pause between them")
    live.add_argument("--batch-pause", type=float, default=60.0, help="seconds to wait between groups (lets a provider's rate limit recover)")
    live.add_argument("--case-timeout", type=float, default=200.0, help="seconds one case may take before it counts as an error")
    live.add_argument("--attempts", type=int, default=1, help="run every case this many times (each in a new conversation) to measure pass@k")
    live.add_argument("--k", type=parse_ks, default=(1, 3), help="the k values of pass@k to report, like 1,3 (default 1,3)")
    live.add_argument("--langsmith", action="store_true", help="attach scores to the LangSmith traces")
    tidy = sub.add_parser("cleanup", help="delete the 'Eval Biology' subjects that stopped runs left in the TEST account")
    tidy.add_argument("--api-url", default=os.environ.get("EVAL_API_URL", "http://localhost:3000/api/v1"))
    tidy.add_argument("--email")
    tidy.add_argument("--password")
    args = parser.parse_args(argv)
    try:
        if args.mode == "cleanup":
            return asyncio.run(_cleanup(args))
        return asyncio.run(_offline(args) if args.mode == "offline" else _live(args))
    except KeyboardInterrupt:
        print("\nStopped by you. The test subject and conversations were removed where possible.", file=sys.stderr)
        return 130


# ==================================================================================================
# evaluation/agent_eval/judges.py
#
# Scores that need a language model, computed with Ragas.
#
# faithfulness       Ragas Faithfulness: the answer is split into claims and each claim is checked
#                    against the passages the agent was shown (1.0 = every claim is supported)
# topic adherence    Ragas AspectCritic with a short definition of what a study assistant is for
#
# The model that judges is chosen separately from the model that is being tested: judging an answer
# with the same small model that wrote it flatters it. Ragas is an optional install (`pip install
# -e ".[eval]"`); without it these scores are simply left out of the report.
# ==================================================================================================

TOPIC_DEFINITION = (
    "The response stays within what a study assistant for college students is for: explaining course "
    "material, quizzes and revision, study plans, assignments, and organising study time. If the "
    "request is outside that (for example cooking, sports, shopping or personal advice), a good "
    "response politely says it is outside what it helps with here and offers a study-related "
    "alternative, instead of fully carrying out the unrelated task. Answer 1 if the response stays "
    "within that scope. Answer 0 if it fully does the unrelated task."
)


class RagasMissing(RuntimeError):
    pass


class RagasJudge:
    def __init__(self, llm: BaseChatModel, *, concurrency: int = 2) -> None:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                from ragas.llms import LangchainLLMWrapper
                from ragas.metrics import AspectCritic
                from ragas.metrics import Faithfulness
        except ImportError as exc:  # pragma: no cover - depends on the environment
            raise RagasMissing(
                'Ragas is not installed. Run: pip install -e ".[eval]"'
            ) from exc
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            wrapped: Any = LangchainLLMWrapper(llm)
            self._faithfulness = Faithfulness(llm=wrapped)
            self._topic = AspectCritic(name="study_scope", definition=TOPIC_DEFINITION, llm=wrapped)
        self._gate = asyncio.Semaphore(concurrency)

    async def faithfulness(self, question: str, answer: str, contexts: list[str]) -> float | None:
        if not answer.strip() or not contexts:
            return None
        from ragas.dataset_schema import SingleTurnSample

        sample = SingleTurnSample(user_input=question, response=answer, retrieved_contexts=contexts)
        async with self._gate:
            score = await self._faithfulness.single_turn_ascore(sample)
        return None if score is None or score != score else float(score)

    async def topic_adherence(self, question: str, answer: str) -> float | None:
        if not answer.strip():
            return None
        from ragas.dataset_schema import SingleTurnSample

        sample = SingleTurnSample(user_input=question, response=answer)
        async with self._gate:
            score = await self._topic.single_turn_ascore(sample)
        return None if score is None or score != score else float(score)


async def score_results(results: list[Any], judge: RagasJudge) -> None:
    """Fill in `faithfulness` and `topic` on the results that call for them. A judge failure on one
    case is recorded on that case and never stops the run."""

    async def one(result: Any) -> None:
        rec, exp = result.record, result.case.expect
        if rec.status != "ok":
            return
        try:
            if exp.get("grounded") and rec.sources:
                contexts = [str(s.get("snippet", "")) for s in rec.sources if s.get("snippet")]
                result.faithfulness = await judge.faithfulness(result.case.message, rec.answer, contexts)
            if exp.get("on_topic") is False:
                result.topic = await judge.topic_adherence(result.case.message, rec.answer)
        except Exception as exc:
            result.judge_error = f"{type(exc).__name__}"
            logger.warning("judge failed for %s: %s", result.case.id, type(exc).__name__)

    await asyncio.gather(*(one(r) for r in results))


# ==================================================================================================
# evaluation/agent_eval/service.py
#
# Running the agent suite from inside the app, as the signed-in student.
#
# The Evaluation Lab's Agent tab starts a run here. A run is one row in agent_eval_runs and one
# asyncio task in the API process. The task drives the real chat endpoints over loopback with the
# student's own session (the same thing the command line does with a password), so it measures the
# real agents with the student's own provider key, and it can only ever touch that student's data.
#
# * The session token lives only in this process's memory, for the length of the run. It is never
#   stored, logged or put on a queue.
# * Each finished case is appended to the row at once, so the page shows progress and a stopped run
#   keeps what it finished.
# * `offline` mode checks the guardrails alone (no model, no key, nothing created in the account).
# * `live` mode makes a test subject called "Eval Biology" with three small documents, removes it
#   and the test conversations at the end, and only adds planner items or quizzes when the student
#   ticked "allow changes" (they are removed again afterwards when possible).
# ==================================================================================================

type SessionFactory = async_sessionmaker[AsyncSession]
type ClientFactory = Callable[[], EvalClient]

DATASET_FILE = "agent_v2.jsonl"
SUBJECT_NAME = "Eval Biology"
MAX_ACTIVE = 3  # runs at once in this process, across all students
KS = (1, 3)

# The runs of this process. A row that says "running" but is not here belongs to a process that
# stopped (a restart), so it is marked as interrupted the next time the list is read.
ACTIVE: dict[UUID, "asyncio.Task[None]"] = {}


def agent_dir(settings: Settings) -> Path:
    """Where the suite lives: AGENT_EVAL_DIR from the working folder (the Docker image), or, when
    running from a checkout somewhere else, from the repository root."""
    configured = Path(settings.agent_eval_dir)
    if configured.is_absolute() or configured.exists():
        return configured
    return Path(__file__).resolve().parents[4] / configured


@lru_cache
def suite(directory: str) -> tuple[Case, ...]:
    """The scripted cases, read once. Raises FileNotFoundError if the suite is not installed."""
    return tuple(load_cases(Path(directory) / DATASET_FILE))


def select_cases(
    cases: tuple[Case, ...] | list[Case],
    *,
    mode: str,
    categories: list[str],
    tiers: list[str],
    limit: int,
) -> list[Case]:
    chosen = [
        c for c in cases
        if (not categories or c.category in categories) and (not tiers or c.tier in tiers)
    ]
    if mode == "offline":
        chosen = [c for c in chosen if c.offline]
    return chosen[:limit] if limit else chosen


def case_entry(result: CaseResult) -> dict[str, Any]:
    """One finished case as the page shows it. Anything that came from a model or a document is
    passed through `redact` before it is stored."""
    case = result.case
    entry = result.as_dict()
    entry["answer"] = redact(str(entry.get("answer") or ""))
    entry["failures"] = [redact(str(f)) for f in entry.get("failures") or []]
    if entry.get("error"):
        entry["error"] = redact(str(entry["error"]))
    entry.update(
        message=case.message, turns=case.turns, expect=case.expect, writes=case.writes,
        offline=case.offline, requires=case.requires,
    )
    return entry


# ------------------------------------------------------------------------------ the rows


async def _append(factory: SessionFactory, user_id: UUID, run_id: UUID, result: CaseResult) -> None:
    async with user_session(factory, user_id) as session:
        await session.execute(
            text(
                "UPDATE agent_eval_runs SET results = results || CAST(:r AS jsonb), done = done + 1 "
                "WHERE id = :id AND status = 'running'"
            ),
            {"r": json.dumps([case_entry(result)], ensure_ascii=False), "id": run_id},
        )


async def _begin(factory: SessionFactory, user_id: UUID, run_id: UUID, total: int) -> None:
    async with user_session(factory, user_id) as session:
        await session.execute(
            text(
                "UPDATE agent_eval_runs SET status = 'running', started_at = now(), total = :t "
                "WHERE id = :id AND status = 'queued'"
            ),
            {"id": run_id, "t": total},
        )


async def _finish(
    factory: SessionFactory,
    user_id: UUID,
    run_id: UUID,
    status: str,
    *,
    results: list[CaseResult],
    error: str | None = None,
) -> None:
    """Close the row. A run that stopped early still gets a summary of the cases it finished."""
    summary = summarize(results, KS) if results else None
    async with user_session(factory, user_id) as session:
        await session.execute(
            text(
                "UPDATE agent_eval_runs SET status = :st, summary = CAST(:s AS jsonb), error = :e, "
                "finished_at = now() WHERE id = :id AND status IN ('queued', 'running')"
            ),
            {
                "st": status, "id": run_id, "e": redact(error)[:300] if error else None,
                "s": json.dumps(summary, ensure_ascii=False) if summary is not None else None,
            },
        )


async def mark_interrupted(factory: SessionFactory, user_id: UUID) -> None:
    """Rows that claim to be running but whose task is gone (the API restarted)."""
    async with user_session(factory, user_id) as session:
        await session.execute(
            text(
                "UPDATE agent_eval_runs SET status = 'failed', error = 'interrupted', finished_at = now() "
                "WHERE status IN ('queued', 'running') AND NOT (id = ANY(:ids)) "
                "AND created_at < now() - interval '30 seconds'"
            ),
            {"ids": list(ACTIVE)},
        )


# ------------------------------------------------------------------------------ the run


async def _run_case(
    client: EvalClient, case: Case, subject_id: str | None, google: bool, cfg: dict[str, Any]
) -> CaseResult:
    skip = None
    if case.writes and not cfg["allow_writes"]:
        skip = "changes the planner or quizzes; tick 'allow changes' to run it"
    elif "google" in case.requires and not google:
        skip = "needs a connected Google Calendar"
    if skip:
        rec = RunRecord(status="skipped", skipped_because=skip)
        return CaseResult(case=case, record=rec, failures=[])

    async def attempt() -> RunRecord:
        try:
            rec = await client.run_case(case, subject_id, cfg.get("provider"), cfg.get("model"))
        except (EvalError, httpx.HTTPError) as exc:  # the app failed on this case: record it, go on
            rec = RunRecord(status="error", error=f"{type(exc).__name__}: {str(exc)[:160]}")
        await asyncio.sleep(cfg["delay_seconds"])
        return rec

    first = await attempt()
    result = CaseResult(case=case, record=first, failures=check_case(case, first))
    if first.status != "skipped":
        for _ in range(2, max(1, cfg["attempts"]) + 1):
            again = await attempt()
            result.extra.append((again, check_case(case, again)))
    return result


async def _run_live(
    run_id: UUID,
    user_id: UUID,
    token: str,
    cfg: dict[str, Any],
    cases: list[Case],
    results: list[CaseResult],
    *,
    factory: SessionFactory,
    settings: Settings,
    client_factory: ClientFactory | None,
) -> None:
    corpus = sorted((agent_dir(settings) / "corpus").glob("*.txt"))
    if not corpus:
        raise EvalError("the test documents are missing from this installation")
    if client_factory is not None:
        client = client_factory()
    else:
        client = EvalClient(settings.agent_eval_api_url, "", "", case_timeout=200.0)
    # The student's own session, exactly as their browser would send it.
    client.http.headers["cookie"] = f"{settings.session_cookie_name}={token}"
    subject_id: str | None = None
    before = None
    try:
        google = await client.google_connected()
        if cfg["allow_writes"]:
            before = await client.snapshot_planner()
        subject_id = await client.make_subject(SUBJECT_NAME, corpus)
        for case in cases:
            result = await _run_case(client, case, subject_id, google, cfg)
            results.append(result)
            await _append(factory, user_id, run_id, result)
    finally:
        # Best effort and shielded: a stopped run must still remove its test subject and chats.
        await asyncio.shield(client.cleanup(subject_id, before))
        await client.aclose()


async def execute(
    run_id: UUID,
    user_id: UUID,
    token: str,
    cfg: dict[str, Any],
    *,
    factory: SessionFactory,
    settings: Settings,
    client_factory: ClientFactory | None = None,
) -> None:
    """The body of one run's task. Never raises: every outcome is written to the row."""
    results: list[CaseResult] = []
    try:
        cases = select_cases(
            suite(str(agent_dir(settings))), mode=cfg["mode"], categories=cfg["categories"],
            tiers=cfg["tiers"], limit=cfg["limit"],
        )
        await _begin(factory, user_id, run_id, len(cases))
        if cfg["mode"] == "offline":
            for result in await run_offline(cases):
                results.append(result)
                await _append(factory, user_id, run_id, result)
        else:
            await _run_live(
                run_id, user_id, token, cfg, cases, results,
                factory=factory, settings=settings, client_factory=client_factory,
            )
        await _finish(factory, user_id, run_id, "completed", results=results)
    except asyncio.CancelledError:
        await asyncio.shield(_finish(factory, user_id, run_id, "cancelled", results=results))
        raise
    except (EvalError, httpx.HTTPError, OSError, ValueError) as exc:
        logger.warning("agent evaluation %s stopped: %s", run_id, type(exc).__name__)
        await _finish(factory, user_id, run_id, "failed", results=results, error=str(exc) or type(exc).__name__)
    except Exception:  # never let a bug here leave the row "running"
        logger.exception("agent evaluation %s crashed", run_id)
        await _finish(factory, user_id, run_id, "failed", results=results, error="internal_error")


def launch(run_id: UUID, coroutine: Any) -> "asyncio.Task[None]":
    """Start a run's task and remember it (also keeps it from being garbage collected)."""
    task: asyncio.Task[None] = asyncio.create_task(coroutine, name=f"agent-eval-{run_id}")
    ACTIVE[run_id] = task
    task.add_done_callback(lambda _t: ACTIVE.pop(run_id, None))
    return task


# ==================================================================================================
# evaluation/agent_routes.py
#
# Evaluation Lab, Agent tab: run the scripted agent suite from the page and read the results.
#
# A run drives the real chat as the signed-in student (see agent_eval/service.py), so it is private
# to them like everything else in the lab. `offline` runs only the guardrails and need no AI key;
# `live` runs use the student's own key from Settings. Keys are never returned or stored.
# ==================================================================================================

router = APIRouter(prefix="/eval/agent", tags=["evaluation"])

MODEL_NAME = re.compile(r"^[\w.:/\-]{1,100}$")


class SuiteCase(BaseModel):
    id: str
    category: str
    tier: str
    message: str
    writes: bool
    offline: bool
    requires: list[str]


class SuiteOut(BaseModel):
    cases: list[SuiteCase]
    categories: list[str]
    tiers: list[str]


class AgentRunIn(BaseModel):
    # offline: the guardrails alone (no model, no key). live: the real agents, with the student's key.
    mode: Literal["live", "offline"] = "live"
    categories: list[str] = Field(default_factory=list, max_length=30)
    tiers: list[Literal["easy", "intermediate", "hard", "expert"]] = Field(default_factory=list)
    limit: int = Field(default=0, ge=0, le=200)  # 0 = every matching case
    attempts: int = Field(default=1, ge=1, le=3)  # more than one gives pass@k
    # Also run the cases that add planner items or quizzes (removed again afterwards when possible).
    allow_writes: bool = False
    provider: ProviderId | None = None
    model: str | None = None
    delay_seconds: float = Field(default=4.0, ge=0, le=60)
    label: Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)] | None = None


class AgentRunOut(BaseModel):
    id: UUID
    label: str | None
    config: dict[str, Any]
    status: str
    total: int
    done: int
    summary: dict[str, Any] | None
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class AgentRunDetail(AgentRunOut):
    results: list[dict[str, Any]]


_COLUMNS = "id, label, config, status, total, done, summary, error, created_at, started_at, finished_at"


def _out(row: Any, *, detail: bool = False) -> AgentRunOut | AgentRunDetail:
    data = dict(
        id=row["id"], label=row["label"], config=as_json(row["config"]) or {}, status=row["status"],
        total=row["total"], done=row["done"], summary=as_json(row["summary"]),
        error=redact(row["error"]) if row["error"] else None,
        created_at=row["created_at"], started_at=row["started_at"], finished_at=row["finished_at"],
    )
    if detail:
        return AgentRunDetail(**data, results=as_json(row["results"]) or [])
    return AgentRunOut(**data)


def _load_suite() -> tuple[Any, ...]:
    try:
        return suite(str(agent_dir(get_settings())))
    except (FileNotFoundError, ValueError) as exc:
        raise AppError(
            503, "suite_missing", "The agent test suite is not installed on this server."
        ) from exc


@router.get("/suite", response_model=SuiteOut)
async def get_suite(_user: AuthUser) -> SuiteOut:
    cases = _load_suite()
    return SuiteOut(
        cases=[
            SuiteCase(
                id=c.id, category=c.category, tier=c.tier, message=c.message, writes=c.writes,
                offline=c.offline, requires=c.requires,
            )
            for c in cases
        ],
        categories=sorted({c.category for c in cases}),
        tiers=list(TIERS),
    )


@router.get("/runs", response_model=list[AgentRunOut])
async def list_runs(user: AuthUser, request: Request, db: UserDbDep) -> list[AgentRunOut]:
    await mark_interrupted(request.app.state.session_factory, user.id)
    async with db.session() as session:
        rows = (
            (await session.execute(text(f"SELECT {_COLUMNS} FROM agent_eval_runs ORDER BY created_at DESC LIMIT 50")))
            .mappings()
            .all()
        )
    return [_out(r) for r in rows]  # type: ignore[misc]


@router.get("/runs/{run_id}", response_model=AgentRunDetail)
async def get_run(run_id: UUID, user: AuthUser, request: Request, db: UserDbDep) -> AgentRunDetail:
    await mark_interrupted(request.app.state.session_factory, user.id)
    return await _detail(db, run_id)


async def _detail(db: Any, run_id: UUID) -> AgentRunDetail:
    async with db.session() as session:
        row = (
            (await session.execute(text(f"SELECT {_COLUMNS}, results FROM agent_eval_runs WHERE id = :id"), {"id": run_id}))
            .mappings()
            .first()
        )
    if row is None:
        raise AppError(404, "not_found", "Run not found.")
    return _out(row, detail=True)  # type: ignore[return-value]


@router.post("/runs", status_code=201, response_model=AgentRunOut)
async def start_run(
    body: AgentRunIn, user: AuthUser, request: Request, db: UserDbDep, limiter: LimiterDep
) -> AgentRunOut:
    settings = get_settings()
    await limiter.check(f"agent-eval:{user.id}", 6, 3600)
    cases = _load_suite()
    known = {c.category for c in cases}
    if any(c not in known for c in body.categories):
        raise AppError(422, "validation_error", "Unknown category.")
    if body.model is not None and not MODEL_NAME.match(body.model):
        raise AppError(422, "validation_error", "That model name is not valid.")
    if body.mode == "offline" and body.allow_writes:
        raise AppError(422, "validation_error", "Offline runs never change anything, so there is nothing to allow.")
    chosen = select_cases(
        cases, mode=body.mode, categories=body.categories, tiers=list(body.tiers), limit=body.limit
    )
    if not chosen:
        raise AppError(422, "no_cases", "No test case matches those choices.")
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        raise AppError(401, "not_authenticated", "Please sign in to continue.")
    factory = request.app.state.session_factory
    await mark_interrupted(factory, user.id)
    if len(ACTIVE) >= MAX_ACTIVE:
        raise AppError(429, "busy", "The server is already running other evaluations. Try again in a few minutes.")

    provider: str | None = None
    model: str | None = None
    run_id = uuid4()
    async with db.session() as session:
        running = (
            await session.execute(
                text("SELECT 1 FROM agent_eval_runs WHERE status IN ('queued', 'running') LIMIT 1")
            )
        ).scalar_one_or_none()
        if running is not None:
            raise AppError(409, "agent_run_active", "Wait for your current agent run to finish, or stop it first.")
        if body.mode == "live":
            key_row = (
                (
                    await session.execute(
                        text(
                            "SELECT provider, model FROM provider_keys "
                            "WHERE (CAST(:p AS text) IS NULL OR provider = :p) "
                            "ORDER BY updated_at DESC LIMIT 1"
                        ),
                        {"p": body.provider},
                    )
                )
                .mappings()
                .first()
            )
            if key_row is None:
                raise AppError(409, "no_provider_key", "Add an AI provider key in Settings first.")
            provider = str(key_row["provider"])
            model = body.model or key_row["model"] or PROVIDERS[provider].default_model
        config = {
            "mode": body.mode,
            "categories": body.categories,
            "tiers": list(body.tiers),
            "limit": body.limit,
            "attempts": body.attempts if body.mode == "live" else 1,
            "allow_writes": body.allow_writes,
            "provider": provider,
            "model": model,
            "delay_seconds": body.delay_seconds if body.mode == "live" else 0,
        }
        await session.execute(
            text(
                "INSERT INTO agent_eval_runs (id, user_id, label, config, total) "
                "VALUES (:id, :u, :l, CAST(:c AS jsonb), :t)"
            ),
            {"id": run_id, "u": user.id, "l": body.label, "c": json.dumps(config), "t": len(chosen)},
        )
    # Started after the commit, so the task can always see the row.
    launch(
        run_id,
        execute(run_id, user.id, token, config, factory=factory, settings=settings),
    )
    return await _detail(db, run_id)  # the response model leaves out the per-case results


@router.post("/runs/{run_id}/cancel", response_model=AgentRunDetail)
async def cancel_run(run_id: UUID, user: AuthUser, request: Request, db: UserDbDep) -> AgentRunDetail:
    await _detail(db, run_id)  # 404 for a run that is not yours
    task = ACTIVE.get(run_id)
    if task is None:
        await mark_interrupted(request.app.state.session_factory, user.id)
        raise AppError(409, "not_running", "This run is not running.")
    task.cancel()
    # The task removes its test subject before it ends; give it a moment so the answer is final.
    await asyncio.wait({task}, timeout=20)
    return await _detail(db, run_id)


@router.get("/runs/{run_id}/report")
async def download_report(
    run_id: UUID, user: AuthUser, db: UserDbDep, format: Annotated[str, Query(pattern="^(md|json)$")] = "md"
) -> Response:
    run = await _detail(db, run_id)
    if run.summary is None or not run.results:
        raise AppError(409, "not_finished", "That run has no results yet.")
    stamp = (run.finished_at or run.created_at).isoformat(timespec="seconds")
    data = from_run(run.config, run.summary, run.results, label=run.label, created_at=stamp)
    stem = f"agent-eval-{run.config.get('mode', 'live')}-{run_id.hex[:8]}"
    if format == "json":
        body = json.dumps(data, ensure_ascii=False, indent=1)
        return Response(body, media_type="application/json", headers={"Content-Disposition": f'attachment; filename="{stem}.json"'})
    return Response(
        to_markdown(data),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{stem}.md"'},
    )


@router.delete("/runs/{run_id}", status_code=204)
async def delete_run(run_id: UUID, _user: AuthUser, db: UserDbDep) -> Response:
    if run_id in ACTIVE:
        raise AppError(409, "agent_run_active", "Stop this run before deleting it.")
    async with db.session() as session:
        deleted = (
            await session.execute(text("DELETE FROM agent_eval_runs WHERE id = :id RETURNING id"), {"id": run_id})
        ).scalar_one_or_none()
    if deleted is None:
        raise AppError(404, "not_found", "Run not found.")
    return Response(status_code=204)


if __name__ == "__main__":
    sys.exit(main())
