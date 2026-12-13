# Restructure, 2026-12-13: four folders

The repository now has four code folders (plus **`ops/`**, which holds `infra/`, `docs/` and `scripts/`): **`rag/`** (retrieval and its backend), **`agentic/`** (the agents and
their backend), **`ui/`** (the web app) and **`backend/`** (everything else). The old single package
`mindnest` (137 source files) became **25 modules**; one module holds one feature (its rules, routes, store and
background job). Behaviour is unchanged: the same test suite gives the same result before and after
(see "Checked" below).

## Where things are now

| Before | Now |
| --- | --- |
| `backend/mindnest/<system>/...` | `backend/<feature>.py`, `rag/<part>.py`, `agentic/<part>.py` |
| `frontend/` | `ui/` (renamed; contents unchanged) |
| `evals/rag/` | `rag/evals/` |
| `evals/agents/` | `agentic/evals/` |
| `evals/reports/`, `evals/README.md` | `ops/docs/reports/`, `ops/docs/evals.md` |
| `backend/mindnest/core/prodcheck.py` | `ops/scripts/prodcheck.py` (stdlib only, runs on a bare host) |
| `docs/`, `infra/`, `scripts/` | `ops/docs/`, `ops/infra/`, `ops/scripts/` (same day, second step; scripts now find the project root two levels up) |
| `compose.yaml`, `compose.prod.yaml`, `alembic.ini`, `.env.example`, `.env.production.example`, `.env` | `config/` (third step; see "Config folder" below) |
| `backend/migrations/`, `backend/tests/`, `backend/contracts/` | unchanged (tests for all four folders stay in `backend/tests/`) |

## Commands that changed

| Before | Now |
| --- | --- |
| `uvicorn mindnest.api.main:app` | `uvicorn backend.main:app` |
| `celery -A mindnest.worker.app:celery_app worker` | `celery -A backend.worker:celery_app worker` |
| `python -m mindnest.calendar.mcp_server` | `python -m agentic.mcp` |
| `uvicorn mindnest.rag.model_service.main:app` | `uvicorn rag.model_service:app` |
| `python -m mindnest.evaluation.agent_eval ...` | `python -m agentic.evaluation ...` |
| `python -m mindnest.evaluation.rag_ablation ...` | `python -m rag.evaluation ...` |
| `python -m mindnest.core.storagesync export\|import` | `python -m backend.main storage export\|import` |
| `python -m mindnest.accounts.adminctl grant\|revoke\|list` | `python -m backend.main admin grant\|revoke\|list` |
| `python -m mindnest.core.prodcheck <file>` | `python3 ops/scripts/prodcheck.py <file>` |
| `mypy -p mindnest` | `mypy backend rag agentic` |

Docker images: `api.Dockerfile` copies `backend`, `rag` and `agentic` (the evaluation data travels with its
package); `models.Dockerfile` copies only `rag`; `web.Dockerfile` copies `ui`.

## What was merged into what

Every merged module keeps one banner comment per old file (for example `# chat/routes.py`), in dependency
order, so the old file names used in the documentation can still be found with a search.

| New module | Old files (relative to `backend/mindnest/`) |
| --- | --- |

