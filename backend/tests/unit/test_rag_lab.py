"""The RAG lab's pure parts: scoring, the three-type analysis and the shipped questions."""

import math
from pathlib import Path

import pytest
from rag import evaluation as analysis, evaluation as scoring
from rag.evaluation import Question, check, load_questions, parse_question

ROOT = Path(__file__).resolve().parents[3] / "rag" / "evals"


# ------------------------------------------------------------------------------ scoring


def view(*texts: str) -> list[scoring.PassageView]:
    return [scoring.PassageView("f.txt", t) for t in texts]


def test_matching_ignores_case_spacing_and_punctuation():
    ev = scoring.parse_evidence([{"phrase": "net gain is 2 ATP"}])
    assert scoring.covers(view("So the  NET gain, is 2-ATP.")[0], ev[0])
    assert not scoring.covers(view("net gain is 3 ATP")[0], ev[0])


def test_alternatives_and_file_filter():
    ev = scoring.parse_evidence([{"phrase": "alpha beta||gamma delta", "file": "notes"}])[0]
    assert scoring.covers(scoring.PassageView("notes.txt", "gamma delta"), ev)
    assert not scoring.covers(scoring.PassageView("other.txt", "gamma delta"), ev)


def test_hindi_and_gujarati_text_is_matched():
    ev = scoring.parse_evidence([{"phrase": "दस प्रतिशत ही अगले"}, {"phrase": "૭૫ ટકા"}])
    assert scoring.covers(view("लगभग दस प्रतिशत ही अगले पोषण स्तर")[0], ev[0])
    assert scoring.covers(view("લગભગ ૭૫ ટકા ભાગ")[0], ev[1])


def test_scores_for_a_hit_at_rank_two():
    ev = scoring.parse_evidence([{"phrase": "needle"}])
    s = scoring.question_scores(view("hay", "a needle here", "hay"), ev)
    assert s["recall"] == 1.0 and s["hit1"] == 0.0 and s["mrr"] == 0.5
    assert s["ndcg"] == pytest.approx(1 / math.log2(3))


def test_a_repeated_passage_earns_nothing_extra():
    ev = scoring.parse_evidence([{"phrase": "needle"}])
    once = scoring.question_scores(view("needle", "hay", "hay"), ev)
    twice = scoring.question_scores(view("needle", "needle copy", "hay"), ev)
    # the second needle adds no recall, no MRR and no nDCG ...
    assert {k: v for k, v in once.items() if k != "precision"} == {k: v for k, v in twice.items() if k != "precision"}
    # ... but classic precision counts every passage that holds evidence, so it does reward the repeat
    assert twice["precision"] > once["precision"]


def test_two_evidence_items_need_two_passages_for_full_marks():
    ev = scoring.parse_evidence([{"phrase": "first fact"}, {"phrase": "second fact"}])
    both = scoring.question_scores(view("first fact", "second fact"), ev)
    crowded = scoring.question_scores(view("first fact", "first fact again", "second fact"), ev)
    assert both["recall"] == both["ndcg"] == 1.0
    assert crowded["recall"] == 1.0 and crowded["ndcg"] < both["ndcg"]  # the repeat pushed the second fact down


def test_nothing_found_scores_zero_and_unanswerable_has_no_scores():
    ev = scoring.parse_evidence([{"phrase": "needle"}])
    assert scoring.quality(scoring.question_scores(view("hay"), ev)) == 0.0
    assert scoring.question_scores(view("hay"), []) == {}


def test_the_bootstrap_is_repeatable_and_brackets_the_mean():
    values = [0.1, 0.0, 0.3, 0.2, 0.0, 0.1, 0.4, 0.2]
    a, b = analysis.bootstrap(values, 1), analysis.bootstrap(values, 1)
    assert a == b and a[1] <= a[0] <= a[2]
    assert analysis.bootstrap([0.2] * 10, 1) == pytest.approx((0.2, 0.2, 0.2))
    assert analysis.bootstrap([], 1) == (0.0, 0.0, 0.0)


# ------------------------------------------------------------------------------ the shipped data


def test_question_validation():
    good = {"id": "a", "type": "exact", "language": "en", "question": "What?", "reference_answer": "x", "evidence": [{"phrase": "p"}]}
    assert parse_question(good)[0] is not None
    assert parse_question({**good, "type": "weird"})[0] is None
    assert parse_question({**good, "evidence": []})[0] is None
    assert parse_question({**good, "answerable": False})[0] is None  # an unanswerable question has no evidence
    assert parse_question({**good, "answerable": False, "evidence": []})[0] is not None


def test_the_shipped_questions_are_answerable_from_the_shipped_documents():
    report = check(ROOT)
    assert report.ok, report.problems
    assert 90 <= report.questions <= 300
    assert report.chunks >= 80


def test_the_shipped_questions_cover_every_kind_and_all_three_languages():
    questions = load_questions(ROOT / "questions.jsonl")
    assert {q.type for q in questions} == set(__import__("rag.evaluation", fromlist=["TYPES"]).TYPES)
    assert {q.language for q in questions} == {"en", "hi", "gu"}
    assert 10 <= sum(1 for q in questions if not q.answerable) <= 40
    assert len({q.id for q in questions}) == len(questions)


