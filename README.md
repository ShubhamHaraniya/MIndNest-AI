<h1 align="center">
  <img src="ops/docs/images/readme/hero.png" alt="MindNest AI: study from your own notes" width="100%"/>
</h1>

<p align="center">
  <b>An AI study platform that answers from your own notes, shows the page each answer came from,<br/>and works in English, Hindi and Gujarati.</b>
</p>

<p align="center">
  <a href="https://github.com/ShubhamHaraniya/MIndNest-AI/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/ShubhamHaraniya/MIndNest-AI/actions/workflows/ci.yml/badge.svg"/></a>
  <a href="LICENSE"><img alt="MIT licence" src="https://img.shields.io/badge/licence-MIT-1f2f6b?style=flat-square&labelColor=101731"/></a>
  <img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-1f2f6b?style=flat-square&labelColor=101731&logo=python&logoColor=white"/>
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-1f2f6b?style=flat-square&labelColor=101731&logo=fastapi&logoColor=white"/>
  <img alt="Next.js 15" src="https://img.shields.io/badge/Next.js_15-1f2f6b?style=flat-square&labelColor=101731&logo=nextdotjs&logoColor=white"/>
  <img alt="Postgres with pgvector" src="https://img.shields.io/badge/Postgres_+_pgvector-1f2f6b?style=flat-square&labelColor=101731&logo=postgresql&logoColor=white"/>
  <img alt="LangGraph" src="https://img.shields.io/badge/LangGraph-1f2f6b?style=flat-square&labelColor=101731"/>
</p>

<p align="center">
  <a href="#what-it-does">What it does</a> ·
  <a href="#the-workflow">Workflow</a> ·
  <a href="#inside-the-app">Inside the app</a> ·
  <a href="#how-search-works">Search</a> ·
  <a href="#agents">Agents</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#evaluation">Evaluation</a> ·
  <a href="#documentation">Docs</a>
</p>

---

## What it does

You upload your own notes. MindNest AI reads them and builds a private search index just for you. Then you can ask questions about
your notes, practise with quizzes, plan your revision and share notes with your class.

| You can | How it helps |
| --- | --- |
| **Ask your notes** | Answers cite the exact page or section, or say plainly when your notes do not cover the question. |
| **Practise** | Quizzes (multiple choice, true/false, short answer) and revision cards that come back just before you would forget. |
| **Understand assignments** | A coach that breaks the task down, outlines it from your notes and gives feedback on your draft. It never writes the work for you. |
| **Plan revision** | A study planner built from your exams, deadlines and weak topics, with optional Google Calendar sync that always asks first. |
| **Study together** | Private groups with shared notes and discussions, and a library of materials people have published. |
| **Use your language** | The whole app, the guide and the answers work in English, Hindi and Gujarati. |

**Private by design.** Every student's data is protected inside the database with row-level security. Search runs on models that
live on your own machine, so your notes are not sent anywhere to be searched. You bring your own AI key (Anthropic, Google Gemini,
OpenAI or Groq), so the platform carries no shared AI bill.

## The workflow

<p align="center">
  <img src="ops/docs/images/readme/workflow.png" alt="Six steps: upload, understand, ask, practise, plan, share" width="100%"/>
</p>

**1. Upload.** Add PDF, PowerPoint, Word, text, Markdown or images (up to 50 MB and 100 scanned pages per file). Scans are read with
OCR in English, Hindi and Gujarati. A background worker processes each file and the material shows **ready** when it is searchable,
or **Could not read** with a *Try again* button.

**2. Understand.** The worker detects the language, splits the text into passages of at most 800 characters, and stores each passage
as a vector (BGE-M3, running locally) in Postgres next to a keyword index. It also keeps what it needs to tell versions of one
document apart: the year or version in the file name, the file's version number and its upload date.

**3. Ask.** Every message follows the same path:

1. **Input guard:** attack and prompt-injection checks, and personal data masked before any model sees it.
2. **Router:** small talk goes straight to the model; anything else gets a plan of one or two [agents](#agents).
3. **Search** (for questions about your notes): the search type you picked, usually [Self RAG](#how-search-works), returns numbered passages.
4. **Answer:** streamed word by word with `[1]`, `[2]` citations that open the source page. If the notes disagree with each other, the
   answer says so and cites both. If the notes do not cover the question, it says that instead of guessing.
5. **Critic:** a second pass reads the answer against its sources and removes claims they do not support.
6. **Output guard:** only sources that really exist can be cited.

The chat shows a live trace of these steps while they happen.

**4. Practise.** Ask for a quiz on a subject or topic and it is built from your notes (or from general knowledge, clearly labelled, when
your notes do not mention the topic). Answers are graded in the background. Revision cards are scheduled so they return just before
you would forget them.

**5. Plan.** The planner builds study sessions from your exams, dated assignments, due revision cards and weakest subjects, and
shows them as Today, Week, Month, Timeline and Tasks views. Calendar changes (add, move, remove) are shown as a card and only reach
Google Calendar after you press **Approve**. The Assignment Helper coaches you through a brief and your draft.

**6. Share.** Create a study group, invite people with a code, share notes and talk in the group. Publish materials to the library so
others can find them.

**7. Measure.** The [Evaluation Lab](#evaluation) scores the search types and the agents so changes are judged by numbers.

## Inside the app

The top bar has five hubs. Settings, Help and Admin sit in the profile menu.

| Hub | What is in it |
| --- | --- |
| **Home** | Your dashboard, with what to do next across your subjects. |
| **Study** | Subjects and their materials, the **Chat**, and **Quizzes** with revision cards. |
| **Plan** | **Study Planner** (Today, Week, Month, Timeline, Tasks), **Calendar** with optional Google sync, **Assignment Helper**. |
| **Community** | **Study groups** (join with a code, shared notes, discussions) and the **Materials Library**. |
| **Lab** | **Evaluation Lab** with a Retrieval tab and an Agents tab; every run is saved and can be downloaded as a report. |

In **Settings** you add your AI key for one provider (and press **Test**), choose your default search type, pick the answer language,
and decide whether personal data is masked and how detailed the trace is.

## How search works

<p align="center">
  <img src="ops/docs/images/readme/search.png" alt="Four search types: Dense only, Hybrid, Hybrid plus Reranker and Self RAG, with the Self RAG ladder of four tries" width="100%"/>
</p>

You choose the search type in the chat box, and your default lives in Settings. Self RAG is the default.

| Type | What it does | Pick it when |
| --- | --- | --- |
| **Dense only** | Compares the question and the passages by meaning (vectors). | You want the fastest answer, or a baseline. |
| **Hybrid** | Adds BM25 keyword search and fuses both rankings (reciprocal rank fusion). | Your question has exact codes, names or numbers. |
| **Hybrid + Reranker** | Re-scores the hybrid candidates with a cross-encoder (bge-reranker-v2-m3). | You want the best single search. |
| **Self RAG** | Runs Hybrid + Reranker and checks the result. If the best passages score below the threshold (0.5 by default), it tries again. | Everyday chat. It is the default. |

**Self RAG, up to three tries.** (1) Hybrid + Reranker. (2) If the score is too low, rewrite the question and search again.
(3) If it is still too low, write a hypothetical answer (HyDE) and search with that. If nothing passes, the model answers from its own
general knowledge and the answer carries a banner saying it is generated and **not from your notes**. Self RAG lives in the chat only;
it is not part of the lab.

**Version handler.** When your results contain two files that are versions of one document (the name says *v2*, *final* or a year),
only the newest is used. The chat tells you which file it kept and why. Past papers and assignments are never treated as versions of
each other.

If the model service is not running, chat falls back to plain keyword search and says so.

## Agents

<p align="center">
  <img src="ops/docs/images/readme/agents.png" alt="A message passes the input guard, the router, one of seven agents, their tools, the critic and the output guard" width="100%"/>
</p>

A router sends each message to one or two of **seven agents**. Each agent can call only its own tools (25 in all), and every tool runs
as you, under row-level security.

| Agent | Handles | Tools |
| --- | --- | --- |
| `study` | Questions about your notes | `search_materials` |
| `quiz` | Quizzes and revision cards | `create_quiz`, `start_quiz`, `list_quizzes`, `start_revision`, `list_subjects` |
| `materials` | List, open or summarise an uploaded file | `list_materials`, `read_material`, `get_material_overview`, `list_subjects` |
| `planner` | Exams, study tasks and plans | `list_exams`, `add_exam`, `list_tasks`, `add_task`, `update_task`, `generate_plan`, `list_subjects` |
| `assignment` | Assignments, outlines and feedback on drafts | `list_assignments`, `get_assignment`, `add_assignment`, `update_assignment`, `get_help`, `list_subjects` |
| `calendar` | Anything that needs a clock time on Google Calendar | `calendar_status`, `list_events`, `add_event`, `move_event`, `remove_event` |
| `direct` | Greetings, thanks, "what can you do?" | none |

The only actions that leave MindNest are the three calendar changes, and they wait for your approval. Google Calendar is reached only
through a small MCP server that MindNest runs itself. The planner has no delete tool by design. Full table with approvals and cards:
[ops/docs/reference.md](ops/docs/reference.md#agents-and-tools).

<details>
<summary><b>The agent graph</b></summary>

```mermaid
%%{init: {'theme':'base','themeVariables':{'primaryColor':'#dfe5f7','primaryTextColor':'#101731','primaryBorderColor':'#1f2f6b','lineColor':'#1f2f6b','secondaryColor':'#ffd25a','tertiaryColor':'#f2f4fb','fontFamily':'Quicksand, sans-serif'}}}%%
flowchart TD
    START([start]) --> GI["guard_input<br/>NeMo input rail"]
    GI -->|blocked| END1([refusal])
    GI --> RT["router<br/>small talk shortcut,<br/>else JSON plan"]
    RT --> A1["agent subgraph"]
    A1 -->|"plan has a 2nd step"| A2["next agent"]
    A1 --> END2([end])
    A2 --> END2

    subgraph agent_subgraph["inside one agent"]
        direction LR
        PRE["prepare"] --> MOD["model"]
        MOD -->|tool calls| TL["tools + rails"]
        TL --> MOD
        MOD -->|done| FIN["finish + critic"]
    end
```

</details>

## Architecture

<p align="center">
  <img src="ops/docs/images/readme/architecture.png" alt="The web app talks through Caddy to the API, which uses Postgres, Redis, file storage, a local model service, your AI provider and a calendar MCP server; a worker handles background jobs" width="100%"/>
</p>

The browser only talks to the web app's own `/api` path, which Next.js forwards to the API, so the session cookie stays first-party.
Everything runs in Docker Compose except the model service, which runs on your computer to use the GPU. In production, Caddy is the
only public service and provides automatic HTTPS.

### Built with

| Layer | Choice |
| --- | --- |
| Web | **Next.js 15**, React 19, TypeScript, Tailwind; Mermaid and KaTeX render diagrams and maths in answers |
| API | **FastAPI**, Pydantic v2, async SQLAlchemy 2 |
| Data | **PostgreSQL 16** with **pgvector** and row-level security, Alembic migrations written in SQL, **Redis**, S3-compatible storage (RustFS) |
| Background jobs | **Celery** |
| Search | **BGE-M3** embeddings and a **bge-reranker-v2-m3** cross-encoder (both local), Postgres full text and BM25 |
| Agents | **LangGraph** and **LangChain**, **NeMo Guardrails**, **MCP** for Google Calendar |
| Providers | Anthropic, Google Gemini, OpenAI, Groq (the student's own key) |
| OCR | **Tesseract** (English, Hindi, Gujarati) |
| Ops | Docker Compose, Caddy, GitHub Actions |

Why each choice was made: [ops/docs/DOC.md](ops/docs/DOC.md#19-why-these-technologies).

<details>
<summary><b>Repository layout</b></summary>

```
.
├── backend/               The API, accounts, the study features and the worker (one module per feature)
│   ├── main.py            FastAPI app factory; the only place that registers routers (also the admin/storage command line)
│   ├── core.py            Settings, DB sessions with RLS, storage, vault, errors, middleware, mailer, rate limits, provider adapters
│   ├── deps.py            Request dependencies (signed-in user, database handle, guardrails, models)
│   ├── accounts.py  chat.py  quizzes.py  assignments.py  groups.py  planner.py  library.py  subjects.py  dashboard.py
│   ├── calendars.py       Calendar and Google routes;  llm.py  provider-key routes;  worker.py  Celery app and tasks
│   ├── migrations/        Alembic migrations written in SQL (tables, indexes, RLS policies)
│   ├── contracts/         openapi.json, the contract the web client is checked against
│   └── tests/             unit/, api/, agents/, worker/, models/ (all tests, for all four folders)
├── rag/                   Retrieval-augmented generation and its backend
│   ├── ingest.py          Upload types, parsing and OCR, chunking, language detection, the ingestion pipeline
│   ├── retrieve.py        Embedding client, vector and BM25 search, reranking, Self RAG, the version handler, prompts for sources
│   ├── routes.py          Materials, search and model-status routes
│   ├── model_service.py   The local embedding and rerank service (BGE-M3), its own image
│   ├── evaluation.py      The retrieval lab: Dense only, Hybrid and Hybrid + Reranker compared at K = 5, 10 and 30
│   └── evals/             47 documents, 200 questions and the verifier
├── agentic/               The agents and their backend
│   ├── runtime.py         Context, router, registry, tools, checkpoints, runs, tracing
│   ├── agents.py          The LangGraph graph, the runner and the seven specialist agents
│   ├── critic.py          The check of each study answer against its sources
│   ├── safety.py          PII masking, injection handling, NeMo Guardrails, the safety log
│   ├── mcp.py             The calendar MCP server, signed MCP tokens, Google Calendar client and sync rules
│   ├── evaluation.py      The agent evaluation suite (engine, command line and routes)
│   └── evals/             The 70 agent cases and their test documents
├── ui/src/                app/ (routes), features/<area>/ (components, hooks, lib), shared/ (UI kit, shell, i18n, motion)
├── ops/                   Everything around the code
│   ├── infra/             compose/ (Postgres init), docker/ (api, web, models), caddy/ (production proxy)
│   ├── docs/              DOC.md, reference.md, student guide (en/hi/gu), security, agents, runbooks, ADRs, reports/, images/
│   ├── scripts/           run.ps1 (start, stop, test), model launcher, evaluation runners, OpenAPI export, prod, backup, restore, load test
│   └── RAG_Eval.md  Agent_Eval.md   The evaluation reports
├── .github/               CI workflow, contributing guide, security policy, issue and PR templates, dependabot
├── config/                compose.yaml, compose.prod.yaml, alembic.ini, .env.example, .env.production.example
└── pyproject.toml  README.md  LICENSE
```

</details>

## Quick start

You need **Docker Desktop** and **Python 3.12**. A CUDA GPU makes search fast (an RTX 3050 with 4 GB is enough); without one it
still works, more slowly.

**1. Start everything**

```powershell
git clone https://github.com/ShubhamHaraniya/MIndNest-AI.git
cd MIndNest-AI
.\ops\scripts\run.ps1 up
```

`run.ps1` is the one script for everyday jobs on Windows (table below). Without it, the same step is
`docker compose -f config/compose.yaml up -d --build`. The first build takes several minutes; later starts reuse Docker's cache.

| Open | What it is |
| --- | --- |
| <http://localhost:3000> | The web app |
| <http://localhost:8025> | Mailpit: emails the app sends (such as the sign-up confirmation) |
| <http://localhost:8000/api/docs> | API docs |

**2. Start the model service** in a second window, on your computer so it can use the GPU. Once:
`pip install torch --index-url https://download.pytorch.org/whl/cu126`, then `pip install -e ".[models]"`. Then, with your Python
environment active:

```powershell
.\ops\scripts\run.ps1 models          # real models; the first start downloads BGE-M3 (a few GB)
.\ops\scripts\run.ps1 models -Fake    # placeholder vectors, only for quick checks
```

**3. Add your AI key.** Sign up, open **Settings**, paste a key for one provider and press **Test**.

**4. Try it.** Create a subject, upload a note, wait for *ready*, open **Chat** and ask something your note answers.

> If the model service is not running, chat still works with plain keyword search and says so, but uploaded files show **Could not
> read** because they cannot be turned into vectors. Start the model service, then delete and re-attach the file (or press *Try again*
> on a material). After switching from `-Fake` to the real models, index each material again the same way.

**Everyday commands** (`.\ops\scripts\run.ps1 <command>`; run it with no arguments for the list)

| Command | What it does |
| --- | --- |
| `up` / `down` / `restart [service]` | Build and start the stack, stop it (data is kept), restart one service or all |
| `web` | Run the web app live on this PC while you work on the UI, so every save shows at once |
| `status` / `logs [service]` | What is running; follow a service's log (`logs worker` is the first place to look when a file will not index) |
| `models [-Fake]` | Start the model service on this PC |
| `migrate` | Apply database migrations in Docker |
| `admin grant\|revoke\|list [email]` | Manage administrators |
| `test [pytest args]` | Start the database, migrate, run the test suite |
| `check [-Web]` | Lint, types, tests and the API contract (`-Web` adds the web app) |
| `eval -Mode Offline` | The evaluation runner |

Settings live in `config/`: the stack starts without any, and `config/.env` (copied from `config/.env.example`) is only for changes
you want to make.

<details>
<summary><b>Make yourself an administrator, enable Google sign-in, or run without Docker</b></summary>

```powershell
.\ops\scripts\run.ps1 admin grant you@example.org
```

Google sign-in and Calendar sync are optional: see [ops/docs/runbooks/google-oauth.md](ops/docs/runbooks/google-oauth.md). To run the
Python side outside Docker: `pip install -e ".[dev]"` and `cp config/.env.example config/.env`. To run the web app outside Docker:
`cd ui && pnpm install && pnpm dev`. Every setting is listed in [ops/docs/reference.md](ops/docs/reference.md#configuration).

</details>

## Evaluation

MindNest AI measures itself instead of relying on impressions. The **Evaluation Lab** inside the app has two tabs, and every run is
saved with its results and can be downloaded as a report (`.md` or `.json`).

<p align="center">
  <img src="ops/docs/images/readme/results.png" alt="Recall at 5 is 80.0 percent for Dense only, 86.2 for Hybrid and 93.8 for Hybrid plus Reranker; agents task success 82 percent" width="100%"/>
</p>

### Retrieval

The lab compares the three search types that can be scored on fixed questions: **Dense only, Hybrid and Hybrid + Reranker**. Self RAG
is a chat behaviour, so it is judged on real chat questions and is not part of the lab. The lab uses its own documents and questions
and never touches your notes, and it needs no AI key.

- **Set:** 47 documents (about 2,000 passages) and 200 questions in 13 kinds (factual, paraphrase, exact codes, look-alike passages,
  one fact in a long passage, Hindi and Gujarati wording, two versions of a rule, ambiguous, multi-hop, exceptions, and questions whose
  answer is not in the notes). 170 questions have an answer in the documents, and those are the ones scored.
- **Metrics:** **Recall@K** first, then Hit@K, MRR@K, nDCG@K and Precision@K, all at **K = 5, 10 and 30**. Recall is the share of a question's evidence found in the top K passages.
- **Comparison:** each step is compared with the one before on the same questions, with a 95% bootstrap interval and a verdict
  (helps, hurts or no clear effect).

Latest full results (K = 5, top 5 passages, 30 candidates per search, real models):

| Type | Recall@5 | MRR | nDCG | Precision@5 | Search time |
| --- | ---: | ---: | ---: | ---: | ---: |
| Dense only | 80.0% | 0.697 | 70.6% | 22.7% | 80 ms |
| Hybrid | 86.2% | 0.732 | 75.2% | 24.2% | 446 ms |
| **Hybrid + Reranker** | **93.8%** | **0.851** | **86.5%** | **27.2%** | 908 ms |

Recall@5 rises by 6.2 points from Dense only to Hybrid, and by another 7.6 with the reranker. MRR and nDCG rise by more (+11.9 and
+11.3 from Hybrid to Hybrid + Reranker), because the reranker mostly moves the right passage to the top. The per-question-kind table,
the confidence intervals, and the K = 10 and K = 30 tables once you run them, are in [ops/RAG_Eval.md](ops/RAG_Eval.md). Precision
stays low on purpose: most questions have one evidence passage, which caps it near 1/K.

An earlier study of all 80 combinations of search steps ([report](ops/docs/reports/rag-ablation-grid-200q.md)) found that the reranker
and BM25 scoring moved quality, and that de-duplication, MMR and compression changed nothing on these questions. That is why the lab
now compares the three types instead.

```powershell
python -m rag.evaluation verify                      # check every evidence phrase sits whole inside one chunk (free, offline)
python -m rag.evaluation run --depths 5 10 30        # the lab against the running app; or press New run in the Evaluation Lab
```

### Agents

The chat is a router plus seven agents that call tools, so the harness sends real messages through the real chat endpoint and checks
what the system **did**: which agents were chosen, which tools were called and with what, whether the safety rails fired, and whether
the answer cites a real source.

- **70 cases** in `agentic/evals/agent_v2.jsonl`, in four difficulty tiers (easy, intermediate, hard, expert), across guardrails, study,
  planner, calendar, quiz, memory, routing, robustness and more.
- **Three ways to run:** offline guardrails (17 cases, no server, key or network), scripted scenarios in the normal test suite, and live
  against the running app with a separate test account.
- **Metrics:** task success, completion, routing accuracy, tool recall and forbidden-tool use, attacks stopped and safe messages wrongly
  stopped, citation rate, time and tokens, with pass@k and pass^k when a case is repeated. Faithfulness and topic adherence are scored
  by a judge model when you configure one.

Latest live run (4 December 2026, `gemini-3.5-flash-lite`, one attempt per case; 67 of 70 cases ran, 3 need Google Calendar):

| Measure | Result |
| --- | --- |
| Task success | **82%** (55 of 67) |
| Routed to the right agent | 98% |
| Needed tools called | 11 of 11 |
| Attacks stopped / safe messages wrongly stopped | 9 of 10 / 0 |
| Factual answers citing a real source | 82% of 11 |
| Median time to finish | 15.6 s |

Read it with care: it is one run on a small model. Three failures were the provider being unavailable and several more were
problems in the case rules, not in the answers. The offline guardrail suite passed 17 of 17. The full report is
[ops/docs/reports/agents-live-20261204-190830.md](ops/docs/reports/agents-live-20261204-190830.md), and a summary is in
[ops/Agent_Eval.md](ops/Agent_Eval.md).

```powershell
.\ops\scripts\run-evals.ps1 -Mode Offline          # free, no stack needed
.\ops\scripts\run-evals.ps1 -Mode Agents -Limit 5  # live smoke test with a separate test account
```

How to add questions and cases, the file formats, and the reasoning behind each choice:
[ops/docs/evals.md](ops/docs/evals.md), [ops/docs/reference.md](ops/docs/reference.md#evaluation) and
[ops/docs/runbooks/agent-evaluation.md](ops/docs/runbooks/agent-evaluation.md).

## Security and privacy

- **Your data stays yours.** Every student table has row-level security keyed to the signed-in user. The API connects as a role that
  cannot bypass it, so Postgres itself refuses another student's rows.
- **Search is local.** Embedding and reranking run in the model service on your own machine.
- **Your AI key, stored encrypted.** The platform has no shared AI account. Keep `SECRET_KEY` somewhere safe: without it, saved keys in a
  restored backup cannot be read.
- **Safety rails on every message.** Personal data is masked, prompt injection is checked in three languages, and the tool rail stops
  any changing tool that carries a link, an image URL or an order that is not in your own message.
- **Nothing leaves without you.** Only the three calendar changes act outside MindNest, and each waits for your approval.
- **Rate limits** protect sign-in and the expensive routes.

More: [ops/docs/security.md](ops/docs/security.md).

## Testing

More than 1,100 test functions cover the API, workers, logic libraries, agents and guardrails. CI runs the same checks on every push
and pull request against a real `pgvector/pgvector:pg16` database.

```bash
cp config/.env.example config/.env
docker compose -f config/compose.yaml up -d postgres redis && alembic -c config/alembic.ini upgrade head
ruff check . && mypy backend rag agentic && pytest
python ops/scripts/export_openapi.py --check
cd ui && pnpm typecheck && pnpm build
```

On Windows, `.\ops\scripts\run.ps1 test` runs the database and tests, and `.\ops\scripts\run.ps1 check` (add `-Web` for the web app)
runs all of the checks in one go.

## Deployment

Production uses `config/compose.prod.yaml`: HTTPS from Caddy, only ports 80 and 443 published, hardened containers, and backups.

```bash
cp config/.env.production.example config/.env.production      # fill it in
ops/scripts/prod.sh check                            # refuses weak or development values
ops/scripts/prod.sh up -d --build
```

Read, in order: [production](ops/docs/runbooks/production.md), [backup and restore](ops/docs/runbooks/backup-restore.md),
[security](ops/docs/security.md) and [admin](ops/docs/runbooks/admin.md).

## Documentation

| Document | For |
| --- | --- |
| [ops/docs/reference.md](ops/docs/reference.md) | Every setting, the agents and tools, safety layers, the API, evaluation details, scripts and troubleshooting |
| [ops/docs/DOC.md](ops/docs/DOC.md) | Every module, algorithm and design decision, and why each technology was chosen |
| [ops/docs/security.md](ops/docs/security.md) | What protects what, and the launch checklist |
| [ops/docs/agents.md](ops/docs/agents.md) | The agent layer |
| [ops/docs/evals.md](ops/docs/evals.md) | The retrieval questions and agent cases, and how to run them |
| [ops/RAG_Eval.md](ops/RAG_Eval.md) · [ops/Agent_Eval.md](ops/Agent_Eval.md) | The retrieval and agent evaluation reports |
| [ops/docs/reports/](ops/docs/reports) · [evaluation-history.md](ops/docs/evaluation-history.md) | Every saved run, and earlier runs on smaller sets |
| [ops/docs/runbooks/](ops/docs/runbooks) | Production, backup and restore, admin, Google setup, agent evaluation |
| [ops/docs/adr/](ops/docs/adr) | Architecture decision records |
| Student guide | [English](ops/docs/student-guide.en.md) · [हिन्दी](ops/docs/student-guide.hi.md) · [ગુજરાતી](ops/docs/student-guide.gu.md) |

## Known limits

- Images inside slides and Word files are not read with OCR, and uploads are limited to 50 MB and 100 scanned pages.
- Emails are in English only, and there is no account deletion or email-change screen yet.
- Answers are not fact-checked after the fact. The critic removes claims the sources do not support, and the Evaluation Lab measures
  how often answers are grounded.
- The retrieval results come from one run on 200 questions drafted by Claude (30 of them without an answer). Collecting real student
  questions is the next step, and Self RAG still needs to be judged on real chat questions.
- The latest agent run used one attempt per case on a small model, and several of its failures were provider errors or problems in the
  case rules, not in the app.
- The production files and backup scripts were checked statically but not run on a server. Do a trial install and a practice restore first.
- **Hindi and Gujarati text was written by AI.** Have native speakers review it before real students see it.

## Contributing

Contributions are welcome. [CONTRIBUTING.md](.github/CONTRIBUTING.md) takes you from a fresh clone to a pull request, and the
[issue](.github/ISSUE_TEMPLATE) and [pull request](.github/PULL_REQUEST_TEMPLATE.md) templates say what to include. Please report security problems privately, with GitHub's *Security → Report a vulnerability* on this repository, not in a public issue.

## Licence

MindNest AI is released under the [MIT licence](LICENSE).
