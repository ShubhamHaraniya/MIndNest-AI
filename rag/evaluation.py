"""rag.evaluation: the RAG lab. Compares the three ways the app can search a student's notes.

Dense Only, Hybrid and Hybrid + Reranker are run over the same fixed questions and documents
(rag/evals) and scored on whether the passages they return hold the answer."""

import math
import re
import unicodedata
import json
import argparse
import asyncio
import os
import sys
import time
import httpx
import random
import logging
import io
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Annotated
from collections import Counter
from pathlib import Path
from uuid import UUID, uuid4
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from functools import lru_cache
from sqlalchemy import text
from datetime import datetime
from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field, StringConstraints, model_validator

from rag import retrieve as tq
from rag.retrieve import Passage, ModelClient, retrieve
from backend.core import (
    user_session,
    Settings,
    MemoryStorage,
    AppError,
    as_json,
    get_settings,
)
from rag.ingest import EmbedResult, run_ingestion
from agentic.safety import redact
from backend.deps import AuthUser, LimiterDep, ModelsDep, UserDbDep

SessionFactory = async_sessionmaker[AsyncSession]
logger = logging.getLogger("mindnest.rag.lab")


# ==================================================================================================
# Scoring. Pure functions only: no database, network or clock.
#
# Retrieval is scored against *evidence phrases* written into each question: "the answer is in a
# passage that contains this phrase". A passage counts as covering an evidence item when it contains
# the phrase after case, spacing, punctuation and soft hyphens are folded away. Because the match is
# on text and not on chunk ids, the questions keep working when the chunking settings change.
#
# Duplicates must not be rewarded: the rank-aware scores give credit only to the *first* passage that
# covers each evidence item.
# ==================================================================================================

ALTERNATIVE_SEPARATOR = "||"


def normalize_for_match(value: str) -> str:
    """Fold text so equal content compares equal. Letters, digits and combining marks (needed for
    Hindi and Gujarati) are kept; whitespace, punctuation and invisible format characters go."""
    folded = unicodedata.normalize("NFKC", value).casefold()
    return "".join(ch for ch in folded if unicodedata.category(ch)[0] not in "ZPC")


@dataclass(frozen=True)
class Evidence:
    phrase: str
    file: str | None = None


@dataclass(frozen=True)
class PassageView:
    filename: str
    text: str


def parse_evidence(raw: Any) -> list[Evidence]:
    items: list[Evidence] = []
    if not isinstance(raw, list):
        return items
    for entry in raw:
        if isinstance(entry, str):
            entry = {"phrase": entry}
        if not isinstance(entry, Mapping):
            continue
        phrase = str(entry.get("phrase") or "").strip()
        if phrase:
            file = entry.get("file")
            items.append(Evidence(phrase, str(file).strip() if file else None))
    return items


def phrase_alternatives(phrase: str) -> list[str]:
    """A fact may be written in several places. "a||b" accepts a passage that holds a or b."""
    return [n for n in (normalize_for_match(p) for p in phrase.split(ALTERNATIVE_SEPARATOR)) if n]


def _file_matches(wanted: str | None, actual: str) -> bool:
    if not wanted:
        return True
    a, b = normalize_for_match(wanted), normalize_for_match(actual)
    return bool(a) and (a in b or b in a)


def covers(passage: PassageView, evidence: Evidence) -> bool:
    if not _file_matches(evidence.file, passage.filename):
        return False
    haystack = normalize_for_match(passage.text)
    return any(needle in haystack for needle in phrase_alternatives(evidence.phrase))


def coverage(passages: Sequence[PassageView], evidence: Sequence[Evidence]) -> list[set[int]]:
    """For each passage in rank order: the indexes of the evidence items it contains."""
    return [{i for i, e in enumerate(evidence) if covers(p, e)} for p in passages]


# ---------------------------------------------------------------------------- per question


RECALL_DEPTHS = (1, 3, 5, 10)


def question_scores(
    passages: Sequence[PassageView], evidence: Sequence[Evidence], k: int | None = None
) -> dict[str, float]:
    """Recall, precision, hit, MRR and novelty-aware nDCG of the passages as they will be read.

    recall            share of the evidence items found anywhere in the passages (Recall@K);
    recall_at_1/3/5/10  the same, counting only the first 1, 3, 5 or 10 passages (a depth beyond the
                      number of passages kept simply equals Recall@K);
    precision         passages that hold evidence / K (K = passages the reader gets), so a question
                      with one evidence item cannot score above 1/K. The classic definition: a repeated
                      copy of the evidence counts again (MRR and nDCG do not count it);
    hit               1 when any passage holds evidence (Hit@K);
    hit1              1 when the very first passage holds evidence;
    mrr               1 / rank of the first passage that holds any evidence (0 when none does);
    ndcg              each evidence item earns 1 / log2(rank + 1) at the rank of the first passage that
                      holds it, divided by the best possible total for that many items. Repeats earn
                      nothing.
    """
    if not evidence:
        return {}
    flags = coverage(passages, evidence)
    first: dict[int, int] = {}
    for rank, items in enumerate(flags, start=1):
        for item in items:
            first.setdefault(item, rank)
    first_hit = next((rank for rank, items in enumerate(flags, start=1) if items), None)
    dcg = sum(1.0 / math.log2(rank + 1) for rank in first.values())
    ideal = sum(1.0 / math.log2(i + 2) for i in range(len(evidence)))
    depth = k if k else max(1, len(passages))
    relevant = sum(1 for items in flags if items)
    out = {
        "recall": len(first) / len(evidence),
        "precision": relevant / depth,
        "hit": 1.0 if relevant else 0.0,
        "hit1": 1.0 if flags and flags[0] else 0.0,
        "mrr": (1.0 / first_hit) if first_hit else 0.0,
        "ndcg": min(1.0, dcg / ideal) if ideal else 0.0,
    }
    for n in RECALL_DEPTHS:
        out[f"recall_at_{n}"] = len({item for rank, items in enumerate(flags, start=1) if rank <= n for item in items}) / len(evidence)
    return out


