# Restructure of 2026-12-02

> **Update 2026-12-04:** the retrieval half of `mindnest.evaluation` named below (`datasets`, `rag_metrics`, `rag_runner`, `routes`), its worker task, the `eval-worker` service and the old retrieval tables were removed. The retrieval lab is now `mindnest.evaluation.rag_ablation` (see `evals/README.md`). `agent_eval` is unchanged.

The repository was reorganised from `libs/`, `services/`, `apps/web`, `packages/` into
`backend/` (one Python package, one folder per system) and `frontend/` (feature folders). Files were
moved without changing their code; only imports and path references were rewritten.

## Python: old module to new module

| System | Old | New |
| --- | --- | --- |
| core | `mindnest_core.{settings,db,storage,storagesync,vault,prodcheck}` | `mindnest.core.*` |
| safety | `mindnest_core.{aisafety,redact,safetystore}`, `mindnest_agents.guardrails` | `mindnest.safety.{aisafety,redact,store,guardrails}` |
| rag | `mindnest_core.{bm25,filetypes}`, worker `{parsing,chunking,language,pipeline}`, api `retrieval`, `mindnest_models` | `mindnest.rag.*`, `mindnest.rag.model_service.*` |
| llm | api `llm`, worker `llmcalls`, route `providers` | `mindnest.llm.{providers,calls,routes}` |
| agents | `mindnest_agents.*` (not guardrails/evaluation), `mindnest_api.agent.*`, `mindnest_api.agent.agents.*` | `mindnest.agents.*`, `mindnest.agents.specialists.*` |
| evaluation | `evaldata`, `evalmetrics`, worker `evaluation`, route `evaluation`, `mindnest_agents.evaluation` | `mindnest.evaluation.{datasets,rag_metrics,rag_runner,routes,agent_eval}` |
| calendar | `calevent`, `calsync`, `googlecalendar`, `mcptoken`, `calendar_gateway`, 3 routes, `mindnest_calendar_mcp` | `mindnest.calendar.*`, `mindnest.calendar.mcp_server` |
| accounts | `adminctl`, `googleoauth`, api `security`, routes auth/account/me/google_auth/admin | `mindnest.accounts.*` |
| features | `<x>logic`, routes, worker jobs for chat, quizzes, assignments, groups, planner, library, subjects, dashboard | `mindnest.<x>.{logic,routes*,...}` |
| api, worker | `mindnest_api.*` shell modules, `mindnest_worker.{app,tasks}` | `mindnest.api.*`, `mindnest.worker.*` |

Other moves: `infra/migrations` to `backend/migrations`; tests to `backend/tests/{unit,api,agents,worker,models}`;
root `conftest.py` to `backend/tests/conftest.py`; `packages/contracts` to `backend/contracts/`; `DOC.md` to `docs/`, `CONTRIBUTING.md` and `SECURITY.md` to `.github/`; root `package.json`, `pnpm-workspace.yaml` and `pnpm-lock.yaml` into `frontend/` (the pnpm workspace is gone; use `cd frontend && pnpm ...`);
`apps/web` to `frontend/` (now a standalone pnpm project) with `src/features/<area>/{components,hooks,lib}` and
`src/shared/{ui,shell,motion,components,lib,i18n}`; the 22 one-off `apply-*`/`redesign`/`prune`
scripts to `scripts/archive/`; `INTERVIEW.md`, `TOOLS_CODE.md` and `Claude outputs/` to `docs/learning/`.

## Things that changed besides paths

* `pyproject.toml`: `packages.find` over `backend/`, `testpaths = ["backend/tests"]`, `mypy_path = "backend"`.
* `mypy -p mindnest` replaces the five `-p` flags (CI, `scripts/check.ps1`, README, CONTRIBUTING).
* Commands: `python -m mindnest.evaluation.agent_eval ...`, `python -m mindnest.calendar.mcp_server`,
  `uvicorn mindnest.api.main:app`, `celery -A mindnest.worker.app:celery_app`.
* `backend/contracts/openapi.json`: FastAPI names clashing models after their module, so those schema names
  changed (`mindnest_api__routes__quizzes__ResultOut` is now `mindnest__quizzes__routes__ResultOut`).
  The file was rewritten to match; `python scripts/export_openapi.py --check` is the authority.
