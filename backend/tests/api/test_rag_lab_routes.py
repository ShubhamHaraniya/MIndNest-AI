"""Evaluation Lab, RAG tab: the three search types run over the lab's documents, end to end.

The run is real except for the model service: the lab's own documents are indexed with the real
ingestion pipeline into a temporary subject, every search is the real retrieval over Postgres, and
the embeddings and reranking come from the test double."""

import json
import time
from pathlib import Path

QUESTIONS = Path(__file__).resolve().parents[3] / "rag" / "evals" / "questions.jsonl"
SMALL = {"types": ["exact", "factual"], "label": "small"}
MODES = ["dense", "hybrid", "hybrid_rerank"]


def shipped_count(*types, answerable=None):  # type: ignore[no-untyped-def]
    rows = [json.loads(line) for line in QUESTIONS.read_text(encoding="utf-8").splitlines() if line.strip()]
    return sum(1 for r in rows if r["type"] in types and (answerable is None or r.get("answerable", True) == answerable))


def wait_until_done(user, run_id, seconds=120):  # type: ignore[no-untyped-def]
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        run = user.get(f"/eval/rag/runs/{run_id}").json()
        if run["status"] not in ("queued", "running"):
            return run
        time.sleep(0.3)
    raise AssertionError("the run did not finish")


def test_the_suite_lists_the_three_types(make_user):  # type: ignore[no-untyped-def]
    user = make_user()
    suite = user.get("/eval/rag/suite").json()
    assert suite["modes"] == MODES
    assert 90 <= len(suite["questions"]) <= 300 and len(suite["documents"]) >= 35
    assert suite["defaults"]["depths"] == [5, 10, 30]
    assert set(suite["types"]) >= {"factual", "exact", "unanswerable", "version", "near_miss"}
    assert "reference" not in suite["questions"][0]


def test_a_run_compares_the_three_types(make_user):  # type: ignore[no-untyped-def]
    user = make_user()
    started = user.post("/eval/rag/runs", json=SMALL)
    assert started.status_code == 201, started.text
    assert "result" not in started.json()
    run = wait_until_done(user, started.json()["id"])
    assert run["status"] == "completed", run
    result = run["result"]
    assert [r["id"] for r in result["modes"]] == MODES
    assert result["questions"]["total"] == run["config"]["questions"] == shipped_count("exact", "factual", answerable=True)
    for row in result["modes"]:
        for key in ("quality", "recall", "mrr", "ndcg", "precision", "hit"):
            assert 0.0 <= row[key] <= 1.0, (row["id"], key)
    assert "vs_previous" not in result["modes"][0] and result["modes"][1]["vs_previous"]["previous"] == "dense"
    assert "self_rag" not in result
    assert result["best"]["id"] in MODES and result["corpus"]["chunks"] > 50
    first = result["question_list"][0]["id"]
    assert set(result["examples"][first]) == set(MODES)
    assert run["summary"]["qualities"].keys() == set(MODES)
    # Every metric at K = 5, 10 and 30, and recall can only grow with K.
    assert result["depths"] == [5, 10, 30] and run["config"]["depths"] == [5, 10, 30]
    for row in result["modes"]:
        assert set(row["at"]) == {"5", "10", "30"}
        assert row["at"]["5"]["recall"] <= row["at"]["10"]["recall"] <= row["at"]["30"]["recall"]
        assert row["recall"] == row["at"]["5"]["recall"]

    listed = user.get("/eval/rag/runs").json()
    assert [r["id"] for r in listed] == [run["id"]] and "result" not in listed[0]
    # The temporary subject is gone and never showed up among the student's own subjects.
    assert all("RAG lab" not in s["name"] for s in user.get("/subjects").json()["items"])


def test_the_report_downloads_as_markdown_and_json(make_user):  # type: ignore[no-untyped-def]
    user = make_user()
    run = wait_until_done(user, user.post("/eval/rag/runs", json=SMALL).json()["id"])
    md = user.get(f"/eval/rag/runs/{run['id']}/report")
    assert md.status_code == 200 and md.headers["content-type"].startswith("text/markdown")
    assert "# RAG lab: the three search types" in md.text and "Self RAG is not part of the lab" in md.text and "Hybrid + Reranker" in md.text
    assert "attachment" in md.headers["content-disposition"]
    assert "Recall@5" in md.text and "Recall@10" in md.text and "Recall@30" in md.text and "MRR@30" in md.text
    data = user.get(f"/eval/rag/runs/{run['id']}/report", params={"format": "json"}).json()
    assert [r["id"] for r in data["result"]["modes"]] == MODES
    assert user.get(f"/eval/rag/runs/{run['id']}/report", params={"format": "pdf"}).status_code == 422