# ------------------------------------------------------------------------------ the classic scores


def test_recall_at_depth_precision_and_hit():
    ev = scoring.parse_evidence([{"phrase": "alpha"}, {"phrase": "beta"}])
    s = scoring.question_scores(view("hay", "alpha", "hay", "beta", "hay", "hay"), ev, k=6)
    assert s["recall_at_1"] == 0 and s["recall_at_3"] == 0.5 and s["recall_at_5"] == 1.0 and s["recall_at_10"] == 1.0
    assert s["recall"] == 1.0 and s["hit"] == 1.0 and s["hit1"] == 0.0
    assert s["precision"] == pytest.approx(2 / 6)  # two of the six passages hold evidence


def test_precision_divides_by_k_even_when_fewer_passages_come_back():
    ev = scoring.parse_evidence([{"phrase": "alpha"}])
    s = scoring.question_scores(view("alpha", "hay"), ev, k=6)
    assert s["precision"] == pytest.approx(1 / 6)
    assert scoring.question_scores(view("hay"), ev, k=6)["hit"] == 0.0


def test_the_harder_questions_have_their_own_kinds_and_are_tagged():
    questions = load_questions(ROOT / "questions.jsonl")
    kinds = {q.type for q in questions}
    assert {"version", "ambiguous", "multihop", "exception", "near_miss"} <= kinds
    assert all(not q.answerable for q in questions if q.type in ("near_miss", "unanswerable"))
    # an ambiguous question is only fully answered when both readings are retrieved
    assert all(len(q.evidence) >= 2 for q in questions if q.type == "ambiguous")


# ------------------------------------------------------------------------------ the four types


def _cell(texts):  # type: ignore[no-untyped-def]
    from uuid import uuid4

    from rag.retrieve import Passage

    return analysis.Cell([Passage(uuid4(), uuid4(), "f.txt", 1, None, t, 0.5) for t in texts], 1.0)


def _question(qid, answerable=True):  # type: ignore[no-untyped-def]
    ev = (scoring.Evidence("alpha"),) if answerable else ()
    return Question(qid, "exact", "en", "q?", answerable, "x" if answerable else None, ev)


def test_the_analysis_ranks_the_three_types():
    questions = [_question("a"), _question("b")]
    cells = {
        "dense": [_cell(["hay"]), _cell(["alpha"])],
        "hybrid": [_cell(["alpha"]), _cell(["alpha"])],
        "hybrid_rerank": [_cell(["alpha"]), _cell(["alpha"])],
    }
    assert analysis.MODES == ("dense", "hybrid", "hybrid_rerank")
    scores = {m: [analysis.score(q, c, analysis.Params().depths) for q, c in zip(questions, cells[m], strict=True)] for m in analysis.MODES}
    result = analysis.analyse(questions, cells, scores, 7, analysis.Params())
    rows = {r["id"]: r for r in result["modes"]}
    assert [r["id"] for r in result["modes"]] == list(analysis.MODES)
    assert rows["dense"]["quality"] < rows["hybrid"]["quality"] == rows["hybrid_rerank"]["quality"]
    assert rows["hybrid"]["vs_previous"]["previous"] == "dense"
    assert "self_rag" not in result and result["questions"]["total"] == 2
    text = analysis.render({**result, "params": analysis.Params().as_dict(), "corpus": {"documents": 1, "chunks": 2}})
    assert "Hybrid + Reranker" in text and "Self RAG is not part of the lab" in text


def test_every_metric_is_reported_at_each_depth():
    # The evidence sits at rank 8: invisible at K=5, found at K=10 and K=30.
    passages = ["hay"] * 7 + ["alpha"] + ["hay"] * 22
    q = _question("deep")
    s = analysis.score(q, _cell(passages), (5, 10, 30))
    assert s["recall@5"] == 0.0 and s["recall@10"] == 1.0 and s["recall@30"] == 1.0
    assert s["mrr@5"] == 0.0 and abs(s["mrr@10"] - 1 / 8) < 1e-9
    assert s["hit@5"] == 0.0 and s["hit@10"] == 1.0
    assert abs(s["precision@10"] - 0.1) < 1e-9 and abs(s["precision@30"] - 1 / 30) < 1e-9
    assert s["recall"] == s["recall@5"]  # the unsuffixed names are the first depth

    questions = [q]
    cells = {m: [_cell(passages)] for m in analysis.MODES}
    params = analysis.Params()
    scores = {m: [analysis.score(q, cells[m][0], params.depths)] for m in analysis.MODES}
    result = analysis.analyse(questions, cells, scores, 7, params)
    at = result["modes"][0]["at"]
    assert set(at) == {"5", "10", "30"} and at["5"]["recall"] == 0.0 and at["10"]["recall"] == 1.0
    text = analysis.render({**result, "params": params.as_dict(), "corpus": {"documents": 1, "chunks": 30}})
    assert "Recall@5" in text and "Recall@10" in text and "Recall@30" in text and "MRR@30" in text