QUALITY_PARTS = ("recall", "mrr", "ndcg")


def quality(scores: Mapping[str, float]) -> float:
    """The headline number: the average of recall, MRR and nDCG for one question."""
    return sum(scores[k] for k in QUALITY_PARTS) / len(QUALITY_PARTS)


_WORD = re.compile(r"\w+", re.UNICODE)




def mean(values: Iterable[float]) -> float | None:
    items = list(values)
    return sum(items) / len(items) if items else None




# ==================================================================================================
# evaluation/rag_ablation/corpus.py
#
# The documents and questions the ablation lab runs on, and the check that they are sound.
#
# Both live in rag/evals/ (corpus/*.txt and questions.jsonl). A question is one JSON object per line:
#
#   {"id": "exact-01", "type": "exact", "language": "en", "question": "...",
#    "answerable": true, "reference_answer": "...",
#    "evidence": [{"phrase": "words that appear in the answering passage||or in a second wording",
#                  "file": "net_lab_manual"}],
#    "targets": ["keyword"], "tags": []}
#
# `evidence.file` is optional (a part of the file name; leave it out when any file may hold the fact).
# `targets` names the step the question was written to exercise; it is documentation, not scoring.
# An unanswerable question has `"answerable": false` and no evidence.
# ==================================================================================================

QUESTIONS_FILE = "questions.jsonl"
CORPUS_DIR = "corpus"
TYPES = (
    "factual", "paraphrase", "exact", "distractor", "multi", "needle", "unanswerable", "multilingual",
    # The harder set: look-alike versions, questions that fit two documents, answers that join passages,
    # exceptions, and questions about a topic the documents cover but whose fact they leave out.
    "version", "ambiguous", "multihop", "exception", "near_miss",
)
LANGUAGES = ("en", "hi", "gu")
DOCUMENT_SUFFIXES = (".txt", ".md")
MAX_QUESTIONS = 300


@dataclass(frozen=True)
class Question:
    id: str
    type: str
    language: str
    question: str
    answerable: bool
    reference: str | None
    evidence: tuple[Evidence, ...]
    targets: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "type": self.type, "language": self.language, "question": self.question,
            "answerable": self.answerable, "reference": self.reference,
            "targets": list(self.targets), "tags": list(self.tags),
        }


def parse_question(raw: Any) -> tuple[Question | None, str | None]:
    if not isinstance(raw, dict):
        return None, "each line must be a JSON object"
    qid = raw.get("id")
    if not isinstance(qid, str) or not qid.strip():
        return None, '"id" is missing'
    if raw.get("type") not in TYPES:
        return None, f'"type" must be one of {", ".join(TYPES)}'
    if raw.get("language") not in LANGUAGES:
        return None, '"language" must be en, hi or gu'
    text = raw.get("question")
    if not isinstance(text, str) or not 3 <= len(text.strip()) <= 500:
        return None, '"question" must be 3-500 characters'
    answerable = raw.get("answerable", True)
    if not isinstance(answerable, bool):
        return None, '"answerable" must be true or false'
    evidence = parse_evidence(raw.get("evidence", []))
    if answerable and not evidence:
        return None, "an answerable question needs evidence"
    if not answerable and evidence:
        return None, "an unanswerable question must not have evidence"
    reference = raw.get("reference_answer")
    if answerable and not (isinstance(reference, str) and reference.strip()):
        return None, "an answerable question needs a reference_answer"
    return (
        Question(
            id=qid.strip(), type=raw["type"], language=raw["language"], question=text.strip(),
            answerable=answerable, reference=reference.strip() if isinstance(reference, str) else None,
            evidence=tuple(evidence),
            targets=tuple(str(t) for t in raw.get("targets", [])),
            tags=tuple(str(t) for t in raw.get("tags", [])),
        ),
        None,
    )


def load_questions(path: Path) -> list[Question]:
    questions: list[Question] = []
    seen: set[str] = set()
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
        except ValueError as exc:
            raise ValueError(f"{path.name} line {number}: not valid JSON") from exc
        question, reason = parse_question(raw)
        if question is None:
            raise ValueError(f"{path.name} line {number}: {reason}")
        if question.id in seen:
            raise ValueError(f"{path.name} line {number}: duplicate id {question.id!r}")
        seen.add(question.id)
        questions.append(question)
    if not questions:
        raise ValueError(f"{path.name} has no questions")
    if len(questions) > MAX_QUESTIONS:
        raise ValueError(f"too many questions (the limit is {MAX_QUESTIONS})")
    return questions


def corpus_files(directory: Path) -> list[Path]:
    return sorted(p for p in directory.iterdir() if p.is_file() and p.suffix.lower() in DOCUMENT_SUFFIXES)


@dataclass
class Report:
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    chunks: int = 0
    documents: int = 0
    questions: int = 0
    by_type: dict[str, int] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.problems


def check(directory: Path, max_chars: int = 800, overlap: int = 120) -> Report:
    """Does every question have evidence that exists, sits whole inside a chunk, and is not so
    vague that it matches half the corpus? Uses the app's own parser and chunker."""
    from rag.ingest import Segment
    from rag.ingest import chunk_segments

    report = Report()
    questions = load_questions(directory / QUESTIONS_FILE)
    files = corpus_files(directory / CORPUS_DIR)
    report.questions, report.documents = len(questions), len(files)
    report.by_type = dict(Counter(q.type for q in questions))

    chunks: list[PassageView] = []
    for path in files:
        text = path.read_text(encoding="utf-8")
        for chunk in chunk_segments([Segment(text)], max_chars, overlap):
            chunks.append(PassageView(path.stem, chunk.text))
    report.chunks = len(chunks)
    names = {p.stem for p in files}

    for q in questions:
        for item in q.evidence:
            if not phrase_alternatives(item.phrase):
                report.problems.append(f"{q.id}: an evidence phrase is empty")
                continue
            if item.file and not any(normalize_for_match(item.file) in normalize_for_match(n) for n in names):
                report.problems.append(f"{q.id}: evidence file {item.file!r} is not in the corpus")
                continue
            hits = [c for c in chunks if covers(c, item)]
            if not hits:
                report.problems.append(
                    f"{q.id}: no chunk holds the evidence {item.phrase[:60]!r} "
                    "(the phrase is wrong, or it falls across a chunk boundary)"
                )
            elif len({h.filename for h in hits}) > 3 or len(hits) > 8:
                report.problems.append(
                    f"{q.id}: the evidence {item.phrase[:60]!r} matches {len(hits)} chunks in "
                    f"{len({h.filename for h in hits})} files; make it more specific"
                )
            elif len(hits) > 1:
                report.notes.append(f"{q.id}: evidence {item.phrase[:40]!r} is in {len(hits)} chunks (a repeated passage)")
        if q.answerable and len(q.evidence) > 3:
            report.problems.append(f"{q.id}: more than three evidence items")
    return report