def test_bad_choices_are_refused(make_user):  # type: ignore[no-untyped-def]
    user = make_user()
    assert user.post("/eval/rag/runs", json={"types": ["nope"]}).status_code == 422
    nothing = user.post("/eval/rag/runs", json={"types": ["unanswerable"]})
    assert nothing.status_code == 422 and nothing.json()["code"] == "no_cases"
    for bad in ({"depths": [0]}, {"depths": [51]}, {"depths": []}, {"depths": [1, 2, 3, 4, 5]}, {"candidates": 4}, {"depths": [12], "candidates": 10}):
        assert user.post("/eval/rag/runs", json=bad).status_code == 422, bad
    assert user.get("/eval/rag/runs").json() == []  # nothing was created


def test_only_one_run_at_a_time_and_it_can_be_stopped(make_user):  # type: ignore[no-untyped-def]
    user = make_user()
    first = user.post("/eval/rag/runs", json={"label": "long"})
    assert first.status_code == 201, first.text
    second = user.post("/eval/rag/runs", json=SMALL)
    assert second.status_code == 409 and second.json()["code"] == "rag_run_active"
    assert user.delete(f"/eval/rag/runs/{first.json()['id']}").status_code == 409  # stop it first
    stopped = user.post(f"/eval/rag/runs/{first.json()['id']}/cancel")
    assert stopped.status_code == 200, stopped.text
    run = wait_until_done(user, first.json()["id"], seconds=60)
    assert run["status"] in ("cancelled", "completed")
    again = user.post("/eval/rag/runs", json=SMALL)
    assert again.status_code == 201
    wait_until_done(user, again.json()["id"])


def test_runs_are_private_and_can_be_deleted(make_user):  # type: ignore[no-untyped-def]
    owner, other = make_user(), make_user()
    run = wait_until_done(owner, owner.post("/eval/rag/runs", json=SMALL).json()["id"])
    assert other.get(f"/eval/rag/runs/{run['id']}").status_code == 404
    assert other.get("/eval/rag/runs").json() == []
    assert other.get(f"/eval/rag/runs/{run['id']}/report").status_code == 404
    assert other.delete(f"/eval/rag/runs/{run['id']}").status_code == 404
    assert owner.post(f"/eval/rag/runs/{run['id']}/cancel").status_code == 409
    assert owner.delete(f"/eval/rag/runs/{run['id']}").status_code == 204
    assert owner.get(f"/eval/rag/runs/{run['id']}").status_code == 404


def test_a_dead_model_service_fails_the_run_cleanly(app, make_user):  # type: ignore[no-untyped-def]
    import httpx
    from backend.deps import get_models

    class Down:
        async def embed(self, texts):  # type: ignore[no-untyped-def]
            raise httpx.ConnectError("refused")

        async def rerank(self, query, passages):  # type: ignore[no-untyped-def]
            raise httpx.ConnectError("refused")

    previous = app.dependency_overrides[get_models]
    app.dependency_overrides[get_models] = lambda: Down()
    try:
        user = make_user()
        run = wait_until_done(user, user.post("/eval/rag/runs", json=SMALL).json()["id"], seconds=30)
    finally:
        app.dependency_overrides[get_models] = previous
    assert run["status"] == "failed" and run["error"] == "models_unreachable" and run["result"] is None
    assert all("RAG lab" not in s["name"] for s in user.get("/subjects").json()["items"])


def test_runs_from_the_old_lab_are_not_listed_or_opened(make_user):  # type: ignore[no-untyped-def]
    """The old 80-combination lab saved a different result shape; the page cannot read it, so it is skipped."""
    import asyncio

    from sqlalchemy import text

    from backend.core import get_settings, make_engine

    user = make_user()

    async def insert() -> str:
        engine = make_engine(get_settings().migration_database_url)
        try:
            async with engine.begin() as conn:
                row = await conn.execute(
                    text(
                        "INSERT INTO rag_ablation_runs (user_id, config, status, summary, result) "
                        "VALUES (CAST(:u AS uuid), CAST('{}' AS jsonb), 'completed', "
                        "CAST('{\"best\": {\"label\": \"x\"}}' AS jsonb), CAST('{\"configs\": []}' AS jsonb)) RETURNING id"
                    ),
                    {"u": user.id},
                )
                return str(row.scalar_one())
        finally:
            await engine.dispose()

    old_id = asyncio.run(insert())
    assert user.get("/eval/rag/runs").json() == []
    assert user.get(f"/eval/rag/runs/{old_id}").status_code == 404
