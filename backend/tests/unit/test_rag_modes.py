"""The four retrieval types: the version handler, the Self RAG ladder and the notices for the model."""

import dataclasses
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from rag import retrieve as tq
from rag.retrieve import Passage


def passage(filename, *, version=1, kind="material", uploaded=None, text="the fee is 100", score=0.9, module=None):  # type: ignore[no-untyped-def]
    return Passage(
        uuid4(), uuid4(), filename, 1, None, text, score, uploaded_at=uploaded, version=version, kind=kind, module=module
    )


# ------------------------------------------------------------------------------ the four types


def test_there_are_four_types_and_old_names_still_work():
    assert tq.RAG_MODES == ("dense", "hybrid", "hybrid_rerank", "self_rag")
    assert tq.RETRIEVAL_MODES == ("dense", "hybrid", "hybrid_rerank")
    assert tq._MODE_ALIASES["baseline"] == "dense" and tq._MODE_ALIASES["advanced"] == "hybrid_rerank"


# ------------------------------------------------------------------------------ version handler


def test_the_family_name_ignores_years_versions_and_copies():
    family = tq.document_family
    assert family("Fee Structure 2023.pdf") == family("fee_structure_2024.pdf") == family("Fee Structure v2 (final).pdf")
    assert family("Fee Structure.pdf") != family("Syllabus.pdf")


def test_the_newer_year_wins_and_the_older_file_is_dropped_with_a_note():
    old, new = passage("Fee Structure 2023.pdf"), passage("Fee Structure 2024.pdf", text="the fee is 120")
    kept, notes = tq.settle_versions([old, new])
    assert kept == [new]
    assert len(notes) == 1 and "2023" in notes[0].dropped[0] and "2024" in notes[0].kept


def test_a_higher_version_number_or_a_later_upload_breaks_a_tie_between_equal_names():
    early = datetime(2024, 1, 1, tzinfo=timezone.utc)
    late = datetime(2024, 6, 1, tzinfo=timezone.utc)
    a, b = passage("Notes.pdf", version=1, uploaded=early), passage("Notes (copy).pdf", version=1, uploaded=late)
    assert tq.settle_versions([a, b])[0] == [b]
    c, d = passage("Notes.pdf", version=3, uploaded=early), passage("Notes (1).pdf", version=1, uploaded=late)
    assert tq.settle_versions([c, d])[0] == [c]


def test_files_that_do_not_replace_each_other_are_all_kept():
    a, b = passage("Fee Structure 2023.pdf"), passage("Syllabus 2024.pdf")
    paper_a, paper_b = passage("Exam 2022.pdf", kind="past_paper"), passage("Exam 2023.pdf", kind="past_paper")
    kept, notes = tq.settle_versions([a, b, paper_a, paper_b])
    assert len(kept) == 4 and notes == []  # past papers are meant to be many


def test_two_versions_that_cannot_be_told_apart_are_both_kept():
    a, b = passage("Fee Structure.pdf"), passage("Fee Structure .pdf")
    assert len(tq.settle_versions([a, b])[0]) == 2


# ------------------------------------------------------------------------------ the helper prompts


def test_relevance_is_the_best_reranker_score():
    assert tq.relevance([]) == 0.0
    assert tq.relevance([passage("a.pdf", score=0.2), passage("b.pdf", score=0.7)]) == pytest.approx(0.7)


def test_keyword_query_keeps_content_words():
    assert "fee" in tq.keyword_query("What is the fee for the second year?").split()


# ------------------------------------------------------------------------------ the Self RAG ladder


class FakeModels:
    """Embeds everything to one vector and scores a passage by whether it holds the word asked for."""

    async def embed(self, texts):  # type: ignore[no-untyped-def]
        return [[1.0] + [0.0] * 1023 for _ in texts]

    async def rerank(self, query, passages):  # type: ignore[no-untyped-def]
        return [1.0 if "fee" in p else 0.0 for p in passages]


def make_ctx(monkeypatch, answers, found_by_text, threshold=0.5):  # type: ignore[no-untyped-def]
    """A context whose model answers come from `answers` (in order) and whose searches return what
    `found_by_text` says for the text searched."""
    searched: list[str] = []

    async def fake_once(ctx, text_, mode, subject, pool_k, rerank_query=None):  # type: ignore[no-untyped-def]
        searched.append(text_)
        hits = found_by_text(text_)
        return tq.Retrieved(hits)

    async def fake_helper(ctx, kind, system, user):  # type: ignore[no-untyped-def]
        return answers.pop(0) if answers else None

    monkeypatch.setattr(tq, "_once", fake_once)
    monkeypatch.setattr(tq, "helper", fake_helper)
    from agentic.runtime import Tracer

    settings = SimpleNamespace(
        rag_mode="self_rag", rag_self_threshold=threshold, rag_version_handler=True, retrieval_top_k=3,
        retrieval_candidates=10,
    )
    ctx = SimpleNamespace(
        settings=settings, tracer=Tracer(), question="what is the fee", history=[], memory_summary="", rag_mode=None,
        material_ids=None, llm=None,
    )
    return ctx, searched