# ==================================================================================================
# evaluation/rag_ablation/__main__.py
#
# Command line for the RAG ablation lab. See `python -m rag.evaluation --help`.
#
#     verify   check that every question can be answered from the lab's documents (offline, free)
#     run      start a run on a running MindNest API as a student, follow it, and save the report
#
# `run` is a thin client: the app does the work (it indexes the lab's documents into a temporary
# subject of that student, searches, scores the focused pipeline ladder (or, with --mode grid, all 80
# combinations) and analyses it), exactly as the Evaluation Lab page does, and this command saves the
# same Markdown and JSON reports to ops/docs/reports. --adaptive and --answers add the stages that call
# the student's own AI provider with the key saved in Settings.
# ==================================================================================================

DEFAULT_DIR = Path("rag/evals")
DEFAULT_OUT = Path("ops/docs/reports")

HINTS = {
    "models_unreachable": (
        "The model service (it embeds and reranks) did not answer. Start it on your PC "
        "(.\\scripts\\start-models.ps1, or add -Fake for a quick check) and run again."
    ),
    "index_failed": "The lab's documents could not be indexed. Read the worker log: docker compose -f config/compose.yaml logs worker",
    "embedding_dimension_mismatch": "The model service returns vectors of a different size than EMBEDDING_DIM.",
    "suite_missing": "The server has no rag/evals folder. Rebuild the api image: docker compose -f config/compose.yaml up -d --build api",
    "interrupted": "The server restarted while the run was going. Run it again.",
    }


# ==================================================================================================
# The three ways of searching (Self RAG is for chat and is not part of the lab)
# ==================================================================================================

MODES = ("dense", "hybrid", "hybrid_rerank")
MODE_NAMES = {
    "dense": "Dense only",
    "hybrid": "Hybrid",
    "hybrid_rerank": "Hybrid + Reranker",
}
BOOTSTRAP = 2000
TIE = 0.005  # a per-question difference smaller than half a point is a tie
SUBJECT_NAME = "RAG lab corpus (temporary)"
MAX_ACTIVE = 2  # runs at once in this process, across all students
ACTIVE: dict[UUID, "asyncio.Task[None]"] = {}

PHASES = {
    "checking": "checking the model service",
    "indexing": "indexing the lab's documents",
    "searching": "searching the questions",
    "analysing": "comparing the three types",
    "done": "finished",
}


