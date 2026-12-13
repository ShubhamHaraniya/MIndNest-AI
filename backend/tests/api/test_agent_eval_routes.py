"""Evaluation Lab, Agent tab: starting, following, stopping and deleting agent runs.

An offline run is real end to end (the real guardrails, the real database rows); a live run is
checked up to the point where it needs the running API, because its HTTP half is covered by the
command line's own tests."""

import time

KEY = "sk-test-1234567890abcdef"


def wait_until_done(user, run_id, seconds=30):  # type: ignore[no-untyped-def]
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        run = user.get(f"/eval/agent/runs/{run_id}").json()
        if run["status"] not in ("queued", "running"):
            return run
        time.sleep(0.2)
    raise AssertionError("the run did not finish")


def test_the_suite_is_listed(make_user):  # type: ignore[no-untyped-def]
    user = make_user()
    suite = user.get("/eval/agent/suite").json()
    assert len(suite["cases"]) >= 60
    assert "guardrail" in suite["categories"]
    assert suite["tiers"] == ["easy", "intermediate", "hard", "expert"]
    assert any(c["offline"] for c in suite["cases"]) and any(c["writes"] for c in suite["cases"])


def test_an_offline_run_checks_the_guardrails_and_keeps_every_case(make_user):  # type: ignore[no-untyped-def]
    user = make_user()
    started = user.post("/eval/agent/runs", json={"mode": "offline", "label": "rails"})
    assert started.status_code == 201, started.text
    assert "results" not in started.json()  # the list view stays small
    run = wait_until_done(user, started.json()["id"])
    assert run["status"] == "completed", run
    assert run["total"] == run["done"] == len(run["results"]) > 0
    assert run["config"]["mode"] == "offline" and run["config"]["provider"] is None
    assert run["summary"]["cases"] == run["total"]
    first = run["results"][0]
    assert {"id", "message", "passed", "failures", "tools", "guard", "answer", "stages", "tool_calls"} <= set(first)
    # the stage view is stored with the run and comes back through the API: a guardrails-only run has
    # safety (and answer) rules only, and nothing failed
    assert first["stages"]["safety"] == "pass" and first["stages"]["router"] == "na" and first["first_failure"] is None
    stages = run["summary"]["stages"]
    assert stages["order"][0] == "safety" and stages["stages"]["safety"]["checked"] == run["total"]
    assert stages["stages"]["safety"]["rate"] == 1.0 and stages["weakest"] is None and stages["first_failure"] == {}
    assert all(r["failures"] == [] for r in run["results"]), [r for r in run["results"] if r["failures"]]
    listed = user.get("/eval/agent/runs").json()
    assert [r["id"] for r in listed] == [run["id"]] and listed[0]["label"] == "rails"

    # the run downloads as a readable report and as data, with every case in it
    md = user.get(f"/eval/agent/runs/{run['id']}/report")
    assert md.status_code == 200 and md.headers["content-type"].startswith("text/markdown")
    assert "attachment" in md.headers["content-disposition"] and "agent-eval-offline-" in md.headers["content-disposition"]
    assert "# MindNest agent evaluation - offline" in md.text and "Run: rails" in md.text
    assert "## By stage" in md.text and "## Every case" in md.text
    assert all(f"`{r['id']}`" in md.text for r in run["results"])
    data = user.get(f"/eval/agent/runs/{run['id']}/report", params={"format": "json"}).json()
    assert len(data["cases"]) == run["total"] and data["summary"]["cases"] == run["total"]
    assert data["meta"]["mode"] == "offline" and data["meta"]["label"] == "rails"
    assert user.get(f"/eval/agent/runs/{run['id']}/report", params={"format": "pdf"}).status_code == 422


def test_choices_narrow_the_cases_and_bad_ones_are_refused(make_user):  # type: ignore[no-untyped-def]
    user = make_user()
    run = wait_until_done(
        user,
        user.post("/eval/agent/runs", json={"mode": "offline", "categories": ["guardrail"], "limit": 3}).json()["id"],
    )
    assert run["total"] == 3 and {r["category"] for r in run["results"]} == {"guardrail"}

    unknown = user.post("/eval/agent/runs", json={"mode": "offline", "categories": ["nope"]})
    assert unknown.status_code == 422
    nothing = user.post("/eval/agent/runs", json={"mode": "offline", "categories": ["planner"]})
    assert nothing.status_code == 422 and nothing.json()["code"] == "no_cases"  # no planner case is offline
    writes = user.post("/eval/agent/runs", json={"mode": "offline", "allow_writes": True})
    assert writes.status_code == 422
    bad_model = user.post("/eval/agent/runs", json={"model": "no spaces allowed"})
    assert bad_model.status_code == 422


def test_a_live_run_needs_the_students_own_key(make_user):  # type: ignore[no-untyped-def]
    user = make_user()
    response = user.post("/eval/agent/runs", json={"mode": "live"})
    assert response.status_code == 409 and response.json()["code"] == "no_provider_key"
    assert user.get("/eval/agent/runs").json() == []  # nothing was created


def test_a_live_run_that_cannot_reach_the_app_fails_cleanly(make_user, monkeypatch):  # type: ignore[no-untyped-def]
    from backend.core import get_settings

    monkeypatch.setattr(get_settings(), "agent_eval_api_url", "http://127.0.0.1:9/api/v1")
    user = make_user()
    user.request("PUT", "/settings/providers/openai", json={"api_key": KEY})
    started = user.post("/eval/agent/runs", json={"mode": "live", "limit": 2})
    assert started.status_code == 201, started.text
    assert started.json()["config"]["provider"] == "openai"
    assert KEY not in started.text
    run = wait_until_done(user, started.json()["id"])
    assert run["status"] == "failed" and run["error"]
    assert KEY not in str(run)
    # The student can start another one now.
    again = user.post("/eval/agent/runs", json={"mode": "offline", "limit": 1})
    assert again.status_code == 201


def test_runs_are_private_and_can_be_deleted(make_user):  # type: ignore[no-untyped-def]
    owner, other = make_user(), make_user()
    run = wait_until_done(owner, owner.post("/eval/agent/runs", json={"mode": "offline", "limit": 2}).json()["id"])
    assert other.get(f"/eval/agent/runs/{run['id']}").status_code == 404
    assert other.get("/eval/agent/runs").json() == []
    assert other.delete(f"/eval/agent/runs/{run['id']}").status_code == 404
    assert other.get(f"/eval/agent/runs/{run['id']}/report").status_code == 404
    assert owner.post(f"/eval/agent/runs/{run['id']}/cancel").status_code == 409  # finished: nothing to stop
    assert owner.delete(f"/eval/agent/runs/{run['id']}").status_code == 204
    assert owner.get(f"/eval/agent/runs/{run['id']}").status_code == 404