async def test_a_good_first_search_is_the_only_search(monkeypatch):  # type: ignore[no-untyped-def]
    ctx, searched = make_ctx(monkeypatch, [], lambda t: [passage("a.pdf", score=0.9)])
    out = await tq.search(ctx, "what is the fee", None)
    assert out.status == "ok" and [a.step for a in out.attempts] == ["search"] and len(searched) == 1


async def test_a_weak_search_is_rewritten_and_tried_again(monkeypatch):  # type: ignore[no-untyped-def]
    def found(text_):  # type: ignore[no-untyped-def]
        return [passage("a.pdf", score=0.9)] if text_ == "tuition fee amount" else [passage("b.pdf", score=0.1)]

    ctx, searched = make_ctx(monkeypatch, ['tuition fee amount'], found)
    out = await tq.search(ctx, "what is the fee", None)
    assert out.status == "ok"
    assert [a.step for a in out.attempts] == ["search", "rewrite"] and [a.passed for a in out.attempts] == [False, True]
    assert out.query == "tuition fee amount" and out.passages[0].filename == "a.pdf"


async def test_hyde_is_the_third_try(monkeypatch):  # type: ignore[no-untyped-def]
    def found(text_):  # type: ignore[no-untyped-def]
        return [passage("a.pdf", score=0.8)] if "hypothetical" in text_ else [passage("b.pdf", score=0.1)]

    ctx, _ = make_ctx(monkeypatch, ['fee amount', "A hypothetical answer about the fee being paid yearly."], found)
    out = await tq.search(ctx, "what is the fee", None)
    assert [a.step for a in out.attempts] == ["search", "rewrite", "hyde"] and out.status == "ok"


async def test_three_weak_tries_end_in_a_generated_answer_with_no_passages(monkeypatch):  # type: ignore[no-untyped-def]
    ctx, searched = make_ctx(
        monkeypatch, ['fee amount', "A hypothetical answer about the fee."], lambda t: [passage("b.pdf", score=0.1)]
    )
    out = await tq.search(ctx, "what is the fee", None)
    assert out.status == "generated" and out.generated and out.passages == []
    assert len(out.attempts) == 3 and len(searched) == 3
    notes = tq.model_notes(out, {})
    assert tq.GENERATED_BANNER in notes and "not" in notes.lower()


async def test_a_plain_type_searches_once_and_never_uses_the_model(monkeypatch):  # type: ignore[no-untyped-def]
    ctx, searched = make_ctx(monkeypatch, ["unused"], lambda t: [passage("b.pdf", score=0.1)])
    for mode in ("dense", "hybrid", "hybrid_rerank"):
        out = await tq.search(ctx, "what is the fee", None, mode=mode)
        assert out.status == "ok" and out.mode == mode and len(out.attempts) == 1
    assert len(searched) == 3


async def test_the_chosen_type_beats_the_default(monkeypatch):  # type: ignore[no-untyped-def]
    ctx, _ = make_ctx(monkeypatch, [], lambda t: [passage("b.pdf", score=0.1)])
    ctx.rag_mode = "dense"
    assert (await tq.search(ctx, "q", None)).mode == "dense"
    assert (await tq.search(ctx, "q", None, mode="hybrid")).mode == "hybrid"


async def test_old_versions_are_dropped_inside_a_search(monkeypatch):  # type: ignore[no-untyped-def]
    ctx, _ = make_ctx(
        monkeypatch, [], lambda t: [passage("Fee Structure 2023.pdf", score=0.9), passage("Fee Structure 2024.pdf", score=0.8)]
    )
    out = await tq.search(ctx, "fee", None)
    assert [p.filename for p in out.passages] == ["Fee Structure 2024.pdf"] and len(out.versions) == 1
    assert "2023" in tq.model_notes(out, {})


def test_passages_carry_their_metadata():
    names = {f.name for f in dataclasses.fields(Passage)}
    assert {"version", "kind", "module", "uploaded_at"} <= names