class LabError(Exception):
    """The whole run cannot continue; `code` is a short, translatable reason."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class Params:
    depths: tuple[int, ...] = (5, 10, 30)  # the K values every metric is reported at (Recall@5, @10, @30, ...)
    candidates: int = 30  # candidates each search hands on (RETRIEVAL_CANDIDATES)

    @property
    def top_k(self) -> int:
        """How many passages each type returns: as many as the deepest K."""
        return max(self.depths)

    def as_dict(self) -> dict[str, Any]:
        return {**self.__dict__, "depths": list(self.depths), "top_k": self.top_k}


# ------------------------------------------------------------------------------ statistics


def _r(value: float | None, digits: int = 4) -> float | None:
    return None if value is None else round(value, digits)


def bootstrap(values: Sequence[float], seed: int, rounds: int = BOOTSTRAP) -> tuple[float, float, float]:
    """(mean, low, high): the mean of `values` and a 95 percent interval from resampling them."""
    if not values:
        return 0.0, 0.0, 0.0
    centre = sum(values) / len(values)
    rng = random.Random(seed)
    n = len(values)
    means = sorted(sum(rng.choices(values, k=n)) / n for _ in range(rounds))
    return centre, means[int(0.025 * rounds)], means[int(0.975 * rounds) - 1]


def effect(diffs: Sequence[float], seed: int) -> dict[str, Any]:
    centre, low, high = bootstrap(diffs, seed)
    wins = sum(1 for d in diffs if d > TIE)
    losses = sum(1 for d in diffs if d < -TIE)
    verdict = "helps" if low > 0 else "hurts" if high < 0 else "neutral"
    return {
        "mean": _r(centre), "low": _r(low), "high": _r(high), "wins": wins, "losses": losses,
        "ties": len(diffs) - wins - losses, "verdict": verdict,
    }


# ------------------------------------------------------------------------------ one question


@dataclass
class Cell:
    """What one type returned for one question."""

    passages: list[Passage]
    ms: float


def view(passages: Sequence[Passage], limit: int = 220) -> list[dict[str, Any]]:
    return [{"file": p.filename, "page": p.page, "text": p.text[:limit], "score": round(p.score, 3)} for p in passages]


DEPTH_METRICS = ("recall", "precision", "hit", "mrr", "ndcg", "quality")


def score(q: Question, cell: Cell, depths: int | Sequence[int]) -> dict[str, float]:
    """The scores of one question. Unsuffixed names are at the first (smallest) depth, the headline;
    `recall@10`, `mrr@30` and so on hold every depth, each counting only that many top passages."""
    ks = (depths,) if isinstance(depths, int) else tuple(depths)
    out: dict[str, float] = {"ms": cell.ms}
    if q.answerable:
        views = [PassageView(p.filename, p.text) for p in cell.passages]
        for n, k in enumerate(ks):
            scores = question_scores(views[:k], q.evidence, k=k)
            scores["quality"] = quality(scores)
            if n == 0:
                out.update(scores)
            for name in DEPTH_METRICS:
                out[f"{name}@{k}"] = scores[name]
    return out


async def run_mode(
    mode: str, session: AsyncSession, models: ModelClient, question: str, subject_id: UUID, params: Params,
) -> Cell:
    started = time.perf_counter()
    found = await retrieve(
        session, models, question, subject_id=subject_id, candidates=params.candidates, top_k=params.top_k * 2,
        mode=mode,
    )
    if found.degraded and mode != "dense":
        raise LabError("models_unreachable")
    passages, _ = tq.settle_versions(found.passages)
    return Cell(passages[: params.top_k], (time.perf_counter() - started) * 1000)


# ------------------------------------------------------------------------------ analysis


def analyse(
    questions: list[Question], cells: dict[str, list[Cell]], scores: dict[str, list[dict[str, float]]],
    seed: int, params: Params,
) -> dict[str, Any]:
    answerable = [i for i, q in enumerate(questions) if q.answerable]
    rest = [i for i, q in enumerate(questions) if not q.answerable]
    rows: list[dict[str, Any]] = []
    previous: str | None = None
    for mode in MODES:
        sc = scores[mode]
        metric = lambda name, ids=answerable: mean(sc[i][name] for i in ids if name in sc[i])  # noqa: E731
        by_type: dict[str, float | None] = {}
        for t in sorted({questions[i].type for i in answerable}):
            by_type[t] = _r(mean(sc[i]["quality"] for i in answerable if questions[i].type == t))
        row = {
            "id": mode, "label": MODE_NAMES[mode],
            "quality": _r(metric("quality")), "recall": _r(metric("recall")), "precision": _r(metric("precision")),
            "hit": _r(metric("hit")), "mrr": _r(metric("mrr")), "ndcg": _r(metric("ndcg")),
            "ms": _r(mean(sc[i]["ms"] for i in range(len(questions)))),
            # Every metric at every K: {"5": {"recall": ..., "mrr": ..., ...}, "10": {...}, "30": {...}}
            "at": {str(k): {name: _r(metric(f"{name}@{k}")) for name in DEPTH_METRICS} for k in params.depths},
            "by_type": by_type,
        }
        if previous is not None:
            diffs = [scores[mode][i]["quality"] - scores[previous][i]["quality"] for i in answerable]
            row["vs_previous"] = effect(diffs, seed) | {"previous": previous}
        rows.append(row)
        previous = mode
    best = max(rows, key=lambda r: r["quality"] or 0.0)
    return {
        "modes": rows,
        "best": {"id": best["id"], "label": best["label"], "quality": best["quality"]},
        "questions": {"total": len(questions), "answerable": len(answerable), "unanswerable": len(rest)},
        "depths": list(params.depths),
        "takeaways": takeaways(rows),
    }


def takeaways(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in rows[1:]:
        e = row["vs_previous"]
        out.append({"kind": "step", "mode": row["id"], "previous": e["previous"], "verdict": e["verdict"],
                    "mean": e["mean"], "low": e["low"], "high": e["high"]})
    return out


def pts(value: float | None, signed: bool = False) -> str:
    if value is None:
        return "-"
    return f"{value * 100:+.1f}" if signed else f"{value * 100:.1f}"


def render(result: dict[str, Any], meta: dict[str, Any] | None = None) -> str:
    """A plain Markdown report of a finished run."""
    label = (meta or {}).get("label")
    q = result["questions"]
    depths = result.get("depths") or [result["params"]["top_k"]]
    lines = [
        f"# RAG lab: the three search types{f' ({label})' if label else ''}",
        "",
        f"{q['total']} questions over {result['corpus']['documents']} documents / {result['corpus']['chunks']} passages. "
        "Self RAG is not part of the lab: it is for chat. "
        f"Metrics at K = {', '.join(str(k) for k in depths)} (the top K passages of each question).",
        "",
    ]
    for k in depths:
        lines += [
            f"## At K = {k}",
            "",
            "| Type | Quality | Recall@%d | Hit@%d | MRR@%d | nDCG@%d | Precision@%d |" % ((k,) * 5),
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
        for r in result["modes"]:
            a = r["at"][str(k)] if r.get("at") else r
            lines.append(
                f"| {r['label']} | {pts(a['quality'])} | {pts(a['recall'])} | {pts(a['hit'])} | {pts(a['mrr'])} | "
                f"{pts(a['ndcg'])} | {pts(a['precision'])} |"
            )
        lines.append("")
    if len(depths) > 1:
        lines += [
            "## Recall as K grows", "",
            "| Type | " + " | ".join(f"Recall@{k}" for k in depths) + " | ms |",
            "|---|" + "---:|" * (len(depths) + 1),
        ]
        for r in result["modes"]:
            cols = " | ".join(pts(r["at"][str(k)]["recall"]) if r.get("at") else "-" for k in depths)
            lines.append(f"| {r['label']} | {cols} | {r['ms']:.0f} |")
        lines.append("")
    lines += [f"Quality is the average of recall, MRR and nDCG at that K, in points out of 100. "
              f"The comparisons below use K = {depths[0]}.", ""]
    for r in result["modes"][1:]:
        e = r["vs_previous"]
        lines.append(
            f"- {r['label']} against {MODE_NAMES[e['previous']]}: {pts(e['mean'], True)} points "
            f"[{pts(e['low'], True)}, {pts(e['high'], True)}], {e['verdict']}."
        )
    lines += [
        "",
        f"## By kind of question (quality at K = {depths[0]})",
        "",
        "| Kind | " + " | ".join(r["label"] for r in result["modes"]) + " |",
        "|---|" + "---:|" * len(result["modes"]),
    ]
    kinds = sorted({k for r in result["modes"] for k in r["by_type"]})
    for k in kinds:
        lines.append(f"| {k} | " + " | ".join(pts(r["by_type"].get(k)) for r in result["modes"]) + " |")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------------------ the rows


class ModelEmbedder:
    """Lets the ingestion pipeline embed through the same model client the searches use."""

    def __init__(self, models: ModelClient, batch_size: int) -> None:
        self._models = models
        self._batch = max(1, batch_size)

    async def embed(self, texts: list[str]) -> EmbedResult:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self._batch):
            vectors.extend(await self._models.embed(texts[start : start + self._batch]))
        return EmbedResult("model-service", vectors)


def lab_dir(settings: Settings) -> Path:
    """Where the documents and questions live: RAG_EVAL_DIR from the working folder (the Docker
    image), or, when running from a checkout somewhere else, from the repository root."""
    configured = Path(settings.rag_eval_dir)
    if configured.is_absolute() or configured.exists():
        return configured
    return Path(__file__).resolve().parents[1] / configured


@lru_cache
def suite(directory: str) -> tuple[tuple[Question, ...], tuple[Path, ...]]:
    """The questions and document paths, read once. Raises FileNotFoundError if not installed."""
    root = Path(directory)
    return tuple(load_questions(root / QUESTIONS_FILE)), tuple(corpus_files(root / CORPUS_DIR))


def select(questions: tuple[Question, ...], types: list[str]) -> list[Question]:
    return [q for q in questions if not types or q.type in types]


async def _set(factory: SessionFactory, user_id: UUID, run_id: UUID, **fields: Any) -> None:
    sets = ", ".join(f"{k} = :{k}" for k in fields)
    async with user_session(factory, user_id) as session:
        await session.execute(
            text(f"UPDATE rag_ablation_runs SET {sets} WHERE id = :id AND status IN ('queued', 'running')"),
            {**fields, "id": run_id},
        )


async def _begin(factory: SessionFactory, user_id: UUID, run_id: UUID) -> None:
    async with user_session(factory, user_id) as session:
        await session.execute(
            text(
                "UPDATE rag_ablation_runs SET status = 'running', phase = 'checking', started_at = now() "
                "WHERE id = :id AND status = 'queued'"
            ),
            {"id": run_id},
        )


async def _finish(
    factory: SessionFactory, user_id: UUID, run_id: UUID, status: str, *,
    summary: dict[str, Any] | None = None, result: dict[str, Any] | None = None, error: str | None = None,
) -> None:
    async with user_session(factory, user_id) as session:
        await session.execute(
            text(
                "UPDATE rag_ablation_runs SET status = :st, phase = 'done', summary = CAST(:s AS jsonb), "
                "result = CAST(:r AS jsonb), error = :e, finished_at = now() "
                "WHERE id = :id AND status IN ('queued', 'running')"
            ),
            {
                "st": status, "id": run_id, "e": redact(error)[:300] if error else None,
                "s": json.dumps(summary) if summary is not None else None,
                "r": json.dumps(result, ensure_ascii=False) if result is not None else None,
            },
        )


async def mark_interrupted(factory: SessionFactory, user_id: UUID) -> None:
    """Rows that claim to be running but whose task is gone (the API restarted)."""
    async with user_session(factory, user_id) as session:
        await session.execute(
            text(
                "UPDATE rag_ablation_runs SET status = 'failed', error = 'interrupted', phase = 'done', "
                "finished_at = now() WHERE status IN ('queued', 'running') AND NOT (id = ANY(:ids)) "
                "AND created_at < now() - interval '30 seconds'"
            ),
            {"ids": list(ACTIVE)},
        )


# ------------------------------------------------------------------------------ the steps


async def preflight(models: ModelClient, settings: Settings) -> None:
    """The model service must embed and rerank, or every number would be meaningless."""
    try:
        (vector,) = await models.embed(["ping"])
        await models.rerank("ping", ["pong"])
    except (httpx.HTTPError, ValueError, KeyError, OSError) as exc:
        raise LabError("models_unreachable") from exc
    if len(vector) != settings.embedding_dim:
        raise LabError("embedding_dimension_mismatch")


async def _remove_subject(factory: SessionFactory, user_id: UUID, subject_id: UUID | None = None) -> None:
    async with user_session(factory, user_id) as session:
        if subject_id is None:  # leftovers of a run that crashed
            await session.execute(
                text("DELETE FROM subjects WHERE owner_id = :u AND name = :n"), {"u": user_id, "n": SUBJECT_NAME}
            )
        else:
            await session.execute(text("DELETE FROM subjects WHERE id = :id"), {"id": subject_id})


async def index_documents(
    factory: SessionFactory, user_id: UUID, run_id: UUID, files: tuple[Path, ...], settings: Settings,
    models: ModelClient,
) -> UUID:
    """Make the temporary subject and run the real ingestion pipeline over each document."""
    await _remove_subject(factory, user_id)
    storage = MemoryStorage()
    ids: list[UUID] = []
    async with user_session(factory, user_id) as session:
        # Archived, so it never shows up in the student's lists while the run is going.
        subject_id: UUID = (
            await session.execute(
                text(
                    "INSERT INTO subjects (owner_id, name, description, archived_at) "
                    "VALUES (:u, :n, 'Created by the RAG lab; removed when the run ends.', now()) RETURNING id"
                ),
                {"u": user_id, "n": SUBJECT_NAME},
            )
        ).scalar_one()
        for path in files:
            data = path.read_bytes()
            key = f"rag-lab/{run_id}/{path.name}"
            storage.put(key, io.BytesIO(data))
            ids.append(
                (
                    await session.execute(
                        text(
                            "INSERT INTO materials (subject_id, owner_id, filename, mime_type, size_bytes, storage_key) "
                            "VALUES (:s, :u, :f, 'text/plain', :b, :k) RETURNING id"
                        ),
                        {"s": subject_id, "u": user_id, "f": path.name, "b": len(data), "k": key},
                    )
                ).scalar_one()
            )
    await _set(factory, user_id, run_id, phase="indexing", total=len(ids), done=0)
    embedder = ModelEmbedder(models, settings.embed_batch_size)
    for done, material_id in enumerate(ids, start=1):
        await run_ingestion(
            material_id, user_id, factory=factory, storage=storage, embedder=embedder, settings=settings
        )
        await _set(factory, user_id, run_id, done=done)
    async with user_session(factory, user_id) as session:
        bad = (
            await session.execute(
                text("SELECT filename, error FROM materials WHERE subject_id = :s AND status <> 'ready' LIMIT 1"),
                {"s": subject_id},
            )
        ).first()
    if bad is not None:
        raise LabError("index_failed", f"{bad[0]}: {bad[1]}")
    return subject_id


async def _count_chunks(factory: SessionFactory, user_id: UUID, subject_id: UUID) -> int:
    async with user_session(factory, user_id) as session:
        return int((await session.execute(text("SELECT count(*) FROM chunks WHERE subject_id = :s"), {"s": subject_id})).scalar_one())


# ------------------------------------------------------------------------------ the run


async def execute(
    run_id: UUID, user_id: UUID, cfg: dict[str, Any], *,
    factory: SessionFactory, models: ModelClient, settings: Settings,
) -> None:
    """The body of one run's task. Never raises: every outcome is written to the row."""
    subject_id: UUID | None = None
    try:
        questions_all, files = suite(str(lab_dir(settings)))
        # Only questions that have an answer in the documents: that is what the three types are scored on.
        questions = [q for q in select(questions_all, cfg.get("types", [])) if q.answerable]
        params = Params(depths=tuple(cfg["depths"]), candidates=cfg["candidates"])
        await _begin(factory, user_id, run_id)
        await preflight(models, settings)
        subject_id = await index_documents(factory, user_id, run_id, files, settings, models)

        await _set(factory, user_id, run_id, phase="searching", total=len(questions), done=0)
        cells: dict[str, list[Cell]] = {m: [] for m in MODES}
        for done, q in enumerate(questions, start=1):
            for mode in MODES:
                async with user_session(factory, user_id) as session:
                    cells[mode].append(await run_mode(mode, session, models, q.question, subject_id, params))
            await _set(factory, user_id, run_id, done=done)
        scores = {m: [score(q, c, params.depths) for q, c in zip(questions, cells[m], strict=True)] for m in MODES}

        await _set(factory, user_id, run_id, phase="analysing")
        result = await asyncio.to_thread(analyse, questions, cells, scores, cfg["seed"], params)
        result["question_list"] = [q.as_dict() for q in questions]
        result["params"] = params.as_dict()
        result["corpus"] = {"documents": len(files), "chunks": await _count_chunks(factory, user_id, subject_id)}
        result["examples"] = {
            q.id: {m: {"passages": view(cells[m][i].passages[: params.depths[0]])} for m in MODES}
            for i, q in enumerate(questions)
        }
        best = result["best"]
        summary = {
            "questions": result["questions"]["total"], "best": {"label": best["label"], "quality": best["quality"]},
            "qualities": {r["id"]: r["quality"] for r in result["modes"]},
            "depths": list(params.depths),
            "chunks": result["corpus"]["chunks"],
        }
        await _finish(factory, user_id, run_id, "completed", summary=summary, result=result)
    except asyncio.CancelledError:
        await asyncio.shield(_finish(factory, user_id, run_id, "cancelled"))
        raise
    except LabError as exc:
        logger.warning("rag lab %s stopped: %s %s", run_id, exc.code, redact(exc.detail))
        await _finish(factory, user_id, run_id, "failed", error=exc.code)
    except (httpx.HTTPError, OSError, ValueError, FileNotFoundError) as exc:
        logger.warning("rag lab %s stopped: %s", run_id, type(exc).__name__)
        await _finish(factory, user_id, run_id, "failed", error="suite_missing" if isinstance(exc, FileNotFoundError) else type(exc).__name__)
    except Exception:  # never let a bug here leave the row "running"
        logger.exception("rag lab %s crashed", run_id)
        await _finish(factory, user_id, run_id, "failed", error="internal_error")
    finally:
        # Best effort and shielded: even a stopped run removes its temporary subject.
        try:
            await asyncio.shield(_remove_subject(factory, user_id, subject_id))
        except Exception:
            logger.warning("could not remove the temporary subject of run %s", run_id, exc_info=True)