| `agentic/agents.py` | `agents/specialists/common`, `agents/specialists/assignment`, `agents/specialists/calendar`, `agents/specialists/direct`, `agents/specialists/materials`, `agents/specialists/planner`, `agents/specialists/quiz`, `agents/specialists/study`, `agents/specialists`, `agents/graph`, `agents/runner` |
| `agentic/evaluation.py` | `evaluation/agent_eval/cases`, `evaluation/agent_eval/stages`, `evaluation/agent_eval/trace`, `evaluation/agent_eval/metrics`, `evaluation/agent_eval`, `evaluation/agent_eval/client`, `evaluation/agent_eval/offline`, `evaluation/agent_eval/report`, `evaluation/agent_eval/__main__`, `evaluation/agent_eval/judges`, `evaluation/agent_eval/service`, `evaluation/agent_routes` |
| `agentic/mcp.py` | `calendar/mcp_server`, `calendar/events`, `calendar/mcp_token`, `calendar/gateway`, `calendar/google`, `calendar/sync`, `calendar/mcp_server/server`, `calendar/mcp_server/__main__` |
| `agentic/runtime.py` | `agents`, `agents/checkpoint`, `agents/tracing`, `agents/observe`, `agents/runs`, `agents/context`, `agents/errors`, `agents/llmutil`, `agents/models`, `agents/router`, `agents/registry`, `agents/tools` |
| `agentic/safety.py` | `safety/guardrails/config`, `safety/guardrails/judge`, `safety/aisafety`, `safety/guardrails/rules`, `safety/guardrails/engine`, `safety/guardrails/messages`, `safety/guardrails`, `safety/store` |
| `backend/accounts.py` | `accounts/adminctl`, `accounts/routes_account`, `accounts/routes_admin`, `accounts/routes_auth`, `accounts/routes_google` |
| `backend/assignments.py` | `assignments/logic`, `assignments/assistant`, `assignments/revisions`, `assignments/routes`, `assignments/routes_workspace` |
| `backend/calendars.py` | `calendar/routes_gcal`, `calendar/routes_events` |
| `backend/chat.py` | `chat/logic`, `chat/attachments`, `chat/memory`, `chat/routes`, `chat/routes_extras` |
| `backend/core.py` | `accounts/google_oauth`, `accounts/security`, `api/errors`, `api/health`, `api/jobs`, `core/settings`, `api/mailer`, `api/middleware`, `api/ratelimit`, `api/schemas`, `core/vault`, `api/vault`, `core/db`, `core/storage`, `core/storagesync`, `llm/providers`, `llm/calls` |
| `backend/dashboard.py` | `dashboard/logic`, `dashboard/routes` |
| `backend/deps.py` | `api/deps` |
| `backend/groups.py` | `groups/logic`, `groups/routes`, `groups/routes_collab` |
| `backend/library.py` | `library/logic`, `library/routes` |
| `backend/llm.py` | `llm/routes` |
| `backend/main.py` | `api/main` |
| `backend/planner.py` | `planner/logic`, `planner/routes` |
| `backend/quizzes.py` | `quizzes/check`, `quizzes/logic`, `quizzes/store`, `quizzes/generation`, `quizzes/routes`, `quizzes/routes_exam` |
| `backend/subjects.py` | `subjects/logic`, `subjects/routes`, `subjects/routes_courses`, `subjects/routes_course_tabs` |
| `backend/worker.py` | `worker/app`, `worker/tasks` |
| `rag/evaluation.py` | `evaluation/rag_ablation`, `evaluation/rag_ablation/scoring`, `evaluation/rag_ablation/corpus`, `evaluation/rag_ablation/__main__`, `evaluation/rag_ablation/components`, `evaluation/rag_ablation/analysis`, `evaluation/rag_ablation/ai_stages`, `evaluation/rag_ablation/pipeline`, `evaluation/rag_ablation/report`, `evaluation/rag_ablation/report_pipeline`, `evaluation/rag_ablation/stages`, `evaluation/rag_ablation/service`, `evaluation/rag_routes` |
| `rag/ingest.py` | `rag/chunking`, `rag/filetypes`, `rag/parsing`, `rag/pipeline` |
| `rag/model_service.py` | `rag/model_service/backends`, `rag/model_service/main` |
| `rag/retrieve.py` | `rag/bm25`, `rag/retrieval`, `chat/prompts`, `rag/techniques`, `rag/adaptive` |
| `rag/routes.py` | `rag/routes_materials`, `rag/routes_models` |

Two functions moved on purpose: `local_zone` and `local_today` (time-zone helpers) went from the planner to
`backend/core.py`, because the planner, the quizzes and the calendar all use them and would otherwise
import each other.

## Names that had to change

When two old files defined the same name, the merged module needs two names. The first keeps its name;
the others got a suffix. Route handlers never change name (so OpenAPI operation ids are identical).
Loggers keep their old logger names (`mindnest.chat`, ...); only the Python variables differ.

| Old file | Renamed |
| --- | --- |