* Celery task names (`mindnest.ingest_material` and the rest), logger names (`mindnest.*`) and database
  objects are unchanged.

## Deleted after approval (2026-12-02)

Everything in this table was removed, except that `docs/reports/` kept its newest live and offline run.

| Candidate | Why |
| --- | --- |
| `libs/`, `services/`, `apps/`, `packages/`, `infra/migrations/`, `Claude outputs/` | Empty folders left behind (only `__pycache__`). |
| `_to_delete/` (13 MB) | Already git-ignored; holds old backups and a stale copy of the web app. |
| `mindnest.egg-info/`, `__pycache__/`, `.pytest_cache/` | Generated; `pip install -e .` recreates the first. |
| `.git/stale-HEAD-lock-2026-12-02`, `.git/stale-main-lock-2026-12-02` | Lock files git left behind; harmless. |
| `scripts/archive/` (22 scripts) | Patch scripts that delivered earlier redesigns; all applied. |
| `scripts/clean-repo.ps1` | One-off cleanup tool; its list of targets is now archived. |
| `docs/reports/` (44 files, 416 KB) | Generated reports; keep the newest few (`agents-live-20261031-123951`, `agents-offline-20261031-125854`) and drop the rest. |
| `.gitkeep` in `backend/migrations/versions`, `docs/runbooks`, `evals/datasets` | Folders are not empty. `evals/suites/.gitkeep` keeps an empty folder. |
| `frontend/src/features/dashboard/components/schedule-list.tsx`, `frontend/src/shared/lib/text-diff.ts` | No other file imports them. |
| `frontend/DESIGN.md` | Brief written for parallel workers (mentions `/home/claude/work`, `/tmp/restart_api.sh`). |

No Python module is unreferenced: the six that nothing imports are entry points (`__main__`,
`adminctl`, `prodcheck`, `storagesync`, `model_service.main`, `agent_eval.__main__`).

## Second pass: fewer, fuller files (2026-12-02)

Small files were merged so each folder holds a handful of files instead of dozens. Code was moved, not changed.

| Merged into | Absorbed |
| --- | --- |
| `planner/logic.py` | `taskstate.py` |
| `safety/aisafety.py` | `redact.py` |
| `rag/chunking.py` | `language.py` |
| `dashboard/routes.py` | `routes_stats.py`, `routes_notifications.py` (routers now `stats_router`, `notifications_router`) |
| `accounts/routes_account.py` | `routes_me.py` (router now `me_router`) |
| `calendar/routes_gcal.py` | `routes_google.py` (router now `google_router`) |
| `rag/routes_materials.py` | `routes_search.py` (router now `search_router`) |
| `frontend/src/shared/ui/` | `primitives.tsx` (server-safe) and `interactive.tsx` (client); `index.ts` re-exports both |
| `frontend/src/shared/motion/` | `motion.tsx` |
| `frontend/src/shared/components/` | `common.tsx` (server) and `interactive.tsx` (client) |
| `frontend/src/shared/shell/` | `navigation.tsx` (breadcrumbs, hub tabs, page frame) |
| `shared/i18n/translate.ts`, `features/{groups,planner,chat}/lib/<name>.ts`, `features/{auth,landing,evaluation}/components/` | one file per feature where the pieces were tiny |

Also removed: 18 docstring-only `__init__.py` files (`backend/mindnest` is now a namespace package, so
`pyproject.toml` has `namespaces = true` and mypy `namespace_packages` and `explicit_package_bases`).

Rules kept: files with and without `"use client"` are never mixed, so server code never imports values from a
client module; `shell/course.ts` stays separate because server pages read `COURSE_COOKIE` from it.
Large route files (chat, quizzes, assignments, groups, planner, library) were left alone: merging them would
make 1,000-line files for no gain.

## After pulling this change

```
pip install -e ".[dev]"            # package layout changed; reinstall
ruff check . && mypy -p mindnest && pytest
alembic upgrade head
python scripts/export_openapi.py --check
(cd frontend && pnpm install && pnpm typecheck && pnpm build)
docker compose build
```