def launch(run_id: UUID, coroutine: Any) -> "asyncio.Task[None]":
    """Start a run's task and remember it (also keeps it from being garbage collected)."""
    task: asyncio.Task[None] = asyncio.create_task(coroutine, name=f"rag-lab-{run_id}")
    ACTIVE[run_id] = task
    task.add_done_callback(lambda _t: ACTIVE.pop(run_id, None))
    return task


# ==================================================================================================
# Command line and API
# ==================================================================================================


def _verify(args: argparse.Namespace) -> int:
    report = check(args.dir)
    print(f"{report.documents} documents -> {report.chunks} chunks; {report.questions} questions {report.by_type}")
    for note in report.notes:
        print("  note:", note)
    for problem in report.problems:
        print("  PROBLEM:", problem)
    print("OK" if report.ok else f"{len(report.problems)} problem(s)")
    return 0 if report.ok else 1


class ApiError(RuntimeError):
    pass


async def _call(http: httpx.AsyncClient, base: str, method: str, path: str, **kw: Any) -> httpx.Response:
    response = await http.request(method, f"{base}{path}", **kw)
    if response.status_code >= 400:
        try:
            code = response.json().get("code", "")
        except ValueError:
            code = ""
        raise ApiError(f"{method} {path} -> {response.status_code} {code or response.text[:160]}")
    return response