| `accounts/adminctl` | `main` -> `adminctl_main` |
| `accounts/routes_admin` | `router` -> `router_admin`, `log` -> `logger` |
| `accounts/routes_auth` | `router` -> `router_auth`, `StatusOut` -> `StatusOut_auth` |
| `accounts/routes_google` | `router` -> `router_google`, `log` -> `logger_google` |
| `agents/context` | `logger` -> `logger_agent` |
| `agents/llmutil` | `logger` -> `logger_agent` |
| `agents/observe` | `logger` -> `logger_observe` |
| `agents/registry` | `Prepared` -> `PreparedAgent` |
| `agents/runs` | `STATUSES` -> `STATUSES_runs` |
| `agents/specialists/calendar` | `ROLE` -> `ROLE_calendar`, `AddArgs` -> `AddArgs_calendar`, `prepare` -> `prepare_calendar` |
| `agents/specialists/direct` | `ROLE` -> `ROLE_direct`, `prepare` -> `prepare_direct` |
| `agents/specialists/materials` | `ROLE` -> `ROLE_materials`, `prepare` -> `prepare_materials`, `ListArgs` -> `ListArgs_materials` |
| `agents/specialists/planner` | `ROLE` -> `ROLE_planner`, `_subject_id` -> `_subject_id_planner`, `prepare` -> `prepare_planner` |
| `agents/specialists/quiz` | `ROLE` -> `ROLE_quiz`, `prepare` -> `prepare_quiz` |
| `agents/specialists/study` | `prepare` -> `prepare_study` |
| `agents/tools` | `logger` -> `logger_agent` |
| `api/ratelimit` | `logger` -> `logger_ratelimit` |
| `api/vault` | `encrypt` -> `encrypt_vault`, `decrypt` -> `decrypt_vault` |
| `assignments/routes_workspace` | `router` -> `router_workspace` |
| `calendar/gateway` | `log` -> `logger` |
| `calendar/mcp_server/server` | `log` -> `logger_calendar_mcp` |
| `calendar/routes_events` | `router` -> `router_events` |
| `calendar/routes_gcal` | `log` -> `logger` |
| `chat/memory` | `logger` -> `logger_memory` |
| `chat/routes` | `logger` -> `logger_chat` |
| `chat/routes_extras` | `router` -> `router_extras`, `logger` -> `logger_chat` |
| `core/storagesync` | `main` -> `storagesync_main` |
| `dashboard/logic` | `days_left` -> `logic_days_left` |
| `dashboard/routes` | `ASSIGNMENT_WINDOW_DAYS` -> `ASSIGNMENT_WINDOW_DAYS_routes` |
| `evaluation/rag_ablation/ai_stages` | `run` -> `ai_stages_run` |
| `evaluation/rag_ablation/pipeline` | `ladder` -> `ladder_pipeline` |
| `evaluation/rag_ablation/report_pipeline` | `render` -> `render_report_pipeline` |
| `groups/routes` | `log` -> `logger` |
| `groups/routes_collab` | `router` -> `router_collab` |
| `library/routes` | `log` -> `logger` |
| `llm/calls` | `logger` -> `logger_jobs` |
| `llm/providers` | `logger` -> `logger_llm` |
| `quizzes/routes_exam` | `router` -> `router_exam` |
| `rag/adaptive` | `logger` -> `logger_adaptive` |
| `rag/pipeline` | `logger` -> `logger_ingest` |
| `rag/routes_models` | `router` -> `router_models`, `log` -> `logger_status` |
| `rag/techniques` | `confidence` -> `techniques_confidence`, `verdict` -> `techniques_verdict` |
| `safety/guardrails/rules` | `_I` -> `_I_rules`, `_URL` -> `_URL_rules` |
| `safety/store` | `logger` -> `logger_safety` |
| `subjects/routes_course_tabs` | `router` -> `router_course_tabs` |
| `subjects/routes_courses` | `course_progress` -> `course_progress_courses`, `router` -> `router_courses` |

The one schema name that changed in the OpenAPI contract is `StatusOut` of the sign-in routes
(now `StatusOut_auth`); the web client does not use it.

## Checked

* Every module imports on its own in a fresh interpreter (no import cycles).
* `ruff check .` passes (it had 8 findings before; 7 disappeared with the merge, 1 was fixed).
* `mypy backend rag agentic` reports the same 3 findings as before (all in code that did not change).
* The full test suite, against Postgres with pgvector and all 27 migrations: the same tests pass and the same
  10 tests fail with the same errors as before the restructure (they fail identically on the old layout). One test that failed before (`test_compression_by_meaning_uses_the_reranker_on_sentences`)
  now passes.
* OpenAPI: 203 operations, identical paths, methods and operation ids; `python -m rag.evaluation verify`
  and `python -m agentic.evaluation offline` give the same results as the old commands; the API, the calendar
  MCP server and the Celery task list start and register the same names.

## Not done

* The tests were moved, not merged (one file per feature would have meant merging fixtures).
* The web app was renamed to `ui/`, not merged: Next.js needs its `page.tsx` and `layout.tsx` files, and the app has no
  tests to prove a merge safe.
* `ops/docs/restructure-2026-12-02.md`, the ADRs, the evaluation reports and `evaluation-history.md` describe the
  layout of their day and were left as written.

## Config folder

Settings and stack definitions now live in `config/`. What changed in how you run things:

| Before | Now |
| --- | --- |
| `docker compose up --build` | `docker compose -f config/compose.yaml up --build` (the stack keeps its project name, so existing volumes are reused) |
| `alembic upgrade head` | `alembic -c config/alembic.ini upgrade head` |
| `cp .env.example .env` | `cp config/.env.example config/.env` (the app reads `config/.env` from any folder) |
| `cp .env.production.example .env.production` | `cp config/.env.production.example config/.env.production` (`ops/scripts/prod.sh` and `prodcheck.py` use it) |
| `.dockerignore` | `ops/infra/docker/<name>.Dockerfile.dockerignore`, one next to each Dockerfile (BuildKit reads it there) |

Files that must stay at the root because the tools look for them there: `pyproject.toml`, `README.md`, `LICENSE`, `.gitignore`, `.gitattributes`, `.editorconfig`, `.github/`.

`ops/scripts/run.ps1` wraps the commands above for Windows: `up`, `down`, `status`, `logs`, `restart`, `models`, `migrate`, `admin`, `test`, `check`, `eval`.