async def _run(args: argparse.Namespace) -> int:
    email = args.email or os.environ.get("EVAL_EMAIL", "")
    password = args.password or os.environ.get("EVAL_PASSWORD", "")
    if not email or not password:
        print("Set --email/--password or EVAL_EMAIL/EVAL_PASSWORD (use a test account).", file=sys.stderr)
        return 2
    base = args.api_url.rstrip("/")
    async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=15.0)) as http:
        try:
            await _call(http, base, "POST", "/auth/login", json={"email": email, "password": password})
            body: dict[str, Any] = {"types": args.type or [], "depths": args.depths, "candidates": args.candidates,
                                    "label": args.label}
            started = (await _call(http, base, "POST", "/eval/rag/runs", json=body)).json()
            run_id = started["id"]
            print(f"Started run {run_id[:8]} with {started['config']['questions']} questions.", flush=True)
            last = ""
            deadline = time.monotonic() + args.timeout
            while True:
                run = (await _call(http, base, "GET", f"/eval/rag/runs/{run_id}")).json()
                phase = run.get("phase") or "checking"
                line = f"  {PHASES.get(phase, phase)}" + (f": {run['done']} of {run['total']}" if phase in ("indexing", "searching") else "")
                if line != last:
                    print(line, flush=True)
                    last = line
                if run["status"] not in ("queued", "running"):
                    break
                if time.monotonic() > deadline:
                    print("Still running after the time limit; leaving it to finish in the app.", file=sys.stderr)
                    return 2
                await asyncio.sleep(args.poll)
            if run["status"] != "completed":
                code = run.get("error") or run["status"]
                print(f"The run {run['status']}: {HINTS.get(code, code)}", file=sys.stderr)
                return 2
            args.out.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S")
            md = args.out / f"rag-lab-{stamp}.md"
            js = args.out / f"rag-lab-{stamp}.json"
            md.write_text((await _call(http, base, "GET", f"/eval/rag/runs/{run_id}/report")).text, encoding="utf-8")
            js.write_text(
                (await _call(http, base, "GET", f"/eval/rag/runs/{run_id}/report", params={"format": "json"})).text,
                encoding="utf-8",
            )
            best = run["summary"]["best"]
            print(f"\nBest type: {best['label']} (quality {best['quality'] * 100:.1f}).\nReport: {md}\nData:   {js}")
            return 0
        except (ApiError, httpx.HTTPError) as exc:
            print(f"Stopped: {exc}", file=sys.stderr)
            return 2


CLI_DESCRIPTION = """Command line for the RAG lab. See `python -m rag.evaluation --help`.

    verify   check that every question can be answered from the lab's documents (offline, free)
    run      start a run on a running MindNest API as a student, follow it, and save the report

`run` is a thin client: the app does the work (it indexes the lab's documents into a temporary subject of
that student, runs every question through Dense only, Hybrid and Hybrid + Reranker, and scores
them), exactly as the Evaluation Lab page does, and this command saves the same Markdown and JSON reports.
Self RAG is not part of the lab: it is a chat feature.
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m rag.evaluation", description=CLI_DESCRIPTION)
    sub = parser.add_subparsers(dest="mode", required=True)
    verify = sub.add_parser("verify", help="check the questions against the documents (offline)")
    verify.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    run = sub.add_parser("run", help="run the comparison on a running MindNest API and save the report")
    run.add_argument("--api-url", default=os.environ.get("EVAL_API_URL", "http://localhost:3000/api/v1"))
    run.add_argument("--email")
    run.add_argument("--password")
    run.add_argument("--type", action="append", choices=TYPES, help="only this kind of question (repeatable)")
    run.add_argument("--depths", type=int, nargs="+", default=[5, 10, 30], metavar="K",
                     help="the K values to report every metric at, up to 4 values from 1 to 50 (default 5 10 30)")
    run.add_argument("--candidates", type=int, default=30, help="passages each search hands on, 5 to 100 (the app uses 30)")
    run.add_argument("--label")
    run.add_argument("--out", type=Path, default=DEFAULT_OUT)
    run.add_argument("--poll", type=float, default=3.0, help="seconds between progress checks")
    run.add_argument("--timeout", type=float, default=1800.0, help="seconds to wait for the run to finish")
    args = parser.parse_args(argv)
    try:
        return _verify(args) if args.mode == "verify" else asyncio.run(_run(args))
    except KeyboardInterrupt:
        print("\nStopped by you. A run already started keeps going in the app; stop it there if you want.", file=sys.stderr)
        return 130


router = APIRouter(prefix="/eval/rag", tags=["evaluation"])


class QuestionOut(BaseModel):
    id: str
    type: str
    language: str
    question: str
    answerable: bool
    targets: list[str]
    tags: list[str]


class DocumentOut(BaseModel):
    name: str
    characters: int


class SuiteOut(BaseModel):
    questions: list[QuestionOut]
    documents: list[DocumentOut]
    types: list[str]
    modes: list[str]
    defaults: dict[str, Any]


class RagRunIn(BaseModel):
    label: Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)] | None = None
    # Which kinds of question to include; empty means all of them.
    types: list[str] = Field(default_factory=list, max_length=len(TYPES))
    # The K values every metric is reported at (Recall@K, MRR@K, nDCG@K, ...): the top K passages count.
    depths: list[int] = Field(default_factory=lambda: [5, 10, 30], min_length=1, max_length=4)
    candidates: int = Field(default=30, ge=5, le=100)
    seed: int = Field(default=7, ge=0, le=1_000_000)

    @model_validator(mode="after")
    def _consistent(self) -> "RagRunIn":
        # Each search hands `candidates` passages on; keeping more than that makes no sense.
        self.depths = sorted(set(self.depths))
        if self.depths[0] < 1 or self.depths[-1] > 50:
            raise ValueError("each K must be between 1 and 50")
        if self.candidates < self.depths[-1]:
            raise ValueError("candidates must be at least the largest K")
        return self


class RagRunOut(BaseModel):
    id: UUID
    label: str | None
    config: dict[str, Any]
    status: str
    phase: str | None
    total: int
    done: int
    summary: dict[str, Any] | None
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class RagRunDetail(RagRunOut):
    result: dict[str, Any] | None


# Runs saved by the old 80-combination lab have a different result shape; they are not listed or opened.
_CURRENT = "(summary IS NULL OR summary ->> 'qualities' IS NOT NULL)"
_COLUMNS = "id, label, config, status, phase, total, done, summary, error, created_at, started_at, finished_at"


def _out(row: Any, detail: bool = False) -> RagRunOut | RagRunDetail:
    data = dict(row)
    for key in ("config", "summary", "result"):
        if key in data:
            data[key] = as_json(data[key])
    return RagRunDetail(**data) if detail else RagRunOut(**data)


def _suite() -> Any:
    try:
        return suite(str(lab_dir(get_settings())))
    except FileNotFoundError as exc:
        raise AppError(503, "suite_missing", "The lab's questions are not installed.") from exc


@router.get("/suite", response_model=SuiteOut)
async def get_suite(_user: AuthUser) -> SuiteOut:
    questions, files = _suite()
    defaults = RagRunIn().model_dump(exclude={"label", "types"})
    return SuiteOut(
        questions=[QuestionOut(**{k: v for k, v in q.as_dict().items() if k != "reference"}) for q in questions],
        documents=[DocumentOut(name=p.name, characters=len(p.read_text(encoding="utf-8"))) for p in files],
        types=list(TYPES),
        modes=list(MODES),
        defaults=defaults,
    )


@router.get("/runs", response_model=list[RagRunOut])
async def list_runs(user: AuthUser, request: Request, db: UserDbDep) -> list[RagRunOut]:
    await mark_interrupted(request.app.state.session_factory, user.id)
    async with db.session() as session:
        rows = (
            (await session.execute(text(f"SELECT {_COLUMNS} FROM rag_ablation_runs WHERE {_CURRENT} ORDER BY created_at DESC LIMIT 30")))
            .mappings()
            .all()
        )
    return [_out(r) for r in rows]  # type: ignore[misc]


async def _detail(db: Any, run_id: UUID) -> RagRunDetail:
    async with db.session() as session:
        row = (
            (await session.execute(text(f"SELECT {_COLUMNS}, result FROM rag_ablation_runs WHERE id = :id AND {_CURRENT}"), {"id": run_id}))
            .mappings()
            .first()
        )
    if row is None:
        raise AppError(404, "not_found", "Run not found.")
    return _out(row, detail=True)  # type: ignore[return-value]


@router.get("/runs/{run_id}", response_model=RagRunDetail)
async def get_run(run_id: UUID, user: AuthUser, request: Request, db: UserDbDep) -> RagRunDetail:
    await mark_interrupted(request.app.state.session_factory, user.id)
    return await _detail(db, run_id)


@router.post("/runs", status_code=201, response_model=RagRunOut)
async def start_run(
    body: RagRunIn, user: AuthUser, request: Request, db: UserDbDep, limiter: LimiterDep, models: ModelsDep,
) -> RagRunOut:
    await limiter.check(f"rag-lab:{user.id}", 10, 3600)
    questions, _files = _suite()
    if any(t not in TYPES for t in body.types):
        raise AppError(422, "validation_error", "Unknown kind of question.")
    chosen = [q for q in select(questions, body.types) if q.answerable]
    if not chosen:
        raise AppError(422, "no_cases", "No question matches those choices.")
    factory = request.app.state.session_factory
    await mark_interrupted(factory, user.id)
    async with db.session() as session:
        active = (
            await session.execute(text("SELECT 1 FROM rag_ablation_runs WHERE status IN ('queued', 'running') LIMIT 1"))
        ).first()
    if active is not None:
        raise AppError(409, "rag_run_active", "A run is already going; wait for it or stop it first.")
    if len(ACTIVE) >= MAX_ACTIVE:
        raise AppError(429, "busy", "Other runs are going right now; try again in a few minutes.")
    config = {**body.model_dump(exclude={"label"}), "questions": len(chosen)}
    run_id = uuid4()
    async with db.session() as session:
        await session.execute(
            text(
                "INSERT INTO rag_ablation_runs (id, user_id, label, config, total) "
                "VALUES (:id, :u, :l, CAST(:c AS jsonb), :t)"
            ),
            {"id": run_id, "u": user.id, "l": body.label, "c": json.dumps(config), "t": len(chosen)},
        )
    launch(
        run_id,
        execute(
            run_id, user.id, {**body.model_dump(), "types": body.types}, factory=factory,
            models=models, settings=get_settings(),
        ),
    )
    return await _detail(db, run_id)  # type: ignore[return-value]


@router.post("/runs/{run_id}/cancel", response_model=RagRunOut)
async def cancel_run(run_id: UUID, user: AuthUser, db: UserDbDep) -> RagRunOut:
    run = await _detail(db, run_id)
    if run.status not in ("queued", "running"):
        raise AppError(409, "not_running", "That run is not running.")
    task = ACTIVE.get(run_id)
    if task is not None:
        task.cancel()
        await asyncio.wait({task}, timeout=20)  # the task writes its own outcome before it ends
    return await _detail(db, run_id)


@router.delete("/runs/{run_id}", status_code=204)
async def delete_run(run_id: UUID, user: AuthUser, db: UserDbDep) -> Response:
    run = await _detail(db, run_id)
    if run.status in ("queued", "running"):
        raise AppError(409, "rag_run_active", "Stop the run before deleting it.")
    async with db.session() as session:
        await session.execute(text("DELETE FROM rag_ablation_runs WHERE id = :id"), {"id": run_id})
    return Response(status_code=204)


@router.get("/runs/{run_id}/report")
async def download_report(
    run_id: UUID, user: AuthUser, db: UserDbDep, format: Annotated[str, Query(pattern="^(md|json)$")] = "md"
) -> Response:
    run = await _detail(db, run_id)
    if run.result is None:
        raise AppError(409, "not_finished", "That run has no results yet.")
    stem = f"rag-lab-{run_id.hex[:8]}"
    if format == "json":
        body = json.dumps({"config": run.config, "summary": run.summary, "result": run.result}, ensure_ascii=False, indent=1)
        return Response(body, media_type="application/json", headers={"Content-Disposition": f'attachment; filename="{stem}.json"'})
    return Response(
        render(run.result, {"label": run.label}),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{stem}.md"'},
    )


if __name__ == "__main__":
    sys.exit(main())
